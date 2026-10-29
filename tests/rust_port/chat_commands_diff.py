"""Differential: chat_commands in Python vs its Rust port (host/crates/host/src/chat_commands.rs).

    cd tests && <python3.12> -B rust_port/chat_commands_diff.py [--seed 20261025] [--lines 20000] [--trees 600]

1. Command lines (fuzzed from programs, paths, quotes, escapes, NULs, long and many arguments):
   the program `run_turn` shows, `shlex.split` (pycompat::shlex) and the allowlist/argv of the
   workspace (`Workspace.command_argv`, Python vs earendel_sandbox), and the host's reply
   (`describe`) for the outcome.
2. Hostile `out/` trees, built twice from one seed: symlinks in and out of the folder, dangling
   links, hard links, FIFOs, directories, long, odd and colliding names, `out/` replaced by a
   link or a file or missing, `build/` replaced by a link, random limits. Compared: the
   `read_outputs` result (names and bytes), then for every output the multipart bytes `upload`
   sends (same boundary) with the storage replies (ok, refused, bad JSON, no id, altered read
   back), then `reset()` (outcome and the tree it leaves, links never followed) and `add_input`.
3. `attachments`/`attachment_note`/`safe_name` on fuzzed bodies, `describe`/`_size` on fuzzed
   results, `fetch_input` on fuzzed data URLs.

Normalised: the scratch root in messages; OSError messages compare by class only (Rust words
errno text differently; `run_turn` maps every OSError to the same reply).
"""
import argparse
import asyncio
import base64
import copy
import importlib.util
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import bridge  # noqa: E402
import shim  # noqa: E402
from ported import PORTED  # noqa: E402
import chat_commands as cc  # noqa: E402
from developer_workspace import Workspace  # noqa: E402

_spec = importlib.util.spec_from_file_location('rust_port_chat_commands_spec', HERE / 'specs' / 'chat_commands.py')
glue = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(glue)
SPEC = PORTED['chat_commands']
RUST = {name: shim._proxy(cc, name, getattr(cc, name), SPEC) for name in SPEC['functions']}
PY = {name: getattr(cc, name) for name in SPEC['functions']}
TALLY = __import__('collections').Counter()
LIMIT_NAMES = ('MAX_OUTPUTS', 'MAX_OUTPUT_FILE_BYTES', 'MAX_TOTAL_OUTPUT_BYTES')


def _raised(error):
    if isinstance(error, OSError):
        return ('raise', 'OSError')
    # ValueError subclasses (JSONDecodeError, binascii.Error, WorkspaceError) cross the bridge as
    # ValueError with the same message; run_turn catches them all as ValueError.
    return ('raise', 'ValueError' if isinstance(error, ValueError) else type(error).__name__, str(error))


def outcome(function, *args, **kwargs):
    try:
        return ('ok', function(*args, **kwargs))
    except Exception as error:  # noqa: BLE001 - compared
        return _raised(error)


async def outcome_async(awaitable):
    try:
        return ('ok', await awaitable)
    except Exception as error:  # noqa: BLE001
        return _raised(error)


class Differences:
    def __init__(self):
        self.cases = self.count = 0

    def check(self, kind, detail, py, rs):
        self.cases += 1
        if py != rs and isinstance(py, list) and isinstance(rs, list) and len(py) == len(rs):
            index = next(i for i, (a, b) in enumerate(zip(py, rs)) if a != b)
            kind, py, rs = f'{kind}[{index}]', py[index], rs[index]
        if py != rs:
            self.count += 1
            if self.count <= 15:
                print('DIFF', kind, repr(detail)[:200], '\n  py', repr(py)[:500], '\n  rs', repr(rs)[:500])


PROGRAMS = ['ffmpeg', 'ffprobe', 'python3', 'node', 'rustc', 'bash', 'sh', 'build/app', '/bin/ls', 'python3.12', 'cargo',
            'FFMPEG', 'ffmpeg ', '', './ffmpeg', 'rm']
ARGS = ['-i', 'in/a.mov', 'out/a.mp4', '../escape', 'in/../../x', '/etc/passwd', 'a=/b', 'x:..:y', 'k,/abs', '~/x', '~',
        'http://h/x', 'file://x', '-c', 'print(1)', '"two words"', "'single'", '\\ escaped', 'é', '🙂', '-vn', '-y',
        '"unbalanced', "'open", 'end\\', '#comment', 'a#b', '\t', '\n', 'x' * 5000, '--', '=', 'in/x"y', '\u0000', '..',
        'out/', 'a/./b', '$HOME', '`id`', ';', '|', '&&', '>', 'a\\"b', '""', "''"]


def fuzz_line(rng):
    parts = [rng.choice(PROGRAMS)] + [rng.choice(ARGS) for _ in range(rng.choice([0, 1, 2, 3, 5, 8, 70]))]
    seps = [rng.choice([' ', '  ', '\t', ' \n ']) for _ in parts]
    return ''.join(p + s for p, s in zip(parts, seps))[:rng.choice([10000, 300, 40])]


def py_program(command):
    try:
        return (shlex_split(command) or [''])[0] if command.strip() else ''
    except ValueError as error:
        return {'error': str(error)}


def shlex_split(command):
    import shlex
    return shlex.split(command)


def py_command(workspace, command):
    try:
        argv = shlex_split(command)
    except ValueError:
        return {'program': py_program(command), 'argv': None, 'command': 'invalid_command'}
    try:
        checked = workspace.command_argv(argv)
    except ValueError as error:
        checked = str(error)
    return {'program': py_program(command), 'argv': argv, 'command': checked}


# --- hostile trees ----------------------------------------------------------------------------

NAMES = ['a"b\r\nX-Evil: 1.txt', '.hidden', '..a.b', 'ünï.txt', 'n\u0303.txt', 'x' * 240 + '.txt', '-rf', 'a b.c d',
         'file', 'file.', 'tar.tar.gz', '日本.csv', 'a' * 70 + '.tooooolongsuffix', '🙂.png', 'a b.txt', 'a_b.txt',
         'a?b.txt', 'report.pdf', 'z.JSON', 'data.svgz', 'archive.tgz', 'noext', 'b.bin', 'c.mp3', '...', '_.-']


def build_tree(seed, base):
    rng = random.Random(seed)
    root = base / 'chat'
    build, inputs, outputs = root / 'build', root / 'build' / 'in', root / 'build' / 'out'
    outside = base / 'outside'
    outside.mkdir(parents=True)
    secret = outside / 'secret.txt'
    secret.write_bytes(b'private')
    inputs.mkdir(parents=True)
    outputs.mkdir(parents=True)
    for i in range(rng.randrange(0, 12)):
        name = rng.choice(NAMES) if rng.random() < 0.7 else f'f{i}.{rng.choice(["txt", "csv", "mp4", "bin"])}'
        target = outputs / name
        if os.path.lexists(target):
            continue
        kind = rng.choices(['file', 'empty', 'hard', 'link_out', 'link_in', 'dangling', 'fifo', 'dir'],
                           [8, 1, 1, 1, 1, 1, 1, 1])[0]
        try:
            if kind == 'file':
                target.write_bytes(bytes(rng.randrange(256) for _ in range(rng.randrange(1, 3000))))
            elif kind == 'empty':
                target.write_bytes(b'')
            elif kind == 'hard':
                os.link(secret, target)
            elif kind == 'link_out':
                target.symlink_to(secret)
            elif kind == 'link_in':
                (outputs / 'real.txt').exists() or (outputs / 'real.txt').write_bytes(b'inside')
                target.symlink_to('real.txt')
            elif kind == 'dangling':
                target.symlink_to(base / 'missing')
            elif kind == 'fifo':
                os.mkfifo(target)
            else:
                target.mkdir()
                (target / 'inner.txt').write_bytes(b'inner')
        except OSError:
            pass
    shape = rng.choices(['plain', 'out_link', 'out_file', 'out_missing', 'build_link', 'in_link', 'in_file'], [10, 1, 1, 1, 1, 1, 1])[0]
    if shape == 'out_link':
        shutil.rmtree(outputs)
        outputs.symlink_to(outside)
    elif shape == 'out_file':
        shutil.rmtree(outputs)
        outputs.write_bytes(b'not a folder')
    elif shape == 'out_missing':
        shutil.rmtree(outputs)
    elif shape == 'build_link':
        moved = base / 'elsewhere'
        build.rename(moved)
        build.symlink_to(moved)
    elif shape == 'in_link':
        shutil.rmtree(inputs)
        inputs.symlink_to(outside)
    elif shape == 'in_file':
        shutil.rmtree(inputs)
        inputs.write_bytes(b'x')
    limits = {'MAX_OUTPUTS': rng.choice([1, 2, 3, 8, 20]),
              'MAX_OUTPUT_FILE_BYTES': rng.choice([0, 10, 500, 2999, 512 * 1024 * 1024]),
              'MAX_TOTAL_OUTPUT_BYTES': rng.choice([0, 400, 1000, 5000, 1024 * 1024 * 1024])}
    return root, limits


def snapshot(base):
    """The tree under base: kinds, link targets and file bytes (paths relative to base)."""
    out = []
    for folder, dirs, files in os.walk(base, followlinks=False):
        for name in sorted(dirs + files):
            path = Path(folder) / name
            rel = str(path.relative_to(base))
            if path.is_symlink():
                out.append((rel, 'link', os.readlink(path).replace(str(base), '<base>')))
            elif path.is_dir():
                out.append((rel, 'dir', oct(path.stat().st_mode & 0o777)))
            elif path.is_file():
                out.append((rel, 'file', path.read_bytes(), oct(path.stat().st_mode & 0o777)))
            else:
                out.append((rel, 'other'))
    return sorted(out, key=repr)


class StorageLoop:
    """Open WebUI's files API for upload: scripted replies, every exchange recorded."""

    def __init__(self, mode):
        self.mode, self.files, self.calls = mode, {}, []

    async def exchange(self, method, path, headers, body, timeout=None):
        self.calls.append((method, path, dict(headers), body, timeout))
        if path.startswith('/api/v1/files/?'):
            if self.mode == 'refused':
                return 500, {}, b''
            if self.mode == 'bad_json':
                return 200, {}, b'{nope'
            if self.mode == 'no_id':
                return 200, {}, b'{"id": ""}'
            payload = body.split(b'\r\n\r\n', 1)[1].rsplit(b'\r\n--', 1)[0]
            identity = f'file/{len(self.files)} ü'
            self.files[identity] = payload + (b'!' if self.mode == 'altered' else b'')
            return 200, {}, json.dumps({'id': identity}).encode()
        from urllib.parse import unquote
        identity = unquote(path.split('/')[4])
        return (200, {}, self.files[identity]) if identity in self.files else (404, {}, b'')


async def rust_upload(loop, name, payload, boundary):
    params = {'loop': glue.LoopAdapter(loop), 'turn': glue.TurnRef({'auth': {'authorization': 'Bearer t'}}), 'name': name,
              'payload': base64.b64encode(payload).decode(), '_boundary': boundary}
    return await glue._call_async('upload', params)


async def python_upload(loop, name, payload, hexpart):
    original = cc.uuid.uuid4
    cc.uuid.uuid4 = lambda: SimpleNamespace(hex=hexpart)
    try:
        return await cc.upload(loop, {'auth': {'authorization': 'Bearer t'}}, name, payload)
    finally:
        cc.uuid.uuid4 = original


def python_sandbox(root):
    workspace_root = Path(root).resolve() if not Path(root).is_symlink() else Path(root)
    namespace = SimpleNamespace(workspace=SimpleNamespace(root=workspace_root),
                                inputs=workspace_root / 'build' / 'in', outputs=workspace_root / 'build' / 'out')
    namespace._real_dir = lambda path: cc.ChatSandbox._real_dir(namespace, path)
    return namespace


def rust_params(root, **extra):
    workspace_root = Path(root).resolve()
    return {'workspace': object(), 'inputs': str(workspace_root / 'build' / 'in'),
            'outputs': str(workspace_root / 'build' / 'out'), **extra}


def rust_call(name, params):
    return glue.unwrap(bridge.shared().call(f'chat_commands.{name}', params))


def trees(rng, count, diff, scratch):
    for case in range(count):
        seed = rng.randrange(1 << 30)
        results = {}
        for side in ('py', 'rs'):
            base = scratch / f'{case}-{side}'
            root, limits = build_tree(seed, base)
            got = {}
            if side == 'py':
                saved = {name: getattr(cc, name) for name in LIMIT_NAMES}
                for name, value in limits.items():
                    setattr(cc, name, value)
                try:
                    got['read'] = outcome(cc.ChatSandbox.read_outputs, python_sandbox(root))
                finally:
                    for name, value in saved.items():
                        setattr(cc, name, value)
            else:
                got['read'] = outcome(lambda: glue._outputs(rust_call('ChatSandbox.read_outputs', rust_params(root, _limits=limits))))
            uploads = []
            for index, (name, data) in enumerate(got['read'][1] if got['read'][0] == 'ok' else []):
                mode = random.Random(seed + index).choice(['ok', 'ok', 'ok', 'refused', 'bad_json', 'no_id', 'altered'])
                loop = StorageLoop(mode)
                hexpart = f'{seed:032x}'[-32:]
                if side == 'py':
                    card = asyncio.run(outcome_async(python_upload(loop, name, data, hexpart)))
                else:
                    card = asyncio.run(outcome_async(rust_upload(loop, name, data, 'earendel-' + hexpart)))
                uploads.append((card, loop.calls))
            got['uploads'] = uploads
            if side == 'py':
                got['reset'] = outcome(cc.ChatSandbox.reset, python_sandbox(root))
            else:
                got['reset'] = outcome(rust_call, 'ChatSandbox.reset', rust_params(root))
            name = random.Random(seed).choice(NAMES + ['x.txt', 'in.csv', 'b.bin'])
            if side == 'py':
                got['add'] = outcome(cc.ChatSandbox.add_input, python_sandbox(root), name, b'data')
            else:
                got['add'] = outcome(rust_call, 'ChatSandbox.add_input', rust_params(root, sandbox_name=name,
                                                                                    data=base64.b64encode(b'data').decode()))
            got['tree'] = snapshot(base)
            results[side] = got
        read = results['py']['read']
        TALLY['outputs read'] += len(read[1]) if read[0] == 'ok' else 0
        TALLY['empty reads'] += read == ('ok', [])
        TALLY['upload ok'] += sum(card[0] == 'ok' for card, _ in results['py']['uploads'])
        TALLY['upload refused'] += sum(card[0] != 'ok' for card, _ in results['py']['uploads'])
        TALLY['reset raised'] += results['py']['reset'][0] == 'raise'
        TALLY['add raised'] += results['py']['add'][0] == 'raise'
        for key in ('read', 'uploads', 'reset', 'add', 'tree'):
            diff.check(f'tree.{key}', seed, results['py'][key], results['rs'][key])


# --- bodies, replies, data URLs ---------------------------------------------------------------

def fuzz_body(rng):
    def name():
        return rng.choice(NAMES + [None, '', 5, ['a'], {'x': 1}, '../../etc/passwd', '/', '.', 'C:\\x\\y.txt', 'a/b/'])

    def item():
        shape = rng.randrange(7)
        if shape == 0:
            return {'type': 'file', 'id': rng.choice(['a', 'b', '', None, 7]), 'name': name()}
        if shape == 1:
            return {'type': 'file', 'file': rng.choice([{'id': 'n1', 'filename': name()}, {'id': 'n2', 'meta': {'name': name()}},
                                                        {'id': 'n3', 'meta': rng.choice([None, {}, 'x'])}, 'notadict'])}
        if shape == 2:
            kind = rng.choice(['image/png', 'IMAGE/JPEG', 'image/webp', 'text/x-nothing', '', 'image/svg+xml', 'application/pdf'])
            return {'type': 'image', 'url': f'data:{kind};base64,iVBORw0KGgo=' + 'A' * rng.randrange(80), 'name': rng.choice([None, name()])}
        if shape == 3:
            return {'type': 'image', 'url': rng.choice(['http://x/y.png', 5, 'data:image/png,raw'])}
        if shape == 4:
            return rng.choice(['x', 3, None])
        return {'type': 'file', 'id': rng.choice(['a', 'b', 'c']), 'name': name()}
    body = {}
    if rng.random() < 0.8:
        body['files'] = [item() for _ in range(rng.randrange(6))] if rng.random() < 0.9 else 'nope'
    if rng.random() < 0.6:
        body['user_message'] = {'files': [item() for _ in range(rng.randrange(4))]} if rng.random() < 0.9 else 'text'
    return body


def fuzz_result(rng):
    def text():
        return rng.choice(['', '  ', 'ok\n', 'é' * 3100, 'line\n' * 700, None, 3])
    return {'ok': rng.choice([True, False, None, 1]), 'exit_code': rng.choice([0, 1, -9, None, 2.5]),
            'reason': rng.choice([None, '', 'command_not_allowed', 'invalid_command', 'command_path_outside_project',
                                  'invalid_command_directory', 'missing_ffmpeg', 'missing_', 'invalid_timeout', 5]),
            'timed_out': rng.choice([False, True, None]), 'stdout': text(), 'stderr': text()}


def misc(rng, count, diff):
    for _ in range(count):
        body = fuzz_body(rng)
        diff.check('attachments', body, outcome(PY['attachments'], copy.deepcopy(body)), outcome(RUST['attachments'], copy.deepcopy(body)))
        diff.check('attachment_note', body, outcome(PY['attachment_note'], copy.deepcopy(body)),
                   outcome(RUST['attachment_note'], copy.deepcopy(body)))
        name = rng.choice(NAMES + ['', None, 0, 'a' * 300, '..', 'x/..', 'a\x00b.txt', '.', 'ÄÖ.ÜÄ'])
        taken = rng.sample(['file', 'a_b.txt', 'a_b-2.txt', 'hidden', 'x.txt'], rng.randrange(4))
        diff.check('safe_name', (name, taken), outcome(PY['safe_name'], name, taken), outcome(RUST['safe_name'], name, taken))
        command = fuzz_line(rng)
        result = fuzz_result(rng)
        cards = [{'name': rng.choice(NAMES), 'size': rng.choice([0, 1023, 1024, 2_500_000, 5 * 1024 ** 3, 10 ** 13, 1536.0])}
                 for _ in range(rng.randrange(3))]
        seconds = rng.choice([0, 0.05, 0.25, 3, 1234.56, 0.15])
        diff.check('describe', (command[:80], result), outcome(PY['describe'], command, result, cards, seconds),
                   outcome(RUST['describe'], command, result, cards, seconds))
        size = rng.choice([0, 1, 1023, 1024, 1048575, 1048576, 1073741823, 1073741824, 10 ** 15, 512.5, 1023.96 * 1024])
        diff.check('_size', size, outcome(PY['_size'], size), outcome(RUST['_size'], size))
        encoded = rng.choice(['iVBORw0KGgo=', 'abc', 'abc=', 'ab==', 'a', '', '=', 'a b', 'ab=c', 'é', '****', 'YWJj' * 10, 'YQ', 'YQ=', 'YQ==='])
        header = rng.choice(['data:image/png;base64', 'data:text/plain', 'data:;base64', 'data:x;base64;y'])
        item = {'data': rng.choice([f'{header},{encoded}', header, f'{header},{encoded},more'])}
        diff.check('fetch_input', item, asyncio.run(outcome_async(PY['fetch_input'](None, {'auth': {}}, item))),
                   asyncio.run(outcome_async(RUST['fetch_input'](None, {'auth': {}}, item))))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seed', type=int, default=20261025)
    parser.add_argument('--lines', type=int, default=20000)
    parser.add_argument('--trees', type=int, default=600)
    parser.add_argument('--misc', type=int, default=5000)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    scratch = Path(tempfile.mkdtemp(prefix='chat-commands-diff-'))
    try:
        diff = Differences()
        workspace_root = scratch / 'workspace'
        workspace = Workspace(workspace_root)
        python = os.path.realpath(sys.executable)
        for _ in range(args.lines):
            line = fuzz_line(rng)
            py = py_command(workspace, line)
            rs = rust_call('_command_argv', {'root': str(workspace.root), 'command': line, 'python': python})
            diff.check('command', line, py, rs)
            reason = py['command'] if isinstance(py['command'], str) else None
            result = {'ok': False, 'reason': reason, 'exit_code': None}
            diff.check('describe(command)', line, outcome(PY['describe'], line, result, [], 0.0),
                       outcome(RUST['describe'], line, result, [], 0.0))
        print(f'commands: {args.lines} lines, {diff.cases} checks, {diff.count} differences')
        before = diff.count
        trees(rng, args.trees, diff, scratch / 'trees')
        print(f'out/ trees: {args.trees} trees, {diff.count - before} differences; {dict(TALLY)}')
        before = diff.count
        misc(rng, args.misc, diff)
        print(f'bodies/replies/data URLs: {args.misc} rounds, {diff.count - before} differences')
        print(f'total: {diff.cases} checks, {diff.count} differences')
        return 1 if diff.count else 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
