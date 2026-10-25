"""Bridge spec for developer_agents' functions (host/crates/job/src/developer_agents.rs).

Paths travel as `os.fspath` (a `str` argument exactly as given: `str(workdir)` keeps it) and,
like the model and the prompt, through the job codec (tests/rust_port/jobs/adapter.py), so a
`str` with surrogate escapes survives. `ModelProxy` and `ExternalAgentJob` are proxy classes
(tests/rust_port/sessions/agents_proxy.py), installed by tests/rust_port/sessions/run_tests.py
--agents, which runs the test modules listed here.
"""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'jobs'))
import adapter as ad  # noqa: E402

_CODEC = ad.Codec()
PATHS = ('binary', 'workdir', 'agent_home')


def _hook(module, params):
    for key, value in list(params.items()):
        if key in PATHS and isinstance(value, os.PathLike):
            value = os.fspath(value)
        if key == 'readable':
            value = [os.fspath(item) for item in value]
        params[key] = _CODEC.encode(value)


def _result(value):
    return ad.result(_CODEC, value)


SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'module': 'developer_agents',
    'functions': ['agent_command', 'sandbox_profile', 'remaining_processes'],
    'handles': True,
    'hooks': {name: _hook for name in ('agent_command', 'sandbox_profile', 'remaining_processes')},
    'results': {name: _result for name in ('agent_command', 'sandbox_profile', 'remaining_processes')},
    'tests': ['test_developer_agents'],
}
