"""Bridge spec for rea_adapter (host/crates/host/src/rea_adapter.rs, rea_adapter/py.rs).

Module functions run in Rust; rea_adapter.ReaAdapter becomes a proxy of the Rust adapter
(tests/rust_port/rea/glue.py, installed by tests/rust_port/rea/run_tests.py). ReaError stays the
Python class: Rust answers {"rea_error": [reason, detail]} and the proxy raises it. Bytes cross
as {"__bytes__": base64}.
"""
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rea'))
import glue  # noqa: E402


def _bytes_in(module, params):
    params['data'] = {'__bytes__': base64.b64encode(params['data']).decode()} if isinstance(params.get('data'), bytes) else params.get('data')


def _bytes_out(value):
    return glue.decode(glue.adapter_reply(value))


FUNCTIONS = ['_identity', '_child_pids', '_canonical', '_quote', '_sha']

SPEC = {
    'functions': FUNCTIONS,
    'state': [],
    'handles': True,
    'hooks': {'_sha': _bytes_in},
    'results': {**{name: glue.adapter_reply for name in FUNCTIONS}, '_canonical': _bytes_out},
    'tests': ['test_rea_adapter', 'test_rea_job', 'test_rea_generation_options', 'test_rea_runtime'],
}
