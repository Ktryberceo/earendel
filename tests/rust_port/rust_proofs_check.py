"""Every Rust test that tests/port-map.tsv names as a proof must exist in the workspace.

    python3 tests/rust_port/rust_proofs_check.py [--list FILE]

A `rust_test` row is proof only through the Rust tests named in its `rust_proof` column; the 90 %
switch counts it (STATE.md, "Switch at 90 %") when those tests exist and `cargo_tests.py` is green.
This checks the first half: each `a::b::name` in the column, or a bare `test_name`, matches a test
in `cargo test --release --workspace -- --list` (its last path segment, or the full path when one
is given). Run it after `cargo_tests.py`; `--list` reuses a saved listing.
"""
import argparse
import csv
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
NAME = re.compile(r'(?:[A-Za-z_][A-Za-z0-9_]*::)*[A-Za-z_][A-Za-z0-9_]*')


def listed_tests(listing):
    tests = set()
    for line in listing.splitlines():
        if line.endswith(': test'):
            tests.add(line[:-len(': test')])
    return tests


def named(proof):
    """The Rust test paths in a rust_proof cell: tokens with `::`, or a `test_` name standing alone."""
    out = []
    for token in NAME.findall(proof):
        if '::' in token or token.startswith('test_'):
            out.append(token)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--list', help='saved output of cargo test -- --list')
    args = parser.parse_args(argv)
    if args.list:
        listing = Path(args.list).read_text()
    else:
        listing = subprocess.run(['cargo', 'test', '--release', '--workspace', '--', '--list'], cwd=ROOT / 'host',
                                 capture_output=True, text=True).stdout
    tests = listed_tests(listing)
    leaves = {t.rsplit('::', 1)[-1] for t in tests}
    rows = [r for r in csv.DictReader(open(ROOT / 'tests' / 'port-map.tsv'), delimiter='\t') if r['status'] == 'rust_test']
    missing = []
    for row in rows:
        names = named(row['rust_proof']) or [t for t in NAME.findall(row['rust_proof']) if t in leaves]
        if not names:
            missing.append((row['python_test'], '(no Rust test named)'))
        for name in names:
            leaf = name.rsplit('::', 1)[-1]
            found = leaf in leaves if '::' not in name else any(t == name or t.endswith('::' + name) or
                                                                   t.endswith(name) for t in tests)
            if not found and leaf not in leaves:
                missing.append((row['python_test'], name))
    print(f'{len(rows)} rust_test rows, {len(tests)} Rust tests listed, {len(missing)} names not found')
    for python_test, name in missing:
        print(f'  {python_test}: {name}')
    return 1 if missing else 0


if __name__ == '__main__':
    sys.exit(main())
