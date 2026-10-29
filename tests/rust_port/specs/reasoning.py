"""Bridge spec for reasoning (codec shared with specs/frontend_prototype.py).

Decisions come back as `reasoning.Decision` objects. Functions that mutate `body` or `turn`
write Rust's result back in place. A turn may hold live objects (the developer job): only its
JSON values are sent, and only the keys Rust returns are written back. `progress_of` stays
Python (it reads the live job and runtime_diagnostics).
"""
import importlib.util
import json
from pathlib import Path
import sys

_spec = importlib.util.spec_from_file_location('rust_port_reasoning_codec', Path(__file__).with_name('frontend_prototype.py'))
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge  # noqa: E402


def _json_items(turn):
    out = {}
    for key, value in (turn or {}).items():
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            continue
        out[key] = value
    return out


def _hook(module, params):
    if 'turn' in params and isinstance(params['turn'], dict):
        params['turn'] = _json_items(params['turn'])
    codec.encode_params(module, params)
    params['_routes'] = codec.encode(sys.modules['developer_intent']._ROUTES)


def _decision(value):
    reasoning = sys.modules['reasoning']
    return reasoning.Decision(value['kind'], value['verified'], value['expression'])


def _choose(result):
    return _decision(codec.decode(result))


def _body(result, args):
    result = codec.decode(result)
    bridge.assign_in_place(args['body'], result['body'])
    value = result['result']
    return _decision(value) if isinstance(value, dict) else value


def _turn(result, args):
    result = codec.decode(result)
    turn = args['turn']
    for key, value in result['turn'].items():
        turn[key] = value
    value = result['result']
    return _decision(value) if isinstance(value, dict) else value


FUNCTIONS = ['choose', '_text_of', 'latest_user_text', 'has_files', '_ensure_system', 'apply_request',
             'model_answer_passes', 'extend', 'expired', 'resolution', 'attach_decision']

SPEC = {
    'functions': FUNCTIONS,
    'state': [],
    'hooks': {name: _hook for name in FUNCTIONS},
    'results': {**{name: codec.decode for name in FUNCTIONS}, 'choose': _choose, '_ensure_system': _body,
                'apply_request': _body, 'extend': _turn, 'attach_decision': _turn},
    'tests': ['test_reasoning', 'test_chat_agent', 'test_developer_routing', 'test_file_actions',
              'test_first_launch', 'test_frontend_integration', 'test_developer_intent', 'test_developer_runtime',
              'test_stability', 'test_runtime_diagnostics', 'test_text_export'],
}
