"""Differential: resident_model.touch in Python and in Rust against the same fake Ollama.

    cd tests && HOME=<scratch>/home EARENDEL_TEST_ISOLATION=1 EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \
        <app python3.12> -B rust_port/resident_touch_diff.py [--quick]

Each case serves one reply to POST /api/generate; both hosts call `touch(model)` against it. Compared:
the request (method, path, headers, body bytes) and the outcome (the returned text, or the
exception's class and message). The `timeout` case waits for the real 180 s timeout on both sides
(run concurrently); `--quick` skips it. Port 11434 is refused at the socket level in this process
and the Rust side refuses it under test isolation: nothing reaches a live Ollama.
"""
import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))

_create_connection = socket.create_connection
_connect = socket.socket.connect


def _refuse(address):
    if isinstance(address, tuple) and len(address) >= 2 and address[1] == 11434:
        raise ConnectionRefusedError(61, 'live Ollama port refused by resident_touch_diff')


def create_connection(address, *args, **kwargs):
    _refuse(address)
    return _create_connection(address, *args, **kwargs)


def connect(self, address):
    _refuse(address)
    return _connect(self, address)


socket.create_connection = create_connection
socket.socket.connect = connect

import bridge  # noqa: E402
import resident_model as resident  # noqa: E402
from specs import resident_model as spec  # noqa: E402


def body(data, status=200, chunks=None):
    return {'status': status, 'data': json.dumps(data).encode() if not isinstance(data, bytes) else data, 'chunks': chunks}


LONG = 'The answer you want is Rome, said "Arc", and it\'s not è Paris… ' * 3
CASES = {
    'paris': body({'model': 'm', 'response': 'paris', 'done': True}),
    'Parigi': body({'model': 'm', 'response': ' Parigi.\n', 'done': True}),
    'PARIS caps': body({'model': 'm', 'response': 'PARIS', 'done': True}),
    'wrong answer': body({'model': 'm', 'response': 'Rome', 'done': True}),
    'wrong long answer (repr, 80 code points)': body({'model': 'm', 'response': LONG.replace('Paris', 'Pa ris'), 'done': True}),
    'wrong answer with quote': body({'model': 'm', 'response': "it's Lyon", 'done': True}),
    'whitespace only': body({'model': 'm', 'response': ' \n\t', 'done': True}),
    'empty response': body({'model': 'm', 'response': '', 'done': True}),
    'no response key': body({'model': 'm', 'done': True}),
    'null response': body({'model': 'm', 'response': None}),
    'error field': body({'error': 'cache: offset 7049 exceeds 7048 stored keys'}),
    'error dict': body({'error': {'code': 7, 'why': ['a', 1.5, None, True]}}),
    'error number': body({'error': 0.1}),
    'falsy error then paris': body({'error': '', 'response': 'Paris'}),
    'http 500 with error': body({'error': 'llama runner process has terminated: exit status 2'}, status=500),
    'http 404': body({'error': "model 'm' not found"}, status=404),
    'empty body': body(b''),
    'list body': body([1, 2]),
    'number response': body({'response': 5}),
    'invalid json': body(b'{"response": '),
    'chunked body': body({'model': 'm', 'response': 'Paris', 'done': True}, chunks=7),
    'chunked wrong': body({'model': 'm', 'response': 'Berlin', 'done': True}, chunks=3),
    'timeout': {'timeout': True},
}
# Known, outside touch: the host crate's json errors carry no position (S4-setup-plan §5); the
# class (JSONDecodeError) must still match.
KNOWN_MESSAGE = {'invalid json'}


class Fake:
    def __init__(self, case):
        self.case = case
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                # The Host header names the fake's own port, which differs per side.
                fake.requests.append({'method': self.command, 'path': self.path,
                                      'headers': sorted((k.lower(), '127.0.0.1:PORT' if k.lower() == 'host' else v)
                                                        for k, v in self.headers.items()),
                                      'body': raw.decode('utf-8', 'replace')})
                c = fake.case
                if c.get('timeout'):
                    time.sleep(200)
                    return
                self.send_response(c['status'])
                self.send_header('Content-Type', 'application/json')
                if c['chunks']:
                    self.send_header('Transfer-Encoding', 'chunked')
                    self.end_headers()
                    data, n = c['data'], c['chunks']
                    step = max(1, len(data) // n)
                    for i in range(0, len(data), step):
                        part = data[i:i + step]
                        self.wfile.write(b'%x\r\n%s\r\n' % (len(part), part))
                    self.wfile.write(b'0\r\n\r\n')
                else:
                    self.send_header('Content-Length', str(len(c['data'])))
                    self.end_headers()
                    self.wfile.write(c['data'])

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def outcome(call):
    started = time.monotonic()
    try:
        value = ('ok', call())
    except Exception as error:  # noqa: BLE001 - compared as data
        value = ('raise', type(error).__name__, str(error))
    return value, round(time.monotonic() - started)


def python_touch(url, model):
    original = resident.OLLAMA_URL
    resident.OLLAMA_URL = url
    try:
        return outcome(lambda: resident.touch(model))
    finally:
        resident.OLLAMA_URL = original


def rust_touch(url, model):
    state = {name: getattr(resident, name) for name in spec.RESIDENT_STATE}
    state['OLLAMA_URL'] = url
    return outcome(lambda: spec.result(bridge.shared().call('resident_model.touch', {'model': model, '_over': {}}, state)))


def run_case(name, case, model='qwen3.5:9b'):
    sides = {}
    for side, call in (('python', python_touch), ('rust', rust_touch)):
        fake = Fake(case)
        try:
            result, seconds = call(fake.url, model)
        finally:
            if not case.get('timeout'):
                fake.close()
        sides[side] = {'outcome': result, 'requests': fake.requests, 'seconds': seconds}
    return sides


def run_timeout(model='qwen3.5:9b'):
    """Both sides at once: each waits its own 180 s."""
    sides, threads = {}, []
    for side, call in (('python', python_touch), ('rust', rust_touch)):
        fake = Fake(CASES['timeout'])

        def work(side=side, call=call, fake=fake):
            result, seconds = call(fake.url, model)
            sides[side] = {'outcome': result, 'requests': fake.requests, 'seconds': seconds}
        thread = threading.Thread(target=work)
        thread.start()
        threads.append(thread)
    for thread in threads:
        thread.join()
    return sides


def main():
    quick = '--quick' in sys.argv
    differences = 0
    total = 0
    for name, case in CASES.items():
        if case.get('timeout'):
            if quick:
                continue
            sides = run_timeout()
        else:
            sides = run_case(name, case)
        total += 1
        py, rs = sides['python'], sides['rust']
        same = py['outcome'] == rs['outcome'] and py['requests'] == rs['requests']
        if name in KNOWN_MESSAGE and not same:
            same = py['outcome'][:2] == rs['outcome'][:2] and py['requests'] == rs['requests']
            if same:
                print(f"known {name}: python {py['outcome'][2]!r}, rust {rs['outcome'][2]!r}")
        if name == 'timeout':
            same = same and abs(py['seconds'] - rs['seconds']) <= 2
        differences += not same
        print(f"{'same' if same else 'DIFF'}  {name}: {py['outcome']}" + (f"  ({py['seconds']} s / {rs['seconds']} s)" if name == 'timeout' else ''))
        if not same:
            print('   python:', json.dumps(py, ensure_ascii=False))
            print('   rust:  ', json.dumps(rs, ensure_ascii=False))
    request = sides['python']['requests'][0] if sides['python']['requests'] else None
    if request:
        print('request body:', request['body'])
    print(f'{total} cases, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
