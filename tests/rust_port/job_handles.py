"""Bridge glue for the job ports (S3): Python objects Rust calls back, and their exceptions.

`Guard(obj)` wraps a callable or object handed to Rust as a handle. When it raises, the original
exception object is kept here under an id and Rust receives a stand-in whose class name lists the
original's classes, most derived first (`OutputLimit|ValueError|Exception|BaseException|#7`), so
the Rust code can apply Python's `except` clauses (earendel_job::developer_review_v2::PyFail).
When Rust lets it propagate, `result` re-raises that very object. Arguments Rust sends back are
unwrapped (`Opaque`) and decoded (bytes) before the call; objects a call returns that JSON cannot
carry are guarded too.

`Opaque(value)`: a value Rust must hand back as the same object (the tests compare schemas with
`is`). Nothing here decides anything: it only carries objects and exceptions across the bridge.
"""
import ast
import asyncio
import builtins
import importlib.util
import inspect
import itertools
from pathlib import Path
import re
import sys

import bridge

_spec = importlib.util.spec_from_file_location('rust_port_transport_jobs', Path(__file__).parent / 'specs' / 'developer_context.py')
transport = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transport)

PY, RAISE = transport.PY, transport.RAISE
RAISED = {}
_IDS = itertools.count(1)
_JSON = (str, int, float, bool, type(None), list, tuple, dict)


class Opaque:
    __slots__ = ('value',)

    def __init__(self, value):
        self.value = value


def _plain(value):
    if isinstance(value, Opaque):
        return value.value
    return transport.decode(value)


def _marked(error):
    if isinstance(error, (KeyboardInterrupt, SystemExit)):
        return error
    ident = next(_IDS)
    RAISED[ident] = error
    names = [cls.__name__ for cls in type(error).__mro__ if cls is not object]
    stand_in = type('|'.join(names) + f'|#{ident}', (Exception,), {})
    return stand_in(str(error))


def _wrap(value):
    return value if isinstance(value, _JSON) else Guard(value)


async def _awaited(awaitable):
    try:
        value = await awaitable
    except BaseException as error:  # noqa: BLE001 - every exception crosses as data
        raise _marked(error) from None
    return _wrap(value)


class Guard:
    def __init__(self, target):
        object.__setattr__(self, '_target', target)

    def __call__(self, *args, **kwargs):
        args = [_plain(a) for a in args]
        kwargs = {k: _plain(v) for k, v in kwargs.items()}
        try:
            value = self._target(*args, **kwargs)
        except BaseException as error:  # noqa: BLE001
            raise _marked(error) from None
        if inspect.isawaitable(value):
            return _awaited(value)
        return _wrap(value)

    def __getattr__(self, name):
        value = getattr(self._target, name)
        return Guard(value) if callable(value) else value


def guard(value):
    return None if value is None else Guard(value)


def _sets(value):
    if isinstance(value, list):
        return [_sets(v) for v in value]
    if isinstance(value, dict):
        if value.get(PY) == 'set':
            return set(value['items'])
        return {k: _sets(v) for k, v in value.items()}
    return value


def result(value):
    """A Rust reply: the value, or the exception it raises."""
    if isinstance(value, dict) and RAISE in value:
        kind, message = value[RAISE], value.get('msg', '')
        if kind == 'callback':
            raise RAISED.pop(value['id'])
        if kind == 'OutputLimit':
            import developer_review_v2
            raise developer_review_v2.OutputLimit(message)
        if kind in ('JSONDecodeError', 'UnicodeDecodeError', 'UnicodeEncodeError'):
            raise ValueError(message)
        if kind == 'KeyError':
            # Rust sends str(KeyError(key)), which is repr(key).
            parts = re.fullmatch(r'slice\((-?\d+|None), (-?\d+|None), (-?\d+|None)\)', message)
            try:
                key = (slice(*(None if p == 'None' else int(p) for p in parts.groups())) if parts
                       else ast.literal_eval(message))
            except (ValueError, SyntaxError):
                key = message
            raise KeyError(key)
        cls = getattr(builtins, kind, None)
        if isinstance(cls, type) and issubclass(cls, BaseException):
            raise cls(message)
        raise RuntimeError(f'{kind}: {message}')
    return transport.decode(_sets(value))


def seq(value):
    """Sets as sorted lists (iteration is all these functions do with them), then tagged."""
    def walk(v):
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, tuple):
            return tuple(walk(x) for x in v)
        if isinstance(v, (set, frozenset)):
            return sorted(walk(x) for x in v)
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v
    return transport.encode(walk(value))


def count(name):
    calls = getattr(sys.modules.get('__main__'), 'CALLS', None)
    if calls is not None:
        calls[name] += 1


def call_sync(name, params):
    count(name)
    # The shared bridge serves nested calls from callback threads concurrently.
    return result(bridge.shared().call(name, params))


async def call_async(name, params):
    count(name)
    loop = asyncio.get_running_loop()

    def in_thread():
        bridge.use_loop(loop)
        return bridge.shared().call(name, params)

    return result(await asyncio.to_thread(in_thread))


def rust_check(value, schema):
    """`_check(value, schema)` in Rust (the validator `validator_for` returns)."""
    return call_sync('developer_review_v2._check', {'value': transport.encode(value), 'schema': transport.encode(schema)})
