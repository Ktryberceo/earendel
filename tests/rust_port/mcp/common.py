"""Shared pieces of the MCP parity harness (tests/rust_port/mcp/).

- `block_live_ollama()`: refuse 127.0.0.1:11434 at the socket level in this process (AGENT-BRIEF).
- `command_runner`: the Python twin of the Rust `CommandRunner` (`earendel_host::mcp`): the job is a
  separate process that reads `{"request", "language", "project", "model"}` on stdin and answers
  with JSON lines `notify` / `result` / `exception`. Both servers get the same fake job this way.
"""
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPTS = ROOT / 'scripts'
LIVE = ('127.0.0.1', 'localhost', '::1')


def block_live_ollama():
    open_connection, create_connection, connect = asyncio.open_connection, socket.create_connection, socket.socket.connect

    def refuse(host, port):
        if port == 11434 and host in LIVE:
            raise ConnectionRefusedError('test isolation: 127.0.0.1:11434 is the live Ollama')

    async def guarded_open(host=None, port=None, *args, **kwargs):
        refuse(host, port)
        return await open_connection(host, port, *args, **kwargs)

    def guarded_create(address, *args, **kwargs):
        refuse(*address[:2])
        return create_connection(address, *args, **kwargs)

    def guarded_connect(self, address):
        if isinstance(address, tuple):
            refuse(*address[:2])
        return connect(self, address)

    asyncio.open_connection, socket.create_connection, socket.socket.connect = guarded_open, guarded_create, guarded_connect


def command_runner(argv):
    """`runner(request, language, project, model, progress)` running `argv` as the job."""

    def runner(request, language, project, model, progress):
        spec = {'request': request, 'language': language, 'project': str(project), 'model': model}
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        process.stdin.write(json.dumps(spec).encode())
        process.stdin.close()
        final = None
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get('event') if isinstance(event, dict) else None
            if kind == 'notify':
                progress(event.get('text'))
            elif kind == 'result':
                final = ('result', event.get('result'))
            elif kind == 'exception':
                final = ('exception', str(event.get('type')), str(event.get('message')))
        code = process.wait()
        if final is None:
            raise RuntimeError(f'job runner exited {code} without a result')
        if final[0] == 'exception':
            raise type(final[1], (Exception,), {})(final[2])
        return final[1]

    return runner


def runner_from_env():
    return command_runner(json.loads(os.environ['EARENDEL_MCP_RUNNER']))
