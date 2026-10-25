"""Bridge spec for file_contract (codec shared with specs/frontend_prototype.py).

`requested_file` reads developer_intent's route memo: the hook sends it as `_routes`.
`restrict_text_export` mutates its body: Rust returns the new body, written back in place.
"""
import importlib.util
from pathlib import Path
import sys

_spec = importlib.util.spec_from_file_location('rust_port_intent_codec', Path(__file__).with_name('frontend_prototype.py'))
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge  # noqa: E402


def _with_routes(module, params):
    codec.encode_params(module, params)
    params['_routes'] = codec.encode(sys.modules['developer_intent']._ROUTES)


def _restricted(result, args):
    result = codec.decode(result)
    bridge.assign_in_place(args['body'], result['body'])
    return result['result']


FUNCTIONS = ['_file_text', 'current_text', 'text_export', 'restrict_text_export', 'skill_tool_error',
             'skill_input_error', 'skill_unavailable', 'skill_payload_matches', 'file_instruction',
             'requested_file', '_keyword_suffix', '_keyword_file', 'receipts']

SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': FUNCTIONS,
    'state': [],
    'hooks': {**{name: codec.encode_params for name in FUNCTIONS}, 'requested_file': _with_routes},
    'results': {**{name: codec.decode for name in FUNCTIONS}, 'restrict_text_export': _restricted},
    'tests': ['test_file_actions', 'test_text_export', 'test_chat_agent', 'test_developer_routing',
              'test_developer_intent', 'test_frontend_integration', 'test_frontend_terminal', 'test_reasoning'],
}
