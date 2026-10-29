"""Python side of developer_runtime in Rust (host/crates/host/src/developer_runtime/bridge_impl.rs).

    import runtime_glue; replaced = runtime_glue.install()   # every function of developer_runtime -> Rust proxy

Each function of scripts/developer_runtime.py becomes a proxy with the original signature. A call
encodes its bound arguments (tests/rust_port/jobs/adapter.py's codec plus pathlib paths; turn
dicts as references, so Rust reads and writes the very dict the task loop and the test hold) and
sends them with a `Call`: the adapter Rust uses for every operation of its `Env`.

The asyncio rules Rust cannot see are kept by making each coroutine proxy a trampoline: while
Rust runs in a worker thread, the proxy's own task serves Rust's requests. A plain operation runs
synchronously on the loop thread (the loop stays blocked while Rust computes, exactly as a
coroutine's synchronous code blocks it, so nothing else runs before the coroutine's first real
await); an awaited operation is awaited by the proxy's task itself, inside the module's own
`asyncio.timeout` when Rust gives a scope (a test that patches `runtime.asyncio.timeout` is
honoured; an expiry is reported as such and Rust turns it into TimeoutError at its own scope).
So the task's cancellation reaches Rust at the await it interrupts, once, `task.cancelling()` and
`asyncio.current_task()` are the coroutine's own, and `except CancelledError` cleanup in Rust then
awaits normally. A plain function's proxy runs every operation in the calling thread.

Module globals (`patch.object(runtime, 'upload', ...)`) are read at call time (`__globals__`): a
replaced name is called by Rust where Python would call it; a name still bound to its proxy runs
in Rust. Nothing here decides anything.
"""
import asyncio
import collections
import concurrent.futures
import inspect
import os
import queue
from pathlib import Path, PurePath
import sys
import threading

HERE = Path(__file__).resolve().parent
for _path in (HERE.parent, HERE.parent / 'jobs'):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
import bridge  # noqa: E402
import adapter as ad  # noqa: E402

PY = ad.PY
CALLS = collections.Counter()
# Differential runs: Rust's own Open WebUI client against this upstream (else loop.exchange).
RUST_HTTP = None

SYNC = ['project_request', 'is_rea', 'private_write', 'record_failure', 'desktop_copy', 'support_receipt',
        'review_receipt', 'project_continuation', 'job_receipt', 'migration_notice', 'ancestor_project',
        'publication_remaining', 'delivery_headline', 'incomplete_text', '_activity_identity', 'finish_owned',
        'review_model', 'developer_job_class', 'learn_after_job', 'yield_learning', 'live_line', 'with_steps',
        'step_blocks', 'delivery_text', 'shell_path']
ASYNC = ['pending_clarification', 'stop_owned', 'active_context', 'post_live', 'event', 'upload',
         'terminal_message', 'publish_incomplete_sources', 'release_activity', 'finish_lifecycle',
         'add_attachments', 'run_owned', 'dispatch', '_dispatch', '_admit']
FUNCTIONS = SYNC + ASYNC
TURN_PARAMS = {'turn', 'claimed', 'cell'}
NATIVE_CONSTANTS = {'SOURCE_FINALIZATION_SECONDS': 10}
GLOBALS = FUNCTIONS + ['LiveView', 'DeveloperJob', 'ADMISSION', 'SOURCE_FINALIZATION_SECONDS']
LIVE_ATTRS = ('reasoning', 'rows', 'dropped', 'thinking', 'turn_started', 'last_post', 'closed', 'posted')
PROXIES = {}
ORIGINALS = []
MODULE = None


class Codec(ad.Codec):
    def encode(self, value):
        if isinstance(value, PurePath):
            return {PY: 'path', 'value': os.fspath(value)}
        return super().encode(value)

    def decode(self, value):
        if isinstance(value, dict) and value.get(PY) == 'path':
            return Path(value['value'])
        return super().decode(value)

    def encode_refs(self, value):
        """Dicts (turns) as references, inside tuples and lists too."""
        if isinstance(value, dict):
            return self.ref(value)
        if type(value) is tuple:
            return {PY: 'tuple', 'items': [self.encode_refs(item) for item in value]}
        if isinstance(value, list):
            return [self.encode_refs(item) for item in value]
        return self.encode(value)


class Call:
    """One Rust call's view of the Python world (see the module docstring).

    A coroutine proxy is a trampoline: while Rust runs, the proxy's own task serves Rust's
    requests from `queue` (blocking the loop thread for plain operations, exactly as the Python
    coroutine's synchronous code would) and awaits each awaited operation itself, so the task's
    cancellation, `asyncio.timeout` and `current_task()` are the coroutine's own. A plain
    function's call (no queue) runs every operation in the calling thread.
    """

    def __init__(self, loop, current, trampoline):
        self.loop, self.current, self.codec = loop, current, Codec()
        self.queue = queue.SimpleQueue() if trampoline else None

    # -- running ---------------------------------------------------------------------------

    def on_loop(self, function):
        if self.queue is None:
            return function()
        future = concurrent.futures.Future()
        self.queue.put(('sync', function, future))
        return future.result()

    def run_await(self, make, timeout=None):
        """('ok', value) | ('raise', error) | ('expired', error)."""
        if self.queue is None:
            return 'raise', RuntimeError('developer_runtime bridge: an await outside a coroutine proxy')
        future = concurrent.futures.Future()
        self.queue.put(('await', (make, timeout), future))
        return future.result()

    # -- replies ---------------------------------------------------------------------------

    def enc(self, value, refs=False):
        return self.codec.encode_refs(value) if refs else self.codec.encode(value)

    def dec(self, value):
        return self.codec.decode(value)

    def error(self, error, expired=False):
        data = ad.error_data(self.codec, error)
        if expired:
            data['expired'] = True
        return {'error': data}

    def guarded(self, function, refs=False):
        try:
            return {'ok': self.enc(self.on_loop(function), refs)}
        except BaseException as error:  # noqa: BLE001
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            return self.error(error)

    def awaited(self, make, timeout=None, refs=False, keep=False, unpack=None):
        kind, value = self.run_await(make, timeout)
        if kind == 'raise':
            return self.error(value)
        if kind == 'expired':
            return self.error(value, expired=True)
        if unpack is not None:
            try:
                value = unpack(value)
            except BaseException as error:  # noqa: BLE001
                return self.error(error)
        if keep:
            return {'ok': {'value': self.enc(value), 'ref': self.codec.ref(value)}}
        return {'ok': self.enc(value, refs)}

    # -- operations Rust calls (earendel_core::rpc callbacks) -----------------------------------

    def call(self, target, method, args, kwargs, mode, timeout, refs, keep):
        target, args, kwargs = self.dec(target), self.dec(args or []), self.dec(kwargs or {})

        def function():
            return target if method is None else getattr(target, method)
        if mode == 'sync':
            return self.guarded(lambda: function()(*args, **kwargs), refs)
        if mode == 'thread':
            return self.awaited(lambda: asyncio.to_thread(function(), *args, **kwargs), timeout, refs=refs, keep=keep)
        return self.awaited(lambda: function()(*args, **kwargs), timeout, refs=refs, keep=keep)

    def get(self, obj, key, refs):
        obj, key = self.dec(obj), self.dec(key)
        return self.guarded(lambda: obj.get(key), refs)

    def item(self, obj, key, refs):
        obj = self.dec(obj)
        return self.guarded(lambda: obj[key], refs)

    def setitem(self, obj, key, value):
        obj, value = self.dec(obj), self.dec(value)
        return self.guarded(lambda: obj.__setitem__(key, value))

    def update(self, obj, fields):
        obj, fields = self.dec(obj), self.dec(fields)
        return self.guarded(lambda: obj.update(fields))

    def pop(self, obj, key):
        obj = self.dec(obj)
        return self.guarded(lambda: obj.pop(key, None))

    def values(self, obj):
        obj = self.dec(obj)
        return self.guarded(lambda: list(obj.values()), refs=True)

    def attr(self, obj, name, has_default, default, refs):
        obj, default = self.dec(obj), self.dec(default)
        if has_default:
            return self.guarded(lambda: getattr(obj, name, default), refs)
        return self.guarded(lambda: getattr(obj, name), refs)

    def setattr(self, obj, name, value):
        obj, value = self.dec(obj), self.dec(value)
        return self.guarded(lambda: setattr(obj, name, value))

    def hasattr(self, obj, name):
        obj = self.dec(obj)
        return self.guarded(lambda: hasattr(obj, name))

    def callable(self, obj):
        obj = self.dec(obj)
        return self.guarded(lambda: callable(obj))

    def str(self, obj):
        obj = self.dec(obj)
        return self.guarded(lambda: str(obj))

    def create_task(self, function, args, kwargs):
        function, args, kwargs = self.dec(function), self.dec(args), self.dec(kwargs)
        return self.guarded(lambda: asyncio.create_task(function(*args, **kwargs)))

    def closure(self, name, bound, is_async):
        bound = self.dec(bound)
        if is_async:
            async def function(*args):
                return await _rust_async(name, {**bound, 'args': list(args)}, {})
        else:
            def function(*args):
                return _rust_sync(name, {**bound, 'args': list(args)}, {})
        function.__name__ = name
        return {'ok': self.codec.ref(function)}

    def new_dict(self):
        return {'ok': self.codec.ref({})}

    def on_done(self, task, args):
        task, args = self.dec(task), self.dec(args)
        module = MODULE

        def finished(done):
            getattr(module, 'finish_owned')(*args, done)
        return self.guarded(lambda: task.add_done_callback(finished))

    def wait_task(self, task, timeout):
        task = self.dec(task)
        return self.awaited(lambda: asyncio.wait_for(asyncio.shield(task), timeout))

    def sleep(self, seconds):
        seconds = self.dec(seconds)
        return self.awaited(lambda: asyncio.sleep(seconds))

    def acquire(self, lock):
        lock = self.dec(lock)
        return self.awaited(lambda: type(lock).__aenter__(lock))

    def release(self, lock):
        lock = self.dec(lock)
        return self.awaited(lambda: type(lock).__aexit__(lock, None, None, None))

    def environ(self, key):
        return {'ok': os.environ.get(key)}

    def home(self):
        return self.guarded(lambda: str(Path.home()))

    def routes(self):
        import developer_intent
        return self.guarded(lambda: dict(developer_intent._ROUTES))

    def engine(self):
        return self.guarded(lambda: MODULE.developer_settings.engine())

    def heavy_model(self):
        return self.guarded(lambda: MODULE.heavy_model.MODEL)

    def heavy_inventory(self):
        return self.guarded(lambda: MODULE.heavy_model.inventory())

    def job_class(self, choice):
        def build():
            if choice['engine'] != 'tools':
                return MODULE.DeveloperJob
            from developer_tools import ToolLoopJob
            from developer_review_v2 import with_review_v2
            job_class = with_review_v2(ToolLoopJob, model=self.dec(choice['review_model']))
            job_class.brief_first = True   # spec first (M1.8)
            job_class.acceptance_first = True   # run the program before the review (2026-10-19)
            job_class.contract_first = True   # acceptance contract and independent checker (0.3.1)
            return job_class
        return self.guarded(build)

    def workspace(self, root):
        import developer_workspace
        return self.guarded(lambda: developer_workspace.Workspace(Path(root)))

    def _controller(self):
        import developer_sessions
        return self.on_loop(developer_sessions.sessions)

    def sessions_stop_project(self, root):
        try:
            controller = self._controller()
        except BaseException as error:  # noqa: BLE001
            return self.error(error)
        return self.awaited(lambda: asyncio.to_thread(controller.stop_project, Path(root)))

    def sessions_migration_binding(self, user, slug):
        import developer_sessions
        user, slug = self.dec(user), self.dec(slug)
        return self.guarded(lambda: developer_sessions.sessions().migration_binding(user, slug))

    def sessions_project(self, user, slug):
        user, slug = self.dec(user), self.dec(slug)
        try:
            controller = self._controller()
        except BaseException as error:  # noqa: BLE001
            return self.error(error)
        return self.awaited(lambda: asyncio.to_thread(controller._project, user, slug))

    def learning_after_job(self, args, brief):
        """developer_skill_learning.after_job(...): Python's module (or its Rust proxy when ported)."""
        import developer_skill_learning
        args, brief = self.dec(args), self.dec(brief)
        return self.guarded(lambda: developer_skill_learning.after_job(*args, brief=brief) and None)

    def learning_drain(self, lp):
        """learn_after_job's tail: the drain task in the module's own _LEARNING, under its ADMISSION."""
        lp = self.dec(lp)

        def start():
            import developer_skill_learning
            if lp is None or any(not task.done() for task in MODULE._LEARNING):
                return None

            def idle():
                return not MODULE.ADMISSION.locked() and not any(lp.turn_busy(t) for t in getattr(lp, 'ACTIVE', {}).values())
            task = asyncio.create_task(developer_skill_learning.drain(idle, lease=MODULE.ADMISSION))
            MODULE._LEARNING.add(task)
            task.add_done_callback(MODULE._LEARNING.discard)
            return None
        return self.guarded(start)

    def learning_yield(self):
        def cancel():
            running = [task for task in MODULE._LEARNING if not task.done()]
            for task in running:
                task.cancel()
            return len(running)
        return self.guarded(cancel)

    def rea_runner(self):
        import rea_job
        return self.guarded(lambda: rea_job.run_owned)

    def rea_mode(self):
        import rea_job
        return self.guarded(lambda: rea_job.AGGREGATE_EXPLANATION_MODE)

    def exchange(self, lp, method, path, headers, body, timeout, scope):
        lp, headers, body = self.dec(lp), self.dec(headers), self.dec(body)
        kwargs = {} if timeout is None else {'timeout': timeout}

        def unpack(value):
            status, _, payload = value
            return [status, payload]
        return self.awaited(lambda: lp.exchange(method, path, headers, body, **kwargs), scope, unpack=unpack)

    def rust_exchange(self, request, scope):
        """Rust's own Open WebUI client (differential runs), awaited like loop.exchange."""
        def run():
            value = bridge.shared().call('developer_runtime._http', request)
            if isinstance(value, dict) and ad.RAISE in value:
                ad.raise_from(self.codec, value)
            return value
        return self.awaited(lambda: asyncio.to_thread(run), scope, unpack=lambda pair: [pair[0], self.dec(pair[1])])


# ---------------------------------------------------------------------------------------------
# Proxies

def _snapshot(call):
    out = {}
    for name in GLOBALS:
        value = getattr(MODULE, name, None)
        if name in NATIVE_CONSTANTS:
            native = type(value) is int and value == NATIVE_CONSTANTS[name]
        else:
            native = name in PROXIES and value is PROXIES[name]
        out[name] = {'native': native, 'value': call.codec.encode(value)}
    return out


def _params(call, arguments):
    params = {}
    for name, value in arguments.items():
        params[name] = call.codec.encode_refs(value) if name in TURN_PARAMS else call.codec.encode(value)
    params['__adapter__'] = call
    params['__globals__'] = _snapshot(call)
    params['__current__'] = call.codec.encode(call.current)
    if RUST_HTTP:
        params['__rust_http__'] = RUST_HTTP
    return params


def _finish(call, value, arguments):
    if isinstance(value, dict) and ad.RAISE in value:
        ad.raise_from(call.codec, value)
    if isinstance(value, dict) and value.get(PY) == 'same':
        return arguments['body']
    return call.codec.decode(value)


def _context():
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None, None
    return loop, asyncio.current_task()


async def _await_op(make, timeout):
    try:
        awaitable = make()
        if timeout is None:
            return 'ok', await awaitable
        scope = MODULE.asyncio.timeout(timeout)
        try:
            async with scope:
                value = await awaitable
        except TimeoutError as error:
            if getattr(scope, 'expired', lambda: False)():
                return 'expired', error
            raise
        return 'ok', value
    except BaseException as error:  # noqa: BLE001 - crosses back as data
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        return 'raise', error


async def _run(call, target, payload, arguments):
    """Run one Rust call in a worker thread while this task serves its operations."""
    loop = call.loop
    outcome = {}

    def in_thread():
        try:
            bridge.use_loop(loop)
            outcome['value'] = bridge.shared().call(target, payload)
        except BaseException as error:  # noqa: BLE001 - re-raised in the task
            outcome['error'] = error
        finally:
            call.queue.put(('done', None, None))
    threading.Thread(target=in_thread, name='earendel-runtime', daemon=True).start()
    while True:
        kind, item, future = call.queue.get()
        if kind == 'done':
            break
        if kind == 'sync':
            try:
                future.set_result(item())
            except BaseException as error:  # noqa: BLE001 - crosses back as data
                future.set_exception(error)
            continue
        make, timeout = item
        future.set_result(await _await_op(make, timeout))
    if 'error' in outcome:
        raise outcome['error']
    return _finish(call, outcome['value'], arguments)


async def _rust_async(name, arguments, original_arguments):
    CALLS[name] += 1
    loop, current = _context()
    call = Call(loop, current, True)
    return await _run(call, f'developer_runtime.{name}', _params(call, arguments), original_arguments or arguments)


def _rust_sync(name, arguments, original_arguments):
    CALLS[name] += 1
    loop, current = _context()
    call = Call(loop, current, False)
    value = bridge.shared().call(f'developer_runtime.{name}', _params(call, arguments))
    return _finish(call, value, original_arguments or arguments)


def _bind(signature, args, kwargs):
    bound = signature.bind(*args, **kwargs)
    bound.apply_defaults()
    return dict(bound.arguments)


def _make(name, original):
    signature = inspect.signature(original)
    if inspect.iscoroutinefunction(original):
        async def proxy(*args, **kwargs):
            arguments = _bind(signature, args, kwargs)
            return await _rust_async(name, arguments, arguments)
    else:
        def proxy(*args, **kwargs):
            arguments = _bind(signature, args, kwargs)
            return _rust_sync(name, arguments, arguments)
    proxy.__name__ = name
    proxy.__qualname__ = name
    proxy.__signature__ = signature
    proxy.__wrapped_python__ = original
    return proxy


class LiveView:
    """developer_runtime.LiveView with its state in Rust (the loop, turn and pending flush task
    stay on this object, as in Python)."""

    def __init__(self, loop, turn):
        self.loop, self.turn = loop, turn
        self.pending = None
        reply = bridge.shared().call('obj.new', {'class': 'developer_runtime.LiveView', 'params': {}})
        self.__dict__['_rust_id'] = reply['__rust_object__']

    def __getattr__(self, name):
        if name in LIVE_ATTRS and '_rust_id' in self.__dict__:
            return bridge.shared().call('obj.call', {'id': self.__dict__['_rust_id'], 'method': '__getattr__',
                                                     'params': {'name': name}})
        raise AttributeError(name)

    def _payload(self, call, method, arguments):
        params = _params(call, arguments)
        params['__self__'] = call.codec.ref(self)
        return {'id': self.__dict__['_rust_id'], 'method': method, 'params': params}

    def _sync(self, method, **arguments):
        CALLS[f'LiveView.{method}'] += 1
        loop, current = _context()
        call = Call(loop, current, False)
        value = bridge.shared().call('obj.call', self._payload(call, method, arguments))
        return _finish(call, value, arguments)

    def close(self):
        return self._sync('close')

    def sink(self, kind, text):
        return self._sync('sink', kind=kind, text=text)

    def schedule(self):
        return self._sync('schedule')

    def render(self):
        return self._sync('render')

    def blocks(self):
        return self._sync('blocks')

    def answer_blocks(self):
        return self._sync('answer_blocks')

    def note(self, name, text):
        return self._sync('note', name=name, text=text)

    async def flush(self, delay):
        CALLS['LiveView.flush'] += 1
        loop, current = _context()
        call = Call(loop, current, True)
        return await _run(call, 'obj.call', self._payload(call, 'flush', {'delay': delay}), {'delay': delay})

    def __del__(self):
        if '_rust_id' in self.__dict__:
            bridge.drop_later(('obj.drop', {'id': self.__dict__['_rust_id']}))


def install():
    """Replace every function and LiveView in developer_runtime; returns {id(original): proxy}."""
    global MODULE
    import developer_runtime as module
    MODULE = module
    replaced = {}
    for name in FUNCTIONS:
        original = getattr(module, name)
        original = getattr(original, '__wrapped_python__', original)
        proxy = _make(name, original)
        PROXIES[name] = proxy
        setattr(module, name, proxy)
        replaced[id(original)] = proxy
    original = module.LiveView
    ORIGINALS.append(original)  # keep it alive: rebind matches by id
    PROXIES['LiveView'] = LiveView
    module.LiveView = LiveView
    replaced[id(original)] = LiveView
    return replaced
