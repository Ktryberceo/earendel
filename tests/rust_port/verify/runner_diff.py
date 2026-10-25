"""Differential: the whole EAR-003 runner (Runner + production Backend) in Python vs Rust against a
fake chat service.

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-verify-bridge HOME=<scratch>/home \\
        <python 3.12> -B tests/rust_port/verify/runner_diff.py

The fake service is built from the tests' fakes: a task-loop object (ACTIVE turns, exchange,
complete_traced, fetch_message, stop_window, receipts, ...), a Socket.IO websocket server on an
ephemeral loopback port, a fake Ollama behind a patched `urllib.request.urlopen`, a patched
`memory_admission`, `diagnostics.sample` and a scratch `diagnostics.STORE`. Nothing reaches
47321/47322/11434 or any other host.

Each scenario runs the quick suite once with the Python classes and once with the Rust ones
(spec.install_classes). Compared: every HTTP exchange (method, path, headers, body), every
completion body, the websocket frames the client sent, the Ollama calls, the run folder's files and
the final report.json / LEGGIMI.txt bytes. Values that are random or timed in both (uuids, run id,
request ids, timestamps, elapsed milliseconds) are replaced by placeholders, numbered in order of
first appearance, so equal structure, equal identities and equal types are still required.
"""
import asyncio
import base64
import contextlib
import copy
import difflib
import datetime
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import socket
import struct
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))
os.environ.setdefault('EARENDEL_AGENT_OFF', '1')
import portable_verification as v  # noqa: E402
import runtime_diagnostics as d  # noqa: E402
import write_file_tool as writer  # noqa: E402

_spec = importlib.util.spec_from_file_location('verify_spec', HERE / 'spec.py')
spec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spec)
sys.modules['verify_spec'] = spec

GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
CSV = b'nome,quantita\r\nAda,7\r\nIvo,4\r\n'
PDF = writer.pdf_bytes('200 ml\ntre minuti\nVERIFICA-307')
ANSWERS = {'arithmetic': '391', 'extraction': '```json\n{"bulloni": 7, "rondelle": 4}\n```', 'context-setup': 'RICEVUTO.',
           'context-followup': 'NORD-17', 'short': 'PRONTO', 'long': 'FINE-307', 'image': 'ROSSO', 'medium': 'MEDIUM-307',
           'light-return': 'LIGHT-307', 'recovery': 'RIPRESA-307', 'harmless-tool': 'Fatto.', 'pdf': 'Fatto.', 'csv': 'Fatto.'}
FILES = {'harmless-tool': b'VERIFICA-307\n', 'pdf': PDF, 'csv': CSV}


class WsServer:
    """A Socket.IO endpoint that pings once and records the client's frames until it closes."""

    def __init__(self):
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(4)
        self.port = self.listener.getsockname()[1]
        self.frames = []
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.session, args=(conn,), daemon=True).start()

    def send(self, conn, text):
        data = text.encode()
        conn.sendall(bytes([0x81, len(data)]) + data)

    def session(self, conn):
        data = b''
        while b'\r\n\r\n' not in data:
            chunk = conn.recv(4096)
            if not chunk:
                return
            data += chunk
        key = re.search(rb'Sec-WebSocket-Key: (\S+)', data)[1]
        accept = base64.b64encode(hashlib.sha1(key + GUID.encode()).digest()).decode()
        conn.sendall(f'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                     f'Sec-WebSocket-Accept: {accept}\r\n\r\n'.encode())
        self.send(conn, '0{"sid":"engine","upgrades":[]}')
        buf = data.split(b'\r\n\r\n', 1)[1]
        sent_ping = False
        try:
            while True:
                while len(buf) < 6:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                size, at = buf[1] & 127, 2
                if size == 126:
                    size, at = struct.unpack('>H', buf[2:4])[0], 4
                elif size == 127:
                    size, at = struct.unpack('>Q', buf[2:10])[0], 10
                while len(buf) < at + 4 + size:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                mask = buf[at:at + 4]
                payload = bytes(x ^ mask[i % 4] for i, x in enumerate(buf[at + 4:at + 4 + size]))
                self.frames.append((buf[0], payload.decode('latin-1')))
                buf = buf[at + 4 + size:]
                if payload.startswith(b'40'):
                    self.send(conn, '40{"sid":"socket-1"}')
                    if not sent_ping:
                        sent_ping = True
                        self.send(conn, '2')
        except OSError:
            return
        finally:
            conn.close()

    def close(self):
        self.listener.close()


class FakeLoop:
    WINDOW_HEADER = 'x-earendel-window'

    def __init__(self, ws_port, scenario):
        self.ws_port = ws_port
        self.scenario = scenario
        self.ACTIVE = {}
        self.messages = {}
        self.log = []
        self.task_polls = 0
        self.stop_polls = 0
        self.files = {}

    def upstream(self):
        return ('127.0.0.1', self.ws_port)

    def turn_busy(self, turn):
        return bool(turn) and not turn.get('cancelled') and not turn.get('done')

    async def exchange(self, method, path, headers, body, timeout=60):
        self.log.append(('exchange', method, path, dict(headers), body.decode() if body else None, timeout))
        await asyncio.sleep(0)
        if path == '/api/tasks':
            self.task_polls += 1
            busy = self.scenario.get('busy_at') == self.task_polls
            return 200, {}, json.dumps({'tasks': [{'id': 'user'}] if busy else []}).encode()
        if path == '/api/v1/chats/new':
            return 200, {}, b'{"id": "chat-1"}'
        if path.endswith('/archive'):
            return 200, {}, b''
        if path == '/api/v1/tools/':
            return 200, {}, b'[{"id": "write_file"}]'
        if path.startswith('/api/tasks/chat/'):
            if path.endswith('/stop'):
                return 200, {}, b'{}'
            self.stop_polls += 1
            pending = self.scenario.get('stop_never') or (self.scenario.get('stop_slow') and self.stop_polls % 3 == 1)
            return 200, {}, json.dumps({'task_ids': ['t1'] if pending else []}).encode()
        if path.startswith('/api/v1/files/'):
            file_id = path.split('/')[4]
            data = self.files.get(file_id, b'')
            if self.scenario.get('changed') and file_id.endswith('csv'):
                data = data + b'x'
            return 200, {}, data
        return 404, {}, b''

    async def fetch_message(self, chat_id, message_id, headers):
        self.log.append(('fetch', chat_id, message_id))
        return copy.deepcopy(self.messages.get(message_id))

    async def stop_window(self, window_id):
        self.log.append(('stop_window', window_id))
        for turn in list(self.ACTIVE.values()):
            if turn.get('window_id') == window_id:
                turn['cancelled'] = True
                if turn.get('outcome') != 'risposta':
                    turn['outcome'] = 'annullata'
        return {'stopped': True}

    async def complete_traced(self, sink, path, headers, raw, trace):
        body = json.loads(raw)
        self.log.append(('complete', path, dict(headers), raw.decode(), trace.validation_run_id))
        message_id = body['id']
        sink.write(b'HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\n\r\n')
        if message_id in self.ACTIVE and self.ACTIVE[message_id].get('done'):
            return
        content = body['messages'][-1]['content']
        prompt = content if isinstance(content, str) else content[0]['text']
        case = next(c for c in v.SUITE['cases'] if c.get('prompt') and prompt.startswith(c['prompt']))
        turn = {'window_id': headers.get(self.WINDOW_HEADER), 'message_id': message_id, 'outcome': None}
        self.ACTIVE[message_id] = turn
        if case.get('cancel'):
            self.messages[message_id] = {'content': 'C’era una volta'}
            return
        answer = self.scenario.get('answers', {}).get(case['id'], ANSWERS.get(case['id'], 'x'))
        message = {'content': answer}
        if case['id'] in FILES:
            file_id = 'file-' + case['id']
            data = FILES[case['id']]
            self.files[file_id] = data
            message['receipts'] = [{'ok': True, 'operation': 'create', 'sha256': hashlib.sha256(data).hexdigest(),
                                    'file': {'id': file_id, 'name': 'x' + case['artifact'], 'size': len(data)}}]
            message['files'] = [{'id': file_id}]

        async def finish():
            await asyncio.sleep(0.03)
            self.messages[message_id] = message
            turn['outcome'] = 'risposta'
            turn['done'] = True
        asyncio.get_running_loop().create_task(finish())

    def requested_file(self, body):
        return {'suffix': '.txt'}

    async def verify_file_message(self, message, contract, headers):
        self.log.append(('verify_file', contract))
        receipts = self.receipts(message)
        if not receipts:
            return None
        return [{'id': r['file']['id'], 'size': r['file']['size']} for r in receipts]

    def receipts(self, message):
        return list((message or {}).get('receipts') or [])

    def prose_of(self, message):
        return message.get('content', ''), True


def fake_urlopen(calls, scenario):
    def urlopen(request, timeout=None):
        url = request if isinstance(request, str) else request.full_url
        data = None if isinstance(request, str) else request.data
        calls.append(('urlopen', url, data.decode() if data else None, timeout))
        if not url.startswith('http://127.0.0.1:11434/'):
            raise AssertionError('unexpected host ' + url)
        endpoint = url.rsplit('/', 1)[1]
        if endpoint == 'version':
            payload = {'version': '0.12.3'}
        elif endpoint == 'tags':
            payload = {'models': [{'name': 'qwen3.5:9b', 'digest': 'a' * 64}, {'name': 'qwen3.8:27b', 'digest': 'sha256:' + 'b' * 64},
                                  {'name': 'other', 'digest': 'c' * 64}]}
        elif endpoint == 'ps':
            ahead = scenario.get('lease_seconds', 5)
            stamp = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=ahead)).isoformat().replace('+00:00', 'Z')
            payload = {'models': [{'name': 'qwen3.5:9b', 'expires_at': stamp}, {'name': 'qwen3.8:27b', 'expires_at': stamp}]}
        elif endpoint == 'generate':
            payload = {'done': True}
        else:
            raise urllib.error.URLError('no route')
        return contextlib.closing(io.BytesIO(json.dumps(payload).encode()))
    return urlopen


CURRENT = {}


def sample_for(scenario):
    count = [0]

    def sample(model='unknown'):
        count[0] += 1
        if scenario.get('stop_at_sample') == count[0]:
            runner, loop = CURRENT['runner'], CURRENT['loop']
            asyncio.run_coroutine_threadsafe(runner.stop(scenario.get('stop_reason', 'stop')), loop)
        downloaded = not (scenario.get('medium_missing') and model == 'qwen3.8:27b')
        return {'event': 'sample', 'model': model, 'service_available': True, 'model_downloaded': downloaded,
                'model_resident': True, 'rss_peak_bytes': 1234}
    return sample


async def run_suite(scenario, root, ws_port):
    loop = FakeLoop(ws_port, scenario)
    backend = v.Backend(loop)
    runner = v.Runner(backend, root, scenario.get('suite', v.SUITE))
    CURRENT.update(runner=runner, loop=asyncio.get_running_loop())
    code, status = await runner.start({'authorization': 'Bearer fixture-token'}, 'window-owner')
    if code == 202:
        await runner.task
    return loop, runner, code, status


def execute(scenario, side):
    calls = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'runs'
        server = WsServer()
        store = d.Store(Path(tmp) / 'diagnostics')
        with patch.object(v, 'memory_admission', return_value={'allowed': True, 'pressure_level': 1, 'reclaimable_bytes': 3 << 30}), \
                patch.object(d, 'sample', sample_for(scenario)), patch.object(d, 'STORE', store), \
                patch.object(urllib.request, 'urlopen', fake_urlopen(calls, scenario)):
            loop, runner, code, status = asyncio.run(run_suite(scenario, root, server.port))
        time.sleep(0.1)
        server.close()
        files = {}
        for path in sorted(root.rglob('*')):
            if path.is_file():
                files[str(path.relative_to(root)).replace(runner.report['run_id'] if runner.report else '#', '<run>')] = path.read_bytes()
        return {'code': code, 'status_keys': sorted(status), 'log': loop.log, 'ollama': calls, 'frames': server.frames, 'files': files}


class Placeholders:
    def __init__(self):
        self.seen = {}

    def __call__(self, kind, value):
        key = (kind, value)
        if key not in self.seen:
            self.seen[key] = f'<{kind}{sum(1 for k in self.seen if k[0] == kind) + 1}>'
        return self.seen[key]


UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
HEX32 = re.compile(r'(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])')
TIMED = re.compile(r'"(elapsed_ms|median_ms|min_ms|max_ms|stdev_ms|started_at|finished_at|stop_ms|timestamp)": (-?[0-9.e+]+)')
LEGGIMI_MS = re.compile(r'ms=([0-9.]+)')
EXPIRES = re.compile(r'\d{4}-\d\d-\d\dT[0-9:.]+Z')


def normalize(text, names):
    text = UUID.sub(lambda m: names('uuid', m[0]), text)
    text = HEX32.sub(lambda m: names('id', m[0]), text)
    text = TIMED.sub(lambda m: f'"{m[1]}": <{"float" if "." in m[2] or "e" in m[2] else "int"}>', text)
    text = LEGGIMI_MS.sub('ms=<float>', text)
    text = re.sub(r'\\?"timestamp\\?": \d+', '"timestamp": <int>', text)
    text = re.sub(r'(Verifica Earendel \S+ )[0-9a-f]{8}', r'\1<run8>', text)
    return EXPIRES.sub('<expires>', text)


def canonical(result):
    names = Placeholders()
    shown = dict(result)
    shown['files'] = {k: normalize(v.decode('latin-1'), names) if not k.endswith(('.pdf',)) else hashlib.sha256(v).hexdigest()
                      for k, v in result['files'].items()}
    shown['log'] = [normalize(json.dumps(entry, default=str), names) for entry in result['log']]
    # Python's set iteration order decides the order of keep_alive requests: compare those as a set.
    # urllib timeouts: Python passes ints (2, 3); earendel-host's HttpRequest carries an f64, so
    # the replacement receives 2.0. Same timeout, other type: compared as numbers.
    ollama = [normalize(json.dumps([*entry[:3], float(entry[3])]), names) for entry in result['ollama']]
    grouped, run = [], []
    for entry in ollama:
        if '/api/generate' in entry:
            run.append(entry)
            continue
        grouped.extend(sorted(run))
        run = []
        grouped.append(entry)
    shown['ollama'] = grouped + sorted(run)
    shown['frames'] = [normalize(json.dumps(f), names) for f in result['frames']]
    return shown


SCENARIOS = {
    'all-pass': {},
    'mismatch-and-missing-medium': {'answers': {'arithmetic': '392', 'short': 'PRONTO!', 'extraction': 'nope'}, 'medium_missing': True},
    'user-activity': {'busy_at': 9},
    'stop-unconfirmed': {'stop_never': True},
    'slow-stop': {'stop_slow': True},
    'artifact-changed': {'changed': True},
    'artifact-changed-lease-held': {'changed': True, 'lease_seconds': 60},
    'stopped-during-idle': {'stop_at_sample': 29, 'stop_reason': 'stop'},
    'user-activity-during-idle': {'stop_at_sample': 29, 'stop_reason': 'user_activity'},
    'extended-short': {'suite': {**v.SUITES['extended'], 'cases': [c for c in v.SUITES['extended']['cases'] if c['repetition'] == 1
                                                                   and c['case_id'] not in ('idle-residency', 'long')][:9]}},
}


def main():
    python = {name: canonical(execute(s, 'python')) for name, s in SCENARIOS.items()}
    replaced = spec.SPEC['functions']
    for name in replaced:
        original = getattr(v, name)
        setattr(v, name, _module_proxy(name, original))
    spec.install_classes()
    differences = 0
    for name, s in SCENARIOS.items():
        rust = canonical(execute(s, 'rust'))
        if rust != python[name]:
            differences += 1
            print('DIFF', name)
            for key in python[name]:
                if python[name][key] != rust.get(key):
                    a, b = python[name][key], rust.get(key)
                    if isinstance(a, list) and isinstance(b, list):
                        for i, (x, y) in enumerate(zip(a, b)):
                            if x != y:
                                print('  ', key, i, '\n     python:', str(x)[:400], '\n     rust:  ', str(y)[:400])
                                break
                        if len(a) != len(b):
                            print('  ', key, 'lengths', len(a), len(b))
                    elif isinstance(a, dict) and isinstance(b, dict):
                        for k in sorted(set(a) | set(b)):
                            if a.get(k) != b.get(k):
                                lines = difflib.unified_diff(str(a.get(k)).splitlines(), str(b.get(k)).splitlines(), 'python', 'rust', n=2, lineterm='')
                                print('  ', key, k, '\n' + '\n'.join(list(lines)[:40]))
                    else:
                        print('  ', key, a, b)
        else:
            report = python[name]['files'].get('<run>/report.json', '')
            counts = re.search(r'"counts": (\{[^}]*\})', report)
            print('same', name, len(python[name]['log']), 'exchanges,', counts[1].replace('\n', '') if counts else '')
    print(f'{len(SCENARIOS)} scenarios, {differences} differences')
    return 1 if differences else 0


def _module_proxy(name, original):
    import shim  # noqa: PLC0415
    proxy = shim._proxy(v, name, original, spec.SPEC)
    return proxy


if __name__ == '__main__':
    sys.exit(main())
