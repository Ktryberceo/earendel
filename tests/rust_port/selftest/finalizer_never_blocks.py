"""No proxy finalizer may wait for the bridge.

`__del__` runs wherever the garbage collector happens to run: on the test's event loop thread,
or in the bridge's reader thread. Under CPython 3.12 the combined run (run_all.py) deadlocked in
test_developer_agents: a job proxy's `__del__` ran on the loop thread and waited for `obj.drop`
while a Rust call in a worker thread waited for a callback on that same loop (2026-10-25).
Finalizers hand their calls to `bridge.drop_later` instead.

This check replaces the bridge by one whose calls block, calls each proxy class's `__del__` on a
stand-in object, and fails when one does not return within a second. No Rust process is started.

    <python> -B tests/rust_port/selftest/finalizer_never_blocks.py
"""
from pathlib import Path
import sys
import threading
import time

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE / 'jobs'), str(HERE / 'runtime'), str(HERE / 'sessions'), str(ROOT / 'scripts')]
import bridge  # noqa: E402

RELEASE = threading.Event()


class BlockingBridge:
    calls = 0

    def call(self, name, params=None, state=None):
        BlockingBridge.calls += 1
        RELEASE.wait(30)
        return None


def stand_in(cls, **fields):
    obj = object.__new__(cls)
    obj.__dict__.update(fields)
    return obj


def main():
    import agents_proxy
    import objects
    import developer_tools
    import proxy as jobs
    import runtime_glue
    import sessions_proxy
    bridge._SHARED = BlockingBridge()
    rust_class = objects.rust_class('developer_tools.ToolLoopJob', original=developer_tools.ToolLoopJob, methods={})
    cases = {
        'jobs JobProxy': stand_in(jobs.JobProxy, _rust_id=1),
        'runtime LiveView': stand_in(runtime_glue.LiveView, _rust_id=2),
        'objects.rust_class': stand_in(rust_class, _rust_id=3),
        'sessions ProjectSessions': stand_in(sessions_proxy.RustProjectSessions, _rust_id=4),
        'agents ModelProxy': stand_in(agents_proxy.RustModelProxy, _rust_id=5),
    }
    failed = 0
    for name, obj in cases.items():
        started = time.monotonic()
        type(obj).__del__(obj)
        took = time.monotonic() - started
        if took > 1:
            print(f'FAIL  {name}: __del__ waited {took:.1f} s for the bridge')
            failed = 1
        else:
            print(f'ok    {name}')
        obj.__dict__.clear()  # its real __del__ must not run again at collection
    RELEASE.set()
    # The queued drops did reach the (blocking) bridge, so Rust objects are still released.
    deadline = time.monotonic() + 10
    while BlockingBridge.calls < len(cases) and time.monotonic() < deadline:
        time.sleep(0.05)
    if BlockingBridge.calls < len(cases):
        print(f'FAIL  only {BlockingBridge.calls} of {len(cases)} drops reached the bridge')
        failed = 1
    return failed


if __name__ == '__main__':
    sys.exit(main())
