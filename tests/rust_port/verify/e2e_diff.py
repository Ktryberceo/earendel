"""End-to-end differential of one verification case: the unchanged Python runner and backend on
the Python task loop (e2e_python.py) against the Rust ones on the Rust task loop
(host/crates/verify/examples/verify_e2e.rs), each against its own fake Open WebUI on a real
local socket (Socket.IO handshake included) and its own fake Ollama.

    cd host && CARGO_TARGET_DIR=<dir> cargo build --release -p earendel-verify --example verify_e2e
    python3 tests/rust_port/verify/e2e_diff.py --rust <dir>/release/examples/verify_e2e [--python <3.12.14>]

The case is the quick suite's `csv` artifact case, unchanged: the backend opens the archived
synthetic chat, checks the write_file tool, forwards the completion through the task loop's
production path, polls the message to its end, verifies the receipt and the file bytes (CSV
rows), retrieves them again, and replays the identical request (idempotency: same receipts, no
second turn). Compared after normalising ids, times and sizes that hold timestamps: the start
answer, the report (cases, evidence, cleanup, comparison, state) and every request the fake
Open WebUI received (method, path, body), in order.

Never binds 47321/47322 and never contacts 11434. Exit 1 on any difference.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / 'task_loop'))
from fakes import FakeOllama, FakeWebUI, head_parts, response  # noqa: E402

PY312 = '/Users/user/Repos/Formray/earendel/output/dist-0.2.23/Earendel.app/Contents/Resources/python/bin/python3'
GUID = b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
CSV = b'nome,quantita\nAda,7\nIvo,4\n'


def case():
    suite = json.loads((ROOT / 'scripts/verification-fixtures/quick-v1.json').read_text())
    chosen = [c for c in suite['cases'] if c['id'] == 'csv']
    assert chosen and chosen[0].get('artifact') == '.csv'
    return {'version': suite['version'], 'budget_seconds': 300, 'cases': chosen}


def frame(text):
    data = text.encode()
    return bytes([0x81, len(data)]) + data if len(data) < 126 else bytes([0x81, 126]) + len(data).to_bytes(2, 'big') + data


def read_frame(conn):
    head = b''
    while len(head) < 2:
        chunk = conn.recv(2 - len(head))
        if not chunk:
            return None
        head += chunk
    size = head[1] & 127
    if size == 126:
        size = int.from_bytes(conn.recv(2), 'big')
    mask = conn.recv(4) if head[1] & 128 else b'\0\0\0\0'
    data = b''
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            return None
        data += chunk
    return bytes(b ^ mask[i % 4] for i, b in enumerate(data)).decode(errors='replace')


class VerifyWebUI(FakeWebUI):
    """FakeWebUI plus what the verification backend uses: the Socket.IO websocket, chat archive,
    the tools list, and an assistant message that writes the case's file when its completion
    arrives (the n-th read of the message returns the n-th scripted state)."""

    def __init__(self):
        self.owner = {}   # message id -> chat id
        self.tokens = []
        super().__init__()

    def chat_view(self, cid):
        chat = self.chats.get(cid) or {}
        messages = chat.setdefault('history', {}).setdefault('messages', {})
        for mid, owner in self.owner.items():
            if owner == cid and mid not in messages:
                messages[mid] = {'id': mid, 'role': 'assistant', 'content': '', 'done': False}
        self.chats[cid] = chat
        return super().chat_view(cid)

    def handle(self, conn, head, body):
        method, target, headers = head_parts(head)
        path = target.split('?', 1)[0]
        if path == '/ws/socket.io/':
            key = headers.get('sec-websocket-key', '').encode()
            accept = base64.b64encode(hashlib.sha1(key + GUID).digest())
            conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n')
            conn.sendall(frame('0' + json.dumps({'sid': 'engine-1', 'upgrades': [], 'pingInterval': 25000, 'pingTimeout': 20000})))
            packet = read_frame(conn)
            if packet and packet.startswith('40'):
                self.tokens.append(json.loads(packet[2:]).get('token'))
                conn.sendall(frame('40' + json.dumps({'sid': 'socket-1'})))
            while read_frame(conn) is not None:
                pass
            return
        if path.startswith('/api/v1/chats/') and path.endswith('/archive') and method == 'POST':
            return conn.sendall(response(200, {'id': path.split('/')[4], 'archived': True}))
        if path == '/api/v1/tools/' and method == 'GET':
            return conn.sendall(response(200, [{'id': 'write_file', 'name': 'write_file'}]))
        if path == '/api/chat/completions' and method == 'POST':
            data = json.loads(body)
            mid, cid = data.get('id'), data.get('chat_id')
            if mid and mid not in self.states and mid not in self.owner:
                self.owner[mid] = cid
                card = {'id': 'file-1', 'name': 'ear003-dati.csv', 'size': len(CSV), 'content_type': 'text/csv'}
                receipt = {'ok': True, 'operation': 'write_file', 'file': card, 'sha256': hashlib.sha256(CSV).hexdigest()}
                self.files['file-1'] = ({'id': 'file-1', 'filename': 'ear003-dati.csv', 'meta': {'size': len(CSV), 'content_type': 'text/csv'}}, CSV)
                self.states[mid] = [{'content': '', 'done': False}, {'content': 'Ho creato il file ear003-dati.csv.', 'done': True, 'output': [
                    {'type': 'function_call', 'name': 'write_file', 'call_id': 'w1', 'status': 'completed'},
                    {'type': 'function_call_output', 'call_id': 'w1', 'status': 'completed', 'output': json.dumps(receipt)}]}]
        return super().handle(conn, head, body)


UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32}|(?<=Verifica Earendel \u2014 )[0-9a-f]{8}')
# Clock readings and process measurements: they differ run to run on one implementation too.
NUMBER_KEYS = {'elapsed_ms', 'started_at', 'finished_at', 'timestamp', 'stop_ms', 'rss_peak_bytes', 'process_cpu_seconds',
               'disk_free_bytes', 'median_ms', 'min_ms', 'max_ms', 'stdev_ms'}


def normal(value, ids):
    """Ids in order of appearance, times and process measurements as placeholders."""
    if isinstance(value, dict):
        return {normal(k, ids): ('<n>' if k in NUMBER_KEYS else normal(v, ids)) for k, v in value.items() if k not in ('configuration',)}
    if isinstance(value, list):
        return [normal(v, ids) for v in value]
    if isinstance(value, str):
        return UUID.sub(lambda m: ids.setdefault(m.group(0), f'<id{len(ids)}>'), value)
    return value


def requests(fake):
    out, ids = [], {}
    for head, body in fake.take_log():
        method, target, _ = head_parts(head)
        try:
            parsed = normal(json.loads(body), ids) if body else None
        except ValueError:
            parsed = body.decode('latin-1')
        out.append([method, normal(target, ids), parsed])
    return out


def run(name, argv, scratch, python=None):
    fake, ollama = VerifyWebUI(), FakeOllama()
    home = scratch / f'{name}-home'
    for sub in ('', 'diag', 'projects', 'sandboxes'):
        (home / sub).mkdir(parents=True, exist_ok=True)
    env = {
        'PATH': f'{Path(python).parent if python else "/usr/bin"}:/usr/bin:/bin:/usr/sbin:/sbin',
        'HOME': str(home), 'PYTHONDONTWRITEBYTECODE': '1', 'EARENDEL_TEST_ISOLATION': '1', 'EARENDEL_AGENT_OFF': '1',
        'EARENDEL_CHAT_UPSTREAM': f'http://127.0.0.1:{fake.port}',
        'OLLAMA_URL': f'http://127.0.0.1:{ollama.port}',
        'EARENDEL_TEST_DIAGNOSTICS_OLLAMA': f'http://127.0.0.1:{ollama.port}',
        'EARENDEL_DIAGNOSTICS_DIR': str(home / 'diag'), 'EARENDEL_PROJECTS_DIR': str(home / 'projects'),
        'EARENDEL_NATIVE_PROJECT_ACCESS': str(home / 'native-project-access'),
        'EARENDEL_CHAT_SANDBOX_DIR': str(home / 'sandboxes'), 'EARENDEL_SCRIPTS_DIR': str(ROOT / 'scripts'),
        'EARENDEL_RESIDENT_ASSUME_OPEN': '1',
    }
    suite = scratch / 'suite.json'
    suite.write_text(json.dumps(case()))
    done = subprocess.run(argv + [str(scratch / f'{name}-runs'), str(suite)], env=env, capture_output=True, timeout=900)
    fake.close()
    ollama.close()
    (scratch / f'{name}.log').write_bytes(done.stderr)
    if done.returncode != 0 or not done.stdout.strip():
        raise SystemExit(f'{name} failed ({done.returncode}); see {scratch / (name + ".log")}')
    result = json.loads(done.stdout.decode().strip().splitlines()[-1])
    files = sorted(p.name for p in (scratch / f'{name}-runs').rglob('*') if p.is_file())
    return {'start': normal({'code': result['code'], **result['start']}, {}), 'report': normal(result['report'], {}),
            'files': files, 'tokens': fake.tokens, 'upstream': requests(fake)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--rust', required=True)
    parser.add_argument('--python', default=PY312)
    parser.add_argument('--keep', action='store_true')
    args = parser.parse_args()
    scratch = Path(tempfile.mkdtemp(prefix='verify-e2e-', dir=os.environ.get('TL_SCRATCH') or None))
    python = run('python', [args.python, '-B', str(HERE / 'e2e_python.py')], scratch, args.python)
    rust = run('rust', [args.rust], scratch)
    report = python['report']
    print('python case:', json.dumps(report['cases'], ensure_ascii=False)[:600])
    differences = 0
    for key in ('start', 'report', 'files', 'tokens', 'upstream'):
        if python[key] == rust[key]:
            print('same', key)
            continue
        differences += 1
        print('DIFF', key)
        a, b = python[key], rust[key]
        if isinstance(a, list) and isinstance(b, list):
            for i, (x, y) in enumerate(zip(a, b)):
                if x != y:
                    print(f'  first at {i}\n    python: {json.dumps(x)[:700]}\n    rust:   {json.dumps(y)[:700]}')
                    break
            print(f'  lengths python {len(a)} rust {len(b)}')
        else:
            for k in sorted(set(a) | set(b)):
                if a.get(k) != b.get(k):
                    print(f'  {k}\n    python: {json.dumps(a.get(k))[:700]}\n    rust:   {json.dumps(b.get(k))[:700]}')
    passed = [c.get('outcome') for c in report.get('cases', [])] == ['passed']
    print(f'case outcome python {report["cases"][0]["outcome"]} ({report["cases"][0]["reason"]}), rust {rust["report"]["cases"][0]["outcome"]}')
    print(json.dumps({'differences': differences, 'passed': passed, 'scratch': str(scratch)}))
    return 0 if differences == 0 and passed else 1


if __name__ == '__main__':
    sys.exit(main())
