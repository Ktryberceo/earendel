"""Authenticated host/storage boundaries without inference or production writes."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_runtime as runtime
from developer_intent import developer_request

PROMPT = 'costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop'


class Writer:
    def __init__(self):
        self.values = []
    def write(self, value):
        self.values.append(value)
    async def drain(self):
        pass


class Boundaries(unittest.IsolatedAsyncioTestCase):
    def job_fixture(self, exchange=None, published=True):
        loop = SimpleNamespace(exchange=exchange or AsyncMock(return_value=(200, {}, b'{}')),
            declare_message=AsyncMock(return_value=published), remember=lambda turn: None,
            CANCELLED='Richiesta annullata.')
        turn = {'developer_contract': developer_request({'user_message': PROMPT}),
                'chat_id': 'fixture-chat', 'message_id': 'fixture-reply',
                'auth': {'authorization': 'fixture'}, 'stopped_event': asyncio.Event()}
        workspace = SimpleNamespace(admission=AsyncMock(return_value={'ok': True,
            'prerequisites': {'tools': {'rustc': 'fixture', 'clang': 'fixture'}}}))
        job = SimpleNamespace(cancel=asyncio.Event(), run=AsyncMock(return_value={
            'ok': True, 'payload': b'fixture-zip', 'name': 'progetto.zip', 'sha256': 'fixture', 'history': []}))
        return loop, turn, workspace, job

    async def test_unauthenticated_request_has_no_workspace_or_generation(self):
        loop = SimpleNamespace(auth_from=lambda h: {}, WINDOW_HEADER='x-earendel-window',
                               reply=lambda code, text: (code, json.loads(text)))
        output = Writer()
        with patch('developer_workspace.Workspace') as workspace, patch.object(runtime, 'DeveloperJob') as job:
            self.assertTrue(await runtime.dispatch(loop, output, {'id': 'x', 'user_message': PROMPT}, {}, None))
            self.assertEqual(output.values[0][0], 403)
            workspace.assert_not_called()
            job.assert_not_called()

    async def test_uploaded_bytes_must_be_retrieved_identically(self):
        for received, expected in ((b'zip fixture', True), (b'wrong bytes', False)):
            loop = SimpleNamespace(exchange=AsyncMock(side_effect=[
                (200, {}, b'{"id":"fixture-file"}'), (200, {}, received)]))
            turn = {'auth': {'authorization': 'fixture'}}
            result = {'name': 'progetto.zip', 'payload': b'zip fixture'}
            if expected:
                card = await runtime.upload(loop, turn, result)
                self.assertEqual(card['size'], len(received))
            else:
                with self.assertRaisesRegex(ValueError, 'artifact_verification_failed'):
                    await runtime.upload(loop, turn, result)

    async def test_sandbox_admission_failure_prevents_first_generation(self):
        loop = SimpleNamespace(exchange=AsyncMock(return_value=(200, {}, b'{}')),
            declare_message=AsyncMock(return_value=True), remember=lambda turn: None)
        turn = {'developer_contract': developer_request({'user_message': PROMPT}),
                'chat_id': 'fixture-chat', 'message_id': 'fixture-reply', 'auth': {},
                'stopped_event': asyncio.Event()}
        workspace = SimpleNamespace(admission=AsyncMock(return_value={'ok': False}))
        fake_job = SimpleNamespace(cancel=asyncio.Event(), run=AsyncMock())
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=fake_job):
            record = Path(directory) / 'record.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {'fixture': True})
            fake_job.run.assert_not_awaited()
            self.assertEqual(turn['outcome'], 'fallita')
            self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
            self.assertEqual(json.loads(record.read_bytes())['state'], 'failed')

    async def test_build_artifact_publication_does_not_claim_graphical_or_desktop_proof(self):
        loop = SimpleNamespace(exchange=AsyncMock(return_value=(200, {}, b'{}')),
            declare_message=AsyncMock(return_value=True), remember=lambda turn: None)
        turn = {'developer_contract': developer_request({'user_message': PROMPT}),
                'chat_id': 'fixture-chat', 'message_id': 'fixture-reply', 'auth': {},
                'stopped_event': asyncio.Event()}
        workspace = SimpleNamespace(admission=AsyncMock(return_value={'ok': True,
            'prerequisites': {'tools': {'rustc': 'fixture', 'clang': 'fixture'}}}))
        fake_job = SimpleNamespace(cancel=asyncio.Event(), run=AsyncMock(return_value={
            'ok': True, 'payload': b'fixture', 'name': 'progetto.zip', 'sha256': 'fixture', 'history': []}))
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=fake_job), \
                patch.object(runtime, 'upload', AsyncMock(return_value={'id': 'fixture-file'})):
            record = Path(directory) / 'record.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {'fixture': True})
            receipt = json.loads(record.read_bytes())
            self.assertEqual(receipt['state'], 'verified_build')
            self.assertFalse(receipt['launch_observed'])
            self.assertFalse(receipt['desktop_saved'])
            self.assertIn('non sono ancora confermati', loop.declare_message.await_args.args[3])

    async def test_stop_waits_for_owned_cleanup(self):
        turn = {'stop_ok': False, 'stopped_event': asyncio.Event(),
                'developer_job': SimpleNamespace(cancel=asyncio.Event())}
        entered = asyncio.Event()
        async def worker():
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0.01)
                turn['stop_ok'] = True
                turn['stopped_event'].set()
        turn['task'] = asyncio.create_task(worker())
        await entered.wait()
        self.assertTrue(await runtime.stop_owned(turn))
        self.assertTrue(turn['developer_job'].cancel.is_set())
        self.assertTrue(turn['task'].done())

    async def test_missing_saved_parent_never_uses_caller_developer_history(self):
        body = {'chat_id': 'fixture-chat', 'user_message': {'id': 'new', 'role': 'user',
            'content': 'ok vai', 'parentId': 'foreign'},
            'messages': [{'role': 'user', 'content': PROMPT}]}
        loop = SimpleNamespace(exchange=AsyncMock(return_value=(200, {}, b'{"chat":{"history":{"messages":{}}}}')),
            messages_of=lambda value: value['chat']['history']['messages'])
        self.assertIsNotNone(developer_request(body))  # This client history would grant permission.
        with self.assertRaisesRegex(ValueError, 'developer_parent_unavailable'):
            await runtime.active_context(loop, body, {'authorization': 'fixture'})
        self.assertEqual(loop.exchange.await_args.args[1], '/api/v1/chats/fixture-chat')

    async def test_failed_or_malformed_branch_get_does_not_fall_back_to_client_history(self):
        body = {'chat_id': 'fixture-chat', 'user_message': {'content': 'ok vai', 'parentId': 'prior'},
                'messages': [{'role': 'user', 'content': PROMPT}]}
        for status, response in ((401, b'{}'), (403, b'{}'), (500, b'{}'), (200, b'{bad-json')):
            with self.subTest(status=status, response=response):
                loop = SimpleNamespace(exchange=AsyncMock(return_value=(status, {}, response)),
                    messages_of=lambda value: value['chat']['history']['messages'])
                with self.assertRaisesRegex(ValueError, 'developer_parent_unavailable'):
                    await runtime.active_context(loop, body, {'authorization': 'fixture'})

    async def test_saved_branch_overrides_foreign_client_user_and_assistant_authority(self):
        saved = {'parent': {'id': 'parent', 'role': 'user', 'content': 'Ciao', 'parentId': None}}
        loop = SimpleNamespace(exchange=AsyncMock(return_value=(200, {}, json.dumps(saved).encode())),
            messages_of=lambda value: value)
        body = {'chat_id': 'fixture-chat', 'user_message': {'id': 'new', 'role': 'user',
            'content': 'ok vai', 'parentId': 'parent'}, 'messages': [{'role': 'user', 'content': PROMPT}]}
        resolved = await runtime.active_context(loop, body, {'authorization': 'fixture'})
        self.assertIsNone(developer_request(resolved))
        saved['parent'].update(role='assistant', content=PROMPT)
        loop.exchange.return_value = (200, {}, json.dumps(saved).encode())
        resolved = await runtime.active_context(loop, body, {'authorization': 'fixture'})
        self.assertIsNone(developer_request(resolved))

    async def test_disk_full_still_publishes_failed_terminal_without_artifact(self):
        loop, turn, workspace, job = self.job_fixture()
        with patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'private_write', side_effect=OSError('fixture_disk_full')), \
                patch.object(runtime, 'upload', AsyncMock()) as upload:
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        upload.assert_not_awaited()
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertTrue(turn['settled'])
        self.assertTrue(turn['stopped_event'].is_set())
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertIn('non è stato completato', loop.declare_message.await_args.args[3])

    async def test_upload_mismatch_deletes_only_the_new_unpublished_file(self):
        calls = []
        async def exchange(method, route, *args, **kwargs):
            calls.append((method, route))
            if method == 'POST' and route.startswith('/api/v1/files/'):
                return 200, {}, b'{"id":"new-owned-upload"}'
            if method == 'GET' and route.endswith('/content'):
                return 200, {}, b'wrong-bytes'
            return 200, {}, b'{}'
        loop, turn, workspace, job = self.job_fixture(AsyncMock(side_effect=exchange))
        with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write'):
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        self.assertEqual([c for c in calls if c[0] == 'DELETE'], [('DELETE', '/api/v1/files/new-owned-upload')])
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertTrue(turn['stop_ok'])
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])

    async def test_published_upload_is_retained_but_publication_failure_is_deleted(self):
        for published in (True, False):
            with self.subTest(published=published):
                calls = []
                async def exchange(method, route, *args, **kwargs):
                    calls.append((method, route))
                    if method == 'POST' and route.startswith('/api/v1/files/'):
                        return 200, {}, b'{"id":"owned-upload"}'
                    if method == 'GET' and route.endswith('/content'):
                        return 200, {}, b'fixture-zip'
                    return 200, {}, b'{}'
                loop, turn, workspace, job = self.job_fixture(AsyncMock(side_effect=exchange), published=published)
                with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write'):
                    await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
                deletes = [c for c in calls if c[0] == 'DELETE']
                self.assertEqual(deletes, [] if published else [('DELETE', '/api/v1/files/owned-upload')])
                self.assertEqual(turn['outcome'], 'risposta' if published else 'fallita')
                self.assertEqual(bool(turn.get('developer_published')), published)

    async def test_stop_after_upload_cleans_file_and_publishes_cancelled_even_if_disk_full(self):
        entered = asyncio.Event()
        calls = []
        async def exchange(method, route, *args, **kwargs):
            calls.append((method, route))
            if method == 'POST' and route.startswith('/api/v1/files/'):
                return 200, {}, b'{"id":"owned-cancel-upload"}'
            if method == 'GET' and route.endswith('/content'):
                entered.set()
                await asyncio.Event().wait()
            return 200, {}, b'{}'
        loop, turn, workspace, job = self.job_fixture(AsyncMock(side_effect=exchange))
        def write(path, value):
            if value.get('state') == 'cancelled':
                raise OSError('fixture_disk_full')
        with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write', side_effect=write):
            task = asyncio.create_task(runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {}))
            turn['task'] = task
            await entered.wait()
            turn['cancelled'] = True
            self.assertTrue(await runtime.stop_owned(turn))
            self.assertTrue(task.cancelled())
        self.assertEqual([c for c in calls if c[0] == 'DELETE'], [('DELETE', '/api/v1/files/owned-cancel-upload')])
        self.assertEqual(turn['outcome'], 'annullata')
        self.assertEqual(loop.declare_message.await_args.args[3], loop.CANCELLED)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])

    async def test_orphan_cleanup_failure_is_not_acknowledged_as_clean_stop(self):
        async def exchange(method, route, *args, **kwargs):
            if method == 'POST' and route.startswith('/api/v1/files/'):
                return 200, {}, b'{"id":"owned-upload"}'
            if method == 'GET' and route.endswith('/content'):
                return 200, {}, b'wrong-bytes'
            if method == 'DELETE':
                return 500, {}, b'{}'
            return 200, {}, b'{}'
        loop, turn, workspace, job = self.job_fixture(AsyncMock(side_effect=exchange))
        with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write'):
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        self.assertFalse(turn['stop_ok'])
        self.assertTrue(turn['stopped_event'].is_set())
        self.assertEqual(turn['outcome'], 'fallita')

    async def test_stop_during_context_admission_declares_cancelled_in_existing_chat(self):
        from test_developer_admission import fixture_loop
        loop = fixture_loop()
        loop.declare_message = AsyncMock(return_value=True)
        entered = asyncio.Event()
        async def lookup(*args):
            entered.set()
            await asyncio.Event().wait()
        body = {'id': 'reply', 'chat_id': 'fixture-chat', 'model': 'fixture',
                'user_message': {'id': 'user', 'role': 'user', 'content': 'ok vai', 'parentId': 'prior'}}
        headers = {'authorization': 'fixture', 'x-earendel-window': '00000000-0000-0000-0000-000000000000'}
        with patch.object(runtime, 'active_context', side_effect=lookup):
            task = asyncio.create_task(runtime.dispatch(loop, Writer(), body, headers, None))
            await entered.wait()
            turn = loop.ACTIVE['reply']
            turn['cancelled'] = True
            self.assertTrue(await runtime.stop_owned(turn))
            self.assertTrue(task.cancelled())
        loop.declare_message.assert_awaited_once()
        self.assertEqual(loop.declare_message.await_args.args[:2], ('fixture-chat', 'reply'))
        self.assertEqual(loop.declare_message.await_args.args[3], loop.CANCELLED)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])

    async def test_expired_original_turn_never_starts_generation(self):
        loop, turn, workspace, job = self.job_fixture()
        turn['deadline'] = time.monotonic() - 1
        with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write'), \
                patch.object(runtime, 'upload', AsyncMock()) as upload:
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        job.run.assert_not_awaited()
        upload.assert_not_awaited()
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])

    async def test_deadline_after_build_never_uploads_successful_result(self):
        loop, turn, workspace, job = self.job_fixture()
        result = job.run.return_value
        async def expired_result():
            turn['deadline'] = time.monotonic() - 1
            return result
        job.run.side_effect = expired_result
        with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write'), \
                patch.object(runtime, 'upload', AsyncMock()) as upload:
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        upload.assert_not_awaited()
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertFalse(turn.get('developer_published'))

    async def test_deadline_during_retrieve_deletes_owned_upload_and_has_no_artifact(self):
        calls = []
        async def exchange(method, route, *args, **kwargs):
            calls.append((method, route))
            if method == 'POST' and route.startswith('/api/v1/files/'):
                return 200, {}, b'{"id":"owned-expired-upload"}'
            if method == 'GET' and route.endswith('/content'):
                await asyncio.Event().wait()
            return 200, {}, b'{}'
        loop, turn, workspace, job = self.job_fixture(AsyncMock(side_effect=exchange))
        turn['deadline'] = time.monotonic() + 0.2
        with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write'):
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        self.assertEqual([c for c in calls if c[0] == 'DELETE'], [('DELETE', '/api/v1/files/owned-expired-upload')])
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertTrue(turn['stop_ok'])

    async def test_publication_timeout_replaces_partial_success_and_deletes_owned_file(self):
        calls, declarations = [], []
        async def exchange(method, route, *args, **kwargs):
            calls.append((method, route))
            if method == 'POST' and route.startswith('/api/v1/files/'):
                return 200, {}, b'{"id":"owned-publish-timeout"}'
            if method == 'GET' and route.endswith('/content'):
                return 200, {}, b'fixture-zip'
            return 200, {}, b'{}'
        loop, turn, workspace, job = self.job_fixture(AsyncMock(side_effect=exchange))
        async def declare(*args, **kwargs):
            declarations.append(kwargs.get('files'))
            if kwargs.get('files'):
                await asyncio.Event().wait()
            return True
        loop.declare_message.side_effect = declare
        turn['deadline'] = time.monotonic() + 0.2
        with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write'):
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        self.assertTrue(declarations[0])
        self.assertEqual(declarations[-1], [])
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertFalse(turn['developer_published'])
        self.assertEqual([c for c in calls if c[0] == 'DELETE'], [('DELETE', '/api/v1/files/owned-publish-timeout')])

    async def test_late_publication_return_cannot_be_accepted_as_success(self):
        loop, turn, workspace, job = self.job_fixture()
        async def upload(*args):
            turn['developer_upload_id'] = 'owned-late-publication'
            return {'id': 'owned-late-publication'}
        async def declare(*args, **kwargs):
            if kwargs.get('files'):
                turn['deadline'] = time.monotonic() - 1
            return True
        loop.declare_message.side_effect = declare
        with patch.object(runtime, 'DeveloperJob', return_value=job), patch.object(runtime, 'private_write'), \
                patch.object(runtime, 'upload', side_effect=upload):
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertFalse(turn.get('developer_published'))
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertEqual(loop.exchange.await_args.args[:2], ('DELETE', '/api/v1/files/owned-late-publication'))

    async def test_prestart_cancel_with_disk_full_keeps_claim_until_terminal_cleanup(self):
        from unittest.mock import Mock
        loop, turn, _, _ = self.job_fixture()
        loop.ACTIVE = {'fixture-reply': turn}
        loop.trace_finish = Mock()
        entered, released = asyncio.Event(), asyncio.Event()
        async def declare(*args, **kwargs):
            entered.set()
            await released.wait()
            return True
        loop.declare_message.side_effect = declare
        started = []
        async def never_started():
            started.append(True)
        original = asyncio.create_task(never_started())
        turn['task'] = original
        original.add_done_callback(lambda done: runtime.finish_owned(loop, turn, Path('unwritten.json'), {},
                                                                    'fixture-chat', 'fixture-reply', done))
        with patch.object(runtime, 'private_write', side_effect=OSError('fixture_disk_full')):
            original.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await original
            await entered.wait()
            cleanup = turn['task']
            self.assertIsNot(cleanup, original)
            self.assertIs(loop.ACTIVE['fixture-reply'], turn)
            self.assertTrue(turn['developer_cleanup'])
            self.assertFalse(turn['stopped_event'].is_set())
            stopping = asyncio.create_task(runtime.stop_owned(turn))
            await asyncio.sleep(0)
            self.assertFalse(stopping.done())
            self.assertFalse(cleanup.cancelling())
            released.set()
            self.assertTrue(await stopping)
        self.assertEqual(started, [])
        self.assertEqual(turn['outcome'], 'annullata')
        self.assertTrue(turn['stopped_event'].is_set())
        self.assertEqual(loop.ACTIVE, {})
        loop.trace_finish.assert_called_once_with(turn)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])

    async def test_stop_observes_cleanup_task_created_by_prestart_cancel_callback(self):
        from unittest.mock import Mock
        loop, turn, _, _ = self.job_fixture()
        loop.ACTIVE = {'fixture-reply': turn}
        loop.trace_finish = Mock()
        async def never_started():
            raise AssertionError('cancel must precede first execution')
        original = asyncio.create_task(never_started())
        turn['task'] = original
        original.add_done_callback(lambda done: runtime.finish_owned(loop, turn, Path('unwritten.json'), {},
                                                                    'fixture-chat', 'fixture-reply', done))
        with patch.object(runtime, 'private_write'):
            self.assertTrue(await runtime.stop_owned(turn))
        self.assertTrue(original.cancelled())
        self.assertTrue(turn['task'].done())
        self.assertTrue(turn['stopped_event'].is_set())
        self.assertEqual(loop.ACTIVE, {})


if __name__ == '__main__':
    unittest.main()
