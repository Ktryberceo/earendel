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
keys = ('EARENDEL_CHAT_UPSTREAM', 'EARENDEL_SCRIPTS_DIR', 'EARENDEL_PYTHON', 'EARENDEL_PYTHON_VERSION',
        'EARENDEL_OPENWEBUI_DIR', 'EARENDEL_OPENWEBUI_DATA', 'EARENDEL_OPENWEBUI_ENV_FILE')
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
        # A checkout (docker-compose.yml beside scripts/): without the bundle the chat stays in
        # Docker there. The app has no such file; ChatWithoutDocker removes it.
        (self.tmp / 'docker-compose.yml').write_text('# compose\n')
        self.port = free_port()
        # A docker that records every call: choosing the chat mode must never run it.
        self.fake_bin = self.tmp / 'bin'
        self.fake_bin.mkdir()
        (self.fake_bin / 'docker').write_text(f'#!/bin/sh\necho "$@" >> {self.tmp}/docker-calls\n'
                                              'echo 0123456789ab\n')
        (self.fake_bin / 'docker').chmod(0o755)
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
                   line('TASK_PORT'), line('CHAT_URL'), line('CHAT_BUNDLE'), line('SUPPORT')]
        for name in ('note', 'failure', 'module_is_up', 'task_host', 'listener_host', 'chat_mode',
                     'ensure_task_loop'):
            harness.append(function(name))
        # Any helper chat_mode may call (an earlier version probed Docker here).
        for name in re.findall(r'^([a-z_]+)\(\) \{', SETUP, re.M):
            if name in function('chat_mode') and name not in ('chat_mode', 'failure', 'task_host'):
                harness.insert(-1, function(name))
        harness.append('CHAT_MODE="$(chat_mode)"')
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

    def run_setup(self, host=None, code=0, chat=None):
        self.assertNotIn(self.port, LIVE_PORTS)
        env = {'PATH': f'{self.fake_bin}:{Path(sys.executable).parent}:/usr/bin:/bin:/usr/sbin:/sbin',
               'HOME': str(self.home), 'EARENDEL_TEST_TASK_LOOP_PORT': str(self.port)}
        if host is not None:
            env['EARENDEL_HOST'] = host
        if chat is not None:
            env['EARENDEL_CHAT'] = chat
        result = subprocess.run(['/bin/bash', str(self.harness)], env=env, capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertFalse((self.tmp / 'docker-calls').exists(), 'the chat mode is chosen without running docker')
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


class NothingIsInstalled(unittest.TestCase):
    """The app never downloads or installs Docker Desktop or the Ollama app. A missing Docker (only
    an explicit EARENDEL_CHAT=docker asks for it) or a missing Ollama (only model-engine.json asks
    for it) ends setup with a message; nothing is downloaded, opened or run as administrator."""

    def run_step(self, step, extra=()):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            scripts = temp / 'Resources'
            scripts.mkdir()
            calls = temp / 'calls'
            bin_dir = temp / 'bin'
            bin_dir.mkdir()
            for name in ('open', 'osascript', 'curl', 'hdiutil'):
                (bin_dir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> {calls}\nexit 7\n')
                (bin_dir / name).chmod(0o755)
            (scripts / 'earendel-engine').write_text('#!/bin/sh\necho ollama\n')
            (scripts / 'earendel-engine').chmod(0o755)
            script = ['set -euo pipefail', f'SCRIPT_DIR={scripts}', f'CACHE={temp}/cache',
                      'EARENDEL_NUM_CTX=8192', 'EARENDEL_MODEL_SLOTS=1', 'OLLAMA_APP=/nonexistent/Ollama.app']
            for name in ('note', 'phase', 'failure', 'model_engine', 'engine_is_up', *extra, step):
                script.append(function(name))
            script.append(step)
            env = {'PATH': f'{bin_dir}:/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': str(temp)}
            result = subprocess.run(['/bin/bash', '-c', '\n'.join(script)], env=env, capture_output=True,
                                    text=True, timeout=60)
            return result, (calls.read_text().splitlines() if calls.exists() else [])

    def test_no_docker_means_a_message_not_an_install(self):
        result, calls = self.run_step('ensure_docker')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('Earendel non installa Docker', result.stderr)
        self.assertEqual(calls, [])

    def test_no_ollama_means_a_message_not_an_install(self):
        result, calls = self.run_step('ensure_ollama', extra=('ensure_engine',))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('Earendel non installa Ollama', result.stderr)
        self.assertEqual([c for c in calls if not c.startswith('curl')], [])
        self.assertFalse([c for c in calls if 'ollama.com' in c])

    def test_the_script_has_no_installer_left(self):
        for text in ('desktop.docker.com', 'ollama.com/download', 'MacOS/install', 'with administrator privileges',
                     'install_docker', 'install_ollama'):
            self.assertNotIn(text, SETUP)


class ChatPortTaken(unittest.TestCase):
    """When another program holds the chat port the host answers 503 with X-Earendel-Chat:
    port-taken and the reason (chat_server.rs owner); setup shows it at once instead of waiting."""

    def test_setup_stops_with_the_hosts_message(self):
        import http.server
        import threading

        class Taken(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = 'La porta 47322 della chat è occupata da com.docker.backend (pid 1).'.encode()
                self.send_response(503)
                self.send_header('X-Earendel-Chat', 'port-taken')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(('127.0.0.1', 0), Taken)
        self.assertNotIn(server.server_address[1], LIVE_PORTS)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        script = '\n'.join(['set -euo pipefail', f'CHAT_URL=http://127.0.0.1:{server.server_address[1]}',
                             function('note'), function('failure'), function('chat_is_up'),
                             function('wait_for_chat'), 'wait_for_chat'])
        started = time.monotonic()
        result = subprocess.run(['/bin/bash', '-c', script], env={'PATH': '/usr/bin:/bin'},
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('occupata da com.docker.backend', result.stderr)
        self.assertLess(time.monotonic() - started, 15)


if __name__ == '__main__':
    unittest.main()


class ChatWithoutDocker(HostSelection):
    """With Resources/open-webui the Rust host runs the chat itself (chat_server.rs); no Docker."""

    def bundle(self):
        (self.scripts / 'open-webui').mkdir()
        (self.scripts / 'open-webui' / 'serve.py').write_text('# launcher\n')

    def chat_env(self, record):
        return {k: record['env'][k] for k in
                ('EARENDEL_OPENWEBUI_DIR', 'EARENDEL_OPENWEBUI_DATA', 'EARENDEL_OPENWEBUI_ENV_FILE')}

    def test_the_bundle_makes_the_host_run_the_chat(self):
        self.bundle()
        self.run_setup()
        record = self.starts()[-1]
        support = self.home / 'Library/Application Support/Earendel'
        self.assertEqual(record['kind'], 'rust')
        self.assertEqual(self.chat_env(record), {
            'EARENDEL_OPENWEBUI_DIR': str(self.scripts / 'open-webui'),
            'EARENDEL_OPENWEBUI_DATA': str(support / 'open-webui'),
            'EARENDEL_OPENWEBUI_ENV_FILE': f'{self.tmp}/root/.env'})
        self.assertEqual((support / 'chat-mode').read_text(), 'native\n')

    def test_without_the_bundle_or_by_choice_the_chat_stays_in_docker(self):
        self.run_setup()
        self.assertEqual(set(self.chat_env(self.starts()[-1]).values()), {None})
        self.bundle()
        self.run_setup()
        self.assertEqual(len(self.starts()), 2, 'a change of chat mode must restart the host')
        self.assertEqual(self.starts()[-1]['env']['EARENDEL_OPENWEBUI_DIR'], str(self.scripts / 'open-webui'))
        self.run_setup()
        self.assertEqual(len(self.starts()), 2, 'same sources and mode: the host is kept')
        self.run_setup(chat='docker')
        self.assertEqual(len(self.starts()), 3)
        self.assertEqual(set(self.chat_env(self.starts()[-1]).values()), {None})

    def test_a_running_docker_chat_does_not_change_the_choice(self):
        # Earlier the app ran `docker ps` and chose Docker when its old container was up.
        self.bundle()
        self.run_setup()
        self.assertEqual(self.starts()[-1]['env']['EARENDEL_OPENWEBUI_DIR'], str(self.scripts / 'open-webui'))

    def test_the_app_without_its_chat_stops_instead_of_using_docker(self):
        (self.tmp / 'docker-compose.yml').unlink()
        result = self.run_setup(code=1)
        self.assertIn('pacchetto di Earendel è incompleto', result.stderr)
        self.assertEqual(self.starts(), [])

    def test_the_python_host_cannot_run_the_chat(self):
        self.bundle()
        self.run_setup(host='python')
        self.assertEqual(self.starts()[-1]['kind'], 'python')
        self.assertIsNone(self.starts()[-1]['env']['EARENDEL_OPENWEBUI_DIR'])
        result = self.run_setup(host='python', chat='native', code=1)
        self.assertIn('richiede earendel-host', result.stderr)

    def test_an_unknown_chat_mode_starts_nothing(self):
        result = self.run_setup(chat='cloud', code=1)
        self.assertIn('EARENDEL_CHAT', result.stderr)
        self.assertEqual(self.starts(), [])


class EngineDefault(unittest.TestCase):
    """mac-setup.sh default_model_engine: the bundled engine unless the person chose otherwise."""

    def run_default(self, engine=True, settings=False, env=None):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            scripts = temp / 'Resources'
            scripts.mkdir()
            if engine:
                (scripts / 'earendel-engine').write_text('#!/bin/sh\n')
                (scripts / 'earendel-engine').chmod(0o755)
            support = temp / 'home/Library/Application Support/Earendel'
            support.mkdir(parents=True)
            if settings:
                (support / 'model-engine.json').write_text('{"engine": "ollama"}')
            script = '\n'.join(['set -euo pipefail', f'SCRIPT_DIR={scripts}', function('default_model_engine'),
                                 'default_model_engine', 'printf "%s" "${EARENDEL_MODEL_ENGINE:-}"'])
            run_env = {'PATH': '/usr/bin:/bin', 'HOME': str(temp / 'home'), **(env or {})}
            return subprocess.run(['/bin/bash', '-c', script], env=run_env, capture_output=True,
                                  text=True, check=True).stdout

    def test_the_bundled_engine_is_the_default(self):
        self.assertEqual(self.run_default(), 'embedded')

    def test_the_persons_choice_wins(self):
        self.assertEqual(self.run_default(settings=True), '')
        self.assertEqual(self.run_default(env={'EARENDEL_MODEL_ENGINE': 'ollama'}), 'ollama')

    def test_without_the_engine_nothing_changes(self):
        self.assertEqual(self.run_default(engine=False), '')


class PreparationUnderTheEngine(unittest.TestCase):
    """prepare_models: with the embedded engine the Rust preparation (earendel-setup) runs, which
    downloads nothing and warms Heavy and Light; with Ollama the Python one, as before."""

    def run_prepare(self, engine, step='prepare_models'):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            scripts = temp / 'Resources'
            scripts.mkdir()
            log = temp / 'calls'
            (scripts / 'earendel-engine').write_text(f'#!/bin/sh\necho {engine}\n')
            (scripts / 'earendel-setup').write_text(f'#!/bin/sh\necho "setup $*" >> {log}\n')
            (scripts / 'prepare_models.py').write_text(f'import sys\nopen({str(log)!r}, "a").write("python " + " ".join(sys.argv[1:]) + "\\n")\n')
            for name in ('earendel-engine', 'earendel-setup'):
                (scripts / name).chmod(0o755)
            script = '\n'.join(['set -euo pipefail', f'SCRIPT_DIR={scripts}', function('phase'), function('model_engine'),
                                 function(step), step])
            env = {'PATH': f'{Path(sys.executable).parent}:/usr/bin:/bin', 'HOME': str(temp)}
            subprocess.run(['/bin/bash', '-c', script], env=env, capture_output=True, text=True, check=True)
            return log.read_text().splitlines()

    def test_the_embedded_engine_uses_the_rust_preparation(self):
        self.assertEqual(self.run_prepare('embedded'), ['setup prepare-models startup'])

    def test_ollama_keeps_the_python_preparation(self):
        self.assertEqual(self.run_prepare('ollama'), ['python startup'])

    def test_heavy_from_the_menu_follows_the_engine(self):
        self.assertEqual(self.run_prepare('embedded', 'install_heavy'), ['setup prepare-models heavy'])
        self.assertEqual(self.run_prepare('ollama', 'install_heavy'), ['python heavy'])


class DockerChatDetection(unittest.TestCase):
    """2026-10-29 live test: earendel-open-webui was Up with no published port (the native chat held
    47322); setup chose docker, restarted the host without the native chat, and sign-in failed.
    Since 0.3.1 the chat mode is chosen without asking Docker at all (HostSelection asserts docker is
    never run), so a leftover container cannot change it."""

    def test_choosing_the_chat_mode_never_asks_docker(self):
        self.assertNotIn('docker_chat_running', SETUP)
        self.assertNotIn('docker ', function('chat_mode'))

