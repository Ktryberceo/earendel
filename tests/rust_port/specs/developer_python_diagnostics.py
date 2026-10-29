"""Bridge spec for developer_python_diagnostics (transport helpers: specs/developer_context.py)."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_transport_diagnostics', Path(__file__).with_name('developer_context.py'))
transport = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transport)


def _summary_params(module, params):
    # The Python function only ever uses str(workspace_root) (callers pass a Path).
    if params.get('workspace_root') is not None:
        params['workspace_root'] = str(params['workspace_root'])
    transport.hook()(module, params)


SPEC = {
    'functions': ['python_traceback_summary'],
    'state': [],
    'hooks': {'python_traceback_summary': _summary_params},
    'results': {'python_traceback_summary': transport.result},
    'tests': ['test_developer_python_diagnostics', 'test_developer_jobs', 'test_developer_review_flow',
              'test_developer_context_feedback'],
}
