"""Python side of e2e_diff.py: one run of the unchanged `portable_verification.Runner(Backend(
task_loop))` with the given suite, `memory_admission` patched to admit (as the unchanged tests
patch it), printing {"code", "start", "report"} as JSON.

    EARENDEL_TEST_ISOLATION=1 python3 -B e2e_python.py <root> <suite.json>

The fixed `127.0.0.1:11434` reads go to `EARENDEL_TEST_DIAGNOSTICS_OLLAMA` (urllib and sockets,
as tests/rust_port/task_loop/run_python.py does); without it they are refused.
"""
import asyncio
import json
import os
import socket
import sys
import urllib.request
from pathlib import Path

SCRIPTS = Path(os.environ.get('EARENDEL_SCRIPTS_DIR') or Path(__file__).resolve().parents[3] / 'scripts')
sys.path.insert(0, str(SCRIPTS))
FIXED = 'http://127.0.0.1:11434'
_urlopen, _open_connection, _create_connection = urllib.request.urlopen, asyncio.open_connection, socket.create_connection


def urlopen(request, *args, **kwargs):
    base = os.environ.get('EARENDEL_TEST_DIAGNOSTICS_OLLAMA')
    url = request.full_url if isinstance(request, urllib.request.Request) else request
    if isinstance(url, str) and url.startswith(FIXED):
        if not base:
            raise urllib.error.URLError('test isolation: 127.0.0.1:11434 is the live Ollama')
        moved = base.rstrip('/') + url[len(FIXED):]
        if isinstance(request, urllib.request.Request):
            request.full_url = moved
        else:
            request = moved
    return _urlopen(request, *args, **kwargs)


def moved(host, port):
    if port in (47321, 47322) or (port == 11434 and not os.environ.get('EARENDEL_TEST_DIAGNOSTICS_OLLAMA')):
        raise ConnectionRefusedError(f'test isolation: refusing port {port}')
    if port == 11434:
        return '127.0.0.1', int(os.environ['EARENDEL_TEST_DIAGNOSTICS_OLLAMA'].rsplit(':', 1)[1].rstrip('/'))
    return host, port


async def open_connection(host=None, port=None, *args, **kwargs):
    return await _open_connection(*moved(host, port), *args, **kwargs)


urllib.request.urlopen = urlopen
asyncio.open_connection = open_connection
socket.create_connection = lambda address, *a, **k: _create_connection(moved(*address), *a, **k)

if os.environ.get('EARENDEL_TEST_ISOLATION') != '1':
    raise SystemExit('EARENDEL_TEST_ISOLATION=1 required')

import task_loop  # noqa: E402
import portable_verification as v  # noqa: E402

v.memory_admission = lambda: {'allowed': True}


async def main(root, suite):
    runner = v.Runner(v.Backend(task_loop), root, suite)
    code, start = await runner.start({'authorization': 'Bearer test-token'}, '0f0e0d0c-0b0a-4908-8706-050403020100')
    start = json.loads(json.dumps(start))  # status() is the live report: the answer as sent
    if runner.task:
        await asyncio.wait_for(runner.task, 600)
    print(json.dumps({'code': code, 'start': start, 'report': runner.report}))


asyncio.run(main(sys.argv[1], json.loads(Path(sys.argv[2]).read_text())))
