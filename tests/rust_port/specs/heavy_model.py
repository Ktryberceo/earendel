"""Bridge spec for heavy_model (host/crates/host/src/heavy_model.rs). Seams and guards: see
specs/resident_model.py. `ownership()` returns a context manager whose __enter__ takes the
`flock` in Rust (`heavy_model.ownership_enter`) and whose __exit__ releases it, so a Python child
process and the Rust bridge contend for the same lock file as two Python processes would."""
import importlib.util
from pathlib import Path
import sys

_spec = importlib.util.spec_from_file_location('rust_port_host_resident', Path(__file__).with_name('resident_model.py'))
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge  # noqa: E402

SEAMS = ('directory', 'inventory', 'read_state', 'write_state', 'busy', 'disk_location', 'download_metadata')
FUNCTIONS = ['directory', 'inventory', 'read_state', 'write_state', 'ownership', 'busy', 'disk_location',
             'download_metadata', 'status']


def _hook(module, params):
    over = {}
    host.module_seams(over, module, SEAMS)
    host.module_seams(over, module.resident, ('support_dir', 'loaded_names'))
    host.stdlib_seams(over, ('urlopen', 'disk_usage'))
    host.encode_args(params)
    params['_over'] = over
    params['_resident'] = host.resident_globals()
    host.remember_params(params)


class _Ownership:
    """`with heavy_model.ownership():` (a generator context manager yielding None)."""

    def __init__(self, params):
        self.params, self.id = params, None

    def __enter__(self):
        self.id = host.result(bridge.shared().call('heavy_model.ownership_enter', self.params))
        return None

    def __exit__(self, *exc):
        bridge.shared().call('heavy_model.ownership_exit', {'id': self.id})
        return False


def _ownership_result(value):
    host.result(value)
    return _Ownership(host.last_params())


def _path_result(value):
    return Path(host.result(value))


SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'module': 'heavy_model',
    'functions': FUNCTIONS,
    'state': ['MODEL', 'MANIFEST_URL', 'RESERVE_BYTES'],
    'handles': True,
    'hooks': {name: _hook for name in FUNCTIONS},
    'results': {**{name: host.result for name in FUNCTIONS}, 'ownership': _ownership_result,
                'directory': _path_result, 'disk_location': _path_result},
    'tests': ['test_heavy_discovery', 'test_developer_engine_setting', 'test_bench_runner', 'test_developer_brief'],
}
