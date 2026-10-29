"""Fake-Ollama scenario: skill learning on both hosts (M1.24, "the person always comes first").

One fake Ollama on a free loopback port (/api/ps lists the model; /api/chat streams chunked NDJSON
as Ollama does, or, in slow mode, one fragment and then nothing until the client goes away). Port
11434 and the task module's ports are refused at the socket level. For each host, on its own
learned-skills folder:

1. queue: after_job on a verified job (Python: developer_skill_learning.after_job; Rust: the host's
   `learn::native::after_job`);
2. draft: drain on an idle host with a lease; the writer call reaches the fake, the candidate lands;
3. yield: a second verified job is queued, its writer call starts in slow mode, and a new
   completion arrives (Python: developer_runtime.yield_learning(); Rust: learn::native::yield_learning,
   the first line of task_loop's handle_completion). The fake must see the connection closed at once.

Compared byte for byte between the hosts: the writer request bodies, the queued job files, the
candidate files, the done/ file, every log line, the records; and for the yield: the 'yielded'
record and log line, no candidate, the job still pending with attempts 1, and the closed socket.

    HOME=<scratch>/home EARENDEL_TEST_ISOLATION=1 PYTHONDONTWRITEBYTECODE=1 \\
      EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \\
      .../python3 -B tests/rust_port/skills/learning_ollama_scenario.py --scratch <dir>

Exit 1 on any difference.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))
import bridge  # noqa: E402

FORBIDDEN = (11434, 47321, 47322)
_connect = socket.create_connection
_open = asyncio.open_connection


def _no_live(address, *args, **kwargs):
    if tuple(address)[1] in FORBIDDEN:
        raise ConnectionRefusedError('scenario: no live services')
    return _connect(address, *args, **kwargs)


async def _no_live_async(host=None, port=None, *args, **kwargs):
    if port in FORBIDDEN:
        raise ConnectionRefusedError('scenario: no live services')
    return await _open(host, port, *args, **kwargs)


socket.create_connection = _no_live
asyncio.open_connection = _no_live_async

import developer_runtime  # noqa: E402
import developer_skill_learning as dsl  # noqa: E402
import developer_tools  # noqa: E402

MODEL = 'qwen3.6:35b-coding'
BODY = ('1. Read the request\'s exact output rules first and write them as tests before the parser.\n'
        '2. Build, then run the program on every example of the request with run_command and compare '
        'character by character; a mismatch means the program is wrong.\n'
        '- Pitfall: decoding bytes one at a time breaks accented letters; decode the whole input as UTF-8 '
        'first, because a multi-byte letter split across reads becomes two wrong characters.')
DRAFT = {'action': 'create', 'name': 'strict-format-reports',
         'description': 'Programs whose output format the request fixes exactly.', 'body': BODY,
         'why': 'The job fixed a decoding error after a mismatch.'}
REQUEST = 'Scrivi un programma che legge un CSV di vendite e stampa il totale per regione con due decimali.'
HISTORY = [{'step': 1, 'phase': 'skill_read', 'name': 'rust-cli'},
           {'step': 3, 'phase': 'tool', 'tool': 'run_check', 'ok': False, 'reason': 'compiler_errors'},
           {'step': 4, 'phase': 'check', 'profile': 'rust_build', 'ok': False, 'stderr': 'error[E0308]: mismatched types'},
           {'step': 5, 'phase': 'acceptance', 'ok': True}]
BRIEF = {'goal': 'Totals per region from a sales CSV, two decimals.'}


class Fake:
    """The fake Ollama: records each request; `slow` holds the chat stream open after one fragment."""

    def __init__(self):
        self.requests, self.closed, self.slow = [], [], False
        self.loop = asyncio.new_event_loop()
        self.started = threading.Event()
        self.chat_seen = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()
        self.started.wait()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.server = self.loop.run_until_complete(asyncio.start_server(self.serve, '127.0.0.1', 0))
        self.port = self.server.sockets[0].getsockname()[1]
        self.started.set()
        self.loop.run_forever()

    async def serve(self, reader, writer):
        head = await reader.readuntil(b'\r\n\r\n')
        lines = head.decode('iso-8859-1').split('\r\n')
        method, path = lines[0].split(' ')[:2]
        length = next((int(line.split(':', 1)[1]) for line in lines if line.lower().startswith('content-length:')), 0)
        body = await reader.readexactly(length) if length else b''
        if path == '/api/ps':
            data = json.dumps({'models': [{'name': MODEL, 'model': MODEL}]}).encode()
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '
                         + str(len(data)).encode() + b'\r\nConnection: close\r\n\r\n' + data)
            await writer.drain()
            writer.close()
            return
        self.requests.append(body)
        self.chat_seen.set()
        writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nTransfer-Encoding: chunked\r\n'
                     b'Connection: close\r\n\r\n')
        text = json.dumps(DRAFT)
        pieces = [text[:40], text[40:]] if not self.slow else [text[:40]]
        for piece in pieces:
            self._chunk(writer, {'model': MODEL, 'message': {'role': 'assistant', 'content': piece}, 'done': False})
            await writer.drain()
        if self.slow:
            started = time.monotonic()
            try:
                data = await reader.read()  # b'' when the client closes its socket
            except ConnectionResetError:
                data = b''  # closed with a reset: closed all the same
            self.closed.append({'eof': data == b'', 'after_s': round(time.monotonic() - started, 3)})
            writer.close()
            return
        self._chunk(writer, {'model': MODEL, 'message': {'role': 'assistant', 'content': ''}, 'done': True,
                             'done_reason': 'stop'})
        writer.write(b'0\r\n\r\n')
        try:
            await writer.drain()
        except ConnectionResetError:
            pass  # the client had everything it needed (done: true) and went
        writer.close()

    @staticmethod
    def _chunk(writer, value):
        data = (json.dumps(value) + '\n').encode()
        writer.write(f'{len(data):x}\r\n'.encode() + data + b'\r\n')


def tree(base):
    """Every file's bytes; usage.json with its time.time() stamps written as '<now>'."""
    out = {}
    for path in sorted(base.rglob('*')):
        if path.is_file():
            data = path.read_bytes()
            if path.name == 'usage.json':
                usage = json.loads(data)
                for job in usage['jobs'].values():
                    job['at'] = '<now>'
                data = json.dumps(usage).encode()
            out[str(path.relative_to(base))] = data
    return out


def python_host(fake, base):
    """The Python module, its chat_turn and resident() pointed at the fake."""
    original_turn, original_resident = developer_tools.chat_turn, dsl.resident

    async def chat_turn(*args, **kwargs):
        return await original_turn(*args, port=fake.port, **kwargs)
    out = {}
    with mock.patch.dict(os.environ, {dsl.ENV_DIR: str(base), dsl.ENV_SWITCH: '', dsl.ENV_CANDIDATES: ''}), \
            mock.patch.object(developer_tools, 'chat_turn', chat_turn), \
            mock.patch.object(dsl, 'resident', lambda model: original_resident(model, port=fake.port)):
        out['queue'] = dsl.after_job('job-1', {'ok': True}, HISTORY, REQUEST, 'rust', MODEL, brief=BRIEF)
        out['queued_file'] = (base / 'pending' / 'job-1.json').read_bytes()
        before = len(fake.requests)
        out['draft'] = asyncio.run(dsl.drain(lambda: True, lease=asyncio.Lock()))
        out['draft_bodies'] = fake.requests[before:]
        out['after_draft'] = tree(base)
        out['queue2'] = dsl.after_job('job-2', {'ok': True}, HISTORY, REQUEST, 'rust', MODEL, brief=BRIEF)
        fake.slow, fake.chat_seen = True, threading.Event()
        before = len(fake.requests)

        async def yielded():
            task = asyncio.create_task(dsl.drain(lambda: True, lease=asyncio.Lock()))
            developer_runtime._LEARNING.add(task)
            task.add_done_callback(developer_runtime._LEARNING.discard)
            while not fake.chat_seen.is_set():
                await asyncio.sleep(0.01)
            cancelled = developer_runtime.yield_learning()  # task_loop.handle_completion's first line
            return cancelled, await task
        out['cancelled'], out['yield'] = asyncio.run(yielded())
        time.sleep(0.3)
        out['yield_bodies'] = fake.requests[before:]
        out['closed'] = fake.closed[-1:] if fake.closed else []
        fake.slow = False
        out['after_yield'] = tree(base)
    return out


def rust_host(fake, base):
    """The Rust host's code (learn::native) in a bridge process whose environment names `base`."""
    env = {dsl.ENV_DIR: str(base), dsl.ENV_SWITCH: '', dsl.ENV_CANDIDATES: '', 'EARENDEL_TEST_ISOLATION': '1'}
    with mock.patch.dict(os.environ, env):
        rust = bridge.Bridge()
    scripts = str(ROOT / 'scripts')
    out = {}
    try:
        call = lambda name, **p: rust.call(f'developer_runtime.{name}', {'scripts': scripts, **p})  # noqa: E731
        out['queue'] = call('_learn_queue', args=['job-1', {'ok': True}, HISTORY, REQUEST, 'rust', MODEL], brief=BRIEF)
        out['queued_file'] = (base / 'pending' / 'job-1.json').read_bytes()
        before = len(fake.requests)
        out['draft'] = call('_learn_drain', port=fake.port)
        out['draft_bodies'] = fake.requests[before:]
        out['after_draft'] = tree(base)
        out['queue2'] = call('_learn_queue', args=['job-2', {'ok': True}, HISTORY, REQUEST, 'rust', MODEL], brief=BRIEF)
        fake.slow, fake.chat_seen = True, threading.Event()
        before = len(fake.requests)
        result = {}
        worker = threading.Thread(target=lambda: result.setdefault('records', call('_learn_drain', port=fake.port)))
        worker.start()
        fake.chat_seen.wait(30)
        out['cancelled'] = call('_learn_yield')  # task_loop.handle_completion's first line
        worker.join(30)
        out['yield'] = result.get('records')
        time.sleep(0.3)
        out['yield_bodies'] = fake.requests[before:]
        out['closed'] = fake.closed[-1:] if fake.closed else []
        fake.slow = False
        out['after_yield'] = tree(base)
    finally:
        rust.close()
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', required=True)
    arguments = parser.parse_args()
    scratch = Path(arguments.scratch)
    for side in ('py', 'rs'):
        if (scratch / side).exists():
            raise SystemExit(f'{scratch / side} exists: give a fresh scratch folder')
    fake = Fake()
    results = {'py': python_host(fake, scratch / 'py' / 'learned')}
    results['rs'] = rust_host(fake, scratch / 'rs' / 'learned')
    differences = []
    for key in results['py']:
        a, b = results['py'][key], results['rs'][key]
        if key == 'closed':
            a = [{'eof': c['eof'], 'prompt': c['after_s'] < 2} for c in a]
            b = [{'eof': c['eof'], 'prompt': c['after_s'] < 2} for c in b]
        if a != b:
            differences.append({'key': key, 'python': repr(a)[:1500], 'rust': repr(b)[:1500]})
    checks = {
        'candidate written': 'candidates/strict-format-reports.md' in results['py']['after_draft'],
        'one writer request per drain': len(results['py']['draft_bodies']) == 1 == len(results['py']['yield_bodies']),
        'yielded': (results['py']['yield'] or [{}])[-1].get('outcome') == 'yielded',
        'connection closed promptly (python)': bool(results['py']['closed']) and results['py']['closed'][0]['eof']
        and results['py']['closed'][0]['after_s'] < 2,
        'connection closed promptly (rust)': bool(results['rs']['closed']) and results['rs']['closed'][0]['eof']
        and results['rs']['closed'][0]['after_s'] < 2,
        'job still pending': 'pending/job-2.json' in results['py']['after_yield'],
    }
    print(json.dumps({'differences': len(differences), 'checks': checks,
                      'closed': {'python': results['py']['closed'], 'rust': results['rs']['closed']},
                      'body_bytes': len(results['py']['draft_bodies'][0]) if results['py']['draft_bodies'] else 0},
                     ensure_ascii=False))
    for item in differences:
        print(json.dumps(item, ensure_ascii=False))
    return 1 if differences or not all(checks.values()) else 0


if __name__ == '__main__':
    sys.exit(main())
