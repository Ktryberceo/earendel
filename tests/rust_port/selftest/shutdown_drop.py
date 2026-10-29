"""A Rust object proxy still alive at interpreter exit must not hang the exit.

Under CPython 3.12 the combined run (run_all.py) finished test_developer_live_view and then hung
for good: `LiveView.__del__` (runtime_glue.py) called the bridge during finalization, when the
bridge's reader thread no longer runs, and waited for a reply forever (2026-10-25). Each case
below runs a child interpreter that keeps one proxy in a module global and exits; exit 1 if a
child does not end within its deadline.

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge <python> -B tests/rust_port/selftest/shutdown_drop.py
"""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
DEADLINE_S = 60
CASES = {
    'runtime LiveView': '''
import runtime_glue
runtime_glue.install()
import developer_runtime
KEPT = developer_runtime.LiveView(None, {})
''',
}


def main():
    failed = 0
    for name, body in CASES.items():
        prelude = (f'import sys; sys.path[:0] = [{str(HERE)!r}, {str(HERE / "runtime")!r}, {str(HERE / "jobs")!r}, '
                   f'{str(ROOT / "scripts")!r}]\n')
        try:
            subprocess.run([sys.executable, '-B', '-c', prelude + body], timeout=DEADLINE_S, check=True,
                           cwd=ROOT / 'tests', capture_output=True)
            print(f'ok    {name}')
        except subprocess.TimeoutExpired:
            print(f'FAIL  {name}: the interpreter did not exit within {DEADLINE_S} s')
            failed = 1
        except subprocess.CalledProcessError as error:
            print(f'FAIL  {name}: exit {error.returncode}: {error.stderr.decode()[-500:]}')
            failed = 1
    return failed


if __name__ == '__main__':
    sys.exit(main())
