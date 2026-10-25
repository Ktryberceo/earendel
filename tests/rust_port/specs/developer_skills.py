"""Bridge spec for developer_skills (transport helpers: specs/developer_context.py)."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_transport_skills', Path(__file__).with_name('developer_context.py'))
transport = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transport)


def _skills_params(module, params):
    transport.hook()(module, params)
    # SKILLS_DIR is read at call time, as the Python functions do.
    params['_skills_dir'] = str(module.SKILLS_DIR)


def _index(value):
    return [tuple(row) for row in transport.result(value)]


SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': ['index', 'read'],
    'state': [],
    'hooks': {'index': _skills_params, 'read': _skills_params},
    'results': {'index': _index, 'read': transport.result},
    'tests': ['test_developer_skills', 'test_developer_jobs'],
}
