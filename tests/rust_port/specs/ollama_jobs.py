"""Bridge spec for developer_jobs' plan engine transport: generate_plan in Rust
(host/crates/job/src/ollama.rs, prefix `ollama`); generate_structured and generate_review call it.

Rust builds the request, streams and decodes the reply and parses its JSON. The plan schema and
the validators belong to the plan modules, not to the transport: Rust asks for the schema
(`_schema`) and hands the parsed value to `_finish`, which runs `validate_plan`/`validate_review`
or the caller's `response_validator` here and returns the result or the exception as an object
Rust passes back unchanged (helpers in specs/ollama_tools.py).
"""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_ollama_tools', Path(__file__).with_name('ollama_tools.py'))
tools = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tools)
codec, Opaque, flags = tools.codec, tools.Opaque, tools.flags


def _plan_hook(module, params):
    profile, validator, messages = params['response_profile'], params['response_validator'], params['messages']
    params['_validator'] = 'none' if validator is None else 'callable' if callable(validator) else 'other'
    params['response_validator'] = None

    def schema(kind):
        try:
            value = (module.review_schema(module.PLAN_SCHEMA) if kind == 'review'
                     else module.plan_schema_for_messages(messages))
        except Exception as error:  # noqa: BLE001 - raised again by Rust
            return flags(error)
        return {'ok': codec.encode(value)}

    def finish(value, migration_allowed):
        value = codec.decode(value)
        try:
            if profile == 'structured':
                try:
                    validated = validator(value)
                except ValueError as error:
                    error.response_value = value
                    raise
                return {'ok': Opaque(validated)}
            plan = module.validate_plan(value, migration_allowed=migration_allowed)
            if profile == 'review':
                module.validate_review(plan, validator=module.validate_plan)
            return {'ok': Opaque(plan)}
        except Exception as error:  # noqa: BLE001 - raised again by Rust
            return flags(error)

    params['_schema'], params['_finish'] = schema, finish
    tools.json_params(params, ('model', 'messages', 'response_schema'),
                      ('timeout', 'model_default_thinking', 'response_profile', 'structured_presence_penalty',
                       'structured_thinking'))
    tools.callbacks(params, module._STREAM_PROGRESS.get())
    tools.relay(params, 2 * module.MAX_PLAN_BYTES)


def _plan_result(value):
    tools.relay_done()
    if 'raise' in value:
        tools.raise_from(value['raise'])
    validated, metrics = value['result']
    if isinstance(validated, Opaque):
        validated = validated.value
    return validated, codec.decode(metrics)


SPEC = {
    'module': 'developer_jobs',
    'rust': 'ollama',
    'functions': ['generate_plan'],
    'state': ['MAX_PLAN_BYTES'],
    'handles': True,
    'hooks': {'generate_plan': _plan_hook},
    'results': {'generate_plan': _plan_result},
    'tests': ['test_developer_transport', 'test_developer_jobs', 'test_rea_job', 'test_developer_runtime'],
}
