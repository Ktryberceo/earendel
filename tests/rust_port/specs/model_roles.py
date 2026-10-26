"""Bridge spec for model_roles (host/crates/host/src/model_roles.rs).

The module globals the functions read (`CATALOG`, `SPEED_FLOOR`, `GIB`) travel codec-encoded in
`_globals` on every call, so a test that swaps `model_roles.CATALOG` (int `tok_s` keys included)
reaches Rust as Python sees it. `this_mac` reads the two sysctls natively in Rust
(`sysctlbyname`, read only); a test that replaces `subprocess.check_output` is called with
Python's own `sysctl -n NAME` argv instead (resident_model's stdlib seam).
"""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_host_codec_roles', Path(__file__).with_name('developer_context.py'))
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)
_rspec = importlib.util.spec_from_file_location('rust_port_resident_spec_roles', Path(__file__).with_name('resident_model.py'))
resident_spec = importlib.util.module_from_spec(_rspec)
_rspec.loader.exec_module(resident_spec)

GLOBALS = ('CATALOG', 'SPEED_FLOOR', 'GIB')


def _hook(module, params):
    for key in list(params):
        params[key] = codec.encode(params[key])
    params['_globals'] = {name: codec.encode(getattr(module, name)) for name in GLOBALS}
    over = {}
    resident_spec.stdlib_seams(over, names=('check_output',))
    params['_over'] = over


FUNCTIONS = ['gpu_budget_gib', 'memory_class', 'speed', 'recommend', 'this_mac']

SPEC = {
    'module': 'model_roles',
    'functions': FUNCTIONS,
    'handles': True,
    'hooks': {name: _hook for name in FUNCTIONS},
    'results': {name: resident_spec.result for name in FUNCTIONS},
    'tests': ['test_model_roles'],
}
