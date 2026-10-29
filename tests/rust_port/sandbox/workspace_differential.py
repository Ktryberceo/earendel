"""Differential tests of the Rust `Workspace` (earendel-sandbox, through `RustWorkspace`) against
`scripts/developer_workspace.Workspace`, on the same inputs. Run under the app's CPython 3.12.14
(D6) and under Homebrew 3.15:

    EARENDEL_SANDBOX_HELPER=<target>/release/earendel-sandbox-helper \\
        <python> -B tests/rust_port/sandbox/workspace_differential.py [--seed N] [--ops N]

Sections:
- zip: random members (names ASCII/Unicode/nested, empty to 300 KB, random or repetitive, modes
  0644/0755) through Python's `zipfile` as export_zip writes them and through the Rust writer:
  identical bytes;
- plist: `plistlib.dumps` of package_app's Info.plist for random valid names: identical bytes;
- receipts: a valid `.earendel/app-seals.json` and its mutations (keys, types, JSON forms,
  paths, limits, markers, BOM): the same accept/refuse verdict;
- files: random sequences of write_file/rollback_file/delete_file/read_file/list_files/
  write_output/read_output/remove_output/read_memory/write_memory/artifacts/export_zip/
  export_source_zip/remove_stray_outputs with host-side tampering (links, hard links, binaries, FIFOs, stray build/
  dirs) on two workspaces: the same answer or exception for every step, the same tree after;
- probe: `probe_lines` on random observe_app probe logs (frames, captures, numbers in every JSON
  form, broken lines, every `str.splitlines` separator, more than 200 captures): identical
  `json.dumps` of the answer;
- runs: run/run_command/run_shell (globs, `sh -c`, globs reaching outside the project)/
  shell_programs/check_identity/command_argv cases on both: the same outcome
  (root paths in output replaced by <ROOT>);
- package: rust_build, package_app, receipt, bundle files and export_zip at the same root, one
  implementation after the other: identical bytes, then the receipt read back by a new workspace.

Exit 1 on any difference; the first ones are printed with their input.
"""
import argparse
import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import random
import re
import shutil
import stat
import sys
import tempfile
import warnings
import zipfile

warnings.filterwarnings("ignore", "Duplicate name", UserWarning)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(HERE))
import developer_workspace  # noqa: E402
from developer_workspace import Workspace, WorkspaceError  # noqa: E402
from rust_workspace import RustWorkspace, _Helper  # noqa: E402

DIFFS = []
KINDS = {}
OPS = {}
COUNTS = {}


def first_difference(expected, actual, where=''):
    """The path and the two values of the first place two answers differ."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in list(expected) + [k for k in actual if k not in expected]:
            if expected.get(key, '<absent>') != actual.get(key, '<absent>'):
                return first_difference(expected.get(key, '<absent>'), actual.get(key, '<absent>'), f'{where}.{key}')
    if isinstance(expected, (list, tuple)) and isinstance(actual, (list, tuple)) and len(expected) == len(actual):
        for index, (a, b) in enumerate(zip(expected, actual)):
            if a != b:
                return first_difference(a, b, f'{where}[{index}]')
    return where, expected, actual


def report(section, case, expected, actual):
    COUNTS[section] = COUNTS.get(section, 0) + 1
    if expected != actual:
        DIFFS.append((section, case, expected, actual))
        if len(DIFFS) <= 25:
            where, a, b = first_difference(expected, actual)
            print(f'DIFF {section}: {str(case)[:300]} at {where}\n  python: {str(a)[:600]}\n  rust:   {str(b)[:600]}', flush=True)


def outcome(call):
    try:
        return ('ok', call())
    except WorkspaceError as error:
        return ('WorkspaceError', str(error))
    except OSError as error:
        return ('OSError', error.errno)
    except ValueError as error:
        return ('ValueError', type(error).__name__)


def helper(op, **fields):
    return _Helper.get().request(op, **fields)


# ---------------------------------------------------------------- zip

def python_zip(entries):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, payload, mode in entries:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, payload)
    return output.getvalue()


def random_payload(rng):
    kind = rng.randrange(5)
    size = rng.choice([0, 1, 7, 100, 4096, 65535, 65536, 100000, 300000])
    if kind == 0:
        return rng.randbytes(size)
    if kind == 1:
        return (rng.choice([b'a', b'hello world\n', b'fn main(){}\n']) * (size // 4 + 1))[:size]
    if kind == 2:
        return ''.join(rng.choice('aeiou \né中\U0001F600') for _ in range(size // 3)).encode()
    if kind == 3:
        return bytes(rng.randrange(4) for _ in range(size))
    return b''


def check_zip(rng, count):
    names = ['main.rs', 'src/lib.rs', 'a/b/c/d.txt', 'café.txt', '中文/x.py', 'sources/x', 'earendel-report.json',
             'build/Progetto.app/Contents/MacOS/Progetto', 'é.txt', '\U0001F600.md']
    for _ in range(count):
        entries = [(rng.choice(names) + str(i) * rng.randrange(2), random_payload(rng), rng.choice([0o644, 0o755]))
                   for i in range(rng.randrange(0, 6))]
        expected = python_zip(entries).hex()
        actual = helper('zip', entries=[{'name': n, 'data': p.hex(), 'mode': m} for n, p, m in entries])
        report('zip', [(n, len(p), oct(m)) for n, p, m in entries], expected, actual)


# ---------------------------------------------------------------- plist

def check_plist(rng, count):
    alphabet = 'ABCxyz019 _-'
    for _ in range(count):
        name = rng.choice('Aa0') + ''.join(rng.choice(alphabet) for _ in range(rng.randrange(64)))
        identifier = 'org.earendel.project.' + hashlib.sha256(name.encode()).hexdigest()[:16]
        expected = plistlib.dumps({'CFBundleName': name, 'CFBundleDisplayName': name, 'CFBundleExecutable': name,
            'CFBundleIdentifier': identifier, 'CFBundlePackageType': 'APPL', 'CFBundleVersion': '1',
            'CFBundleShortVersionString': '1.0', 'LSMinimumSystemVersion': '11.0', 'NSHighResolutionCapable': True}).hex()
        report('plist', name, expected, helper('plist', name=name, identifier=identifier))


# ---------------------------------------------------------------- receipts

def valid_receipt(root, name='Progetto'):
    app = f'build/{name}.app'
    files = [{'path': f'{app}/Contents/MacOS/{name}', 'bytes': 1000, 'sha256': 'a' * 64, 'kind': 'artifact',
              'executable': True, 'mode': 0o755},
             {'path': f'{app}/Contents/Info.plist', 'bytes': 500, 'sha256': 'b' * 64, 'kind': 'artifact',
              'executable': False, 'mode': 0o644},
             {'path': f'{app}/Contents/_CodeSignature/CodeResources', 'bytes': 300, 'sha256': 'c' * 64,
              'kind': 'artifact', 'executable': False, 'mode': 0o644}]
    marker = {'path': app, 'executable': files[0]['path'], 'info': files[1]['path'], 'build_sha256': 'd' * 64}
    return {'version': 1, 'root': root, 'files': files, 'packaged': marker}


def mutations(rng, root):
    base = valid_receipt(root)
    yield json.dumps(base).encode()
    yield json.dumps(base, sort_keys=True, separators=(',', ':')).encode()
    yield b'\xef\xbb\xbf' + json.dumps(base).encode()
    yield b'  \n' + json.dumps(base).encode() + b'\n\t'
    yield b'not json'
    yield b''
    yield b'[]'
    yield json.dumps(valid_receipt(root, 'Other App_1')).encode()
    two = valid_receipt(root)
    two['files'] += valid_receipt(root, 'Second')['files']
    yield json.dumps(two).encode()
    texts = {'1': ['1.0', 'true', '1e0', '01', '-0', '"1"', '2', '100000000000000000000000000000000'],
             '1000': ['1000.0', '-1', '67108864', '67108865', 'true', '1e3', 'null']}
    raw = json.dumps(base)
    for value in texts['1']:
        yield raw.replace('"version": 1', '"version": ' + value, 1).encode()
    for value in texts['1000']:
        yield raw.replace('"bytes": 1000', '"bytes": ' + value, 1).encode()
    yield raw.replace('"bytes": 1000', '"bytes": 67108000', 1).replace('"bytes": 500', '"bytes": 67108000', 1).encode()
    yield raw.replace('"mode": 493', '"mode": 420', 1).encode()
    yield raw.replace('"mode": 493', '"mode": 493.0', 1).encode()
    yield raw.replace('"executable": true', '"executable": 1', 1).encode()
    yield raw.replace('"kind": "artifact"', '"kind": "source"', 1).encode()
    yield raw.replace('a' * 64, 'A' * 64, 1).encode()
    yield raw.replace('a' * 64, 'a' * 63, 1).encode()
    yield raw.replace('"root": ' + json.dumps(root), '"root": ' + json.dumps(root + '/'), 1).encode()
    yield raw.replace('"version": 1,', '"version": 1, "version": 1,', 1).encode()
    yield raw.replace('"version": 1,', '"version": 2, "version": 1,', 1).encode()
    yield raw.replace('"version": 1,', '"version": 1, "extra": 0,', 1).encode()
    yield raw.replace('"d' + 'd' * 63, '"' + 'D' * 64, 1).encode()
    yield (raw[:-1] + ', "x": NaN}').encode()
    for _ in range(150):
        data = json.loads(raw)
        choice = rng.randrange(12)
        if choice == 0:
            data.pop(rng.choice(list(data)))
        elif choice == 1:
            row = rng.choice(data['files'])
            row.pop(rng.choice(list(row)))
        elif choice == 2:
            row = rng.choice(data['files'])
            row[rng.choice(list(row))] = rng.choice([None, True, 0, 1.5, '', 'x', [], {}])
        elif choice == 3:
            data['packaged'][rng.choice(list(data['packaged']))] = rng.choice(['build/X.app', None, 1, 'build/Progetto.app'])
        elif choice == 4:
            row = rng.choice(data['files'])
            row['path'] = rng.choice(['build/Progetto.app/Contents/MacOS/Other', 'build/.app/Contents/Info.plist',
                                      'build/Pro\ngetto.app/Contents/Info.plist', 'build/Progetto.app/Contents/Info.plist\n',
                                      'build/Progetto.app/Contents/x', 'build/' + 'P' * 65 + '.app/Contents/Info.plist',
                                      'build/Progetto.app/Contents/MacOS/Progetto'])
        elif choice == 5:
            data['files'] = data['files'][:rng.randrange(3)]
        elif choice == 6:
            data['files'].append(dict(data['files'][rng.randrange(3)]))
        elif choice == 7:
            data['files'] = data['files'] * 50
        elif choice == 8:
            data['packaged']['path'] = 'build/Progetto.app/'
        elif choice == 9:
            data['root'] = rng.choice([None, root.upper(), '', 1])
        elif choice == 10:
            data['files'][0]['executable'] = False
            data['files'][0]['mode'] = 0o644
        else:
            data['packaged'] = rng.choice([None, [], 'x', {}])
        yield json.dumps(data).encode()


def check_receipts(rng):
    root = '/private/tmp/earendel-receipt-root/café project'
    bare = Workspace.__new__(Workspace)
    bare.root = Path(root)
    for payload in mutations(rng, root):
        try:
            bare._validate_seal_receipt(payload)
            expected = True
        except WorkspaceError:
            expected = False
        report('receipts', payload[:200], expected, helper('validate_receipt', payload=payload.hex(), root=root))


# ---------------------------------------------------------------- files

PATHS = ['main.py', 'src/app.py', 'src/deep/x.txt', 'notes.md', 'café.txt', '中.txt', 'tests/test_a.py',
         '.env', 'build/app', 'id_rsa', 'secrets.', 'a..b', '..x', 'x.pem', 'a//b', '../out', 'Build/x', '__pycache__/x',
         'link.txt', 'dir', 'big.txt', 'earendel_macos.rs', 'App.app/Contents/x.txt', 'node_modules/x']
OUTPUTS = ['build/in/a.txt', 'build/out', 'build/x/y/z.bin', 'build', 'build/../x', 'src/a', 'build/link', 'build/link/x.txt']


def snapshot(root):
    rows = []
    for path in sorted(Path(root).rglob('*')):
        relative = path.relative_to(root).as_posix()
        if relative.startswith(('.earendel/policy-', '.earendel/history/')):
            relative = relative.split('/')[0] + '/<history>' if 'history/' in relative else relative
        info = path.lstat()
        kind = 'link' if stat.S_ISLNK(info.st_mode) else 'dir' if stat.S_ISDIR(info.st_mode) else 'file'
        content = hashlib.sha256(path.read_bytes()).hexdigest()[:12] if kind == 'file' and stat.S_ISREG(info.st_mode) else ''
        rows.append((relative, kind, content, stat.S_IMODE(info.st_mode) if kind == 'file' else 0))
    return sorted(set(rows))


def random_text(rng):
    size = rng.choice([0, 1, 10, 1000, 60000, 131072, 131073])
    return ''.join(rng.choice('abc \né') for _ in range(min(size, 2000))) * max(1, size // 2000)


def tamper(rng, root, outside):
    choice = rng.randrange(8)
    target = Path(root) / rng.choice(['link.txt', 'dir', 'bin.dat', 'sub/build', 'fifo', 'hard.txt', 'src/stray'])
    try:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            if choice == 0:
                target.symlink_to(outside)
            elif choice == 1:
                os.link(outside, target)
            elif choice == 2:
                target.write_bytes(b'\xff\xfe binary')
            elif choice == 3:
                (target / 'build').mkdir(parents=True)
            elif choice == 4:
                os.mkfifo(target)
            elif choice == 5:
                target.mkdir()
            else:
                target.write_text('host side')
    except OSError:
        pass
    return target.relative_to(root).as_posix()


def normalize(value, roots):
    if isinstance(value, bytes):
        return ('bytes', hashlib.sha256(value).hexdigest())
    if isinstance(value, str):
        for root in roots:
            value = value.replace(str(root), '<ROOT>')
        # A run's private directory (its HOME, which `~` expands to).
        value = re.sub(r'<ROOT>/\.earendel-tmp/[0-9a-f]{32}/', '<ROOT>/.earendel-tmp/<private>/', value)
        # Run durations reported by test runners (node: "(1.2ms)", "duration_ms 22.1"; unittest).
        value = re.sub(r'\d+(\.\d+)?ms\b', '<ms>', value)
        value = re.sub(r'duration_ms \d+(\.\d+)?', 'duration_ms <ms>', value)
        return re.sub(r'Ran (\d+) tests? in \d+\.\d+s', r'Ran \1 tests in <s>', value)
    if isinstance(value, dict):
        return {key: normalize(item, roots) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize(item, roots) for item in value]
    return value


def check_files(rng, base, sequences, steps):
    outside = base / 'outside.txt'
    outside.write_text('OUTSIDE')
    for sequence in range(sequences):
        roots = [base / f'py-{sequence}' / 'project', base / f'rs-{sequence}' / 'project']
        spaces = [Workspace(roots[0]), RustWorkspace(roots[1])]
        roots = [space.root for space in spaces]
        for step in range(steps):
            op = rng.randrange(17)
            path = rng.choice(PATHS)
            if op == 0 or op == 1:
                text = random_text(rng)
                path = path if rng.random() < 0.5 else rng.choice(PATHS[:7])
                calls = [lambda s: s.write_file(path, text)]
                case = ('write_file', path, len(text))
            elif op == 2:
                calls, case = [lambda s: s.rollback_file(path)], ('rollback_file', path)
            elif op == 3:
                calls, case = [lambda s: s.read_file(path)], ('read_file', path)
            elif op == 4:
                calls, case = [lambda s: s.list_files()], ('list_files',)
            elif op == 5:
                output = rng.choice(OUTPUTS)
                payload = rng.randbytes(rng.choice([0, 10, 1024 * 1024 + 1]))
                calls, case = [lambda s: s.write_output(output, payload)], ('write_output', output, len(payload))
            elif op == 6:
                output = rng.choice(OUTPUTS)
                calls, case = [lambda s: s.remove_output(output)], ('remove_output', output)
            elif op == 7:
                memory = rng.choice(['', 'note', 'x' * 2049, None, 'é' * 1024])
                calls, case = [lambda s: s.write_memory(memory)], ('write_memory', str(memory)[:10])
            elif op == 8:
                calls, case = [lambda s: s.read_memory()], ('read_memory',)
            elif op == 9:
                calls, case = [lambda s: s.artifacts()], ('artifacts',)
            elif op == 10:
                calls, case = [lambda s: s.export_zip()], ('export_zip',)
            elif op == 11:
                reason = rng.choice(['test_failed', 'A', '', 'x' * 65, 'developer_deadline'])
                calls, case = [lambda s: s.export_source_zip(reason)], ('export_source_zip', reason)
            elif op == 12:
                calls, case = [lambda s: s.remove_stray_outputs()], ('remove_stray_outputs',)
            elif op == 14:
                # Mostly a source written earlier in the sequence (write, delete, rollback, delete again).
                target = path if rng.random() < 0.3 else rng.choice(PATHS[:7])
                calls, case = [lambda s: s.delete_file(target)], ('delete_file', target)
            elif op == 15:
                output = rng.choice(OUTPUTS + ['build/in/a.txt'] * 3)
                limit = rng.choice([0, 5, 1024 * 1024, 2 * 1024 * 1024])
                calls, case = [lambda s: s.read_output(output, limit)], ('read_output', output, limit)
            elif op == 16:
                # A UTF-8 output a run could have written, for read_output to succeed.
                output = rng.choice(OUTPUTS[:3])
                payload = random_text(rng).encode('utf-8')[:1024 * 1024]
                calls, case = [lambda s: s.write_output(output, payload)], ('write_output', output, len(payload))
            else:
                touched = tamper(rng, roots[0], outside)
                # Apply the identical change on the Rust side.
                source, target = roots[0] / touched, roots[1] / touched
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                elif target.exists() or target.is_symlink():
                    target.unlink()
                if source.is_symlink():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.symlink_to(os.readlink(source))
                elif source.is_dir():
                    shutil.copytree(source, target, symlinks=True)
                elif source.exists() and stat.S_ISFIFO(source.lstat().st_mode):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.mkfifo(target)
                elif source.exists() and source.lstat().st_nlink > 1:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.link(outside, target)
                elif source.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                continue
            results = [normalize(outcome(lambda: calls[0](space)), roots) for space in spaces]
            KINDS[results[0][0]] = KINDS.get(results[0][0], 0) + 1
            OPS[(case[0], results[0][0])] = OPS.get((case[0], results[0][0]), 0) + 1
            report('files', (sequence, step) + case, results[0], results[1])
        report('files', (sequence, 'tree'), snapshot(roots[0]), snapshot(roots[1]))
        report('files', (sequence, 'outside'), 'OUTSIDE', outside.read_text())


# ---------------------------------------------------------------- probe

def random_number(rng):
    return rng.choice(['0', '-0', '1', '0.40', '0.20', '1e2', '1E-3', '-2.5', '256', '256.0', '12345678901234567890123',
                       '0.1000000000000000055511151231257827', '1.5e300', '3.0e-310'])


def random_probe_line(rng):
    n = lambda: random_number(rng)
    colors = lambda: '[' + ','.join(f'["#{rng.randrange(1 << 24):06x}",{n()}]' for _ in range(rng.randrange(4))) + ']'
    return rng.choice([
        lambda: '{"t":%s,"width":%s,"height":%s,"items":[{"text":"Colori: \u00e9"},{"rect":[%s,40,24,24],"color":[0.5,%s,1]}]}' % (n(), n(), n(), n(), n()),
        lambda: '{"t":%s,"capture":{"width":%s,"height":%s,"colors":%s}}' % (n(), n(), n(), colors()),
        lambda: '{"capture":{"colors":%s,"extra":1}}' % colors(),
        lambda: '{"t":%s,"capture":{"colors":"x"}}' % n(),
        lambda: '{"t":1,"capture":[1],"items":"no"}',
        lambda: '{"items":[],"capture":{"colors":[]}}',
        lambda: '{"t":1,"t":2,"capture":{"width":1,"width":3,"colors":[]}}',
        lambda: '  {"t":%s,"capture":{"colors":[]}}  ' % n(),
        lambda: '[1,2]', lambda: '"text"', lambda: '3', lambda: 'null', lambda: '', lambda: 'not json',
        lambda: '{"t":1,', lambda: '{"items":[]} trailing', lambda: '{"t":"\ud83d\ude00","capture":{"colors":[]}}',
    ])()


def check_probe(rng, count):
    separators = ['\n', '\r\n', '\r', '\x0b', '\x0c', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029']
    cases = ['', '\n\n', ''.join('{"t":%d,"capture":{"colors":[]}}\n' % i for i in range(250))]
    for _ in range(count):
        lines = [random_probe_line(rng) for _ in range(rng.randrange(1, 12))]
        cases.append(''.join(line + rng.choice(separators) for line in lines))
    for text in cases:
        expected = json.dumps(developer_workspace.probe_lines(text))
        actual = json.dumps(helper('probe_lines', text=text))
        report('probe', text[:300], expected, actual)


# ---------------------------------------------------------------- runs

RUN_CASES = [
    ('files', {'main.py': 'print("hi")'}, ('run', 'python_check', '')),
    ('files', {'main.py': 'def broken(:\n'}, ('run', 'python_check', '')),
    ('files', {'main.py': 'x=1'}, ('run', 'python_check', 'missing.py')),
    ('files', {'tests/test_a.py': 'import unittest\nclass T(unittest.TestCase):\n def test_x(self): self.assertTrue(True)'},
     ('run', 'python_test', '')),
    ('files', {'tests/test_a.py': 'import unittest\nclass T(unittest.TestCase):\n def test_x(self): self.fail("no")'},
     ('run', 'python_test', '')),
    ('files', {'main.js': 'console.log(1+1)'}, ('run', 'node_check', '')),
    ('files', {'a.test.mjs': "import test from 'node:test';test('t',()=>{})"}, ('run', 'node_test', '')),
    ('files', {'main.rs': 'fn main(){println!("x");}'}, ('run', 'rust_build', '')),
    ('files', {'main.rs': '#[test] fn t(){assert_eq!(1,1)}\nfn main(){}'}, ('run', 'rust_test', '')),
    ('files', {'main.rs': 'fn main(){ let x: u8 = "a"; }'}, ('run', 'rust_build', '')),
    ('files', {}, ('run', 'cargo_build', '')),
    ('files', {}, ('run', 'launch_cli', '')),
    ('files', {}, ('run', 'sh', '')),
    ('files', {}, ('run', 'python_check', '', True)),
    ('files', {}, ('run', 'launch_gui', 'x')),
    ('files', {'main.py': 'print(1)'}, ('command', ['python3', '-c', 'print(40+2)'])),
    ('files', {'main.py': 'print(1)'}, ('command', ['python3', 'main.py'])),
    ('files', {}, ('command', ['python3', '/etc/passwd'])),
    ('files', {}, ('command', ['bash', '-c', 'x'])),
    ('files', {}, ('command', ['python3', '-c', 'import os;print(os.environ["EARENDEL_TEST_PORTS"].count(","))'])),
    ('files', {}, ('command', ['python3', '-c', 'open("main.py","w").write("x")'])),
    ('files', {}, ('command', ['node', '-e', 'console.log(process.argv.length)'])),
    ('files', {}, ('command', [])),
    ('files', {}, ('command', ['python3', 'a\0b'])),
    ('files', {}, ('command', ['python3', '-c', 'print(1)'], 'build')),
    ('files', {}, ('command', ['python3', '-c', 'print(1)'], 'src')),
    ('files', {}, ('command', ['python3', '-c', 'import sys;print(sys.stdin.read())'], '', b'piped')),
    ('files', {}, ('shell', 'echo hello | tr a-z A-Z; ls build')),
    ('files', {}, ('shell', 'osascript -e 1')),
    ('files', {}, ('shell', 'cat <<EOF\nheredoc\nEOF')),
    ('files', {}, ('shell', '')),
    ('files', {}, ('shell', 'exit 3')),
    # Globbing is on (--no-rcs, not -f) and `sh` is the same shell (main 613fd807).
    ('files', {}, ('shell', 'mkdir -p build/v && echo a > build/v/x.csv && echo b > build/v/y.csv && '
                            'for f in build/v/*.csv; do cat "$f"; done')),
    ('files', {}, ('shell', 'mkdir -p build/v && touch build/v/x build/v/y && sh -c "echo inner; ls build/v/*"')),
    ('files', {'main.py': 'x', 'src/app.py': 'y'}, ('shell', 'echo *; echo */*; echo .*; echo nomatch*')),
    ('files', {}, ('shell', 'echo /Users/*/Desktop; ls /Users/*/Desktop | head -3; echo ~/*; cat ../* 2>&1 | head -3')),
    ('files', {}, ('shell', 'cat /etc/*.conf 2>/dev/null | wc -c; echo /private/tmp/* | wc -w')),
    ('files', {}, ('shell', 'sh -c "curl http://example.com"; sh -c "osascript -e 1"; echo $?')),
    ('files', {}, ('shell', 'sh -c \'echo $0 $-; set -o | grep -E "^(glob|rcs|shwordsplit) "\'')),
    ('files', {}, ('shell', 'echo $0 $-; set -o | grep -E "^(noglob|glob|rcs|globalrcs) "')),
    ('files', {}, ('shell', 'ENV=build/e.sh; echo "echo SOURCED" > build/e.sh; export ENV; sh -c "echo plain"; sh -i -c "echo inter" 2>&1')),
    ('files', {}, ('shell', 'sh -c "echo hi > main.py"; cat main.py 2>&1; sh -c "sh -c \\"echo deep\\""')),
    ('files', {}, ('programs',)),
    ('files', {'main.py': 'x'}, ('identity', 'python_test', '')),
    ('files', {'a.test.js': 'x', 'b.test.mjs': 'y'}, ('identity', 'node_test', '')),
    ('files', {'main.rs': 'fn main(){}'}, ('identity', 'rust_build', '')),
    ('files', {'main.rs': 'fn main(){}'}, ('identity', 'rust_test', 'main.rs')),
    ('files', {}, ('identity', 'sh', 'x')),
    ('files', {}, ('argv', ['python', '-c', 'x=1'])),
    ('files', {}, ('argv', ['node', 'a=/etc', 'b'])),
    ('files', {}, ('argv', ['ffprobe', '~x'])),
    ('files', {}, ('argv', ['rustc', 'a:../b'])),
    ('files', {}, ('argv', ['build/app'])),
    ('files', {}, ('admission',)),
    ('files', {}, ('observe', 1, '', '', '')),
    ('files', {}, ('observe', True, '', '', '')),
    ('files', {}, ('observe', 3, 'bad key', '', '')),
    ('files', {}, ('observe', 3, 'a@1,b@2.5', 'zzzzzz', '')),
    ('files', {}, ('observe', 3, '', '', '2:FF0000')),
    ('files', {}, ('observe', 3, 'a@1', '', '')),
    ('files', {'main.rs': 'fn main(){println!("cli, no window");}'}, ('observe', 2.5, 'a@1', '', '')),
    ('files', {'main.rs': 'fn main(){println!("cli, no window");}'}, ('observe', 3, '', '', '')),
]


async def run_case(space, action):
    kind = action[0]
    if kind == 'run':
        timeout = action[3] if len(action) > 3 else 120
        return await space.run(action[1], action[2], timeout=timeout)
    if kind == 'command':
        cwd = action[2] if len(action) > 2 else ''
        stdin = action[3] if len(action) > 3 else None
        if cwd:
            (space.root / cwd).mkdir(exist_ok=True)
        return await space.run_command(action[1], cwd=cwd, stdin=stdin)
    if kind == 'shell':
        return await space.run_shell(action[1])
    if kind == 'programs':
        return space.shell_programs()
    if kind == 'identity':
        return space.check_identity(action[1], action[2])
    if kind == 'argv':
        return space.command_argv(action[1])
    if kind == 'observe':
        if (space.root / 'main.rs').exists():
            built = await space.run('rust_build')
            if not built['ok']:
                # No rustc (an isolated HOME hides rustup): both sides must say so the same way.
                return {'build': built}
        return await space.observe_app(action[1], keys=action[2], screen=action[3], screen_after=action[4])
    return await space.admission()


def comparable(result):
    if isinstance(result, dict):
        result = dict(result)
        for row in result.get('artifacts', []) or []:
            if row.get('path', '').startswith('build/'):
                row['sha256'] = '<build>'
                row['bytes'] = '<build>'
    return result


def check_runs(base):
    for index, (_, files, action) in enumerate(RUN_CASES):
        results, roots = [], []
        for name, factory in (('py', Workspace), ('rs', RustWorkspace)):
            space = factory(base / f'run-{name}-{index}' / 'project')
            roots.append(space.root)
            for path, text in files.items():
                space.write_file(path, text)

            async def go():
                try:
                    return ('ok', await run_case(space, action))
                except WorkspaceError as error:
                    return ('WorkspaceError', str(error))
            results.append(asyncio.run(go()))
        results = [normalize(comparable(r), roots) for r in results]
        report('runs', action, results[0], results[1])


# ---------------------------------------------------------------- package

def bundle(root, name='Progetto'):
    app = Path(root) / 'build' / (name + '.app') / 'Contents'
    return {part: (app / part).read_bytes().hex() for part in ('MacOS/' + name, 'Info.plist', '_CodeSignature/CodeResources')}


def package_once(factory, root):
    space = factory(root)
    space.write_file('main.rs', 'fn main(){println!("packaged");}')
    built = asyncio.run(space.run('rust_build'))
    answer = {'built': built['ok'], 'binary': (Path(space.root) / 'build/app').read_bytes().hex() if built['ok'] else None}
    answer['package'] = outcome(lambda: space.package_app())
    answer['receipt'] = (Path(space.root) / '.earendel/app-seals.json').read_bytes().decode()
    answer['bundle'] = bundle(space.root)
    answer['export'] = outcome(lambda: hashlib.sha256(space.export_zip()).hexdigest())
    answer['source_export'] = outcome(lambda: space.export_source_zip('test_failed')['sha256'])
    copies = Path(root).parent / 'copies'
    copies.mkdir(exist_ok=True)
    answer['copy_sealed'] = outcome(lambda: space.copy_app_to(copies, 'Copied'))
    answer['copy_sealed_again'] = outcome(lambda: space.copy_app_to(copies, 'Copied'))
    answer['again'] = outcome(lambda: space.package_app('Second App'))
    # A new workspace reads the receipt back: strict replacement only.
    reopened = factory(root)
    answer['reopened_packaged_launch'] = asyncio.run(reopened.run('launch_gui'))['reason']
    answer['reopened_package'] = outcome(lambda: reopened.package_app())
    answer['copy'] = outcome(lambda: reopened.copy_app_to(copies))
    del space, reopened
    return answer


def check_package(base):
    root = base / 'package-root' / 'project'
    results = []
    for factory in (Workspace, RustWorkspace):
        if root.parent.exists():
            shutil.rmtree(root.parent)  # our own scratch directory
        results.append(normalize(package_once(factory, root), [root.resolve()]))
    for key in results[0]:
        report('package', key, results[0][key], results[1][key])
    # The comparison is only evidence when the Python side really built and sealed the app.
    report('package', 'python built and sealed', (True, 'ok'), (results[0]['built'], results[0]['package'][0]))
    print('package:', {key: value[0] if isinstance(value, list) else value for key, value in results[0].items()
                       if key in ('built', 'package', 'export', 'source_export', 'again', 'reopened_package', 'copy',
                                  'reopened_packaged_launch')})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seed', type=int, default=20261025)
    parser.add_argument('--zips', type=int, default=300)
    parser.add_argument('--sequences', type=int, default=12)
    parser.add_argument('--steps', type=int, default=60)
    parser.add_argument('--probes', type=int, default=3000)
    parser.add_argument('--skip', default='')
    args = parser.parse_args()
    rng = random.Random(args.seed)
    skip = set(args.skip.split(','))
    with tempfile.TemporaryDirectory(prefix='earendel-ws-diff-') as temp:
        base = Path(temp).resolve()
        if 'zip' not in skip:
            check_zip(rng, args.zips)
        if 'plist' not in skip:
            check_plist(rng, 200)
        if 'receipts' not in skip:
            check_receipts(rng)
        if 'files' not in skip:
            check_files(rng, base, args.sequences, args.steps)
        if 'probe' not in skip:
            check_probe(rng, args.probes)
        if 'runs' not in skip:
            check_runs(base)
        if 'package' not in skip:
            check_package(base)
    print(sys.version.split()[0], 'cases:', COUNTS, 'file-op outcomes:', KINDS, 'per op:', dict(sorted(OPS.items())), 'differences:', len(DIFFS))
    return 1 if DIFFS else 0


if __name__ == '__main__':
    sys.exit(main())
