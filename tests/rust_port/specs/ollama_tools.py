"""Bridge spec for developer_tools' model transport: chat_turn and thinking_supported in Rust
(host/crates/job/src/ollama.rs, prefix `ollama`). Shared helpers for specs/ollama_jobs.py.

Arguments travel as JSON; values JSON cannot carry are refused (the shim's rule) except tagged
scalars (NaN) the Rust side understands. Callables travel as handles (`handles: True`): the live
view (LIVE.get()) as it is, the progress observer (_STREAM_PROGRESS.get()) wrapped so that its
exception object comes back to Rust and is raised again unchanged, and, when the shim provides
one, a cancellation probe (`bridge.cancel_event()`, set when the awaiting task is cancelled).
Rust answers {"result": …} or {"raise": {kind, args, metrics?, object?, attrs?}}; `raise_from`
rebuilds the exception Python would raise, with `metrics` attached where Python attaches them.

Tests that replace `asyncio.open_connection` with an in-memory transport (test_rea_generation_options)
get a relay: a local TCP server on the test's loop that Rust connects to; it reads the whole
request, hands it to the patched `open_connection` in one write (as Python writes it), pumps the
reply back, and closes the in-memory writer when Rust closes its socket. The result converter
waits for that close, so `writer.closed` holds when the call returns, as in Python.
"""
import asyncio
import http.client
import importlib.util
from pathlib import Path
import sys
import threading

_spec = importlib.util.spec_from_file_location('rust_port_ollama_codec', Path(__file__).with_name('developer_context.py'))
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge  # noqa: E402


class Opaque:
    """A Python object that only travels through Rust (an exception, a validated plan)."""
    __slots__ = ('value',)

    def __init__(self, value):
        self.value = value


def flags(error):
    """An exception for Rust: the object, and which of the transport's except clauses catch it."""
    return {'raised': Opaque(error), 'value_error': isinstance(error, ValueError),
            'timeout': isinstance(error, TimeoutError),
            'incomplete': isinstance(error, (asyncio.IncompleteReadError, asyncio.LimitOverrunError))}


def guard(function):
    """The progress observer, returning its exception instead of raising it across the bridge."""
    def call(*args):
        try:
            function(*[codec.decode(arg) for arg in args])
        except Exception as error:  # noqa: BLE001 - handed back to Rust, raised there again
            return flags(error)
        return None
    return call


def json_params(params, request, scalars=()):
    """Encode arguments; request values must be JSON (as the shim requires), scalars may be tagged."""
    for name in request:
        value = codec.encode(params[name])
        if codec._tagged(value):
            raise TypeError(f'ollama: argument {name} is not JSON')
        params[name] = value
    for name in scalars:
        params[name] = codec.encode(params[name])


def callbacks(params, observer, live=None):
    if live is not None:
        params['_live'] = live
    if observer:
        params['_observer'] = guard(observer)
    event = getattr(bridge, 'cancel_event', lambda: None)()
    if event is not None:
        params['_cancelled'] = event.is_set


_REAL_OPEN = asyncio.open_connection
_RELAY = threading.local()


class Relay:
    """TCP on one side for Rust, the patched asyncio.open_connection on the other."""

    def __init__(self, loop, connect, port, limit):
        self.loop, self.connect, self.port, self.limit = loop, connect, port, limit
        self.active, self.idle = 0, asyncio.Event()
        self.idle.set()

    async def start(self):
        self.server = await asyncio.start_server(self.handle, '127.0.0.1', 0)
        return self.server.sockets[0].getsockname()[1]

    async def handle(self, client_reader, client_writer):
        self.active += 1
        self.idle.clear()
        writer = None
        try:
            head = await client_reader.readuntil(b'\r\n\r\n')
            size = int(next(line.split(b':', 1)[1] for line in head.split(b'\r\n')
                            if line.lower().startswith(b'content-length:')))
            body = await client_reader.readexactly(size)
            reader, writer = await self.connect('127.0.0.1', self.port, limit=self.limit)
            writer.write(head + body)
            await writer.drain()

            async def pump():
                while data := await reader.read(65536):
                    client_writer.write(data)
                    await client_writer.drain()
                client_writer.close()

            pumping = asyncio.ensure_future(pump())
            watching = asyncio.ensure_future(client_reader.read())
            await asyncio.wait({pumping, watching}, return_when=asyncio.FIRST_COMPLETED)
            if not watching.done():
                await watching       # the reply ended: wait for Rust to close its side
            pumping.cancel()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if writer is not None:
                writer.close()
                await writer.wait_closed()
            client_writer.close()
            self.active -= 1
            if not self.active:
                self.idle.set()

    async def finish(self):
        await asyncio.wait_for(self.idle.wait(), 5)
        self.server.close()


def relay(params, limit):
    """Route Rust through a relay when the test replaced asyncio.open_connection."""
    _RELAY.current = None
    loop = getattr(bridge._LOOPS, 'loop', None)
    if asyncio.open_connection is _REAL_OPEN or loop is None:
        return
    current = Relay(loop, asyncio.open_connection, params['port'], limit)
    params['port'] = asyncio.run_coroutine_threadsafe(current.start(), loop).result(5)
    _RELAY.current = current


def relay_done():
    current = getattr(_RELAY, 'current', None)
    _RELAY.current = None
    if current is not None:
        asyncio.run_coroutine_threadsafe(current.finish(), current.loop).result(10)


class RustTimeoutError(TimeoutError):
    """`TimeoutError` as raised by the Rust call. asyncio replaces an exception of exactly the
    builtin class (concurrent.futures.TimeoutError) by a new one when it crosses the shim's worker
    thread, which would drop `metrics`; a subclass of the same name crosses unchanged."""


RustTimeoutError.__name__ = RustTimeoutError.__qualname__ = 'TimeoutError'

_ERRORS = {'ValueError': ValueError, 'TimeoutError': RustTimeoutError, 'KeyError': KeyError, 'TypeError': TypeError,
           'RecursionError': RecursionError, 'RuntimeError': RuntimeError}


def raise_from(spec):
    relay_done()
    kind, args = spec['kind'], spec.get('args', [])
    if kind == 'object':
        error = spec['object']
        error = error.value if isinstance(error, Opaque) else RuntimeError(error)
    elif kind == 'UnicodeEncodeError':
        error = UnicodeEncodeError('utf-8', codec.decode(spec['text']), spec['start'], spec['end'],
                                   'surrogates not allowed')
    elif kind == 'OSError':
        error = OSError(*args)
    elif kind == 'CancelledError':
        error = asyncio.CancelledError()
    elif kind.startswith('http.client.'):
        cls = getattr(http.client, kind.rsplit('.', 1)[1])
        error = cls(b'\0' * args[0], args[1]) if cls is http.client.IncompleteRead else cls(*args)
    else:
        error = _ERRORS[kind](*args)
    for key, value in spec.get('attrs', {}).items():
        setattr(error, key, codec.decode(value))
    if 'metrics' in spec:
        error.metrics = codec.decode(spec['metrics'])
    raise error


def _chat_hook(module, params):
    json_params(params, ('model', 'messages', 'tools', 'format_schema', 'think', 'num_predict', 'num_ctx'),
                ('timeout', 'model_sampling', 'think_budget'))
    callbacks(params, module._STREAM_PROGRESS.get(), module.LIVE.get())
    relay(params, 2 * module.MAX_PLAN_BYTES)


def _chat_result(value):
    relay_done()
    if 'raise' in value:
        raise_from(value['raise'])
    reply, metrics = codec.decode(value['result'])
    return reply, metrics


def _thinks_hook(module, params):
    json_params(params, ('model',))


def _thinks_result(value, args):
    if 'raise' in value:
        raise_from(value['raise'])
    result = value['result']
    if result['cache']:
        sys.modules['developer_tools']._THINKS[args['model']] = result['value']
    return result['value']


SPEC = {
    'module': 'developer_tools',
    'rust': 'ollama',
    'functions': ['chat_turn', 'thinking_supported'],
    'state': ['ACTOR_NUM_CTX', 'KEEP_ALIVE', 'STREAM_LIMIT_BYTES', 'MAX_PLAN_BYTES', '_THINKS'],
    'handles': True,
    'hooks': {'chat_turn': _chat_hook, 'thinking_supported': _thinks_hook},
    'results': {'chat_turn': _chat_result, 'thinking_supported': _thinks_result},
    'tests': ['test_developer_tools'],
}
