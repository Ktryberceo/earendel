"""Bridge spec for rea_contract (host/crates/core/src/rea_contract.rs).

Rust answers {"result": v} or {"raise": [kind, message]}; `unwrap` raises the same built-in
exception (ValueError carries the host reason). Bytes cross the bridge as {"__bytes__": base64}:
raw_records on the way in, the ZIP payload and `_json` on the way out. `read_fn` travels as a
handle behind a reader that answers bytes the same way; an exception it raises is kept and
re-raised unchanged. `validate_evidence` returns the caller's own record (identity, as Python),
and `validate_explanation` writes the published range provenance into the caller's dict.
"""
import base64
import builtins
import threading

_LAST = threading.local()


def _bytes(value):
    return {'__bytes__': base64.b64encode(value).decode('ascii')} if isinstance(value, bytes) else value


def _unbytes(value):
    return base64.b64decode(value['__bytes__'])


class Reader:
    """`read_fn` for Rust: bytes as base64, anything else as None, exceptions kept."""

    def __init__(self, function):
        self.function, self.error = function, None

    def __call__(self, path):
        try:
            raw = self.function(path)
        except BaseException as error:  # noqa: BLE001 - re-raised unchanged by the converter
            self.error = error
            raise
        return _bytes(raw) if isinstance(raw, bytes) else None


def unwrap(value):
    reader, _LAST.reader = getattr(_LAST, 'reader', None), None
    if 'raise' in value:
        kind, message = value['raise']
        if reader is not None and reader.error is not None:
            raise reader.error
        cls = getattr(builtins, kind, None)
        if not (isinstance(cls, type) and issubclass(cls, BaseException)):
            cls = RuntimeError
        raise cls(message) if message or kind == 'ValueError' else cls()
    return value['result']


def _reader_hook(module, params):
    _LAST.reader = params['read_fn'] = Reader(params['read_fn'])


def _export_hook(module, params):
    raw = params.get('raw_records')
    if isinstance(raw, dict) and all(isinstance(k, str) for k in raw):
        params['raw_records'] = {k: _bytes(v) for k, v in raw.items()}


def _identity(value, arguments):
    unwrap(value)
    return arguments['record']


def _explanation(value, arguments):
    result = unwrap(value)
    if value.get('range_provenance') is not None:
        arguments['range_provenance'].update(value['range_provenance'])
    return result


def _export(value):
    result = unwrap(value)
    result['payload'] = _unbytes(result['payload'])
    return result


def _json_bytes(value):
    return _unbytes(unwrap(value))


FUNCTIONS = ['validate_evidence', '_records', '_graph', '_path', '_json', '_inert', 'seed_candidates',
             'seed_schema', 'source_citations', 'semantic_review_projection', 'explanation_schema',
             'validate_explanation', 'explanation_review_schema', 'validate_explanation_review',
             'named_explanation_review_schema', 'validate_named_explanation_review', 'validate_claims',
             'export_report']

SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': FUNCTIONS,
    'state': ['MAX_RECORD_BYTES', 'MAX_RECORDS_BYTES', 'MAX_ZIP_BYTES'],
    'handles': True,
    'hooks': {'source_citations': _reader_hook, 'export_report': _export_hook},
    'results': {**{name: unwrap for name in FUNCTIONS},
                'validate_evidence': _identity, 'validate_explanation': _explanation,
                'export_report': _export, '_json': _json_bytes},
    'tests': ['test_rea_contract', 'test_rea_job', 'test_rea_generation_options', 'test_rea_runtime'],
}
