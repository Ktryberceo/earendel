"""REA admission/receipt integration; no CLI, model, target or native app runs."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_runtime as runtime
from developer_sessions import ProjectSessions
from rea_intent import rea_request
from task_loop import turn_busy
from test_developer_admission import fixture_loop, HEADERS, Writer


class ReaRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self, directory):
        root = Path(directory).resolve()
        base, source = root / 'projects', root / 'original'
        source.mkdir()
        (source / 'main.cjs').write_text('exports.normalize = input => String(input).trim();\n')
        controller = ProjectSessions(base, root / 'unused-native-key')
        imported = controller.import_selected('fixture-owner', HEADERS['x-earendel-window'], str(source))
        project = imported['project_id']
        messages, requests = {}, []
        loop = fixture_loop()
        loop.verification = SimpleNamespace(CHAT_MODELS=['fixture'])
        loop.trace_finish = Mock()
        loop.messages_of = lambda parsed: parsed['chat']['history']['messages']
        async def exchange(method, route, auth, data, **kwargs):
            self.assertEqual(auth.get('authorization'), HEADERS['authorization'])
            requests.append((method, route))
            if method == 'GET' and route == '/api/v1/auths/':
                return 200, {}, b'{"id":"fixture-owner"}'
            if method == 'GET' and route == '/api/tasks':
                return 200, {}, b'{"tasks":[]}'
            if method == 'GET' and route == '/api/tasks/chat/fixture-chat':
                return 200, {}, b'{"task_ids":[]}'
            if method == 'GET' and route == '/api/v1/chats/fixture-chat':
                return 200, {}, json.dumps({'chat': {'history': {'messages': messages}}}).encode()
            if method == 'POST' and route == '/api/v1/chats/fixture-chat':
                messages.update(json.loads(data)['chat']['history']['messages'])
                return 200, {}, b'{}'
            if method == 'POST' and route.endswith('/event'):
                self.assertEqual(json.loads(data), {'type': 'chat:active', 'data': {'active': False}})
                return 200, {}, b'true'
            raise AssertionError((method, route))
        loop.exchange = AsyncMock(side_effect=exchange)
        body = self.body(project)
        return SimpleNamespace(root=root, base=base, source=source, controller=controller,
                               project=project, messages=messages, loop=loop, body=body,
                               requests=requests, output=Writer())

    def body(self, project, *, user='user', reply='reply', parent=None):
        return {'id': reply, 'chat_id': 'fixture-chat', 'model': 'fixture',
                'user_message': {'id': user, 'role': 'user', 'parentId': parent,
                    'content': f'Analizza staticamente il progetto {project}: spiega normalize con riferimenti.'}}

    async def admit(self, fixture, *, body=None, runner=None):
        captured = []
        async def owned(loop, body, turn, workspace, record, identity, *, presence_penalty=None, thinking=None, explanation_mode='named-review-wrapper-v1'):
            self.assertEqual(presence_penalty, 0)
            self.assertIs(thinking, False)  # Explicit37 host Light policy; body cannot enable it.
            self.assertEqual(explanation_mode, 'aggregate-eight-reviews-v1')
            turn['developer_started'] = True
            captured.append((body, turn, workspace, record, identity))
            turn['developer_terminal_ack'] = True
            await runtime.finish_lifecycle(loop, turn)
        runner = runner or AsyncMock(side_effect=owned)
        with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(fixture.base)}), \
                patch('developer_sessions.sessions', return_value=fixture.controller), \
                patch.object(runtime, 'DeveloperJob', side_effect=AssertionError('REA must not create DeveloperJob')), \
                patch.object(fixture.controller, 'stop_project', side_effect=AssertionError('REA must not touch preview')), \
                patch('rea_job.run_owned', runner):
            handled = await runtime.dispatch(fixture.loop, fixture.output, body or fixture.body,
                                             HEADERS, SimpleNamespace(skill=None))
            turn = fixture.loop.ACTIVE.get((body or fixture.body)['id'])
            if turn and turn.get('task'):
                await turn['task']
                await asyncio.sleep(0)  # The existing finish_owned callback releases the claim.
        return handled, captured, runner

    async def test_unauthenticated_request_never_reads_import_or_creates_workspace(self):
        loop, output = fixture_loop(), Writer()
        with patch('developer_sessions.sessions') as sessions, \
                patch('developer_workspace.Workspace') as workspace, \
                patch.object(runtime, 'DeveloperJob') as job:
            handled = await runtime.dispatch(loop, output, self.body('progetto-0123456789ab'), {}, None)
        self.assertTrue(handled)
        self.assertEqual(output.values[0][0], 403)
        sessions.assert_not_called(); workspace.assert_not_called(); job.assert_not_called()

    async def test_owned_import_routes_to_analysis_only_and_preserves_original_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = self.fixture(directory)
            original = (fixture.source / 'main.cjs').read_bytes()
            handled, captured, runner = await self.admit(fixture)
            self.assertTrue(handled)
            self.assertEqual(fixture.output.values[0][0], 200)
            runner.assert_awaited_once()
            _, turn, workspace, record, _ = captured[0]
            self.assertEqual(workspace.root.name, fixture.project)
            self.assertEqual(turn['developer_contract']['skill_id'], 'rea.static.feature')
            self.assertEqual(turn['rea_import_receipt']['files'][0]['sha256'], hashlib.sha256(original).hexdigest())
            self.assertEqual(json.loads(record.read_bytes())['workspace_slug'], fixture.project)
            self.assertTrue(turn['stop_ok'])
            self.assertEqual(fixture.loop.ACTIVE, {})
            self.assertEqual((fixture.source / 'main.cjs').read_bytes(), original)
            self.assertFalse((fixture.root / 'unused-native-key').exists())

    async def test_missing_project_and_wrong_owner_fail_without_creating_target(self):
        for variant in ('missing', 'wrong-owner'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as directory:
                fixture = self.fixture(directory)
                slug = 'progetto-ffffffffffff' if variant == 'missing' else fixture.project
                owner = fixture.base / hashlib.sha256(b'fixture-owner').hexdigest()[:24]
                if variant == 'wrong-owner':
                    receipt_path = owner / slug / '.earendel/import.json'
                    imported = json.loads(receipt_path.read_bytes())
                    imported['owner'] = hashlib.sha256(b'another-user').hexdigest()
                    receipt_path.write_text(json.dumps(imported))
                before = {p.relative_to(owner).as_posix() for p in owner.rglob('*') if p.is_dir()}
                handled, captured, runner = await self.admit(fixture, body=self.body(slug))
                self.assertTrue(handled)
                self.assertEqual(fixture.output.values[0][0], 403)
                self.assertEqual(fixture.output.values[0][1]['reason'], 'project_owner_mismatch')
                self.assertEqual(captured, [])
                runner.assert_not_awaited()
                after = {p.relative_to(owner).as_posix() for p in owner.rglob('*') if p.is_dir()}
                self.assertEqual(after - before, {'.earendel-jobs'})
                if variant == 'missing':
                    self.assertFalse((owner / slug).exists())

    async def test_second_analysis_on_saved_branch_never_consults_ancestor_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = self.fixture(directory)
            fixture.messages.update({
                'first-user': {'id': 'first-user', 'role': 'user', 'parentId': None,
                               'content': fixture.body['user_message']['content']},
                'first-reply': {'id': 'first-reply', 'role': 'assistant', 'parentId': 'first-user',
                                'content': 'Analisi statica già verificata.'}})
            body = self.body(fixture.project, parent='first-reply')
            with patch.object(runtime, 'ancestor_project', side_effect=AssertionError('REA cannot inherit authority')):
                handled, captured, _ = await self.admit(fixture, body=body)
            self.assertTrue(handled)
            self.assertEqual(len(captured), 1)
            self.assertIsNone(captured[0][1]['developer_host_support'])

    async def test_verified_analysis_duplicate_retrieves_same_hash_without_new_job(self):
        for corrupt in (False, True):
            with self.subTest(corrupt=corrupt), tempfile.TemporaryDirectory() as directory:
                fixture = self.fixture(directory)
                owner = fixture.base / hashlib.sha256(b'fixture-owner').hexdigest()[:24]
                records = owner / '.earendel-jobs'
                records.mkdir()
                record = records / (hashlib.sha256(b'reply').hexdigest() + '.json')
                contract = rea_request(fixture.body)
                payload = b'fixture verified report bytes'
                card = {'type': 'file', 'id': 'rea file/%identity', 'name': 'analisi-rea-fixture.zip',
                        'size': len(payload), 'content_type': 'application/zip'}
                receipt = {'identity': {'request_sha256': contract['request_sha256'], 'model': 'fixture',
                    'window': HEADERS['x-earendel-window']}, 'chat_id': 'fixture-chat',
                    'state': 'verified_analysis', 'capability': 'rea.static.feature',
                    'workspace_slug': fixture.project, 'user_message_id': 'user', 'assistant_message_id': 'reply',
                    'user_message_sha256': hashlib.sha256(contract['request'].encode()).hexdigest(),
                    'user_parent_id': None, 'file': card, 'sha256': hashlib.sha256(payload).hexdigest()}
                runtime.private_write(record, receipt)
                before = record.read_bytes()
                original = fixture.loop.exchange.side_effect
                async def exchange(method, route, *args, **kwargs):
                    if route == '/api/v1/files/rea%20file%2F%25identity/content':
                        self.assertEqual(method, 'GET')
                        return 200, {}, b'wrong bytes' if corrupt else payload
                    return await original(method, route, *args, **kwargs)
                fixture.loop.exchange.side_effect = exchange
                with patch.object(fixture.controller, '_project', side_effect=AssertionError('Replay must not analyze')):
                    handled, captured, runner = await self.admit(fixture)
                self.assertTrue(handled)
                self.assertEqual(captured, [])
                runner.assert_not_awaited()
                self.assertEqual(record.read_bytes(), before)
                self.assertEqual(fixture.output.values[0][0], 409 if corrupt else 200)
                if corrupt:
                    fixture.loop.declare_message.assert_not_awaited()
                else:
                    self.assertEqual(fixture.loop.declare_message.await_args.kwargs['files'], [card])
                    self.assertIn('Analisi statica già verificata', fixture.loop.declare_message.await_args.args[3])

    async def test_metadata_assistant_and_target_quotes_do_not_admit_a_job(self):
        loop = fixture_loop()
        prompt = self.body('progetto-0123456789ab')['user_message']['content']
        for current in ('Ciao', 'Spiegami cosa offre REA', '"' + prompt + '"', '> ' + prompt):
            with self.subTest(current=current), patch.object(runtime, '_admit', AsyncMock()) as admit:
                body = {'id': 'reply', 'chat_id': 'fixture-chat', 'model': 'fixture', 'user_message': current,
                        'metadata': {'rea_request': prompt}, 'messages': [{'role': 'assistant', 'content': prompt}]}
                self.assertFalse(await runtime.dispatch(loop, Writer(), body, HEADERS, None))
                admit.assert_not_awaited()
                self.assertEqual(loop.ACTIVE, {})

    async def test_invalid_static_input_stays_on_error_route_without_developer_admission(self):
        for suffix, reason in (('', 'feature_not_found'), ('esegui il target', 'unsupported_target')):
            with self.subTest(reason=reason):
                loop, output = fixture_loop(), Writer()
                text = 'Analizza staticamente il progetto progetto-0123456789ab: ' + suffix
                with patch.object(runtime, '_admit', AsyncMock()) as admit, \
                        patch.object(runtime, 'DeveloperJob') as developer:
                    self.assertTrue(await runtime.dispatch(loop, output,
                        {'id': 'reply', 'user_message': text}, HEADERS, None))
                self.assertEqual(output.values[0][0], 400)
                self.assertEqual(output.values[0][1]['reason'], reason)
                admit.assert_not_awaited(); developer.assert_not_called()
                self.assertEqual(loop.ACTIVE, {})

    async def test_stop_during_admission_releases_claim_and_first_new_request_is_admitted(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = self.fixture(directory)
            entered = asyncio.Event()
            original = fixture.loop.exchange.side_effect
            async def waiting(method, route, *args, **kwargs):
                if route == '/api/v1/auths/':
                    entered.set()
                    await asyncio.Event().wait()
                return await original(method, route, *args, **kwargs)
            fixture.loop.exchange.side_effect = waiting
            with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(fixture.base)}), \
                    patch('developer_sessions.sessions', return_value=fixture.controller), \
                    patch('rea_job.run_owned', AsyncMock()) as runner:
                task = asyncio.create_task(runtime.dispatch(fixture.loop, fixture.output,
                    fixture.body, HEADERS, SimpleNamespace(skill=None)))
                await entered.wait()
                turn = fixture.loop.ACTIVE['reply']
                turn['cancelled'] = True
                self.assertTrue(await runtime.stop_owned(turn))
                self.assertTrue(task.cancelled())
                self.assertEqual(fixture.loop.ACTIVE, {})
                runner.assert_not_awaited()
            fixture.loop.exchange.side_effect = original
            handled, captured, runner = await self.admit(fixture,
                body=self.body(fixture.project, user='recovery-user', reply='recovery-reply'))
            self.assertTrue(handled)
            runner.assert_awaited_once()
            self.assertEqual(len(captured), 1)
            self.assertTrue(captured[0][1]['stop_ok'])

    async def test_unconfirmed_cleanup_retains_busy_claim_until_owned_retry_confirms(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = self.fixture(directory)
            loop = fixture.loop
            loop.turn_busy = turn_busy
            _, turn = loop.begin_turn('blocked-reply', 'fixture-chat', HEADERS)
            turn.update(developer_contract=rea_request(fixture.body), developer_started=True,
                        developer_activity_required=True, developer_terminal_ack=True,
                        rea_cleanup_blocked=True, rea_loop=loop)
            turn['developer_activity_binding'] = runtime._activity_identity(turn)
            async def completed():
                return None
            done = asyncio.create_task(completed())
            await done
            turn['task'] = done
            record = fixture.root / 'blocked.json'
            runtime.private_write(record, {'capability': 'rea.static.feature', 'cleanup_unconfirmed': True})
            turn['rea_record_path'] = str(record)
            job = SimpleNamespace(cleanup_ok=False, close=AsyncMock(side_effect=ValueError('cleanup_unconfirmed')))
            turn['developer_job'] = job
            await runtime.finish_lifecycle(loop, turn, clean=False)
            self.assertFalse(turn['stop_ok'])
            loop.exchange.assert_not_awaited()
            runtime.finish_owned(loop, turn, record, {}, 'fixture-chat', 'blocked-reply', done)
            self.assertIs(loop.ACTIVE['blocked-reply'], turn)
            self.assertTrue(loop.turn_busy(turn))
            with patch.object(runtime, '_admit', AsyncMock()) as admit:
                self.assertTrue(await runtime.dispatch(loop, fixture.output, fixture.body,
                    HEADERS, SimpleNamespace(skill=None)))
                self.assertEqual(fixture.output.values[0][0], 409)
                admit.assert_not_awaited()
            self.assertFalse(await runtime.stop_owned(turn))
            self.assertTrue(turn['rea_cleanup_blocked'])
            self.assertTrue(json.loads(record.read_bytes())['cleanup_unconfirmed'])
            async def confirmed():
                job.cleanup_ok = True
            job.close.side_effect = confirmed
            self.assertTrue(await runtime.stop_owned(turn))
            self.assertFalse(turn['rea_cleanup_blocked'])
            self.assertNotIn('blocked-reply', loop.ACTIVE)
            self.assertFalse(json.loads(record.read_bytes())['cleanup_unconfirmed'])
            self.assertEqual(turn['developer_activity_state'], 'released')
            handled, captured, _ = await self.admit(fixture,
                body=self.body(fixture.project, user='recovered-user', reply='recovered-reply'))
            self.assertTrue(handled)
            self.assertEqual(len(captured), 1)

    async def test_cleanup_marker_after_backend_restart_prevents_new_analysis(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = self.fixture(directory)
            owner = fixture.base / hashlib.sha256(b'fixture-owner').hexdigest()[:24]
            records = owner / '.earendel-jobs'
            records.mkdir()
            runtime.private_write(records / 'previous-job.json', {
                'capability': 'rea.static.feature', 'state': 'failed',
                'reason': 'cleanup_unconfirmed', 'cleanup_unconfirmed': True})
            self.assertEqual(fixture.loop.ACTIVE, {})
            with patch.object(fixture.controller, '_project', side_effect=AssertionError('No new analysis before cleanup')):
                handled, captured, runner = await self.admit(fixture)
            self.assertTrue(handled)
            self.assertEqual(fixture.output.values[0][0], 409)
            self.assertEqual(fixture.output.values[0][1]['reason'], 'cleanup_unconfirmed')
            self.assertEqual(captured, [])
            runner.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()
