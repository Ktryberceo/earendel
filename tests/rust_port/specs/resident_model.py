"""Bridge spec for resident_model (host/crates/host/src/resident_model.rs), plus the helpers the
host-leaf specs share (heavy_model, developer_settings, chat_context, literal_input,
runtime_diagnostics).

The Rust module does its own I/O (HTTP to Ollama, sysctl/vm_stat/pgrep, files, flock). The
unchanged Python tests replace some of it: a module function (`patch.object(resident,
'loaded_names')`), or a stdlib function the module calls (`urllib.request.urlopen`,
`subprocess.check_output`, `subprocess.run`, `time.sleep`, `shutil.disk_usage`). The hook looks
at what is installed at call time: a function that is not the Rust proxy (or a stdlib function
that is not the original) travels as a guarded handle under `_over`, and Rust calls it where
Python would; everything else runs natively in Rust. The guard returns the callee's exception as
data, so Rust sees its class hierarchy and the converter raises the very same object again.

Bridge guards (resident_model/io.rs): no request to port 11434 or a non-loopback host, no
`docker`, never the real `~/Library/Application Support/Earendel` (run with HOME=<scratch>).
"""
import builtins
import http.client
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_host_codec', Path(__file__).with_name('developer_context.py'))
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)

REAL = {'urlopen': urllib.request.urlopen, 'check_output': subprocess.check_output, 'run': subprocess.run,
        'sleep': time.sleep, 'disk_usage': shutil.disk_usage}
_LAST = threading.local()


def ours(function):
    return hasattr(function, '__wrapped_python__')


def _bytes(value):
    if isinstance(value, str):
        value = value.encode('utf-8')
    return bytes(value).hex()


def guard(function, out=None):
    """A callable for Rust: {'ok': result} or the exception as data (the object, its classes)."""
    def call(*args):
        try:
            value = function(*args)
            return {'ok': out(value) if out else codec.encode(value)}
        except Exception as error:  # noqa: BLE001 - handed to Rust, raised again by the converter
            return {'raise': error, 'mro': [c.__name__ for c in type(error).__mro__],
                    'message': str(error), 'errno': getattr(error, 'errno', None)}
    return call


def _urlopen(request):
    data = bytes.fromhex(request['data']) if request['data'] is not None else None
    if request['as_request']:
        target = urllib.request.Request(request['url'], data=data, headers=dict(request['headers']),
                                        method=request['method'])
    else:
        target = request['url']
    with urllib.request.urlopen(target, timeout=request['timeout']) as response:
        body = response.read(request['read_limit']) if request['read_limit'] is not None else response.read()
    return _bytes(body)


def _check_output(argv, text, timeout):
    kwargs = {'text': True, 'timeout': timeout} if text else {'timeout': timeout}
    return _bytes(subprocess.check_output(argv, **kwargs))


def _run(argv, input_hex, timeout):
    kwargs = {}
    if input_hex is not None:
        kwargs['input'] = bytes.fromhex(input_hex)
    kwargs['capture_output'] = True
    if timeout is not None:
        kwargs['timeout'] = timeout
    done = subprocess.run(argv, **kwargs)
    return {'returncode': done.returncode, 'stdout': _bytes(done.stdout or b''), 'stderr': _bytes(done.stderr or b'')}


def stdlib_seams(over, names=('urlopen', 'check_output', 'run', 'sleep', 'disk_usage')):
    current = {'urlopen': lambda: urllib.request.urlopen, 'check_output': lambda: subprocess.check_output,
               'run': lambda: subprocess.run, 'sleep': lambda: time.sleep, 'disk_usage': lambda: shutil.disk_usage}
    calls = {'urlopen': guard(_urlopen, out=lambda v: v), 'check_output': guard(_check_output, out=lambda v: v),
             'run': guard(_run, out=lambda v: v), 'sleep': guard(lambda s: time.sleep(s)),
             'disk_usage': guard(lambda p: shutil.disk_usage(p).free)}
    for name in names:
        if current[name]() is not REAL[name]:
            over[name] = calls[name]


def _path(value):
    return str(value)


OUT = {'support_dir': _path, 'state_path': _path, 'log_path': _path, 'path': _path, 'directory': _path,
       'disk_location': _path, 'loaded_names': lambda v: codec.encode(list(v))}


def module_seams(over, module, names):
    """Module functions replaced by the test (anything that is not the Rust proxy)."""
    for name in names:
        function = getattr(module, name)
        if not ours(function):
            over[name] = guard(function, out=OUT.get(name))


RESIDENT_STATE = ('OLLAMA_URL', 'CHAT_MODELS', 'DEFAULT_MODEL', 'NUM_CTX', 'MODEL_NUM_CTX', 'HOLD_SECONDS')
RESIDENT_SEAMS = ('support_dir', 'state_path', 'log_path', 'record', 'remember', 'remembered', 'post', 'warm',
                  'soften', 'loaded_names', 'dual_residency', 'window_open')


def resident_globals():
    resident = sys.modules['resident_model']
    return {name: codec.encode(getattr(resident, name)) for name in RESIDENT_STATE}


def encode_args(params):
    for key in list(params):
        if not key.startswith('_'):
            params[key] = codec.encode(params[key])


_OS_ERRORS = {'FileNotFoundError', 'FileExistsError', 'NotADirectoryError', 'IsADirectoryError', 'PermissionError',
              'BlockingIOError', 'InterruptedError', 'ConnectionRefusedError', 'ConnectionResetError',
              'ConnectionAbortedError', 'BrokenPipeError', 'TimeoutError', 'ProcessLookupError',
              'ChildProcessError', 'OSError'}


def build(spec):
    """The Python exception a Rust raise specification describes."""
    if spec.get('object') is not None:
        return spec['object']
    kind, args = spec['kind'], spec.get('args') or []
    if kind == 'HTTPError':
        h = spec['http']
        return urllib.error.HTTPError(h['url'], h['code'], h['msg'], None, io.BytesIO(bytes.fromhex(h['body'])))
    if kind == 'URLError':
        reason = spec.get('reason')
        return urllib.error.URLError(build(reason) if isinstance(reason, dict) else spec['message'])
    if kind == 'RemoteDisconnected':
        return http.client.RemoteDisconnected(spec['message'])
    if kind in ('BadStatusLine', 'IncompleteRead'):
        return http.client.HTTPException(spec['message'])
    if kind == 'gaierror':
        import socket
        return socket.gaierror(spec.get('errno'), spec['message'])
    if kind in _OS_ERRORS and spec.get('errno') is not None:
        extra = [spec['filename']] if spec.get('filename') is not None else []
        return getattr(builtins, kind)(spec['errno'], spec.get('strerror'), *extra)
    if kind == 'JSONDecodeError':
        return json.JSONDecodeError(spec['message'], '', 0)
    if kind == 'UnicodeDecodeError':
        return UnicodeDecodeError('utf-8', b'', 0, 1, spec['message'])
    if kind == 'CalledProcessError':
        return subprocess.CalledProcessError(1, args)
    if kind == 'TimeoutExpired':
        return subprocess.TimeoutExpired(args[0] if args else '', args[1] if len(args) > 1 else 0)
    cls = getattr(builtins, kind, None)
    if not (isinstance(cls, type) and issubclass(cls, BaseException)):
        cls = RuntimeError
    return cls(*args)


def result(value):
    if 'raise' in value:
        raise build(value['raise'])
    return codec.decode(value['result'])


def remember_params(params):
    """The hook's parameters, for converters that call Rust again (context managers)."""
    _LAST.params = params


def last_params():
    return getattr(_LAST, 'params', {})


def _hook(module, params):
    over = {}
    module_seams(over, module, RESIDENT_SEAMS)
    stdlib_seams(over)
    encode_args(params)
    params['_over'] = over


def _path_result(value):
    return Path(result(value))


def _check_result(value):
    result(value)
    print('ok')


FUNCTIONS = ['support_dir', 'state_path', 'log_path', 'record', 'remember', 'remembered', 'others', 'post', 'warm',
             'touch', 'soften', 'loaded_names', 'dual_residency', 'note', 'window_open', 'ensure_resident', 'hold', 'check']

SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'module': 'resident_model',
    'functions': FUNCTIONS,
    'state': list(RESIDENT_STATE),
    'handles': True,
    'hooks': {name: _hook for name in FUNCTIONS},
    'results': {**{name: result for name in FUNCTIONS}, 'support_dir': _path_result, 'state_path': _path_result,
                'log_path': _path_result, 'check': _check_result},
    'tests': ['test_model_preparation', 'test_heavy_discovery'],
}
