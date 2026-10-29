"""An isolated Earendel stack on the real models, for native-shaped chat runs that must not touch
the founder's data (0.3.1, 2026-10-29).

    <app python3> -B tests/rust_port/app/isolated_stack.py up   <dist>/Earendel.app <scratch> [--name N]
    <app python3> -B tests/rust_port/app/isolated_stack.py host <dist>/Earendel.app <scratch>   (restart the host)
    <app python3> -B tests/rust_port/app/isolated_stack.py down <scratch>
    <app python3> -B tests/rust_port/app/isolated_stack.py snapshot <file>   (the founder's folder, metadata only)

`up` starts, under names nobody else uses (default `earendel-iso-<scratch digest>`):
  - one Open WebUI container, the image the app pins, with its own named volume, SQLite inside the
    volume (no Postgres, Qdrant or SearXNG), on a free 127.0.0.1 port, talking to the real Ollama;
  - the bundle's `earendel-host` on a free port with HOME=<scratch>/home, so Application Support,
    projects, chat sandboxes and diagnostics are under the scratch folder. EARENDEL_TEST_ISOLATION is
    not set: it also refuses the live Ollama, and these runs are on the real models. Compare the
    founder's folder before and after (`snapshot`) to prove nothing of his changed;
  - pin-chat-models.py through that host, as mac-setup.sh does (tools, filters, model entries).
The admin is a test account made for this stack only (random password in <scratch>/stack.json, 0600).
Never 47321/47322, never the containers or volumes of docker-compose.yml.

`down` stops and removes exactly the container and volume recorded in <scratch>/stack.json, after
printing their names, and the host it started. Nothing else.
"""
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

LIVE_PORTS = (47321, 47322, 11434)
FOUNDER_NAMES = ('earendel-open-webui', 'earendel-postgres', 'earendel-qdrant', 'earendel-searxng')
IMAGE = 'ghcr.io/open-webui/open-webui:v0.11.4@sha256:9591b13f13843c7721c2b8eaf7382846c81b3ffe126526d1888d1fed50c6a33f'
WINDOW = '0f0e0d0c-0b0a-4908-8706-050403020100'


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    assert port not in LIVE_PORTS
    return port


def docker(*args, check=True):
    return subprocess.run(['docker', *args], capture_output=True, text=True, check=check)


def http(method, url, body=None, token=None, timeout=20):
    headers = {'content-type': 'application/json'}
    if token:
        headers['authorization'] = f'Bearer {token}'
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:300]


def wait(url, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3):
                return True
        except (OSError, urllib.error.URLError):
            time.sleep(1)
    return False


def state_path(scratch):
    return Path(scratch) / 'stack.json'


def save(scratch, state):
    path = state_path(scratch)
    path.write_text(json.dumps(state, indent=1))
    path.chmod(0o600)


def start_host(app, scratch, state):
    resources = Path(app) / 'Contents/Resources'
    home = Path(scratch) / 'home'
    home.mkdir(parents=True, exist_ok=True)
    python = resources / 'python/bin/python3'
    port = state.get('host_port') or free_port()
    env = {
        'PATH': f'{python.parent}:/usr/bin:/bin:/usr/sbin:/sbin',
        'HOME': str(home),
        'PYTHONDONTWRITEBYTECODE': '1',
        'EARENDEL_CHAT_UPSTREAM': f"http://127.0.0.1:{state['webui_port']}",
        'EARENDEL_TEST_TASK_LOOP_PORT': str(port),
        'EARENDEL_SCRIPTS_DIR': str(resources),
        'EARENDEL_PYTHON': str(python),
        'EARENDEL_PYTHON_VERSION': '3.12.14',
    }
    assert Path(env['HOME']).resolve() != Path(os.path.expanduser('~')).resolve()
    # Tools the sandboxed builds look up through HOME (as check.sh links them).
    for tool in ('.cargo', '.rustup'):
        real = Path(os.path.expanduser('~')) / tool
        if real.is_dir() and not (home / tool).exists():
            (home / tool).symlink_to(real)
    log = open(Path(scratch) / 'host.log', 'ab')
    proc = subprocess.Popen([str(resources / 'earendel-host')], env=env, stdin=subprocess.DEVNULL,
                            stdout=log, stderr=log, cwd=str(home), start_new_session=True)
    if not wait(f'http://127.0.0.1:{port}/earendel/task-loop', 30):
        proc.terminate()
        raise SystemExit(f'host did not answer; see {scratch}/host.log')
    state.update(host_port=port, host_pid=proc.pid, home=str(home), window=WINDOW)
    save(scratch, state)
    return state


def stop_host(state):
    pid = state.get('host_pid')
    if not pid:
        return
    try:
        command = subprocess.run(['ps', '-p', str(pid), '-o', 'args='], capture_output=True, text=True).stdout
        if command.strip().endswith('earendel-host'):
            os.kill(pid, 15)
            for _ in range(50):
                os.kill(pid, 0)
                time.sleep(0.1)
    except ProcessLookupError:
        pass


def up(app, scratch, name=None):
    Path(scratch).mkdir(parents=True, exist_ok=True)
    if state_path(scratch).exists():
        raise SystemExit(f'{state_path(scratch)} exists: run down first')
    name = name or 'earendel-iso-' + hashlib.sha256(str(Path(scratch).resolve()).encode()).hexdigest()[:10]
    assert name not in FOUNDER_NAMES and name.startswith('earendel-iso-')
    for kind in ('container', 'volume'):
        if docker(kind, 'inspect', name, check=False).returncode == 0:
            raise SystemExit(f'a {kind} named {name} already exists: not mine to reuse')
    if docker('image', 'inspect', IMAGE, check=False).returncode != 0:
        raise SystemExit('the pinned Open WebUI image is not on this Mac: not downloading it here')
    email, password = f'{name}@earendel.test', secrets.token_hex(18)
    state = {'container': name, 'volume': name, 'webui_port': free_port(), 'email': email, 'password': password}
    save(scratch, state)
    docker('volume', 'create', name)
    docker('run', '-d', '--name', name, '--add-host', 'host.docker.internal:host-gateway',
           '-p', f"127.0.0.1:{state['webui_port']}:8080", '-v', f'{name}:/app/backend/data',
           '--memory', '2g', '--pids-limit', '512',
           '-e', 'OLLAMA_BASE_URL=http://host.docker.internal:11434', '-e', 'ENABLE_OPENAI_API=false',
           '-e', 'ENABLE_VERSION_UPDATE_CHECK=false', '-e', 'WEBUI_NAME=earendel', '-e', 'WEBUI_AUTH=true',
           '-e', 'DEFAULT_MODELS=qwen3.5:9b', '-e', 'ENABLE_EVALUATION_ARENA_MODELS=false',
           '-e', 'RAG_EMBEDDING_ENGINE=ollama', '-e', 'RAG_EMBEDDING_MODEL=qwen3-embedding:4b',
           '-e', 'RAG_OLLAMA_BASE_URL=http://host.docker.internal:11434', '-e', 'RAG_EMBEDDING_MODEL_AUTO_UPDATE=false',
           '-e', 'OFFLINE_MODE=true', '-e', 'HF_HUB_OFFLINE=1',
           '-e', f'WEBUI_SECRET_KEY={secrets.token_hex(32)}', '-e', f'WEBUI_ADMIN_EMAIL={email}',
           '-e', f'WEBUI_ADMIN_PASSWORD={password}', '-e', 'WEBUI_ADMIN_NAME=Prova', IMAGE)
    if not wait(f"http://127.0.0.1:{state['webui_port']}/health", 240):
        raise SystemExit(f'Open WebUI {name} did not become healthy (docker logs {name})')
    state = start_host(app, scratch, state)
    resources = Path(app) / 'Contents/Resources'
    env = dict(os.environ, CHAT_URL=f"http://127.0.0.1:{state['host_port']}", EARENDEL_EMAIL=email, EARENDEL_PASSWORD=password)
    pinned = subprocess.run([str(resources / 'python/bin/python3'), '-B', str(resources / 'pin-chat-models.py')],
                            env=env, capture_output=True, text=True)
    if pinned.returncode != 0:
        raise SystemExit(f'pin-chat-models failed: {pinned.stdout[-500:]} {pinned.stderr[-500:]}')
    status, signed = http('POST', f"http://127.0.0.1:{state['host_port']}/api/v1/auths/signin", {'email': email, 'password': password})
    if status != 200:
        raise SystemExit(f'sign-in through the host failed: {status}')
    state['token'] = signed['token']
    save(scratch, state)
    print(json.dumps({k: state[k] for k in ('container', 'volume', 'webui_port', 'host_port', 'home')}))


def restart(app, scratch):
    state = json.loads(state_path(scratch).read_text())
    stop_host(state)
    state = start_host(app, scratch, state)
    print(json.dumps({'host_port': state['host_port'], 'host_pid': state['host_pid']}))


def snapshot():
    """Names, sizes and modification times under the founder's Earendel folder (never contents)."""
    real = Path(os.path.expanduser('~')) / 'Library/Application Support/Earendel'
    rows = {}
    for path in real.rglob('*'):
        try:
            info = path.lstat()
        except OSError:
            continue
        rows[str(path.relative_to(real))] = [info.st_size, int(info.st_mtime)]
    return rows


def down(scratch):
    state = json.loads(state_path(scratch).read_text())
    name = state['container']
    assert name not in FOUNDER_NAMES and name.startswith('earendel-iso-'), name
    stop_host(state)
    print(f'removing container {name} and volume {state["volume"]}')
    docker('rm', '-f', name, check=False)
    docker('volume', 'rm', state['volume'], check=False)
    state_path(scratch).rename(Path(scratch) / 'stack.removed.json')


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else ''
    if command == 'up' and len(sys.argv) >= 4:
        named = sys.argv[sys.argv.index('--name') + 1] if '--name' in sys.argv else None
        up(sys.argv[2], sys.argv[3], named)
    elif command == 'host' and len(sys.argv) == 4:
        restart(sys.argv[2], sys.argv[3])
    elif command == 'snapshot' and len(sys.argv) == 3:
        Path(sys.argv[2]).write_text(json.dumps(snapshot()))
    elif command == 'down' and len(sys.argv) == 3:
        down(sys.argv[2])
    else:
        raise SystemExit(__doc__)
