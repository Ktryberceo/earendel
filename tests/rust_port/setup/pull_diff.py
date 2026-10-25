"""Differential: prepare_models.py vs `earendel-setup prepare-models` against a fake Ollama.

The fake Ollama answers /api/tags, /api/pull (a scripted NDJSON stream, optionally paced),
/api/copy, /api/delete, /api/generate (the preload) and /api/ps; a local manifest stands in for
the Ollama registry (Python: `heavy_model.MANIFEST_URL` set by the harness; Rust:
`EARENDEL_HEAVY_MANIFEST_URL`). `sysctl` and `vm_stat` are fakes, so dual residency is decided
by the scenario. Compared: the EARENDEL_MODEL progress lines byte for byte, stderr, the exit
status, every request the fake saw (method, path, headers, body) and the Heavy state file
(without its `at` time stamp).
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HOME, SCRIPTS, SCRATCH, Report, base_env, fake_tools, fresh, python, rust, tail  # noqa: E402

L, M, H = 'qwen3.5:9b', 'qwen3.8:27b', 'qwen3.6:35b-coding'
E, V = 'qwen3-embedding:4b', 'qwen3-vl:8b'
SRC = {L: 'qwen3.5:9b-q4_K_M', M: 'qwen3.8:27b-q4_K_M', H: 'qwen3.6:35b-a3b-coding-mtp-q4_K_M'}
ALL_GGUF = {L: 'gguf', M: 'gguf', E: 'gguf', V: 'gguf'}


class Fake(BaseHTTPRequestHandler):
    scenario = {}
    installed = {}
    log = []
    pulls = 0

    def log_message(self, *args):
        pass

    def send(self, status, payload, chunked=False):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        if chunked:
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            self.wfile.write(b'%x\r\n%s\r\n0\r\n\r\n' % (len(data), data))
        else:
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    def handle_any(self):
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else b''
        Fake.log.append((self.command, self.path, [f'{k}: {v}' for k, v in self.headers.items()], body))
        s = Fake.scenario
        if self.path == '/manifest':
            return self.send(200, s.get('manifest', {'config': {'size': 5}, 'layers': [{'size': 90}]}))
        if self.path == '/api/tags':
            if 'tags' in s:
                return self.send(*s['tags'])
            models = [{'name': n, 'details': {'format': f} if f else {}} for n, f in Fake.installed.items()]
            return self.send(200, {'models': models})
        if self.path == '/api/ps':
            return self.send(*s.get('ps', (200, {'models': [{'name': n, 'size': 1} for n in s.get('loaded', [L])]})), chunked=True)
        if self.path == '/api/generate':
            model = json.loads(body).get('model')
            status, payload = s.get('warm', {}).get(model, (200, {'model': model, 'done': True, 'done_reason': 'load'}))
            if status == 'close':
                self.close_connection = True
                return
            return self.send(status, payload, chunked=True)
        if self.path == '/api/delete':
            status, payload = s.get('delete', (200, b''))
            name = json.loads(body).get('model')
            Fake.installed.pop(name, None)
            return self.send(status, payload)
        if self.path == '/api/copy':
            status, payload = s.get('copy', (200, b''))
            data = json.loads(body)
            if status == 200:
                Fake.installed[data['destination']] = 'gguf'
            return self.send(status, payload)
        if self.path == '/api/pull':
            name = json.loads(body).get('model')
            Fake.pulls += 1
            stream = s.get('streams', {}).get(name, s.get('stream', [b'{"status":"pulling manifest"}', b'{"status":"pulling","total":100,"completed":40}', b'{"status":"success"}']))
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson')
            self.end_headers()
            for line in stream:
                if isinstance(line, (int, float)):
                    self.wfile.flush()
                    time.sleep(line)
                    continue
                self.wfile.write(line + b'\n')
                if line == b'{"status":"success"}' and s.get('install_on_success', True):
                    Fake.installed[name] = 'gguf'
            self.wfile.flush()
            self.close_connection = True
            return
        self.send(404, {'error': 'unknown'})

    do_GET = do_POST = do_DELETE = handle_any


HARNESS = '''import os, sys
sys.path.insert(0, sys.argv[1])
import heavy_model
if os.environ.get('EARENDEL_HEAVY_MANIFEST_URL'):
    heavy_model.MANIFEST_URL = os.environ['EARENDEL_HEAVY_MANIFEST_URL']
import prepare_models
sys.argv = ['prepare_models.py', *sys.argv[2:]]
raise SystemExit(prepare_models.main())
'''

BIG = ('137438953472\n', 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 3000000.\nPages inactive: 1000.\nPages speculative: 1000.\n')
SMALL = ('34359738368\n', BIG[1])


def scenarios():
    s = {}
    s['ready-dual'] = dict(installed=ALL_GGUF, loaded=[L, M], memory=BIG)
    s['ready-single-small-memory'] = dict(installed=ALL_GGUF, loaded=[L], memory=SMALL)
    s['slots-1'] = dict(installed=ALL_GGUF, loaded=[L, M], memory=BIG, env={'EARENDEL_MODEL_SLOTS': '1'})
    s['dual-medium-evicted'] = dict(installed=ALL_GGUF, loaded=[L], memory=BIG)
    s['light-evicted'] = dict(installed=ALL_GGUF, loaded=[H, 'other:1b'], memory=SMALL)
    s['nothing-loaded'] = dict(installed=ALL_GGUF, loaded=[], memory=SMALL)
    s['fresh-install'] = dict(installed={}, loaded=[L], memory=SMALL)
    s['mlx-medium'] = dict(installed={**ALL_GGUF, M: 'safetensors'}, loaded=[L], memory=SMALL)
    s['stream-error'] = dict(installed={L: 'gguf'}, loaded=[L], memory=SMALL,
                             streams={SRC[M]: [b'{"status":"pulling","total":100,"completed":45}', b'{"error":"connection lost"}']})
    s['stream-odd-numbers'] = dict(installed={L: 'gguf'}, memory=SMALL, streams={SRC[M]: [
        b'{"status":"pulling","total":300,"completed":450}', b'{"total":0,"completed":5}', b'{"total":7.5,"completed":-2}',
        b'{"status":"success","total":1e9,"completed":2.5e8}', b'{"status":"verifying","total":3}']})
    s['stream-null-completed'] = dict(installed={L: 'gguf'}, memory=SMALL, streams={SRC[M]: [b'{"status":"success","total":5,"completed":null}']})
    s['stream-str-total'] = dict(installed={L: 'gguf'}, memory=SMALL, streams={SRC[M]: [b'{"status":"success","total":"5","completed":1}']})
    s['stream-invalid-json'] = dict(installed={L: 'gguf'}, memory=SMALL, streams={SRC[M]: [b'{"status":"pulling"}', b'{oops']})
    s['stream-blank-line'] = dict(installed={L: 'gguf'}, memory=SMALL, streams={SRC[M]: [b'']})
    s['stream-list-line'] = dict(installed={L: 'gguf'}, memory=SMALL, streams={SRC[M]: [b'[1, 2]']})
    s['stream-no-success'] = dict(installed={L: 'gguf'}, memory=SMALL, streams={SRC[M]: [b'{"status":"pulling","total":10,"completed":10}']})
    s['success-not-installed'] = dict(installed={L: 'gguf'}, memory=SMALL, install_on_success=False)
    s['stream-paced'] = dict(installed={L: 'gguf', M: 'gguf', V: 'gguf'}, memory=SMALL, loaded=[L], streams={E: [
        b'{"status":"pulling","total":1000,"completed":100}', 0.8, b'{"status":"pulling","total":1000,"completed":600}', 0.8,
        b'{"status":"success"}']})
    s['copy-fails'] = dict(installed={L: 'gguf'}, memory=SMALL, copy=(500, {'error': 'disk full'}))
    s['delete-fails'] = dict(installed={**ALL_GGUF, L: 'safetensors'}, memory=SMALL, delete=(404, {'error': 'gone'}))
    s['warm-light-500'] = dict(installed=ALL_GGUF, memory=SMALL, warm={L: (500, {'error': 'llama runner process has terminated: exit status 2'})})
    s['warm-light-404'] = dict(installed=ALL_GGUF, memory=SMALL, warm={L: (404, {'error': "model 'qwen3.5:9b' not found"})})
    s['warm-light-text'] = dict(installed=ALL_GGUF, memory=SMALL, warm={L: (500, b'not json')})
    s['warm-light-empty-error'] = dict(installed=ALL_GGUF, memory=SMALL, warm={L: (503, {'error': ''})})
    s['warm-light-close'] = dict(installed=ALL_GGUF, memory=SMALL, warm={L: ('close', None)})
    s['warm-medium-fails'] = dict(installed=ALL_GGUF, memory=BIG, loaded=[L, M], warm={M: (500, {'error': 'oom'})})
    s['ps-fails'] = dict(installed=ALL_GGUF, memory=SMALL, ps=(500, {'error': 'x'}))
    s['ps-odd'] = dict(installed=ALL_GGUF, memory=SMALL, ps=(200, {'models': [{'name': 'zeta:1'}, {'name': 'alpha:2'}, {'name': H}]}))
    s['tags-invalid'] = dict(tags=(200, b'{"models": ['), memory=SMALL)
    s['tags-list'] = dict(tags=(200, [1]), memory=SMALL)
    s['tags-bad-item'] = dict(tags=(200, {'models': ['x']}), memory=SMALL)
    s['tags-500'] = dict(tags=(500, {'error': 'boom'}), memory=SMALL)
    s['heavy-mlx-replaced'] = dict(installed={**ALL_GGUF, H: 'safetensors'}, memory=BIG, loaded=[L, M])
    s['heavy-mlx-replacement-fails'] = dict(installed={**ALL_GGUF, H: 'safetensors'}, memory=SMALL,
                                            streams={SRC[H]: [b'{"error":"connection lost"}']})
    s['heavy-cmd-installed'] = dict(installed={H: 'gguf'}, args=['heavy'], memory=SMALL)
    s['heavy-cmd-download'] = dict(installed={}, args=['heavy'], memory=SMALL)
    s['heavy-cmd-no-size'] = dict(installed={}, args=['heavy'], memory=SMALL, manifest={'config': {'size': 5}})
    s['heavy-cmd-stream-error'] = dict(installed={}, args=['heavy'], memory=SMALL, streams={SRC[H]: [b'{"total":100,"completed":3}', b'{"error":"x"}']})
    s['bad-args'] = dict(args=['both'], memory=SMALL)
    s['no-args'] = dict(args=[], memory=SMALL)
    s['bad-context'] = dict(env={'EARENDEL_NUM_CTX': '4096'}, memory=SMALL)
    return s


def heavy_state():
    path = HOME / 'Library/Application Support/Earendel/heavy-download.json'
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    data.pop('at', None)
    return data


def main():
    fake_tools()
    report = Report('prepare-models')
    server = ThreadingHTTPServer(('127.0.0.1', 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}'
    harness = SCRATCH / 'pull' / 'harness.py'
    harness.parent.mkdir(parents=True, exist_ok=True)
    harness.write_text(HARNESS)
    support = HOME / 'Library/Application Support/Earendel'
    try:
        for name, sc in scenarios().items():
            results = []
            for side in ('python', 'rust'):
                Fake.scenario, Fake.installed, Fake.log = sc, dict(sc.get('installed', {})), []
                fake_dir = fresh(SCRATCH / 'pull' / 'fake' / side)
                (fake_dir / 'memsize').write_text(sc['memory'][0])
                (fake_dir / 'vm_stat').write_text(sc['memory'][1])
                if support.exists():
                    shutil.rmtree(support)
                env = base_env(OLLAMA_URL=url, FAKE_DIR=fake_dir, EARENDEL_HEAVY_MANIFEST_URL=f'{url}/manifest', OLLAMA_MODELS=HOME)
                env.update(sc.get('env', {}))
                args = sc.get('args', ['startup'])
                if side == 'python':
                    code, out, err = python(harness, [str(SCRIPTS), *args], env)
                else:
                    code, out, err = rust('prepare-models', args, env)
                results.append((code, out.decode(), tail(err), list(Fake.log), heavy_state()))
            p, r = results
            if os.environ.get('DIFF_SHOW') in (name, 'all'):
                print(f'== {name}: exit {p[0]}\n{p[1]}{p[2]}\nrequests: {[x[:2] for x in p[3]]}\nstate: {p[4]}')
            report.check(f'{name}/exit', p[0], r[0])
            report.check(f'{name}/stdout', p[1], r[1])
            report.check(f'{name}/stderr', p[2], r[2])
            report.check(f'{name}/requests', [x[:2] for x in p[3]], [x[:2] for x in r[3]])
            for i, (a, b) in enumerate(zip(p[3], r[3])):
                report.check(f'{name}/request{i}', a, b)
            report.check(f'{name}/heavy-state', p[4], r[4])
    finally:
        server.shutdown()
        server.server_close()
    sys.exit(report.done())


if __name__ == '__main__':
    main()
