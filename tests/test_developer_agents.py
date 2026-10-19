"""External-agent actor: a fake local agent script stands in for Codex/OpenCode/Goose."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_agents as agents
from developer_agents import ExternalAgentJob, ModelProxy, agent_command, sandbox_profile
from test_developer_tools import MemoryWorkspace, contract, verdict


class FakeAgent:
    """Replaces agent_command with a shell script run under the real outer sandbox."""

    def __init__(self, scripts):
        self.scripts, self.prompts = list(scripts), []

    def __call__(self, name, binary, model, prompt, workdir, agent_home, model_port):
        self.port = model_port
        self.prompts.append(prompt)
        return ['/bin/sh', '-c', self.scripts.pop(0)], {'HOME': str(agent_home), 'PATH': '/usr/bin:/bin'}


@unittest.skipUnless(shutil.which('sandbox-exec'), 'needs sandbox-exec')
class ExternalAgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory, True)

    async def run_job(self, scripts, workspace=None, reviews=(verdict(),), **extra):
        workspace = workspace or MemoryWorkspace()
        queue = list(reviews)

        async def reviewer(model, messages, timeout):
            return queue.pop(0), {}
        fake = FakeAgent(scripts)
        job = ExternalAgentJob(workspace, contract(**extra), 'model', 'codex', '/bin/sh',
                               self.directory / 'work', self.directory / 'home', reviewer=reviewer,
                               log_dir=self.directory)
        with patch('developer_agents.agent_command', fake):
            result = await job.run()
        return job, result, workspace, fake

    async def test_sources_are_imported_and_certified_by_the_host(self):
        script = ('mkdir -p build tests .codex && printf "fn main() {}\\n" > main.rs && '
                  'printf "notes" > tests/notes.txt && printf "\\000\\001" > build/app && '
                  'printf "secret" > .codex/state && printf "\\377\\376" > blob.bin')
        job, result, workspace, fake = await self.run_job([script])
        self.assertTrue(result['ok'])
        self.assertEqual(sorted(workspace.files), ['main.rs', 'tests/notes.txt'])
        self.assertEqual([r[0] for r in workspace.runs], ['rust_build', 'rust_test'])
        self.assertEqual(workspace.exports, 1)
        self.assertIn('blob.bin', job.passes[0]['import']['skipped'])

    async def test_host_support_changes_are_never_imported(self):
        script = 'printf "fn main() {}\\n" > main.rs && printf "// hijacked" > earendel_macos.rs'
        job, result, workspace, fake = await self.run_job([script], needs_launch=True)
        self.assertNotIn('hijacked', workspace.files['earendel_macos.rs'])
        self.assertTrue(job.passes[0]['import']['support_modified_by_agent'])
        # The scratch copy is restored so a later pass cannot build on the change.
        self.assertNotIn('hijacked', (self.directory / 'work' / 'earendel_macos.rs').read_text())
        self.assertIn('<host_support path="earendel_macos.rs" read_only="true">', fake.prompts[0])

    async def test_failed_host_check_starts_another_pass_with_the_real_result(self):
        workspace = MemoryWorkspace()
        failing = {'ok': False, 'exit_code': 101, 'stdout': '', 'stderr': 'test t ... FAILED'}
        workspace.results['rust_test'] = lambda ws: dict(failing if 'bug' in ws.files['main.rs'] else
                                                         {'ok': True, 'exit_code': 0, 'stdout': 'running 1 test\n\ntest result: ok. 1 passed; 0 failed',
                                                          'stderr': ''})
        job, result, workspace, fake = await self.run_job(
            ['printf "fn main() { bug(); }" > main.rs', 'printf "fn main() {}" > main.rs'], workspace)
        self.assertTrue(result['ok'])
        self.assertEqual(result['passes'], 2)
        self.assertIn('test t ... FAILED', fake.prompts[1])
        self.assertIn('mandatory_checks', fake.prompts[1])

    async def test_agent_process_is_confined(self):
        home = Path.home()
        escape = home / f'.earendel-agent-escape-{self.id().rsplit(".", 1)[-1]}'
        folders = Path(os.environ.get('TMPDIR', '/private/var/folders')).resolve()
        script = (f'printf "fn main() {{}}" > main.rs; echo x > {escape}; '
                  f'ls {home}/.ssh > ssh.txt 2>&1; ls {folders} > folders.txt 2>&1; '
                  '/usr/bin/open -a Calculator > open.txt 2>&1; '
                  'curl -sS -m 3 --unix-socket /var/run/docker.sock http://x/ > sock.txt 2>&1; '
                  'curl -sS -m 3 http://127.0.0.1:11434/api/version > ollama.txt 2>&1; '
                  'curl -sS -m 3 https://example.com > net.txt 2>&1; echo done > done.txt')
        job, result, workspace, fake = await self.run_job([script])
        self.assertFalse(escape.exists())
        self.assertIn('Operation not permitted', workspace.files['ssh.txt'])
        self.assertTrue(workspace.files['net.txt'].strip())  # curl reports the refused connection
        self.assertNotIn('<html', workspace.files['net.txt'].lower())
        self.assertEqual(workspace.files['done.txt'], 'done\n')
        self.assertIn('Operation not permitted', workspace.files['folders.txt'])
        self.assertTrue(workspace.files['open.txt'].strip())  # exec of open is refused
        self.assertNotIn('version', workspace.files['ollama.txt'])  # only the proxy port is reachable
        self.assertNotIn('{', workspace.files['sock.txt'])

    @unittest.skipUnless(shutil.which('rustc'), 'needs rustc')
    async def test_rust_builds_inside_the_hardened_sandbox(self):
        script = ('printf "fn add(a: i32, b: i32) -> i32 { a + b }\\nfn main() { println!(\\"{}\\", add(2, 3)); }\\n'
                  '#[cfg(test)] mod t { use super::*; #[test] fn adds() { assert_eq!(add(2, 3), 5); } }\\n" > main.rs && '
                  'mkdir -p build && rustc --edition=2021 --test main.rs -o build/tests > out.txt 2>&1 && '
                  './build/tests >> out.txt 2>&1')
        real = agents.agent_command  # the real Codex environment (HOME, TMPDIR, toolchain paths)
        with patch('developer_agents.agent_command', lambda *a: (['/bin/sh', '-c', script],
                                                                 real('codex', '/bin/sh', 'm', 'p', *a[4:7])[1])):
            job = ExternalAgentJob(MemoryWorkspace(), contract(), 'model', 'codex', '/bin/sh',
                                   self.directory / 'work', self.directory / 'home',
                                   reviewer=lambda *a, **k: asyncio.sleep(0, (verdict(), {})))
            await job.run()
        self.assertIn('test result: ok. 1 passed', job.workspace.files['out.txt'])

    def test_commands_take_no_shell_and_pin_local_endpoints(self):
        for name in ('codex', 'opencode', 'goose'):
            argv, env = agent_command(name, '/opt/agent/bin/' + name, 'm:tag', 'do "x"; rm -rf /',
                                      self.directory, self.directory)
            self.assertEqual(argv[0], '/opt/agent/bin/' + name)
            self.assertEqual(argv[-1], 'do "x"; rm -rf /')
            self.assertEqual(env['HOME'], str(self.directory))
        config = json.loads((self.directory / 'opencode.json').read_text())
        self.assertEqual(config['provider']['ollama']['options']['baseURL'], 'http://127.0.0.1:11434/v1')
        self.assertEqual(config['permission']['webfetch'], 'deny')
        # OpenCode cuts requests at 5 min by default; Medium needs longer on one Ollama slot.
        self.assertEqual(config['provider']['ollama']['options']['headerTimeout'], 1800000)
        # Each agent is told the server's context so it compacts before the proxy refuses.
        limit = agents.AGENT_CONTEXT_TOKENS
        self.assertEqual(config['provider']['ollama']['models']['m:tag']['limit']['context'], limit)
        self.assertEqual(agent_command('goose', '/g', 'm', 'p', self.directory, self.directory)[1]['GOOSE_CONTEXT_LIMIT'], str(limit))
        self.assertIn(f'model_context_window={limit}', agent_command('codex', '/c', 'm', 'p', self.directory, self.directory)[0])
        profile = sandbox_profile(self.directory, self.directory, [], 50123)
        self.assertIn('(deny network-outbound)', profile)
        self.assertIn('(remote ip "localhost:50123")', profile)
        self.assertNotIn('unix-socket', profile)

    def test_relative_paths_are_made_absolute(self):
        job = ExternalAgentJob(MemoryWorkspace(), contract(), 'm', 'codex', '/bin/sh', 'rel/work', 'rel/home')
        self.assertTrue(job.workdir.is_absolute() and job.agent_home.is_absolute())

    def test_unknown_agent_is_refused(self):
        with self.assertRaises(ValueError):
            agent_command('aider', '/bin/sh', 'm', 'p', self.directory, self.directory)


class ModelProxyTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_inference_for_the_pinned_model_is_forwarded(self):
        seen = []

        bodies = []

        async def upstream(reader, writer):
            head = await reader.readuntil(b'\r\n\r\n')
            seen.append(head.split(b' ')[1].decode())
            length = int(next((l.split(b':')[1] for l in head.split(b'\r\n') if l.lower().startswith(b'content-length')), b'0'))
            bodies.append(json.loads(await reader.readexactly(length)) if length else None)
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok')
            await writer.drain()
            writer.close()
        server = await asyncio.start_server(upstream, '127.0.0.1', 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        proxy = await ModelProxy('pinned', upstream_port=server.sockets[0].getsockname()[1]).start()
        self.addAsyncCleanup(proxy.close)

        async def send(method, path, body=None):
            reader, writer = await asyncio.open_connection('127.0.0.1', proxy.port)
            payload = json.dumps(body).encode() if body is not None else b''
            writer.write(f'{method} {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(payload)}\r\n\r\n'.encode()
                         + payload)
            await writer.drain()
            response = await reader.read()
            writer.close()
            return response.split(b' ')[1].decode()
        self.assertEqual(await send('POST', '/api/chat', {'model': 'pinned'}), '200')
        self.assertEqual(await send('POST', '/v1/chat/completions', {'model': 'pinned', 'reasoning_effort': 'high'}), '200')
        self.assertEqual(await send('GET', '/api/version'), '200')
        self.assertEqual(await send('POST', '/api/chat', {'model': 'other'}), '403')
        self.assertEqual(await send('DELETE', '/api/delete', {'model': 'pinned'}), '403')
        self.assertEqual(await send('POST', '/api/pull', {'model': 'pinned'}), '403')
        self.assertEqual(await send('POST', '/api/create', {'model': 'pinned'}), '403')
        # A prompt far beyond the server context (Goose sent 83k tokens to 32k) never reaches the engine.
        oversized = {'model': 'pinned', 'messages': [{'role': 'user', 'content': 'x' * agents.PROXY_PROMPT_BYTES}]}
        self.assertEqual(await send('POST', '/v1/chat/completions', oversized), '413')
        self.assertEqual(seen, ['/api/chat', '/v1/chat/completions', '/api/version'])
        # Host policy: thinking off on every inference route, whatever the agent asked for.
        self.assertEqual(bodies[0], {'model': 'pinned', 'think': False})
        self.assertEqual(bodies[1], {'model': 'pinned', 'reasoning_effort': 'none'})
        self.assertEqual(proxy.refused, ['model', 'route', 'route', 'route', 'context_size'])

    async def test_close_drops_in_flight_streams_promptly(self):
        dropped = asyncio.Event()

        async def endless(reader, writer):
            await reader.readuntil(b'\r\n\r\n')
            await reader.readexactly(int(18))
            writer.write(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n')
            try:
                while True:  # an abandoned generation that would otherwise hold the model slot
                    writer.write(b'1\r\nx\r\n')
                    await writer.drain()
                    await asyncio.sleep(0.05)
            except (ConnectionError, OSError):
                dropped.set()
        server = await asyncio.start_server(endless, '127.0.0.1', 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        proxy = await ModelProxy('pinned', upstream_port=server.sockets[0].getsockname()[1]).start()
        reader, writer = await asyncio.open_connection('127.0.0.1', proxy.port)
        writer.write(b'POST /api/chat HTTP/1.1\r\nContent-Length: 18\r\n\r\n{"model":"pinned"}')
        await writer.drain()
        await reader.read(64)
        started = asyncio.get_running_loop().time()
        await proxy.close()
        self.assertLess(asyncio.get_running_loop().time() - started, 6)
        async with asyncio.timeout(5):
            await dropped.wait()
        writer.close()


if __name__ == '__main__':
    unittest.main()
