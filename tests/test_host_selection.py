"""mac-setup.sh chooses the task module (branch rust/migration, docs/rust-migration/S4-integration.md).

`ensure_task_loop` starts Resources/earendel-host by default and task_loop.py when
EARENDEL_HOST=python, replaces only an Earendel listener, and keeps a listener whose sources and
host kind already match. The functions run unchanged, extracted from the script, against two
fake hosts on a free port (EARENDEL_TEST_TASK_LOOP_PORT) with a scratch HOME: the live 47321,
Docker and Ollama are never touched.
"""
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETUP = (ROOT / 'scripts/mac-setup.sh').read_text()
LIVE_PORTS = (47321, 47322, 11434)

FAKE = '''#!{python} -B
"""A fake task module: answers /earendel/task-loop with the revision the test wrote."""
import http.server, json, os, pathlib, sys, time
here = pathlib.Path(sys.argv[0]).resolve().parent
kind = 'rust' if pathlib.Path(sys.argv[0]).name == 'earendel-host' else 'python'
port = int(os.environ['EARENDEL_TEST_TASK_LOOP_PORT'])
assert port not in {live}
revision = (here / 'fake-revision').read_text().strip()
keys = ('EARENDEL_CHAT_UPSTREAM', 'EARENDEL_SCRIPTS_DIR', 'EARENDEL_PYTHON', 'EARENDEL_PYTHON_VERSION')
record = {{'kind': kind, 'pid': os.getpid(), 'env': {{k: os.environ.get(k) for k in keys}}}}
with open(pathlib.Path.home() / 'starts.jsonl', 'a') as f:
    f.write(json.dumps(record) + '\\n')

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{'revision': revision, 'upstream': False, 'host': kind}}).encode()
        self.send_response(200 if self.path == '/earendel/task-loop' else 404)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass

for _ in range(50):
    try:
        server = http.server.HTTPServer(('127.0.0.1', port), Handler)
        break
    except OSError:
        time.sleep(0.2)
server.serve_forever()
'''


def function(name):
    match = re.search(r'^' + name + r'\(\) \{\n.*?^\}\n', SETUP, re.M | re.S)
    if not match:
        raise AssertionError(f'{name}() not found in mac-setup.sh')
    return match.group(0)


def line(prefix):
    match = re.search(r'^' + prefix + r'=.*$', SETUP, re.M)
    if not match:
        raise AssertionError(f'{prefix}= not found in mac-setup.sh')
    return match.group(0)


def revision_names():
    match = re.search(r'for n in \(([^)]*)\)', function('ensure_task_loop'))
    return re.findall(r'"([^"]+)"', match.group(1))


def free_port():
    while True:
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        if port not in LIVE_PORTS:
            return port


class HostSelection(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='host-selection-'))
        self.home = self.tmp / 'home'
        self.home.mkdir()
        self.scripts = self.tmp / 'Resources'
        self.scripts.mkdir()
        self.port = free_port()
        for name in revision_names():
            path = self.scripts / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'# {name}\n')
        fake = FAKE.format(python=sys.executable, live=LIVE_PORTS)
        for name in ('task_loop.py', 'earendel-host'):
            (self.scripts / name).write_text(fake)
            (self.scripts / name).chmod(0o755)
        self.sources_changed()
        harness = ['set -euo pipefail', f'SCRIPT_DIR={self.scripts}', f'ROOT={self.tmp}/root',
                   line('TASK_PORT'), line('CHAT_URL')]
        for name in ('note', 'failure', 'module_is_up', 'task_host', 'listener_host', 'ensure_task_loop'):
            harness.append(function(name))
        harness.append('ensure_task_loop')
        self.harness = self.tmp / 'harness.sh'
        self.harness.write_text('\n'.join(harness) + '\n')

    def tearDown(self):
        # Stop only the fakes this test started (their command line names this scratch folder).
        for record in self.starts():
            args = subprocess.run(['ps', '-p', str(record['pid']), '-o', 'args='],
                                  capture_output=True, text=True).stdout
            if str(self.scripts) in args:
                os.kill(record['pid'], signal.SIGTERM)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sources_changed(self):
        """Write the revision mac-setup.sh expects, as a host started now would report it."""
        data = b''.join((self.scripts / n).read_bytes() for n in revision_names())
        (self.scripts / 'fake-revision').write_text(hashlib.sha256(data).hexdigest())

    def run_setup(self, host=None, code=0):
        self.assertNotIn(self.port, LIVE_PORTS)
        env = {'PATH': f'{Path(sys.executable).parent}:/usr/bin:/bin:/usr/sbin:/sbin',
               'HOME': str(self.home), 'EARENDEL_TEST_TASK_LOOP_PORT': str(self.port)}
        if host is not None:
            env['EARENDEL_HOST'] = host
        result = subprocess.run(['/bin/bash', str(self.harness)], env=env, capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def starts(self):
        path = self.home / 'starts.jsonl'
        if not path.is_file():
            return []
        return [json.loads(row) for row in path.read_text().splitlines()]

    def listener(self):
        out = subprocess.run(['lsof', '-nP', '-t', f'-iTCP:{self.port}', '-sTCP:LISTEN'],
                             capture_output=True, text=True).stdout.split()
        return int(out[0]) if out else None

    def wait_listener(self, pid):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and self.listener() != pid:
            time.sleep(0.05)
        self.assertEqual(self.listener(), pid)

    def test_rust_by_default_rollback_to_python_and_back(self):
        self.run_setup()
        [rust] = self.starts()
        self.assertEqual(rust['kind'], 'rust')
        self.wait_listener(rust['pid'])
        support = self.home / 'Library/Application Support/Earendel'
        self.assertEqual((support / 'task-loop.pid').read_text(), f"{rust['pid']}\n")
        self.assertTrue((support / 'task-loop.log').is_file())
        self.assertEqual(rust['env']['EARENDEL_CHAT_UPSTREAM'], 'http://127.0.0.1:47322')
        self.assertEqual(rust['env']['EARENDEL_SCRIPTS_DIR'], str(self.scripts))
        self.assertTrue(rust['env']['EARENDEL_PYTHON'] and rust['env']['EARENDEL_PYTHON_VERSION'])

        self.run_setup()  # same sources, same host: kept
        self.assertEqual(len(self.starts()), 1)
        self.assertEqual(self.listener(), rust['pid'])

        self.run_setup('python')  # rollback: the Rust host is replaced by task_loop.py
        python = self.starts()[-1]
        self.assertEqual(python['kind'], 'python')
        self.wait_listener(python['pid'])
        self.assertEqual(python['env']['EARENDEL_CHAT_UPSTREAM'], 'http://127.0.0.1:47322')
        self.assertIsNone(python['env']['EARENDEL_SCRIPTS_DIR'])  # today's launch, unchanged
        self.assertEqual((support / 'task-loop.pid').read_text(), f"{python['pid']}\n")

        self.run_setup('python')
        self.assertEqual(len(self.starts()), 2)

        (self.scripts / 'chat_agent.py').write_text('# changed\n')  # new sources: Python restarts
        self.sources_changed()
        self.run_setup('python')
        again = self.starts()[-1]
        self.assertEqual(again['kind'], 'python')
        self.wait_listener(again['pid'])

        self.run_setup('rust')
        back = self.starts()[-1]
        self.assertEqual(back['kind'], 'rust')
        self.wait_listener(back['pid'])

    def test_without_the_binary_the_default_is_python(self):
        (self.scripts / 'earendel-host').unlink()
        self.run_setup()
        self.assertEqual([r['kind'] for r in self.starts()], ['python'])
        result = self.run_setup('rust', code=1)
        self.assertIn('Manca earendel-host', result.stderr)

    def test_an_unknown_choice_starts_nothing(self):
        result = self.run_setup('ruby', code=1)
        self.assertIn('EARENDEL_HOST', result.stderr)
        self.assertEqual(self.starts(), [])

    def test_another_program_on_the_port_is_never_stopped(self):
        with socket.socket() as other:
            other.bind(('127.0.0.1', self.port))
            other.listen()
            result = self.run_setup(code=1)
            self.assertIn('usata da un altro processo', result.stderr)
            self.assertEqual(self.listener(), os.getpid())
        self.assertEqual(self.starts(), [])


if __name__ == '__main__':
    unittest.main()
