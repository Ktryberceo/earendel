"""Bridge spec for rea_job (host/crates/job/src/rea_job.rs, rea_job/py.rs).

The module functions run in Rust; rea_job.ReaJob becomes a proxy of the Rust job
(tests/rust_port/rea/glue.py, installed by tests/rust_port/rea/run_tests.py, which every
unchanged test module of this spec needs). run_owned keeps the turn dict, the loop and
developer_runtime in Python behind glue.RuntimeRef; every branch of it runs in Rust.
Rust answers {"result": v}, {"raise": [kind, message]} or {"raise_ref": exception}; tuples come
back as lists and are rebuilt.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rea'))
import glue  # noqa: E402


def _tuple(value):
    return tuple(glue.unwrap(value))


FUNCTIONS = ['explanation_review_instructions', 'explanation_review_user_content', 'aggregate_explanation_schema',
             'aggregate_explanation_instructions', 'aggregate_explanation_user_content', 'error_text', '_json',
             'skill_instructions', 'model_identity', 'explanation_source_selection', 'explanation_review_sources',
             'explanation_caller_sources', 'explanation_disk_sources', 'explanation_context',
             'explanation_user_content', 'run_owned']

SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': FUNCTIONS,
    'state': [],
    'handles': True,
    'hooks': {'run_owned': glue.run_owned_hook},
    'results': {**{name: glue.unwrap for name in FUNCTIONS},
                'skill_instructions': _tuple, 'explanation_review_sources': _tuple,
                'explanation_caller_sources': _tuple, 'explanation_disk_sources': _tuple},
    'tests': ['test_rea_job', 'test_rea_generation_options', 'test_rea_runtime'],
}
