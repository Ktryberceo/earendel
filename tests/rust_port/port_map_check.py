"""Check tests/port-map.tsv against the tests that exist (cheap, static; meant for scripts/check.sh).

Fails (exit 1) when
  - a test id that exists is missing from the map (regenerate: python3 tests/rust_port/classify.py),
  - a row names a test that no longer exists, or a test id appears twice,
  - a status is not one of python_only / shim / rust_test / scenario / plugin, or rust_test/scenario has an
    empty rust_proof,
  - a module whose spec in tests/rust_port/specs/<module>.py sets `'complete': True` (fully ported)
    has a test touching it (column `modules`) whose status is still python_only.
Prints a summary per module: tests touching it and the count by status.

Usage: python3 tests/rust_port/port_map_check.py [--map PATH]   (--map lets a scratch copy be checked)
"""
import importlib.util
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import classify  # noqa: E402


def load_specs():
    specs = {}
    for path in sorted((HERE / 'specs').glob('*.py')):
        spec = importlib.util.spec_from_file_location(f'port_check_spec_{path.stem}', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        specs[path.stem] = mod.SPEC
    return specs


def main(argv):
    map_path = classify.MAP
    if '--map' in argv:
        map_path = Path(argv[argv.index('--map') + 1])
    errors = []
    existing = classify.all_test_ids()
    lines = map_path.read_text(encoding='utf-8').splitlines()
    if not lines or lines[0].split('\t') != classify.HEADER:
        errors.append(f'{map_path}: header must be {classify.HEADER}')
    rows, seen = {}, set()
    for n, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        cols = line.split('\t')
        cols += [''] * (len(classify.HEADER) - len(cols))
        row = dict(zip(classify.HEADER, cols))
        tid = row['python_test']
        if tid in seen:
            errors.append(f'line {n}: duplicate row {tid}')
        seen.add(tid)
        rows[tid] = row
        if row['status'] not in classify.STATUSES:
            errors.append(f'line {n}: {tid}: status {row["status"]!r} not in {classify.STATUSES}')
        elif row['status'] in ('rust_test', 'scenario') and not row['rust_proof']:
            errors.append(f'line {n}: {tid}: status {row["status"]} needs rust_proof')
    missing = sorted(set(existing) - set(rows))
    stale = sorted(set(rows) - set(existing))
    for tid in missing:
        errors.append(f'missing from map: {tid}')
    for tid in stale:
        errors.append(f'row for a test that no longer exists: {tid}')

    per_module = defaultdict(lambda: defaultdict(int))
    for row in rows.values():
        for m in filter(None, row['modules'].split(',')):
            per_module[m][row['status']] += 1
            per_module[m]['tests'] += 1
    for module, spec in load_specs().items():
        if spec.get('complete'):
            open_tests = [t for t, r in rows.items()
                          if module in r['modules'].split(',') and r['status'] == 'python_only']
            for tid in open_tests:
                errors.append(f'module {module} is fully ported but {tid} is still python_only')

    print(f'port map: {len(rows)} rows, {len(existing)} tests')
    print(f'{"module":34} {"tests":>5} ' + ' '.join(f'{s:>11}' for s in classify.STATUSES))
    for module in sorted(per_module):
        c = per_module[module]
        print(f'{module:34} {c["tests"]:5} ' + ' '.join(f'{c[s]:11}' for s in classify.STATUSES))
    total = defaultdict(int)
    for r in rows.values():
        total[r['status']] += 1
    print('by status: ' + ', '.join(f'{s}={total[s]}' for s in classify.STATUSES))
    if errors:
        print(f'FAIL: {len(errors)} problem(s)', file=sys.stderr)
        for e in errors[:50]:
            print('  ' + e, file=sys.stderr)
        return 1
    print('OK')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
