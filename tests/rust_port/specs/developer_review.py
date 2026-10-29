"""Bridge spec for developer_review (transport helpers: specs/developer_context.py).

developer_jobs constants are read at call time (tests patch them), as the Python functions do.
validate_review's `validator` is a Python callable: the hook runs it first, exactly where the
Python function calls it, then Rust applies the review-only boundary.
"""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_transport_review', Path(__file__).with_name('developer_context.py'))
transport = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transport)


def jobs():
    import developer_jobs as j
    return {'context_bytes': j.CONTEXT_BYTES, 'node_preview_spec': j.NODE_PREVIEW_SPEC,
            'sqlite_migration_spec': j.SQLITE_MIGRATION_SPEC,
            'compact_node_preview_spec': j.COMPACT_NODE_PREVIEW_SPEC,
            'compact_sqlite_migration_spec': j.COMPACT_SQLITE_MIGRATION_SPEC}


def _contracts(module, params):
    transport.hook(True)(module, params)
    params['_jobs'] = jobs()


def _schema(module, params):
    if params['plan_schema'] is None:
        from developer_jobs import PLAN_SCHEMA
        params['plan_schema'] = PLAN_SCHEMA
    transport.hook()(module, params)


def _validate(module, params):
    validator = params.pop('validator')
    if validator is None:
        from developer_jobs import validate_plan
        validator = validate_plan
    validator(params['value'])
    transport.hook()(module, params)


FUNCTIONS = ['review_schema', 'build_review_messages', '_render_messages', 'with_reconsideration',
             '_claim_excerpt', '_render_reconsideration_fallback', 'validate_review']

SPEC = {
    'functions': FUNCTIONS,
    'state': [],
    'hooks': {'review_schema': _schema, 'validate_review': _validate, '_claim_excerpt': transport.hook(),
              **{name: _contracts for name in ('build_review_messages', '_render_messages', 'with_reconsideration',
                                               '_render_reconsideration_fallback')}},
    'results': {name: transport.result for name in FUNCTIONS},
    'tests': ['test_developer_review', 'test_developer_review_flow', 'test_developer_context_feedback',
              'test_developer_large_context', 'test_developer_jobs', 'test_developer_migration_contract',
              'test_developer_transport', 'test_review_loop_breakers', 'test_developer_review_v2'],
}
