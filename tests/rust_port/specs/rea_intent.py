"""Bridge spec for rea_intent (codec shared with specs/frontend_prototype.py)."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_intent_codec', Path(__file__).with_name('frontend_prototype.py'))
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)

FUNCTIONS = ['_rea_text', '_rea_current', '_rea_unquoted', 'rea_request']

SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': FUNCTIONS,
    'state': [],
    'hooks': {name: codec.encode_params for name in FUNCTIONS},
    'results': {name: codec.decode for name in FUNCTIONS},
    'tests': ['test_rea_intent', 'test_rea_job', 'test_rea_runtime', 'test_reasoning'],
}
