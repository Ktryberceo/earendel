"""The Python side of the Rust REA job (host/crates/job/src/rea_job.rs, rea_job/py.rs).

    install()   # rea_job.ReaJob becomes a proxy of the Rust job (earendel_core::objects)

The Rust job reaches its Python collaborators (workspace, adapter factory and adapter,
generator, notifier, the cancel Event) and the module globals the Python job reads at call time
through objects passed with every call:

  Host.call(target, method, args, kwargs, opts)  call or await; exceptions become data with a
                                                  reference, so Rust can raise them unchanged
  Env.override(name) / Env.value(name)            a patched module global, or None when the
                                                  global is unchanged (Rust runs its own port)
  RuntimeRef                                      developer_runtime, the chat loop and the turn
                                                  dict, for run_owned

Awaiting follows asyncio: the coroutine runs on the test's loop; when the caller of the Rust
call is cancelled, the coroutine being awaited at that moment (or the next one) is cancelled
once, and later awaits (the job's cleanup) run normally, as in a cancelled Python task.
Nothing here decides anything: every branch of the job is Rust.
"""
import asyncio
import base64
import concurrent.futures
import inspect
import math
from pathlib import Path, PurePath
import queue
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import bridge  # noqa: E402

ORIGINALS = {}
_DROPS = queue.Queue()


def _dropper():
    while True:
        rust_id = _DROPS.get()
        try:
            bridge.shared().call('obj.drop', {'id': rust_id})
        except Exception:  # noqa: BLE001 - the bridge may be gone at exit
            pass


threading.Thread(target=_dropper, name='rea-proxy-drops', daemon=True).start()
_CONSUMED = {}
_CONSUMED_LOCK = threading.Lock()


def encode(value):
    """Python -> bridge: bytes as base64, tuples as lists, paths as str; other objects are left
    to the bridge (handles)."""
    if isinstance(value, (bytes, bytearray)):
        return {'__bytes__': base64.b64encode(bytes(value)).decode('ascii')}
    if isinstance(value, (list, tuple)):
        return [encode(item) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: encode(item) for key, item in value.items()}
    if isinstance(value, PurePath):
        return str(value)
    return value


def decode(value):
    if isinstance(value, dict):
        if set(value) == {'__bytes__'}:
            return base64.b64decode(value['__bytes__'])
        return {key: decode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [decode(item) for item in value]
    return value


def error_data(error):
    attrs = {}
    for name in ('response_value', 'metrics', 'detail'):
        if hasattr(error, name):
            attrs[name] = encode(getattr(error, name))
    try:
        message = str(error)
    except Exception:  # noqa: BLE001
        message = ''
    return {'kinds': [cls.__name__ for cls in type(error).__mro__ if cls is not object],
            'message': message, 'attrs': attrs, 'ref': error}


def raise_reply(reply):
    """A Rust {"raise_ref"} / {"raise"} answer as the Python exception."""
    if 'raise_ref' in reply and isinstance(reply['raise_ref'], BaseException):
        raise reply['raise_ref']
    kind, message = reply['raise']
    if kind == 'CancelledError':
        raise asyncio.CancelledError()
    import builtins
    cls = getattr(builtins, kind, None)
    if not (isinstance(cls, type) and issubclass(cls, BaseException)):
        cls = RuntimeError
    raise cls(message) if message or kind in ('ValueError', 'TimeoutError') else cls()


def unwrap(reply):
    if 'result' in reply:
        return reply['result']
    raise_reply(reply)


def _validator(rust_id, token):
    def validator(value):
        return unwrap(bridge.shared().call('obj.call', {'id': rust_id, 'method': '_validate',
                                                        'params': {'token': token, 'value': value}}))
    return validator


class Host:
    """Calls Rust makes into Python during one bridge call."""

    def __init__(self, rust_id=None, keeper=None):
        self.rust_id, self.keeper = rust_id, keeper

    def _arg(self, value):
        if isinstance(value, dict) and set(value) == {'__rea_validator__'}:
            return _validator(self.rust_id, value['__rea_validator__'])
        return value

    def call(self, target, method, args, kwargs, opts):
        try:
            function = target
            for part in (method.split('.') if method else ()):
                function = getattr(function, part)
            value = function(*[self._arg(a) for a in args or []],
                             **{k: self._arg(v) for k, v in (kwargs or {}).items()})
            if (opts or {}).get('await'):
                if not inspect.isawaitable(value):
                    raise TypeError(f"object {type(value).__name__} can't be used in 'await' expression")
                value = self._await(value, opts)
            return {'ok': encode(value)}
        except BaseException as error:  # noqa: BLE001 - every exception crosses as data
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            return {'error': error_data(error)}

    def attr(self, target, path, has_default, default):
        try:
            value = target
            for part in path.split('.'):
                value = getattr(value, part)
            return {'ok': encode(value)}
        except AttributeError as error:
            if has_default:
                return {'ok': encode(default)}
            return {'error': error_data(error)}
        except BaseException as error:  # noqa: BLE001
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            return {'error': error_data(error)}

    def keep(self, name, value):
        self.keeper._rea_slots[name] = value

    def setattr(self, target, name, value):
        setattr(target, name, value)

    def interrupted(self):
        cancel = bridge.cancel_event()
        return bool(cancel is not None and cancel.is_set())

    def loop_time(self):
        return bridge._LOOPS.loop.time()

    def _await(self, awaitable, opts):
        loop = getattr(bridge._LOOPS, 'loop', None)
        deadline = (opts or {}).get('deadline_at')
        holder = {}

        async def runner():
            holder['task'] = asyncio.current_task()
            try:
                if deadline is not None:
                    async with asyncio.timeout_at(deadline):
                        return 'ok', await awaitable
                return 'ok', await awaitable
            except BaseException as error:  # noqa: BLE001
                if isinstance(error, (KeyboardInterrupt, SystemExit)):
                    raise
                return 'raise', error

        if loop is None or not loop.is_running():
            kind, value = asyncio.run(runner())
        else:
            cancel = bridge.cancel_event()
            future = asyncio.run_coroutine_threadsafe(runner(), loop)
            while True:
                done, _ = concurrent.futures.wait([future], timeout=0.005)
                if done:
                    kind, value = future.result()
                    break
                if cancel is not None and cancel.is_set():
                    with _CONSUMED_LOCK:
                        first = id(cancel) not in _CONSUMED
                        _CONSUMED[id(cancel)] = cancel
                    if first:
                        # After the task's first step, as a cancellation reaches a running task.
                        loop.call_soon_threadsafe(lambda: loop.call_soon(
                            lambda: holder['task'].cancel() if 'task' in holder else None))
        if kind == 'raise':
            raise value
        return value


class Env:
    """The rea_job module globals as the Python job reads them, at call time."""

    def override(self, name):
        import rea_job
        current = (rea_job.contract_api.semantic_review_projection if name == 'semantic_review_projection'
                   else getattr(rea_job, name))
        base = getattr(current, '__wrapped_python__', current)
        return None if base is ORIGINALS[name] else current

    def value(self, name):
        import rea_contract
        import rea_job
        if name == 'monotonic':
            return rea_job.time.monotonic()
        if name == 'time_ns':
            return str(rea_job.time.time_ns())
        if name == 'contract_limits':
            return {key: getattr(rea_contract, key) for key in ('MAX_RECORD_BYTES', 'MAX_RECORDS_BYTES', 'MAX_ZIP_BYTES')}
        return getattr(rea_job, name)


ENV = Env()


def encode_option(value):
    """Constructor options keep their Python types: non-finite floats and str subclasses are tagged."""
    if type(value) is float and not math.isfinite(value):
        return {'__float__': repr(value)}
    if isinstance(value, str) and type(value) is not str:
        return {'__strsub__': str(value)}
    return value


SLOTS = ('workspace', 'generator', 'adapter_factory', 'notify', 'adapter')
SETTABLE = ('deadline', 'skill_text', 'cleanup_ok', 'history', 'model_source_ranges')
CONSTANT = ('request_controls', 'generation_options', 'explanation_mode', 'thinking', 'job_id', 'started',
            'model_question_projection')
RUST_ATTRS = ('model_explanation_aggregate_response', 'model_explanation_aggregate_received', 'import_receipt',
              'deadline', 'history', 'model_metrics', 'model_receipt', 'skill_text', 'skill_sha256', 'host_sources',
              'cleanup_ok', 'private_raw_evidence', 'model_source_selection', 'model_review_sources',
              'model_caller_sources', 'model_source_ranges', 'model_context_projection',
              'model_semantic_projection', 'model_semantic_operations', 'model_explanation_reviews',
              'model_explanation_responses', 'model_call_count')
METHODS = {'run': 'async', 'generate': 'async', 'close': 'async', 'phase': 'async', 'remaining': 'sync',
           'explanation_metadata': 'sync', '_unchanged': 'sync'}


def _payload(name, value):
    if name == 'run' and isinstance(value, dict) and isinstance(value.get('payload'), dict):
        value = dict(value)
        value['payload'] = decode(value['payload'])
    return value


def make_proxy(original):
    signature = inspect.signature(original.__init__)

    def _objects(self):
        slots = self._rea_slots
        return {'host': Host(self._rust_id, self), 'env': ENV, 'cancel': self.cancel,
                'remaining': slots.get('remaining'), **{name: slots.get(name) for name in SLOTS}}

    def _call(self, method, params):
        return bridge.shared().call('obj.call', {'id': self._rust_id, 'method': method,
                                                 'params': {**params, '__objects__': self._objects()}})

    def __init__(self, *args, **kwargs):
        import rea_job
        bound = signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        p = dict(bound.arguments)
        p.pop(next(iter(signature.parameters)))
        object.__setattr__(self, '_rea_slots', {name: p.get(name) for name in SLOTS if name != 'adapter'})
        self._rea_slots['adapter'] = None
        object.__setattr__(self, 'cancel', threading.Event())
        object.__setattr__(self, '_rust_id', None)
        if self._rea_slots.get('adapter_factory') is ORIGINALS.get('ReaAdapter'):
            import rea_adapter
            self._rea_slots['adapter_factory'] = rea_adapter.ReaAdapter
        params = {'contract': p['contract'], 'model': p['model'], 'import_receipt': p['import_receipt'],
                  'presence_penalty': encode_option(p['presence_penalty']), 'thinking': encode_option(p['thinking']),
                  'explanation_mode': encode_option(p['explanation_mode']),
                  '__default_generator__': p['generator'] is rea_job.generate_structured,
                  '__objects__': {'host': Host(None, self), 'env': ENV, 'cancel': self.cancel}}
        handle = bridge.shared().call('obj.new', {'class': 'rea_job.ReaJob', 'params': params})
        object.__setattr__(self, '_rust_id', handle['__rust_object__'])
        reply = bridge.shared().call('obj.call', {'id': self._rust_id, 'method': '__init_result__', 'params': {}})
        if 'result' not in reply:
            raise_reply(reply)
        for name in CONSTANT:
            object.__setattr__(self, name, reply['result'][name])
        object.__setattr__(self, 'model', p['model'])
        object.__setattr__(self, 'contract', p['contract'])

    def __getattr__(self, name):
        if name.startswith('__') or name in ('_rust_id', '_rea_slots'):
            raise AttributeError(name)
        if name in SLOTS:
            return self._rea_slots.get(name)
        if name in RUST_ATTRS:
            return bridge.shared().call('obj.call', {'id': self._rust_id, 'method': '__getattr__', 'params': {'name': name}})
        raise AttributeError(f'ReaJob (Rust) has no ported attribute {name!r}')

    def __setattr__(self, name, value):
        if name in SLOTS or name == 'remaining':
            self._rea_slots[name] = value
        elif name in SETTABLE:
            bridge.shared().call('obj.call', {'id': self._rust_id, 'method': '__setattr__',
                                              'params': {'name': name, 'value': value}})
        else:
            object.__setattr__(self, name, value)

    def __delattr__(self, name):
        if name == 'remaining':
            self._rea_slots['remaining'] = None
        else:
            object.__delattr__(self, name)

    def __del__(self):
        # Never call the bridge here: a collection may run in the bridge's reader thread,
        # which would then wait for its own reply. A worker drops the Rust object.
        try:
            if self._rust_id is not None:
                _DROPS.put(self._rust_id)
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass

    namespace = {'__init__': __init__, '__getattr__': __getattr__, '__setattr__': __setattr__,
                 '__delattr__': __delattr__, '__del__': __del__, '_objects': _objects, '_call': _call,
                 '__module__': original.__module__, '__qualname__': original.__qualname__,
                 '__rust_class__': 'rea_job.ReaJob', '__wrapped_python__': original}

    for name, kind in METHODS.items():
        method = getattr(original, name)
        msig = inspect.signature(method)

        def binder(msig=msig):
            def bind(self, args, kwargs):
                bound = msig.bind(self, *args, **kwargs)
                bound.apply_defaults()
                params = dict(bound.arguments)
                params.pop(next(iter(msig.parameters)))
                return params
            return bind
        bind = binder()
        if kind == 'async':
            def make(name=name, bind=bind):
                async def proxy(self, *args, **kwargs):
                    params = bind(self, args, kwargs)
                    loop = asyncio.get_running_loop()
                    cancel = threading.Event()

                    def work():
                        bridge.use_loop(loop)
                        bridge.use_cancel(cancel)
                        return self._call(name, params)
                    future = asyncio.ensure_future(asyncio.to_thread(work))
                    try:
                        reply = await asyncio.shield(future)
                    except asyncio.CancelledError:
                        cancel.set()
                        await asyncio.wait({future}, timeout=10)
                        if not future.done():
                            raise
                        reply = future.result()
                        if 'result' in reply:
                            raise
                    return _payload(name, unwrap(reply))
                proxy.__name__ = name
                return proxy
        else:
            def make(name=name, bind=bind):
                def proxy(self, *args, **kwargs):
                    return unwrap(self._call(name, bind(self, args, kwargs)))
                proxy.__name__ = name
                return proxy
        namespace[name] = make()
    return type(original.__name__, (), namespace)


class Notifier:
    """run_owned's notify(text): the Rust owned_notify, off the loop (it awaits on the loop)."""

    def __init__(self, runtime_ref):
        self.ref = runtime_ref

    async def __call__(self, text):
        loop = asyncio.get_running_loop()
        ref = self.ref

        def work():
            bridge.use_loop(loop)
            bridge.use_cancel(None)
            return bridge.shared().call('rea_job.owned_notify', {
                'record': str(ref.record), 'identity': ref.identity, 'text': text,
                '__objects__': {'host': Host(), 'runtime': ref}})
        unwrap(await asyncio.to_thread(work))


class RuntimeRef:
    """developer_runtime, the loop and the turn dict of one run_owned call."""

    def __init__(self, loop, body, turn, workspace, record, identity, options):
        self.loop, self.body, self.turn, self.workspace = loop, body, turn, workspace
        self.record, self.identity, self.options = record, identity, options
        self.job = None

    @staticmethod
    def _runtime():
        import developer_runtime
        return developer_runtime

    def turn_get(self, key):
        return self.turn.get(key)

    def turn_has(self, key):
        return key in self.turn

    def turn_item(self, key):
        return self.turn[key]

    def turn_set(self, key, value):
        self.turn[key] = value

    def turn_set_job(self):
        self.turn['developer_job'] = self.job

    def turn_set_loop(self):
        self.turn['rea_loop'] = self.loop

    def turn_update(self, pairs):
        self.turn.update(pairs)

    def private_write(self, path, value):
        self._runtime().private_write(Path(path), value)

    def job_receipt(self, state, extra):
        return self._runtime().job_receipt(self.turn, self.identity, state, **extra)

    def record_failure(self, path, value):
        return self._runtime().record_failure(Path(path), value)

    async def event(self, text):
        await self._runtime().event(self.loop, self.turn, text)

    async def upload(self, result):
        return await self._runtime().upload(self.loop, self.turn, decode(result))

    async def terminal_message(self, text):
        await self._runtime().terminal_message(self.loop, self.turn, text)

    async def finish_lifecycle(self, clean):
        await self._runtime().finish_lifecycle(self.loop, self.turn, clean)

    async def declare_message(self, text, card):
        return await self.loop.declare_message(self.turn['chat_id'], self.turn['message_id'], self.turn['auth'],
                                               text, files=[card], guard=self.turn, file_event=True)

    async def delete_file(self, file_id):
        runtime = self._runtime()
        status, _, _ = await self.loop.exchange('DELETE', '/api/v1/files/' + runtime.urllib.parse.quote(file_id, safe=''),
                                                self.turn['auth'], None, timeout=3)
        return status

    def cancelled(self):
        return self.loop.CANCELLED

    def make_job(self):
        import rea_job
        self.job = rea_job.ReaJob(self.workspace, self.turn['developer_contract'], self.body['model'],
                                  import_receipt=self.turn.get('rea_import_receipt'), notify=Notifier(self),
                                  **self.options)
        return self.job


def run_owned_hook(module, params):
    """shim hook for rea_job.run_owned: the turn stays a Python dict behind RuntimeRef."""
    options = {key: params.pop(key) for key in ('presence_penalty', 'thinking', 'explanation_mode')}
    ref = RuntimeRef(params.pop('loop'), params.pop('body'), params.pop('turn'), params.pop('workspace'),
                     params['record'], params['identity'], options)
    params['record'] = str(params['record'])
    params['__objects__'] = {'host': Host(), 'runtime': ref}


ADAPTER_SLOTS = ('workspace', 'cancel_event', 'notify')
ADAPTER_PATHS = ('tool_root', 'scratch', 'staging', 'node', 'cli')
ADAPTER_SET = ('staging', 'scratch', 'tool_root', 'source_rows', 'tool_manifest', '_evidence', 'records')
ADAPTER_ATTRS = ('job_id', 'tool_manifest', 'source_rows', 'source_fingerprint', 'records', 'raw_records',
                 'confinement_proof', 'cleanup_proof', '_owned', '_active', '_closed', '_prepared', '_total',
                 '_inputs_total', '_evidence', '_allowed_executables', '_owner') + ADAPTER_PATHS
ADAPTER_METHODS = {'prepare': 'async', 'analyze': 'async', 'view': 'async', 'trace': 'async', 'close': 'async',
                   '_run_raw': 'async', '_sources': 'sync', '_check_sources': 'sync', '_check_tool_manifest': 'sync',
                   '_validate_static_paths': 'sync', '_environment': 'sync', '_policy': 'sync', 'read_record': 'sync',
                   '_cancel': 'sync', '_application': 'sync'}


class SyncedDict(dict):
    """adapter._evidence as Python returns it: mutating it writes the dict back to Rust."""

    def __init__(self, items, owner, name):
        super().__init__(items)
        self._owner, self._name = owner, name

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._owner.__setattr__(self._name, dict(self))

    def __delitem__(self, key):
        super().__delitem__(key)
        self._owner.__setattr__(self._name, dict(self))


def adapter_reply(reply):
    if 'rea_error' in reply:
        import rea_adapter
        reason, detail = reply['rea_error']
        raise rea_adapter.ReaError(reason, detail)
    return unwrap(reply)


def make_adapter_proxy(original):
    from types import SimpleNamespace
    signature = inspect.signature(original.__init__)

    def _call(self, method, params):
        objects = {'host': Host(self._rust_id, self), **{name: self._rea_slots.get(name) for name in ADAPTER_SLOTS}}
        return bridge.shared().call('obj.call', {'id': self._rust_id, 'method': method,
                                                 'params': {**params, '__objects__': objects}})

    def __init__(self, *args, **kwargs):
        import os
        bound = signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        p = dict(bound.arguments)
        p.pop(next(iter(signature.parameters)))
        object.__setattr__(self, '_rust_id', None)
        object.__setattr__(self, '_rea_slots', {name: p.get(name) for name in ADAPTER_SLOTS})
        handle = bridge.shared().call('obj.new', {'class': 'rea_adapter.ReaAdapter', 'params': {
            'job_id': p['job_id'], '__tools_dir__': os.environ.get('EARENDEL_REA_TOOLS_DIR'),
            '__home__': str(Path.home())}})
        object.__setattr__(self, '_rust_id', handle['__rust_object__'])
        adapter_reply(bridge.shared().call('obj.call', {'id': self._rust_id, 'method': '__init_result__', 'params': {}}))

    def __getattr__(self, name):
        if name.startswith('__') or name in ('_rust_id', '_rea_slots'):
            raise AttributeError(name)
        if name in ADAPTER_SLOTS:
            return self._rea_slots.get(name)
        if name not in ADAPTER_ATTRS:
            raise AttributeError(f'ReaAdapter (Rust) has no ported attribute {name!r}')
        value = bridge.shared().call('obj.call', {'id': self._rust_id, 'method': '__getattr__', 'params': {'name': name}})
        if name in ADAPTER_PATHS:
            return None if value is None else Path(value)
        if name == '_owned':
            return {pid: row for pid, row in value}
        if name == '_active':
            return None if value is None else SimpleNamespace(**value)
        if name == 'raw_records':
            return {key: decode(raw) for key, raw in value.items()}
        if name == '_owner':
            return None if value is None else decode(value)
        if name == '_allowed_executables':
            return set(value)
        if name == '_evidence':
            return SyncedDict(value, self, '_evidence')
        return value

    def __setattr__(self, name, value):
        if name in ADAPTER_SLOTS:
            self._rea_slots[name] = value
        elif name in ADAPTER_SET:
            value = str(value) if isinstance(value, PurePath) else value
            bridge.shared().call('obj.call', {'id': self._rust_id, 'method': '__setattr__',
                                              'params': {'name': name, 'value': value}})
        else:
            object.__setattr__(self, name, value)

    def __del__(self):
        try:
            if self._rust_id is not None:
                _DROPS.put(self._rust_id)
        except Exception:  # noqa: BLE001
            pass

    def _same(row):
        return unwrap(bridge.shared().call('rea_adapter._same', {'row': row}))

    namespace = {'__init__': __init__, '__getattr__': __getattr__, '__setattr__': __setattr__, '__del__': __del__,
                 '_call': _call, '_same': staticmethod(_same), '__module__': original.__module__,
                 '__qualname__': original.__qualname__, '__rust_class__': 'rea_adapter.ReaAdapter',
                 '__wrapped_python__': original}

    def result(name, value):
        if name in ('read_record', '_run_raw') and isinstance(value, dict):
            return decode(value)
        return value

    for name, kind in ADAPTER_METHODS.items():
        msig = inspect.signature(getattr(original, name))

        def binder(msig=msig):
            def bind(self, args, kwargs):
                bound = msig.bind(self, *args, **kwargs)
                bound.apply_defaults()
                params = dict(bound.arguments)
                params.pop(next(iter(msig.parameters)))
                return encode(params)
            return bind
        bind = binder()
        if kind == 'async':
            def make(name=name, bind=bind):
                async def proxy(self, *args, **kwargs):
                    params = bind(self, args, kwargs)
                    loop = asyncio.get_running_loop()
                    cancel = threading.Event()

                    def work():
                        bridge.use_loop(loop)
                        bridge.use_cancel(cancel)
                        return self._call(name, params)
                    future = asyncio.ensure_future(asyncio.to_thread(work))
                    try:
                        reply = await asyncio.shield(future)
                    except asyncio.CancelledError:
                        cancel.set()
                        await asyncio.wait({future}, timeout=30)
                        raise
                    return result(name, adapter_reply(reply))
                proxy.__name__ = name
                return proxy
        else:
            def make(name=name, bind=bind):
                def proxy(self, *args, **kwargs):
                    return result(name, adapter_reply(self._call(name, bind(self, args, kwargs))))
                proxy.__name__ = name
                return proxy
        namespace[name] = make()
    return type(original.__name__, (), namespace)


def install():
    """Replace rea_job.ReaJob by the Rust proxy; returns {id(original): proxy} for shim.rebind."""
    import rea_contract
    import rea_job
    for name in ('model_identity', 'skill_instructions', 'aggregate_explanation_user_content', 'ReaJob'):
        current = getattr(rea_job, name)
        ORIGINALS.setdefault(name, getattr(current, '__wrapped_python__', current))
    current = rea_contract.semantic_review_projection
    ORIGINALS.setdefault('semantic_review_projection', getattr(current, '__wrapped_python__', current))
    import rea_adapter
    ORIGINALS.setdefault('ReaAdapter', getattr(rea_adapter.ReaAdapter, '__wrapped_python__', rea_adapter.ReaAdapter))
    original = ORIGINALS['ReaJob']
    proxy = make_proxy(original)
    rea_job.ReaJob = proxy
    adapter = make_adapter_proxy(ORIGINALS['ReaAdapter'])
    rea_adapter.ReaAdapter = adapter
    rea_job.ReaAdapter = adapter
    return {id(original): proxy, id(ORIGINALS['ReaAdapter']): adapter}
