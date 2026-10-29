"""Shared setup of the skill differentials: the Python originals next to their Rust proxies.

The proxies are the shim's own (tests/rust_port/shim.py), so a differential exercises exactly
the path the unchanged tests do. Outcomes are compared as ('ok', value) or ('raise', type, str).
"""
from pathlib import Path
import socket
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))
import bridge  # noqa: E402
import shim  # noqa: E402
from ported import PORTED  # noqa: E402

_real_connect = socket.create_connection


def _no_ollama(address, *args, **kwargs):
    if tuple(address)[1] in (11434, 47321, 47322):
        raise ConnectionRefusedError('differential: no live services')
    return _real_connect(address, *args, **kwargs)


socket.create_connection = _no_ollama


def pair(module, name):
    """(python function, rust proxy) for module.name."""
    spec = PORTED[module.__name__]
    original = getattr(module, name)
    original = getattr(original, '__wrapped_python__', original)
    return original, shim._proxy(module, name, original, spec)


def outcome(function, *args, **kwargs):
    try:
        return ('ok', function(*args, **kwargs))
    except bridge.RustError as error:
        return ('bridge', str(error)[:300])
    except Exception as error:  # noqa: BLE001 - the exception itself is the compared result
        return ('raise', type(error).__name__, str(error))
