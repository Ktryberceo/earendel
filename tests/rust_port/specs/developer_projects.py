"""Bridge spec for developer_projects.import_project (host/crates/host/src/developer_projects.rs).

Paths travel as str(path) (a non-Path argument as null: `_absolute` refuses it); the cancel event
as a guarded handle of its `is_set`. The scan limits are the module globals at call time (a test
patches MAX_SCAN_ENTRIES). The tests that patch internals (`os.open`, `os.read`, `_write_file`,
`_publish`, `_check_chain`, `_scan`, `_read_file`) cannot reach the Rust descriptors from Python:
each has a Rust test of the same name (developer_projects/tests.rs, through `Probes`)."""
import importlib.util
from pathlib import Path
import sys

_spec = importlib.util.spec_from_file_location('rust_port_host_resident', Path(__file__).with_name('resident_model.py'))
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)


def _path(value):
    return {'path': str(value)} if isinstance(value, Path) else None


def _hook(module, params):
    params['selected_root'] = _path(params['selected_root'])
    params['destination'] = _path(params['destination'])
    event = params['cancel_event']
    params['cancel_event'] = None if event is None else host.guard(lambda: bool(event.is_set()))


def _result(value):
    raised = value.get('raise')
    if raised and raised.get('kind') == 'ProjectImportError':
        raise sys.modules['developer_projects'].ProjectImportError(raised['args'][0])
    return host.result(value)


SPEC = {
    'module': 'developer_projects',
    'functions': ['import_project'],
    'state': ['MAX_FILES', 'MAX_FILE_BYTES', 'MAX_SOURCE_BYTES', 'MAX_SCAN_ENTRIES'],
    'handles': True,
    'hooks': {'import_project': _hook},
    'results': {'import_project': _result},
    'tests': ['test_developer_projects', 'test_developer_routing'],
}
