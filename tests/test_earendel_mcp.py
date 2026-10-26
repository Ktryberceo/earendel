"""Earendel's MCP server: protocol shape, one build at a time, and `ok` only from the host's job."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import earendel_mcp as mcp


class FakeJob:
    """Stands in for the developer job; `release` lets a test hold a build in 'running'."""

    def __init__(self, result=None, error=None):
        self.result, self.error = result or {'ok': True}, error
        self.release, self.calls = threading.Event(), []

    def __call__(self, request, language, project, model, progress):
        self.calls.append((request, language, Path(project), model))
        progress('brief written')
        (Path(project) / 'main.py').write_text('print(1)\n')
        self.release.wait(5)
        if self.error:
            raise self.error
        return self.result


def wait_done(builds, build_id):
    for _ in range(200):
        status = builds.status(build_id)
        if status['state'] == 'done':
            return status
        time.sleep(0.01)
    raise AssertionError('build never finished')


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.job = FakeJob()
        self.builds = mcp.Builds(runner=self.job, root=Path(self.tmp.name), model='m')
        self.server = mcp.Server(self.builds)

    def tearDown(self):
        self.job.release.set()
        self.tmp.cleanup()

    def call(self, tool, **arguments):
        response = self.server.handle({'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
                                       'params': {'name': tool, 'arguments': arguments}})
        return response['result']

    def test_initialize_and_list_tools(self):
        init = self.server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}})
        self.assertEqual(init['result']['protocolVersion'], mcp.PROTOCOL)
        self.assertIn('tools', init['result']['capabilities'])
        self.assertIsNone(self.server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        names = [tool['name'] for tool in self.server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})['result']['tools']]
        self.assertEqual(names, ['start_build', 'build_status'])

    def test_unknown_method_is_a_json_rpc_error(self):
        response = self.server.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'resources/list'})
        self.assertEqual(response['error']['code'], -32601)

    def test_build_reports_progress_then_the_hosts_verdict(self):
        started = self.call('start_build', request='Scrivi un programma', language='python', name='Somma CSV')
        self.assertFalse(started['isError'])
        build_id = started['structuredContent']['build_id']
        running = self.call('build_status', build_id=build_id)['structuredContent']
        self.assertEqual(running['state'], 'running')
        self.job.release.set()
        done = wait_done(self.builds, build_id)
        self.assertTrue(done['ok'])
        self.assertIsNone(done['reason'])
        self.assertEqual(done['files'], ['main.py'])
        self.assertIn('brief written', done['progress'])
        request, language, project, model = self.job.calls[0]
        self.assertEqual((request, language, model), ('Scrivi un programma', 'python', 'm'))
        self.assertTrue(project.name.startswith('somma-csv-'))
        self.assertEqual(project.parent, Path(self.tmp.name))

    def test_a_second_build_is_refused_while_one_runs(self):
        self.call('start_build', request='uno', language='rust')
        second = self.call('start_build', request='due', language='rust')
        self.assertTrue(second['isError'])
        self.assertIn('one model job at a time', second['content'][0]['text'])
        self.assertEqual(len(self.job.calls), 1)

    def test_a_failed_or_crashed_job_is_not_ok(self):
        for job in (FakeJob(result={'ok': False, 'reason': 'turn_limit'}), FakeJob(error=RuntimeError('engine down'))):
            job.release.set()
            builds = mcp.Builds(runner=job, root=Path(self.tmp.name), model='m')
            status = wait_done(builds, builds.start('x', 'python'))
            self.assertFalse(status['ok'])
            self.assertTrue(status['reason'])

    def test_bad_arguments_are_tool_errors_not_crashes(self):
        for arguments in ({'request': '', 'language': 'python'}, {'request': 'x', 'language': 'cobol'},
                          {'request': 'x' * (mcp.MAX_REQUEST + 1), 'language': 'python'}):
            with self.subTest(arguments=str(arguments)[:40]):
                self.assertTrue(self.call('start_build', **arguments)['isError'])
        self.assertTrue(self.call('build_status', build_id='nope')['isError'])
        self.assertTrue(self.call('rm_rf')['isError'])
        self.assertEqual(self.job.calls, [])

    def test_serve_speaks_newline_delimited_json(self):
        lines = [json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}), 'not json',
                 json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'})]
        out = io.StringIO()
        self.server.serve(io.StringIO('\n'.join(lines) + '\n'), out)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(replies[0], {'jsonrpc': '2.0', 'id': 1, 'result': {}})
        self.assertEqual(replies[1]['error']['code'], -32700)
        self.assertEqual(len(replies), 2)

    def test_malformed_client_lines_get_errors_and_the_server_stays_up(self):
        # Rust session differential tests, 2026-10-26: each of these used to end the process.
        call = lambda params: json.dumps({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': params})
        wrong_types = [call([1]), call('x'), call({'name': 'start_build', 'arguments': [1]}),
                       call({'name': 'start_build', 'arguments': 'x'}),
                       call({'name': 'build_status', 'arguments': {'build_id': [1]}}),
                       call({'name': 'build_status', 'arguments': {'build_id': {'a': 1}}}),
                       call({'name': 7}), call({'name': True})]
        undecodable = [b'{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"n": ' + b'9' * 5000 + b'}}',
                       b'[' * 20000 + b']' * 20000, b'{"id": 1, "method": "\xff\xfe"}']
        surrogates = ['{"jsonrpc": "2.0", "id": 1, "method": "\\ud800"}', '{"jsonrpc": "2.0", "id": "\\udc00", "method": "ping"}']
        ping = json.dumps({'jsonrpc': '2.0', 'id': 99, 'method': 'ping'})
        lines = [line.encode() for line in wrong_types + surrogates] + undecodable + [ping.encode()]
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts' / 'earendel_mcp.py')],
                              input=b'\n'.join(lines) + b'\n', capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        replies = [json.loads(line) for line in done.stdout.decode('ascii').splitlines()]
        self.assertEqual(len(replies), len(lines))
        self.assertEqual(replies[-1], {'jsonrpc': '2.0', 'id': 99, 'result': {}})
        for reply in replies[:len(wrong_types)]:
            self.assertTrue(reply.get('error', {}).get('code') == -32602 or reply['result'].get('isError'), reply)
        too_many_digits, too_deep, bad_utf8 = replies[len(wrong_types) + len(surrogates):-1]
        self.assertEqual(too_many_digits['error']['code'], -32700)
        self.assertEqual(bad_utf8['error']['code'], -32700)
        self.assertIn(too_deep['error']['code'], (-32700, -32600))  # parse limit, or a non-object
        self.assertIn('error', replies[len(wrong_types)])  # unknown (surrogate) method

    def test_runs_as_a_stdio_process(self):
        request = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}) + '\n'
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts' / 'earendel_mcp.py')], input=request,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(json.loads(done.stdout)['result']['tools']), 2)


if __name__ == '__main__':
    unittest.main()
