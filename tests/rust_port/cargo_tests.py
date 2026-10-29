"""`cargo test --release --workspace` for scripts/check.sh, with explained retries.

    python3 tests/rust_port/cargo_tests.py [--log FILE]

Runs the whole workspace in parallel, as before. A test that fails there is run again alone (its
own test binary, `--exact`, one thread, from its package directory) and must pass: some tests
spawn sandboxed processes or hold real sockets and miss their bounds when the full parallel run
shares the Mac with a GPU bench (load 400-600, 2026-10-25: host
test_a_stalled_answer_is_shown…, d10_m2_sandboxed_api_cannot_bind…,
test_allocation_failure_cleanup…; data test_stop_during_sql_execution…). Nothing is skipped or
relaxed: a test that also fails alone fails the step, and every retried test is printed, so a
test that starts needing retries is visible in every check.sh output.

A hang fails the step instead of blocking it: the whole run has EARENDEL_CARGO_TESTS_TIMEOUT seconds
(default 2700), each alone-retry 600. On a timeout the step prints the test binary that was running
and the tests libtest reported as "running for over 60 seconds" (2026-10-26: a regression test that
waited on a lock blocked check.sh for 90 minutes without a word).
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import types

HOST = Path(__file__).resolve().parents[2] / 'host'
RUNNING = re.compile(r'^\s*Running (?:unittests )?(\S+) \((.+)\)$')
FAILED = re.compile(r'^test (\S+) \.\.\. FAILED$')
RESULT = re.compile(r'^test result: \w+\. (\d+) passed; (\d+) failed')
SLOW = re.compile(r'^test (\S+) has been running for over \d+ seconds$')


def targets():
    """{binary stem: package directory} from cargo metadata (`earendel_host`, `fsops`, ...)."""
    meta = json.loads(subprocess.run(['cargo', 'metadata', '--format-version', '1', '--no-deps'], cwd=HOST,
                                     capture_output=True, text=True, check=True).stdout)
    found = {}
    for package in meta['packages']:
        for target in package['targets']:
            found[target['name'].replace('-', '_')] = str(Path(package['manifest_path']).parent)
    return found


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--log')
    args = parser.parse_args()
    # One stream: cargo's "Running <binary>" lines go to stderr, test results to stdout.
    limit = int(os.environ.get('EARENDEL_CARGO_TESTS_TIMEOUT', '2700'))
    process = subprocess.Popen(['cargo', 'test', '--release', '--workspace', '--no-fail-fast'], cwd=HOST,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    lines = []
    reader = threading.Thread(target=lambda: lines.extend(process.stdout), daemon=True)
    reader.start()
    try:
        process.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        reader.join(5)
        output = ''.join(lines)
        if args.log:
            Path(args.log).write_text(output)
        current = [m.group(2) for m in map(RUNNING.match, output.splitlines()) if m]
        slow = sorted({m.group(1) for m in map(SLOW.match, output.splitlines()) if m})
        print(f'cargo test did not finish in {limit} s (EARENDEL_CARGO_TESTS_TIMEOUT); killed.')
        print(f'last test binary: {current[-1] if current else "none started"}')
        print('tests running for over 60 seconds: ' + (', '.join(slow) or 'none reported'))
        return 1
    reader.join()
    output = ''.join(lines)
    run = process
    if args.log:
        Path(args.log).write_text(output)
    failures, binary = [], None
    passed = failed = 0
    for line in output.splitlines():
        if m := RUNNING.match(line):
            binary = m.group(2)
        elif m := FAILED.match(line):
            failures.append((binary, m.group(1)))
        elif m := RESULT.match(line):
            passed, failed = passed + int(m.group(1)), failed + int(m.group(2))
    if run.returncode != 0 and not failures:
        print(output[-3000:])
        print('cargo test failed without a failing test (build error?)')
        return 1
    packages = targets() if failures else {}
    still = []
    for binary, name in failures:
        if binary is None:
            print(f'FAILED, no test binary found for {name}')
            still.append(name)
            continue
        stem = Path(binary).name.rsplit('-', 1)[0]
        directory = packages.get(stem, str(HOST))
        path = binary if os.path.isabs(binary) else str(HOST / binary)
        try:
            alone = subprocess.run([path, '--exact', name, '--test-threads=1'], cwd=directory, timeout=600,
                                   env=dict(os.environ, CARGO_MANIFEST_DIR=directory), capture_output=True, text=True)
            ok = alone.returncode == 0 and ' 1 passed' in alone.stdout
        except subprocess.TimeoutExpired as hung:
            alone = types.SimpleNamespace(stdout=(hung.stdout or b'').decode(errors='replace') + '\n(timed out after 600 s)',
                                          stderr=(hung.stderr or b'').decode(errors='replace'))
            ok = False
        print(f"{'RETRIED, passed alone' if ok else 'FAILED alone too'}: {stem} {name}")
        if not ok:
            still.append(name)
            print((alone.stdout + alone.stderr)[-1500:])
    print(f'Ran {passed + failed} tests: {passed} passed in parallel, {len(failures)} retried alone, '
          f'{len(still)} failed alone')
    return 1 if still else 0


if __name__ == '__main__':
    sys.exit(main())
