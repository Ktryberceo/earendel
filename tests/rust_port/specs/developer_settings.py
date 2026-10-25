"""Bridge spec for developer_settings (host/crates/host/src/developer_settings.rs). Seams and
guards: see specs/resident_model.py (`path` and resident_model.support_dir may be replaced)."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_host_resident', Path(__file__).with_name('resident_model.py'))
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)


def _hook(module, params):
    over = {}
    host.module_seams(over, module, ('path',))
    host.module_seams(over, module.resident, ('support_dir',))
    params['_over'] = over
    params['_resident'] = host.resident_globals()


SPEC = {
    'module': 'developer_settings',
    'functions': ['path', 'engine'],
    'handles': True,
    'hooks': {'path': _hook, 'engine': _hook},
    'results': {'path': lambda value: Path(host.result(value)), 'engine': host.result},
    'tests': ['test_developer_engine_setting', 'test_developer_runtime', 'test_bench_runner', 'test_developer_brief',
              'test_developer_routing'],
}
