"""run_all.py's workers can never reach the live Ollama, task module or Open WebUI.

Installs `run_all.block_live_ports()` and tries 127.0.0.1:11434, :47321 and :47322 the ways host
code and tests connect (socket.create_connection, urllib, asyncio.open_connection, a bare
connect_ex, `localhost`). Exit 1 if any attempt is not refused before it leaves the process.

    <python> -B tests/rust_port/selftest/live_ports_blocked.py
"""
import asyncio
from pathlib import Path
import socket
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_all  # noqa: E402


def attempts(port):
    yield 'create_connection', lambda: socket.create_connection(('127.0.0.1', port), 1)
    yield 'urllib localhost', lambda: urllib.request.urlopen(f'http://localhost:{port}/', timeout=1)
    yield 'asyncio', lambda: asyncio.run(asyncio.open_connection('127.0.0.1', port))
    yield 'connect_ex', lambda: socket.socket().connect_ex(('127.0.0.1', port)) == 61 or 'connected'


def main():
    run_all.block_live_ports()
    failed = 0
    for port in run_all.LIVE_PORTS:
        for name, attempt in attempts(port):
            try:
                outcome = attempt()
            except OSError as error:
                outcome = 'test isolation' in str(error)
            if outcome is True:
                print(f'ok    {port} {name}')
            else:
                print(f'FAIL  {port} {name}: not refused by the guard')
                failed = 1
    return failed


if __name__ == '__main__':
    sys.exit(main())
