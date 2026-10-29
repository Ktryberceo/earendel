"""Differential: resident_model and heavy_model in Python vs Rust against a fake Ollama.

    HOME=<scratch>/home EARENDEL_CORE_BRIDGE=… <app python3.12> -B tests/rust_port/resident_heavy_diff.py

A fake Ollama (and registry manifest) on a loopback port answers each case with one of many
replies: valid, empty, chunked, invalid JSON, non-dict, odd names and sizes, HTTP errors with
Ollama's error body, a closed port. Every case runs the unchanged Python function in a worker
process (no shim) and the Rust port through the shim proxies, each on a fresh copy of the
support folder ($HOME/Library/Application Support/Earendel; HOME must be a scratch folder), and
compares the result or the exception class (and message, except JSON decoder positions), plus
the files left in the support folder (`at` timestamps and log time stamps masked).
`subprocess.check_output` (dual_residency) and `time.sleep` (hold) are replaced by the same
fakes on both sides; nothing reaches the real Ollama port, Docker or the founder's state.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import random
import re
import shutil
import socket
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HOME = Path(os.environ['HOME'])
SUPPORT = HOME / 'Library/Application Support/Earendel'
assert 'scratchpad' in str(HOME) or 'tmp' in str(HOME), 'run with HOME=<scratch>/home'

M = ['qwen3.5:9b', 'qwen3.8:27b', 'qwen3.6:35b-coding']
REPLIES = [
    (200, {'models': [{'name': M[0], 'size': 10}, {'name': M[2], 'size': 7}]}),
    (200, {'models': [{'name': M[2], 'size': 2 ** 40, 'details': {'format': 'gguf'}}, {'name': M[2]}]}),
    (200, {'models': []}), (200, {'models': None}), (200, {}), (200, []), (200, 'text'), (200, {'models': 'ab'}),
    (200, {'models': {'a': 1}}), (200, {'models': [1, None, {'name': ''}, {'name': 5}, {'x': 1}]}),
    (200, {'models': [{'name': M[0], 'size': 'big'}]}), (200, {'models': [{'name': M[1], 'size': 3.5}]}),
    (200, {'models': [{'name': [1]}]}), (200, b''), (200, b'not json'), (200, b'\xff\xfe'),
    (200, {'config': {'size': 5}, 'layers': [{'size': 100}, {'size': 200}]}),
    (200, {'config': {'size': 5}}), (200, {'config': {'size': True}, 'layers': [{'size': 1}]}),
    (200, {'config': 'x', 'layers': [{'size': 1}]}), (200, {'config': {'size': 1}, 'layers': 'ab'}),
    (200, {'config': {'size': -1}, 'layers': [{'size': 2}]}), (200, {'layers': [{'size': 0}]}),
    (500, {'error': 'llama runner process has terminated: exit status 2'}), (404, {'error': "model 'x' not found"}),
    (200, {'version': '0.12.6'}), ('chunked', {'models': [{'name': M[1], 'size': 1}]}), ('close', None),
]


class Fake(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    reply = REPLIES[0]
    bodies = []

    def log_message(self, *args):
        pass

    def answer(self):
        status, body = Fake.reply
        if status == 'close':
            self.close_connection = True
            return
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        if status == 'chunked':
            self.send_response(200)
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            self.wfile.write(b'%x\r\n%s\r\n0\r\n\r\n' % (len(data), data))
            return
        self.send_response(status)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.answer()

    def do_POST(self):
        Fake.bodies.append(self.rfile.read(int(self.headers['Content-Length'])))
        self.answer()


WORKER = r'''
import json, sys, subprocess, time, os
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
import resident_model as resident, heavy_model as heavy
from fakes import install
for line in sys.stdin:
    case = json.loads(line)
    install(case, resident, heavy)
    module = resident if case['module'] == 'resident_model' else heavy
    try:
        value = getattr(module, case['function'])(*case['args'])
        if case['function'] == 'ownership':
            with value:
                value = heavy.busy()
        print(json.dumps({'ok': json.loads(json.dumps(value, default=str))}), flush=True)
    except BaseException as error:
        print(json.dumps({'raise': [c.__name__ for c in type(error).__mro__], 'message': str(error)}), flush=True)
'''

FAKES = r'''
import subprocess, time
STATS = 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: {free}.\nPages inactive: 1000.\nPages speculative: 1000.\n'
def install(case, resident, heavy):
    resident.OLLAMA_URL = case['url']
    heavy.MANIFEST_URL = case['url'] + '/v2/manifest'
    memory, free = case['memory']
    outputs = [str(memory).encode(), STATS.format(free=free)]
    def check_output(argv, text=False, timeout=None):
        return outputs.pop(0) if outputs else b''
    subprocess.check_output = check_output
    windows = list(case['windows'])
    time.sleep = lambda s: None
    if not hasattr(resident, '_original_window_open'):
        resident._original_window_open = resident.window_open
    resident.window_open = (lambda: windows.pop(0)) if case['function'] == 'hold' else resident._original_window_open
'''


def mask(text):
    text = re.sub(r'"at": [0-9.e+]+', '"at": T', text)
    return re.sub(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ ', 'STAMP ', text)


def support_files():
    if not SUPPORT.exists():
        return None
    return sorted((p.name, mask(p.read_text(errors='replace')) if p.is_file() else None) for p in SUPPORT.iterdir())


def normal(outcome):
    if 'raise' in outcome:
        kind = outcome['raise'][0]
        message = '' if kind in ('JSONDecodeError', 'UnicodeDecodeError', 'RemoteDisconnected') else outcome['message']
        return ('raise', kind, message)
    value = outcome['ok']
    if isinstance(value, dict) and 'free_bytes' in value:
        value = {**value, 'free_bytes': 'live disk measurement'}
    return ('ok', value)


def rust_call(case, modules):
    sys.path.insert(0, str(HERE))
    resident, heavy = modules
    fakes = {}
    exec(FAKES, fakes)
    fakes['install'](case, resident, heavy)
    module = resident if case['module'] == 'resident_model' else heavy
    try:
        value = getattr(module, case['function'])(*case['args'])
        if case['function'] == 'ownership':
            with value:
                value = heavy.busy()
        return {'ok': json.loads(json.dumps(value, default=str))}
    except BaseException as error:  # noqa: BLE001 - compared
        return {'raise': [c.__name__ for c in type(error).__mro__], 'message': str(error)}


CASES = [
    ('resident_model', 'loaded_names', []), ('resident_model', 'post', [{'model': 'm', 'keep_alive': -1}]),
    ('resident_model', 'warm', [M[0]]), ('resident_model', 'soften', [M[1]]), ('resident_model', 'ensure_resident', [M[0]]),
    ('resident_model', 'ensure_resident', [M[2]]), ('resident_model', 'dual_residency', []), ('resident_model', 'note', [M[1]]),
    ('resident_model', 'note', ['qwen3-vl:8b']), ('resident_model', 'remember', [M[2]]), ('resident_model', 'remembered', []),
    ('resident_model', 'record', ['line  \n']), ('resident_model', 'others', [M[0]]), ('resident_model', 'others', ['x']),
    ('resident_model', 'support_dir', []), ('resident_model', 'state_path', []), ('resident_model', 'log_path', []),
    ('resident_model', 'hold', []), ('resident_model', 'window_open', []),
    ('heavy_model', 'inventory', []), ('heavy_model', 'status', []), ('heavy_model', 'status', [True]),
    ('heavy_model', 'download_metadata', []), ('heavy_model', 'read_state', []), ('heavy_model', 'busy', []),
    ('heavy_model', 'write_state', ['downloading', 'm', 'd', 43]), ('heavy_model', 'disk_location', []),
    ('heavy_model', 'directory', []), ('heavy_model', 'ownership', []),
]
STATES = [None, '{"phase": "downloading", "detail": "part", "percent": 40}', '{"phase": "error", "detail": "x"}',
          '[]', 'not json', '{"phase": "checking"}']


def main():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        closed = f'http://127.0.0.1:{probe.getsockname()[1]}'
    url = f'http://127.0.0.1:{server.server_port}'
    work = Path(os.environ.get('TMPDIR', '/tmp')) / 'resident-heavy-diff'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (work / 'fakes.py').write_text(FAKES)
    worker = subprocess.Popen([sys.executable, '-B', '-c', WORKER, str(ROOT / 'scripts'), str(work)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(ROOT / 'scripts'))
    import shim  # noqa: E402
    replaced = shim.install(['resident_model', 'heavy_model'])
    shim.rebind(replaced)
    import resident_model
    import heavy_model
    rng = random.Random(1)
    cases = diffs = 0
    try:
        for index in range(1500):
            module, function, args = rng.choice(CASES)
            case = {'module': module, 'function': function, 'args': args,
                    'url': closed if rng.random() < 0.08 else url,
                    'memory': rng.choice([(64 * 1024 ** 3, 3000000), (64 * 1024 ** 3, 1000), (32 * 1024 ** 3, 3000000),
                                          ('junk', 1)]),
                    'windows': rng.choice([[False, False], [True, False, False], [False, True, False, False]])}
            reply = rng.choice(REPLIES)
            saved_state = rng.choice(STATES)
            outcomes = []
            for side in ('python', 'rust'):
                shutil.rmtree(SUPPORT, ignore_errors=True)
                SUPPORT.mkdir(parents=True)
                if saved_state is not None:
                    (SUPPORT / 'heavy-download.json').write_text(saved_state)
                Fake.reply, Fake.bodies = reply, []
                if side == 'python':
                    worker.stdin.write(json.dumps(case) + '\n')
                    worker.stdin.flush()
                    outcome = json.loads(worker.stdout.readline())
                else:
                    outcome = rust_call(case, (resident_model, heavy_model))
                outcomes.append((normal(outcome), support_files(), list(Fake.bodies)))
            cases += 1
            if outcomes[0] != outcomes[1]:
                diffs += 1
                if diffs <= 10:
                    print('DIFF', function, args, reply, saved_state, '\n  python:', repr(outcomes[0])[:600],
                          '\n  rust:  ', repr(outcomes[1])[:600])
    finally:
        worker.stdin.close()
        worker.wait(timeout=10)
        server.shutdown()
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(SUPPORT, ignore_errors=True)
    print(f'resident/heavy: {cases} cases, {diffs} differences ({sys.version.split()[0]})')
    return 1 if diffs else 0


if __name__ == '__main__':
    sys.exit(main())
