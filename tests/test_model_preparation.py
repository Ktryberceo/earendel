import contextlib
import io
import json
import socket
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import prepare_models as prep
import resident_model as resident


class PreparationTests(unittest.TestCase):
    def setUp(self):
        # No test may reach the live Ollama (it would load a real model, maybe during another
        # session's GPU run): an unpatched call meets a closed port. Fakes patch the URL again.
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            closed = f'http://127.0.0.1:{probe.getsockname()[1]}'
        patcher = patch.object(resident, 'OLLAMA_URL', closed)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_memory_policy_accounts_for_other_applications(self):
        stats = 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 1000.\nPages inactive: 1000.\nPages speculative: 1000.\n'
        with patch('subprocess.check_output', side_effect=[str(64 * 1024 ** 3).encode(), stats]), \
             patch.object(resident.urllib.request, 'urlopen', return_value=io.BytesIO(b'{"models": []}')):
            self.assertFalse(resident.dual_residency())

    def test_memory_policy_allows_dual_loading_with_headroom(self):
        stats = 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 3000000.\nPages inactive: 1000.\nPages speculative: 1000.\n'
        with patch('subprocess.check_output', side_effect=[str(128 * 1024 ** 3).encode(), stats]), \
             patch.object(resident.urllib.request, 'urlopen', return_value=io.BytesIO(b'{"models": []}')):
            self.assertTrue(resident.dual_residency())

    def test_installed_models_are_not_pulled_again(self):
        with patch.object(prep, 'installed', return_value={m: 'gguf' for m in prep.REQUIRED}), \
             patch.object(prep.urllib.request, 'urlopen') as request, \
             contextlib.redirect_stdout(io.StringIO()):
            prep.pull(prep.MEDIUM)
        request.assert_not_called()

    def test_download_does_not_start_without_disk_space(self):
        with patch.object(prep, 'installed', return_value={}), \
             patch.object(prep.shutil, 'disk_usage') as disk, \
             patch.object(prep.urllib.request, 'urlopen') as request:
            disk.return_value.free = 1
            with self.assertRaisesRegex(RuntimeError, 'Spazio insufficiente'):
                prep.pull(prep.MEDIUM)
        request.assert_not_called()

    def run_preparation(self, dual, loaded, warm_error=None, models=None, touch_error=None):
        with patch.object(prep, 'pull') as pull, \
             patch.object(prep, 'installed', return_value=models or {}), \
             patch.object(resident, 'dual_residency', return_value=dual), \
             patch.object(resident, 'warm', side_effect=warm_error) as warm, \
             patch.object(resident, 'touch', side_effect=touch_error) as touch, \
             patch.object(resident, 'loaded_names', return_value=loaded), \
             patch.object(prep, 'report') as report:
            prep.prepare()
        self.touched = [c.args[0] for c in touch.call_args_list]
        return pull, warm, report

    def test_dual_readiness_is_verified_and_light_is_loaded_last(self):
        pull, warm, report = self.run_preparation(True, [prep.LIGHT, prep.MEDIUM])
        self.assertEqual([c.args[0] for c in pull.call_args_list], list(prep.REQUIRED))
        self.assertNotIn(prep.HEAVY, [c.args[0] for c in pull.call_args_list])
        self.assertEqual([c.args[0] for c in warm.call_args_list], [prep.MEDIUM, prep.LIGHT])
        self.assertEqual(report.call_args.args[1], 'Arc Light e Arc Medium pronti.')

    def test_evicted_medium_is_never_reported_as_ready(self):
        _, _, report = self.run_preparation(True, [prep.LIGHT])
        self.assertEqual(report.call_args.args[1], 'Arc Light pronto. Arc Medium scaricato.')

    def test_failed_medium_still_allows_light(self):
        _, _, report = self.run_preparation(True, [prep.LIGHT], [TimeoutError(), None])
        self.assertEqual(report.call_args.args[0], 'ready')
        self.assertIn('Medium scaricato', report.call_args.args[1])

    def test_small_memory_downloads_both_but_only_warms_light(self):
        pull, warm, _ = self.run_preparation(False, [prep.LIGHT])
        self.assertIn(prep.MEDIUM, [c.args[0] for c in pull.call_args_list])
        warm.assert_called_once_with(prep.LIGHT)

    def fake_ollama(self, generate, loaded):
        """Ollama as startup meets it: /api/generate answers the preload, /api/ps is chunked."""
        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            def log_message(self, *args): pass
            def reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Transfer-Encoding', 'chunked')
                self.end_headers()
                self.wfile.write(b'%x\r\n%s\r\n0\r\n\r\n' % (len(data), data))
            def do_GET(self):
                self.reply(200, {'models': [{'name': name, 'size': 1} for name in loaded]})
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                self.reply(*generate(body))
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}'

    def prepare_against(self, url):
        output = io.StringIO()
        with patch.object(resident, 'OLLAMA_URL', url), patch.object(prep, 'pull'), \
             patch.object(prep, 'replace_installed_heavy'), \
             patch.object(resident, 'dual_residency', return_value=False), \
             contextlib.redirect_stdout(output):
            prep.prepare()
        return [json.loads(line.removeprefix('EARENDEL_MODEL ')) for line in output.getvalue().splitlines()]

    def test_every_loaded_model_must_answer_before_it_is_ready(self):
        self.run_preparation(True, [prep.LIGHT, prep.MEDIUM])
        self.assertEqual(self.touched, [prep.MEDIUM, prep.LIGHT])

    def test_medium_that_loads_but_cannot_answer_is_not_ready(self):
        _, _, report = self.run_preparation(True, [prep.LIGHT, prep.MEDIUM],
                                            touch_error=[RuntimeError('no answer'), None])
        self.assertEqual(report.call_args.args[0], 'ready')
        self.assertEqual(report.call_args.args[1], 'Arc Light pronto. Arc Medium scaricato.')
        self.assertIn('non è pronto', report.call_args.args[2])

    def generate_with_answer(self, answer):
        """Preload (no prompt) answers as Ollama does; the touch prompt gets `answer`."""
        def generate(body):
            if not body.get('prompt'):
                return 200, {'model': body['model'], 'done': True, 'done_reason': 'load'}
            return answer(body)
        return generate

    def test_light_that_loads_but_answers_nothing_is_a_failure(self):
        # Hermes's rule (docs/research/hermes-agent): a loaded model is not a ready model. The MLX
        # runners of 2026-10-16 loaded fine and then failed every generation (LEARNINGS).
        url = self.fake_ollama(self.generate_with_answer(
            lambda body: (200, {'model': body['model'], 'response': '', 'done': True})), [prep.LIGHT])
        with self.assertRaisesRegex(RuntimeError, 'Arc Light.*non risponde'):
            self.prepare_against(url)

    def test_light_whose_generation_fails_is_a_failure_with_ollamas_reason(self):
        url = self.fake_ollama(self.generate_with_answer(
            lambda body: (200, {'error': 'cache: offset 7049 exceeds 7048 stored keys'})), [prep.LIGHT])
        with self.assertRaisesRegex(RuntimeError, 'non risponde.*7048 stored keys'):
            self.prepare_against(url)

    def test_touch_is_short_deterministic_and_without_reasoning(self):
        seen = []
        def answer(body):
            seen.append(body)
            return 200, {'model': body['model'], 'response': 'Paris.', 'done': True}
        url = self.fake_ollama(self.generate_with_answer(answer), [prep.LIGHT])
        events = self.prepare_against(url)
        self.assertEqual(events[-1]['phase'], 'ready')
        self.assertEqual(len(seen), 1)
        self.assertIs(seen[0]['think'], False)
        self.assertIs(seen[0]['stream'], False)
        self.assertEqual(seen[0]['options']['temperature'], 0)
        self.assertLessEqual(seen[0]['options']['num_predict'], 32)
        self.assertEqual(seen[0]['keep_alive'], -1)

    def test_light_evicted_by_another_client_after_loading_is_ready(self):
        # 2026-10-24 21:35:17: Light's preload answered 200, then a bench's queued Heavy request
        # (num_ctx 65536) evicted it 50 ms before startup read /api/ps.
        url = self.fake_ollama(self.generate_with_answer(
            lambda body: (200, {'model': body['model'], 'response': 'paris', 'done': True})), [prep.HEAVY])
        events = self.prepare_against(url)
        self.assertEqual(events[-1]['phase'], 'ready')
        self.assertIn('Arc Light pronto', events[-1]['message'])
        self.assertIn('Arc Heavy', events[-1]['detail'])
        self.assertIn('ricaricato', events[-1]['detail'])

    def test_light_load_error_is_a_failure_with_ollamas_reason(self):
        url = self.fake_ollama(lambda body: (500, {'error': 'llama runner process has terminated: exit status 2'}),
                               [])
        with self.assertRaisesRegex(RuntimeError, 'non si è caricato.*exit status 2'):
            self.prepare_against(url)

    def test_missing_light_model_is_a_failure(self):
        url = self.fake_ollama(lambda body: (404, {'error': f"model '{body['model']}' not found"}), [])
        with self.assertRaisesRegex(RuntimeError, 'non si è caricato.*not found'):
            self.prepare_against(url)

    def test_unreachable_ollama_is_a_failure(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            closed = f'http://127.0.0.1:{probe.getsockname()[1]}'
        with self.assertRaisesRegex(RuntimeError, 'non si è caricato'):
            self.prepare_against(closed)

    def test_heavy_download_never_preloads(self):
        with patch.object(sys, 'argv', ['prepare_models.py', 'heavy']), \
             patch.object(prep, 'pull') as pull, \
             patch.object(resident, 'warm') as warm, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(prep.main(), 0)
        pull.assert_called_once_with(prep.HEAVY)
        warm.assert_not_called()

    def test_chat_selection_never_sends_an_extra_inference_request(self):
        with patch.object(resident, 'remember'), patch.object(resident, 'record'), \
             patch.object(resident, 'post') as post:
            resident.note(prep.MEDIUM)
        post.assert_not_called()

    def test_monitor_never_reloads_an_evicted_model(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(resident, 'support_dir', return_value=Path(directory)), \
             patch.object(resident.time, 'sleep'), \
             patch.object(resident, 'window_open', side_effect=[True, True, False, False]), \
             patch.object(resident, 'loaded_names', return_value=[]), \
             patch.object(resident, 'warm') as warm:
            resident.hold()
        warm.assert_not_called()

    def test_stream_failure_then_retry_checks_installed_state(self):
        state = {'installed': False, 'attempt': 0}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                self.send_response(200); self.end_headers()
                self.wfile.write(json.dumps({'models': [{'name': prep.MEDIUM, 'details': {'format': 'gguf'}}]
                                             if state['installed'] else []}).encode())
            def do_DELETE(self):
                state.setdefault('deleted', []).append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(200); self.end_headers()
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                self.send_response(200); self.end_headers()
                if self.path == '/api/copy':
                    state.setdefault('copies', []).append(body)
                    return
                state.setdefault('pulled', []).append(body['model'])
                state['attempt'] += 1
                self.wfile.write(b'{"status":"pulling","total":100,"completed":45}\n')
                if state['attempt'] == 1:
                    self.wfile.write(b'{"error":"connection lost"}\n')
                else:
                    state['installed'] = True
                    self.wfile.write(b'{"status":"success"}\n')
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
        output = io.StringIO()
        try:
            with patch.object(resident, 'OLLAMA_URL', f'http://127.0.0.1:{server.server_port}'), \
                 patch.object(prep.shutil, 'disk_usage') as disk, contextlib.redirect_stdout(output):
                disk.return_value.free = 100_000_000_000
                with self.assertRaisesRegex(RuntimeError, 'connection lost'):
                    prep.pull(prep.MEDIUM)
                prep.pull(prep.MEDIUM)
                prep.pull(prep.MEDIUM)
            self.assertEqual(state['attempt'], 2)
            self.assertEqual(state['pulled'], [prep.SOURCES[prep.MEDIUM]] * 2)
            self.assertEqual(state['copies'], [{'source': prep.SOURCES[prep.MEDIUM], 'destination': prep.MEDIUM}])
            self.assertEqual(state['deleted'], [{'model': prep.SOURCES[prep.MEDIUM]}])
            events = [json.loads(line.removeprefix('EARENDEL_MODEL ')) for line in output.getvalue().splitlines()]
            self.assertTrue(any(e['percent'] == 45 for e in events))
            self.assertEqual(events[-1]['phase'], 'downloaded')
        finally:
            server.shutdown(); server.server_close(); worker.join()

    def test_mlx_weights_under_pinned_name_are_replaced_by_gguf(self):
        calls = []
        states = [{prep.MEDIUM: 'safetensors'}, {prep.MEDIUM: 'gguf'}]
        class Pull(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *args): return False
        def urlopen(request, timeout=None):
            calls.append((request.get_method(), request.full_url.rsplit('/', 1)[-1], json.loads(request.data)))
            return Pull(b'{"status":"success"}\n')
        with patch.object(prep, 'installed', side_effect=states), \
             patch.object(prep.shutil, 'disk_usage') as disk, \
             patch.object(prep.urllib.request, 'urlopen', side_effect=urlopen), \
             contextlib.redirect_stdout(io.StringIO()):
            disk.return_value.free = 100_000_000_000
            prep.pull(prep.MEDIUM)
        source = prep.SOURCES[prep.MEDIUM]
        self.assertEqual(calls, [('DELETE', 'delete', {'model': prep.MEDIUM}),
                                 ('POST', 'pull', {'model': source, 'stream': True}),
                                 ('POST', 'copy', {'source': source, 'destination': prep.MEDIUM}),
                                 ('DELETE', 'delete', {'model': source})])

    def test_startup_replaces_installed_mlx_heavy_but_never_installs_it(self):
        pull, _, _ = self.run_preparation(True, [prep.LIGHT, prep.MEDIUM], models={prep.HEAVY: 'safetensors'})
        self.assertEqual([c.args[0] for c in pull.call_args_list], [*prep.REQUIRED, prep.HEAVY])
        for models in ({}, {prep.HEAVY: 'gguf'}):
            with self.subTest(models=models):
                pull, _, _ = self.run_preparation(True, [prep.LIGHT, prep.MEDIUM], models=models)
                self.assertNotIn(prep.HEAVY, [c.args[0] for c in pull.call_args_list])
        self.assertEqual(prep.SOURCES[prep.HEAVY], 'qwen3.6:35b-a3b-coding-mtp-q4_K_M')

    def test_failed_heavy_replacement_does_not_block_startup(self):
        def pull(model):
            if model == prep.HEAVY:
                raise RuntimeError('Download di Arc Heavy non riuscito: connection lost')
        with patch.object(prep, 'pull', side_effect=pull), \
             patch.object(prep, 'installed', return_value={prep.HEAVY: 'safetensors'}), \
             patch.object(resident, 'dual_residency', return_value=False), \
             patch.object(resident, 'warm'), \
             patch.object(resident, 'touch'), \
             patch.object(resident, 'loaded_names', return_value=[prep.LIGHT]), \
             patch.object(prep, 'report') as report:
            prep.prepare()
        phases = [c.args[0] for c in report.call_args_list]
        self.assertNotIn('error', phases)
        self.assertEqual(phases[-1], 'ready')
        self.assertTrue(any('Arc Heavy non aggiornato' in c.args[1] for c in report.call_args_list))

    def test_gguf_under_pinned_name_and_unmapped_models_are_current(self):
        self.assertTrue(prep.current(prep.MEDIUM, {prep.MEDIUM: 'gguf'}))
        self.assertFalse(prep.current(prep.MEDIUM, {prep.MEDIUM: 'safetensors'}))
        self.assertTrue(prep.current(prep.HEAVY, {prep.HEAVY: 'gguf'}))
        self.assertFalse(prep.current(prep.HEAVY, {prep.HEAVY: 'safetensors'}))
        self.assertFalse(prep.current(prep.LIGHT, {}))


    def test_the_resident_monitor_exits_within_fifteen_seconds_of_quit(self):
        # Live check 2026-10-30 (dist-031-final3): host, chat and engine had stopped 23 s after
        # Quit, but "resident_model.py hold" (started by mac-setup) was still alive at 33 s: it
        # checked the window every 60 s. It now checks every 5 s like the host and the engine.
        sleeps = []
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(resident, 'support_dir', return_value=Path(tmp)), \
                patch.object(resident.time, 'sleep', side_effect=sleeps.append), \
                patch.object(resident, 'window_open', side_effect=[True, False, False]), \
                patch.object(resident, 'loaded_names', return_value=[]), \
                patch.object(resident, 'record'):
            resident.hold()
        self.assertEqual(sleeps, [5, 5, 5])
        self.assertLessEqual(sum(sleeps[1:]), 15, 'two missed checks after Quit')


if __name__ == '__main__':
    unittest.main()
