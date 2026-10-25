"""Bridge spec for literal_input (host/crates/host/src/literal_input.rs): bytes travel as hex."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location('rust_port_host_resident', Path(__file__).with_name('resident_model.py'))
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)


def _bytes_hook(module, params):
    payload = params['payload']
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError('Strings must be encoded before hashing' if isinstance(payload, str)
                        else f"object supporting the buffer API required")
    params['payload'] = bytes(payload).hex()


def _bytes_result(value):
    return bytes.fromhex(host.result(value))


SPEC = {
    # Every test touching the module is proven (port map: shim, rust_test or plugin), 2026-10-25.
    'complete': True,
    'module': 'literal_input',
    'functions': ['patch_chunk', 'asset_path', 'html'],
    'state': ['PREFIX', 'SHA256'],
    'hooks': {'patch_chunk': _bytes_hook, 'html': _bytes_hook},
    'results': {'patch_chunk': _bytes_result, 'html': _bytes_result, 'asset_path': host.result},
    'tests': ['test_literal_input'],
}
