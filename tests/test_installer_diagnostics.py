import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import installer_io
import setup_diagnostics as diagnostics


class InstallerTests(unittest.TestCase):
    def test_binary_and_xml_plists_from_pipe(self):
        expected = '/Volumes/Test With Spaces'
        for kind in (plistlib.FMT_BINARY, plistlib.FMT_XML):
            data = plistlib.dumps({'system-entities': [{'dev-entry': '/dev/test'}, {'mount-point': expected}]}, fmt=kind)
            command = [sys.executable, '-B', '-c',
                'import sys; sys.path.insert(0,sys.argv[1]); from installer_io import mount_point; print(mount_point(sys.stdin.buffer.read()))',
                str(ROOT / 'scripts')]
            result = subprocess.run(command, input=data, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.decode().strip(), expected)

    def test_mount_parse_failure_detaches_only_owned_mount(self):
        with tempfile.TemporaryDirectory() as temp:
            mount = Path(temp) / 'Earendel-mount-test'; mount.mkdir()
            with patch.object(installer_io.tempfile, 'mkdtemp', return_value=str(mount)), \
                 patch.object(installer_io.subprocess, 'run') as run:
                run.return_value = subprocess.CompletedProcess([], 0, b'invalid plist', b'')
                with self.assertRaises(plistlib.InvalidFileException): installer_io.mount('test.dmg')
            self.assertEqual(run.call_args_list[-1].args[0], ['hdiutil', 'detach', str(mount)])
            self.assertFalse(mount.exists())

    def test_download_resumes_partial_file_with_range(self):
        payload = b'A' * 300000 + b'B' * 300000
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                requests.append(dict(self.headers))
                offset = int(self.headers.get('Range', 'bytes=0-')[6:-1])
                self.send_response(206 if offset else 200)
                self.send_header('Content-Length', str(len(payload) - offset))
                if offset: self.send_header('Content-Range', f'bytes {offset}-{len(payload)-1}/{len(payload)}')
                self.end_headers(); self.wfile.write(payload[offset:])
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
        try:
            with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()) as output:
                dest = Path(temp) / 'test.dmg'
                dest.with_suffix('.dmg.partial').write_bytes(payload[:200000])
                installer_io.download(f'http://127.0.0.1:{server.server_port}/test', dest)
                self.assertEqual(dest.read_bytes(), payload)
                self.assertEqual(requests[0]['Range'], 'bytes=200000-')
                self.assertIn('"percent": 100', output.getvalue())
        finally:
            server.shutdown(); server.server_close(); worker.join()


class DiagnosticsTests(unittest.TestCase):
    def test_export_is_local_redacted_and_has_exact_files(self):
        secret = 'dont-export-this-password'
        with tempfile.TemporaryDirectory() as temp, patch.object(diagnostics, 'service_snapshot', return_value={}):
            report = diagnostics.Diagnostics(Path(temp) / 'logs')
            report.event({'stage': 'ollama', 'text': f'WEBUI_ADMIN_PASSWORD={secret} alice@example.com /Users/alice/private',
                          'nested': {'access_token': secret}})
            report.finish(1)
            archive = report.export_failure(Path(temp) / 'exports')
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(set(z.namelist()), {'summary.json', 'events.jsonl', 'LEGGIMI.txt'})
                text = '\n'.join(z.read(n).decode() for n in z.namelist())
                for value in (secret, 'alice@example.com', '/Users/alice'):
                    self.assertNotIn(value, text)
                self.assertEqual(json.loads(z.read('summary.json'))['failed_stage'], 'ollama')
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)

    def test_each_retry_has_a_distinct_report(self):
        with tempfile.TemporaryDirectory() as temp:
            a, b = diagnostics.Diagnostics(temp), diagnostics.Diagnostics(temp)
            self.assertNotEqual(a.run_id, b.run_id)

    def test_runner_failure_exports_and_streams_heartbeat(self):
        spec = importlib.util.spec_from_file_location('setup_runner', ROOT / 'scripts/setup-runner.py')
        runner = importlib.util.module_from_spec(spec); spec.loader.exec_module(runner)
        real = diagnostics.Diagnostics
        with tempfile.TemporaryDirectory() as temp, patch.object(diagnostics, 'service_snapshot', return_value={}):
            directory = Path(temp)
            script = directory / 'fail.sh'
            script.write_text('printf "EARENDEL_STAGE\\tollama\\tPreparo il motore.\\n"\necho WEBUI_ADMIN_PASSWORD=PRIVATE-TEST\nsleep 1.2\nexit 7\n')
            report = real(directory / 'logs')
            original_export = report.export_failure
            report.export_failure = lambda *_: original_export(directory / 'export')
            with patch.object(runner, 'Diagnostics', return_value=report), patch.object(sys, 'argv', ['runner', str(script)]), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(runner.main(), 7)
            value = output.getvalue()
            self.assertNotIn('PRIVATE-TEST', value)
            self.assertIn('EARENDEL_HEARTBEAT', value)
            result = next(json.loads(line.split(' ', 1)[1]) for line in value.splitlines() if line.startswith('EARENDEL_DIAGNOSTIC '))
            self.assertTrue(Path(result['path']).is_file())
            self.assertEqual(result['stage'], 'ollama')


if __name__ == '__main__': unittest.main()
