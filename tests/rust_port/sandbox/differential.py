"""Differential tests of the earendel-sandbox crate against scripts/developer_workspace.py.

Runs the Rust example driver `sandbox_diff` (host/crates/sandbox/examples/) and the Python
implementation on the same inputs and compares the answers exactly:

- `_parts`: random relative paths (Unicode, NFC/NFD, `..`, NUL, backslashes, colons, secret
  names and suffixes, hidden files, internal names, long names), both `internal` values;
- `_policy`, `_shell_policy`, `_migration_policy`: random roots, tools, private directories,
  options, test ports and lease ports (paths with quotes, backslashes, controls, non-ASCII);
- `_bytes` and `_atomic` on a real tree of regular files, hard links, symlinks (leaf, parent,
  dangling), FIFOs, directories and oversize files: the same outcome and the same tree after;
- `_local_addresses`: the same set on this Mac.

Usage (from the worktree root):

    cd host && CARGO_TARGET_DIR=<dir> cargo build --release -p earendel-sandbox --example sandbox_diff
    python3 tests/rust_port/sandbox/differential.py --driver <dir>/release/examples/sandbox_diff

Exit 1 on any difference; the first ones are printed with their input.
"""
import argparse
import json
import os
from pathlib import Path
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import types
import unicodedata

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_workspace  # noqa: E402
from developer_workspace import Workspace, WorkspaceError  # noqa: E402

TOOL_NAMES = ('python', 'rustc', 'cargo', 'node', 'sandbox-exec', 'clang', 'ffmpeg', 'ffprobe')


class Driver:
    def __init__(self, path):
        self._proc = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                      encoding='utf-8', bufsize=1)

    def call(self, request):
        self._proc.stdin.write(json.dumps(request, ensure_ascii=True) + '\n')
        self._proc.stdin.flush()
        return json.loads(self._proc.stdout.readline())

    def close(self):
        self._proc.stdin.close()
        self._proc.wait(10)


def bare(root='/w/project', tools=None, lease_ports=()):
    """A Workspace with only the state _parts/_policy/_parent read (no __init__ side effects)."""
    ws = Workspace.__new__(Workspace)
    ws.root = Path(root)
    ws._tools = dict(tools or {'python': '/py/bin/python3'})
    rows = tuple(('token%02d' % i, 10 + i, 20 + i, '127.0.0.1', port) for i, port in enumerate(lease_ports))
    ws._lease_snapshot = lambda: rows  # instance attribute: only the lease snapshot is synthetic
    return ws


def python_answer(call):
    try:
        return {'ok': call()}
    except WorkspaceError as error:
        return {'error': str(error)}
    except OSError as error:
        return {'os_error': error.errno}


# ---------------------------------------------------------------- _parts

# pathlib suffix/stem edges where CPython 3.12 (the app) and 3.13+ differ (D6).
PIECES = ['secrets.', 'id_rsa.', '..pem', 'a.pem.', 'credentials..', '..key', 'keychain.', 'a', 'src', 'main.rs', 'tests', 'x.py', '..', '.', '', 'a\\b', 'a:b', 'nul\0', 'ok-name',
          '.env', '.env.local', '.envrc', '.git', '.hidden', 'build', 'BUILD', 'Build', 'target', 'node_modules',
          '__pycache__', '.earendel', '.earendel-tmp', 'credentials', 'Credentials.json', 'secrets', 'SECRETS.txt',
          'id_rsa', 'id_rsa.pub', 'ID_ED25519', 'id_dsa', 'authorized_keys', 'known_hosts', 'keychain',
          'keychains', 'login.keychain-db', 'x.keychain', 'cert.pem', 'cert.PEM', 'k.key', 'a.p12', 'b.pfx',
          'a.pem.txt', 'pem', '.pem', 'a.', 'a..', '...', 'a...pem', 'key', 'x.KEY', 'Keychain',
          'KEY', 'crédentials', 'café', 'café', 'Été', 'Été',
          'ΣΣ', 'İd_rsa', 'straße', '文件', '\U0001F600.txt', ' ', ' ', 'a b',
          'İ', 'ID_RSȦ', 'secretſ', 'tab\tname', 'new\nline', '\x7f', '﻿bom', 'x' * 120,
          'é' * 100, '\u0000', '/', '//', 'a/b', '~', '$HOME', '-rf', 'con', 'aux']


def random_piece(rng):
    roll = rng.random()
    if roll < 0.6:
        piece = rng.choice(PIECES)
    elif roll < 0.8:
        piece = ''.join(rng.choice('abcXYZ._-:\\ éKİΣ') for _ in range(rng.randint(1, 8)))
    else:
        piece = ''.join(chr(rng.choice([rng.randint(0x20, 0x7e), rng.randint(0xa0, 0x2fff),
                                         rng.randint(0x1f300, 0x1f6ff), rng.randint(0, 0x1f)]))
                        for _ in range(rng.randint(1, 12)))
    if rng.random() < 0.1:
        piece = rng.choice([str.upper, str.lower, str.title])(piece)
    if rng.random() < 0.1:
        piece = unicodedata.normalize(rng.choice(['NFC', 'NFD', 'NFKC', 'NFKD']), piece)
    return piece


def random_path(rng):
    path = '/'.join(random_piece(rng) for _ in range(rng.randint(1, 6)))
    roll = rng.random()
    if roll < 0.05:
        path = '/' + path
    elif roll < 0.1:
        path += '/'
    elif roll < 0.15:
        path = path * rng.randint(2, 40)
    elif roll < 0.18:
        path = 'a/' * rng.randint(110, 125)
        path = path[:rng.randint(235, 245)]
    return path


def check_parts(driver, rng, count, report):
    ws = bare()
    seen = 0
    for index in range(count):
        relative = random_path(rng)
        if any(0xd800 <= ord(c) <= 0xdfff for c in relative):
            continue  # D4: lone surrogates cannot cross the JSON boundary
        for internal in (False, True):
            expected = python_answer(lambda: ws._parts(relative, internal=internal))
            actual = driver.call({'op': 'parts', 'relative': relative, 'internal': internal})
            seen += 1
            if expected != actual:
                report('parts', {'relative': relative, 'internal': internal}, expected, actual)
    return seen


# ---------------------------------------------------------------- policies

def random_abs(rng):
    pieces = [rng.choice(['Users', 'opt', 'private', 'var', 'Earendel Projects', 'progetto-è', 'q"uote',
                          'back\\slash', 'tab\tx', 'new\nline', '文', '\U0001F600', 'a.b', '..', '.', '',
                          'ctrl\x01\x1f\x7f', 'bin', 'python3', 'build', ' sep'])
              for _ in range(rng.randint(0, 5))]
    lead = rng.choice(['/', '/', '/', '//', '///'])
    tail = rng.choice(['', '', '/'])
    return lead + '/'.join(pieces) + tail


def random_tools(rng):
    tools = {'python': rng.choice([random_abs(rng), '/opt/homebrew/Cellar/python@3.15/3.15.0/Frameworks/'
                                   'Python.framework/Versions/3.15/bin/python3.15'])}
    for name in TOOL_NAMES[1:]:
        tools[name] = rng.choice([None, None, '', random_abs(rng)])
    return tools


def random_ports(rng):
    return tuple(rng.choice([1, 80, 40001, 65535, rng.randint(1024, 65535)]) for _ in range(rng.randint(0, 4)))


def policy_case(rng):
    return {'root': random_abs(rng), 'tools': random_tools(rng),
            'lease_ports': sorted(rng.randint(1024, 65535) for _ in range(rng.randint(0, 2)))}


# D10 (STATE.md; security review "Fixes (D10)"): the only lines Rust's policies may add to Python's,
# as in host/crates/sandbox/tests/sbpl_goldens.rs. Each must appear exactly once; without them the text
# must be Python's byte for byte. Anything else stays a difference.
_D10_MARKER = re.compile(r'\(allow mach-lookup \(global-name "com\.formray\.earendel\.run\.[0-9a-f]{32}"\)\)')
_D10_STAGE = re.compile(r'\(deny file-write\* \(literal ".*\.earendel-tmp"\) \(subpath ".*\.earendel-tmp/data-stages"\)\)')


def without_d10(answer, op):
    if not (isinstance(answer, dict) and isinstance(answer.get('ok'), str)):
        return answer
    lines = answer['ok'].split('\n')
    for pattern in ([_D10_MARKER] if op == 'migration_policy' else [_D10_STAGE, _D10_MARKER]):
        hits = [line for line in lines if pattern.fullmatch(line)]
        if len(hits) != 1:
            return answer  # missing or repeated D10 line: compared as is, so it is reported
        lines.remove(hits[0])
    return {**answer, 'ok': '\n'.join(lines)}


def check_policies(driver, rng, count, report):
    seen = 0
    for _ in range(count):
        host = policy_case(rng)
        ws = bare(host['root'], host['tools'], host['lease_ports'])
        private = random_abs(rng)
        options = {'loopback': rng.random() < 0.5, 'gui': rng.random() < 0.5, 'compiler': rng.random() < 0.5,
                   'children': rng.random() < 0.5, 'writes': rng.choice(['workspace', 'private', 'build']),
                   'screen_capture': rng.random() < 0.5, 'test_ports': list(random_ports(rng))}
        if rng.random() < 0.05:
            options['test_ports'].append(rng.choice([0, 65536, 70000, -1]))
        request_host = {**host, 'root': str(ws.root)}  # Workspace.root is a Path
        expected = python_answer(lambda: ws._policy(Path(private), options['loopback'], options['gui'],
                                                    options['compiler'], options['children'], writes=options['writes'],
                                                    screen_capture=options['screen_capture'],
                                                    test_ports=tuple(options['test_ports'])))
        actual = without_d10(driver.call({'op': 'policy', 'host': request_host, 'private': private, 'options': options}), 'policy')
        seen += 1
        if expected != actual:
            report('policy', {'host': request_host, 'private': private, 'options': options}, expected, actual)
        programs = {random_abs(rng) for _ in range(rng.randint(0, 6))}
        if rng.random() < 0.3:
            programs.add('/bin/zsh')
        programs = sorted(programs)
        ports = list(random_ports(rng))
        expected = python_answer(lambda: ws._shell_policy(Path(private), frozenset(programs), tuple(ports)))
        actual = without_d10(driver.call({'op': 'shell_policy', 'host': request_host, 'private': private, 'programs': programs,
                              'test_ports': ports}), 'shell_policy')
        seen += 1
        if expected != actual:
            report('shell_policy', {'host': request_host, 'private': private, 'programs': programs}, expected, actual)
        directory, sql = random_abs(rng), random_abs(rng)
        migration = types.SimpleNamespace(directory=Path(directory), sql=Path(sql))
        expected = python_answer(lambda: ws._migration_policy(migration))
        actual = without_d10(driver.call({'op': 'migration_policy', 'host': request_host, 'directory': directory, 'sql': sql}), 'migration_policy')
        seen += 1
        if expected != actual:
            report('migration_policy', {'host': request_host, 'directory': directory, 'sql': sql}, expected, actual)
    return seen


# ---------------------------------------------------------------- file operations

def build_tree(base):
    """A fixture project with every kind of entry the boundary must refuse or accept."""
    root = base / 'project'
    outside = base / 'outside'
    outside.mkdir()
    (outside / 'secret.txt').write_text('outside')
    root.mkdir()
    (root / 'a.txt').write_text('alpha')
    (root / 'empty.txt').write_bytes(b'')
    (root / 'big.bin').write_bytes(b'x' * 200)
    (root / 'dir').mkdir()
    (root / 'dir' / 'b.txt').write_text('beta')
    (root / 'dir' / 'deep').mkdir()
    (root / 'dir' / 'deep' / 'c.txt').write_text('gamma')
    os.link(root / 'a.txt', root / 'hard.txt')
    (root / 'leaf-link').symlink_to(outside / 'secret.txt')
    (root / 'dir-link').symlink_to(outside, target_is_directory=True)
    (root / 'dir' / 'up-link').symlink_to(root, target_is_directory=True)
    (root / 'dangling').symlink_to(base / 'missing')
    os.mkfifo(root / 'fifo')
    (root / '.earendel').mkdir()
    (root / '.earendel' / 'r.json').write_text('{}')
    return root.resolve()


FILE_NAMES = ['a.txt', 'empty.txt', 'big.bin', 'dir', 'dir/b.txt', 'dir/deep/c.txt', 'dir/deep', 'hard.txt',
              'leaf-link', 'dir-link/secret.txt', 'dir-link', 'dir/up-link/a.txt', 'dangling', 'fifo',
              'fifo/x', 'a.txt/x', 'missing.txt', 'missing/x.txt', 'dir/missing/x', '.earendel/r.json',
              'new.txt', 'dir/new.txt', 'dir/deep/new/more.txt', 'dir-link/new.txt', '../outside/secret.txt',
              'a//b', 'id_rsa', 'build/app']


def snapshot(root):
    rows = []
    for directory, dirs, names in os.walk(root, followlinks=False):
        for name in sorted(dirs + names):
            path = Path(directory) / name
            info = path.lstat()
            kind = ('link' if path.is_symlink() else 'dir' if path.is_dir() else 'fifo'
                    if not path.is_file() else 'file')
            content = path.read_bytes().hex() if kind == 'file' else os.readlink(path) if kind == 'link' else ''
            if kind == 'link':
                content = content.replace(str(root.parent), '<BASE>')
            rows.append((str(path.relative_to(root)), kind, info.st_nlink if kind == 'file' else 0, content,
                         oct(info.st_mode & 0o777) if kind != 'link' else ''))
    return sorted(rows)


def check_files(driver, rng, count, report):
    seen = 0
    with tempfile.TemporaryDirectory(prefix='earendel-sandbox-diff-') as temp:
        base = Path(temp).resolve()
        (base / 'py').mkdir()
        (base / 'rs').mkdir()
        py_root, rs_root = build_tree(base / 'py'), build_tree(base / 'rs')
        ws = bare(py_root)
        for _ in range(count):
            relative = rng.choice(FILE_NAMES)
            internal = rng.random() < 0.3
            limit = rng.choice([0, 4, 5, 100, 200, 199, 131072])
            expected = python_answer(lambda: ws._bytes(relative, internal=internal, limit=limit).hex())
            actual = driver.call({'op': 'bytes', 'root': str(rs_root), 'relative': relative, 'internal': internal,
                                  'limit': limit})
            seen += 1
            if expected != actual:
                report('bytes', {'relative': relative, 'internal': internal, 'limit': limit}, expected, actual)
            if rng.random() < 0.3:
                payload = bytes(rng.randrange(256) for _ in range(rng.randint(0, 64)))
                expected = python_answer(lambda: ws._atomic(relative, payload, internal=internal))
                actual = driver.call({'op': 'atomic', 'root': str(rs_root), 'relative': relative,
                                      'payload_hex': payload.hex(), 'internal': internal})
                seen += 1
                if expected != actual:
                    report('atomic', {'relative': relative, 'internal': internal}, expected, actual)
                if snapshot(py_root) != snapshot(rs_root):
                    report('atomic_tree', {'relative': relative}, snapshot(py_root), snapshot(rs_root))
                    break
        os.unlink(py_root / 'fifo')
        os.unlink(rs_root / 'fifo')
    return seen


def check_addresses(driver, report):
    expected = sorted([int(family), str(address[0]), int(address[2]) if len(address) > 2 else 0]
                      for family, address in developer_workspace._local_addresses())
    actual = driver.call({'op': 'local_addresses'})
    actual = sorted(actual.get('ok', [])) if 'ok' in actual else actual
    if expected != actual:
        report('local_addresses', {}, expected, actual)
    return len(expected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--driver', required=True)
    parser.add_argument('--paths', type=int, default=20000)
    parser.add_argument('--policies', type=int, default=2000)
    parser.add_argument('--files', type=int, default=3000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    driver = Driver(args.driver)
    differences = []

    def report(kind, case, expected, actual):
        differences.append(kind)
        if len(differences) <= 10:
            print('DIFF', kind, json.dumps(case, ensure_ascii=True)[:400], '\n  python:', str(expected)[:300],
                  '\n  rust:  ', str(actual)[:300])

    counts = {'parts': check_parts(driver, rng, args.paths, report),
              'policies': check_policies(driver, rng, args.policies, report),
              'files': check_files(driver, rng, args.files, report),
              'local_addresses': check_addresses(driver, report)}
    driver.close()
    print(json.dumps({'compared': counts, 'differences': len(differences), 'seed': args.seed}))
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
