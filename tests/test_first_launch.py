import asyncio
import importlib.util
import json
import os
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
        self.assertEqual(answer['content'], '24')
        self.assertEqual(answer['output'][0]['content'][0]['text'], '24')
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

    def test_small_context_rejects_unique_oversized_prompt(self):
        with patch.object(pin, 'CHAT_NUM_CTX', 8192):
            namespace = {}
            exec(compile(pin.budget_source(), 'bundle-filter', 'exec'), namespace)
        with self.assertRaises(ValueError):
            namespace['fit_messages']([{'role': 'user', 'content': 'x' * 6000}])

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
