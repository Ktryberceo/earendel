"""Black-box REA lane differential: the Python task module against the `earendel-host` binary.

    python3 -B tests/rust_port/rea/scenario_diff.py --rust <earendel-host> --node <node 24.19.0> [--only NAME] [--keep]

The same REA requests (imported-project static analyses) go to both hosts, each on a free port in
front of its own fake Open WebUI (with file storage) and fake Ollama (`/api/tags` and structured
answers derived from the request's own schema), with its own scratch HOME, TMPDIR, projects and
REA tool tree. The tool tree is a scripted CLI (`adapter_diff.build_tree`: a small `rea.mjs` run
by a copy of Node 24.19.0 under sandbox-exec); nothing outside the scratch is read, run or
written, and the fixed `127.0.0.1:11434` is redirected to the fake at the socket level (Python:
`task_loop/run_python.py`; Rust: `EARENDEL_TEST_DIAGNOSTICS_OLLAMA`).

Compared per scenario, after normalising ports, ids, the per-side scratch paths, the job id and
the time-dependent bytes of the report ZIP (opened and compared entry by entry): the module's
answers, the request's final chat, every request that reached the fakes, in order, and the
private receipts the host wrote under the projects folder.
Exit status 0 when there are no differences.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent / 'task_loop')]
from fakes import FakeOllama, FakeWebUI, head_parts, response  # noqa: E402
import http_diff as hd  # noqa: E402
from http_diff import AUTH, WINDOW, free_port, get, post, request  # noqa: E402
import adapter_diff  # noqa: E402

REVIEWS = ('feature_path_review', 'input_transformations_review', 'main_window_creation_review',
           'main_window_document_load_call_review', 'main_window_preload_configuration_review',
           'renderer_async_completion_review', 'renderer_result_property_use_review',
           'disk_write_operations_review')
DIGEST = 'a' * 64
SOURCES = {
    'main.cjs': 'const { ipcMain } = require("electron");\n'
                'ipcMain.handle("earendel:export-note", (_event, input) => String(input).trim());\n'
                'exports.normalize = input => String(input).trim();\n',
    'preload.js': 'const { contextBridge, ipcRenderer } = require("electron");\n'
                  'contextBridge.exposeInMainWorld("api", { exportNote: text => ipcRenderer.invoke("earendel:export-note", text) });\n',
    'package.json': '{"name": "note", "main": "main.cjs"}\n',
}


class StoreWebUI(FakeWebUI):
    """The task-module fake plus Open WebUI's file storage (upload, content, delete)."""

    def __init__(self):
        super().__init__()
        self.next_file = 0

    def reset(self):
        super().reset()
        self.next_file = 0

    def handle(self, conn, head, body):
        method, target, headers = head_parts(head)
        path = target.split('?', 1)[0]
        if path == '/api/v1/files/' and method == 'POST':
            match = re.search(rb'\r\n\r\n(.*)\r\n--earendel-[0-9a-f]{32}--\r\n$', body, re.S)
            if not match:
                return conn.sendall(response(400, {'detail': 'bad upload'}))
            self.next_file += 1
            fid = f'file-{self.next_file}'
            name = re.search(rb'filename="([^"]*)"', body)
            meta = {'id': fid, 'filename': (name.group(1) if name else b'x').decode(),
                    'meta': {'size': len(match.group(1)), 'content_type': 'application/zip'}}
            self.files[fid] = (meta, match.group(1))
            return conn.sendall(response(200, meta))
        if path.startswith('/api/v1/files/') and method == 'DELETE':
            fid = path[len('/api/v1/files/'):]
            found = self.files.pop(fid, None)
            return conn.sendall(response(200 if found else 404, {'status': bool(found)}))
        return super().handle(conn, head, body)


def answer_for(schema, mode, rng):
    """A structured answer derived from the request's own schema (job_diff.answer_for)."""
    props = schema.get('properties', {})
    if 'candidate_id' in props:
        ids = [c for c in props['candidate_id']['enum'] if c]
        if not ids:
            return {'candidate_id': '', 'found': False}
        return {'candidate_id': ids[0], 'found': True}

    def review(branch):
        primary = branch['properties']['primary_source']['properties']
        cid = primary['citation_id']['enum'][0]
        return {'claim': {'type': 'observation', 'text': 'Il gestore restituisce il testo ripulito (' + cid + ').'},
                'primary_source': {'citation_id': cid, 'start_line': 1, 'end_line': 1},
                'supporting_sources': []}
    names = [n for n in props if n in REVIEWS]
    if len(names) == 1:
        return {names[0]: review(props[names[0]])}
    value = {name: review(props[name]) for name in names}
    value.update(claims=[], limitations=[])
    return value


class ReaOllama(FakeOllama):
    """`/api/tags` with the models' digests; a structured /api/chat answers from its schema.

    mode: 'valid' (schema-derived answers), 'garbage' (not JSON), 'error' (an upstream error line).
    `slow` (seconds) delays every structured answer (a Stop arrives meanwhile).
    """

    def __init__(self):
        super().__init__()
        self.mode = 'valid'
        self.delay = 0.0

    def handle(self, conn, head, body):
        method, target, headers = head_parts(head)
        path = target.split('?', 1)[0]
        if path == '/api/tags':
            return conn.sendall(response(200, {'models': [{'name': name, 'digest': DIGEST, 'size': 1}
                                                          for name in ('qwen3.5:9b', 'qwen3.8:27b', 'qwen3.6:35b-coding')]}))
        if path == '/api/chat':
            try:
                payload = json.loads(body)
            except ValueError:
                payload = {}
            schema = payload.get('format') if isinstance(payload, dict) else None
            if isinstance(schema, dict):
                if self.delay:
                    time.sleep(self.delay)
                if self.mode == 'garbage':
                    content = 'non è JSON'
                elif self.mode == 'error':
                    line = {'error': 'scripted upstream failure'}
                    data = json.dumps(line).encode() + b'\n'
                    return conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nTransfer-Encoding: chunked\r\n\r\n'
                                        + f'{len(data):x}'.encode() + b'\r\n' + data + b'\r\n0\r\n\r\n')
                else:
                    rng = random.Random(hashlib.sha256(body).hexdigest())
                    content = json.dumps(answer_for(schema, self.mode, rng), ensure_ascii=False)
                half = len(content) // 2
                lines = [{'model': payload.get('model'), 'message': {'role': 'assistant', 'content': content[:half]}, 'done': False},
                         {'model': payload.get('model'), 'message': {'role': 'assistant', 'content': content[half:]}, 'done': False},
                         {'model': payload.get('model'), 'message': {'role': 'assistant', 'content': ''}, 'done': True,
                          'done_reason': 'stop', 'eval_count': 7, 'prompt_eval_count': 11}]
                data = b''.join(json.dumps(line, ensure_ascii=False).encode() + b'\n' for line in lines)
                return conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nTransfer-Encoding: chunked\r\n\r\n'
                                    + f'{len(data):x}'.encode() + b'\r\n' + data + b'\r\n0\r\n\r\n')
        return super().handle(conn, head, body)


class Side(hd.Side):
    """http_diff.Side with the REA seams: its own TMPDIR and REA tool tree, both in the scratch."""

    def __init__(self, name, argv, scratch, node, python=hd.PY312):
        self.scratch = scratch
        self.tmp = scratch / f'{name}-tmp'
        self.tmp.mkdir(parents=True, exist_ok=True)
        self.tools_base = scratch / f'{name}-tools'
        self.tools = self.tools_base / 'rea'
        self.node = node
        root, _ = adapter_diff.build_tree(self.tools_base, 'rea', node, 'ok')
        assert root == self.tools
        original, fakes = subprocess.Popen, (hd.FakeWebUI, hd.FakeOllama)

        def popen(args, env=None, **kwargs):
            env = dict(env or {})
            env['EARENDEL_REA_TOOLS_DIR'] = str(self.tools)
            env['TMPDIR'] = str(self.tmp) + '/'
            return original(args, env=env, **kwargs)
        subprocess.Popen = popen
        hd.FakeWebUI, hd.FakeOllama = StoreWebUI, ReaOllama
        try:
            super().__init__(name, argv, scratch, python=python)
        finally:
            subprocess.Popen = original
            hd.FakeWebUI, hd.FakeOllama = fakes

    def tools_off(self, off):
        hidden = self.tools_base / 'rea-off'
        if off and self.tools.exists():
            self.tools.rename(hidden)
        elif not off and hidden.exists():
            hidden.rename(self.tools)


# ------------------------------------------------------------------------------------------
# the project and the requests

def native_headers(side):
    key = side.home / 'native-project-access'
    if not key.is_file():
        request(side.port, get('/earendel/projects', AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()))
    native = key.read_text(encoding='ascii').strip() if key.is_file() else ''
    return AUTH + f'x-earendel-window: {WINDOW}\r\nx-earendel-native: {native}\r\n'.encode()


def import_project(side, name='nota'):
    source = side.home / 'Documents' / name
    if source.exists():
        shutil.rmtree(source)
    source.mkdir(parents=True)
    for path, text in SOURCES.items():
        (source / path).write_text(text, encoding='utf-8')
    answer = request(side.port, post('/earendel/projects/import', {'path': str(source)}, native_headers(side)))
    try:
        return json.loads(answer.split(b'\r\n\r\n', 1)[1])['project_id'], answer
    except (ValueError, KeyError, IndexError):
        return 'progetto-000000000000', answer


def analysis(question, model='qwen3.5:9b', project=None, tools=True, ollama='valid', settle=120, again=False,
             stop_after=None, delay=0.0, window=True, tool_mode='ok'):
    def run(side):
        if tool_mode != 'ok':
            adapter_diff.build_tree(side.tools_base, 'rea', side.node, tool_mode)
        side.tools_off(not tools)
        side.ollama.mode, side.ollama.delay = ollama, delay
        project_id, imported = import_project(side)
        slug = project or project_id
        side.project = project_id
        text = f'Analizza staticamente il progetto {slug}: {question}'
        mid = 'm-rea-' + hashlib.sha256((question + model + str(project) + str(tools) + ollama).encode()).hexdigest()[:10]
        cid = 'c-' + mid
        hd.seed(side.fake, cid, mid, [])
        headers = AUTH + (f'x-earendel-window: {WINDOW}\r\n'.encode() if window else b'')
        body = hd.chat_body(mid, cid, text, model)
        observed = [imported, request(side.port, post('/api/chat/completions', body, headers))]
        if stop_after is not None:
            # Stop while the first model request is open (not after a fixed time).
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                with side.ollama.lock:
                    if any(b'POST /api/chat ' in head for head, _ in side.ollama.log):
                        break
                time.sleep(0.05)
            time.sleep(stop_after)
            observed.append(request(side.port, post('/earendel/stop', b'', AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode())))
        hd.wait_idle(side, settle)
        if again:
            observed.append(request(side.port, post('/api/chat/completions', body, headers)))
            hd.wait_idle(side, settle)
        observed.append(json.dumps(side.fake.chats.get(cid), sort_keys=True, ensure_ascii=False))
        observed.extend(receipts(side))
        side.tools_off(False)
        if tool_mode != 'ok':
            adapter_diff.build_tree(side.tools_base, 'rea', side.node, 'ok')
        return observed
    return run


def decoded(value):
    """Private raw evidence keeps the CLI's bytes as base64 (`{"bytes", "data"}`): compare the text."""
    if isinstance(value, dict):
        out = {k: decoded(v) for k, v in value.items()}
        if set(value) >= {'bytes', 'data'} and isinstance(value['data'], str):
            import base64
            try:
                out['data'] = '<base64>' + base64.b64decode(value['data'], validate=True).decode('utf-8')
            except ValueError:
                pass
        return out
    if isinstance(value, list):
        return [decoded(v) for v in value]
    return value


def receipts(side):
    """The private job records the host wrote (receipt and evidence), sorted by name."""
    out = []
    for path in sorted((side.home / 'projects').rglob('.earendel-jobs/*.json')):
        try:
            value = json.loads(path.read_bytes())
        except ValueError:
            value = {'unreadable': path.read_bytes().decode('latin-1')}
        out.append(path.name.encode() + b' ' + json.dumps(decoded(value), sort_keys=True, ensure_ascii=False).encode())
        path.unlink()
    return out


SCENARIOS = {
    'rea-missing-project': analysis('spiega normalize con riferimenti.', project='progetto-ffffffffffff'),
    'rea-no-window': analysis('spiega normalize con riferimenti.', window=False),
    'rea-tools-missing': analysis('spiega normalize con riferimenti.', tools=False),
    'rea-model-garbage': analysis('spiega normalize con riferimenti.', ollama='garbage'),
    'rea-model-error': analysis('spiega il canale earendel:export-note.', ollama='error'),
    'rea-aggregate': analysis('spiega il canale earendel:export-note con riferimenti.'),
    'rea-aggregate-replay': analysis('chi gestisce earendel:export-note?', again=True),
    'rea-named-reviews': analysis('spiega il canale earendel:export-note con riferimenti.', model='qwen3.8:27b', settle=240),
    'rea-tool-fails': analysis('spiega normalize con riferimenti.', tool_mode='exit3'),
    'rea-tool-invalid-json': analysis('spiega normalize con riferimenti.', tool_mode='invalid_json'),
    'rea-tool-detached-worker': analysis('spiega normalize con riferimenti.', tool_mode='detached', settle=60),
    'rea-stop-during-model': analysis('spiega normalize con riferimenti.', delay=8.0, stop_after=1.0),
}


# ------------------------------------------------------------------------------------------
# normalising

def zip_view(data):
    """A report ZIP as its entries, each normalised (job id, times, paths)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return b'<not a zip ' + str(len(data)).encode() + b'>'
    parts = []
    for info in archive.infolist():
        parts.append(f'== {info.filename} {info.compress_type}'.encode() + b'\n' + archive.read(info.filename))
    return b'<zip>\n' + b'\n'.join(parts) + b'\n</zip>'


def normalise(data, side):
    if isinstance(data, str):
        data = data.encode()
    # Report ZIPs inside upload bodies and file contents: compare their entries, not their bytes.
    data = re.sub(rb'(Content-Type: application/zip\r\n\r\n)(PK.*?)(\r\n--earendel-[0-9a-f]{32}--\r\n)',
                  lambda m: m.group(1) + zip_view(m.group(2)) + m.group(3), data, flags=re.S)
    if data.startswith(b'PK'):
        data = zip_view(data)
    for path, name in ((str(side.tmp), b'<TMP>'), (str(side.tools_base), b'<TOOLS>'), (str(side.home), b'<HOME>'),
                       (str(side.scratch), b'<SCRATCH>'), (os.path.realpath(side.scratch), b'<SCRATCH>')):
        data = data.replace(path.encode(), name)
        data = data.replace(json.dumps(path)[1:-1].encode(), name)
    project = getattr(side, 'project', None)
    if project:
        data = data.replace(project.encode(), b'<PROJECT>')
    # Times and process identities are per run (before the port names: a number may contain a port).
    data = re.sub(rb'"(elapsed_ms|duration_ms|started_ms|finished_ms|firstcontent_ms|lastcontent_ms|total_ms|wall_ms)":( ?)[0-9.e+-]+',
                  rb'"\1":\2 0', data)
    # Process identities of the tool runs (kernel pids, start times) are per run.
    data = re.sub(rb'"(pid|ppid|pgid|start_time|start_us|started_at|created_at|updated_at|timestamp|time_ns)":( ?)[0-9.]+', rb'"\1":\2 0', data)
    data = re.sub(rb'"run_token":( ?)\[[0-9, ]*\]', rb'"run_token":\1[0]', data)
    data = re.sub(rb'"duration_seconds":( ?)[0-9.e-]+', rb'"duration_seconds":\1 0', data)
    # The ports as whole numbers only (a digest or a size may contain the same digits).
    for port, name in ((side.fake.port, b'<UP>'), (side.port, b'<TL>'), (side.ollama.port, b'<OL>')):
        data = re.sub(rb'(?<![0-9A-Za-z])' + str(port).encode() + rb'(?![0-9A-Za-z])', name, data)
    # http_diff.normalise's other rules (its port replacement also hits digits inside digests).
    data = re.sub(rb'"timestamp": \d+', b'"timestamp": 0', data)
    data = re.sub(rb'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', b'<UUID>', data)
    data = re.sub(rb'earendel-(command|project)-[0-9a-f]{32}', rb'earendel-\1-<HEX>', data)
    data = re.sub(rb'boundary=earendel-[0-9a-f]{32}', b'boundary=earendel-<HEX>', data)
    data = re.sub(rb'--earendel-[0-9a-f]{32}', b'--earendel-<HEX>', data)
    data = data.replace(b'Host: 127.0.0.1:11434', b'Host: 127.0.0.1:<OL>')
    # Random names: mkdtemp suffixes (Python draws [a-z0-9_]{8}, libc's mkdtemp [A-Za-z0-9]),
    # uuid4 record names, and how long each tool command ran.
    data = re.sub(rb'earendel-rea-[0-9a-f]{24}-[A-Za-z0-9_]+', b'earendel-rea-<JOB>-<RND>', data)
    data = re.sub(rb'earendel-rea-canary-[A-Za-z0-9_]+', b'earendel-rea-canary-<RND>', data)
    data = re.sub(rb'-[0-9a-f]{32}\.(partial|json)', rb'-<HEX32>.\1', data)
    data = re.sub(rb'(?<![0-9a-f])[0-9a-f]{24}(?![0-9a-f])', b'<HEX24>', data)
    # Which of a command's processes the kernel sampling saw depends on timing: equal rows count once.
    data = re.sub(rb'(\{"executable":[^{}]*\})((?:, ?)\1)+', rb'\1', data)
    data = re.sub(rb'Content-Length: \d+', b'Content-Length: <N>', data)
    data = re.sub(rb'"size": \d+', b'"size": <N>', data)
    return data


def fake_log(side):
    entries = []
    for head, body in side.fake.take_log() + [(b'OLLAMA ' + h, b) for h, b in side.ollama.take_log()]:
        first = head.split(b'\r\n', 1)[0]
        if first.startswith(b'GET /api/version ') or first.startswith(b'OLLAMA GET /api/version') or first.startswith(b'OLLAMA GET /api/ps'):
            continue
        entry = normalise(head + b'\r\n\r\n' + body, side)
        if entries and entry == entries[-1] and (first.startswith(b'GET /api/v1/chats/') or first.endswith(b'/event HTTP/1.1')):
            continue
        entries.append(entry)
    return entries


def digests(observed, log):
    """Every SHA-256 as a token in order of first appearance (one table per side and scenario).

    The report's hashes cover per-run bytes (the job id, the adapter's scratch path, the request
    text with its project id), so equal hashes cannot be expected across the two runs; equal
    *structure* can: which value is hashed where, and which hashes are the same.
    """
    table = {}

    def token(match):
        value = match.group(0)
        if value not in table:
            table[value] = b'<SHA%d>' % (len(table) + 1)
        return table[value]
    pattern = re.compile(rb'(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])')
    return [pattern.sub(token, item) for item in observed], [pattern.sub(token, item) for item in log]


def run_scenario(name, function, sides, dump):
    outcome = {}
    for side in sides:
        side.fake.reset()
        side.ollama.take_log()
        observed = [normalise(item, side) for item in function(side)]
        hd.wait_idle(side)
        outcome[side.name] = digests(observed, fake_log(side))
    (py_obs, py_log), (rs_obs, rs_log) = outcome['py'], outcome['rs']
    for side_name, (obs, log) in outcome.items():
        with open(dump / f'{name}.{side_name}.txt', 'wb') as out:
            for item in obs + [b'=== upstream ==='] + log:
                out.write(item + b'\n\n-----\n')
    differences = []
    if py_obs != rs_obs:
        differences.append(('answer', py_obs, rs_obs))
    if py_log != rs_log:
        differences.append(('upstream', py_log, rs_log))
    return differences


def first_difference(a, b):
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            j = next((k for k in range(min(len(x), len(y))) if x[k] != y[k]), min(len(x), len(y)))
            return f'item {i} at byte {j}:\n    python: {x[max(0, j - 200):j + 300]!r}\n    rust:   {y[max(0, j - 200):j + 300]!r}'
    return f'lengths {len(a)} vs {len(b)}'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--rust', required=True)
    parser.add_argument('--python', default=hd.PY312)
    parser.add_argument('--node', required=True, help='a Node 24.19.0 binary (copied into each scratch tool tree)')
    parser.add_argument('--only', action='append')
    parser.add_argument('--keep', action='store_true')
    parser.add_argument('--scratch', default=os.environ.get('TL_SCRATCH'))
    args = parser.parse_args()
    scratch = Path(tempfile.mkdtemp(prefix='rea-diff-', dir=args.scratch)).resolve()
    # Equal-length side names: per-side paths enter hashed and counted report bytes.
    py = Side('py', [args.python, '-B', str(HERE.parent / 'task_loop/run_python.py')], scratch, args.node, python=args.python)
    rs = Side('rs', [args.rust], scratch, args.node, python=args.python)
    scenarios = {k: v for k, v in SCENARIOS.items() if not args.only or k in args.only}
    failures = 0
    try:
        for name, function in scenarios.items():
            differences = run_scenario(name, function, [py, rs], scratch)
            if differences:
                failures += 1
                print(f'DIFF {name}')
                for kind, a, b in differences:
                    print(f'  {kind}: {first_difference(a, b)}')
            else:
                print(f'same {name}')
    finally:
        py.stop()
        rs.stop()
    print(f'{len(scenarios)} scenarios, {failures} with differences (logs in {scratch})')
    if not failures and not args.keep:
        subprocess.run(['/bin/chmod', '-R', 'u+w', str(scratch)], check=False)
        shutil.rmtree(scratch, ignore_errors=True)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
