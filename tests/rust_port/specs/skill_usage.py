"""Bridge spec for skill_usage (transport helpers: specs/developer_context.py).

The usage file path travels as str (the default is the Python module's DEFAULT_FILE, so a test's
scratch HOME applies); a set of skill names travels as a list in its iteration order.
"""
import builtins
import importlib.util
import os
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_transport_skill_usage',
                                               Path(__file__).with_name('developer_context.py'))
transport = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transport)
_encode = transport.hook()


def _hook(module, params):
    if isinstance(params.get('path'), os.PathLike):
        params['path'] = os.fspath(params['path'])
    skills = params.get('skills')
    if skills is not None and not isinstance(skills, (list, tuple, str, dict)):
        params['skills'] = list(skills)
    _encode(module, params)


def _result(value):
    if isinstance(value, dict) and transport.RAISE in value:
        error = getattr(builtins, value[transport.RAISE], None)
        if isinstance(error, type) and issubclass(error, (OSError, ArithmeticError)):
            raise error(value['msg'])
    return transport.result(value)


FUNCTIONS = ['_load', '_save', 'record_read', 'record_outcome', 'report', 'archive_suggestions']

SPEC = {
    'functions': FUNCTIONS,
    'state': ['MAX_JOBS'],
    'hooks': {name: _hook for name in FUNCTIONS},
    'results': {name: _result for name in FUNCTIONS},
    'tests': ['test_skill_usage'],
}
