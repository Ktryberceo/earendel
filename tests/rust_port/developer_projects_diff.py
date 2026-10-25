"""Differential: developer_projects in Python vs Rust (host/crates/host/src/developer_projects.rs).

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge HOME=<scratch>/home \\
        <app python3.12> -B tests/rust_port/developer_projects_diff.py [--paths N] [--trees N]

1. `_excluded(relative, directory)` and the alias key `NFC(relative).casefold()` on fuzzed
   relative paths: Unicode (NFD/NFC pairs, ß, İ, final sigma, astral), case, hidden, secret,
   cache and binary names, separators, `:`/`\\`/NUL, and lengths around the 240 code point
   bound. (The development Mac's APFS is case- and normalization-insensitive, so colliding names
   cannot exist on disk; the key itself is what decides `path_alias`.)
2. Real trees imported by both: random names, sizes at and over the limits (MAX_* lowered for
   the run), invalid UTF-8, binary assets, secrets, hidden and cache directories, symlinks and
   hard links. The receipt (or the error reason) and every copied byte must be identical.
"""
import argparse
import collections
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
import bridge  # noqa: E402
import developer_projects as projects  # noqa: E402
import unicodedata  # noqa: E402

PIECES = ['app', 'App', 'APP', 'café', 'café', 'Straße', 'STRASSE', 'İstanbul', 'ΣΊΣΥΦΟΣ', 'σίσυφος', '\U0001f600',
          '한국', '한', '.hidden', '.env', '.env.local', 'node_modules', 'Node_Modules', 'target', 'build',
          '__pycache__', 'dist', 'DIST', 'Cache', 'coverage', 'secrets', 'credentials.json', 'id_rsa', 'cert.key',
          'x.pem', 'photo.png', 'photo.PNG', 'font.Woff2', 'data.sqlite', 'a.tar.gz', 'foo.', '..x', 'a:b', 'a\\b',
          'x' * 120, 'é' * 100, 'file.js', 'README.md', 'ﬁle', 'Ⅻ', 'K', 'K']
SUFFIX = ['', '.js', '.PNG', '.css', '.gz', '.Key', '.json']


def fuzz_path(rng):
    pieces = [rng.choice(PIECES) + rng.choice(SUFFIX) for _ in range(rng.randrange(1, 4))]
    path = '/'.join(pieces)
    roll = rng.random()
    if roll < 0.05:
        path = '/' + path
    elif roll < 0.1:
        path = path + '/'
    elif roll < 0.13:
        path = path.replace('/', '//', 1)
    elif roll < 0.16:
        path = path + '\0'
    elif roll < 0.2:
        path = 'a' * rng.choice([238, 239, 240, 241]) + rng.choice(['', 'é'])
    return path


def rust(name, params, state=None):
    return bridge.shared().call('developer_projects.' + name, params, state or {})


def compare_paths(rng, count, report):
    cases = diffs = 0
    for _ in range(count):
        relative = fuzz_path(rng)
        directory = rng.random() < 0.3
        cases += 2
        try:
            expected = ('ok', projects._excluded(relative, directory))
        except projects.ProjectImportError as error:
            expected = ('raise', str(error))
        value = rust('_excluded', {'relative': relative, 'directory': directory})
        got = ('raise', value['raise']['args'][0]) if 'raise' in value else ('ok', value['result'])
        if expected != got:
            diffs += 1
            report('_excluded', (relative, directory), expected, got)
        key = unicodedata.normalize('NFC', relative).casefold()
        if key != rust('_alias_key', {'relative': relative})['result']:
            diffs += 1
            report('alias', relative, key, None)
    return cases, diffs


LIMITS = {'MAX_FILES': 6, 'MAX_FILE_BYTES': 64, 'MAX_SOURCE_BYTES': 200, 'MAX_SCAN_ENTRIES': 40}


def build_tree(rng, root):
    root.mkdir()
    names = ['a.js', 'B.js', 'café.js', 'z\U0001f600.css', 'src', 'src/x.js', 'src/deep/y.ts', '.env', 'node_modules/p.js',
             'logo.png', 'cache/c.js', 'secrets/k', 'README.md', 'tests/t.js', 'Dist/d.js', 'notes.txt', 'k.key']
    for name in rng.sample(names, rng.randrange(0, len(names))):
        path = root / name
        if name in ('src',):
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        size = rng.choice([0, 1, 10, 30, 63, 64]) if rng.random() < 0.97 else rng.choice([65, 100])
        payload = bytes(rng.choice(b'abc\n') for _ in range(size))
        if rng.random() < 0.08:
            payload = b'\xff' + payload
        if rng.random() < 0.05:
            payload = 'é'.encode() * (size // 2)
        if path.exists() and path.is_dir():
            continue
        path.write_bytes(payload)
    roll = rng.random()
    if roll < 0.04:
        (root / 'link.js').symlink_to(root / 'a.js' if (root / 'a.js').exists() else root)
    elif roll < 0.08 and (root / 'a.js').exists():
        os.link(root / 'a.js', root / 'hard.js')
    elif roll < 0.1:
        os.mkfifo(root / 'pipe')


def tree_bytes(root):
    if not root.exists():
        return None
    return sorted((str(p.relative_to(root)), p.read_bytes() if p.is_file() else None) for p in root.rglob('*'))


def compare_trees(rng, count, report, base):
    cases = diffs = 0
    kinds = collections.Counter()
    saved = {name: getattr(projects, name) for name in LIMITS}
    for name, value in LIMITS.items():
        setattr(projects, name, value)
    try:
        for index in range(count):
            work = base / f'case-{index}'
            work.mkdir()
            source = work / 'selected'
            build_tree(rng, source)
            outcome = []
            for label in ('py', 'rs'):
                destination = work / f'copy-{label}'
                if label == 'py':
                    try:
                        result = ('ok', projects.import_project(source, destination))
                    except projects.ProjectImportError as error:
                        result = ('raise', str(error))
                else:
                    value = rust('import_project', {'selected_root': {'path': str(source)},
                                                    'destination': {'path': str(destination)}, 'cancel_event': None},
                                 LIMITS)
                    result = ('raise', value['raise']['args'][0]) if 'raise' in value else ('ok', value['result'])
                outcome.append((result, tree_bytes(destination)))
            staging = [p.name for p in work.iterdir() if p.name.startswith('.earendel-import-')]
            cases += 1
            kinds[outcome[0][0][1] if outcome[0][0][0] == 'raise' else 'imported'] += 1
            if outcome[0] != outcome[1] or staging:
                diffs += 1
                report('import', sorted(str(p.relative_to(source)) for p in source.rglob('*')), outcome[0], (outcome[1], staging))
            shutil.rmtree(work)
    finally:
        for name, value in saved.items():
            setattr(projects, name, value)
    print('tree outcomes:', dict(kinds.most_common()))
    return cases, diffs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--paths', type=int, default=30000)
    parser.add_argument('--trees', type=int, default=400)
    parser.add_argument('--seed', type=int, default=1)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    shown = [0]

    def report(kind, case, expected, got):
        if shown[0] < 10:
            shown[0] += 1
            print('DIFF', kind, repr(case)[:300], '\n  python:', repr(expected)[:500], '\n  rust:  ', repr(got)[:500])

    base = Path(tempfile.mkdtemp(prefix='earendel-projects-diff-')).resolve()
    try:
        paths = compare_paths(rng, args.paths, report)
        trees = compare_trees(rng, args.trees, report, base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print(f'paths: {paths[0]} cases, {paths[1]} differences')
    print(f'trees: {trees[0]} imports, {trees[1]} differences ({sys.version.split()[0]})')
    return 1 if paths[1] or trees[1] else 0


if __name__ == '__main__':
    sys.exit(main())
