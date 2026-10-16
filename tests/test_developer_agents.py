"""External-agent actor: a fake local agent script stands in for Codex/OpenCode/Goose."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_agents as agents
from developer_agents import ExternalAgentJob, agent_command, sandbox_profile
from test_developer_tools import MemoryWorkspace, contract, verdict


class FakeAgent:
    """Replaces agent_command with a shell script run under the real outer sandbox."""

    def __init__(self, scripts):
        self.scripts, self.prompts = list(scripts), []

    def __call__(self, name, binary, model, prompt, workdir, agent_home):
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
                                                         {'ok': True, 'exit_code': 0, 'stdout': 'running 1 test',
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
        script = (f'printf "fn main() {{}}" > main.rs; echo x > {escape}; '
                  f'ls {home}/.ssh > ssh.txt 2>&1; '
                  'curl -sS -m 3 https://example.com > net.txt 2>&1; echo done > done.txt')
        job, result, workspace, fake = await self.run_job([script])
        self.assertFalse(escape.exists())
        self.assertIn('Operation not permitted', workspace.files['ssh.txt'])
        self.assertTrue(workspace.files['net.txt'].strip())  # curl reports the refused connection
        self.assertNotIn('<html', workspace.files['net.txt'].lower())
        self.assertEqual(workspace.files['done.txt'], 'done\n')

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
        profile = sandbox_profile(self.directory, self.directory, [])
        self.assertIn('(deny network-outbound)', profile)
        self.assertIn('(remote ip "localhost:11434")', profile)

    def test_unknown_agent_is_refused(self):
        with self.assertRaises(ValueError):
            agent_command('aider', '/bin/sh', 'm', 'p', self.directory, self.directory)


if __name__ == '__main__':
    unittest.main()
