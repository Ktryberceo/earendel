"""Opt-in developer engine: the app setting, the job class the runtime builds, and the
plan actor's missing-tests guidance. No inference, network or app."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_runtime as runtime
import developer_settings
from developer_jobs import DeveloperJob
from developer_review_v2 import ReviewV2Mixin
from developer_tools import ToolLoopJob
from developer_workspace import Workspace

CONTRACT = {'runtime': 'python', 'role': 'backend', 'request': 'Create a program'}


class SettingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / developer_settings.FILE
        patcher = patch.object(developer_settings, 'path', return_value=self.file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_tool_loop_is_the_default_and_only_explicit_plan_selects_the_previous_engine(self):
        self.assertEqual(developer_settings.engine(), 'tools')  # no file
        for text in ('not json', '[]', '{"engine": "goose"}', '{"engine": true}', '{}', '{"engine": "tools"}'):
            self.file.write_text(text)
            self.assertEqual(developer_settings.engine(), 'tools', text)
        self.file.write_text(json.dumps({'engine': 'plan'}))
        self.assertEqual(developer_settings.engine(), 'plan')

    def test_impostazioni_avanzate_offers_the_previous_engine_by_what_it_does(self):
        packaging = Path(__file__).resolve().parents[1] / 'packaging'
        sections = (packaging / 'SettingsSections.swift').read_text()
        settings = (packaging / 'SettingsWindow.swift').read_text()
        # The row's title lives in the settings index (SettingsSections.swift), which the page reads.
        self.assertIn('title: L("Sviluppo con un piano per giro")', sections)
        self.assertIn('SettingsRow("onePlan", control: onePlan)', settings)
        self.assertNotIn('Sviluppo sperimentale', settings + sections)
        self.assertIn('return value["engine"] as? String == "plan"', sections)
        self.assertIn('value["engine"] = on ? "plan" : "tools"', sections)


class JobClassTests(unittest.TestCase):
    def choose(self, engine, contract=CONTRACT, inventory=None, failing=False):
        def listed():
            if failing:
                raise OSError('ollama unavailable')
            return inventory or {}
        with patch.object(developer_settings, 'engine', return_value=engine), \
             patch.object(runtime.heavy_model, 'inventory', side_effect=listed):
            return runtime.developer_job_class(contract)

    def test_plan_setting_builds_the_previous_engine(self):
        self.assertIs(self.choose('plan'), DeveloperJob)

    def test_default_setting_builds_the_tool_loop_with_review_v2(self):
        with patch.object(developer_settings, 'path', return_value=Path('/nonexistent/earendel/settings.json')), \
             patch.object(runtime.heavy_model, 'inventory', return_value={}):
            chosen = runtime.developer_job_class(CONTRACT)
        self.assertTrue(issubclass(chosen, ToolLoopJob) and issubclass(chosen, ReviewV2Mixin))

    def test_patched_runtime_symbol_is_still_what_the_default_returns(self):
        # Existing runtime tests replace runtime.DeveloperJob; the default must follow it.
        with patch.object(runtime, 'DeveloperJob') as replaced:
            self.assertIs(self.choose('plan'), replaced)

    def test_opt_in_builds_the_tool_loop_with_review_v2_by_heavy_when_installed(self):
        chosen = self.choose('tools', inventory={runtime.heavy_model.MODEL: {}})
        self.assertTrue(issubclass(chosen, ToolLoopJob) and issubclass(chosen, ReviewV2Mixin))
        self.assertEqual(chosen.review_v2_model, runtime.heavy_model.MODEL)
        self.assertTrue(chosen.review_v2_thinking)

    def test_without_heavy_the_job_model_reviews(self):
        self.assertIsNone(self.choose('tools', inventory={'other:tag': {}}).review_v2_model)
        self.assertIsNone(self.choose('tools', failing=True).review_v2_model)

    def test_migrations_and_read_only_verification_keep_the_current_engine(self):
        for extra in ({'needs_migration': True}, {'source_readonly': True}):
            self.assertIs(self.choose('tools', contract={**CONTRACT, **extra}), DeveloperJob)


class MissingTestsGuidanceTests(unittest.TestCase):
    def test_python_feedback_says_where_the_host_looks_for_tests(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.py', 'print(1)\n')
            job = DeveloperJob(workspace, CONTRACT, 'fixture')
            job.feedback = [{'profile': 'python_test', 'path': '', 'ok': False, 'exit_code': None,
                             'timed_out': False, 'reason': 'missing_tests'}]
            context = json.loads(job.context()[1]['content'])
        self.assertIn('inside a tests/ directory', context['required_action'])

    def test_no_guidance_without_the_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.py', 'print(1)\n')
            job = DeveloperJob(workspace, CONTRACT, 'fixture')
            job.feedback = [{'profile': 'python_test', 'path': '', 'ok': False, 'exit_code': 1,
                             'timed_out': False}]
            context = json.loads(job.context()[1]['content'])
        self.assertNotIn('tests/ directory', context['required_action'])


if __name__ == '__main__':
    unittest.main()
