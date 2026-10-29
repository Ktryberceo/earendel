"""Run the unchanged Python test modules that build a real Workspace, with
`developer_workspace.Workspace` replaced by `RustWorkspace` (the Rust crate earendel-sandbox).

Each module runs twice in fresh processes: once with the Python Workspace (the baseline) and once
with the Rust one. A test counts against the port when it passes on Python and not on Rust.

    EARENDEL_SANDBOX_HELPER=<target>/release/earendel-sandbox-helper \\
        python3 tests/rust_port/sandbox/run_tests.py [--python <interpreter>] [module ...]

`--python` picks the interpreter of both runs (default: this one); run it under Homebrew 3.15 and
under the app's 3.12.14 (D6: with -B, PYTHONDONTWRITEBYTECODE=1 and HOME=<scratch>/home).
Output: per module, tests passed on Python and on Rust, and every test that differs, with its
first error line. `--json FILE` writes all outcomes.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TESTS = ROOT / 'tests'


def modules_building_workspaces():
    found = []
    for path in sorted(TESTS.glob('test_*.py')):
        if 'Workspace(' in path.read_text(encoding='utf-8'):
            found.append(path.stem)
    return found


class Recorder(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.outcomes = {}

    def _put(self, test, outcome, detail=''):
        self.outcomes[test.id()] = {'outcome': outcome, 'detail': detail}

    def addSuccess(self, test):
        super().addSuccess(test)
        if test.id() not in self.outcomes:
            self._put(test, 'pass')

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._put(test, 'fail', self._exc_info_to_string(err, test)[-1500:])

    def addError(self, test, err):
        super().addError(test, err)
        self._put(test, 'error', self._exc_info_to_string(err, test)[-1500:])

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._put(test, 'skip', str(reason))

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._put(test, 'pass')

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._put(test, 'fail', 'unexpected success')

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            kind = 'fail' if issubclass(err[0], test.failureException) else 'error'
            self._put(test, kind, (str(subtest) + '\n' + self._exc_info_to_string(err, test))[-1500:])


def worker(impl, module, out):
    os.chdir(TESTS)
    sys.path.insert(0, str(TESTS))
    sys.path.insert(0, str(ROOT / 'scripts'))
    import developer_workspace
    if impl == 'rust':
        sys.path.insert(0, str(HERE))
        from rust_workspace import RustWorkspace
        developer_workspace.Workspace = RustWorkspace
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(module)
    except Exception:  # noqa: BLE001 - an import failure is a result
        Path(out).write_text(json.dumps({'import_error': traceback.format_exc()[-3000:]}))
        return
    with open(os.devnull, 'w') as sink:
        runner = unittest.TextTestRunner(stream=sink, resultclass=Recorder, verbosity=0)
        result = runner.run(suite)
    Path(out).write_text(json.dumps({'outcomes': result.outcomes}))


def run_module(python, impl, module, scratch, timeout):
    out = scratch / f'{module}.{impl}.json'
    env = dict(os.environ, EARENDEL_AGENT_OFF='1', PYTHONDONTWRITEBYTECODE='1')
    started = time.monotonic()
    try:
        subprocess.run([python, '-B', str(Path(__file__).resolve()), '--worker', impl, module, '--out', str(out)],
                       env=env, timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {'timeout': True}, time.monotonic() - started
    try:
        return json.loads(out.read_text()), time.monotonic() - started
    except (OSError, ValueError):
        return {'crashed': True}, time.monotonic() - started


def first_line(detail):
    lines = [line for line in detail.strip().splitlines() if line.strip()]
    return lines[-1][:200] if lines else ''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('modules', nargs='*')
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--worker')
    parser.add_argument('--out')
    parser.add_argument('--json')
    parser.add_argument('--only', choices=('python', 'rust'))
    parser.add_argument('--baseline', help='reuse the Python outcomes of an earlier --json report')
    parser.add_argument('--timeout', type=float, default=1800)
    parser.add_argument('--scratch', default=os.environ.get('TMPDIR', '/tmp'))
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.modules[0], args.out)
        return 0
    scratch = Path(args.scratch) / ('rust-workspace-runs-' + str(os.getpid()))
    scratch.mkdir(parents=True, exist_ok=True)
    modules = args.modules or modules_building_workspaces()
    report, regressions = {}, 0
    baseline = json.loads(Path(args.baseline).read_text()) if args.baseline else {}
    for module in modules:
        row = {}
        if module in baseline and 'python' in baseline[module]:
            row['python'] = baseline[module]['python']
        for impl in ('python', 'rust'):
            if (args.only and impl != args.only) or impl in row:
                continue
            row[impl], seconds = run_module(args.python, impl, module, scratch, args.timeout)
            row[impl + '_seconds'] = round(seconds, 1)
        report[module] = row
        counts = {}
        for impl in ('python', 'rust'):
            outcomes = row.get(impl, {}).get('outcomes')
            if outcomes is None:
                counts[impl] = 'ERROR ' + ', '.join(k for k in row.get(impl, {}))
                continue
            counts[impl] = '%d/%d pass (%d skip)' % (
                sum(o['outcome'] == 'pass' for o in outcomes.values()), len(outcomes),
                sum(o['outcome'] == 'skip' for o in outcomes.values()))
        print(f"{module}: python {counts.get('python', '-')}, rust {counts.get('rust', '-')}", flush=True)
        py, rs = row.get('python', {}).get('outcomes', {}), row.get('rust', {}).get('outcomes', {})
        for test, outcome in sorted(py.items()):
            if outcome['outcome'] == 'pass' and rs.get(test, {}).get('outcome') != 'pass':
                regressions += 1
                detail = rs.get(test, {})
                print(f"  DIFF {test}: rust {detail.get('outcome', 'missing')}: {first_line(detail.get('detail', ''))}", flush=True)
        if 'import_error' in row.get('rust', {}):
            print('  rust import error: ' + first_line(row['rust']['import_error']))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1))
    print(f'tests passing on Python but not on Rust: {regressions}')
    return 1 if regressions else 0


if __name__ == '__main__':
    sys.exit(main())
