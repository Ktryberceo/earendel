import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import importlib.util
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import task_loop

spec = importlib.util.spec_from_file_location('pin', ROOT / 'scripts/pin-chat-models.py')
pin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pin)


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_auxiliary_generations_stay_off_on_existing_chats(self):
        body = {'chat_id': 'existing', 'messages': [{'role': 'user', 'content': 'Ciao'}],
                'background_tasks': {'title_generation': True, 'follow_up_generation': True,
                                     'tags_generation': True}}
        prepared = json.loads(task_loop.prepare_completion(json.dumps(body).encode()))
        self.assertEqual(prepared['background_tasks'], {
            'title_generation': False, 'follow_up_generation': False, 'tags_generation': False})

    async def test_filter_never_prefills_a_stream_and_finishes_with_matching_output(self):
        namespace, events = {}, []
        exec(compile(pin.budget_source(), 'bundle-filter', 'exec'), namespace)
        filt = namespace['Filter']()
        body = {'messages': [{'role': 'user', 'content': '(3 + 9) * 4 / 2'}]}
        await filt.inlet(body, __event_emitter__=events.append)
        self.assertEqual(events, [])
        body['messages'].append({'role': 'assistant', 'content': '999', 'output': []})
        await filt.outlet(body, __event_emitter__=events.append)
        answer = body['messages'][-1]
        # Several operations are shown with their steps (S4 row 7, 2026-10-29).
        shown = 'Passaggi:\n- 3 + 9 = 12\n- 12 × 4 = 48\n- 48 ÷ 2 = 24\n\nRisultato: 24'
        self.assertEqual(answer['content'], shown)
        self.assertEqual(answer['output'][0]['content'][0]['text'], shown)
        self.assertEqual(events[-1]['data']['output'], answer['output'])
        self.assertTrue(events[-1]['data']['done'])

    async def test_calculation_does_not_start_search_or_memory(self):
        from reasoning import apply_request
        body = {'messages': [{'role': 'user', 'content': '17 * 23'}],
                'features': {'web_search': True, 'memory': True}, 'tool_ids': ['file']}
        apply_request(body)
        self.assertFalse(body['features']['web_search'])
        self.assertFalse(body['features']['memory'])
        self.assertEqual(body['tool_ids'], [])

    async def test_replacement_is_saved_and_sent_to_the_window(self):
        calls = []
        async def exchange(method, path, headers, body, **kwargs):
            calls.append((method, path, json.loads(body) if body else None))
            if method == 'GET':
                return 200, {}, json.dumps({'chat': {'history': {'messages': {
                    'reply': {'content': '', 'done': False, 'output': [{'wrong': True}]}
                }}}}).encode()
            return 200, {}, b'true'
        with patch.object(task_loop, 'exchange', exchange):
            self.assertTrue(await task_loop.declare_message('chat', 'reply', {}, '391'))
        saved = calls[1][2]['chat']['history']['messages']['reply']
        self.assertEqual(saved['content'], '391')
        self.assertEqual(saved['output'][0]['content'][0]['text'], '391')
        self.assertTrue(saved['done'])
        self.assertEqual(calls[2][1], '/api/v1/chats/chat/messages/reply/event')
        self.assertEqual(calls[2][2], {'type': 'chat:completion', 'data': {
            'content': '391', 'output': saved['output'], 'done': True}})

    async def test_correct_calculation_is_published_after_provider_shutdown(self):
        calls = []
        async def stop(turn):
            calls.append('stop')
            return True
        async def declare(*args):
            calls.append('publish')
            return True
        turn = {'kind': 'calculation'}
        with patch.object(task_loop, 'stop_provider', stop), patch.object(task_loop, 'declare_message', declare):
            await task_loop.apply_decision(turn, {}, 'chat', 'reply', {'content': '391'},
                {'text': '391', 'outcome': 'risposta', 'accept': True, 'replaced': False})
        self.assertEqual(calls, ['stop', 'publish'])
        self.assertEqual(turn['outcome'], 'risposta')

    async def test_refused_save_does_not_emit_success(self):
        calls = []
        async def exchange(*args, **kwargs):
            calls.append(args)
            return 401, {}, b'{}'
        with patch.object(task_loop, 'exchange', exchange):
            self.assertFalse(await task_loop.declare_message('chat', 'reply', {}, '391'))
        self.assertEqual(len(calls), 1)

    async def test_ordinary_final_response_remounts_text_and_preserves_tool_receipts(self):
        # Captured 0.11.4 event shape: a final output with the same msg_* ID
        # as streaming stays blank natively; a new final block ID renders it.
        original = [
            {'type': 'reasoning', 'id': 'reason', 'summary': []},
            {'type': 'function_call', 'id': 'call', 'call_id': 'tool-1', 'name': 'lookup'},
            {'type': 'function_call_output', 'call_id': 'tool-1', 'output': 'result'},
            {'type': 'message', 'id': 'msg_stream', 'status': 'completed',
             'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'TRACE-OK'}]},
        ]
        chat = {'history': {'messages': {'reply': {'content': 'TRACE-OK', 'done': True,
                'output': original, 'files': [{'id': 'existing'}], 'usage': {'total_tokens': 7}}}}}
        events, stops = [], []
        async def exchange(method, path, headers, body, **kwargs):
            if method == 'GET':
                return 200, {}, json.dumps({'chat': chat}).encode()
            payload = json.loads(body)
            if path.endswith('/event'):
                events.append(payload)
            else:
                chat.update(payload['chat'])
            return 200, {}, b'true'
        async def stop(turn):
            stops.append('stop')
            return True
        decision = {'text': 'TRACE-OK', 'outcome': 'risposta', 'accept': True, 'replaced': False}
        with patch.object(task_loop, 'exchange', exchange), patch.object(task_loop, 'stop_provider', stop):
            turn = {'kind': 'ordinary'}
            self.assertTrue(await task_loop.apply_decision(turn, {}, 'chat', 'reply',
                chat['history']['messages']['reply'], decision))
            saved = chat['history']['messages']['reply']
            self.assertEqual(saved['output'][:3], original[:3])
            self.assertEqual(saved['output'][3]['content'], original[3]['content'])
            self.assertEqual(saved['output'][3]['id'], 'reply:final:3')
            self.assertEqual(saved['files'], [{'id': 'existing'}])
            self.assertEqual(saved['usage'], {'total_tokens': 7})
            self.assertEqual(events[0]['data']['output'], saved['output'])
            self.assertEqual(stops, ['stop'])
            self.assertEqual(len(events), 1)
            # Re-publication has stable IDs and never appends another message.
            await task_loop.declare_message('chat', 'reply', {}, 'TRACE-OK', preserve_output=True)
            self.assertEqual(events[1], events[0])
            self.assertEqual(list(chat['history']['messages']), ['reply'])

    async def test_stop_wins_over_final_response_and_publication_errors_fail(self):
        from unittest.mock import AsyncMock
        decision = {'text': 'OK', 'outcome': 'risposta', 'accept': True}
        for cancelled, published in ((True, True), (False, False)):
            turn = {'kind': 'ordinary'}
            async def stop(turn):
                turn['cancelled'] = cancelled
                return True
            emit = AsyncMock(return_value=published)
            with patch.object(task_loop, 'stop_provider', stop), patch.object(task_loop, 'declare_message', emit):
                self.assertFalse(await task_loop.apply_decision(turn, {}, 'chat', 'reply',
                    {'content': 'OK'}, decision))
            if cancelled:
                emit.assert_not_awaited()
            else:
                self.assertEqual(turn['outcome'], 'fallita')


class FirstLaunchTests(unittest.TestCase):
    def test_only_installed_chat_models_are_enabled(self):
        calls, models = [], []
        def request(method, url, body=None, *args, **kwargs):
            calls.append((url, body))
            if url.endswith('/models/all'):
                return 200, []
            return 200, {'data': [{'id': 'qwen3.5:9b'}]}
        from contextlib import ExitStack
        with ExitStack() as stack:
            for name in ('ensure_file_tool', 'ensure_vision_filter', 'ensure_budget_filter',
                         'ensure_retrieval_config', 'enable_memory', 'retire_saved_model',
                         'prefer_full_file_context', 'ensure_titles', 'ensure_suggestions'):
                stack.enter_context(patch.object(pin, name, return_value=True))
            stack.enter_context(patch('chat_context.apply_chat_context'))
            stack.enter_context(patch.object(pin, 'EMAIL', 'test'))
            stack.enter_context(patch.object(pin, 'PASSWORD', 'test'))
            stack.enter_context(patch.object(pin, 'sign_in', return_value='test'))
            stack.enter_context(patch.object(pin, 'ollama_names', return_value=['qwen3.5:9b', 'qwen3-vl:8b']))
            stack.enter_context(patch.object(pin, 'request', side_effect=request))
            stack.enter_context(patch.object(pin, 'ensure', side_effect=lambda t,e,n,a,f: models.append((n,a))))
            self.assertEqual(pin.main(), 0)
        config = next(body for url,body in calls if url.endswith('/configs/models'))
        self.assertEqual(config['DEFAULT_PINNED_MODELS'], 'qwen3.5:9b')
        self.assertEqual([name for name, active in models if active], ['qwen3.5:9b'])

    def test_heavy_is_the_default_whenever_it_is_listed(self):
        # Installed, or listed by the embedded engine while it downloads (a stand-in answers with a
        # note until Heavy is on disk): Heavy is the default; Light only while Heavy is absent.
        for names, default in ((['qwen3.5:9b', 'qwen3.6:35b-coding'], 'qwen3.6:35b-coding'),
                               (['qwen3.5:9b', 'qwen3.8:27b'], 'qwen3.5:9b')):
            calls = []
            def request(method, url, body=None, *args, **kwargs):
                calls.append((url, body))
                return (200, []) if url.endswith('/models/all') else (200, {'data': []})
            from contextlib import ExitStack
            with ExitStack() as stack:
                for name in ('ensure_file_tool', 'ensure_vision_filter', 'ensure_budget_filter',
                             'ensure_retrieval_config', 'enable_memory', 'retire_saved_model',
                             'prefer_full_file_context', 'ensure_titles', 'ensure_suggestions'):
                    stack.enter_context(patch.object(pin, name, return_value=True))
                stack.enter_context(patch('chat_context.apply_chat_context'))
                stack.enter_context(patch.object(pin, 'EMAIL', 'test'))
                stack.enter_context(patch.object(pin, 'PASSWORD', 'test'))
                stack.enter_context(patch.object(pin, 'sign_in', return_value='test'))
                stack.enter_context(patch.object(pin, 'ollama_names', return_value=names))
                stack.enter_context(patch.object(pin, 'request', side_effect=request))
                stack.enter_context(patch.object(pin, 'ensure', return_value=None))
                self.assertEqual(pin.main(), 0)
            config = next(body for url, body in calls if url.endswith('/configs/models'))
            self.assertEqual(config['DEFAULT_MODELS'], default)

    def test_small_context_rejects_unique_oversized_prompt(self):
        with patch.object(pin, 'CHAT_NUM_CTX', 8192):
            namespace = {}
            exec(compile(pin.budget_source(), 'bundle-filter', 'exec'), namespace)
        with self.assertRaises(ValueError):
            namespace['fit_messages']([{'role': 'user', 'content': 'x' * 6000}])

    def test_no_configured_context_is_below_256k(self):
        # Founder decision 2026-10-29: "256k è il minimo per ogni servizio" (chat and projects).
        import chat_context, context_budget, developer_tools
        for name, table in (('chat_context', chat_context.MODEL_NUM_CTX), ('context_budget', context_budget.MODEL_NUM_CTX),
                            ('developer_tools', developer_tools.MODEL_NUM_CTX)):
            for model in chat_context.CHAT_MODELS:
                if name == 'context_budget' and model == 'qwen3.5:9b':
                    # 2026-11-25, founder: Light is Qwen3.5 4B served at 32K (engine catalog.rs LIGHT_CTX);
                    # the chat's prompt budget follows what the engine serves.
                    self.assertEqual(table[model], 32768)
                    continue
                self.assertGreaterEqual(table.get(model, 0), 262144, f'{name}: {model}')

    def test_every_model_chats_at_256k(self):
        # 2026-10-29, founder: "256k è il minimo per ogni servizio" (Heavy measured, Light and Medium fit).
        for model in ('qwen3.6:35b-coding', 'qwen3.5:9b', 'qwen3.8:27b'):
            self.assertEqual(pin.model_body(model, True, False)['params']['num_ctx'], 262144, model)
        namespace = {}
        exec(compile(pin.budget_source(), 'bundle-filter', 'exec'), namespace)
        long = [{'role': 'user', 'content': ' '.join(f'w{i}' for i in range(30000))}]
        for model in ('qwen3.8:27b', 'qwen3.6:35b-coding'):
            self.assertEqual(namespace['fit_messages'](long, 0, namespace['prompt_budget'](model))[0], long, model)
        # Light at 32K (2026-11-25): the same history is fitted to its 27648-token budget.
        self.assertEqual(namespace['prompt_budget']('qwen3.5:9b'), 27648)
        too_long = [{'role': 'user', 'content': ' '.join(f'w{i}' for i in range(60000))}]
        with self.assertRaises(ValueError):
            namespace['fit_messages'](too_long, 0, namespace['prompt_budget']('qwen3.5:9b'))

    def test_cancel_setup_stops_its_child_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            script = directory / 'setup.sh'
            pidfile = directory / 'pid'
            script.write_text(f'sleep 60 &\necho $! > "{pidfile}"\nwait\n')
            runner = subprocess.Popen([sys.executable, str(ROOT / 'scripts/setup-runner.py'), str(script)],
                env=dict(os.environ, EARENDEL_DIAGNOSTIC_ROOT=str(directory / 'logs'),
                         EARENDEL_DIAGNOSTIC_EXPORT_DIR=str(directory / 'exports')))
            try:
                deadline = time.monotonic() + 5
                while not pidfile.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(pidfile.exists())
                child = int(pidfile.read_text())
                runner.terminate()
                self.assertEqual(runner.wait(timeout=5), 130)
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    status = subprocess.run(['ps', '-p', str(child), '-o', 'stat='], capture_output=True, text=True).stdout.strip()
                    if not status or status.startswith('Z'):
                        break
                    time.sleep(0.05)
                self.assertTrue(not status or status.startswith('Z'), status)
            finally:
                if runner.poll() is None:
                    runner.terminate()
                    runner.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
