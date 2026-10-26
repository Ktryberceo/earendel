"""tests/test_earendel_mcp.py, unchanged, against the Rust MCP server (`earendel-host mcp`).

    EARENDEL_HOST_BIN=<earendel-host> python3 -B tests/rust_port/mcp/run_tests.py

The test module drives `earendel_mcp.Builds` and `earendel_mcp.Server` in-process and runs the
script once as a stdio process. Here:
- `Builds(runner, root, model)` starts one Rust server (`earendel-host mcp --root <root>`,
  `EARENDEL_MCP_MODEL=<model>`) whose job runner (CommandRunner, `EARENDEL_MCP_RUNNER`) connects
  back to this process, where the test's own runner (FakeJob) runs with a `progress` that sends
  each line to Rust; `start`/`status` are `tools/call` requests to that server;
- `Server(builds).handle(message)` sends the message to the same server, followed by a sync
  `ping`: the line before the sync reply is the response, none means None; `serve(reader,
  writer)` sends the reader's lines the same way;
- `subprocess.run([python, '-B', '.../scripts/earendel_mcp.py'])` in the test module runs
  `earendel-host mcp` instead.
The constants (`PROTOCOL`, `MAX_REQUEST`) stay the Python module's: they are what Rust is compared
with. `run_developer_job` is replaced by a function that fails the run if anything calls it.
"""
import atexit
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import types
import unittest

from common import HERE, ROOT, SCRIPTS, block_live_ollama

block_live_ollama()
sys.path.insert(0, str(SCRIPTS))
import earendel_mcp  # noqa: E402

BINARY = os.environ.get('EARENDEL_HOST_BIN') or str(ROOT / 'host' / 'target' / 'release' / 'earendel-host')
COUNTS = {'rust_servers': 0, 'rust_exchanges': 0, 'jobs_via_rust': 0, 'stdio_rewrites': 0}
PROCESSES = []


@atexit.register
def _stop():
    for process in PROCESSES:
        if process.poll() is None:
            process.kill()


def never(*args, **kwargs):
    raise AssertionError('the Python developer job must not run under the Rust shim')


class RustBuilds:
    """`earendel_mcp.Builds`, served by one `earendel-host mcp` process."""

    def __init__(self, runner=never, root=None, model=None):
        self.runner, self.lock, self.reached = runner, threading.Lock(), threading.Semaphore(0)
        self.listener = socket.create_server(('127.0.0.1', 0))
        threading.Thread(target=self._accept, daemon=True).start()
        port = self.listener.getsockname()[1]
        env = {**os.environ, 'EARENDEL_TEST_ISOLATION': '1',
               'EARENDEL_MCP_RUNNER': json.dumps([sys.executable, '-B', str(HERE / 'shim_client.py'), str(port)])}
        if model:
            env['EARENDEL_MCP_MODEL'] = model
        argv = [BINARY, 'mcp'] + (['--root', str(root)] if root is not None else [])
        self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        PROCESSES.append(self.process)
        COUNTS['rust_servers'] += 1
        self.sync = 0

    def _accept(self):
        while True:
            try:
                connection, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._job, args=(connection,), daemon=True).start()

    def _job(self, connection):
        COUNTS['jobs_via_rust'] += 1
        with connection, connection.makefile('rb') as reader:
            spec = json.loads(reader.readline())
            send_lock = threading.Lock()

            def send(event):
                with send_lock:
                    connection.sendall((json.dumps(event) + '\n').encode())

            def progress(text):
                send({'event': 'notify', 'text': text})
            self.reached.release()
            try:
                result = self.runner(spec['request'], spec['language'], Path(spec['project']), spec['model'], progress)
            except Exception as error:
                send({'event': 'exception', 'type': type(error).__name__, 'message': str(error)})
            else:
                send({'event': 'result', 'result': result})

    def exchange(self, data):
        """Lines Rust answers to `data` (one or more request lines), up to a sync ping's reply."""
        with self.lock:
            COUNTS['rust_exchanges'] += 1
            self.sync += 1
            marker = json.dumps(f'\x00shim-sync-{self.sync}')
            if not data.endswith('\n'):
                data += '\n'
            self.process.stdin.write((data + '{"jsonrpc": "2.0", "id": ' + marker + ', "method": "ping"}\n').encode())
            self.process.stdin.flush()
            lines = []
            while True:
                line = self.process.stdout.readline()
                if not line:
                    raise RuntimeError(f'earendel-host mcp ended (status {self.process.wait()})')
                if marker.encode() in line:
                    return lines
                lines.append(line.decode())

    def _tool(self, name, arguments):
        message = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': arguments}}
        (line,) = self.exchange(json.dumps(message))
        self.started(json.loads(line))
        result = json.loads(line)['result']
        if result['isError']:
            text = result['content'][0]['text']
            raise (RuntimeError if text.startswith('another build is running') else ValueError)(text)
        return result['structuredContent']

    def start(self, request, language, name=''):
        return self._tool('start_build', {'request': request, 'language': language, 'name': name})['build_id']

    def started(self, response):
        """Python starts the runner on a thread at once; here it is a process away (the relay's
        start-up). After a successful start, return once the runner is called."""
        content = (response.get('result') or {}).get('structuredContent') if isinstance(response, dict) else None
        if isinstance(content, dict) and content.get('state') == 'running' and 'next' in content:
            self.reached.acquire(timeout=10)

    def status(self, build_id):
        return self._tool('build_status', {'build_id': build_id})


class RustServer:
    """`earendel_mcp.Server`: `handle` and `serve` answered by the Rust server."""

    def __init__(self, builds=None):
        self.builds = builds or RustBuilds()

    def handle(self, message):
        lines = self.builds.exchange(json.dumps(message, ensure_ascii=False))
        assert len(lines) <= 1, lines
        response = json.loads(lines[0]) if lines else None
        self.builds.started(response)
        return response

    def serve(self, reader=sys.stdin, writer=sys.stdout):
        for line in self.builds.exchange(reader.read()):
            writer.write(line)
            writer.flush()


def rewrite_stdio(module):
    """The test module's `subprocess`, with `python earendel_mcp.py` run as `earendel-host mcp`."""
    real = module.subprocess

    def run(args, *rest, **kwargs):
        if isinstance(args, list) and args and str(args[-1]).endswith('scripts/earendel_mcp.py'):
            COUNTS['stdio_rewrites'] += 1
            args = [BINARY, 'mcp']
        return real.run(args, *rest, **kwargs)
    module.subprocess = types.SimpleNamespace(**{name: getattr(real, name) for name in dir(real) if not name.startswith('__')})
    module.subprocess.run = run


def main():
    earendel_mcp.Builds, earendel_mcp.Server, earendel_mcp.run_developer_job = RustBuilds, RustServer, never
    spec = importlib.util.spec_from_file_location('test_earendel_mcp', ROOT / 'tests' / 'test_earendel_mcp.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.mcp is earendel_mcp
    rewrite_stdio(module)
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print('counts:', json.dumps(COUNTS))
    proven = COUNTS['rust_servers'] and COUNTS['jobs_via_rust'] and COUNTS['stdio_rewrites']
    return 0 if result.wasSuccessful() and proven else 1


if __name__ == '__main__':
    sys.exit(main())
