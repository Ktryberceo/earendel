"""Set tests/port-map.tsv statuses from combined runs (run_all.py) and the Rust test list.

    python3 tests/rust_port/port_map_update.py --results <run 3.15>/results.tsv --results <run 3.12>/results.tsv \\
        --rust-tests <file with `cargo test --release --workspace -- --list` output> [--dry-run]

Status of each test, first rule that holds:
- `plugin`: it touches an Open WebUI plug-in module (PLUGINS; D5, D7), which stays Python.
- `shim`: it passes unchanged with every port active in every combined run given, and made at
  least one Rust request while it ran (results.tsv `rust_calls` > 0). rust_proof names the runs.
- `rust_test`: a Rust test proves it instead: an explicit row in jobs/mapping.tsv, or a Rust test
  of the same name (the Python method name, with or without its `test_` prefix) that `cargo test`
  lists. rust_proof is the Rust test path.
- `python_only`: everything else (tooling that stays Python, task_loop until its port lands, and
  tests that pass with the ports but never reach Rust code).
Rows marked `scenario` by hand are kept.
"""
import argparse
import collections
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import classify  # noqa: E402

PLUGINS = {'context_budget', 'write_file_tool', 'see_image_filter'}


def read_results(path):
    rows = {}
    with open(path, encoding='utf-8') as handle:
        for row in csv.DictReader(handle, delimiter='\t', quoting=csv.QUOTE_NONE):
            test = row['test'].removeprefix('tests.')
            rows[test] = row
    return rows


def rust_tests(path):
    """{name: [full path, ...]} from `cargo test -- --list` lines `path::name: test`."""
    names = collections.defaultdict(list)
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if not line.endswith(': test'):
            continue
        full = line[:-len(': test')]
        names[full.rsplit('::', 1)[-1]].append(full)
    return names


def explicit_rust_tests():
    found = {}
    with open(HERE / 'jobs' / 'mapping.tsv', encoding='utf-8') as handle:
        for row in csv.DictReader(handle, delimiter='\t'):
            found[row['python_test']] = row['rust_test']
    return found


def decide(row, runs, labels, by_name, explicit):
    modules = set(filter(None, row['modules'].split(',')))
    tid = row['python_test']
    if row['status'] == 'scenario':
        return 'scenario', row['rust_proof']
    if modules & PLUGINS:
        return 'plugin', 'D5/D7: Open WebUI plug-in stays Python'
    results = [run.get(tid) for run in runs]
    if all(r is not None and r['rust'] == 'pass' and int(r['rust_calls'] or 0) > 0 for r in results):
        return 'shim', 'run_all.py, all ports (' + ', '.join(labels) + ')'
    if tid in explicit:
        return 'rust_test', explicit[tid]
    method = tid.rsplit('.', 1)[-1]
    for name in (method, method.removeprefix('test_')):
        if by_name.get(name):
            return 'rust_test', ' '.join(sorted(by_name[name]))
    return 'python_only', ''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--results', action='append', required=True)
    parser.add_argument('--label', action='append', help='name of each --results run (default: its folder)')
    parser.add_argument('--rust-tests', required=True)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    runs = [read_results(p) for p in args.results]
    labels = args.label or [Path(p).parent.name for p in args.results]
    by_name, explicit = rust_tests(args.rust_tests), explicit_rust_tests()
    rows = classify.read_map()
    counts = collections.Counter()
    for row in rows.values():
        row['status'], row['rust_proof'] = decide(row, runs, labels, by_name, explicit)
        counts[row['status']] += 1
    print('by status: ' + ', '.join(f'{k}={v}' for k, v in sorted(counts.items())))
    if not args.dry_run:
        classify.write_map(list(rows.values()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
