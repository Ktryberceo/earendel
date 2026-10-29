"""Differential: the engine choice and the job class developer_job_class builds, Python vs Rust.

    python3.12 -B tests/rust_port/runtime/engine_diff.py

For every combination of the app's engine setting, the contract's migration/read-only flags and
the Heavy inventory (installed, absent, failing, odd shapes), compares the class Python's
`developer_job_class` returns with
- Rust's native job class (`JobChoice::class()`: kind and class attributes of earendel-job), and
- the class the Rust port hands back through the bridge (runtime_glue builds it from the choice).
Compared: the class name, tool loop / review v2 kind, brief_first, acceptance_first, shell,
review_v2_model, review_v2_thinking, and that a "plan" choice returns the module's very
DeveloperJob object. No model, network or app.
"""
import itertools
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (ROOT / 'tests', ROOT / 'scripts', HERE.parent, HERE.parent / 'jobs', HERE):
    sys.path.insert(0, os.fspath(path))
os.environ.setdefault('EARENDEL_AGENT_OFF', '1')

import runtime_glue  # noqa: E402

runtime_glue.install()
import developer_runtime as runtime  # noqa: E402
import developer_settings  # noqa: E402
from developer_review_v2 import ReviewV2Mixin  # noqa: E402
from developer_tools import ToolLoopJob  # noqa: E402

HEAVY = runtime.heavy_model.MODEL
ENGINES = ['plan', 'tools', 'goose', '']
CONTRACTS = [{'runtime': 'python', 'request': 'x'},
             {'runtime': 'rust', 'request': 'x', 'needs_migration': True},
             {'runtime': 'node', 'request': 'x', 'source_readonly': True},
             {'runtime': 'node', 'request': 'x', 'needs_migration': 1, 'source_readonly': 'yes'},
             {'runtime': 'rust', 'request': 'x', 'needs_migration': False, 'source_readonly': None}]


def inventories():
    def failing():
        raise OSError('ollama unavailable')

    def broken():
        raise RuntimeError('unexpected')
    return [('heavy', lambda: {HEAVY: {}}), ('empty', lambda: {}), ('other', lambda: {'qwen3.5:9b': {}}),
            ('oserror', failing), ('runtime_error', broken), ('list', lambda: [HEAVY]), ('none', lambda: None)]


def describe(cls):
    return {'name': cls.__name__, 'tool_loop': issubclass(cls, ToolLoopJob), 'review_v2': issubclass(cls, ReviewV2Mixin),
            'brief_first': bool(getattr(cls, 'brief_first', False)), 'acceptance_first': bool(getattr(cls, 'acceptance_first', False)),
            'contract_first': bool(getattr(cls, 'contract_first', False)),
            'shell': bool(getattr(cls, 'shell', True)), 'review_v2_model': getattr(cls, 'review_v2_model', None),
            'review_v2_thinking': getattr(cls, 'review_v2_thinking', True)}


def main():
    python_choice = runtime.developer_job_class.__wrapped_python__
    cases = differences = 0
    for engine, contract, (label, inventory) in itertools.product(ENGINES, CONTRACTS, inventories()):
        developer_settings.engine = lambda engine=engine: engine
        runtime.heavy_model.inventory = inventory
        cases += 1
        expected_class = python_choice(contract)
        expected = describe(expected_class)
        native = runtime_glue._rust_sync('_native_job_class', {'contract': contract}, {})
        bridged_class = runtime.developer_job_class(contract)
        bridged = describe(bridged_class)
        problems = []
        if native != expected:
            problems.append(f'native {native} != python {expected}')
        if bridged != expected:
            problems.append(f'bridged {bridged} != python {expected}')
        if (expected_class is runtime.DeveloperJob) != (bridged_class is runtime.DeveloperJob):
            problems.append('DeveloperJob identity differs')
        if problems:
            differences += 1
            print(engine, contract, label, *problems, sep='\n   ')
    print(f'{cases} cases, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
