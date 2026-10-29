"""Bridge spec for developer_review_v2 (callable arguments: tests/rust_port/job_handles.py).

`generate` reaches Rust as a guarded handle. Rust names the schema of each step; the hook hands
it the module's own schema objects (read at call time, as the Python function reads them) and
validators that run Rust's `_check`, so a fake generate sees exactly what it sees from Python.
`validator_for` and `ollama_generate` return callables: their results become Python callables
that call Rust (`_check`, and `developer_review_v2.generate` for one bounded generation).
ReviewV2Mixin and with_review_v2 are job-class code, left to the tool-loop port.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import job_handles as jh  # noqa: E402

SCHEMAS = ('EXTRACT_SCHEMA', 'TRACE_SCHEMA', 'MISMATCH_SCHEMA', 'JUDGE_SCHEMA')


def _encode(module, params):
    for key in list(params):
        params[key] = jh.seq(params[key])


def _check(module, params):
    for key in list(params):
        params[key] = jh.transport.encode(params[key])


def _validator(module, name):
    return lambda value: jh.rust_check(value, getattr(module, name))


def _review(module, params):
    params['generate'] = jh.Guard(params['generate'])
    params['_schemas'] = {name: jh.Opaque(getattr(module, name)) for name in SCHEMAS}
    params['_validators'] = {name: _validator(module, name) for name in SCHEMAS}


def _validator_for(value, arguments):
    schema = arguments['schema']
    return lambda value: jh.rust_check(value, schema)


def _ollama_generate(config):
    async def generate(messages, schema, validator, timeout, thinking, step='check'):
        params = {**config, 'chat': jh.Guard(config['chat']), 'messages': messages, 'schema': jh.Opaque(schema),
                  'validator': jh.Guard(validator), 'timeout': timeout, 'thinking': thinking, 'step': step}
        return tuple(await jh.call_async('developer_review_v2.generate', params))
    return generate


PURE = ['_text', 'quote_found', 'fingerprint', 'check_view', 'brief_block', 'render_context', 'numbered',
        'extract_messages', 'trace_messages', 'check_messages', '_words', 'distinct_problems', 'passed_tests',
        'contradicts_checks', 'traced_count', 'merge_traces']
FUNCTIONS = PURE + ['_check', 'validator_for', 'run_review_v2', 'ollama_generate']

SPEC = {
    'functions': FUNCTIONS,
    'state': [],
    'handles': True,
    'hooks': {**{name: _encode for name in PURE}, '_check': _check, 'run_review_v2': _review},
    'results': {**{name: jh.result for name in PURE + ['_check', 'run_review_v2']},
                'validator_for': _validator_for, 'ollama_generate': lambda value: _ollama_generate(jh.result(value))},
    'tests': ['test_developer_review_v2', 'test_review_loop_breakers', 'test_developer_brief', 'test_acceptance_evidence',
              'test_developer_real_input', 'test_developer_engine_setting', 'test_developer_memory', 'test_bench_runner',
              'test_developer_routing'],
}
