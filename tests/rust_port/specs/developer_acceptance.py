"""Bridge spec for developer_acceptance (callable arguments: tests/rust_port/job_handles.py).

The job's workspace reaches Rust as a guarded handle; so does developer_workspace.Workspace
(imported at call time, as run_oracle does), from which Rust opens the oracle's own jailed
workspace. `cancel_event` travels as a handle and comes back to run_command unchanged.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import job_handles as jh  # noqa: E402


def _encode(module, params):
    for key in list(params):
        params[key] = jh.seq(params[key])


def _workspace_class():
    from developer_workspace import Workspace
    return jh.Guard(Workspace)


def _run_oracle(module, params):
    params['spec'] = jh.seq(params['spec'])
    params['_workspace_class'] = _workspace_class()


def _run_program(module, params):
    params['workspace'] = jh.Guard(params['workspace'])
    for key in ('spec', 'args', 'stdin'):
        params[key] = jh.seq(params[key])


def _check(module, params):
    params['workspace'] = jh.Guard(params['workspace'])
    params['spec'] = jh.seq(params['spec'])
    params['_workspace_class'] = _workspace_class()


PURE = ['_text', 'normalize', 'program_argv', 'input_file_args', '_shown', '_cut', 'validate_spec', 'spec_messages', 'source_fingerprint']
FUNCTIONS = PURE + ['run_oracle', 'run_program', 'check']

SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': FUNCTIONS,
    'state': [],
    'handles': True,
    'hooks': {**{name: _encode for name in PURE}, 'run_oracle': _run_oracle, 'run_program': _run_program, 'check': _check},
    'results': {name: jh.result for name in FUNCTIONS},
    'tests': ['test_developer_acceptance', 'test_acceptance_evidence', 'test_developer_real_input', 'test_developer_engine_setting', 'test_bench_runner'],
}
