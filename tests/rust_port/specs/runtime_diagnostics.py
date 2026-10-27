"""Bridge spec for runtime_diagnostics (host/crates/host/src/runtime_diagnostics.rs).

`clean`, `clean_job_progress`, `identifiers` and `sample` are proxied as functions. `Store` and
`Trace` are proxied constructors: the Rust constructor runs, and the converter returns an object
of a subclass of the original class that keeps the instance state Python code and tests read
and set (`directory`, `errors`, `last_prune`, `skill`, `validation_run_id`, ...) and runs every
method in Rust (`runtime_diagnostics.store_*`, `trace_*`), writing the updated state back. A
trace's store travels as a handle: Rust calls its `emit`, so a Python, Rust or mocked store
receives the events as it would from Python.

Seams (see specs/resident_model.py): the store's clock unless it is `time.time`, a patched
`ZipFile.writestr` (the replacement receives each entry instead of the archive, as with
Python's mock), a patched `urlopen` (sample), a patched `identifiers`, a patched `account_home`
(the test-isolation guard's stand-in for the account's home). `d.STORE`, created at import, stays
a Python instance unless a test replaces it with `d.Store(...)`.

Test isolation (2026-10-27): `test_isolation` reads the caller's environment, so its hook sends
the two variables it reads; `Store()` without a directory sends the caller's `Path.home()`, which
Rust's default directory follows as Python's does under a patched HOME.
"""
import collections
import importlib.util
import os
from pathlib import Path
import platform
import sys
import time
import zipfile

_spec = importlib.util.spec_from_file_location('rust_port_host_resident', Path(__file__).with_name('resident_model.py'))
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)
codec = host.codec
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge  # noqa: E402

REAL_TIME = time.time
REAL_WRITESTR = zipfile.ZipFile.writestr
METHOD_CALLS = collections.Counter()
_CLASSES = {}


def _module():
    return sys.modules['runtime_diagnostics']


def _original(name):
    value = getattr(_module(), name)
    return getattr(value, '__wrapped_python__', value)


def build_info(module):
    return {'here': str(Path(module.__file__).resolve().parent), 'python_version': platform.python_version(),
            'context_tokens': codec.encode(module.CHAT_NUM_CTX)}


def _over(module, clock=None):
    over = {}
    if clock is not None and clock is not REAL_TIME:
        over['clock'] = host.guard(clock)
    if zipfile.ZipFile.writestr is not REAL_WRITESTR:
        over['writestr'] = host.guard(lambda name, data: zipfile.ZipFile.writestr(name, data))
    host.stdlib_seams(over, ('urlopen',))
    host.module_seams(over, module, ('identifiers',))
    if not host.ours(module.account_home):
        over['account_home'] = host.guard(module.account_home, out=_optional_path)
    return over


def _optional_path(value):
    return None if value is None else str(value)


def _call(name, params):
    METHOD_CALLS[name] += 1
    return host.result(bridge.shared().call('runtime_diagnostics.' + name, params, {}))


def _store_class():
    if 'Store' not in _CLASSES:
        class RustStore(_original('Store')):
            zip_time = None  # differential runs pin the archive entry times

            def __init__(self, directory, max_bytes, age, clock):  # noqa: D401 - state only
                self.directory = directory
                self.max_bytes, self.age, self.clock = max_bytes, age, clock
                self.errors = 0
                self.last_prune = 0

            def _run(self, method, params):
                module = _module()
                params.update(_store={'directory': str(self.directory), 'max_bytes': codec.encode(self.max_bytes),
                                      'age': codec.encode(self.age), 'errors': self.errors,
                                      'last_prune': codec.encode(self.last_prune)},
                              _over=_over(module, self.clock), _build=build_info(module))
                if self.zip_time is not None:
                    params['_zip_time'] = self.zip_time
                value = _call('store_' + method, params)
                self.errors = value['store']['errors']
                self.last_prune = value['store']['last_prune']
                return value['result']

            def read(self):
                events, invalid = self._run('read', {})
                return events, invalid

            def rewrite(self, events):
                self._run('rewrite', {'events': codec.encode(events)})

            def emit(self, event):
                return self._run('emit', {'event': codec.encode(event)})

            def prune(self):
                return self._run('prune', {})

            def export(self, destination, validation_run_id=None):
                return Path(self._run('export', {'destination': str(Path(destination)),
                                                 'validation_run_id': codec.encode(validation_run_id)}))

        RustStore.__name__ = RustStore.__qualname__ = 'Store'
        _CLASSES['Store'] = RustStore
    return _CLASSES['Store']


def _trace_class():
    if 'Trace' not in _CLASSES:
        class RustTrace(_original('Trace')):
            def __init__(self, state, store, validation_run_id):  # noqa: D401 - state only
                self.store = store
                self.validation_run_id = validation_run_id
                self.skill = {}
                self.tools = {}
                self._load(state)

            def _load(self, state):
                self.request_id, self.started = state['request_id'], state['started']
                self.ended, self.first, self.phase = state['ended'], state['first'], state['phase']
                self.tools = {tuple(key): True for key in state['tools']}
                self.model = state['model']

            def _run(self, method, params):
                module = _module()
                params['_trace'] = {'validation_run_id': codec.encode(self.validation_run_id),
                                    'request_id': self.request_id, 'started': self.started, 'ended': self.ended,
                                    'first': self.first, 'phase': self.phase, 'tools': [list(k) for k in self.tools],
                                    'skill': codec.encode(self.skill), 'model': self.model,
                                    'session': module.SESSION, 'store': self.store}
                params['_over'] = _over(module)
                self._load(_call('trace_' + method, params))

            def emit(self, event, **fields):
                self._run('emit', {'event': event, 'fields': codec.encode(fields)})

            def finish(self, outcome, **fields):
                self._run('finish', {'outcome': codec.encode(outcome), 'fields': codec.encode(fields)})

            def observe(self, phase, message, prose):
                self._run('observe', {'phase': codec.encode(phase), 'message': codec.encode(message),
                                      'prose': codec.encode(prose)})

        RustTrace.__name__ = RustTrace.__qualname__ = 'Trace'
        _CLASSES['Trace'] = RustTrace
    return _CLASSES['Trace']


def _plain_hook(module, params):
    host.encode_args(params)
    params['_over'] = _over(module)
    params['_build'] = build_info(module)


def _store_hook(module, params):
    directory = params['directory']
    params['directory'] = str(Path(directory)) if directory else None
    params['_home'] = str(Path.home())
    params['max_bytes'] = codec.encode(params['max_bytes'])
    params['age'] = codec.encode(params['age'])
    params.pop('clock')


def _isolation_hook(module, params):
    params['_env'] = {name: os.environ.get(name) for name in ('EARENDEL_TEST_ISOLATION', 'EARENDEL_BRIDGE_ALLOW_HOME')}


def _home_result(value):
    home = host.result(value)
    return None if home is None else Path(home)


def _store_result(value, args):
    state = host.result(value)
    return _store_class()(Path(state['directory']), args['max_bytes'], args['age'], args['clock'])


def _trace_hook(module, params):
    params['store'] = params['store'] or module.STORE
    params['body'] = codec.encode(params['body'] or {})
    params['validation_run_id'] = codec.encode(params['validation_run_id'])
    params['_over'] = _over(module)
    params['_build'] = build_info(module)


def _trace_result(value, args):
    state = host.result(value)
    return _trace_class()(state, args['store'] or _module().STORE, args['validation_run_id'])


SPEC = {
    'module': 'runtime_diagnostics',
    'functions': ['clean', 'clean_job_progress', 'identifiers', 'sample', 'Store', 'Trace', 'account_home',
                  'test_isolation'],
    'state': ['SESSION'],
    'handles': True,
    'hooks': {'clean': _plain_hook, 'clean_job_progress': _plain_hook, 'identifiers': _plain_hook,
              'sample': _plain_hook, 'Store': _store_hook, 'Trace': _trace_hook, 'test_isolation': _isolation_hook},
    'results': {'clean': host.result, 'clean_job_progress': host.result, 'identifiers': host.result,
                'sample': host.result, 'Store': _store_result, 'Trace': _trace_result,
                'account_home': _home_result, 'test_isolation': host.result},
    'tests': ['test_runtime_diagnostics', 'test_text_export', 'test_developer_routing', 'test_frontend_integration',
              'test_extended_verification', 'test_portable_verification'],
}
