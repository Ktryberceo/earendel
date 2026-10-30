"""S4/S5 non-model checks of a built Earendel.app, isolated (docs/rust-migration/S4-integration.md).

    <app python3> -B tests/rust_port/app/isolated_check.py <dist>/Earendel.app <scratch>

Runs the bundle's own `Contents/Resources/earendel-host` (and, for the rollback, the bundle's
task_loop.py with its interpreter) on a free port with HOME=<scratch>/home, against the fake
Open WebUI and fake Ollama of the task-module differential. Never 47321/47322/11434, never the
real Application Support, Docker or a model. Checks, in order:

  start     the Rust host answers /earendel/task-loop with the revision mac-setup.sh expects;
  health    non-model endpoints: unauthenticated and authenticated project routes, a project
            import, the projects list, /earendel/stop;
  restart   a new Rust host on the same HOME lists the same project, with the same access key;
  rollback  the Python host (EARENDEL_HOST=python's task_loop.py) on the same HOME lists the same
            project; then Rust again, unchanged.
"""
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / 'task_loop'))
from fakes import FakeOllama, FakeWebUI  # noqa: E402
from http_diff import AUTH, WINDOW, free_port, get, post, request  # noqa: E402

LIVE = (47321, 47322, 11434)


def expected_revision(resources):
    setup = (resources / 'mac-setup.sh').read_text()
    names = re.findall(r'"([^"]+)"', re.search(r'for n in \(([^)]*)\)', setup).group(1))
    return hashlib.sha256(b''.join((resources / n).read_bytes() for n in names)).hexdigest()


def split(answer):
    head, _, body = answer.partition(b'\r\n\r\n')
    status = int(head.split(b'\r\n', 1)[0].split(b' ', 2)[1]) if head.startswith(b'HTTP/') else 0
    try:
        return status, json.loads(body)
    except ValueError:
        return status, body[:200].decode(errors='replace')


class Host:
    def __init__(self, kind, resources, home, fake, ollama, log):
        self.kind, self.port = kind, free_port()
        assert self.port not in LIVE
        python = resources / 'python/bin/python3'
        env = {
            'PATH': f'{python.parent}:/usr/bin:/bin:/usr/sbin:/sbin',
            'HOME': str(home),
            'PYTHONDONTWRITEBYTECODE': '1',
            'EARENDEL_CHAT_UPSTREAM': f'http://127.0.0.1:{fake.port}',
            'OLLAMA_URL': f'http://127.0.0.1:{ollama.port}',
            'OLLAMA_MODELS': str(home / 'models'),
            'EARENDEL_TEST_DIAGNOSTICS_OLLAMA': f'http://127.0.0.1:{ollama.port}',
            'EARENDEL_TEST_TASK_LOOP_PORT': str(self.port),
            'EARENDEL_SCRIPTS_DIR': str(resources),
            'EARENDEL_RESIDENT_ASSUME_OPEN': '1',
            'EARENDEL_TEST_ISOLATION': '1',
            'EARENDEL_AGENT_OFF': '1',
        }
        if kind == 'rust':
            # As mac-setup.sh's RUSTLAUNCH sets them.
            env.update(EARENDEL_PYTHON=str(python), EARENDEL_PYTHON_VERSION='3.12.14')
            argv = [str(resources / 'earendel-host')]
        else:
            argv = [str(python), '-B', str(HERE.parent / 'task_loop/run_python.py')]
        self.log = open(log, 'ab')
        started = time.monotonic()
        self.proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log, cwd=str(home))
        self.first = None
        while time.monotonic() - started < 30:
            try:
                if request(self.port, get('/earendel/task-loop'), timeout=3):
                    self.first = time.monotonic() - started
                    break
            except OSError:
                time.sleep(0.02)
        if self.first is None:
            self.stop()
            raise SystemExit(f'{kind} host did not answer; see {log}')

    def call(self, data):
        return split(request(self.port, data))

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()


def native_headers(home):
    key = home / 'Library/Application Support/Earendel/native-project-access'
    # The app sends the file's text (DeveloperWindow.nativeAccessKey).
    native = key.read_text().strip() if key.is_file() else ''
    return AUTH + f'x-earendel-window: {WINDOW}\r\nx-earendel-native: {native}\r\n'.encode()


def projects(host, home):
    status, body = host.call(get('/earendel/projects', native_headers(home)))
    return status, body


def main():
    app, scratch = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    real_home = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    resources = app / 'Contents/Resources'
    home = scratch / 'home'
    if home.exists():
        shutil.rmtree(home)
    (home / 'models').mkdir(parents=True)
    # Never the founder's data: the scratch HOME must lie outside the real home's Library.
    assert home != real_home and (real_home / 'Library') not in home.parents, home
    source = home / 'Documents/demo'
    source.mkdir(parents=True)
    (source / 'main.py').write_text('print("ciao")\n')
    fake, ollama = FakeWebUI(), FakeOllama()
    results, failures = [], 0

    def check(name, ok, detail):
        nonlocal failures
        failures += 0 if ok else 1
        results.append(f'{"PASS" if ok else "FAIL"}  {name}: {detail}')
        print(results[-1], flush=True)

    revision = expected_revision(resources)
    host = Host('rust', resources, home, fake, ollama, scratch / 'rust-1.log')
    try:
        status, body = host.call(get('/earendel/task-loop'))
        rss = subprocess.run(['ps', '-o', 'rss=', '-p', str(host.proc.pid)], capture_output=True, text=True).stdout.strip()
        check('start', status in (200, 503) and isinstance(body, dict) and body.get('revision') == revision,
              f'earendel-host pid {host.proc.pid}, first answer {host.first * 1000:.0f} ms, RSS {rss} KiB, '
              f'/earendel/task-loop {status}, revision {"= mac-setup" if isinstance(body, dict) and body.get("revision") == revision else body}')
        status, _ = host.call(get('/earendel/projects'))
        check('health: projects without login refused', status in (401, 403), f'{status}')
        status, listed = projects(host, home)
        check('health: projects list (empty)', status == 200 and isinstance(listed, dict), f'{status} {listed}')
        status, imported = host.call(post('/earendel/projects/import', {'path': str(source)}, native_headers(home)))
        check('health: project import', status == 200, f'{status} {imported}')
        status, before = projects(host, home)
        check('health: projects list (one)', status == 200 and 'demo' in json.dumps(before), f'{status} {json.dumps(before)[:300]}')
        status, heavy = host.call(get('/earendel/models/heavy'))
        check('health: /earendel/models/heavy', status in (200, 401, 403, 503), f'{status} {str(heavy)[:160]}')
        status, stopped = host.call(post('/earendel/stop', {}, AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()))
        check('health: /earendel/stop', status == 200, f'{status} {stopped}')
        key = (home / 'Library/Application Support/Earendel/native-project-access').read_bytes()
    finally:
        host.stop()

    host = Host('rust', resources, home, fake, ollama, scratch / 'rust-2.log')
    try:
        status, after = projects(host, home)
        same_key = (home / 'Library/Application Support/Earendel/native-project-access').read_bytes() == key
        check('restart: same projects and key', status == 200 and after == before and same_key,
              f'{status}, list {"equal" if after == before else after}, key {"kept" if same_key else "changed"}')
    finally:
        host.stop()

    host = Host('python', resources, home, fake, ollama, scratch / 'python.log')
    try:
        status, body = host.call(get('/earendel/task-loop'))
        status_p, python_list = projects(host, home)
        check('rollback: Python host on the same data',
              isinstance(body, dict) and body.get('revision') == revision and status_p == 200 and python_list == before,
              f'task_loop.py pid {host.proc.pid}, revision {"= mac-setup" if isinstance(body, dict) and body.get("revision") == revision else body}, '
              f'list {"equal" if python_list == before else python_list}')
    finally:
        host.stop()

    host = Host('rust', resources, home, fake, ollama, scratch / 'rust-3.log')
    try:
        status, again = projects(host, home)
        check('back to Rust after Python', status == 200 and again == before, f'{status}, list {"equal" if again == before else again}')
    finally:
        host.stop()
        fake.close()
        ollama.close()
    print(f'{len(results) - failures}/{len(results)} checks passed (logs in {scratch})')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
