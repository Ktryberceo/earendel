"""Bridge spec for developer_variants."""


def _tuple(value):
    return tuple(value) if isinstance(value, list) else value


SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': ['_words', '_number_style', '_date_format', '_durations', '_table', '_typed', '_write',
                  '_header_words', 'variants', '_lines', '_substitute', 'same_output', 'diff'],
    'results': {'variants': _tuple, '_durations': _tuple, '_table': _tuple},
    'tests': ['test_developer_variants', 'test_developer_tools'],
}
