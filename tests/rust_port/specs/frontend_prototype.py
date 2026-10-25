"""Bridge spec for frontend_prototype.

Also defines the argument/result codec the file_contract and rea_intent specs share:
- a Python lone surrogate (U+D800..U+DFFF) travels as U+10FC00..U+10FFFF (STATE.md D4); the Rust
  port treats those code points as surrogates (`frontend_prototype::is_lone_surrogate`);
- `bytes` travel as {"__bytes__": base64}; a `payload` that is not bytes travels as None;
- a Rust result {"__raise__": [type, message]} is raised as that Python exception.
"""
import base64
import builtins


def encode(value):
    if isinstance(value, str):
        if any(0xD800 <= ord(c) <= 0xDFFF for c in value):
            return ''.join(chr(0x10FC00 + ord(c) - 0xD800) if 0xD800 <= ord(c) <= 0xDFFF else c for c in value)
        return value
    if isinstance(value, bytes):
        return {'__bytes__': base64.b64encode(value).decode('ascii')}
    if isinstance(value, dict):
        return {encode(k): encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode(v) for v in value]
    return value


def decode(value):
    if isinstance(value, str):
        if any(ord(c) >= 0x10FC00 for c in value):
            return ''.join(chr(0xD800 + ord(c) - 0x10FC00) if ord(c) >= 0x10FC00 else c for c in value)
        return value
    if isinstance(value, dict):
        if set(value) == {'__raise__'}:
            kind, message = value['__raise__']
            if kind == 'UnicodeEncodeError':
                raise UnicodeEncodeError('utf-8', '', 0, 1, message)
            raise getattr(builtins, kind)(message)
        if set(value) == {'__bytes__'}:
            return base64.b64decode(value['__bytes__'])
        return {decode(k): decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    return value


def encode_params(module, params):
    for key in list(params):
        if key == 'payload' and not isinstance(params[key], bytes):
            params[key] = None
        else:
            params[key] = encode(params[key])


def _categories(result):
    declarations, complete = decode(result)
    return {name: set(categories) for name, categories in declarations.items()}, complete


FUNCTIONS = ['_fp_text', '_fp_current_text', '_fp_valid_text', 'frontend_prototype', '_fp_keys', '_fp_json',
             'validate_spec', '_fp_binding', '_fp_escape', '_fp_canonical', '_fp_workspace',
             '_fp_requested_title', '_fp_declared_categories', 'render_prototype', 'verify_prototype']

SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'functions': FUNCTIONS,
    'state': [],
    'hooks': {name: encode_params for name in FUNCTIONS},
    'results': {**{name: decode for name in FUNCTIONS}, '_fp_declared_categories': _categories},
    'tests': ['test_frontend_prototype', 'test_frontend_binding', 'test_frontend_categories',
              'test_frontend_fixture_oracle', 'test_frontend_integration', 'test_frontend_terminal',
              'test_file_actions', 'test_text_export', 'test_developer_intent'],
}
