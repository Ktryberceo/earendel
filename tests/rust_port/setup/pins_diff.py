"""Differential: pin-chat-models.py vs `earendel-setup pin-chat-models` / `plugin-source`.

1. Plug-in sources, byte for byte: `budget_source()` (CHAT_NUM_CTX 32768 and 8192) and
   `file_tool_source()` from the repo's scripts and from mutated copies (CRLF and CR line
   endings, import lines moved, indented, repeated or missing, the replaced strings twice,
   non-ASCII text, a missing file, invalid UTF-8).
2. Open WebUI admin requests against a fake Open WebUI and a fake Ollama, in many scenarios:
   every request (method, path, header lines in order, body bytes), the fake docker calls
   (argv and SQL), stderr and the exit status.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SCRIPTS, SCRATCH, Report, base_env, docker_calls, fake_tools, fresh, python, rust, tail  # noqa: E402

PLUGIN_FILES = ['developer_intent.py', 'frontend_prototype.py', 'file_contract.py', 'write_file_tool.py', 'calculator.py',
                'rea_intent.py', 'reasoning.py', 'context_budget.py', 'see_image_filter.py', 'pin-chat-models.py', 'chat_context.py']


def copy_scripts(target):
    fresh(target)
    for name in PLUGIN_FILES:
        shutil.copy(SCRIPTS / name, target / name)
    return target


def mutate(folder, kind):
    def edit(name, fn):
        p = folder / name
        p.write_bytes(fn(p.read_bytes()))
    if kind == 'crlf':
        for n in PLUGIN_FILES[:8]:
            edit(n, lambda b: b.replace(b'\n', b'\r\n'))
    elif kind == 'cr':
        edit('reasoning.py', lambda b: b.replace(b'\n', b'\r'))
    elif kind == 'indented-imports':
        edit('file_contract.py', lambda b: b.replace(b'from developer_intent import', b'    from developer_intent import'))
    elif kind == 'repeated':
        edit('context_budget.py', lambda b: b + b'\nCHAT_NUM_CTX = 32768\nfrom reasoning import _text_of, apply_request, choose\n')
        edit('reasoning.py', lambda b: b'from calculator import answer_matches, extract\n' + b)
    elif kind == 'missing-imports':
        edit('reasoning.py', lambda b: b.replace(b'from calculator import answer_matches, extract\n', b''))
        edit('context_budget.py', lambda b: b.replace(b'CHAT_NUM_CTX = 32768', b'CHAT_NUM_CTX=32768'))
    elif kind == 'unicode':
        edit('calculator.py', lambda b: b + '\n# perché — ok ✓ 𝔘\n'.encode())
        edit('write_file_tool.py', lambda b: b'\xef\xbb\xbf' + b)
    elif kind == 'no-trailing-newline':
        edit('context_budget.py', lambda b: b.rstrip(b'\n'))
        edit('file_contract.py', lambda b: b + b'from frontend_prototype import x')
    elif kind == 'missing-file':
        (folder / 'rea_intent.py').unlink()
    elif kind == 'invalid-utf8':
        edit('frontend_prototype.py', lambda b: b + b'\n# \xff\xfe bad\n')
    elif kind == 'empty':
        for n in PLUGIN_FILES[:8]:
            (folder / n).write_bytes(b'')


def plugin_sources(report):
    harness = '''import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location('pin', Path(sys.argv[1]) / 'pin-chat-models.py')
pin = importlib.util.module_from_spec(spec); spec.loader.exec_module(pin)
if sys.argv[3] != '-': pin.CHAT_NUM_CTX = int(sys.argv[3])
text = pin.budget_source() if sys.argv[2] == 'budget' else pin.file_tool_source()
sys.stdout.buffer.write(text.encode('utf-8', 'surrogateescape'))
'''
    (SCRATCH / 'pins').mkdir(parents=True, exist_ok=True)
    h = SCRATCH / 'pins' / 'harness.py'
    h.write_text(harness)
    kinds = ['repo', 'crlf', 'cr', 'indented-imports', 'repeated', 'missing-imports', 'unicode', 'no-trailing-newline',
             'missing-file', 'invalid-utf8', 'empty']
    for kind in kinds:
        folder = SCRIPTS if kind == 'repo' else copy_scripts(SCRATCH / 'pins' / kind)
        if kind != 'repo':
            mutate(folder, kind)
        for which in ('budget', 'file-tool'):
            for ctx in ('32768', '8192'):
                env = base_env(EARENDEL_SCRIPTS_DIR=folder, EARENDEL_NUM_CTX=ctx)
                p = python(h, [str(folder), 'budget' if which == 'budget' else 'tool', '-'], env)
                r = rust('plugin-source', [which], env)
                ok = (p[0], p[1], tail(p[2]).splitlines()[-1:] if p[0] else '')
                ko = (r[0], r[1], tail(r[2]).splitlines()[-1:] if r[0] else '')
                report.check(f'{kind}/{which}/{ctx}', ok, ko)


# ----------------------------------------------------------------------------- admin requests

class State:
    log = []
    scenario = {}


def reply_for(method, path):
    s = State.scenario
    for (m, prefix), answer in s.get('routes', {}).items():
        if m == method and path.startswith(prefix):
            return answer
    return s.get('default', (200, {'ok': True}))


class Fake(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def handle_any(self):
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else b''
        State.log.append((self.command, self.path, [f'{k}: {v}' for k, v in self.headers.items()], body))
        status, payload = reply_for(self.command, self.path)
        if status == 'close':
            self.close_connection = True
            return
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_DELETE = handle_any


M = ['qwen3.5:9b', 'qwen3.8:27b', 'qwen3.6:35b-coding']


def scenarios():
    tags_all = {'models': [{'name': m} for m in M] + [{'name': 'qwen3-vl:8b'}, {'model': 'llama3:8b'}]}
    base = {
        ('GET', '/api/tags'): (200, tags_all),
        ('POST', '/api/v1/auths/signin'): (200, {'token': 'TOKEN-1'}),
        ('GET', '/api/v1/models/all'): (200, [{'id': M[0]}, {'id': 'qwen3.5:4b'}, {'id': 'other'}, 'junk']),
        ('GET', '/api/v1/tools/id/'): (200, {'id': 'write_file'}),
        ('POST', '/api/v1/tools/'): (200, {'id': 'write_file'}),
        ('GET', '/api/v1/functions/id/'): (200, {}),
        ('POST', '/api/v1/functions/id/see_image/update'): (200, {'is_active': True, 'is_global': False}),
        ('POST', '/api/v1/functions/id/context_budget/update'): (200, {'is_active': False, 'is_global': True}),
        ('POST', '/api/v1/functions/'): (200, {'ok': 1}),
        ('GET', '/api/v1/retrieval/config'): (200, {'RAG_FULL_CONTEXT': False, 'CHUNK_SIZE': 1000, 'nested': {'a': [1, 2.5, None]}}),
        ('POST', '/api/v1/models/'): (200, {'is_active': True}),
        ('GET', '/api/v1/tasks/config'): (200, {'ENABLE_TITLE_GENERATION': False, 'TITLE_GENERATION_PROMPT_TEMPLATE': 'old', 'x': 'é'}),
        ('GET', '/api/models'): (200, {'data': [{'id': M[0]}, {'id': M[1]}, 'skip']}),
    }
    out = {'all-ok': {'routes': dict(base)}}

    def variant(name, env=None, docker=None, **changes):
        routes = dict(base)
        for key, value in changes.get('routes', {}).items():
            routes[key] = value
        for key in changes.get('drop', []):
            routes.pop(key, None)
        out[name] = {'routes': routes, 'env': env or {}, 'docker': docker or {}, 'default': changes.get('default', (200, {'ok': True}))}

    variant('signin-refused', routes={('POST', '/api/v1/auths/signin'): (401, {'detail': 'no'})})
    variant('signin-no-token', routes={('POST', '/api/v1/auths/signin'): (200, {'token': ''})})
    variant('signin-text-error', routes={('POST', '/api/v1/auths/signin'): (500, b'<html>oops</html>')})
    variant('signin-int-token', routes={('POST', '/api/v1/auths/signin'): (200, {'token': 12345})})
    variant('no-chat-models', routes={('GET', '/api/tags'): (200, {'models': [{'name': 'qwen3-vl:8b'}]})})
    variant('tags-500', routes={('GET', '/api/tags'): (500, {'error': 'x'})})
    variant('tags-odd', routes={('GET', '/api/tags'): (200, {'models': [{'name': M[1]}, {'name': ''}, {'model': M[0]}, {'name': 7}, {'name': True}]})})
    variant('tags-dict-models', routes={('GET', '/api/tags'): (200, {'models': {'qwen3.5:9b': 1}})})
    variant('tags-list-name', routes={('GET', '/api/tags'): (200, {'models': [{'name': M[0]}, {'name': ['x']}]})})
    variant('only-heavy', routes={('GET', '/api/tags'): (200, {'models': [{'name': M[2]}]})})
    variant('tool-missing', routes={('GET', '/api/v1/tools/id/'): (404, {'detail': 'not found'})})
    variant('tool-create-fails', routes={('GET', '/api/v1/tools/id/'): (404, b''), ('POST', '/api/v1/tools/'): (400, {'detail': 'bad'})})
    variant('functions-missing', routes={('GET', '/api/v1/functions/id/'): (404, {}), ('POST', '/api/v1/functions/'): (200, {'is_active': 1, 'is_global': 0})})
    variant('functions-fail', routes={('POST', '/api/v1/functions/id/see_image/update'): (500, [1, 2]),
                                      ('POST', '/api/v1/functions/id/context_budget/update'): (200, [1])})
    variant('retrieval-already', routes={('GET', '/api/v1/retrieval/config'): (200, {'RAG_FULL_CONTEXT': True, 'BYPASS_EMBEDDING_AND_RETRIEVAL': 1})})
    variant('retrieval-unreadable', routes={('GET', '/api/v1/retrieval/config'): (403, {'detail': 'x'})})
    variant('retrieval-update-fails', routes={('POST', '/api/v1/retrieval/config/update'): (200, b'')})
    variant('models-update-fail', routes={('POST', '/api/v1/models/'): (500, {'detail': 'x'})})
    variant('models-wrong-state', routes={('POST', '/api/v1/models/'): (200, {'is_active': 1})})
    variant('models-all-not-list', routes={('GET', '/api/v1/models/all'): (200, {'data': []})})
    variant('models-all-unhashable', routes={('GET', '/api/v1/models/all'): (200, [{'id': [1]}])})
    variant('titles-fail', routes={('GET', '/api/v1/tasks/config'): (200, [1]), ('POST', '/api/v1/configs/suggestions'): (500, b'x')})
    variant('titles-write-fail', routes={('POST', '/api/v1/tasks/config/update'): (422, {'detail': 'x'})})
    variant('menu-empty', routes={('GET', '/api/models'): (200, {'data': []})})
    variant('menu-fail', routes={('GET', '/api/models'): (500, {})})
    variant('menu-non-str-id', routes={('GET', '/api/models'): (200, {'data': [{'id': 'a'}, {'id': None}]})})
    variant('menu-data-dict', routes={('GET', '/api/models'): (200, {'data': {'x': 1}})})
    variant('invalid-json-200', routes={('GET', '/api/v1/tasks/config'): (200, b'{not json')})
    variant('non-utf8-200', routes={('GET', '/api/v1/retrieval/config'): (200, b'\xff\xfe')})
    variant('chat-closes', routes={('GET', '/api/v1/models/all'): ('close', None)})
    variant('docker-fails', docker={'docker-rc': '1', 'docker-err': 'psql: error\n'})
    variant('docker-context-fails', docker={'docker-rc-4': '3', 'docker-err-4': 'ERROR: relation\n'})
    variant('docker-missing', docker={'no-docker': True})
    variant('small-context', env={'EARENDEL_NUM_CTX': '8192'})
    variant('bad-context', env={'EARENDEL_NUM_CTX': '4096'})
    variant('no-email', env={'EARENDEL_EMAIL': ''})
    variant('scripts-missing', env={'EARENDEL_SCRIPTS_DIR': str(SCRATCH / 'pins' / 'missing-file')})
    variant('chat-url-slash', env={'CHAT_URL': 'SELF/'})
    variant('chat-down', env={'CHAT_URL': 'http://127.0.0.1:9'})
    return out


def admin(report):
    fake_tools()
    server = ThreadingHTTPServer(('127.0.0.1', 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}'
    try:
        for name, scenario in scenarios().items():
            results = []
            for side in ('python', 'rust'):
                State.log = []
                State.scenario = scenario
                fake_dir = fresh(SCRATCH / 'pins' / 'docker' / side)
                for key, value in scenario.get('docker', {}).items():
                    if key != 'no-docker':
                        (fake_dir / key).write_text(value)
                env = base_env(CHAT_URL=url, OLLAMA_URL=url, EARENDEL_EMAIL='utente@earendel.local', EARENDEL_PASSWORD='pw-123',
                               FAKE_DIR=fake_dir, EARENDEL_SCRIPTS_DIR=SCRIPTS)
                for key, value in scenario.get('env', {}).items():
                    env[key] = value.replace('SELF', url)
                if scenario.get('docker', {}).get('no-docker'):
                    env['PATH'] = '/usr/bin:/bin'
                if side == 'python':
                    code, out, err = python(Path(env['EARENDEL_SCRIPTS_DIR']) / 'pin-chat-models.py', [], env)
                else:
                    code, out, err = rust('pin-chat-models', [], env)
                results.append((code, out, tail(err), list(State.log), docker_calls(fake_dir)))
            p, r = results
            report.check(f'{name}/exit', p[0], r[0])
            report.check(f'{name}/stdout', p[1], r[1])
            report.check(f'{name}/stderr', p[2], r[2])
            report.check(f'{name}/requests', len(p[3]), len(r[3]))
            for i, (a, b) in enumerate(zip(p[3], r[3])):
                report.check(f'{name}/request{i}', a, b)
            report.check(f'{name}/docker', p[4], r[4])
    finally:
        server.shutdown()
        server.server_close()


def main():
    sources = Report('plugin-sources')
    plugin_sources(sources)
    requests = Report('admin-requests')
    admin(requests)
    sys.exit(sources.done() | requests.done())


if __name__ == '__main__':
    main()
