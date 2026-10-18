"""Isolated fixtures: never mutate, pull or unload a personal Ollama model."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import heavy_model as heavy
import prepare_models as prep
import task_loop as loop


class HeavyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(heavy, 'directory', return_value=Path(self.tmp.name))
        patcher.start(); self.addCleanup(patcher.stop)

    def test_absent_partial_error_installed_and_residency_refresh(self):
        with patch.object(heavy, 'inventory', return_value={}) as inventory, \
             patch.object(heavy.resident, 'loaded_names', return_value=[]) as loaded:
            self.assertEqual(heavy.status()['state'], 'absent')
            with heavy.ownership():
                heavy.write_state('downloading', detail='part', percent=43)
                self.assertEqual(heavy.status()['state'], 'downloading')
                self.assertEqual(heavy.status()['percent'], 43)
            self.assertEqual(heavy.status()['state'], 'interrupted')
            heavy.write_state('error', detail='fixture error')
            self.assertEqual(heavy.status()['state'], 'error')
            inventory.return_value = {heavy.MODEL: {'size': 123}}
            self.assertEqual(heavy.status()['state'], 'installed')
            loaded.return_value = [heavy.MODEL]
            self.assertEqual(heavy.status()['state'], 'ready')
            loaded.side_effect = OSError()
            self.assertEqual(heavy.status()['state'], 'installed')
            inventory.return_value = {}
            self.assertIs(heavy.status()['installed'], False)
            inventory.side_effect = OSError()
            self.assertEqual(heavy.status()['state'], 'unknown')
            self.assertIsNone(heavy.status()['installed'])

    def test_metadata_is_from_manifest_and_unavailable_is_not_estimated(self):
        manifest = {'config': {'size': 5}, 'layers': [{'size': 100}, {'size': 200}]}
        with patch.object(heavy.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(manifest).encode())):
            result = heavy.download_metadata()
        self.assertEqual(result['download_bytes'], 305)
        self.assertEqual(result['required_free_bytes'], 305 + heavy.RESERVE_BYTES)
        with patch.object(heavy, 'inventory', return_value={}), \
             patch.object(heavy, 'download_metadata', side_effect=OSError()):
            result = heavy.status(details=True)
            self.assertNotIn('download_bytes', result)
            self.assertIn('size_error', result)

    def test_installed_path_is_offline_and_never_pulls_or_warms(self):
        with patch.object(prep, 'installed', return_value={heavy.MODEL: 'gguf'}), \
             patch.object(heavy, 'download_metadata') as metadata, \
             patch.object(prep.urllib.request, 'urlopen') as network, \
             patch.object(prep.resident, 'warm') as warm, contextlib.redirect_stdout(io.StringIO()):
            prep.pull(heavy.MODEL)
        network.assert_not_called(); metadata.assert_not_called(); warm.assert_not_called()
        self.assertEqual(heavy.read_state()['phase'], 'installed')
        with patch.object(heavy, 'inventory', return_value={}):
            self.assertEqual(heavy.status()['state'], 'absent')

    def test_duplicate_and_low_space_never_start_pull(self):
        with patch.object(prep, 'installed', return_value=set()), \
             patch.object(heavy, 'download_metadata', return_value={'required_free_bytes': 100, 'download_bytes': 95}), \
             patch.object(prep.shutil, 'disk_usage') as disk, \
             patch.object(prep.urllib.request, 'urlopen') as network, contextlib.redirect_stdout(io.StringIO()):
            with heavy.ownership(), self.assertRaisesRegex(RuntimeError, 'già in corso'):
                prep.pull(heavy.MODEL)
            disk.return_value.free = 99
            with self.assertRaisesRegex(RuntimeError, 'Spazio insufficiente'):
                prep.pull(heavy.MODEL)
        network.assert_not_called()

    def test_process_interruption_releases_lock_and_retry_reuses_partial(self):
        # Real HTTP fixture and child process termination. These are synthetic bytes,
        # not a claim of an actual Heavy download from the public registry.
        state = dict(installed=False, pulls=0, partial=0, disconnected=False)
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self):
                self.send_response(200); self.end_headers()
                self.wfile.write(json.dumps({'models': [{'name':heavy.MODEL, 'details': {'format': 'gguf'}}]
                                             if state['installed'] else []}).encode())
            def do_DELETE(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200); self.end_headers()
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200); self.end_headers()
                if self.path.endswith('/api/copy'):
                    # The GGUF source tag is copied under the canonical name after its pull.
                    state['installed'] = True
                    return
                state['pulls'] += 1
                try:
                    if state['pulls'] == 1:
                        while True:
                            state['partial'] = min(90, state['partial'] + 1)
                            self.wfile.write(json.dumps({'total':100, 'completed':state['partial']}).encode() + b'\n')
                            self.wfile.flush(); time.sleep(.02)
                    else:
                        self.wfile.write(json.dumps({'total':100, 'completed':state['partial']}).encode()+b'\n')
                        self.wfile.write(b'{"status":"success"}\n')
                except (BrokenPipeError, ConnectionResetError): state['disconnected'] = True
        server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
        thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        code = '''import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import heavy_model as h, prepare_models as p
h.directory=lambda: Path(sys.argv[2])
h.resident.OLLAMA_URL=sys.argv[3]
h.download_metadata=lambda: dict(required_free_bytes=100,download_bytes=95)
p.pull(h.MODEL)
'''
        args = [sys.executable, '-B', '-c', code, str(Path(heavy.__file__).parent), self.tmp.name, f'http://127.0.0.1:{server.server_port}']
        first = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic()+5
            while state['partial'] == 0 and time.monotonic() < deadline: time.sleep(.02)
            self.assertGreater(state['partial'],0)
            duplicate = subprocess.run(args,capture_output=True,timeout=5)
            self.assertNotEqual(duplicate.returncode,0)
            self.assertEqual(state['pulls'],1)
            first.terminate(); first.communicate(timeout=5)
            with patch.object(heavy, 'inventory', return_value={}):
                self.assertEqual(heavy.status()['state'],'interrupted')
            deadline = time.monotonic()+3
            while not state['disconnected'] and time.monotonic() < deadline: time.sleep(.02)
            self.assertTrue(state['disconnected'])
            retry = subprocess.run(args,capture_output=True,timeout=5)
            self.assertEqual(retry.returncode,0,retry.stderr)
            self.assertEqual(state['pulls'],2)
            self.assertTrue(state['installed'])
            again = subprocess.run(args,capture_output=True,timeout=5)
            self.assertEqual(again.returncode,0)
            self.assertEqual(state['pulls'],2)
        finally:
            if first.poll() is None: first.terminate(); first.communicate(timeout=5)

    def test_success_event_without_inventory_is_failure(self):
        with patch.object(prep, 'installed', return_value=set()), \
             patch.object(heavy, 'download_metadata', return_value={'required_free_bytes':100,'download_bytes':95}), \
             patch.object(prep.urllib.request, 'urlopen', side_effect=lambda *a, **k: io.BytesIO(b'{"status":"success"}\n')), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError,'incompleto'): prep.pull(heavy.MODEL)
        self.assertEqual(heavy.read_state()['phase'],'error')


class HeavyAdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_absent_and_unobservable_are_rejected_before_provider_or_tools(self):
        for installed in (False, None):
            writer = type('Writer', (), {'write':lambda self,b: setattr(self,'body',b), 'drain':AsyncMock()})()
            with patch.object(heavy, 'status', return_value={'installed':installed}), \
                 patch.object(loop, 'complete_traced',new_callable=AsyncMock) as completion, \
                 patch.object(loop, 'verification_runner') as runner:
                await loop.handle_completion(writer,'/api/chat/completions',{},json.dumps({'model':heavy.MODEL}).encode())
                self.assertIn(b'409',writer.body)
                completion.assert_not_called(); runner.assert_not_called()
