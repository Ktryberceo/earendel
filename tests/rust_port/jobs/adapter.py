"""The Python side of the Rust developer job's host objects (host/crates/job/src/jobs_bridge.rs).

Rust reaches every Python collaborator of a job (workspace, generator, reviewer, chat, notifier,
observers, the cancel Event) through one Adapter, passed as a handle with each call:

    adapter.call(target, method, args, kwargs, opts) -> {'ok': value} | {'error': {...}}

Arguments arrive tagged (codec below) and are decoded; results are encoded. A coroutine is
awaited on the test's loop (bridge.use_loop) inside the job's context: `asyncio.timeout_at`
when Rust set a deadline, `developer_jobs._STREAM_PROGRESS` set to the Rust job's
stream_progress and `developer_tools.LIVE` to its live sink, as the Python job sets them around
a generation. When the caller of the Rust method is cancelled (bridge.cancel_event()), the
awaited task is cancelled, so the CancelledError reaches the Python coroutine as it would.

An exception becomes data: its classes (most derived first), str(), an id under which the object
waits in RAISED (re-raised unchanged when Rust lets it propagate) and the attributes the job code
reads (metrics, plan_error, __cause__.metrics, response_value). Nothing here decides anything.
"""
import asyncio
import concurrent.futures
import inspect
import itertools
import math
import sys
import threading
import time

import bridge

PY, RAISE = '\0py', '\0raise'
RAISED = {}
_IDS = itertools.count(1)
_ATTRS = ('metrics', 'plan_error', 'response_value')


class Codec:
    """Python values <-> tagged JSON. Objects JSON cannot carry become references kept here, so
    the same object comes back when Rust hands the reference back."""

    def __init__(self):
        self.refs = {}

    def ref(self, value):
        self.refs[id(value)] = value
        return {PY: 'object', 'type': type(value).__name__, 'repr': _short_repr(value), 'ref': id(value)}

    def encode(self, value):
        if value is None or isinstance(value, (bool, int)) and type(value) in (bool, int):
            return value
        if type(value) is float:
            return value if math.isfinite(value) else {PY: 'float', 'repr': repr(value)}
        if type(value) is str:
            try:
                value.encode('utf-8')
                return value
            except UnicodeError:
                return {PY: 'str', 'units': [ord(c) for c in value]}
        if isinstance(value, list):
            return [self.encode(item) for item in value]
        if type(value) is tuple:
            return {PY: 'tuple', 'items': [self.encode(item) for item in value]}
        if isinstance(value, dict):
            plain = all(type(key) is str and self.encode(key) is key and key not in (PY, RAISE) for key in value)
            if plain:
                return {key: self.encode(item) for key, item in value.items()}
            return {PY: 'dict', 'items': [[self.encode(key), self.encode(item)] for key, item in value.items()]}
        if type(value) in (bytes, bytearray):
            return {PY: type(value).__name__, 'hex': bytes(value).hex()}
        if type(value) in (set, frozenset):
            try:
                items = sorted(value)
            except TypeError:
                items = list(value)
            return {PY: 'set', 'items': [self.encode(item) for item in items]}
        return self.ref(value)

    def decode(self, value):
        if isinstance(value, list):
            return [self.decode(item) for item in value]
        if not isinstance(value, dict):
            return value
        kind = value.get(PY)
        if kind is None:
            return {key: self.decode(item) for key, item in value.items()}
        if kind == 'str':
            return ''.join(map(chr, value['units']))
        if kind == 'float':
            return float(value['repr'])
        if kind == 'tuple':
            return tuple(self.decode(item) for item in value['items'])
        if kind == 'dict':
            return {self.decode(key): self.decode(item) for key, item in value['items']}
        if kind == 'bytes':
            return bytes.fromhex(value['hex'])
        if kind == 'bytearray':
            return bytearray.fromhex(value['hex'])
        if kind == 'set':
            return {self.decode(item) for item in value['items']}
        if kind == 'object' and 'ref' in value and value['ref'] in self.refs:
            return self.refs[value['ref']]
        raise TypeError(f'the bridge cannot rebuild a {value.get("type")} object')


def _short_repr(value):
    try:
        return repr(value)[:200]
    except Exception:  # noqa: BLE001 - a repr is only a label
        return type(value).__name__


def error_data(codec, error):
    """An exception as data for Rust; the object waits in RAISED."""
    ident = next(_IDS)
    RAISED[ident] = error
    attrs = {}
    for name in _ATTRS:
        if hasattr(error, name):
            attrs[name] = codec.encode(getattr(error, name))
    cause = error.__cause__
    if cause is not None and hasattr(cause, 'metrics'):
        attrs['cause_metrics'] = codec.encode(cause.metrics)
    kinds = [cls.__name__ for cls in type(error).__mro__ if cls is not object]
    try:
        message = str(error)
    except Exception:  # noqa: BLE001
        message = ''
    return {'kinds': kinds, 'message': codec.encode(message), 'id': ident, 'attrs': attrs}


class Adapter:
    def __init__(self, codec, stream=None, live=None, late=None):
        self.codec = codec
        self.late = late          # callable(name) -> the job's collaborator now (targets '@name')
        self.stream = stream      # callable(value) -> forwards to the Rust job's stream_progress
        self.live = live          # callable() -> the job's live sink (or None)

    # -- calls -----------------------------------------------------------------------------

    def call(self, target, method, args, kwargs, opts):
        codec = self.codec
        try:
            target = self.resolve(target)
            function = target if method is None else getattr(target, method)
            value = function(*codec.decode(args or []), **codec.decode(kwargs or {}))
        except BaseException as error:  # noqa: BLE001 - every exception crosses as data
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            return {'error': error_data(codec, error)}
        if (opts or {}).get('await'):
            if not inspect.isawaitable(value):
                error = TypeError(f"object {type(value).__name__} can't be used in 'await' expression")
                return {'error': error_data(codec, error)}
            kind, value = self._await(value, opts)
            if kind == 'raise':
                return {'error': error_data(codec, value)}
        elif inspect.isawaitable(value):
            # A plain call that returned a coroutine (never awaited by the Python job either).
            if inspect.iscoroutine(value):
                value.close()
        if (opts or {}).get('keep'):
            return {'ok': {'value': codec.encode(value), 'ref': codec.ref(value)}}
        return {'ok': codec.encode(value)}

    def resolve(self, target):
        if isinstance(target, str) and target.startswith('@') and self.late is not None:
            return self.late(target[1:])
        return self.codec.decode(target)

    def identity(self, target):
        return {'ok': id(self.resolve(target))}

    def _await(self, awaitable, opts):
        loop = getattr(bridge._LOOPS, 'loop', None)
        cancel = bridge.cancel_event()
        holder = {}
        coroutine = self._run(awaitable, opts, holder)
        if loop is None or not loop.is_running():
            return asyncio.run(coroutine)
        future = asyncio.run_coroutine_threadsafe(coroutine, loop)
        cancelled = False
        while True:
            done, _ = concurrent.futures.wait([future], timeout=0.05)
            if done:
                return future.result()
            if not cancelled and cancel is not None and cancel.is_set():
                cancelled = True
                loop.call_soon_threadsafe(lambda: holder['task'].cancel() if 'task' in holder else None)

    async def _run(self, awaitable, opts, holder):
        import developer_jobs
        import developer_tools
        holder['task'] = asyncio.current_task()
        tokens = []
        try:
            if opts.get('stream') and self.stream is not None:
                tokens.append((developer_jobs._STREAM_PROGRESS, developer_jobs._STREAM_PROGRESS.set(self.stream)))
            if opts.get('live') and self.live is not None and self.live() is not None:
                tokens.append((developer_tools.LIVE, developer_tools.LIVE.set(self.live())))
            deadline = opts.get('deadline')
            if deadline is not None:
                async with asyncio.timeout_at(self.codec.decode(deadline)):
                    value = await awaitable
            else:
                value = await awaitable
            return 'ok', value
        except BaseException as error:  # noqa: BLE001 - every exception crosses as data
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            return 'raise', error
        finally:
            for var, token in reversed(tokens):
                var.reset(token)

    # -- attributes ------------------------------------------------------------------------

    def has(self, target, name, mode):
        target = self.codec.decode(target)
        if mode == 'callable':
            return {'ok': callable(getattr(target, name, None))}
        if mode == 'hasattr':
            return {'ok': hasattr(target, name)}
        return {'ok': getattr(target, name, None) is not None}

    def root(self, target):
        target = self.codec.decode(target)
        try:
            root = getattr(target, 'root', None)
        except BaseException as error:  # noqa: BLE001
            return {'error': error_data(self.codec, error)}
        return {'ok': None if root is None else str(root)}

    def attr(self, target, name):
        try:
            return {'ok': self.codec.encode(getattr(self.codec.decode(target), name))}
        except BaseException as error:  # noqa: BLE001
            return {'error': error_data(self.codec, error)}

    def lock(self, target):
        try:
            self.codec.decode(target)._lock.acquire()
        except BaseException as error:  # noqa: BLE001
            return {'error': error_data(self.codec, error)}
        return {'ok': None}

    def unlock(self, target):
        try:
            self.codec.decode(target)._lock.release()
        except BaseException as error:  # noqa: BLE001
            return {'error': error_data(self.codec, error)}
        return {'ok': None}

    def data_inspect(self, target, data_id):
        try:
            value = self.codec.decode(target).data_store().inspect(self.codec.decode(data_id))
        except BaseException as error:  # noqa: BLE001
            return {'error': error_data(self.codec, error)}
        return {'ok': self.codec.encode(value)}

    def cancel_set(self, event):
        loop = getattr(bridge._LOOPS, 'loop', None)
        if loop is None or not loop.is_running() or _in_loop_thread(loop):
            event.set()
            return {'ok': None}
        done = threading.Event()

        def setter():
            event.set()
            done.set()
        loop.call_soon_threadsafe(setter)
        # The job sets its event before it raises; wait so the caller sees it set.
        done.wait(5)
        return {'ok': None}

    def error_attrs(self, ident):
        error = RAISED.get(ident)
        if error is None:
            return {}
        return error_data(self.codec, error)['attrs']


def _in_loop_thread(loop):
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


def raise_from(codec, value):
    """Raise the exception a Rust reply carries (the very object for one raised in Python)."""
    kind, message = value[RAISE], codec.decode(value.get('msg', ''))
    ident = value.get('id')
    if ident is not None and ident in RAISED:
        raise RAISED.pop(ident)
    kinds = value.get('kinds') or [kind]
    error = _build(kind, kinds, message)
    for key, item in (value.get('attrs') or {}).items():
        if key == 'cause_metrics':
            continue
        try:
            setattr(error, key, codec.decode(item))
        except AttributeError:
            pass
    raise error


class RustTimeoutError(TimeoutError):
    """A TimeoutError raised by Rust; a subclass keeps its attributes when asyncio converts
    exceptions crossing a thread (as specs/ollama_tools.py does)."""


RustTimeoutError.__name__ = RustTimeoutError.__qualname__ = 'TimeoutError'


def _build(kind, kinds, message):
    import builtins
    if kind == 'CancelledError':
        return asyncio.CancelledError(message) if message else asyncio.CancelledError()
    if kind == 'TimeoutError':
        return RustTimeoutError(message) if message else RustTimeoutError()
    if kind == 'DataError':
        from developer_data import DataError
        return DataError(message)
    if kind == 'WorkspaceError':
        from developer_workspace import WorkspaceError
        return WorkspaceError(message)
    if kind == 'OutputLimit':
        from developer_review_v2 import OutputLimit
        return OutputLimit(message)
    if kind == 'KeyError':
        return KeyError(message.strip("'") if message.startswith("'") else message)
    cls = getattr(builtins, kind, None)
    if isinstance(cls, type) and issubclass(cls, BaseException):
        try:
            return cls(message)
        except TypeError:
            pass
    for name in kinds:
        cls = getattr(builtins, name, None)
        if isinstance(cls, type) and issubclass(cls, BaseException):
            try:
                return cls(message)
            except TypeError:
                continue
    return RuntimeError(f'{kind}: {message}')


def result(codec, value):
    if isinstance(value, dict) and RAISE in value:
        raise_from(codec, value)
    return codec.decode(value)


def monotonic():
    return time.monotonic()


def module(name):
    return sys.modules[name]
