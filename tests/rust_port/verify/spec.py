"""Bridge spec for portable_verification (host/crates/verify, `earendel-verify`).

Module functions are proxied the usual way (SPEC['functions']). `Runner` and `Backend` keep their
classes, so `v.Runner(...)`, `v.Backend(loop)` and subclasses (tests/behavior_evaluation.py's
ObservedBackend) still work, but every method body is replaced by a Rust call (`install_classes`):
`__init__` takes its attribute values from Rust, `busy` is a property computed in Rust.

State stays on the Python object: Rust reads and writes `self.<name>` through `Glue.get/set`, so a
test can read `r.report`, replace `r.backend`, set `b.unsafe` or patch `b.request` on the instance
and Rust sees it. Paths travel as {'__path__': str}, sets as {'__set__': [...]}; any other object
(the task loop, a turn, an asyncio task) travels as a bridge handle (earendel_core::rpc). A live
turn of `ACTIVE` reaches Rust wrapped in `Ref`, so `turn_busy` sees its current state, as Python's
loop holding the dict does.

Awaitable calls Rust makes into Python (`backend.execute`, `backend.stop`, `loop.exchange`, ...) are
classified here: {'ok': v} | {'case': [outcome, reason]} | {'timeout': True} | {'cancelled': True} |
{'raise': exception, 'mro': [...]}. Rust's answers use the same shape (`_decode`).

Seams, as in specs/resident_model.py: `memory_admission` when a test patched it, the diagnostics
module (`sample`, `STORE.emit`, `identifiers`, `SESSION`, `Trace`) as installed at call time,
`urllib.request.urlopen` and `subprocess.check_output` when patched. The bridge never opens ports
47321/47322/11434 (verify/src/bridge.rs, resident_model/io.rs).
"""
import asyncio
import collections
import importlib.util
import inspect
from pathlib import Path, PurePath
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import bridge  # noqa: E402

_host_spec = importlib.util.spec_from_file_location('rust_port_verify_host', HERE.parent / 'specs' / 'resident_model.py')
host = importlib.util.module_from_spec(_host_spec)
_host_spec.loader.exec_module(host)

RUST = 'portable_verification.'
PY = '\u0000py'
CALLS = collections.Counter()


def _module():
    return sys.modules['portable_verification']


def ours(function):
    return hasattr(function, '__wrapped_python__')


class Ref:
    """A live Python object (a turn dict) that must not be copied on its way through Rust."""
    __slots__ = ('value',)

    def __init__(self, value):
        self.value = value


def enc(value):
    """Python value -> bridge value. Objects JSON cannot hold stay objects (handles)."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float('inf'), float('-inf')) else {PY: 'float', 'repr': repr(value)}
    if isinstance(value, (list, tuple)):
        return [enc(v) for v in value]
    if isinstance(value, dict) and all(type(k) is str for k in value):
        return {k: enc(v) for k, v in value.items()}
    if isinstance(value, PurePath):
        return {'__path__': str(value)}
    if isinstance(value, (set, frozenset)):
        return {'__set__': [enc(v) for v in value]}
    return value


def dec(value):
    """Bridge value -> Python value (handles were already mapped back by bridge.py)."""
    if isinstance(value, list):
        return [dec(v) for v in value]
    if isinstance(value, dict):
        if set(value) == {'__path__'}:
            return Path(value['__path__'])
        if set(value) == {'__set__'}:
            return set(dec(value['__set__']))
        if value.get(PY) == 'float':
            return float(value['repr'])
        return {k: dec(v) for k, v in value.items()}
    return value


def classify(error):
    v = _module()
    if isinstance(error, v.CaseResult):
        return {'case': [error.outcome, enc(error.reason)]}
    if isinstance(error, asyncio.CancelledError):
        return {'cancelled': True}
    return {'raise': error, 'mro': [c.__name__ for c in type(error).__mro__], 'message': str(error),
            'errno': getattr(error, 'errno', None)}


def _guarded(function, *args):
    try:
        return {'ok': enc(function(*args))}
    except Exception as error:  # noqa: BLE001 - classified for Rust
        return classify(error)


async def _guarded_async(awaitable):
    try:
        return {'ok': enc(await awaitable)}
    except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001
        return classify(error)


class Sink:
    def __init__(self):
        self.data = b''

    def write(self, data):
        self.data += data

    async def drain(self):
        pass


class Glue:
    """What Rust asks Python to do on its objects (see the module docstring)."""

    # attributes and methods
    def get(self, obj, name):
        return _guarded(lambda: getattr(obj, name))

    def set(self, obj, name, value):
        return _guarded(lambda: setattr(obj, name, dec(value)))

    async def call(self, obj, name, args):
        try:
            result = getattr(obj, name)(*[dec(a) for a in args])
            if inspect.isawaitable(result):
                result = await result
            return {'ok': enc(result)}
        except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001
            return classify(error)

    def call_sync(self, obj, name, args):
        return _guarded(lambda: getattr(obj, name)(*[dec(a) for a in args]))

    # runner
    async def wait_for_execute(self, backend, case, runner, timeout):
        try:
            return {'ok': enc(await asyncio.wait_for(backend.execute(dec(case), runner), dec(timeout)))}
        except _module().CaseResult as error:
            return classify(error)
        except asyncio.TimeoutError:
            return {'timeout': True}
        except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001
            return classify(error)

    async def comparison(self, backend):
        if not hasattr(backend, 'comparison'):
            return {'ok': {'__absent__': True}}
        return await _guarded_async(asyncio.to_thread(backend.comparison))

    def task_running(self, runner):
        return {'ok': runner.task is not None and not runner.task.done()}

    async def spawn_run(self, runner, auth):
        runner.task = asyncio.create_task(runner.run(dec(auth)))
        return {'ok': None}

    async def memory_admission(self):
        function = _module().memory_admission
        if ours(function):
            return {'ok': {'__native__': True}}
        return await _guarded_async(asyncio.to_thread(function))

    # diagnostics, as portable_verification sees the module
    def identifiers(self):
        return _guarded(lambda: _module().diagnostics.identifiers())

    async def sample(self, model):
        return await _guarded_async(asyncio.to_thread(_module().diagnostics.sample, model))

    def emit(self, event):
        return _guarded(lambda: _module().diagnostics.STORE.emit(dec(event)))

    def session(self):
        return _guarded(lambda: _module().diagnostics.SESSION)

    # backend lock (an asyncio.Lock: both ends run on the loop)
    async def lock(self, backend):
        return await _guarded_async(backend.stop_lock.acquire())

    async def unlock(self, backend):
        return _guarded(backend.stop_lock.release)

    # task loop
    async def exchange(self, loop, method, path, headers, body_hex, timeout):
        body = None if body_hex is None else bytes.fromhex(body_hex)
        kwargs = {} if timeout is None else {'timeout': timeout}
        try:
            status, _headers, data = await loop.exchange(method, path, dec(headers), body, **kwargs)
            return {'ok': [enc(status), bytes(data).hex()]}
        except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001
            return classify(error)

    def any_busy(self, loop):
        return _guarded(lambda: any(loop.turn_busy(t) for t in loop.ACTIVE.values()))

    def owned(self, loop, window):
        return _guarded(lambda: [Ref(t) for t in loop.ACTIVE.values() if t.get('window_id') == window])

    def ref_busy(self, loop, ref):
        return _guarded(lambda: loop.turn_busy(ref.value))

    def ref_get(self, ref, key):
        return _guarded(lambda: ref.value.get(key))

    def ref_item(self, ref, key):
        return _guarded(lambda: ref.value[key])

    def active_busy(self, loop, key):
        return _guarded(lambda: loop.turn_busy(loop.ACTIVE.get(key)))

    def turn_ref(self, backend):
        return _guarded(lambda: Ref(backend.turn) if backend.turn else None)

    def set_turn(self, backend, key):
        return _guarded(lambda: setattr(backend, 'turn', backend.loop.ACTIVE.get(key)))

    def forward_ref(self, backend):
        return _guarded(lambda: {'task': backend.forward} if backend.forward else None)

    async def start_forward(self, backend, path, headers, raw_hex, body, run_id):
        def start():
            sink = Sink()
            trace = _module().diagnostics.Trace(dec(body), validation_run_id=dec(run_id))
            backend.forward = asyncio.create_task(
                backend.loop.complete_traced(sink, path, dec(headers), bytes.fromhex(raw_hex), trace))
            return {'task': backend.forward, 'sink': sink, 'request_id': trace.request_id}
        return _guarded(start)

    def forward_done(self, forward):
        return _guarded(lambda: forward['task'].done())

    def forward_result(self, forward):
        try:
            forward['task'].result()
            sink = forward.get('sink')
            return {'ok': sink.data.hex() if sink is not None else ''}
        except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001
            return classify(error)

    async def complete(self, loop, path, headers, raw_hex, body, run_id):
        try:
            sink = Sink()
            await loop.complete_traced(sink, path, dec(headers), bytes.fromhex(raw_hex),
                                       _module().diagnostics.Trace(dec(body), validation_run_id=dec(run_id)))
            return {'ok': sink.data.hex()}
        except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001
            return classify(error)


GLUE = Glue()


def _decode(value):
    if 'case' in value:
        raise _module().CaseResult(*[dec(x) for x in value['case']])
    if 'cancelled' in value:
        raise asyncio.CancelledError()
    if 'timeout' in value:
        raise TimeoutError()
    if 'raise' in value:
        raise host.build(value['raise'])
    return dec(value['result'])


def _call(rust, params):
    CALLS[rust] += 1
    return bridge.shared().call(RUST + rust, params, {})


def _seams(params):
    over = {}
    host.stdlib_seams(over, ('urlopen', 'check_output'))
    params['_over'] = over


def _sync_method(rust, original, hook=None):
    signature = inspect.signature(original)

    def proxy(self, *args, **kwargs):
        bound = signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        params = {k: enc(v) for k, v in bound.arguments.items() if k != 'self'}
        params.update(self=self, _glue=GLUE)
        if hook:
            hook(params)
        return _decode(_call(rust, params))
    proxy.__name__ = original.__name__
    proxy.__wrapped_python__ = original
    return proxy


def _async_method(rust, original, hook=None):
    signature = inspect.signature(original)

    async def proxy(self, *args, **kwargs):
        bound = signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        params = {k: enc(v) for k, v in bound.arguments.items() if k != 'self'}
        params.update(self=self, _glue=GLUE)
        if hook:
            hook(params)
        loop = asyncio.get_running_loop()
        cancel = threading.Event()

        def in_thread():
            bridge.use_loop(loop)
            bridge.use_cancel(cancel)
            params['_cancel'] = host.guard(lambda: cancel.is_set())
            return _call(rust, params)

        work = asyncio.ensure_future(asyncio.to_thread(in_thread))
        try:
            value = await asyncio.shield(work)
        except asyncio.CancelledError:
            cancel.set()
            await asyncio.wait({work}, timeout=10)
            raise
        return _decode(value)
    proxy.__name__ = original.__name__
    proxy.__wrapped_python__ = original
    return proxy


def install_classes():
    v = _module()
    runner, backend = v.Runner, v.Backend
    if getattr(runner, '__rust__', False):
        return

    original_runner_init = runner.__init__

    def runner_init(self, backend, root=None, suite=None):
        state = _decode(_call('runner_init', {'root': str(root) if root else None, 'suite': enc(suite)}))
        for key, value in state['attrs'].items():
            setattr(self, key, value)
        self.backend = backend
        self.suite = suite if state['keep_suite'] else _module().SUITE
    runner_init.__wrapped_python__ = original_runner_init
    runner.__init__ = runner_init
    runner.busy = property(lambda self: _decode(_call('runner_busy', {'self': self, '_glue': GLUE})))

    def start_hook(params):
        params['profile'] = params.get('profile')

    async_start = _async_method('runner_start', runner.start, start_hook)

    async def start(self, auth, owner, profile=None):
        code, body = await async_start(self, auth, owner, profile)
        return code, body
    start.__wrapped_python__ = runner.start
    runner.start = start
    runner.status = _sync_method('runner_status', runner.status)
    runner.save = _sync_method('runner_save', runner.save)
    runner.sample = _sync_method('runner_sample', runner.sample)
    runner.stop = _async_method('runner_stop', runner.stop)
    runner.run = _async_method('runner_run', runner.run)
    original_row = runner.__dict__['row'].__func__

    def row(case, outcome, reason, elapsed=None):
        return _decode(_call('row', {'case': enc(case), 'outcome': enc(outcome), 'reason': enc(reason), 'elapsed': enc(elapsed)}))
    row.__wrapped_python__ = original_row
    runner.row = staticmethod(row)

    original_backend_init = backend.__init__

    def backend_init(self, loop):
        for key, value in _decode(_call('backend_init', {})).items():
            setattr(self, key, value)
        self.loop = loop
        self.stop_lock = asyncio.Lock()
    backend_init.__wrapped_python__ = original_backend_init
    backend.__init__ = backend_init
    backend.busy = _sync_method('backend_busy', backend.busy)
    original_comparison = backend.__dict__['comparison'].__func__

    def comparison():
        params = {}
        _seams(params)
        return _decode(_call('backend_comparison', params))
    comparison.__wrapped_python__ = original_comparison
    backend.comparison = staticmethod(comparison)
    for name in ('request', 'available', 'open', 'stop', 'release_resources', 'close', 'execute'):
        setattr(backend, name, _async_method('backend_' + name, getattr(backend, name), _seams))
    runner.__rust__ = backend.__rust__ = True


# ----------------------------------------------------------------------------- module functions

def _bytes_hook(name):
    def hook(module, params):
        value = params[name]
        if not isinstance(value, (bytes, bytearray)):
            raise TypeError(f'{name} must be bytes')
        params[name] = bytes(value).hex()
    return hook


def _enc_hook(module, params):
    for key in list(params):
        params[key] = enc(params[key])


def _atomic_hook(module, params):
    params['path'] = str(params['path'])
    params['data'] = bytes(params['data']).hex()


def _export_hook(module, params):
    store = params.pop('store')
    root = params['root']
    params['root'] = str(root) if root else None
    params['destination'] = str(params['destination'])
    params['run_id'] = enc(params['run_id'])
    target = store or module.diagnostics.STORE
    params['_over'] = {'store_export': host.guard(lambda destination, run: target.export(Path(destination), run))}


def _prototype_hook(module, params):
    payload = params['payload']
    params['payload'] = bytes(payload).hex() if isinstance(payload, (bytes, bytearray)) else None
    params['contract'] = enc(params['contract'])
    params['expected'] = enc(params['expected'])


def _list_hook(name):
    def hook(module, params):
        params[name] = enc(list(params[name]))
    return hook


def _result(value):
    return _decode(value)


SPEC = {
    'module': 'portable_verification',
    'functions': ['pdf_text', 'normalized', 'timing', 'plan', 'grouped_timings', 'clean_report', 'readable', 'red_png',
                  'atomic', 'directory', 'memory_admission', 'prototype_fixture_matches', 'export_run'],
    'handles': True,
    'hooks': {'pdf_text': _bytes_hook('payload'), 'normalized': _enc_hook, 'timing': _list_hook('values'),
              'plan': _enc_hook, 'grouped_timings': _list_hook('rows'), 'clean_report': _enc_hook,
              'readable': _enc_hook, 'atomic': _atomic_hook, 'export_run': _export_hook,
              'prototype_fixture_matches': _prototype_hook},
    'results': {**{name: _result for name in ('pdf_text', 'normalized', 'timing', 'plan', 'grouped_timings',
                                               'clean_report', 'readable', 'atomic', 'memory_admission',
                                               'prototype_fixture_matches', 'export_run')},
                'red_png': lambda value: bytes.fromhex(_decode(value)),
                'directory': lambda value: Path(_decode(value))},
    'tests': ['test_portable_verification', 'test_extended_verification', 'test_frontend_fixture_oracle'],
}
