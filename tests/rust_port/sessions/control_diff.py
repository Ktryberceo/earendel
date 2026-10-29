"""Differential: developer_sessions in Python vs Rust (host/crates/host/src/developer_sessions/).

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge HOME=<scratch>/home \\
        <app python3.12> -B tests/rust_port/sessions/control_diff.py [--requests N] [--seed S]

Two controllers, one per implementation, each on its own copies directory, receive the same
scripted requests through their own `handle_control` (Python's original; Rust's through the
shim): random routes, methods, account exchanges (status, raw JSON), window and native-key
headers, content lengths (Unicode digits, 4301 digits), bodies (valid, extra keys, non-dict,
invalid JSON, UTF-16, oversize), admission and active-job busy states, and selected folders that
are hostile trees (secrets, binaries, invalid UTF-8, symlinks in and out, hard links, FIFOs,
over-limit files, overlap with the copies directory, a file or link as the root). The written
replies must be identical after naming project/data ids and preview ports by order of
appearance; so must uncaught exceptions. Then both copy trees are tampered identically (owner,
project id, JSON, symlinked root, selected-data references) and `list_projects`,
`migration_binding` and `_project` decisions compared, and the copied bytes of every project.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import types
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, HERE.parent, HERE.parent / 'jobs', ROOT / 'scripts'):
    sys.path.insert(0, str(path))
import developer_sessions  # noqa: E402

PY_SESSIONS = developer_sessions.ProjectSessions
PY_HANDLE = developer_sessions.handle_control
import shim  # noqa: E402
import sessions_proxy  # noqa: E402

shim.install(['developer_sessions'])
RS_HANDLE = developer_sessions.handle_control
RS_SESSIONS = sessions_proxy.RustProjectSessions
developer_sessions.handle_control = PY_HANDLE

WINDOW = '11111111-1111-4111-8111-111111111111'
ROUTES = ['/earendel/projects', '/earendel/projects/import', '/earendel/projects/preview',
          '/earendel/projects/preview/stop', '/earendel/projects/data/import', '/earendel/projects/data/inspect',
          '/earendel/projects/data/rollback', '/earendel/projects/', '/earendel/projects/data', '/x',
          '/earendel/projects?x=1']


def make_trees(base):
    """Hostile source trees, shared by both sides (never written by either)."""
    trees = {}

    def tree(name):
        path = base / name
        path.mkdir()
        trees[name] = path
        return path

    plain = tree('plain')
    (plain / 'index.html').write_text('<html><title>Plain</title></html>')
    (plain / 'app.mjs').write_text('export const x = 1;')
    hostile = tree('hostile')
    (hostile / 'index.html').write_text('<title>h</title>')
    (hostile / '.env').write_text('SECRET=1')
    (hostile / 'id_rsa').write_text('KEY')
    (hostile / 'photo.png').write_bytes(b'\x89PNG')
    (hostile / 'bad.js').write_bytes(b'\xff\xfe')
    (hostile / 'node_modules').mkdir()
    (hostile / 'node_modules' / 'x.js').write_text('x')
    (hostile / 'nested' / 'deep').mkdir(parents=True)
    (hostile / 'nested' / 'deep' / 'a.css').write_text('a{}')
    os.symlink('/etc/passwd', hostile / 'passwd.txt')
    os.symlink(plain, hostile / 'linked-dir')
    os.link(plain / 'app.mjs', hostile / 'hard.mjs')
    os.mkfifo(hostile / 'pipe.txt')
    (hostile / 'big.txt').write_text('x' * (128 * 1024 + 1))
    only_secrets = tree('only-secrets')
    (only_secrets / '.env').write_text('A=1')
    many = tree('many')
    for i in range(140):
        (many / f'f{i:03}.js').write_text(str(i))
    utf8 = tree('café-ü')
    (utf8 / 'index.html').write_text('<title>é</title>')
    os.symlink(plain, base / 'link-root')
    trees['link-root'] = base / 'link-root'
    (base / 'a-file').write_text('file')
    trees['a-file'] = base / 'a-file'
    trees['missing'] = base / 'missing'
    server = tree('server')
    (server / 'index.html').write_text('<title>api</title>')
    (server / 'server.mjs').write_text('export function handleRequest(req,res){res.end("ok");}')
    return trees


def make_databases(base):
    out = {}
    for name, version in (('closed.sqlite', 1), ('seven.sqlite', 7)):
        path = base / name
        connection = sqlite3.connect(path)
        connection.execute('PRAGMA user_version=' + str(version))
        connection.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT,email TEXT)')
        connection.execute("INSERT INTO contacts VALUES(1,'Synthetic Ada',' ADA@example.invalid ')")
        connection.commit()
        connection.close()
        out[name] = path
    (base / 'broken.sqlite').write_bytes(b'not a database')
    out['broken.sqlite'] = base / 'broken.sqlite'
    out['missing.sqlite'] = base / 'missing.sqlite'
    return out


class Names:
    """Order-of-appearance names for random ids and ports, per side."""

    def __init__(self):
        self.seen = {}

    def __call__(self, text):
        def name(match):
            value = match.group(0)
            kind = value.split('-')[0] if '-' in value else 'port'
            self.seen.setdefault(value, f'<{kind}{sum(1 for v in self.seen if v.startswith(kind) or kind == "port")}>')
            return self.seen[value]
        text = re.sub(r'progetto-[0-9a-f]{12}|data-[0-9a-f]{32}|version-[0-9a-f]{32}', name, text)
        return re.sub(r'127\.0\.0\.1:\d+', '127.0.0.1:<port>', text)

    def project(self, placeholder):
        for value, label in self.seen.items():
            if label == placeholder:
                return value
        return 'progetto-000000000000'


class Side:
    def __init__(self, kind, base):
        self.kind = kind
        self.base = base
        self.controller = (PY_SESSIONS if kind == 'py' else RS_SESSIONS)(base / 'copies', base / 'native-access')
        self.controller.prepare()
        self.key = (base / 'native-access').read_text()
        self.names = Names()
        self.handle = PY_HANDLE if kind == 'py' else RS_HANDLE


MATCHING = {'/earendel/projects/import': 0, '/earendel/projects/preview': 1, '/earendel/projects/data/inspect': 1,
            '/earendel/projects/data/rollback': 1, '/earendel/projects/data/import': 2,
            '/earendel/projects/preview/stop': 3}


def body_value(rng, side, trees, databases, route):
    project = side.names.project('<progetto0>') if rng.random() < 0.7 else rng.choice(
        ['progetto-000000000000', 'bad', None, 1, side.names.project('<progetto1>')])
    path = rng.choice([str(p) for p in trees.values()] + ['relative/path', '', 12, None, '/' + 'x' * 5000,
                                                          str(side.base / 'copies')])
    data = rng.choice([str(p) for p in databases.values()] + ['relative.sqlite', 3])
    closed = rng.choice([True, True, True, False, 1, 'true', None])
    shapes = [{'path': path}, {'project_id': project}, {'project_id': project, 'path': data, 'closed_confirmed': closed},
              {}, {'project_id': project, 'extra': True}, {'path': path, 'x': 1}]
    if route in MATCHING and rng.random() < 0.7:
        return shapes[MATCHING[route]]
    return rng.choice(shapes)


def payload_for(rng, value):
    roll = rng.random()
    if roll < 0.75:
        return json.dumps(value).encode()
    return rng.choice([b'', b'not json', b'[]', b'"x"', b'1', json.dumps(value).encode('utf-16'),
                       b'{"path": "' + b'x' * 9000 + b'"}', b'{"project_id": "a", "project_id": "b"}',
                       b'\xef\xbb\xbf' + json.dumps(value).encode()])


def request(rng, sides, trees, databases):
    route = rng.choice(ROUTES + ['/earendel/projects/import'] * 3 + ['/earendel/projects/data/import'] * 2)
    method = rng.choice(['POST', 'POST', 'GET', 'PUT'])
    status = rng.choice([200, 200, 200, 401, 500])
    raw = rng.choice([b'{"id":"account"}'] * 5 + [b'{"id":"other"}', b'{"id":""}', b'{"id":1}', b'[]', b'not json',
                                                 b'{"id":"' + b'u' * 129 + b'"}', b'{}', b'{"id":"\\ud800"}'])
    window = rng.choice([WINDOW] * 5 + ['invalid', '', WINDOW.upper(), None])
    key_kind = rng.choice(['ok'] * 5 + ['wrong', 'missing', 'upper'])
    length = rng.choice([None] * 3 + ['0', '10', '8192', '8193', '٣', 'abc', '', ' 1', '1' * 4301, '-1'])
    busy = rng.choice([None] * 6 + ['admission', 'active'])
    if rng.random() < 0.5:  # a well-formed native request; the body decides
        status, raw, window, key_kind, length, busy = 200, b'{"id":"account"}', WINDOW, 'ok', None, None
        method = 'GET' if route == '/earendel/projects' else 'POST'
    choices = {'route': route, 'method': method, 'status': status, 'raw': raw, 'window': window,
               'key': key_kind, 'length': length, 'busy': busy, 'body_seed': rng.random(), 'payload_seed': rng.random()}
    return choices


async def run_one(side, choice, trees, databases):
    rng = random.Random(choice['body_seed'])
    value = body_value(rng, side, trees, databases, choice['route'])
    payload = payload_for(random.Random(choice['payload_seed']), value)
    headers = {}
    if choice['window'] is not None:
        headers['x-earendel-window'] = choice['window']
    key = {'ok': side.key, 'wrong': '0' * 64, 'missing': None, 'upper': side.key.upper()}[choice['key']]
    if key is not None:
        headers['x-earendel-native'] = key
    if choice['length'] is not None:
        headers['content-length'] = choice['length']
    lock = asyncio.Lock()
    if choice['busy'] == 'admission':
        await lock.acquire()

    class Writer:
        value = b''

        def write(self, data):
            self.value += data

        async def drain(self):
            pass

    async def exchange(*args, **kwargs):
        return choice['status'], {}, choice['raw']

    async def read_body(*args):
        return payload
    loop = types.SimpleNamespace(
        auth_from=lambda h: {}, exchange=exchange, WINDOW_HEADER='x-earendel-window', read_body=read_body,
        developer_runtime=types.SimpleNamespace(ADMISSION=lock),
        ACTIVE={'t': {'developer_contract': {'role': 'x'}}} if choice['busy'] == 'active' else {'t': {}},
        turn_busy=lambda turn: True,
        reply=lambda code, body: json.dumps({'code': code, 'body': json.loads(body)}).encode())
    writer = Writer()
    with patch('developer_sessions.sessions', return_value=side.controller):
        try:
            await side.handle(loop, None, writer, choice['method'], choice['route'], headers, b'')
            outcome = ('reply', writer.value.decode())
        except BaseException as error:  # noqa: BLE001 - compared as data
            outcome = ('raise', type(error).__name__, str(error), writer.value.decode())
    if lock.locked():
        lock.release()
    if outcome[0] == 'reply' and '"projects"' in outcome[1]:
        # Both list in sorted(iterdir()) order of the random ids: check that, then order by label.
        reply = json.loads(outcome[1])
        projects = reply['body'].get('projects') if isinstance(reply.get('body'), dict) else None
        if isinstance(projects, list):
            ids = [p['project_id'] for p in projects]
            reply['sorted_by_id'] = ids == sorted(ids)
            reply['body']['projects'] = sorted(projects, key=lambda p: int(re.sub(r'\D', '', side.names(p['project_id'])) or 0))
            outcome = ('reply', json.dumps(reply))
    return side.names(json.dumps(outcome, ensure_ascii=False))


def tree_digest(side):
    """Every copied file: (project label, relative path, sha256 of normalised bytes)."""
    rows = []
    copies = side.base / 'copies'
    for path in sorted(copies.rglob('*')):
        relative = side.names(re.sub(r'version-[0-9a-f]{32}', '<version>', str(path.relative_to(copies))))
        relative = re.sub(r'^[0-9a-f]{24}', '<owner>', relative)
        if path.is_symlink():
            rows.append((relative, 'link'))
        elif path.is_file():
            data = path.read_bytes()
            if path.name in ('import.json', 'selected-data.json', 'receipt.json'):
                data = side.names(data.decode()).encode()
            if relative.endswith('native-access') or '.earendel/history' in relative or '/data/' in relative:
                data = b''
            rows.append((relative, hashlib.sha256(data).hexdigest(), oct(path.stat().st_mode & 0o777)))
        elif path.is_dir():
            rows.append((relative, 'dir', oct(path.stat().st_mode & 0o777)))
    return sorted(rows)


def decisions(side, user):
    out = []

    def attempt(label, function):
        try:
            out.append((label, side.names(json.dumps(function(), ensure_ascii=False, default=str))))
        except BaseException as error:  # noqa: BLE001
            out.append((label, type(error).__name__, str(error)))
    def listed():
        projects = side.controller.list_projects(user)['projects']
        ids = [p['project_id'] for p in projects]
        return {'sorted_by_id': ids == sorted(ids),
                'projects': sorted(projects, key=lambda p: int(re.sub(r'\D', '', side.names(p['project_id'])) or 0))}
    attempt('list', listed)
    for index in range(4):
        project = side.names.project(f'<progetto{index}>')
        attempt(f'binding{index}', lambda: side.controller.migration_binding(user, project))
        attempt(f'project{index}', lambda: side.controller._project(user, project)[1].get('name'))
    return out


def tamper(side, rng_seed):
    """The same hostile edits on both sides' copies, chosen by order of appearance."""
    rng = random.Random(rng_seed)
    owner = side.base / 'copies' / hashlib.sha256(b'account').hexdigest()[:24]
    projects = [side.names.project(f'<progetto{i}>') for i in range(4)]
    edits = []
    for index, project in enumerate(projects):
        root = owner / project
        if not root.is_dir():
            continue
        kind = rng.choice(['none', 'owner', 'json', 'id', 'selected_mode', 'selected_link', 'selected_bad',
                           'selected_format', 'selected_big', 'symlink_root'])
        edits.append((index, kind))
        meta = root / '.earendel' / 'import.json'
        selected = root / '.earendel' / 'selected-data.json'
        if kind == 'owner':
            value = json.loads(meta.read_text())
            value['owner'] = '0' * 64
            meta.write_text(json.dumps(value))
        elif kind == 'json':
            meta.write_text('{not json')
        elif kind == 'id':
            value = json.loads(meta.read_text())
            value['project_id'] = 'progetto-ffffffffffff'
            meta.write_text(json.dumps(value))
        elif kind.startswith('selected'):
            reference = {'format': 1, 'data_id': 'data-' + '0' * 32, 'original_sha256': '0' * 64}
            if selected.exists():
                reference = json.loads(selected.read_text())
                selected.unlink()
            if kind == 'selected_format':
                reference['format'] = True
            if kind == 'selected_big':
                reference['format'] = 10 ** 30
            payload = json.dumps(reference) if kind != 'selected_bad' else '{"format": 1, "x": ' + '1' * 2000 + '}'
            if kind == 'selected_link':
                target = side.base / 'forged.json'
                target.write_text(payload)
                selected.symlink_to(target)
            else:
                selected.write_text(payload)
                selected.chmod(0o644 if kind == 'selected_mode' else 0o600)
        elif kind == 'symlink_root':
            moved = owner / ('moved-' + project)
            root.rename(moved)
            root.symlink_to(moved)
    return edits


async def main_async(args):
    scratch = Path(tempfile.mkdtemp(prefix='sessions-diff-', dir=os.environ.get('SESSIONS_DIFF_DIR')))
    try:
        (scratch / 'trees').mkdir()
        trees = make_trees(scratch / 'trees')
        databases = make_databases(scratch / 'trees')
        sides = [Side('py', scratch / 'py'), Side('rs', scratch / 'rs')]
        rng = random.Random(args.seed)
        differences = 0
        codes = {}
        for number in range(args.requests):
            choice = request(rng, sides, trees, databases)
            if args.verbose:
                print(number, choice, flush=True)
            results = [await run_one(side, choice, trees, databases) for side in sides]
            code = re.search(r'\\"code\\": (\d+)', results[0])
            codes[code.group(1) if code else 'raise'] = codes.get(code.group(1) if code else 'raise', 0) + 1
            if results[0] != results[1]:
                differences += 1
                if differences <= 10:
                    print('DIFF', number, choice['route'], choice['method'], '\n  py', results[0][:600], '\n  rs', results[1][:600])
        for side in sides:
            side.controller.stop_all()
        trees_equal = tree_digest(sides[0]) == tree_digest(sides[1])
        if not trees_equal:
            differences += 1
            a, b = tree_digest(sides[0]), tree_digest(sides[1])
            print('TREE DIFF', [r for r in a if r not in b][:10], [r for r in b if r not in a][:10])
        before = [decisions(side, 'account') for side in sides]
        if before[0] != before[1]:
            differences += 1
            print('DECISIONS DIFF (before tamper)', before)
        edits = [tamper(side, args.seed) for side in sides]
        after = [decisions(side, 'account') + decisions(side, 'other') for side in sides]
        if edits[0] != edits[1] or after[0] != after[1]:
            differences += 1
            print('DECISIONS DIFF (after tamper)', edits, after)
        print(f'{args.requests} requests (reply codes {codes}), {len(trees)} trees, edits {edits[0]}, '
              f'{len(tree_digest(sides[0]))} copied entries: {differences} differences')
        return differences
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--requests', type=int, default=400)
    parser.add_argument('--seed', type=int, default=7)
    parser.add_argument('--verbose', action='store_true')
    parser.add_argument('--watchdog', type=float, default=0, help='dump stacks and exit after N seconds')
    args = parser.parse_args()
    if args.watchdog:
        import faulthandler
        faulthandler.dump_traceback_later(args.watchdog, exit=True)
    return 1 if asyncio.run(main_async(args)) else 0


if __name__ == '__main__':
    sys.exit(main())
