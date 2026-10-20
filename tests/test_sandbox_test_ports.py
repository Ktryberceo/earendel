"""Run-scoped loopback ports for test runs and run_command (live interaction, 2026-10-20).

Arc built an HTTP server whose tests could only call a pure route function: every listen()
inside node_test, python_test and run_command failed with EPERM, so the delivered server was
never started, and it crashed on its first real request. Each such run now gets a few leased
loopback ports in EARENDEL_TEST_PORTS; nothing else on localhost is allowed.
"""
import asyncio
from pathlib import Path
import re
import shutil
import socket
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_workspace import Workspace, TEST_PORT_COUNT, _local_addresses

SANDBOX = Path('/usr/bin/sandbox-exec').exists()

PYTHON_SERVER_TEST = '''import errno, http.server, os, socket, threading, unittest, urllib.request


class Hello(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = ('hello ' + self.path).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class RealServer(unittest.TestCase):
    def test_server_on_a_leased_port_answers_real_requests(self):
        ports = [int(p) for p in os.environ['EARENDEL_TEST_PORTS'].split(',')]
        self.assertGreaterEqual(len(ports), 2)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', ports[0]), Hello)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen('http://127.0.0.1:%d/x' % ports[0], timeout=5) as reply:
                self.assertEqual(reply.read(), b'hello /x')
        finally:
            server.shutdown()
            server.server_close()

    def test_any_other_port_or_address_is_denied(self):
        ports = [int(p) for p in os.environ['EARENDEL_TEST_PORTS'].split(',')]
        attempts = [(socket.AF_INET, ('127.0.0.1', 0)), (socket.AF_INET, ('127.0.0.1', max(ports) + 1)),
                    (socket.AF_INET, ('0.0.0.0', ports[1])), (socket.AF_INET6, ('::', ports[1])),
                    (socket.AF_INET6, ('::1', ports[1]))]
        attempts += [(family, (address[0], ports[1], *address[1:])) for family, address in OTHER_ADDRESSES]
        for family, address in attempts:
            with socket.socket(family) as s, self.subTest(address=address):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)    # the strongest ordinary attempt
                with self.assertRaises(OSError) as caught:
                    s.bind(address)
                self.assertIn(caught.exception.errno, (errno.EPERM, errno.EACCES, errno.EADDRINUSE))
'''

NODE_SERVER_TEST = '''const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const net = require('node:net');

const ports = process.env.EARENDEL_TEST_PORTS.split(',').map(Number);

test('server on a leased port answers real requests', async () => {
  assert.ok(ports.length >= 2);
  const server = http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/plain' });
    res.end('hello ' + req.url);
  });
  await new Promise((resolve, reject) => server.once('error', reject).listen(ports[0], '127.0.0.1', resolve));
  try {
    const reply = await fetch('http://127.0.0.1:' + ports[0] + '/x');
    assert.equal(reply.status, 200);
    assert.equal(await reply.text(), 'hello /x');
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test('any other port is denied', async () => {
  for (const port of [0, Math.max(...ports) + 1]) {
    const server = net.createServer();
    const error = await new Promise((resolve) => {
      server.once('error', resolve).listen(port, '127.0.0.1', () => { server.close(); resolve(null); });
    });
    assert.ok(error && ['EPERM', 'EACCES'].includes(error.code), 'port ' + port + ': ' + (error && error.code));
  }
});
'''

COMMAND_SERVER = '''import http.server, os, threading, urllib.request
port = int(os.environ['EARENDEL_TEST_PORTS'].split(',')[0])
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204); self.end_headers()
    def log_message(self, *a): pass
server = http.server.ThreadingHTTPServer(('127.0.0.1', port), H)
threading.Thread(target=server.serve_forever, daemon=True).start()
print('status', urllib.request.urlopen('http://127.0.0.1:%d/' % port, timeout=5).status)
server.shutdown()
'''


SIGNAL_TEST = """import errno, os, signal, subprocess, sys, unittest


class Signals(unittest.TestCase):
    def test_own_child_can_be_stopped(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        child.terminate()
        self.assertEqual(child.wait(5), -signal.SIGTERM)

    def test_other_processes_cannot_be_signalled(self):
        with self.assertRaises(OSError) as caught:
            os.kill(OTHER_PID, signal.SIGTERM)
        self.assertIn(caught.exception.errno, (errno.EPERM, errno.EACCES))
"""

# The server the sandbox-rules snippet starts: a tiny stand-in for a delivered program.
PYTHON_APP = """import http.server, os


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'ok'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    server = http.server.ThreadingHTTPServer(('127.0.0.1', int(os.environ.get('PORT', '8080'))), Handler)
    print('listening', flush=True)
    server.serve_forever()
"""


@unittest.skipUnless(SANDBOX, 'macOS sandbox required')
class LeasedTestPortsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Workspace(Path(self.temp.name) / 'project')

    def assert_released(self):
        for port in self.workspace.last_test_ports:
            for family, address in ((socket.AF_INET, '127.0.0.1'), (socket.AF_INET6, '::1')):
                with socket.socket(family) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # closed connections may linger
                    s.bind((address, port))             # nothing of the run holds the port any more

    async def test_python_test_starts_a_real_server_on_a_leased_port(self):
        # Every non-loopback address of this Mac (LAN, link-local, VPN), as bind tuples without port.
        others = sorted((int(f), a) for f, a in _local_addresses() if a[0] not in ('127.0.0.1', '::1'))
        self.assertTrue(others)
        self.workspace.write_file('tests/test_server.py', 'OTHER_ADDRESSES = ' + repr(others) + '\n'
                                  + PYTHON_SERVER_TEST)
        result = await self.workspace.run('python_test')
        self.assertTrue(result['ok'], result['stderr'][-2000:])
        self.assertIn('Ran 2 tests', result['stderr'])
        self.assertEqual(len(self.workspace.last_test_ports), TEST_PORT_COUNT)
        self.assert_released()

    async def test_node_test_starts_a_real_server_on_a_leased_port(self):
        if not self.workspace._tools['node']:
            self.skipTest('node required')
        self.workspace.write_file('server.test.js', NODE_SERVER_TEST)
        result = await self.workspace.run('node_test', 'server.test.js')
        self.assertTrue(result['ok'], (result['stdout'] + result['stderr'])[-2000:])
        self.assertRegex(result['stdout'], r'[ℹ#] pass 2')
        self.assert_released()

    async def test_run_command_gets_leased_ports_too(self):
        self.workspace.write_file('serve.py', COMMAND_SERVER)
        result = await self.workspace.run_command(['python3', 'serve.py'])
        self.assertTrue(result['ok'], result['stderr'][-2000:])
        self.assertEqual(result['stdout'].strip(), 'status 204')
        self.assert_released()

    async def test_a_test_stops_its_own_child_server_but_cannot_signal_other_processes(self):
        import subprocess
        other = subprocess.Popen(['/bin/sleep', '60'])
        self.addCleanup(other.kill)
        self.workspace.write_file('tests/test_child.py', SIGNAL_TEST.replace('OTHER_PID', str(other.pid)))
        result = await self.workspace.run('python_test')
        self.assertTrue(result['ok'], result['stderr'][-2000:])
        self.assertIsNone(other.poll())

    async def test_the_node_skill_snippets_pass_in_the_sandbox(self):
        if not self.workspace._tools['node']:
            self.skipTest('node required')
        text = (Path(__file__).resolve().parents[1] / 'scripts/developer-skills/node-http-server.md').read_text()
        blocks = dict(re.findall(r'## (\S+) \(verified[^\n]*\n```js\n(.*?)```', text, re.S))
        self.assertEqual(sorted(blocks), ['server.js', 'server.test.js'])
        for name, code in blocks.items():
            self.workspace.write_file(name, code)
        result = await self.workspace.run('node_test', 'server.test.js', timeout=60)
        self.assertTrue(result['ok'], (result['stdout'] + result['stderr'])[-2000:])
        self.assertRegex(result['stdout'], r'[ℹ#] pass 4')

    async def test_the_sandbox_rules_python_snippet_passes(self):
        text = (Path(__file__).resolve().parents[1] / 'scripts/developer-skills/sandbox-rules.md').read_text()
        code = re.search(r'```python\n(.*?)```', text, re.S).group(1)
        self.workspace.write_file('server.py', PYTHON_APP)
        self.workspace.write_file('tests/test_server.py', code)
        result = await self.workspace.run('python_test')
        self.assertTrue(result['ok'], result['stderr'][-2000:])

    def test_policy_names_only_the_exact_leased_ports(self):
        private = self.workspace.root / '.earendel-tmp' / 'policy'
        policy = self.workspace._policy(private, test_ports=(40001, 40002))
        network = [line for line in policy.splitlines() if 'network' in line]
        self.assertEqual(network, ['(allow network-inbound (local tcp "localhost:40001"))',
                                   '(allow network-outbound (remote tcp "localhost:40001"))',
                                   '(allow network-inbound (local tcp "localhost:40002"))',
                                   '(allow network-outbound (remote tcp "localhost:40002"))'])
        self.assertNotIn('network', self.workspace._policy(private))
        for invalid in ((0,), (70000,), ('40001',), (True,)):
            with self.assertRaises(ValueError):
                self.workspace._policy(private, test_ports=invalid)


if __name__ == '__main__':
    unittest.main()
