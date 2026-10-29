"""Bridge spec for developer_context, plus the Python-value transport the job-core specs share.

JSON cannot carry every Python value these functions receive and must reject exactly as Python
does (bytes, tuples, lone surrogates, inf/NaN, non-str keys), nor the exceptions they raise.
`encode` tags such values as {'\\0py': kind, ...}; the Rust side (developer_context::pyobj)
returns results the same way and raised exceptions as {'\\0raise': kind, ...}, which `result`
turns back into the Python objects and exceptions. Constants of modules not ported yet
(developer_workspace, developer_jobs) are read at call time, as the Python functions do.
"""
import json
import math

PY, RAISE = '\0py', '\0raise'


def encode(value):
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else {PY: 'float', 'repr': repr(value)}
    if isinstance(value, str):
        try:
            value.encode('utf-8')
            return value
        except UnicodeError:
            return {PY: 'str', 'units': [ord(c) for c in value]}
    if isinstance(value, list):
        return [encode(item) for item in value]
    if isinstance(value, tuple):
        return {PY: 'tuple', 'items': [encode(item) for item in value]}
    if isinstance(value, dict):
        plain = all(type(key) is str and encode(key) is key and key not in (PY, RAISE) for key in value)
        if plain:
            return {key: encode(item) for key, item in value.items()}
        return {PY: 'dict', 'items': [[encode(key), encode(item)] for key, item in value.items()]}
    if isinstance(value, (bytes, bytearray)):
        return {PY: type(value).__name__, 'hex': bytes(value).hex()}
    return {PY: 'object', 'type': type(value).__name__, 'repr': repr(value)}


def _tagged(value):
    # Iterative: replies may nest deeper than Python's recursion limit.
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if PY in item:
                return True
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return False


def decode(value):
    if not _tagged(value):
        return value
    return _decode(value)


def _decode(value):
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if not isinstance(value, dict):
        return value
    kind = value.get(PY)
    if kind is None:
        return {key: _decode(item) for key, item in value.items()}
    if kind == 'str':
        return ''.join(map(chr, value['units']))
    if kind == 'float':
        return float(value['repr'])
    if kind == 'tuple':
        return tuple(_decode(item) for item in value['items'])
    if kind == 'dict':
        return {_decode(key): _decode(item) for key, item in value['items']}
    if kind == 'bytes':
        return bytes.fromhex(value['hex'])
    if kind == 'bytearray':
        return bytearray.fromhex(value['hex'])
    raise TypeError(f'the bridge cannot rebuild a {value.get("type")} object')


_ERRORS = {'ValueError': ValueError, 'TypeError': TypeError, 'RecursionError': RecursionError,
           'KeyError': KeyError, 'AttributeError': AttributeError}


def result(value):
    if isinstance(value, dict) and RAISE in value:
        kind = value[RAISE]
        if kind == 'JSONDecodeError':
            raise json.JSONDecodeError(value['msg'], decode(value['doc']), value['pos'])
        if kind == 'UnicodeDecodeError':
            raise UnicodeDecodeError(value['encoding'], bytes.fromhex(value['object']),
                                     value['start'], value['end'], value['msg'])
        raise _ERRORS[kind](value['msg'])
    return decode(value)


def workspace():
    import developer_workspace as w
    return {'max_files': w.MAX_FILES, 'max_file_bytes': w.MAX_FILE_BYTES, 'max_source_bytes': w.MAX_SOURCE_BYTES,
            'internal': sorted(w._INTERNAL), 'secret_names': sorted(w._SECRET_NAMES),
            'secret_suffixes': sorted(w._SECRET_SUFFIXES)}


def hook(with_workspace=False):
    def apply(module, params):
        for key in list(params):
            params[key] = encode(params[key])
        if with_workspace:
            params['_workspace'] = workspace()
    return apply


FUNCTIONS = ['framed_context', 'decode_context', 'context_size']

SPEC = {
    'functions': FUNCTIONS,
    'state': [],
    'hooks': {'framed_context': hook(True), 'decode_context': hook(True), 'context_size': hook()},
    'results': {name: result for name in FUNCTIONS},
    'tests': ['test_developer_context_codec', 'test_developer_context_feedback', 'test_developer_large_context',
              'test_developer_review', 'test_developer_review_flow', 'test_developer_jobs',
              'test_developer_migration_contract', 'test_developer_transport', 'test_review_loop_breakers',
              'test_developer_brief', 'test_developer_engine_setting', 'test_developer_routing',
              'test_developer_review_v2'],
}
