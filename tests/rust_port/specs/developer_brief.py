"""Bridge spec for developer_brief (callable arguments: tests/rust_port/job_handles.py).

`EARENDEL_BRIEF_LANGUAGE` is read from this process's environment at call time (tests patch it)
and sent as `_brief_language`. make_brief's `chat` reaches Rust as a guarded handle (None means
developer_tools.chat_turn, imported at call time as Python does) with the module's own
BRIEF_SCHEMA object as `format_schema`.
"""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import job_handles as jh  # noqa: E402


def _encode(module, params):
    for key in list(params):
        params[key] = jh.seq(params[key])


def _exact(module, params):
    # validate tells a list from a tuple (isinstance(items, list)): keep tuples tagged.
    for key in list(params):
        params[key] = jh.transport.encode(params[key])


def _messages(module, params):
    _encode(module, params)
    params['_brief_language'] = os.environ.get('EARENDEL_BRIEF_LANGUAGE')


def _make_brief(module, params):
    chat = params['chat']
    if chat is None:
        from developer_tools import chat_turn as chat
    params['chat'] = jh.Guard(chat)
    params['files'] = jh.seq(params['files'])
    params['_schema'] = jh.Opaque(module.BRIEF_SCHEMA)
    params['_check_schema'] = jh.Opaque(module.CHECK_SCHEMA)
    params['_brief_language'] = os.environ.get('EARENDEL_BRIEF_LANGUAGE')


def _check_brief(module, params):
    chat = params['chat']
    if chat is None:
        from developer_tools import chat_turn as chat
    params['chat'] = jh.Guard(chat)
    for key in ('request', 'brief', 'runtime'):
        params[key] = jh.seq(params[key])
    params['_check_schema'] = jh.Opaque(module.CHECK_SCHEMA)


PURE = ['request_language', 'blocking_questions', 'understood', 'questions_text', 'render_for_model',
        'numbered_items', 'check_messages']
FUNCTIONS = PURE + ['validate', 'brief_messages', 'make_brief', 'sanitize', 'check_brief']

SPEC = {
    'functions': FUNCTIONS,
    'state': [],
    'handles': True,
    'hooks': {**{name: _encode for name in PURE}, 'validate': _exact, 'brief_messages': _messages,
              'make_brief': _make_brief, 'sanitize': _encode, 'check_brief': _check_brief},
    'results': {**{name: jh.result for name in PURE + ['validate', 'brief_messages']},
                'make_brief': lambda value: tuple(jh.result(value)),
                'sanitize': lambda value: tuple(jh.result(value)),
                'check_brief': lambda value: tuple(jh.result(value))},
    'tests': ['test_developer_brief', 'test_environment_gaps', 'test_developer_real_input', 'test_developer_review_v2', 'test_review_loop_breakers',
              'test_developer_engine_setting', 'test_developer_memory', 'test_bench_runner', 'test_developer_routing'],
}
