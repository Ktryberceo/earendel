"""Authenticated host/storage boundaries without inference or production writes."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_runtime as runtime
import developer_settings
from developer_intent import developer_request

PROMPT ='costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop'

# The app's engine menu writes ~/Library/Application Support/Earendel/developer-settings.json.
# These tests are written for the default engine; with the founder's real setting on "tools"
# nine of them failed (2026-10-18). Never read the real file here.
_SETTINGS = tempfile.TemporaryDirectory()
_settings_patch = patch.object(developer_settings, 'path',
                               return_value=Path(_SETTINGS.name) / developer_settings.FILE)


# These tests describe the previous engine (DeveloperJob, review v1), now behind a setting (M1.3).
_ENGINE = patch.object(developer_settings, 'engine', return_value='plan')


def setUpModule():
    _settings_patch.start()
    _ENGINE.start()


def tearDownModule():
    _ENGINE.stop()
    _settings_patch.stop()
    _SETTINGS.cleanup()


class HermeticEngineSetting(unittest.TestCase):
    def test_real_app_setting_is_not_read(self):
        self.assertFalse(str(developer_settings.path()).startswith(str(Path.home() / 'Library')))
        self.assertEqual(developer_settings.engine(), 'plan')


class Writer:
    def __init__(self):
        self.values = []
    def write(self, value):
        self.values.append(value)
    async def drain(self):
        pass


class Boundaries(unittest.IsolatedAsyncioTestCase):
    def track_activity(self, loop, turn):
        original = loop.exchange
        async def exchange(method, route, headers, data, **kwargs):
            if method == 'GET' and route.startswith('/api/tasks/chat/'):
                self.assertEqual(headers, turn['auth'])
                self.assertIsNone(data)
                return 200, {}, b'{"task_ids":[]}'
            if method == 'POST' and route.endswith('/event') and json.loads(data).get('type') == 'chat:active':
                self.assertEqual(headers, {**turn['auth'], 'content-type': 'application/json'})
                self.assertEqual(json.loads(data), {'type': 'chat:active', 'data': {'active': False}})
                return 200, {}, b'true'
            return await original(method, route, headers, data, **kwargs)
        loop.exchange = AsyncMock(side_effect=exchange)
        loop.ACTIVE = {turn['message_id']: turn}
        loop.turn_busy = lambda value: bool(value and value.get('task') and not value['task'].done())
        turn['auth'] = turn.get('auth') or {'authorization': 'fixture'}
        turn['window_id'] = '00000000-0000-0000-0000-000000000000'
        turn['task'] = asyncio.current_task()
        turn['developer_activity_binding'] = runtime._activity_identity(turn)
        turn['developer_activity_required'] = True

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
        self.track_activity(loop, turn)
        return loop, turn, workspace, job

    async def test_stop_persists_allowlisted_progress_and_first_ordinary_turn_has_no_job(self):
        import reasoning
        import task_loop
        loop, turn, workspace, job = self.job_fixture()
        entered = asyncio.Event()
        async def running():
            entered.set(); await asyncio.Event().wait()
        job.run.side_effect = running
        job.progress_snapshot = lambda now=None: {'phase':'generation','round':1,'round_limit':12,
            'output_bytes':27,'thinking_bytes':0,'checks_started':0,'checks_completed':0,
            'checks_passed':0,'checks_failed':0,'phase_elapsed_ms':200,'last_event_age_ms':30,
            'last_fragment_age_ms':30,'prompt':'PRIVATE'}
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job):
            record = Path(directory)/'receipt.json'
            task = asyncio.create_task(runtime.run_owned(loop, {'model':'fixture'}, turn, workspace, record, {}))
            turn['task'] = task
            await asyncio.wait_for(entered.wait(),1)
            turn['cancelled'] = True
            self.assertTrue(await runtime.stop_owned(turn))
            self.assertTrue(task.cancelled())
            saved = json.loads(record.read_text())
            self.assertEqual(saved['state'],'cancelled')
            self.assertEqual(saved['progress']['output_bytes'],27)
            self.assertNotIn('PRIVATE',json.dumps(saved['progress']))
            self.assertTrue(turn['stopped_event'].is_set())
        with tempfile.TemporaryDirectory() as observed, patch.dict(task_loop.ACTIVE, {}, clear=True):
            owned, following = task_loop.begin_turn('new-message','fixture-chat',{})
            reasoning.attach_decision(following, {'user_message':'Hello'}, 100)
            self.assertTrue(owned); self.assertFalse(following['cancelled'])
            self.assertNotIn('developer_job', following)
            self.assertEqual(following['limit_s'],45)
            self.assertTrue(reasoning.resolution(following,'Hello!',True,101)['accept'])
            # Exercise the ordinary forwarding/watcher path with a local synthetic
            # provider, rather than treating policy selection as recovery proof.
            task_loop.ACTIVE.clear()
            body = {'id':'recovery','chat_id':'fixture-chat','model':'qwen3.8:27b',
                    'user_message':{'content':'Hello'}}
            async def sender():
                return 200, {}, json.dumps({'chat_id':'fixture-chat','task_ids':['owned-recovery']}).encode()
            reply = {'role':'assistant','content':'Hello!','done':True,'output':[]}
            with patch.object(task_loop, 'fetch_message', AsyncMock(return_value=reply)), \
                    patch.object(task_loop, 'stop_provider', AsyncMock(return_value=True)), \
                    patch.object(task_loop, 'declare_message', AsyncMock(return_value=True)):
                response, owned = await task_loop.single_forward(json.dumps(body).encode(),sender,{},
                    trace=task_loop.diagnostics.Trace(body, store=task_loop.diagnostics.Store(Path(observed)/'diagnostics')))
                following = task_loop.ACTIVE['recovery']
                await following['task']
                self.assertTrue(owned); self.assertEqual(response[0],200)
                self.assertEqual(following['outcome'],'risposta')
                self.assertFalse(following['cancelled'])
                self.assertNotIn('developer_job',following)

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
        self.track_activity(loop, turn)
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
        self.track_activity(loop, turn)
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=fake_job), \
                patch.object(runtime, 'upload', AsyncMock(return_value={'id': 'fixture-file'})):
            record = Path(directory) / 'record.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {'fixture': True})
            receipt = json.loads(record.read_bytes())
            self.assertEqual(receipt['state'], 'verified_build')
            self.assertFalse(receipt['launch_observed'])
            self.assertFalse(receipt['desktop_saved'])
            # S4, 2026-10-28: the same fact in plain words: not seen opening, not on the Desktop.
            self.assertIn('Non l’ho ancora vista aprirsi sul tuo Mac e non è sulla Scrivania',
                          loop.declare_message.await_args.args[3])

    async def test_success_publication_describes_observed_checks_without_inventing_creation_or_build(self):
        cases = [
            ('Verifica il backend Node del progetto chiamato readonly. Conserva invariati tutti i sorgenti.',
             ('node_check', 'node_test'), False),
            ('Verifica il backend Python del progetto chiamato readonly. Conserva invariati tutti i sorgenti.',
             ('python_check', 'python_test'), False),
            ('Crea un backend Node con build e test.', ('node_check', 'node_test'), False),
            (PROMPT, ('rust_build', 'rust_test'), True),
        ]
        for prompt, profiles, built in cases:
            with self.subTest(prompt=prompt), tempfile.TemporaryDirectory() as directory:
                loop, turn, workspace, job = self.job_fixture()
                turn['developer_contract'] = developer_request({'user_message': prompt})
                self.assertIsNotNone(turn['developer_contract'])
                if 'readonly' in prompt:
                    self.assertTrue(turn['developer_contract']['source_readonly'])
                    self.assertFalse(turn['developer_contract']['needs_build'])
                workspace.admission.return_value['prerequisites']['tools'].update(
                    node='fixture', python='fixture')
                job.run.return_value['history'] = [
                    {'step': 1, 'phase': 'check', 'profile': profile, 'ok': True, 'exit_code': 0}
                    for profile in profiles]
                # "Progetto verificato" needs the checker's observed pass (0.3.1, test_acceptance_checker).
                job.run.return_value['acceptance'] = {'state': 'observed_pass', 'reason': None, 'detail': '',
                                                      'checks': 2, 'ran': 4}
                # Even an earlier failed build is not evidence of a successful build.
                if not built:
                    job.run.return_value['history'].insert(0,
                        {'step': 0, 'phase': 'check', 'profile': 'rust_build', 'ok': False, 'exit_code': 1})
                job.migration_result = {'current': {'user_version': 2}}
                card = {'id': 'fixture-file', 'name': 'progetto.zip'}
                with patch.object(runtime, 'DeveloperJob', return_value=job), \
                        patch.object(runtime, 'upload', AsyncMock(return_value=card)) as upload:
                    record = Path(directory) / 'job.json'
                    await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
                text = loop.declare_message.await_args.args[3]
                self.assertIn('Progetto verificato:', text)
                self.assertNotIn('creato', text)
                if built:
                    self.assertIn('build e test superati', text)
                else:
                    self.assertIn('controlli sui sorgenti e test superati', text)
                    self.assertNotIn('build', text)
                self.assertIn('copia SQLite è già aggiornata alla versione 2', text)
                # S4, 2026-10-28: the window/Desktop remark only where it applies, in plain words.
                if built:
                    self.assertIn('Non l’ho ancora vista aprirsi sul tuo Mac e non è sulla Scrivania', text)
                else:
                    self.assertNotIn('Scrivania', text)
                self.assertNotIn('review statica', text)
                self.assertEqual(loop.declare_message.await_args.kwargs['files'], [card])
                upload.assert_awaited_once()
                self.assertEqual(json.loads(record.read_bytes())['state'], 'verified_build')
                self.assertTrue(json.loads(record.read_bytes())['labelled_verified'])
                self.assertEqual(json.loads(record.read_bytes())['acceptance']['state'], 'observed_pass')
                self.assertEqual(turn['outcome'], 'risposta')
                self.assertTrue(turn['stop_ok'])
                self.assertTrue(turn['stopped_event'].is_set())

    async def test_generation_timeout_and_total_deadline_have_truthful_distinct_terminal_text(self):
        expected = {'local_model_timeout': 'La generazione locale non è terminata',
                    'developer_deadline': 'limite di tempo totale',
                    'project_context_too_large': 'Il contesto del progetto è troppo grande',
                    'fixture_build_failed': 'non ha superato build e test'}
        texts = []
        for reason, phrase in expected.items():
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as directory:
                loop, turn, workspace, job = self.job_fixture()
                job.run.return_value = {'ok': False, 'reason': reason, 'history': [],
                    **({'review_status': 'concern'} if reason != 'fixture_build_failed' else {})}
                with patch.object(runtime, 'DeveloperJob', return_value=job), \
                        patch.object(runtime, 'upload', AsyncMock()) as upload:
                    record = Path(directory) / 'job.json'
                    await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
                text = loop.declare_message.await_args.args[3]
                texts.append(text)
                self.assertIn(phrase, text)
                self.assertIn('nessun eseguibile verificato', text)
                if reason != 'fixture_build_failed':
                    self.assertNotIn('build e test', text)
                    self.assertIn('eventuali sorgenti', text)
                self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
                upload.assert_not_awaited()
                self.assertEqual(turn['outcome'], 'fallita')
                self.assertTrue(turn['stopped_event'].is_set())
                self.assertTrue(turn['stop_ok'])
                self.assertEqual(json.loads(record.read_bytes())['reason'], reason)
        self.assertEqual(len(set(texts)), 4)

    async def test_unresolved_completed_review_does_not_claim_review_was_incomplete(self):
        loop, turn, workspace, job = self.job_fixture()
        job.run.return_value = {'ok': False, 'reason': 'review_no_progress',
                                'review_status': 'concern', 'history': []}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'upload', AsyncMock()) as upload:
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        text = loop.declare_message.await_args.args[3]
        self.assertIn('possibile difetto', text)
        self.assertIn('non ha aggiunto modifiche o nuove verifiche', text)
        self.assertIn('nessun artefatto pubblicato', text)
        self.assertNotIn('non è stata completata', text)
        self.assertNotIn('non ha superato build e test', text)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        upload.assert_not_awaited()
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertTrue(turn['stopped_event'].is_set())
        self.assertTrue(turn['stop_ok'])
        self.assertEqual(receipt['reason'], 'review_no_progress')

    async def test_missing_creation_does_not_invent_checks_and_retains_real_prior_checks(self):
        for checked in (False, True):
            with self.subTest(actual_checks=checked), tempfile.TemporaryDirectory() as directory:
                loop, turn, workspace, job = self.job_fixture()
                history = [{'phase': 'source', 'ok': False, 'reason': 'source_creation_required'}]
                if checked:
                    history.insert(0, {'phase': 'check', 'profile': 'rust_build', 'ok': False})
                job.run.return_value = {'ok': False, 'reason': 'correction_limit', 'history': history}
                with patch.object(runtime, 'DeveloperJob', return_value=job), \
                        patch.object(runtime, 'upload', AsyncMock()) as upload:
                    record = Path(directory) / 'job.json'
                    await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
                text = loop.declare_message.await_args.args[3]
                if checked:
                    self.assertIn('non ha superato build e test', text)
                    self.assertNotIn('non sono stati avviati', text)
                else:
                    self.assertIn('sorgente applicativo utilizzabile', text)
                    self.assertIn('Build e test non sono stati avviati', text)
                    self.assertIn('nessun artefatto pubblicato', text)
                self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
                upload.assert_not_awaited()
                self.assertEqual(turn['outcome'], 'fallita')
                self.assertTrue(turn['stopped_event'].is_set())
                self.assertTrue(turn['stop_ok'])
                self.assertEqual(json.loads(record.read_bytes())['reason'], 'correction_limit')

    async def test_correction_limit_does_not_report_failed_checks_when_all_observed_checks_passed(self):
        with tempfile.TemporaryDirectory() as directory:
            loop, turn, workspace, job = self.job_fixture()
            job.run.return_value = {'ok': False, 'reason': 'correction_limit', 'review_status': 'not_started',
                'history': [{'phase': 'check', 'profile': 'rust_build', 'ok': True},
                            {'phase': 'check', 'profile': 'rust_test', 'ok': True}]}
            with patch.object(runtime, 'DeveloperJob', return_value=job), \
                    patch.object(runtime, 'upload', AsyncMock()) as upload:
                record = Path(directory) / 'job.json'
                await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            text = loop.declare_message.await_args.args[3]
            self.assertIn('limite dei tentativi di correzione', text)
            self.assertIn('senza completare la verifica finale', text)
            self.assertNotIn('non ha superato build e test', text)
            self.assertIn('nessun eseguibile verificato', text)
            self.assertEqual(turn['outcome'], 'fallita')
            self.assertEqual(json.loads(record.read_bytes())['reason'], 'correction_limit')
            upload.assert_not_awaited()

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

    async def test_a_model_routed_correction_reads_its_saved_branch_and_continues(self):
        # 0.2.15 native round, 2026-10-24: "I conti tornano, ma per ogni tavolo…" was routed to the
        # project, but the saved branch was read only after keyword openers (ok, correggi…), so the
        # job started an empty project from the correction alone.
        import chat_agent
        import developer_intent
        self.addCleanup(developer_intent.clear_routes)
        original = 'Mi scrivi un programma in Node che conti i confermati per tavolo dal file degli invitati?'
        correction = 'I conti tornano, ma per ogni tavolo voglio il numero dei confermati, non solo i nomi.'
        developer_intent.remember_route(original, {'route': 'develop', 'runtime': 'node', 'graphical': False,
                                                   'desktop': False, 'source': 'model'})
        saved = {'u1': {'id': 'u1', 'role': 'user', 'content': original, 'parentId': None},
                 'a1': {'id': 'a1', 'role': 'assistant', 'content': 'Progetto verificato.', 'parentId': 'u1'}}
        loop = SimpleNamespace(exchange=AsyncMock(return_value=(200, {}, json.dumps(saved).encode())),
                               messages_of=lambda value: value)
        body = {'chat_id': 'fixture-chat', 'user_message': {'id': 'u2', 'role': 'user', 'content': correction,
                                                            'parentId': 'a1'}, 'messages': []}
        self.assertIs(await runtime.active_context(loop, body, {'authorization': 'fixture'}), body)
        body[chat_agent.ROUTE_KEY] = {'route': 'develop', 'runtime': 'node', 'graphical': False, 'desktop': False,
                                      'source': 'model', 'text_sha256': chat_agent.text_sha256(correction)}
        resolved = await runtime.active_context(loop, body, {'authorization': 'fixture'})
        contract = developer_request(resolved)
        self.assertTrue(contract.get('continues'))
        self.assertIn(original, contract['request'])
        self.assertIn(correction, contract['request'])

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
        self.assertEqual([call.args[:2] for call in loop.exchange.await_args_list if call.args[0] == 'DELETE'],
                         [('DELETE', '/api/v1/files/owned-late-publication')])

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


class ActivityRelease(unittest.IsolatedAsyncioTestCase):
    track_activity = Boundaries.track_activity
    job_fixture = Boundaries.job_fixture

    async def test_completion_clears_client_task_after_success_failure_and_first_recovery(self):
        # WebUI completion marks done but only chat:active false clears taskIds.
        client = {'task_ids': [], 'done': False, 'cards': []}
        for succeeds in (True, False, True):
            loop, turn, workspace, job = self.job_fixture()
            client.update(task_ids=['earendel-project-fixture'], done=False, cards=[])
            completions = []
            async def declare(*args, **kwargs):
                client.update(done=True, cards=kwargs['files'])
                completions.append(bool(client['task_ids']))
                return True
            async def exchange(method, route, headers, data, **kwargs):
                if method == 'POST' and json.loads(data).get('type') == 'chat:completion':
                    self.assertFalse(json.loads(data)['data']['done'])
                    return 200, {}, b'true'
                self.assertTrue(job.cancel.is_set(), 'owned job cleanup precedes UI release')
                self.assertTrue(client['done'])
                self.assertIs(loop.ACTIVE[turn['message_id']], turn)
                if method == 'GET':
                    self.assertEqual(route, '/api/tasks/chat/fixture-chat')
                    return 200, {}, b'{"task_ids":[]}'
                self.assertEqual(route, '/api/v1/chats/fixture-chat/messages/fixture-reply/event')
                self.assertEqual(json.loads(data), {'type': 'chat:active', 'data': {'active': False}})
                client['task_ids'] = []
                return 200, {}, b'true'
            loop.declare_message.side_effect = declare
            loop.exchange.side_effect = exchange
            if not succeeds:
                job.run.return_value = {'ok': False, 'reason': 'local_model_timeout', 'history': []}
            with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job), \
                    patch.object(runtime, 'upload', AsyncMock(return_value={'id': 'verified-card'})):
                await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path(directory)/'receipt.json', {})
            self.assertEqual(completions, [True])
            self.assertEqual(client['task_ids'], [])
            self.assertEqual(bool(client['cards']), succeeds)
            self.assertTrue(turn['stop_ok'])
            self.assertEqual(turn['developer_activity_state'], 'released')

    async def test_unpublished_upload_is_deleted_before_inactive_ack(self):
        loop, turn, workspace, job = self.job_fixture(published=False)
        calls = []
        async def exchange(method, route, headers, data, **kwargs):
            if method == 'POST' and json.loads(data).get('type') == 'chat:completion':
                return 200, {}, b'true'
            calls.append((method, route))
            if method == 'DELETE':
                self.assertEqual(route, '/api/v1/files/owned-unpublished')
                return 204, {}, b''
            self.assertEqual(calls[0][0], 'DELETE')
            return (200, {}, b'{"task_ids":[]}') if method == 'GET' else (200, {}, b'true')
        async def upload(*args):
            turn['developer_upload_id'] = 'owned-unpublished'
            return {'id': 'owned-unpublished'}
        loop.exchange.side_effect = exchange
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'upload', side_effect=upload):
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path(directory)/'receipt.json', {})
        self.assertEqual([method for method, _ in calls], ['DELETE', 'GET', 'POST'])
        self.assertFalse(turn['stop_ok'], 'terminal storage ack failed')
        self.assertEqual(turn['developer_activity_error'], 'developer_ui_release_failed')

    async def test_stop_retains_busy_claim_until_inactive_ack(self):
        loop, turn, _, _ = self.job_fixture()
        entered, ack = asyncio.Event(), asyncio.Event()
        original = loop.exchange.side_effect
        async def exchange(method, *args, **kwargs):
            if method == 'POST':
                entered.set()
                await ack.wait()
            return await original(method, *args, **kwargs)
        loop.exchange.side_effect = exchange
        task = asyncio.create_task(runtime.finish_lifecycle(loop, turn))
        turn['task'] = task
        await entered.wait()
        stopping = asyncio.create_task(runtime.stop_owned(turn))
        await asyncio.sleep(0)
        self.assertTrue(loop.turn_busy(turn))
        self.assertFalse(turn['stopped_event'].is_set())
        self.assertFalse(stopping.done())
        self.assertEqual(task.cancelling(), 0)
        ack.set()
        self.assertTrue(await stopping)

    async def test_stop_cannot_interrupt_owned_upload_deletion_before_activity_release(self):
        loop, turn, workspace, job = self.job_fixture(published=False)
        # First card publication fails; the terminal failure message is stored.
        loop.declare_message.side_effect = [False, True]
        entered, deleted = asyncio.Event(), asyncio.Event()
        original = loop.exchange.side_effect
        async def exchange(method, route, headers, data, **kwargs):
            if method == 'DELETE':
                entered.set()
                await deleted.wait()
                return 204, {}, b''
            return await original(method, route, headers, data, **kwargs)
        async def upload(*args):
            turn['developer_upload_id'] = 'owned-cleanup'
            return {'id': 'owned-cleanup'}
        loop.exchange.side_effect = exchange
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'upload', side_effect=upload):
            task = asyncio.create_task(runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace,
                                                         Path(directory)/'receipt.json', {}))
            turn['task'] = task
            await entered.wait()
            stopping = asyncio.create_task(runtime.stop_owned(turn))
            await asyncio.sleep(0)
            self.assertEqual(task.cancelling(), 0)
            self.assertFalse(stopping.done())
            deleted.set()
            self.assertTrue(await stopping)
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertEqual(turn['developer_activity_state'], 'released')

    async def test_other_owned_or_provider_work_never_gets_cleared(self):
        for owned in (True, False):
            with self.subTest(owned=owned):
                loop, turn, _, _ = self.job_fixture()
                if owned:
                    loop.ACTIVE['other'] = {'chat_id': turn['chat_id'], 'task': asyncio.current_task(),
                                            'auth': {'authorization': 'other'}, 'window_id': 'other'}
                else:
                    loop.exchange = AsyncMock(return_value=(200, {}, b'{"task_ids":["real-provider-task"]}'))
                await runtime.finish_lifecycle(loop, turn)
                self.assertTrue(turn['stop_ok'])
                self.assertEqual(turn['developer_activity_state'], 'deferred')
                self.assertFalse(any(call.args[0] == 'POST' for call in loop.exchange.await_args_list))

    async def test_new_same_chat_task_during_query_prevents_inactive(self):
        loop, turn, _, _ = self.job_fixture()
        async def query(*args, **kwargs):
            loop.ACTIVE['other'] = {'chat_id': turn['chat_id'], 'task': asyncio.current_task()}
            return 200, {}, b'{"task_ids":[]}'
        loop.exchange.side_effect = query
        await runtime.finish_lifecycle(loop, turn)
        self.assertEqual(loop.exchange.await_count, 1)
        self.assertEqual(turn['developer_activity_state'], 'deferred')

    async def test_changed_identity_or_claim_cannot_emit_inactive(self):
        changes = ('auth', 'window_id', 'chat_id', 'message_id', 'active', 'task')
        for change in changes:
            with self.subTest(change=change):
                loop, turn, _, _ = self.job_fixture()
                if change == 'active':
                    loop.ACTIVE[turn['message_id']] = dict(turn)
                elif change == 'task':
                    turn['task'] = None
                else:
                    turn[change] = {'authorization': 'other'} if change == 'auth' else 'other'
                await runtime.finish_lifecycle(loop, turn)
                loop.exchange.assert_not_awaited()
                self.assertFalse(turn['stop_ok'])
                self.assertTrue(turn['stopped_event'].is_set())
        loop, turn, _, _ = self.job_fixture()
        async def replaced_during_query(*args, **kwargs):
            loop.ACTIVE[turn['message_id']] = dict(turn)
            return 200, {}, b'{"task_ids":[]}'
        loop.exchange.side_effect = replaced_during_query
        await runtime.finish_lifecycle(loop, turn)
        self.assertEqual(loop.exchange.await_count, 1)
        self.assertFalse(turn['stop_ok'])

    async def test_bad_query_or_event_ack_is_observable_without_false_stop_success(self):
        cases = ((500, b'{}', None), (200, b'{}', None), (200, b'{"task_ids":[1]}', None),
                 (200, b'{"task_ids":[]}', (200, b'false')), (200, b'{"task_ids":[]}', (500, b'true')))
        for status, raw, event in cases:
            with self.subTest(status=status, raw=raw, event=event):
                loop, turn, _, _ = self.job_fixture()
                loop.remember = Mock()
                turn['diagnostics'] = SimpleNamespace(emit=Mock())
                responses = [(status, {}, raw)] + ([(event[0], {}, event[1])] if event else [])
                loop.exchange = AsyncMock(side_effect=responses)
                await runtime.finish_lifecycle(loop, turn)
                self.assertFalse(turn['stop_ok'])
                self.assertEqual(turn['developer_activity_state'], 'failed')
                self.assertEqual(turn['developer_activity_error'], 'developer_ui_release_failed')
                self.assertIn('non è confermata', turn['notice'])
                turn['diagnostics'].emit.assert_called_once_with('stop', stop_acknowledged=False)
                loop.remember.assert_called_once_with(turn)

    async def test_inactive_http_wait_has_bounded_timeout_and_first_recovery(self):
        loop, turn, _, _ = self.job_fixture()
        async def stuck(*args, **kwargs):
            await asyncio.Event().wait()
        loop.exchange.side_effect = stuck
        real_timeout = asyncio.timeout
        started = time.monotonic()
        with patch.object(runtime.asyncio, 'timeout', side_effect=lambda seconds: real_timeout(0.02)):
            await runtime.finish_lifecycle(loop, turn)
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertFalse(turn['stop_ok'])
        loop, turn, _, _ = self.job_fixture()
        await runtime.finish_lifecycle(loop, turn)
        self.assertTrue(turn['stop_ok'])

    async def test_rejected_admission_never_clears_chat_activity(self):
        loop, turn, _, _ = self.job_fixture()
        turn.pop('developer_activity_required')
        await runtime.finish_lifecycle(loop, turn)
        self.assertTrue(turn['stop_ok'])
        self.assertEqual(turn['developer_activity_state'], 'not_started')
        loop.exchange.assert_not_awaited()

    async def test_prestart_stop_event_failure_keeps_cleanup_failure_observable(self):
        loop, turn, _, _ = self.job_fixture()
        loop.trace_finish = Mock()
        loop.exchange = AsyncMock(side_effect=[(200, {}, b'{"task_ids":[]}'), (200, {}, b'false')])
        async def never_started():
            raise AssertionError('generation must not start')
        original = asyncio.create_task(never_started())
        turn['task'] = original
        original.add_done_callback(lambda done: runtime.finish_owned(loop, turn, Path('unwritten.json'), {},
                                                                     turn['chat_id'], turn['message_id'], done))
        with patch.object(runtime, 'private_write', side_effect=OSError('fixture_disk_full')):
            self.assertFalse(await runtime.stop_owned(turn))
        self.assertTrue(original.cancelled())
        self.assertTrue(turn['task'].done())
        self.assertTrue(turn['stopped_event'].is_set())
        self.assertEqual(turn['developer_activity_state'], 'failed')
        self.assertEqual(loop.ACTIVE, {})
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])

    async def test_admission_stop_requires_inactive_event_ack_and_preserves_first_recovery(self):
        from test_developer_admission import fixture_loop, HEADERS
        loop, output = fixture_loop(), Writer()
        entered = asyncio.Event()
        async def lookup(*args):
            entered.set()
            await asyncio.Event().wait()
        loop.exchange = AsyncMock(side_effect=[(200, {}, b'{"task_ids":[]}'), (200, {}, b'false')])
        body = {'id': 'reply', 'chat_id': 'fixture-chat', 'model': 'fixture',
                'user_message': {'id': 'user', 'role': 'user', 'content': 'ok vai', 'parentId': 'prior'}}
        with patch.object(runtime, 'active_context', side_effect=lookup):
            task = asyncio.create_task(runtime.dispatch(loop, output, body, HEADERS, None))
            await entered.wait()
            turn = loop.ACTIVE['reply']
            turn['cancelled'] = True
            self.assertFalse(await runtime.stop_owned(turn))
        self.assertTrue(task.cancelled())
        self.assertEqual(turn['developer_activity_state'], 'failed')
        self.assertEqual(loop.ACTIVE, {})
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        loop, output = fixture_loop(), Writer()
        entered.clear()
        with patch.object(runtime, 'active_context', side_effect=lookup):
            task = asyncio.create_task(runtime.dispatch(loop, output, body, HEADERS, None))
            await entered.wait()
            turn = loop.ACTIVE['reply']
            turn['cancelled'] = True
            self.assertTrue(await runtime.stop_owned(turn))
        self.assertEqual(turn['developer_activity_state'], 'released')


class CachedVerifiedReplay(unittest.IsolatedAsyncioTestCase):
    def cached_fixture(self, directory, retrieval_status=200, retrieved=None, published=True):
        from test_developer_admission import fixture_loop, HEADERS
        payload = b'owned verified zip bytes: sources + executable + tests'
        base = Path(directory).resolve() / 'projects'
        owner = base / hashlib.sha256(b'fixture-owner').hexdigest()[:24]
        records = owner / '.earendel-jobs'
        records.mkdir(parents=True)
        user = {'id': 'cached-user', 'role': 'user', 'content': PROMPT, 'parentId': None}
        body = {'id': 'cached-reply', 'chat_id': 'fixture-chat', 'model': 'fixture', 'user_message': user}
        contract = developer_request(body)
        card = {'type': 'file', 'id': 'cached file/%identity', 'name': 'progetto.zip',
                'size': len(payload), 'content_type': 'application/zip'}
        receipt = {'identity': {'request_sha256': contract['request_sha256'], 'model': 'fixture',
                                'window': HEADERS['x-earendel-window']},
                   'chat_id': body['chat_id'], 'state': 'verified_build', 'workspace_slug': 'owned-project',
                   'user_message_id': user['id'], 'assistant_message_id': body['id'],
                   'user_message_sha256': hashlib.sha256(user['content'].encode()).hexdigest(),
                   'user_parent_id': None, 'file': card, 'sha256': hashlib.sha256(payload).hexdigest(),
                   'launch_observed': False, 'desktop_saved': False}
        record = records / (hashlib.sha256(body['id'].encode()).hexdigest() + '.json')
        runtime.private_write(record, receipt)
        loop = fixture_loop()
        loop.verification = SimpleNamespace(CHAT_MODELS=['fixture'])
        loop.declare_message = AsyncMock(return_value=published)
        async def exchange(method, route, auth, data, **kwargs):
            if method == 'POST' and route == '/api/v1/chats/fixture-chat/messages/cached-reply/event':
                self.assertEqual(auth, {**loop.auth_from(HEADERS), 'content-type': 'application/json'})
                self.assertEqual(json.loads(data), {'type': 'chat:active', 'data': {'active': False}})
                return 200, {}, b'true'
            self.assertEqual(method, 'GET')  # No upload, deletion or new work.
            self.assertEqual(auth, loop.auth_from(HEADERS))
            self.assertIsNone(data)
            if route == '/api/v1/auths/':
                return 200, {}, b'{"id":"fixture-owner"}'
            if route == '/api/tasks':
                return 200, {}, b'{"tasks":[]}'
            if route == '/api/tasks/chat/fixture-chat':
                return 200, {}, b'{"task_ids":[]}'
            self.assertEqual(route, '/api/v1/files/cached%20file%2F%25identity/content')
            return retrieval_status, {}, payload if retrieved is None else retrieved
        loop.exchange = AsyncMock(side_effect=exchange)
        return base, loop, Writer(), body, HEADERS, receipt, record

    async def test_identical_verified_build_replay_retrieves_same_hash_and_card_without_new_work(self):
        with tempfile.TemporaryDirectory() as directory:
            base, loop, output, body, headers, receipt, record = self.cached_fixture(directory)
            original_record = record.read_bytes()
            with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                    patch('developer_workspace.Workspace.run', AsyncMock()) as build, \
                    patch('developer_workspace.Workspace') as workspace, \
                    patch.object(runtime, 'DeveloperJob') as job, \
                    patch.object(runtime, 'run_owned', AsyncMock()) as runner, \
                    patch('developer_jobs.generate_plan', AsyncMock()) as generator:
                for _ in range(2):
                    self.assertTrue(await runtime.dispatch(loop, output, body, headers, None))
                    self.assertEqual(loop.ACTIVE, {})
                workspace.assert_not_called()
                job.assert_not_called()
                build.assert_not_awaited()
                runner.assert_not_awaited()
                generator.assert_not_awaited()
            self.assertEqual(record.read_bytes(), original_record)
            self.assertEqual([value[0] for value in output.values], [200, 200])
            self.assertTrue(all(value[1] == {'status': True, 'chat_id': 'fixture-chat', 'task_ids': []}
                                for value in output.values))
            self.assertEqual(loop.declare_message.await_count, 2)
            for call in loop.declare_message.await_args_list:
                self.assertEqual(call.args[:3], ('fixture-chat', 'cached-reply', loop.auth_from(headers)))
                self.assertIn('già verificato', call.args[3])
                self.assertEqual({key: value for key, value in call.kwargs.items() if key != 'guard'},
                                 {'files': [receipt['file']], 'file_event': True})
                self.assertEqual(call.kwargs['guard']['message_id'], body['id'])
                self.assertEqual(call.kwargs['guard']['auth'], loop.auth_from(headers))
            self.assertEqual(len(loop.exchange.await_args_list), 10)
            self.assertFalse((base / hashlib.sha256(b'fixture-owner').hexdigest()[:24] / 'owned-project').exists())

    async def test_missing_or_mutated_cached_bytes_fail_without_artifact_or_rebuild(self):
        for status, retrieved in ((404, b'not found'), (200, b'mutated zip bytes')):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                base, loop, output, body, headers, receipt, record = self.cached_fixture(directory, status, retrieved)
                original_record = record.read_bytes()
                with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                        patch('developer_workspace.Workspace') as workspace, \
                        patch.object(runtime, 'DeveloperJob') as job, \
                        patch.object(runtime, 'run_owned', AsyncMock()) as runner, \
                        patch('developer_jobs.generate_plan', AsyncMock()) as generator:
                    self.assertTrue(await runtime.dispatch(loop, output, body, headers, None))
                    workspace.assert_not_called()
                    job.assert_not_called()
                    runner.assert_not_awaited()
                    generator.assert_not_awaited()
                self.assertEqual(output.values[-1][0], 409)
                self.assertIn('non è più verificabile', output.values[-1][1]['detail'])
                loop.declare_message.assert_not_awaited()
                self.assertEqual(record.read_bytes(), original_record)
                self.assertEqual(loop.ACTIVE, {})

    async def test_verified_cached_bytes_with_failed_publication_do_not_claim_replay_success(self):
        with tempfile.TemporaryDirectory() as directory:
            base, loop, output, body, headers, receipt, record = self.cached_fixture(directory, published=False)
            original_record = record.read_bytes()
            with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                    patch('developer_workspace.Workspace') as workspace, \
                    patch.object(runtime, 'DeveloperJob') as job:
                self.assertTrue(await runtime.dispatch(loop, output, body, headers, None))
                workspace.assert_not_called()
                job.assert_not_called()
            self.assertEqual(output.values[-1], (409, {'status': False, 'chat_id': 'fixture-chat', 'task_ids': []}))
            self.assertEqual(loop.declare_message.await_args.kwargs['files'], [receipt['file']])
            self.assertEqual(record.read_bytes(), original_record)
            self.assertEqual(loop.ACTIVE, {})


class IncompleteSources(unittest.IsolatedAsyncioTestCase):
    track_activity = Boundaries.track_activity
    job_fixture = Boundaries.job_fixture

    def snapshot(self):
        source = b'fn main() {}\n'
        rows = [{'path': 'main.rs', 'bytes': len(source), 'sha256': hashlib.sha256(source).hexdigest()}]
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as archive:
            archive.writestr('sources/main.rs', source)
            archive.writestr('earendel-report.json', json.dumps({
                'incomplete': True, 'verified_build': False, 'verification': 'incomplete', 'sources': rows}))
        payload = output.getvalue()
        return {'payload': payload, 'sha256': hashlib.sha256(payload).hexdigest(), 'sources': rows}

    def partial_fixture(self, reason='fixture_failure', mismatch=False):
        snapshot = self.snapshot()
        calls = []
        async def exchange(method, route, *args, **kwargs):
            calls.append((method, route))
            if method == 'POST' and route.startswith('/api/v1/files/'):
                self.assertIn(snapshot['payload'], args[1])
                return 200, {}, b'{"id":"owned-partial"}'
            if method == 'GET' and route.endswith('/content'):
                return 200, {}, b'wrong bytes' if mismatch else snapshot['payload']
            return 200, {}, b'{}'
        loop, turn, workspace, job = self.job_fixture(AsyncMock(side_effect=exchange))
        workspace.export_source_zip = Mock(return_value=snapshot)
        workspace.export_zip = Mock(side_effect=AssertionError('Executable export is forbidden'))
        job.run.return_value = {'ok': False, 'reason': reason, 'history': []}
        return loop, turn, workspace, job, snapshot, calls

    async def test_expired_failed_job_exports_only_source_snapshot_and_remains_failed(self):
        loop, turn, workspace, job, snapshot, calls = self.partial_fixture('developer_deadline')
        original_deadline = []
        async def failed_job():
            turn['deadline'] = time.monotonic() - 1
            original_deadline.append(turn['deadline'])
            return {'ok': False, 'reason': 'developer_deadline', 'history': []}
        job.run.side_effect = failed_job
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job):
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        workspace.export_source_zip.assert_called_once_with('developer_deadline')
        workspace.export_zip.assert_not_called()
        self.assertEqual(turn['deadline'], original_deadline[0])
        self.assertEqual(turn['outcome'], 'fallita')
        self.assertEqual(receipt['state'], 'failed')
        self.assertEqual(receipt['reason'], 'developer_deadline')
        self.assertTrue(receipt['partial_export']['incomplete'])
        self.assertEqual(receipt['partial_export']['sha256'], snapshot['sha256'])
        self.assertEqual(receipt['partial_export']['sources'], snapshot['sources'])
        self.assertIn('limite di tempo totale', loop.declare_message.await_args.args[3])
        self.assertIn('archivio incompleto', loop.declare_message.await_args.args[3])
        self.assertEqual(loop.declare_message.await_args.kwargs['files'][0]['name'], 'sorgenti-incompleti.zip')
        self.assertTrue(turn['stop_ok'])
        self.assertFalse(any(method == 'DELETE' for method, _ in calls))
        with zipfile.ZipFile(io.BytesIO(snapshot['payload'])) as archive:
            self.assertEqual(set(archive.namelist()), {'sources/main.rs', 'earendel-report.json'})

    async def test_missing_application_sources_keeps_original_failure_without_upload(self):
        loop, turn, workspace, job, snapshot, calls = self.partial_fixture('correction_limit')
        workspace.export_source_zip.side_effect = ValueError('source_creation_required')
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job):
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        self.assertEqual(receipt['reason'], 'correction_limit')
        self.assertNotIn('partial_export', receipt)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertFalse(any(route.startswith('/api/v1/files/') for _, route in calls))

    async def test_mismatched_uploaded_source_bytes_are_deleted_and_original_reason_retained(self):
        loop, turn, workspace, job, snapshot, calls = self.partial_fixture(mismatch=True)
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job):
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        self.assertEqual(receipt['reason'], 'fixture_failure')
        self.assertNotIn('partial_export', receipt)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertEqual([call for call in calls if call[0] == 'DELETE'],
                         [('DELETE', '/api/v1/files/owned-partial')])
        self.assertFalse(turn.get('developer_published'))

    async def test_source_finalization_timeout_does_not_extend_job_or_hide_failure(self):
        loop, turn, workspace, job, snapshot, calls = self.partial_fixture('local_model_timeout')
        async def declare(*args, **kwargs):
            if kwargs.get('files'):
                await asyncio.Event().wait()
            return True
        loop.declare_message.side_effect = declare
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'SOURCE_FINALIZATION_SECONDS', .02):
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        self.assertEqual(receipt['reason'], 'local_model_timeout')
        self.assertNotIn('partial_export', receipt)
        self.assertIn('La generazione locale non è terminata', loop.declare_message.await_args.args[3])
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertEqual([call for call in calls if call[0] == 'DELETE'],
                         [('DELETE', '/api/v1/files/owned-partial')])

    async def test_unacknowledged_partial_publication_does_not_keep_descriptor_or_file(self):
        loop, turn, workspace, job, snapshot, calls = self.partial_fixture()
        loop.declare_message.side_effect = lambda *args, **kwargs: not bool(kwargs.get('files'))
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job):
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        self.assertEqual(receipt['reason'], 'fixture_failure')
        self.assertNotIn('partial_export', receipt)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertFalse(turn.get('developer_published'))
        self.assertTrue(turn['stop_ok'])
        self.assertEqual([call for call in calls if call[0] == 'DELETE'],
                         [('DELETE', '/api/v1/files/owned-partial')])

    async def test_disk_error_after_partial_ack_clears_attachment_and_owned_file(self):
        loop, turn, workspace, job, snapshot, calls = self.partial_fixture()
        original_write = runtime.private_write
        acknowledgements = []
        def write(path, value):
            if 'partial_export' in value:
                acknowledgements.append(loop.declare_message.await_args.kwargs['files'])
                raise OSError('owned fixture disk failure')
            return original_write(path, value)
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'private_write', side_effect=write):
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        self.assertTrue(acknowledgements[0])
        self.assertEqual(receipt['reason'], 'fixture_failure')
        self.assertNotIn('partial_export', receipt)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertFalse(turn.get('developer_published'))
        self.assertEqual([call for call in calls if call[0] == 'DELETE'],
                         [('DELETE', '/api/v1/files/owned-partial')])

    async def test_late_partial_ack_that_absorbs_timeout_is_not_kept(self):
        loop, turn, workspace, job, snapshot, calls = self.partial_fixture()
        async def declare(*args, **kwargs):
            if kwargs.get('files'):
                try:
                    await asyncio.sleep(1)
                except asyncio.CancelledError:
                    return True
            return True
        loop.declare_message.side_effect = declare
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'SOURCE_FINALIZATION_SECONDS', .02):
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        self.assertEqual(receipt['reason'], 'fixture_failure')
        self.assertNotIn('partial_export', receipt)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertFalse(turn.get('developer_published'))
        self.assertEqual([call for call in calls if call[0] == 'DELETE'],
                         [('DELETE', '/api/v1/files/owned-partial')])

    async def test_slow_receipt_write_cannot_keep_partial_publication_past_limit(self):
        loop, turn, workspace, job, snapshot, calls = self.partial_fixture()
        original_write = runtime.private_write
        def write(path, value):
            if 'partial_export' in value:
                time.sleep(.04)
            return original_write(path, value)
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'DeveloperJob', return_value=job), \
                patch.object(runtime, 'SOURCE_FINALIZATION_SECONDS', .02), \
                patch.object(runtime, 'private_write', side_effect=write):
            record = Path(directory) / 'job.json'
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
            receipt = json.loads(record.read_bytes())
        self.assertEqual(receipt['reason'], 'fixture_failure')
        self.assertNotIn('partial_export', receipt)
        self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
        self.assertFalse(turn.get('developer_published'))
        self.assertEqual([call for call in calls if call[0] == 'DELETE'],
                         [('DELETE', '/api/v1/files/owned-partial')])

    async def test_stop_during_partial_retrieval_or_publication_leaves_no_attachment(self):
        for stage in ('retrieve', 'publish'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as directory:
                loop, turn, workspace, job, snapshot, calls = self.partial_fixture()
                entered = asyncio.Event()
                old_exchange = loop.exchange.side_effect
                async def exchange(method, route, *args, **kwargs):
                    if stage == 'retrieve' and route.endswith('/content'):
                        entered.set()
                        await asyncio.Event().wait()
                    return await old_exchange(method, route, *args, **kwargs)
                loop.exchange.side_effect = exchange
                async def declare(*args, **kwargs):
                    if stage == 'publish' and kwargs.get('files'):
                        entered.set()
                        await asyncio.Event().wait()
                    return True
                loop.declare_message.side_effect = declare
                record = Path(directory) / 'job.json'
                with patch.object(runtime, 'DeveloperJob', return_value=job):
                    task = asyncio.create_task(runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {}))
                    turn['task'] = task
                    await asyncio.wait_for(entered.wait(), 2)
                    turn['cancelled'] = True
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                self.assertEqual(json.loads(record.read_bytes())['state'], 'cancelled')
                self.assertEqual(turn['outcome'], 'annullata')
                self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
                self.assertEqual([call for call in calls if call[0] == 'DELETE'],
                                 [('DELETE', '/api/v1/files/owned-partial')])
                self.assertTrue(turn['stop_ok'])

    def partial_cached_fixture(self, directory, retrieval_status=200, retrieved=None):
        snapshot = self.snapshot()
        base, loop, output, body, headers, receipt, record = CachedVerifiedReplay().cached_fixture(directory)
        card = {**receipt.pop('file'), 'name': 'sorgenti-incompleti.zip', 'size': len(snapshot['payload'])}
        receipt.pop('sha256')
        receipt.update(state='failed', reason='developer_deadline', partial_export={
            'kind': 'source_snapshot', 'incomplete': True, 'file': card,
            'sha256': snapshot['sha256'], 'sources': snapshot['sources']})
        runtime.private_write(record, receipt)
        old_exchange = loop.exchange.side_effect
        async def exchange(method, route, *args, **kwargs):
            if route.endswith('/content'):
                self.assertEqual(method, 'GET')
                return retrieval_status, {}, snapshot['payload'] if retrieved is None else retrieved
            return await old_exchange(method, route, *args, **kwargs)
        loop.exchange.side_effect = exchange
        return base, loop, output, body, headers, receipt, record, card

    async def test_failed_partial_replay_reuses_verified_same_bytes_without_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            base, loop, output, body, headers, receipt, record, card = self.partial_cached_fixture(directory)
            before = record.read_bytes()
            outcomes = []
            loop.remember = lambda turn: outcomes.append(turn.get('outcome'))
            with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                    patch('developer_workspace.Workspace') as workspace, \
                    patch.object(runtime, 'DeveloperJob') as job, \
                    patch.object(runtime, 'run_owned', AsyncMock()) as runner:
                for _ in range(2):
                    self.assertTrue(await runtime.dispatch(loop, output, body, headers, None))
                workspace.assert_not_called(); job.assert_not_called(); runner.assert_not_awaited()
            self.assertEqual(record.read_bytes(), before)
            self.assertEqual(loop.declare_message.await_count, 2)
            self.assertTrue(all(value == 'fallita' for value in outcomes))
            for call in loop.declare_message.await_args_list:
                self.assertEqual(call.kwargs['files'], [card])
                self.assertIn('incompleto', call.args[3])
                self.assertNotIn('già verificato', call.args[3])
            self.assertTrue(all(reply[1]['outcome'] == 'fallita' and reply[1]['incomplete'] for reply in output.values))

    async def test_failed_partial_replay_mismatch_or_missing_file_never_rebuilds_or_republishes(self):
        for status, received in ((200, b'mutated bytes'), (404, b'missing')):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                base, loop, output, body, headers, receipt, record, card = self.partial_cached_fixture(
                    directory, status, received)
                before = record.read_bytes()
                with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                        patch('developer_workspace.Workspace') as workspace, patch.object(runtime, 'DeveloperJob') as job:
                    self.assertTrue(await runtime.dispatch(loop, output, body, headers, None))
                    workspace.assert_not_called(); job.assert_not_called()
                self.assertEqual(output.values[-1][0], 409)
                loop.declare_message.assert_not_awaited()
                self.assertEqual(record.read_bytes(), before)

    async def test_changed_partial_replay_identity_cannot_select_owned_file(self):
        with tempfile.TemporaryDirectory() as directory:
            base, loop, output, body, headers, receipt, record, card = self.partial_cached_fixture(directory)
            body['user_message']['content'] += ' e aggiungi un punteggio'
            with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                    patch('developer_workspace.Workspace') as workspace, patch.object(runtime, 'DeveloperJob') as job:
                self.assertTrue(await runtime.dispatch(loop, output, body, headers, None))
                workspace.assert_not_called(); job.assert_not_called()
            self.assertEqual(output.values[-1][0], 409)
            self.assertFalse(any(call.args[1].endswith('/content') for call in loop.exchange.await_args_list))
            loop.declare_message.assert_not_awaited()

    async def test_cancelled_partial_replay_clears_reply_and_preserves_original_file_receipt(self):
        for stage in ('retrieve', 'publish'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as directory:
                base, loop, output, body, headers, receipt, record, card = self.partial_cached_fixture(directory)
                before = record.read_bytes()
                entered = asyncio.Event()
                old_exchange = loop.exchange.side_effect
                async def exchange(method, route, *args, **kwargs):
                    if stage == 'retrieve' and route.endswith('/content'):
                        entered.set()
                        await asyncio.Event().wait()
                    return await old_exchange(method, route, *args, **kwargs)
                loop.exchange.side_effect = exchange
                async def declare(*args, **kwargs):
                    if stage == 'publish' and kwargs.get('files'):
                        entered.set()
                        await asyncio.Event().wait()
                    return True
                loop.declare_message.side_effect = declare
                with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                        patch('developer_workspace.Workspace') as workspace, patch.object(runtime, 'DeveloperJob') as job:
                    task = asyncio.create_task(runtime.dispatch(loop, output, body, headers, None))
                    await asyncio.wait_for(entered.wait(), 2)
                    loop.ACTIVE[body['id']]['cancelled'] = True
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    workspace.assert_not_called(); job.assert_not_called()
                self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
                self.assertEqual(loop.declare_message.await_args.args[3], loop.CANCELLED)
                self.assertEqual(record.read_bytes(), before)
                self.assertFalse(any(call.args[0] == 'DELETE' or (
                    call.args[0] == 'POST' and call.args[1].startswith('/api/v1/files/'))
                    for call in loop.exchange.await_args_list))
                self.assertEqual(loop.ACTIVE, {})

    async def test_partial_replay_malformed_card_ack_failure_and_timeout_do_not_claim_success(self):
        for failure in ('malformed', 'ack_false', 'timeout'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                base, loop, output, body, headers, receipt, record, card = self.partial_cached_fixture(directory)
                if failure == 'malformed':
                    receipt['partial_export']['file']['name'] = 'different.zip'
                    runtime.private_write(record, receipt)
                elif failure == 'ack_false':
                    loop.declare_message.return_value = False
                else:
                    async def declare(*args, **kwargs):
                        await asyncio.Event().wait()
                    loop.declare_message.side_effect = declare
                before = record.read_bytes()
                with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                        patch.object(runtime, 'SOURCE_FINALIZATION_SECONDS', .02), \
                        patch('developer_workspace.Workspace') as workspace, patch.object(runtime, 'DeveloperJob') as job:
                    self.assertTrue(await runtime.dispatch(loop, output, body, headers, None))
                    workspace.assert_not_called(); job.assert_not_called()
                self.assertEqual(output.values[-1][0], 409)
                self.assertEqual(record.read_bytes(), before)
                self.assertEqual(loop.ACTIVE, {})
                if failure == 'malformed':
                    self.assertFalse(any(call.args[1].endswith('/content') for call in loop.exchange.await_args_list))
                    loop.declare_message.assert_not_awaited()


class WorkspaceBinding(unittest.IsolatedAsyncioTestCase):
    SUPPORT = {'path': 'earendel_macos.rs', 'source_sha256': 'a'*64, 'workspace_sha256': 'b'*64}

    def saved_messages(self):
        return {'first-user': {'id': 'first-user', 'role': 'user', 'content': PROMPT, 'parentId': None},
                'first-reply': {'id': 'first-reply', 'role': 'assistant', 'content': 'prose is not authority', 'parentId': 'first-user'},
                'sibling-user': {'id': 'sibling-user', 'role': 'user', 'content': 'Ciao', 'parentId': 'first-reply'},
                'sibling-reply': {'id': 'sibling-reply', 'role': 'assistant', 'content': 'other branch', 'parentId': 'sibling-user'}}

    def receipt(self, messages, assistant='first-reply', **extra):
        user_id = messages[assistant]['parentId']
        user = messages[user_id]
        return {'identity': {'request_sha256': hashlib.sha256(user['content'].encode()).hexdigest(),
                             'model': 'fixture', 'window': '00000000-0000-0000-0000-000000000000'},
                'chat_id': 'fixture-chat', 'state': 'verified_build', 'workspace_slug': 'owned-snake',
                'user_message_id': user_id, 'assistant_message_id': assistant,
                'user_message_sha256': hashlib.sha256(user['content'].encode()).hexdigest(),
                'user_parent_id': user.get('parentId'), 'host_support': self.SUPPORT.copy(), **extra}

    async def admit(self, directory, messages, user, receipts, extra=None, job_error=None, context_error=None,
                    adopted_support=None):
        from test_developer_admission import fixture_loop, HEADERS
        base = Path(directory).resolve() / 'projects'
        owner = base / hashlib.sha256(b'fixture-owner').hexdigest()[:24]
        records = owner / '.earendel-jobs'
        records.mkdir(parents=True)
        for receipt in receipts:
            runtime.private_write(records / (hashlib.sha256(receipt['assistant_message_id'].encode()).hexdigest()+'.json'), receipt)
        loop, output = fixture_loop(), Writer()
        loop.verification = SimpleNamespace(CHAT_MODELS=['fixture'])
        loop.trace_finish = Mock()
        loop.messages_of = lambda parsed: parsed['chat']['history']['messages']
        loop.declare_message = AsyncMock(return_value=True)
        calls = []
        async def exchange(method, route, headers, data, **kwargs):
            calls.append((method, route))
            if route == '/api/v1/auths/':
                return 200, {}, b'{"id":"fixture-owner"}'
            if route == '/api/tasks':
                return 200, {}, b'{"tasks":[]}'
            if method == 'GET' and route == '/api/v1/chats/fixture-chat':
                return 200, {}, json.dumps({'chat': {'history': {'messages': messages}}}).encode()
            if method == 'POST' and route == '/api/v1/chats/fixture-chat':
                messages.update(json.loads(data)['chat']['history']['messages'])
                return 200, {}, b'{}'
            raise AssertionError((method, route))
        loop.exchange = AsyncMock(side_effect=exchange)
        body = {'id': 'next-reply', 'chat_id': 'fixture-chat', 'model': 'fixture',
                'user_message': user, 'messages': list(messages.values()), **(extra or {})}
        selected = []
        def workspace(root):
            selected.append(root)
            return SimpleNamespace(root=root)
        fake_job = SimpleNamespace(context=Mock(return_value=[], side_effect=context_error), support=adopted_support)
        with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(base)}), \
                patch('developer_workspace.Workspace', side_effect=workspace), \
                patch.object(runtime, 'DeveloperJob', return_value=fake_job, side_effect=job_error) as jobs, \
                patch.object(runtime, 'run_owned', AsyncMock()) as runner:
            await runtime.dispatch(loop, output, body, HEADERS, SimpleNamespace(skill=None))
            turns = runner.await_args.args[2] if runner.await_count else next(iter(loop.ACTIVE.values()), None)
            if turns and turns.get('task'):
                await turns['task']
            kwargs = [call.kwargs for call in jobs.call_args_list]
        record = records / (hashlib.sha256(b'next-reply').hexdigest()+'.json')
        return selected, kwargs, json.loads(record.read_bytes()) if record.exists() else None, output, calls

    async def test_oversized_admission_context_is_explicit_without_generation_or_job_publication(self):
        user = {'id': 'next-user', 'role': 'user', 'content': PROMPT, 'parentId': None}
        messages = {'next-user': user.copy()}
        with tempfile.TemporaryDirectory() as directory:
            selected, jobs, receipt, output, calls = await self.admit(directory, messages, user, [],
                context_error=ValueError('project_context_too_large'))
        self.assertEqual(len(selected), 1)
        self.assertEqual(len(jobs), 1)
        self.assertIsNone(receipt)
        self.assertEqual(output.values[0][0], 400)
        self.assertEqual(output.values[0][1]['reason'], 'project_context_too_large')
        self.assertIn('sorgenti restano invariati', output.values[0][1]['detail'])
        self.assertNotIn(('POST', '/api/v1/chats/fixture-chat'), calls)
        self.assertEqual(messages, {'next-user': user})

    async def test_host_identified_import_is_bound_before_worker_and_running_receipt(self):
        user = {'id': 'next-user', 'role': 'user', 'content': PROMPT, 'parentId': None}
        messages = {'next-user': user.copy()}
        with tempfile.TemporaryDirectory() as directory:
            _, jobs, receipt, output, _ = await self.admit(directory, messages, user, [],
                extra={'host_support': {'path': 'caller-library.rs'}},
                adopted_support={**self.SUPPORT, 'api': 'host documentation'})
        self.assertIsNone(jobs[0]['prepared_support'])
        self.assertEqual(output.values[0][0], 200)
        self.assertEqual(receipt['state'], 'running')
        self.assertEqual(receipt['host_support'], self.SUPPORT)

    async def test_source_preservation_prerequisites_are_explicit_before_chat_or_job_publication(self):
        user = {'id': 'next-user', 'role': 'user', 'parentId': None,
                'content': 'Verifica il backend Node del progetto chiamato readonly. Conserva invariati tutti i sorgenti.'}
        for reason, phrase in [('source_verification_sources_required', 'sorgenti esistenti'),
                               ('source_verification_sql_required', 'migration.sql manca o è vuoto')]:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as directory:
                messages = {}
                _, _, receipt, output, calls = await self.admit(
                    directory, messages, user, [], job_error=ValueError(reason))
                self.assertEqual(output.values[-1][0], 400)
                self.assertEqual(output.values[-1][1]['reason'], reason)
                self.assertIn(phrase, output.values[-1][1]['detail'])
                self.assertEqual(messages, {})
                self.assertIsNone(receipt)
                self.assertFalse(any(method == 'POST' for method, route in calls))
        # Other constructor/binding errors keep their original handling.
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, '^copied_data_changed$'):
                await self.admit(directory, {}, user, [], job_error=ValueError('copied_data_changed'))

    async def test_original_u03_followup_reuses_saved_ancestor_project_without_per_turn_slug(self):
        messages = self.saved_messages()
        user = {'id': 'next-user', 'role': 'user', 'content': 'ok vai e poi metti l eseguibile su desktop', 'parentId': 'first-reply'}
        with tempfile.TemporaryDirectory() as directory:
            roots, jobs, receipt, output, calls = await self.admit(directory, messages, user, [self.receipt(messages)])
        self.assertEqual(roots[0].name, 'owned-snake')
        self.assertEqual(jobs[0]['prepared_support'], self.SUPPORT)
        self.assertEqual(receipt['workspace_slug'], 'owned-snake')
        self.assertEqual(receipt['user_message_id'], 'next-user')
        self.assertEqual(receipt['assistant_message_id'], 'next-reply')
        self.assertEqual(receipt['host_support'], self.SUPPORT)
        self.assertEqual(output.values[-1][0], 200)
        self.assertTrue(all('fixture-chat' in route or route in ('/api/tasks', '/api/v1/auths/') for _, route in calls))

    async def test_a_correction_in_plain_words_reopens_the_chats_project(self):
        # Founder, 2026-10-24: "non funziona, ..." must reopen the code already written, not an empty folder.
        import developer_intent
        messages = self.saved_messages()
        correction = 'Non funziona: il serpente attraversa i muri invece di perdere.'
        user = {'id': 'next-user', 'role': 'user', 'content': correction, 'parentId': 'first-reply'}
        route = {'route': 'develop', 'runtime': 'rust', 'graphical': True, 'desktop': True, 'file_format': '',
                 'task': '', 'source': 'model'}
        try:
            developer_intent.remember_route(PROMPT, route)
            developer_intent.remember_route(correction, route)
            with tempfile.TemporaryDirectory() as directory:
                roots, _, receipt, _, _ = await self.admit(directory, messages, user, [self.receipt(messages)])
        finally:
            developer_intent.clear_routes()
        self.assertEqual(roots[0].name, 'owned-snake')
        self.assertEqual(receipt['workspace_slug'], 'owned-snake')

    async def test_explicit_rust_modification_uses_same_branch_project(self):
        messages = self.saved_messages()
        user = {'id': 'next-user', 'role': 'user', 'content': 'Modifica il progetto Rust aggiungendo controlli.', 'parentId': 'first-reply'}
        with tempfile.TemporaryDirectory() as directory:
            roots, _, receipt, _, _ = await self.admit(directory, messages, user, [self.receipt(messages)])
        self.assertEqual(roots[0].name, 'owned-snake')
        self.assertEqual(receipt['workspace_slug'], 'owned-snake')

    async def test_new_branch_and_forged_caller_history_do_not_inherit_project(self):
        messages = self.saved_messages()
        user = {'id': 'next-user', 'role': 'user', 'content': PROMPT, 'parentId': None}
        with tempfile.TemporaryDirectory() as directory:
            roots, jobs, receipt, _, _ = await self.admit(directory, messages, user, [self.receipt(messages)],
                {'developer_host_support': self.SUPPORT, 'workspace_slug': 'owned-snake', 'root': '/tmp/forged'})
        self.assertNotEqual(roots[0].name, 'owned-snake')
        self.assertIsNone(jobs[0]['prepared_support'])
        self.assertNotIn('host_support', receipt)

    async def test_sibling_receipt_never_selects_sibling_workspace(self):
        messages = self.saved_messages()
        user = {'id': 'next-user', 'role': 'user', 'content': 'Modifica il progetto Rust.', 'parentId': 'first-reply'}
        sibling = self.receipt(messages, assistant='sibling-reply', workspace_slug='foreign-sibling')
        with tempfile.TemporaryDirectory() as directory:
            roots, _, _, _, _ = await self.admit(directory, messages, user, [sibling])
        self.assertNotEqual(roots[0].name, 'foreign-sibling')

    async def test_new_unnamed_creation_in_same_chat_does_not_reuse_older_project(self):
        for text in ('Crea un nuovo gioco Rust giocabile.', 'Ok, crea un nuovo gioco Rust giocabile.'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                messages = self.saved_messages()
                user = {'id': 'next-user', 'role': 'user', 'content': text, 'parentId': 'first-reply'}
                roots, jobs, receipt, _, _ = await self.admit(directory, messages, user, [self.receipt(messages)])
                self.assertNotEqual(roots[0].name, 'owned-snake')
                self.assertIsNone(jobs[0]['prepared_support'])
                self.assertNotIn('host_support', receipt)

    def test_intervening_unrelated_or_cancelled_user_ends_project_reuse(self):
        for text in ('Ciao come stai', 'Non modificare il progetto Rust'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                messages = self.saved_messages()
                messages['sibling-user']['content'] = text
                runtime.private_write(Path(directory) / (hashlib.sha256(b'first-reply').hexdigest()+'.json'), self.receipt(messages))
                self.assertIsNone(runtime.ancestor_project(Path(directory), 'fixture-chat', messages,
                    {'id': 'next-user', 'parentId': 'sibling-reply'}))

    async def test_explicit_new_named_project_selects_owned_new_path_without_old_sdk(self):
        messages = self.saved_messages()
        user = {'id': 'next-user', 'role': 'user', 'content': 'Crea in Rust un progetto chiamato Nuovo.', 'parentId': 'first-reply'}
        with tempfile.TemporaryDirectory() as directory:
            roots, jobs, receipt, _, _ = await self.admit(directory, messages, user, [self.receipt(messages)])
        self.assertEqual(roots[0].name, 'Nuovo')
        self.assertIsNone(jobs[0]['prepared_support'])
        self.assertEqual(receipt['workspace_slug'], 'Nuovo')

    def test_receipt_forgery_changed_saved_user_or_cross_chat_is_rejected(self):
        for changed in ({'chat_id': 'another-chat'}, {'workspace_slug': '../../escape'},
                        {'user_message_id': 'sibling-user'}, {'user_message_sha256': '0'*64},
                        {'user_parent_id': 'foreign'}, {'host_support': {'path': 'earendel_macos.rs'}},
                        {'state': 'invented'}):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as directory:
                messages = self.saved_messages()
                records = Path(directory)
                value = self.receipt(messages, **changed)
                runtime.private_write(records / (hashlib.sha256(b'first-reply').hexdigest()+'.json'), value)
                with self.assertRaisesRegex(ValueError, 'developer_receipt_invalid'):
                    runtime.ancestor_project(records, 'fixture-chat', messages,
                        {'id': 'next-user', 'parentId': 'first-reply'})

    async def test_replay_cannot_rebind_same_assistant_to_different_user_identity(self):
        messages = self.saved_messages()
        previous = self.receipt(messages, assistant_message_id='next-reply')
        current = {'id': 'different-user', 'role': 'user', 'content': PROMPT, 'parentId': None}
        with tempfile.TemporaryDirectory() as directory:
            roots, jobs, receipt, output, _ = await self.admit(directory, messages, current, [previous])
        self.assertEqual(output.values[-1][0], 409)
        self.assertEqual(roots, [])
        self.assertEqual(jobs, [])
        self.assertEqual(receipt['user_message_id'], 'first-user')

    async def test_saved_current_user_parent_cannot_be_forged_to_other_branch(self):
        messages = self.saved_messages()
        messages['next-user'] = {'id': 'next-user', 'role': 'user', 'content': PROMPT, 'parentId': None}
        current = {**messages['next-user'], 'parentId': 'first-reply'}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'developer_turn_mismatch'):
                await self.admit(directory, messages, current, [self.receipt(messages)])

    async def test_admission_retains_saved_sibling_children(self):
        messages = self.saved_messages()
        user = {'id': 'next-user', 'role': 'user', 'content': 'Modifica il progetto Rust.', 'parentId': 'first-reply'}
        messages['next-user'] = {**user, 'childrenIds': ['old-child']}
        messages['old-child'] = {'id': 'old-child', 'role': 'assistant', 'content': 'retained', 'parentId': 'next-user'}
        with tempfile.TemporaryDirectory() as directory:
            await self.admit(directory, messages, user, [self.receipt(messages)])
        self.assertEqual(messages['next-user']['childrenIds'], ['old-child', 'next-reply'])
        self.assertEqual(messages['old-child']['content'], 'retained')

    async def test_assistant_identity_cannot_overwrite_another_saved_user_branch(self):
        messages = self.saved_messages()
        messages['next-reply'] = {'id': 'next-reply', 'role': 'assistant', 'parentId': 'sibling-user'}
        user = {'id': 'next-user', 'role': 'user', 'content': 'Modifica il progetto Rust.', 'parentId': 'first-reply'}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'developer_turn_mismatch'):
                await self.admit(directory, messages, user, [self.receipt(messages)])

    async def test_source_only_followup_has_no_project_admission_or_generation(self):
        from test_developer_admission import fixture_loop, HEADERS
        loop = fixture_loop()
        body = {'id': 'next-reply', 'chat_id': 'fixture-chat', 'user_message': {'id': 'next-user',
                'role': 'user', 'content': 'Crea un file chiamato prova.rs con questo contenuto: fn main() {}',
                'parentId': 'first-reply'}}
        with patch.object(runtime, '_admit', AsyncMock()) as admit:
            self.assertFalse(await runtime.dispatch(loop, Writer(), body, HEADERS, None))
        admit.assert_not_awaited()

    async def test_all_terminal_receipts_preserve_binding_and_sanitized_host_support(self):
        for state in ('verified_build', 'failed', 'cancelled'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as directory:
                loop, turn, workspace, job = Boundaries().job_fixture()
                turn['developer_receipt'] = {'workspace_slug': 'owned-snake', 'user_message_id': 'original-user',
                    'assistant_message_id': 'fixture-reply', 'user_message_sha256': 'c'*64, 'user_parent_id': None}
                job.support = {**self.SUPPORT, 'api': 'not persisted', 'root': '/tmp/forged'}
                if state == 'failed':
                    job.run.return_value = {'ok': False, 'reason': 'fixture_failure', 'history': []}
                elif state == 'cancelled':
                    job.run.side_effect = asyncio.CancelledError()
                record = Path(directory) / 'job.json'
                with patch.object(runtime, 'DeveloperJob', return_value=job) as constructor, \
                        patch.object(runtime, 'upload', AsyncMock(return_value={'id': 'owned-file'})):
                    if state == 'cancelled':
                        with self.assertRaises(asyncio.CancelledError):
                            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
                    else:
                        await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
                value = json.loads(record.read_bytes())
                self.assertEqual(value['state'], state)
                self.assertEqual(value['workspace_slug'], 'owned-snake')
                self.assertEqual(value['user_message_id'], 'original-user')
                self.assertEqual(value['assistant_message_id'], 'fixture-reply')
                self.assertEqual(value['host_support'], self.SUPPORT)
                self.assertEqual(constructor.call_args.kwargs['prepared_support'], None)

    async def test_runtime_passes_bound_sdk_receipt_and_reopen_failure_is_terminal(self):
        for rejected in (False, True):
            with self.subTest(rejected=rejected), tempfile.TemporaryDirectory() as directory:
                loop, turn, workspace, job = Boundaries().job_fixture()
                turn['developer_host_support'] = self.SUPPORT.copy()
                turn['developer_receipt'] = {'workspace_slug': 'owned-snake', 'user_message_id': 'original-user',
                                            'assistant_message_id': 'fixture-reply'}
                job.run.return_value = {'ok': False, 'reason': 'fixture_failure', 'history': []}
                constructor = Mock(side_effect=ValueError('host_support_changed')) if rejected else Mock(return_value=job)
                with patch.object(runtime, 'DeveloperJob', constructor), \
                        patch.object(runtime, 'upload', AsyncMock()) as upload:
                    record = Path(directory) / 'job.json'
                    await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, record, {})
                self.assertEqual(constructor.call_args.kwargs['prepared_support'], self.SUPPORT)
                upload.assert_not_awaited()
                self.assertEqual(turn['outcome'], 'fallita')
                self.assertTrue(turn['stopped_event'].is_set())
                self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
                self.assertEqual(json.loads(record.read_bytes())['host_support'], self.SUPPORT)

    async def test_running_receipt_records_prepared_support_before_generation_notice(self):
        loop, turn, workspace, job = Boundaries().job_fixture()
        turn['developer_receipt'] = {'workspace_slug': 'owned-snake', 'user_message_id': 'original-user',
                                    'assistant_message_id': 'fixture-reply'}
        job.support = {**self.SUPPORT, 'api': 'not persisted'}
        def constructor(*args, **kwargs):
            async def run():
                await kwargs['notify']('Progetto: genero le modifiche.')
                return {'ok': False, 'reason': 'fixture_failure', 'history': []}
            job.run = run
            return job
        writes = []
        with patch.object(runtime, 'DeveloperJob', side_effect=constructor), \
                patch.object(runtime, 'private_write', side_effect=lambda path, value: writes.append(value)):
            await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path('unwritten.json'), {})
        running = next(value for value in writes if value.get('state') == 'running')
        self.assertEqual(running['host_support'], self.SUPPORT)
        self.assertEqual(running['workspace_slug'], 'owned-snake')



class DeliveryWithConcerns(unittest.TestCase):
    def test_a_delivery_with_review_concerns_never_says_verified(self):
        # 2026-10-24: after two review blocks a program that ran on the person's file is delivered with
        # the reviewer's concerns; the message says so and invites a follow-up in the same chat.
        text = runtime.delivery_headline('controlli sui sorgenti e test superati', 'Not delivered. Verified problems:\n- totals')
        self.assertIn('Consegnato con riserve', text)
        self.assertIn('totals', text)
        self.assertIn('scrivimelo qui', text)
        self.assertNotIn('verificato', text)
        passed = {'state': 'observed_pass', 'reason': None, 'detail': ''}
        self.assertNotIn('verificato', runtime.delivery_headline('controlli sui sorgenti e test superati',
                                                                 'Not delivered. Verified problems:\n- totals', passed))
        self.assertEqual(runtime.delivery_headline('build e test superati', None, passed),
                         'Progetto verificato: build e test superati.')
        # 0.3.1: without the checker's observed pass there is no "verificato" either.
        self.assertIn('Consegnato con riserve', runtime.delivery_headline('build e test superati', None))


if __name__ == '__main__':
    unittest.main()
