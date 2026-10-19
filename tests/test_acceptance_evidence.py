"""Recorded false accepts (Medium baseline 2026-10-19): the acceptance path must catch them without
knowing the tasks. Fixtures in tests/fixtures/false_accepts are the delivered sources, unchanged."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from developer_jobs import test_evidence
from developer_workspace import Workspace
FIXTURES = ROOT / 'tests' / 'fixtures' / 'false_accepts'


class TestEvidence(unittest.TestCase):
    def test_a_pass_needs_a_runner_summary_with_tests_and_no_failures(self):
        self.assertEqual(test_evidence('rust_test', 'running 3 tests\ntest result: ok. 3 passed; 0 failed; 0 ignored'), (3, 0))
        self.assertEqual(test_evidence('python_test', 'test_a ... ok\n\nRan 2 tests in 0.01s\n\nOK\n'), (2, 0))
        self.assertEqual(test_evidence('node_test', 'ℹ tests 14\nℹ suites 0\nℹ pass 11\nℹ fail 3\n'), (14, 3))
        self.assertEqual(test_evidence('node_test', '# tests 4\n# pass 4\n# fail 0\n'), (4, 0))
        self.assertEqual(test_evidence('node_test', 'TAP version 13\n# Subtest: x\nok 1 - x\n1..1\n# tests 1\n# fail 0\n'), (1, 0))
        for profile, output in (('node_test', ''), ('python_test', 'something printed'), ('rust_test', 'running 0 tests\n')):
            with self.subTest(profile=profile):
                self.assertIsNone(test_evidence(profile, output) if profile != 'rust_test' else None)
        self.assertEqual(test_evidence('rust_test', 'test result: ok. 0 passed; 0 failed'), (0, 0))


@unittest.skipUnless(Path('/usr/bin/sandbox-exec').exists(), 'macOS sandbox required')
class SilentTestRunIsNotAPass(unittest.IsolatedAsyncioTestCase):
    async def test_recorded_kv_suite_that_exits_0_without_output_fails_the_host_check(self):
        from developer_tools import ToolLoopJob
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'project'
            shutil.copytree(FIXTURES / 'kv', project)
            workspace = Workspace(project)
            if not workspace._tools['node'] or not workspace._node_isolation_supported:
                self.skipTest('node with --test-isolation=none required')
            job = ToolLoopJob(workspace, {'request': 'x', 'runtime': 'node', 'role': 'backend', 'limit_s': 600},
                              'fixture', chat=None, reviewer=None)
            row = await job.run_one_check({'profile': 'node_test', 'path': ''}, 1, 'finish')
            self.assertFalse(row['ok'], row)
            self.assertEqual(row['reason'], 'no_test_summary')


if __name__ == '__main__':
    unittest.main()
