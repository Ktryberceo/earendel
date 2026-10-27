"""The Claude actor runs a bench task inside Earendel with only the bridge's tools, and is audited."""
import io
import json
from pathlib import Path
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bench' / 'tools'))
import claude_actor as actor

PASS = {'verdict': 'pass', 'summary': 'all cases', 'seconds': 1.0}

# A fake bridge: plays the job by writing one request, waiting for the reply, then job.json.
FAKE_SERVE = textwrap.dedent('''
    import json, sys, time
    from pathlib import Path
    out = Path(sys.argv[1]); ex = out / 'exchange'; ex.mkdir(parents=True, exist_ok=True)
    (ex / 'request-1.json').write_text(json.dumps({'turn': 1, 'new_messages': [], 'tools': []}))
    while not (ex / 'reply-1.json').exists():
        time.sleep(0.05)
    (out / 'project').mkdir(exist_ok=True)
    (out / 'project' / 'main.py').write_text('print(1)\\n')
    (out / 'history.json').write_text('[]')
    (out / 'job.json').write_text(json.dumps({'ok': True, 'reason': None, 'review_model': 'heavy'}))
''')

# A fake agent: uses the MCP tools in-process (as Claude would through the server) and writes a stream.
FAKE_AGENT = textwrap.dedent('''
    import json, sys
    sys.path.insert(0, sys.argv[1])
    import claude_actor as actor
    out, extra = sys.argv[2], sys.argv[3]
    actor.call_tool(out, 'show', {}, wait=10)
    actor.call_tool(out, 'reply', {'content': 'ok', 'tool_calls': [{'name': 'finish', 'arguments': {}}]})
    actor.call_tool(out, 'write_gaps', {'text': '1. nothing missing'})
    tools = list(actor.ALLOWED)
    uses = [{'type': 'tool_use', 'id': 't1', 'name': 'mcp__earendel__show', 'input': {}}]
    if extra == 'bash':
        uses.append({'type': 'tool_use', 'id': 't2', 'name': 'Bash', 'input': {'command': 'ls /'}})
    for event in ({'type': 'system', 'subtype': 'init', 'tools': tools, 'model': 'claude-test-1'},
                  {'type': 'assistant', 'message': {'content': uses}},
                  {'type': 'result', 'num_turns': 3, 'total_cost_usd': 0.5, 'result': 'done'}):
        print(json.dumps(event))
''')


class ClaudeActorRun(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        base = Path(self.directory.name)
        self.out, self.results = base / 'output', base / 'results.jsonl'
        (base / 'serve.py').write_text(FAKE_SERVE)
        (base / 'agent.py').write_text(FAKE_AGENT)
        self.base = base
        task_dir = base / 'tasks' / 'x-demo'
        task_dir.mkdir(parents=True)
        (task_dir / 'request.txt').write_text('Scrivi un progetto Python.')
        (task_dir / 'verify.py').write_text('')
        self.task = {'id': 'x-demo', 'domain': 'software', 'difficulty': 2, 'kind': 'hidden', 'dir': task_dir}

    def run_task(self, extra='none', verifier=PASS):
        evidence_of = {}

        def serve(task_id, out, host_model):
            evidence_of['out'] = out
            return [sys.executable, str(self.base / 'serve.py'), str(out)]

        def agent(model, config):
            return [sys.executable, str(self.base / 'agent.py'), str(ROOT / 'bench' / 'tools'),
                    str(evidence_of['out']), extra]
        runner = actor.claude_job_runner('claude-test-1', serve=serve, agent=agent, env=lambda: None,
                                         poll=0.05, gone_grace=0.5, gaps_grace=5, wall=60)
        seen = {}

        def verifier_runner(path, project, keep):
            seen['project'] = project
            return verifier
        line = actor.run_claude_task(self.task, model='claude-test-1', git='abc12345', results=self.results,
                                     out_root=self.out, job_runner=runner, verifier_runner=verifier_runner,
                                     today='2026-10-25', echo=lambda text: None)
        return line, seen

    def test_a_clean_run_records_the_actor_the_verdict_and_the_gaps(self):
        line, seen = self.run_task()
        rows = [json.loads(text) for text in self.results.read_text().splitlines()]
        self.assertEqual(rows, [line])
        self.assertEqual((line['outcome'], line['actor'], line['runner']), ('pass', 'claude', actor.RUNNER))
        self.assertEqual((line['model'], line['agent_model'], line['rounds']), ('claude-test-1', 'claude-test-1', 1))
        self.assertEqual(line['verifier']['verdict'], 'pass')
        self.assertTrue(line['audit']['valid'])
        self.assertEqual(line['agent_turns'], 3)
        evidence = Path(line['evidence'])
        self.assertEqual(Path(line['gaps']).read_text(), '1. nothing missing')
        self.assertEqual(seen['project'], evidence / 'project')
        for name in ('run.json', 'audit.json', 'agent-stream.jsonl', 'agent-calls.jsonl', 'mcp.json', 'exchange'):
            self.assertTrue((evidence / name).exists(), name)
        self.assertIn('minutes', line)

    def test_a_tool_outside_the_allowed_set_makes_the_run_invalid(self):
        line, _ = self.run_task(extra='bash')
        self.assertEqual(line['outcome'], 'invalid')
        self.assertFalse(line['audit']['valid'])
        self.assertEqual(line['audit']['outside'][0]['name'], 'Bash')
        self.assertIn('was pass', line['notes'])

    def test_an_agent_that_stops_early_ends_the_job_as_a_failure(self):
        def serve(task_id, out, host_model):
            return [sys.executable, '-c', 'import time; time.sleep(60)']
        runner = actor.claude_job_runner('m', serve=serve, agent=lambda m, c: [sys.executable, '-c', 'pass'],
                                         env=lambda: None, poll=0.05, gone_grace=0.2, wall=30)
        line = actor.run_claude_task(self.task, model='m', git='abc', results=self.results, out_root=self.out,
                                     job_runner=runner, verifier_runner=lambda *a: PASS, today='2026-10-25',
                                     echo=lambda text: None)
        self.assertEqual(line['job']['reason'], 'actor_stopped')
        self.assertEqual(line['outcome'], 'invalid')   # no session start in the stream either


class Restriction(unittest.TestCase):
    def test_the_agent_gets_no_built_in_tool_and_only_our_server(self):
        argv = actor.agent_argv('claude-x', '/tmp/mcp.json')
        self.assertEqual(argv[argv.index('--tools') + 1], '')
        self.assertEqual(argv[argv.index('--permission-mode') + 1], 'dontAsk')
        for flag in ('--strict-mcp-config', '--restricted', '--disable-slash-commands', '-p'):
            self.assertIn(flag, argv)
        allowed = argv[argv.index('--allowedTools') + 1:argv.index('--allowedTools') + 4]
        self.assertEqual(allowed, list(actor.ALLOWED))
        self.assertNotIn('--dangerously-skip-permissions', argv)
        self.assertIn('write_gaps', argv[argv.index('-p') + 1])
        self.assertNotIn('CLAUDECODE', actor.agent_env())

    def stream(self, *events):
        path = Path(tempfile.mkdtemp()) / 's.jsonl'
        path.write_text('\n'.join(json.dumps(e) for e in events) + '\nnot json\n')
        return path

    def test_audit(self):
        init = {'type': 'system', 'subtype': 'init', 'tools': list(actor.ALLOWED), 'model': 'm'}
        use = lambda name: {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': name, 'input': {}}]}}
        self.assertTrue(actor.audit(self.stream(init, use('mcp__earendel__reply')))['valid'])
        self.assertFalse(actor.audit(self.stream(init, use('Read')))['valid'])
        wider = {**init, 'tools': list(actor.ALLOWED) + ['Bash']}
        self.assertIn('other tools', actor.audit(self.stream(wider))['problems'][0])
        self.assertFalse(actor.audit(self.stream({**init, 'tools': []}))['valid'])
        self.assertFalse(actor.audit(Path('/nonexistent/stream'))['valid'])


class McpServer(unittest.TestCase):
    def test_protocol_and_tools(self):
        out = Path(tempfile.mkdtemp())
        (out / 'exchange').mkdir()
        (out / 'exchange' / 'request-1.json').write_text(json.dumps({'turn': 1, 'new_messages': ['hello']}))
        lines = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
                 {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                 {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
                 {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'show', 'arguments': {}}},
                 {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                  'params': {'name': 'reply', 'arguments': {'tool_calls': [{'arguments': {}}]}}},
                 {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                  'params': {'name': 'reply', 'arguments': {'content': 'x', 'tool_calls': []}}},
                 {'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call', 'params': {'name': 'show', 'arguments': {}}}]
        stdout = io.StringIO()
        original = actor.SHOW_WAIT_S
        actor.SHOW_WAIT_S = 0
        self.addCleanup(setattr, actor, 'SHOW_WAIT_S', original)
        actor.serve_mcp(out, io.StringIO('\n'.join(json.dumps(l) for l in lines)), stdout)
        answers = {a['id']: a for a in map(json.loads, stdout.getvalue().splitlines())}
        self.assertEqual(sorted(answers), [1, 2, 3, 4, 5, 6])
        self.assertEqual(answers[1]['result']['protocolVersion'], '2025-06-18')
        self.assertEqual([t['name'] for t in answers[2]['result']['tools']], list(actor.TOOLS))
        self.assertIn('hello', answers[3]['result']['content'][0]['text'])
        self.assertTrue(answers[4]['result']['isError'])
        self.assertEqual(answers[5]['result']['content'][0]['text'], 'reply 1 sent')
        self.assertIn('waiting', answers[6]['result']['content'][0]['text'])
        self.assertEqual(len((out / 'agent-calls.jsonl').read_text().splitlines()), 4)


if __name__ == '__main__':
    unittest.main()
