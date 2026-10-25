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


_SHARED = None


def shared():
    global _SHARED
    if _SHARED is None:
        _SHARED = Bridge()
    return _SHARED
