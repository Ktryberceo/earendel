"""Set tests/port-map.tsv statuses from combined runs (run_all.py) and the Rust test list.

    python3 tests/rust_port/port_map_update.py --results <run 3.15>/results.tsv --results <run 3.12>/results.tsv \\
        --rust-tests <file with `cargo test --release --workspace -- --list` output> [--dry-run]

Status of each test, first rule that holds:
- `plugin`: it touches an Open WebUI plug-in module (PLUGINS; D5, D7), which stays Python.
- `shim`: it passes unchanged with every port active in every combined run given, and made at
  least one Rust request while it ran (results.tsv `rust_calls` > 0). rust_proof names the runs.
  A test listed in known_gaps.tsv may fail in the run it names, for the environmental cause given
  there (checked separately); rust_proof then names only the runs it passed in.
- `rust_test`: a Rust test proves it instead: an explicit row in jobs/mapping.tsv, or a Rust test
  of the same name (the Python method name, with or without its `test_` prefix, or with a module
  prefix such as `jobs_test_...`) that `cargo test` lists. rust_proof is the Rust test path.
- `python_only`: everything else (tooling that stays Python, task_loop until its port lands, and
  tests that pass with the ports but never reach Rust code).
Rows marked `scenario` by hand are kept.

Tests listed in task_loop/mapping.tsv are decided by their task_loop proof first: the Python
task module never runs in Rust inside a test process, so a pass with the ports proves only the
other modules. `rust` → `rust_test`; `differential` → `scenario` (task_loop/http_diff.py, the
black-box run of the unchanged Python module against `earendel-host`); `partial-differential`
and `unproven` → `python_only`, with the reason in rust_proof.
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


TASK_LOOP_DIFF = 'task_loop/http_diff.py: 84 scenarios, 0 differences (3.12.14)'


def task_loop_proofs():
    found = {}
    with open(HERE / 'task_loop' / 'mapping.tsv', encoding='utf-8') as handle:
        for row in csv.DictReader(handle, delimiter='\t'):
            if row['python_test'].count('.') == 2:  # not the "(other tests)" summary rows
                found[row['python_test']] = (row['proof'], row['detail'])
    return found


def known_gaps():
    with open(HERE / 'known_gaps.tsv', encoding='utf-8') as handle:
        return {(row['python_test'], row['run']) for row in csv.DictReader(handle, delimiter='\t')}


def decide(row, runs, labels, by_name, explicit, gaps=frozenset(), task_loop=None):
    modules = set(filter(None, row['modules'].split(',')))
    tid = row['python_test']
    if task_loop and tid in task_loop:
        proof, detail = task_loop[tid]
        if proof == 'rust':
            return 'rust_test', detail
        if proof == 'differential':
            return 'scenario', f'{TASK_LOOP_DIFF}; {detail}'
        return 'python_only', f'task_loop {proof}: {detail}'
    if row['status'] == 'scenario' and not row['rust_proof'].startswith('task_loop/'):
        return 'scenario', row['rust_proof']
    if modules & PLUGINS:
        return 'plugin', 'D5/D7: Open WebUI plug-in stays Python'
    passed = [label for run, label in zip(runs, labels)
              if run.get(tid) is not None and run[tid]['rust'] == 'pass' and int(run[tid]['rust_calls'] or 0) > 0]
    excused = [label for label in labels if label not in passed and (tid, label) in gaps]
    if passed and len(passed) + len(excused) == len(labels):
        gap = f'; {", ".join(excused)}: known_gaps.tsv' if excused else ''
        return 'shim', 'run_all.py, all ports (' + ', '.join(passed) + gap + ')'
    if tid in explicit:
        return 'rust_test', explicit[tid]
    method = tid.rsplit('.', 1)[-1]
    for name in (method, method.removeprefix('test_')):
        if by_name.get(name):
            return 'rust_test', ' '.join(sorted(by_name[name]))
    # Rust tests named after their Python module too: `jobs_test_x`, `sessions_test_x`.
    prefixed = sorted(full for name, paths in by_name.items() if name.endswith('_' + method) for full in paths)
    if prefixed:
        return 'rust_test', ' '.join(prefixed)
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
    by_name, explicit, gaps = rust_tests(args.rust_tests), explicit_rust_tests(), known_gaps()
    task_loop = task_loop_proofs()
    rows = classify.read_map()
    counts = collections.Counter()
    for row in rows.values():
        row['status'], row['rust_proof'] = decide(row, runs, labels, by_name, explicit, gaps, task_loop)
        counts[row['status']] += 1
    print('by status: ' + ', '.join(f'{k}={v}' for k, v in sorted(counts.items())))
    if not args.dry_run:
        classify.write_map(list(rows.values()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
