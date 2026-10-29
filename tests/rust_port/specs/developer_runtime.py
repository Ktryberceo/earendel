"""Bridge spec for developer_runtime (host/crates/host/src/developer_runtime.rs and developer_runtime/).

Every function of scripts/developer_runtime.py and its LiveView class run in Rust through
tests/rust_port/runtime/runtime_glue.py, installed by tests/rust_port/runtime/run_tests.py (the shim's
generic proxy cannot carry what these functions need: the caller's task for
`asyncio.current_task()`, turn dicts by reference, once-only cancellation at the next await, the
module's own `asyncio.timeout`). `functions` is therefore empty here; `runtime_functions` names
what the glue replaces, `tests` the unchanged modules that must pass with it.
"""

SPEC = {
    'functions': [],
    'runtime_functions': ['project_request', 'is_rea', 'private_write', 'record_failure', 'desktop_copy',
                          'support_receipt', 'review_receipt', 'project_continuation', 'job_receipt',
                          'migration_notice', 'ancestor_project', 'publication_remaining', 'delivery_headline',
                          'incomplete_text', '_activity_identity', 'finish_owned', 'review_model',
                          'developer_job_class', 'learn_after_job', 'yield_learning', 'pending_clarification', 'stop_owned', 'active_context',
                          'post_live', 'event', 'upload', 'terminal_message', 'publish_incomplete_sources',
                          'release_activity', 'finish_lifecycle', 'add_attachments', 'run_owned', 'dispatch',
                          '_dispatch', '_admit', 'LiveView', 'live_line', 'with_steps',
                          'step_blocks', 'delivery_text', 'shell_path'],
    'runner': 'tests/rust_port/runtime/run_tests.py',
    'tests': ['test_developer_runtime', 'test_developer_admission', 'test_developer_live_view',
              'test_developer_engine_setting', 'test_developer_brief', 'test_developer_migration_runtime',
              'test_developer_real_input', 'test_developer_review_flow', 'test_developer_routing',
              'test_developer_sessions', 'test_developer_data_sessions', 'test_bench_runner',
              'test_rea_runtime', 'test_rea_job', 'test_rea_generation_options'],
}
