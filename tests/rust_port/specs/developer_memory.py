"""Bridge spec for developer_memory (pure text functions; read/write_preferences do I/O and stay Python)."""
from datetime import date


def _today(module, params):
    params['today'] = (params.get('today') or date.today()).isoformat()


SPEC = {
    'functions': ['declarative', '_clean', '_one_line', '_fit', 'first_lines', 'render', 'parse', 'follow_up',
                  'with_correction', 'derive_preferences', 'preferences_block'],
    'hooks': {'with_correction': _today},
    'tests': ['test_developer_memory', 'test_developer_real_input', 'test_developer_tools',
              'test_developer_brief', 'test_developer_review_v2', 'test_review_loop_breakers'],
}
