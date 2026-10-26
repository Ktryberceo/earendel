"""Bridge spec for skill_candidates (transport helpers: specs/developer_context.py).

Paths travel as str; the shingle set as the 8-tuples of str it holds (nothing else can equal a
run of words); SkillError and OSError subclasses come back as themselves.
"""
import builtins
import importlib.util
import os
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_transport_skill_candidates',
                                               Path(__file__).with_name('developer_context.py'))
transport = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transport)
_encode = transport.hook()


def _shingles(value):
    if isinstance(value, (set, frozenset, list, tuple, dict)):
        runs = [list(run) for run in value
                if isinstance(run, tuple) and len(run) == 8
                and all(isinstance(w, str) and transport.encode(w) is w for w in run)]
        return {'items': runs}
    if isinstance(value, str):
        return {'not_searchable': "'in <string>' requires string as left operand, not tuple"}
    return {'not_searchable': f"argument of type '{type(value).__name__}' is not iterable"}


def _hook(module, params):
    for key in ('skill_dir', 'out', 'tasks_dir'):
        if key in params and isinstance(params[key], os.PathLike):
            params[key] = os.fspath(params[key])
    if 'shingles' in params and params['shingles'] is not None:
        params['shingles'] = _shingles(params['shingles'])
    _encode(module, params)
    if 'source' in params:  # import_skill: bench_shingles() reads its own default
        bench = getattr(module.bench_shingles, '__wrapped_python__', module.bench_shingles)
        params['_bench_tasks'] = os.fspath(bench.__defaults__[0])


def _result(value):
    if isinstance(value, dict) and transport.RAISE in value:
        kind = value[transport.RAISE]
        if kind == 'SkillError':
            import skill_candidates
            raise skill_candidates.SkillError(value['msg'])
        error = getattr(builtins, kind, None)
        if isinstance(error, type) and issubclass(error, OSError):
            raise error(value['msg'])
    return transport.result(value)


def _shingle_set(value):
    return {tuple(run) for run in _result(value)}


FUNCTIONS = ['parse_skill', '_normalise', '_words', 'mixed_script_words', 'bench_shingles', 'check', 'import_skill']

SPEC = {
    'functions': FUNCTIONS,
    'state': [],
    'hooks': {name: _hook for name in FUNCTIONS},
    'results': {**{name: _result for name in FUNCTIONS}, 'bench_shingles': _shingle_set},
    'tests': ['test_skill_candidates'],
}
