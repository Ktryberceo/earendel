"""Client for host/target/*/earendel-core-bridge: call Rust core functions from Python tests.

One long-lived child process; one JSON request per line. Test tooling only (rust-migration).
"""
import json
import os
from pathlib import Path
import subprocess
import threading

ROOT = Path(__file__).resolve().parents[2]
HOST = ROOT / 'host'


class RustError(Exception):
    pass


def binary():
    override = os.environ.get('EARENDEL_CORE_BRIDGE')
    if override:
        return Path(override)
    for profile in ('release', 'debug'):
        path = HOST / 'target' / profile / 'earendel-core-bridge'
        if path.exists():
            return path
    raise FileNotFoundError('build the bridge first: cargo build --release -p earendel-core-bridge (in host/)')


class Bridge:
    def __init__(self, path=None):
        self._proc = subprocess.Popen([str(path or binary())], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, encoding='utf-8', bufsize=1)
        self._lock = threading.Lock()

    def call(self, name, params=None, state=None):
        line = json.dumps({'fn': name, 'params': params or {}, 'state': state or {}}, ensure_ascii=False)
        with self._lock:
            self._proc.stdin.write(line + '\n')
            self._proc.stdin.flush()
            reply = self._proc.stdout.readline()
        if not reply:
            raise RustError(f'bridge exited during {name}')
        reply = json.loads(reply)
        if 'error' in reply:
            raise RustError(f'{name}: {reply["error"]}')
        return reply['ok']

    def close(self):
        self._proc.stdin.close()
        self._proc.wait(timeout=10)


_LOCAL = threading.local()


def shared():
    """One bridge process per thread: async proxies run in worker threads."""
    if not hasattr(_LOCAL, 'bridge'):
        _LOCAL.bridge = Bridge()
    return _LOCAL.bridge


def assign_in_place(old, new):
    """Make `old` equal to `new` keeping the identity of every nested dict and list both share."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in [k for k in old if k not in new]:
            del old[key]
        for key, value in new.items():
            if key in old and isinstance(old[key], (dict, list)) and type(old[key]) is type(value):
                assign_in_place(old[key], value)
            else:
                old[key] = value
        # Python dict order follows new's order for keys new added; existing keys keep theirs.
        return old
    if isinstance(old, list) and isinstance(new, list):
        old[:] = new
        return old
    return new
