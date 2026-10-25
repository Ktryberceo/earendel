"""Client for host/target/*/earendel-core-bridge: call Rust core functions from Python tests.

One long-lived child process; one JSON request per line. Test tooling only (rust-migration).
"""
import asyncio
import inspect
import json
import os
from pathlib import Path
import subprocess
import threading

ROOT = Path(__file__).resolve().parents[2]
HOST = ROOT / 'host'


class RustError(Exception):
    pass


_JSON = (str, int, float, bool, type(None))
_LOOPS = threading.local()


_CANCEL = threading.local()


def use_cancel(event):
    """The threading.Event a cancelled caller sets; Rust code polls it (async proxies)."""
    _CANCEL.event = event


def cancel_event():
    return getattr(_CANCEL, 'event', None)


def use_loop(loop):
    """Coroutines returned by callbacks in this thread run on `loop` (the test's event loop)."""
    _LOOPS.loop = loop


def _handles_out(value, handles):
    """JSON values pass as they are; any other object becomes {"__handle__": n}."""
    if isinstance(value, _JSON):
        return value
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        return {k: _handles_out(v, handles) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_handles_out(v, handles) for v in value]
    handle = id(value)
    handles[handle] = value
    return {'__handle__': handle}


def _handles_in(value, handles):
    if isinstance(value, dict):
        if set(value) == {'__handle__'} and value['__handle__'] in handles:
            return handles[value['__handle__']]
        return {k: _handles_in(v, handles) for k, v in value.items()}
    if isinstance(value, list):
        return [_handles_in(v, handles) for v in value]
    return value


def _await(result):
    if not inspect.isawaitable(result):
        return result
    loop = getattr(_LOOPS, 'loop', None)
    if loop is not None and loop.is_running():
        return asyncio.run_coroutine_threadsafe(_as_coroutine(result), loop).result()
    return asyncio.run(_as_coroutine(result))


async def _as_coroutine(awaitable):
    return await awaitable


def _run_callback(request, handles):
    try:
        target = handles[request['handle']]
        args = _handles_in(request.get('args') or [], handles)
        kwargs = _handles_in(request.get('kwargs') or {}, handles)
        op, name = request['op'], request.get('name', '')
        if op == 'call':
            result = _await(getattr(target, name)(*args, **kwargs))
        elif op == 'invoke':
            result = _await(target(*args, **kwargs))
        elif op == 'getattr':
            result = getattr(target, name)
        elif op == 'hasattr':
            result = hasattr(target, name)
        elif op == 'setattr':
            setattr(target, name, args[0])
            result = None
        else:
            raise ValueError(f'unknown callback op {op}')
        return {'result': _handles_out(result, handles)}
    except BaseException as error:  # noqa: BLE001 - every exception goes back to Rust as data
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        return {'raise': [type(error).__name__, str(error)]}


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
        """One call. Python objects JSON cannot carry travel as handles: while the call runs,
        Rust may ask for their methods and attributes (earendel_core::rpc); coroutines are
        awaited on the event loop registered for this thread with `use_loop`."""
        handles = {}
        line = json.dumps({'fn': name, 'params': _handles_out(params or {}, handles), 'state': state or {}},
                          ensure_ascii=False)
        with self._lock:
            self._proc.stdin.write(line + '\n')
            self._proc.stdin.flush()
            while True:
                reply = self._proc.stdout.readline()
                if not reply:
                    raise RustError(f'bridge exited during {name}')
                reply = json.loads(reply)
                if 'callback' not in reply:
                    break
                answer = _run_callback(reply['callback'], handles)
                self._proc.stdin.write(json.dumps(answer, ensure_ascii=False) + '\n')
                self._proc.stdin.flush()
        if 'error' in reply:
            raise RustError(f'{name}: {reply["error"]}')
        return _handles_in(reply['ok'], handles)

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
