"""Migration publication/lifecycle boundaries, without inference or services.

Reuse the runtime's authenticated storage fixtures. SQLite execution and native
selection are covered separately; the job here is an explicit phase fixture.
"""

import asyncio
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import developer_runtime as runtime
from developer_intent import developer_request
from developer_data import DataError
import test_developer_runtime as fixtures


REQUEST = 'Modifica il backend Node del progetto chiamato sqlite-fixture e migra la copia SQLite selezionata.'
BINDING = {'data_id': 'data-' + 'a' * 32, 'generation': 1, 'original_sha256': '1' * 64,
           'current': {'user_version': 1, 'sha256': '1' * 64, 'size': 8192,
                       'schema_sha256': '2' * 64,
                       'tables': [{'name': 'contacts', 'columns': [], 'row_count': 3}]}}
COMMITTED = {**copy.deepcopy(BINDING), 'generation': 2,
             'current': {**copy.deepcopy(BINDING['current']), 'user_version': 2,
                         'sha256': '3' * 64, 'schema_sha256': '4' * 64},
             'previous': copy.deepcopy(BINDING['current']),
             'migration': {'data_id': BINDING['data_id'], 'base_version': 1,
                           'input_sha256': '1' * 64, 'sql_sha256': '5' * 64,
                           'runner_sha256': '6' * 64}}


class MigrationRuntime(unittest.IsolatedAsyncioTestCase):
    track_activity = fixtures.Boundaries.track_activity
    job_fixture = fixtures.Boundaries.job_fixture

    def migration_fixture(self, *, mismatch=False, storage_failure=False, ordinary=False):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as file:
            file.writestr('migration.sql', 'SELECT 1;\n')
        payload = archive.getvalue()
        order = []
        turn = None
        async def exchange(method, route, headers, body, **kwargs):
            self.assertEqual(headers.get('authorization'), 'fixture')
            if method == 'POST' and route.startswith('/api/v1/files/'):
                order.append('upload')
                self.assertIn(payload, body)
                return (500, {}, b'{}') if storage_failure else (200, {}, b'{"id":"owned-migration-source"}')
            if method == 'GET' and route == '/api/v1/files/owned-migration-source/content':
                order.append('retrieve')
                return 200, {}, b'wrong bytes' if mismatch else payload
            if method == 'DELETE':
                self.assertEqual(route, '/api/v1/files/owned-migration-source')
                order.append('delete')
                return 204, {}, b''
            if method == 'POST' and route.endswith('/event'):
                self.assertEqual(json.loads(body)['type'], 'chat:completion')
                return 200, {}, b'true'
            raise AssertionError((method, route))
        loop, turn, workspace, job = self.job_fixture(AsyncMock(side_effect=exchange))
        contract = developer_request({'user_message': REQUEST})
        self.assertTrue(contract['needs_migration'])
        if ordinary:
            contract = developer_request({'user_message': 'Modifica il backend Node del progetto chiamato sqlite-fixture.'})
        turn['developer_contract'] = contract
        if not ordinary:
            turn['developer_selected_data'] = copy.deepcopy(BINDING)
        workspace.admission.return_value = {'ok': True, 'prerequisites': {'tools': {'node': 'fixture'}}}
        job.run.return_value = {'ok': True, 'payload': payload, 'name': 'progetto.zip',
                                'sha256': hashlib.sha256(payload).hexdigest(), 'history': []}
        job.migration_result = None
        def commit():
            self.assertIn('retrieve', order)
            self.assertNotIn('terminal', order)
            order.append('commit')
            job.migration_result = copy.deepcopy(COMMITTED)
            return copy.deepcopy(COMMITTED)
        job.commit_migration = Mock(side_effect=commit)
        job.close_migration = Mock(side_effect=lambda: order.append('close'))
        async def declare(*args, **kwargs):
            order.append('terminal' if kwargs.get('files') else 'failure_terminal')
            return True
        loop.declare_message.side_effect = declare
        return loop, turn, workspace, job, order

    async def run_fixture(self, fixture, *, cancelled=False, write_effect=None):
        loop, turn, workspace, job, order = fixture
        with tempfile.TemporaryDirectory(prefix='earendel-runtime-migration-') as directory:
            record = Path(directory) / 'receipt.json'
            with patch.object(runtime, 'DeveloperJob', return_value=job) as constructor:
                if write_effect is None:
                    if cancelled:
                        with self.assertRaises(asyncio.CancelledError):
                            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
                    else:
                        await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
                else:
                    real_write = runtime.private_write
                    with patch.object(runtime, 'private_write', side_effect=lambda path, value:
                                      write_effect(real_write, record, path, value)):
                        await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        job.close_migration.assert_called_once_with()
        self.assertTrue(job.cancel.is_set())
        self.assertTrue(turn['stopped_event'].is_set())
        self.assertTrue(turn['developer_lifecycle_finished'])
        self.assertTrue(turn['stop_ok'])
        return receipt, constructor.call_args

    async def test_authenticated_upload_and_retrieval_precede_one_commit_and_terminal(self):
        fixture = self.migration_fixture()
        loop, turn, _, job, order = fixture
        receipt, constructed = await self.run_fixture(fixture)
        self.assertEqual(constructed.kwargs['migration_binding'], BINDING)
        self.assertEqual(order, ['upload', 'retrieve', 'commit', 'terminal', 'close'])
        job.commit_migration.assert_called_once_with()
        self.assertEqual(receipt['state'], 'verified_build')
        self.assertEqual(receipt['sqlite_migration'], COMMITTED)
        self.assertIn('versione 2', loop.declare_message.await_args.args[3])
        self.assertIn('originale e la versione precedente sono conservati', loop.declare_message.await_args.args[3])
        self.assertFalse(receipt['launch_observed'])
        self.assertFalse(receipt['desktop_saved'])

    async def test_upload_failure_never_commits_and_still_closes_migration(self):
        fixture = self.migration_fixture(storage_failure=True)
        loop, turn, _, job, order = fixture
        receipt, _ = await self.run_fixture(fixture)
        job.commit_migration.assert_not_called()
        self.assertNotIn('sqlite_migration', receipt)
        self.assertEqual(receipt['state'], 'failed')
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertEqual(order, ['upload', 'failure_terminal', 'close'])
        self.assertNotIn('già aggiornata', loop.declare_message.await_args.args[3])

    async def test_uploaded_byte_mismatch_never_commits_and_deletes_owned_upload_after_close(self):
        fixture = self.migration_fixture(mismatch=True)
        _, _, _, job, order = fixture
        receipt, _ = await self.run_fixture(fixture)
        job.commit_migration.assert_not_called()
        self.assertNotIn('sqlite_migration', receipt)
        self.assertEqual(order, ['upload', 'retrieve', 'failure_terminal', 'close', 'delete'])

    async def test_cancel_after_retrieval_before_commit_never_promotes_and_cleans_upload(self):
        fixture = self.migration_fixture()
        loop, turn, _, job, order = fixture
        original_exchange = loop.exchange
        async def cancel_after_bytes(method, route, *args, **kwargs):
            result = await original_exchange(method, route, *args, **kwargs)
            if method == 'GET' and route.endswith('/content'):
                turn['cancelled'] = True
            return result
        loop.exchange = AsyncMock(side_effect=cancel_after_bytes)
        receipt, _ = await self.run_fixture(fixture, cancelled=True)
        job.commit_migration.assert_not_called()
        self.assertEqual(receipt['state'], 'cancelled')
        self.assertNotIn('sqlite_migration', receipt)
        self.assertEqual(order, ['upload', 'retrieve', 'failure_terminal', 'close', 'delete'])
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])

    async def test_late_cancel_after_commit_keeps_migration_receipt_and_explicit_terminal_notice(self):
        fixture = self.migration_fixture()
        loop, turn, _, job, order = fixture
        async def stopped_publication(*args, **kwargs):
            if kwargs.get('files'):
                order.append('terminal')
                self.assertEqual(job.migration_result, COMMITTED)
                turn['cancelled'] = True
                raise asyncio.CancelledError()
            order.append('failure_terminal')
            return True
        loop.declare_message.side_effect = stopped_publication
        receipt, _ = await self.run_fixture(fixture, cancelled=True)
        job.commit_migration.assert_called_once()
        self.assertEqual(receipt['state'], 'cancelled')
        self.assertEqual(receipt['sqlite_migration'], COMMITTED)
        self.assertIn('versione 2', loop.declare_message.await_args.args[3])
        self.assertIn('Ripristina versione precedente', loop.declare_message.await_args.args[3])
        self.assertEqual(order, ['upload', 'retrieve', 'commit', 'terminal', 'failure_terminal', 'close', 'delete'])

    async def test_expired_original_deadline_after_retrieval_does_not_commit(self):
        fixture = self.migration_fixture()
        loop, turn, _, job, order = fixture
        original_exchange = loop.exchange
        async def expire_after_bytes(method, route, *args, **kwargs):
            result = await original_exchange(method, route, *args, **kwargs)
            if method == 'GET' and route.endswith('/content'):
                turn['deadline'] = runtime.time.monotonic() - 1
            return result
        loop.exchange = AsyncMock(side_effect=expire_after_bytes)
        receipt, _ = await self.run_fixture(fixture)
        job.commit_migration.assert_not_called()
        self.assertEqual(receipt['state'], 'failed')
        self.assertNotIn('sqlite_migration', receipt)
        self.assertEqual(order, ['upload', 'retrieve', 'failure_terminal', 'close', 'delete'])

    async def test_deadline_expiry_after_commit_retains_data_notice_without_new_budget(self):
        fixture = self.migration_fixture()
        loop, turn, _, job, order = fixture
        original_commit = job.commit_migration.side_effect
        def expire_after_commit():
            result = original_commit()
            turn['deadline'] = runtime.time.monotonic() - 1
            return result
        job.commit_migration.side_effect = expire_after_commit
        receipt, _ = await self.run_fixture(fixture)
        job.commit_migration.assert_called_once_with()
        self.assertEqual(receipt['state'], 'failed')
        self.assertEqual(receipt['sqlite_migration'], COMMITTED)
        self.assertIn('versione 2', loop.declare_message.await_args.args[3])
        self.assertEqual(order, ['upload', 'retrieve', 'commit', 'failure_terminal', 'close', 'delete'])

    async def test_final_publication_failure_does_not_hide_committed_data_or_keep_unpublished_upload(self):
        fixture = self.migration_fixture()
        loop, turn, _, job, order = fixture
        async def failed_publication(*args, **kwargs):
            order.append('terminal' if kwargs.get('files') else 'failure_terminal')
            return not bool(kwargs.get('files'))
        loop.declare_message.side_effect = failed_publication
        receipt, _ = await self.run_fixture(fixture)
        self.assertEqual(receipt['state'], 'failed')
        self.assertEqual(receipt['sqlite_migration'], COMMITTED)
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertIn('già aggiornata alla versione 2', loop.declare_message.await_args.args[3])
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertEqual(order[-2:], ['close', 'delete'])
        job.commit_migration.assert_called_once()

    async def test_receipt_write_failure_after_commit_retains_metadata_in_failure_receipt(self):
        fixture = self.migration_fixture()
        loop, _, _, job, order = fixture
        failed = False
        def disk_failure(real_write, record, path, value):
            nonlocal failed
            if path == record and value['state'] == 'running' and value.get('sqlite_migration') and not failed:
                failed = True
                raise OSError('synthetic receipt write failure')
            return real_write(path, value)
        receipt, _ = await self.run_fixture(fixture, write_effect=disk_failure)
        self.assertTrue(failed)
        self.assertEqual(receipt['state'], 'failed')
        self.assertEqual(receipt['sqlite_migration'], COMMITTED)
        self.assertIn('versione 2', loop.declare_message.await_args.args[3])
        self.assertEqual(order, ['upload', 'retrieve', 'commit', 'failure_terminal', 'close', 'delete'])
        job.commit_migration.assert_called_once()

    async def test_observed_commit_with_pending_receipt_publication_is_preserved_and_declared(self):
        fixture = self.migration_fixture()
        loop, _, _, job, order = fixture
        pending = {**copy.deepcopy(COMMITTED), 'publication_pending': True}
        def unresolved_commit():
            order.append('commit')
            job.migration_result = pending
            raise DataError('receipt_publication_failed')
        job.commit_migration.side_effect = unresolved_commit
        receipt, _ = await self.run_fixture(fixture)
        self.assertEqual(receipt['state'], 'failed')
        self.assertEqual(receipt['sqlite_migration'], pending)
        text = loop.declare_message.await_args.args[3].casefold()
        self.assertIn('versione 2', text)
        self.assertIn('la persistenza non è confermata', text)
        self.assertIn('stato dati', text)
        self.assertEqual(order[-2:], ['close', 'delete'])

    async def test_ordinary_job_does_not_commit_or_inherit_migration_binding(self):
        fixture = self.migration_fixture(ordinary=True)
        loop, _, _, job, order = fixture
        receipt, constructed = await self.run_fixture(fixture)
        self.assertNotIn('migration_binding', constructed.kwargs)
        job.commit_migration.assert_not_called()
        self.assertNotIn('sqlite_migration', receipt)
        self.assertNotIn('SQLite', loop.declare_message.await_args.args[3])
        self.assertEqual(order, ['upload', 'retrieve', 'terminal', 'close'])


    async def test_stop_flag_after_successful_terminal_ack_reports_cancel_and_retains_committed_data(self):
        fixture = self.migration_fixture()
        loop,turn,_,job,order = fixture
        async def late_stop(*args,**kwargs):
            order.append('terminal' if kwargs.get('files') else 'failure_terminal')
            if kwargs.get('files'):
                turn['cancelled'] = True
            return True
        loop.declare_message.side_effect = late_stop
        receipt,_ = await self.run_fixture(fixture,cancelled=True)
        job.commit_migration.assert_called_once_with()
        self.assertEqual(receipt['state'],'cancelled')
        self.assertEqual(receipt['sqlite_migration'],COMMITTED)
        self.assertEqual(turn['outcome'],'annullata')
        self.assertIn('versione 2',loop.declare_message.await_args.args[3])
        self.assertEqual(loop.declare_message.await_args.kwargs['files'],[])
        self.assertEqual(order,['upload','retrieve','commit','terminal','failure_terminal','close','delete'])


class HostSelectedMigrationAdmission(unittest.IsolatedAsyncioTestCase):
    async def admit(self, *, host_binding, actual=None, forged=None):
        from test_developer_admission import fixture_loop, HEADERS
        loop, writer = fixture_loop(), fixtures.Writer()
        loop.verification = SimpleNamespace(CHAT_MODELS=['fixture'])
        loop.trace_finish = Mock()
        loop.messages_of = lambda value: value['chat']['history']['messages']
        saved = {'chat': {'history': {'messages': {}}}}
        async def exchange(method, route, headers, body, **kwargs):
            if route == '/api/v1/auths/':
                return 200, {}, b'{"id":"fixture-owner"}'
            if route == '/api/tasks':
                return 200, {}, b'{"tasks":[]}'
            if route == '/api/v1/chats/fixture-chat':
                return 200, {}, json.dumps(saved).encode()
            raise AssertionError((method, route))
        loop.exchange = AsyncMock(side_effect=exchange)
        body = {'id': 'migration-reply', 'chat_id': 'fixture-chat', 'model': 'fixture',
                'user_message': {'id': 'migration-user', 'role': 'user', 'content': REQUEST, 'parentId': None},
                'selected_data': forged, 'developer_selected_data': forged, 'migration_binding': forged}
        controller = SimpleNamespace(stop_project=Mock(), migration_binding=Mock(return_value=host_binding))
        store = SimpleNamespace(inspect=Mock(return_value=actual or copy.deepcopy(BINDING)))
        workspace = SimpleNamespace(root=Path('/host-fixture'), data_store=lambda: store)
        original_job = runtime.DeveloperJob
        error = None
        with tempfile.TemporaryDirectory(prefix='earendel-migration-admission-') as directory, \
                patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(Path(directory).resolve())}), \
                patch('developer_workspace.Workspace', return_value=workspace), \
                patch('developer_sessions.sessions', return_value=controller), \
                patch.object(original_job, 'context', return_value=[]) as context, \
                patch.object(runtime, 'DeveloperJob', wraps=original_job) as jobs, \
                patch.object(runtime, 'run_owned', AsyncMock()) as runner:
            try:
                await runtime.dispatch(loop, writer, body, HEADERS, SimpleNamespace(skill=None))
            except ValueError as failure:
                error = str(failure)
            if runner.call_count:
                turn = runner.call_args.args[2]
                await turn['task']
            else:
                turn = None
            calls = list(jobs.call_args_list)
            context_calls = context.call_count
            ran = runner.await_count
        return writer, turn, calls, controller, store, context_calls, ran, error

    async def test_caller_metadata_cannot_replace_authenticated_host_binding(self):
        forged = {**copy.deepcopy(BINDING), 'data_id': 'data-' + 'b' * 32,
                  'generation': 99, 'current': {'user_version': 999}}
        writer, turn, jobs, controller, _, contexts, ran, error = await self.admit(
            host_binding=copy.deepcopy(BINDING), forged=forged)
        self.assertIsNone(error)
        self.assertEqual(writer.values[-1][0], 200)
        self.assertEqual(turn['developer_selected_data'], BINDING)
        self.assertEqual(jobs[0].kwargs['migration_binding'], BINDING)
        controller.migration_binding.assert_called_once_with('fixture-owner', 'sqlite-fixture')
        self.assertEqual(contexts, 1)
        self.assertEqual(ran, 1)

    async def test_no_selected_database_rejects_before_job_context_or_run_even_with_forged_body(self):
        writer, turn, jobs, _, store, contexts, ran, error = await self.admit(
            host_binding=None, forged=copy.deepcopy(BINDING))
        self.assertIsNone(error)
        self.assertEqual(writer.values[-1][0], 400)
        self.assertIn('Copia database', writer.values[-1][1]['detail'])
        self.assertEqual(jobs, [])
        self.assertEqual(contexts, 0)
        self.assertEqual(ran, 0)
        store.inspect.assert_not_called()
        self.assertIsNone(turn)

    async def test_stale_host_binding_rejects_before_source_context_or_inference(self):
        actual = {**copy.deepcopy(BINDING), 'generation': 2}
        _, turn, _, _, store, contexts, ran, error = await self.admit(
            host_binding=copy.deepcopy(BINDING), actual=actual)
        self.assertEqual(error, 'copied_data_changed')
        store.inspect.assert_called_once_with(BINDING['data_id'])
        self.assertEqual(contexts, 0)
        self.assertEqual(ran, 0)
        self.assertIsNone(turn)


class VerifiedMigrationReplay(unittest.IsolatedAsyncioTestCase):
    cached_fixture = fixtures.CachedVerifiedReplay.cached_fixture

    async def test_replay_reuses_archive_and_historical_migration_without_sql_or_new_project(self):
        with tempfile.TemporaryDirectory() as directory:
            base, loop, output, body, headers, receipt, record = self.cached_fixture(directory)
            receipt['sqlite_migration'] = copy.deepcopy(COMMITTED)
            runtime.private_write(record, receipt)
            before = record.read_bytes()
            with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                    patch.object(runtime, 'DeveloperJob') as job, patch('developer_workspace.Workspace') as workspace:
                self.assertTrue(await runtime.dispatch(loop, output, body, headers, None))
                job.assert_not_called(); workspace.assert_not_called()
            self.assertEqual(output.values[-1][0],200)
            call = loop.declare_message.await_args
            self.assertIn('non la rieseguo',call.args[3])
            self.assertIn('Stato dati',call.args[3])
            self.assertEqual(call.kwargs['guard']['message_id'],body['id'])
            self.assertEqual(record.read_bytes(),before)

    async def test_stop_after_retrieval_or_ack_without_transport_exception_never_reports_replay_success(self):
        for phase in ('retrieve','publish'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as directory:
                base, loop, output, body, headers, receipt, record = self.cached_fixture(directory)
                receipt['sqlite_migration'] = copy.deepcopy(COMMITTED)
                runtime.private_write(record,receipt)
                before = record.read_bytes()
                original = loop.exchange.side_effect
                async def exchange(method,route,*args,**kwargs):
                    result = await original(method,route,*args,**kwargs)
                    if phase == 'retrieve' and route.endswith('/content'):
                        loop.ACTIVE[body['id']]['cancelled'] = True
                    return result
                loop.exchange.side_effect = exchange
                async def declare(*args,**kwargs):
                    if phase == 'publish' and kwargs.get('files'):
                        self.assertIs(kwargs['guard'],loop.ACTIVE[body['id']])
                        kwargs['guard']['cancelled'] = True
                    return True
                loop.declare_message.side_effect = declare
                with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                        patch.object(runtime,'DeveloperJob') as job,patch('developer_workspace.Workspace') as workspace:
                    with self.assertRaises(asyncio.CancelledError):
                        await runtime.dispatch(loop,output,body,headers,None)
                    job.assert_not_called(); workspace.assert_not_called()
                self.assertEqual(output.values,[])
                self.assertEqual(loop.declare_message.await_args.kwargs['files'],[])
                self.assertEqual(record.read_bytes(),before)
                self.assertEqual(loop.ACTIVE,{})

    async def test_replay_timeout_preserves_receipt_without_rebuilding_or_publishing(self):
        with tempfile.TemporaryDirectory() as directory:
            base,loop,output,body,headers,receipt,record=self.cached_fixture(directory)
            before=record.read_bytes()
            original=loop.exchange.side_effect
            async def exchange(method,route,*args,**kwargs):
                if route.endswith('/content'):
                    await asyncio.Event().wait()
                return await original(method,route,*args,**kwargs)
            loop.exchange.side_effect=exchange
            with patch.dict(runtime.os.environ,{'EARENDEL_PROJECTS_DIR':str(base)}), \
                    patch.object(runtime,'SOURCE_FINALIZATION_SECONDS',0.01), \
                    patch.object(runtime,'DeveloperJob') as job,patch('developer_workspace.Workspace') as workspace:
                self.assertTrue(await runtime.dispatch(loop,output,body,headers,None))
                job.assert_not_called(); workspace.assert_not_called()
            self.assertEqual(output.values[-1][0],409)
            loop.declare_message.assert_not_awaited()
            self.assertEqual(record.read_bytes(),before)
            self.assertEqual(loop.ACTIVE,{})


if __name__ == '__main__':
    unittest.main()
