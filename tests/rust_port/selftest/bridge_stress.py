"""Stress the concurrent bridge: threads making fast and nested callbacks at the same time.

A reply that arrives before its waiter is registered used to be dropped and hang the call
(2026-10-25). Exit 1 if any call fails or the run exceeds its deadline.
"""
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge  # noqa: E402

THREADS, CALLS, DEADLINE_S = 8, 400, 120


class Fast:
    label = 'fast'

    def add(self, a, b):
        return a + b

    def nested(self, a):
        # A callback that itself calls Rust: a second request while the first waits.
        return bridge.shared().call('rpc.selftest', {'obj': self, 'method': 'add', 'args': [a, 1], 'attr': 'label'})


def worker(errors, index):
    fast = Fast()
    for n in range(CALLS):
        method = 'nested' if n % 3 == 0 else 'add'
        args = [n] if method == 'nested' else [n, index]
        try:
            reply = bridge.shared().call('rpc.selftest', {'obj': fast, 'method': method, 'args': args, 'attr': 'label'})
            expected = {'called': {'ok': {'called': {'ok': n + 1}, 'attr': {'ok': 'fast'}}}, 'attr': {'ok': 'fast'}} \
                if method == 'nested' else {'called': {'ok': n + index}, 'attr': {'ok': 'fast'}}
            if reply != expected:
                errors.append((index, n, reply))
        except Exception as error:  # noqa: BLE001
            errors.append((index, n, repr(error)))


def main():
    errors = []
    started = time.monotonic()
    threads = [threading.Thread(target=worker, args=(errors, i), daemon=True) for i in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=max(0.1, DEADLINE_S - (time.monotonic() - started)))
    hung = sum(t.is_alive() for t in threads)
    print(f'threads {THREADS} x calls {CALLS}: errors {len(errors)}, hung threads {hung}, '
          f'{time.monotonic() - started:.1f} s')
    for item in errors[:5]:
        print('  ', item)
    return 1 if errors or hung else 0


if __name__ == '__main__':
    sys.exit(main())
