"""Bridge spec for calculator."""
from decimal import Decimal


def _result(data):
    import calculator
    if data is None:
        return None
    value = None if data['value'] is None else Decimal(data['value'])
    return calculator.Result(data['ok'], data['expression'], value, data['text'], data['reason'])


def _decimal_text(module, params):
    params['value'] = str(params['value'])


SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': ['verify', 'extract', 'answer_matches', 'format_value', '_prepare', '_spans', '_compact',
                  '_contained', '_is_request'],
    'state': [],
    'hooks': {'format_value': _decimal_text},
    'results': {'verify': _result, 'extract': _result},
    'tests': ['test_reasoning', 'test_chat_agent', 'test_developer_runtime', 'test_first_launch',
              'test_runtime_diagnostics', 'test_stability'],
}
