"""The model engine's address: one setting with one default (host/crates/address).

The engine serves Ollama's API on 127.0.0.1 at 11434 unless another program (Ollama) holds that
port; then it binds the next free port and records it in Earendel's support folder. Callers read:
EARENDEL_ENGINE_PORT, else the recorded port (`<support>/engine-port`), else 11434.
"""

import os
from pathlib import Path

DEFAULT_PORT = 11434
PORT_ENV = 'EARENDEL_ENGINE_PORT'
FILE = 'engine-port'


def support_dir(environ=None):
    """EARENDEL_SUPPORT_DIR, else ~/Library/Application Support/Earendel."""
    environ = os.environ if environ is None else environ
    if environ.get('EARENDEL_SUPPORT_DIR'):
        return Path(environ['EARENDEL_SUPPORT_DIR'])
    return Path(environ.get('HOME') or '/') / 'Library' / 'Application Support' / 'Earendel'


def _parse(text):
    text = (text or '').strip()
    if text.isdigit() and 0 < int(text) <= 65535:
        return int(text)
    return None


def port(environ=None, support=None):
    """The engine's port, read at each call (the engine may have moved since)."""
    environ = os.environ if environ is None else environ
    given = _parse(environ.get(PORT_ENV))
    if given:
        return given
    try:
        recorded = _parse((Path(support) if support else support_dir(environ)).joinpath(FILE).read_text())
    except OSError:
        recorded = None
    return recorded or DEFAULT_PORT


def url(environ=None, support=None):
    """The engine's base URL, http://127.0.0.1:<port>."""
    return f'http://127.0.0.1:{port(environ, support)}'


def live_ports():
    """The ports a test must never reach: the default and the one the engine recorded in the
    account's real support folder (whatever HOME or EARENDEL_SUPPORT_DIR say)."""
    import pwd
    home = pwd.getpwuid(os.getuid()).pw_dir
    recorded = port({}, Path(home) / 'Library' / 'Application Support' / 'Earendel')
    return tuple(dict.fromkeys((DEFAULT_PORT, recorded)))


if __name__ == '__main__':
    # For shell scripts outside the app: `python3 -B scripts/engine_address.py` prints the URL.
    print(url())
