"""Run the unchanged Python task module for the differential: `python3 -B run_python.py`.

Two test seams, the same the Rust binary has (`EARENDEL_TEST_TASK_LOOP_PORT`,
`EARENDEL_TEST_DIAGNOSTICS_OLLAMA`): the module listens on a free port instead of 47321, and
the fixed `http://127.0.0.1:11434` reads of `runtime_diagnostics` / `portable_verification` go to
the fake Ollama. Nothing else is changed.
"""
import asyncio
import os
import sys
import urllib.request
from pathlib import Path

SCRIPTS = Path(os.environ.get('EARENDEL_SCRIPTS_DIR') or Path(__file__).resolve().parents[3] / 'scripts')
sys.path.insert(0, str(SCRIPTS))

_urlopen = urllib.request.urlopen
_fixed = 'http://127.0.0.1:11434'


def urlopen(request, *args, **kwargs):
    base = os.environ.get('EARENDEL_TEST_DIAGNOSTICS_OLLAMA')
    if base:
        url = request.full_url if isinstance(request, urllib.request.Request) else request
        if isinstance(url, str) and url.startswith(_fixed):
            moved = base.rstrip('/') + url[len(_fixed):]
            if isinstance(request, urllib.request.Request):
                request.full_url = moved
            else:
                request = moved
    return _urlopen(request, *args, **kwargs)


urllib.request.urlopen = urlopen

# The developer job's own transport opens 127.0.0.1:11434 directly (developer_tools.chat_turn,
# thinking_supported, developer_jobs.generate_plan): never the live Ollama from a test.
import asyncio as _asyncio  # noqa: E402
import socket as _socket  # noqa: E402

_open_connection = _asyncio.open_connection
_create_connection = _socket.create_connection


def _moved(host, port):
    base = os.environ.get('EARENDEL_TEST_DIAGNOSTICS_OLLAMA', '')
    if port == 11434 and host in ('127.0.0.1', 'localhost', '::1'):
        if not base:
            raise ConnectionRefusedError('test isolation: 127.0.0.1:11434 is the live Ollama')
        return '127.0.0.1', int(base.rsplit(':', 1)[1].rstrip('/'))
    return host, port


async def open_connection(host=None, port=None, *args, **kwargs):
    host, port = _moved(host, port)
    return await _open_connection(host, port, *args, **kwargs)


def create_connection(address, *args, **kwargs):
    return _create_connection(_moved(*address), *args, **kwargs)


_asyncio.open_connection = open_connection
_socket.create_connection = create_connection

import task_loop  # noqa: E402

if len(sys.argv) > 1 and sys.argv[1] == 'check':
    task_loop.check()
else:
    task_loop.LISTEN = ('127.0.0.1', int(os.environ.get('EARENDEL_TEST_TASK_LOOP_PORT', '47321')))
    if task_loop.LISTEN[1] in (47321, 47322):
        raise SystemExit('refusing the live ports')
    asyncio.run(task_loop.serve())
