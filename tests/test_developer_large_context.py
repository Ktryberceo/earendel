"""Complete actual Medium source after its first native SQLite-test attempt.

No inference, migration, generated-source repair or acceptance assertion. These
regressions exercise actor/critic rendering and authority on frozen evidence.
"""
import copy
import hashlib
import json
import re
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_jobs as jobs
from developer_context import decode_context, context_size, framed_context
from developer_intent import developer_request
from developer_review import with_reconsideration
from developer_workspace import Workspace

EVIDENCE = ROOT / 'output/ear-102/review-tools-dev-2026-10-10/first-retry'
RECORDED_RUNS = (ROOT / 'output/ear-102').is_dir()
RECORDED_RUNS_ABSENT = 'the recorded EAR-102 runs of 2026-10-10 (output/ear-102) are not in the public repository: they hold the development Mac\'s paths, and these tests check their exact bytes; they run where that folder exists'


# These tests exercise the plan context's overflow, compaction and fallbacks with fixtures sized
# for the 27648-byte budget of the old 32768 window, so they run at that budget. The production
# budget of the 262144 window (256K for every service, 2026-10-29) is pinned and exercised in
# test_context_budget_256k.py.
MECHANICS_BUDGET = 27648
import developer_jobs as _budget_jobs  # noqa: E402
_BUDGET_PATCHES = [patch.object(_budget_jobs, 'CONTEXT_BYTES', MECHANICS_BUDGET)]


def setUpModule():
    for budget_patch in _BUDGET_PATCHES:
        budget_patch.start()


def tearDownModule():
    for budget_patch in reversed(_BUDGET_PATCHES):
        budget_patch.stop()


@unittest.skipUnless(RECORDED_RUNS, RECORDED_RUNS_ABSENT)
class LargeActualContextTests(unittest.TestCase):
    def setUp(self):
        self.campaign = json.loads((EVIDENCE / 'campaign.json').read_text())
        self.receipt = json.loads((EVIDENCE / 'terminal-receipt.json').read_text())
        self.history = json.loads((EVIDENCE / 'terminal-history.json').read_text())['history']
        status = json.loads((EVIDENCE / 'terminal-freeze.json').read_text())['selected_data_status']
        self.binding = {key: status[key] for key in ('data_id', 'generation', 'original_sha256', 'current')}
        root = EVIDENCE / 'terminal-source'
        self.source = {path.relative_to(root).as_posix(): path.read_text()
                       for path in root.rglob('*') if path.is_file()}
        for row in self.receipt['partial_export']['sources']:
            raw = self.source[row['path']].encode()
            self.assertEqual((len(raw), hashlib.sha256(raw).hexdigest()), (row['bytes'], row['sha256']))
        self.assertEqual(sum(len(text.encode()) for text in self.source.values()), 20110)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = Workspace(Path(self.tmp.name).resolve() / 'copy')
        for path, text in self.source.items():
            self.workspace.write_file(path, text)
        self.workspace.data_store = Mock(return_value=Mock(inspect=Mock(return_value=copy.deepcopy(self.binding))))
        self.job = jobs.DeveloperJob(self.workspace, self.campaign['contract'], 'fixture',
                                    migration_binding=self.binding)
        self.job.history = copy.deepcopy(self.history[:-1])
        node_paths = iter(('app.mjs', 'server.mjs', 'server.test.mjs'))
        self.job.feedback = []
        for row in self.history:
            if row.get('phase') != 'check':
                continue
            item = {key: copy.deepcopy(value) for key, value in row.items() if key not in ('step', 'phase')}
            # Native history did not retain these paths. This fixture uses
            # explicit current check paths; it does not establish the native
            # missing_tests cause. Directory-vs-file was independently proved.
            item['path'] = ('migration.sql' if row['profile'] == 'sqlite_migrate' else
                            next(node_paths) if row['profile'] == 'node_check' else
                            'tests/test_migration.py' if row['profile'] == 'python_check' else '')
            self.job.feedback.append(item)

    def assert_complete(self, messages):
        context = decode_context(messages[1]['content'])
        self.assertEqual(context['source'], self.source)
        self.assertEqual(context['source_sha256'], {
            path: hashlib.sha256(text.encode()).hexdigest() for path, text in self.source.items()})
        self.assertEqual(context['request'], self.campaign['contract']['request'])
        self.assertLessEqual(context_size(messages), jobs.CONTEXT_BYTES)
        return context

    def relocate_traceback(self, result):
        # Captured diagnostics refer to the original qualification directory.
        # Replay their same source-relative locations in this isolated copy;
        # frozen raw evidence and history are never modified.
        result = copy.deepcopy(result)
        for path in re.findall(r'  File "([^"]+/tests/test_migration.py)"', result['stderr']):
            prefix = path[:-len('/tests/test_migration.py')]
            result['stderr'] = result['stderr'].replace(prefix, str(self.workspace.root))
        return result

    def test_actual_missing_tests_repair_preserves_all_sources_request_failures_and_authority(self):
        before = copy.deepcopy((self.job.feedback, self.job.history))
        messages = self.job.context()
        context = self.assert_complete(messages)
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - context_size(messages), 128)
        self.assertEqual(context['sqlite_migration']['selected_data'], self.binding)
        failed = next(row for row in context['last_feedback'] if row['profile'] == 'python_test')
        self.assertFalse(failed['ok'])
        self.assertEqual(failed['reason'], 'missing_tests')
        self.assertEqual((self.job.feedback, self.job.history), before)
        self.assertEqual(self.job._host_context_prerequisites, self.workspace.prerequisites())
        schema = jobs.plan_schema_for_messages(messages)
        self.assertIn('anyOf', schema)
        self.assertIn('sqlite_migrate', json.dumps(schema))
        self.assertEqual(jobs.CONTEXT_BYTES, 27648)
        self.assertEqual(jobs.GENERATION_LIMIT_S, 900)

    def test_actual_eight_test_errors_can_return_to_repair_without_dropping_source(self):
        independent = json.loads((EVIDENCE / 'independent-python-checks.json').read_text())
        result = self.relocate_traceback(next(row['result'] for row in independent['checks']
                      if row['profile'] == 'python_test' and row['path'] == 'tests'))
        self.assertFalse(result['ok'])
        self.assertIn('Ran 8 tests', result['stderr'])
        self.assertIn('FAILED (errors=3)', result['stderr'])
        self.job.feedback = [{**copy.deepcopy(result), 'profile': 'python_test', 'path': 'tests'}
                             if row['profile'] == 'python_test' else row
                             for row in self.job.feedback]
        messages = self.job.context()
        context = self.assert_complete(messages)
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - context_size(messages), 128)
        failed = next(row for row in context['last_feedback'] if row['profile'] == 'python_test')
        self.assertFalse(failed['ok'])
        self.assertEqual(failed['exit_code'], 1)
        self.assertNotIn('reason', failed)
        self.assertEqual(failed['stderr_sha256'], hashlib.sha256(result['stderr'].encode()).hexdigest())
        self.assertEqual(failed['stderr_raw_bytes'], len(result['stderr'].encode()))
        self.assertEqual(failed['stderr_tracebacks'], 3)
        self.assertEqual(failed['stderr_omitted_causes'], 0)
        self.assertEqual(len(failed['stderr_causes']), 2)
        self.assertIn('near "notnull": syntax error', failed['stderr_causes'][0][0])
        self.assertIn('no such table: contacts_v2', failed['stderr_causes'][1][0])

    def test_non_rust_projection_retains_unknown_facts_and_host_provenance(self):
        facts = {'compiler_children': 'future_rule', 'sdk_available': 'unknown',
                 'disabled_profiles': {'python_test': 'unavailable'},
                 'tools_available': {'rustc': 'unknown', 'node': True}, 'future_fact': 17}
        self.assertEqual(jobs.non_rust_context_prerequisites(facts), facts)
        original = self.workspace.prerequisites()
        self.job.context()
        self.assertEqual(self.job._host_context_prerequisites, original)
        self.assertEqual(self.workspace.prerequisites(), original)

    def test_actual_rejected_plan_preserves_checks_sources_and_allows_another_repair(self):
        evidence = ROOT / 'output/ear-102/framed-context-dev-2026-10-10/native-retry/terminal-freeze'
        history = json.loads((evidence / 'history.json').read_text())['history']
        self.source = {p.relative_to(evidence / 'sources').as_posix(): p.read_text()
                       for p in (evidence / 'sources').rglob('*') if p.is_file()}
        for path, text in self.source.items():
            self.workspace.write_file(path, text)
        self.job.history = copy.deepcopy(history[:-1])
        paths = iter(('app.mjs', 'server.mjs', 'server.test.mjs'))
        self.job.feedback = [{**{key: copy.deepcopy(value) for key, value in row.items()
                                if key not in ('phase', 'step')},
                              'path': ('migration.sql' if row['profile'] == 'sqlite_migrate' else
                                       next(paths) if row['profile'] == 'node_check' else 'tests')}
                             for row in history if row.get('phase') == 'check']
        rejected = next(row for row in history if row.get('phase') == 'plan')
        self.job.feedback.append({key: copy.deepcopy(rejected[key])
                                  for key in ('ok', 'reason', 'plan_error')})
        self.job.feedback = [self.relocate_traceback(row) if row.get('profile') == 'python_test'
                             else row for row in self.job.feedback]
        before = copy.deepcopy((self.job.feedback, self.job.history))
        messages = self.job.context()
        context = self.assert_complete(messages)
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - context_size(messages), 128)
        self.assertEqual(context['last_feedback'][-1]['plan_error'], rejected['plan_error'])
        failed = next(row for row in context['last_feedback'] if row.get('profile') == 'python_test')
        self.assertFalse(failed['ok'])
        self.assertEqual(failed['stderr_sha256'], hashlib.sha256(
            next(row['stderr'] for row in self.job.feedback if row.get('profile') == 'python_test').encode()).hexdigest())
        self.assertEqual((self.job.feedback, self.job.history), before)
        self.assertEqual(failed['stderr_causes'], [
            ['sqlite3.OperationalError: near "notnull": syntax error', ['tests/test_migration.py:65']],
            ['sqlite3.OperationalError: no such table: contacts_v2',
             ['tests/test_migration.py:162', 'tests/test_migration.py:133']]])
        full_files, edits = jobs.plan_schema_for_messages(messages)['anyOf']
        self.assertEqual(full_files['properties']['edits']['maxItems'], 0)
        self.assertEqual(edits['properties']['files']['maxItems'], 0)

    def test_ordinary_mixed_disjoint_plan_schema_is_retained(self):
        full_files, edits = jobs.plan_schema_for_messages(self.job.context())['anyOf']
        self.assertEqual(full_files['properties']['edits']['maxItems'], 32)
        self.assertEqual(edits['properties']['files']['maxItems'], 32)

    def test_actual_plan_feedback_checks_fit_after_exact_command_dedup(self):
        evidence = ROOT / 'output/ear-102/plan-feedback-dev-2026-10-10/native-retry/terminal-freeze'
        history = json.loads((evidence / 'history.json').read_text())['history']
        self.source = {p.relative_to(evidence / 'sources').as_posix(): p.read_text()
                       for p in (evidence / 'sources').rglob('*') if p.is_file()}
        for path, text in self.source.items():
            self.workspace.write_file(path, text)
        self.job.history = copy.deepcopy(history[:-1])
        # Legacy history omitted paths. These are explicit replay inputs, not
        # a claim of recovered native arguments. Both possible Python check
        # aliases retain the same source/error facts. New histories store paths.
        node_paths = iter(('app.mjs', 'server.mjs', 'server.test.mjs'))
        node_test_paths = iter(('server.test.mjs', ''))
        feedback = []
        for row in history:
            if row.get('phase') != 'check':
                continue
            profile = row['profile']
            path = (next(node_paths) if profile == 'node_check' else
                    next(node_test_paths) if profile == 'node_test' else
                    'tests/test_migration.py' if profile == 'python_check' else
                    'tests' if profile == 'python_test' else 'migration.sql')
            item = {**{k: copy.deepcopy(v) for k, v in row.items()
                       if k not in ('phase', 'step')}, 'path': path}
            feedback.append(self.relocate_traceback(item) if profile == 'python_test' else item)
        self.job.feedback = feedback
        with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
            self.job.context()
        seen, reduced = set(), []
        for row in feedback:
            identity = self.workspace.check_identity(row['profile'], row['path'])
            if identity not in seen:
                seen.add(identity)
                reduced.append(row)
        self.assertEqual(len(feedback) - len(reduced), 1)
        self.assertEqual([r['profile'] for r in reduced],
            ['python_check', 'python_test', 'node_test', 'node_check', 'node_check',
             'node_check', 'sqlite_migrate'])
        self.job.feedback = reduced
        retained = copy.deepcopy((self.job.feedback, self.job.history))
        context = self.assert_complete(self.job.context())
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - context_size(self.job.context()), 128)
        failed = next(r for r in context['last_feedback'] if r['profile'] == 'python_test')
        self.assertFalse(failed['ok'])
        self.assertEqual(failed['stderr_tracebacks'], 3)
        self.assertEqual(failed['stderr_omitted_causes'], 0)
        self.assertEqual(sum(len(e[1]) for e in failed['stderr_causes']), 3)
        self.assertEqual(context['sqlite_migration']['selected_data'], self.binding)
        self.assertEqual((self.job.feedback, self.job.history), retained)


    def test_unbound_traceback_retains_raw_failure_excerpt(self):
        independent = json.loads((EVIDENCE / 'independent-python-checks.json').read_text())
        result = self.relocate_traceback(next(row['result'] for row in independent['checks']
                      if row['profile'] == 'python_test' and row['path'] == 'tests'))
        result['stderr'] = result['stderr'].replace('/tests/test_migration.py', '/unadmitted.py')
        self.job.feedback = [{**copy.deepcopy(result), 'profile': 'python_test', 'path': 'tests'}
                             if row['profile'] == 'python_test' else row for row in self.job.feedback]
        context = self.assert_complete(self.job.context())
        failed = next(row for row in context['last_feedback'] if row['profile'] == 'python_test')
        self.assertFalse(failed['ok'])
        self.assertNotIn('stderr_causes', failed)
        self.assertIn('stderr', failed)
        self.assertEqual(failed['stderr_sha256'], hashlib.sha256(result['stderr'].encode()).hexdigest())

    def test_actual_collision_survives_valid_but_failed_round_with_complete_context(self):
        evidence = ROOT / 'output/ear-102/check-identity-repaired-dev-2026-10-10/native-retry'
        terminal = evidence / 'terminal-freeze'
        self.campaign = json.loads((evidence / 'campaign.json').read_text())
        self.source = {path.relative_to(terminal / 'sources').as_posix(): path.read_text()
                       for path in (terminal / 'sources').rglob('*') if path.is_file()}
        self.assertEqual(sum(len(text.encode()) for text in self.source.values()), 20093)
        for path, text in self.source.items():
            self.workspace.write_file(path, text)
        self.job.contract = self.campaign['contract']
        history = json.loads((terminal / 'history.json').read_text())['history']
        # Actual round2 rejection is followed by a valid round3 and failed
        # checks. Stop before round4's second rejection: feedback contains no
        # plan error, and recorded current paths need no reconstruction.
        self.job.history = copy.deepcopy([row for row in history if row.get('step', 5) <= 3])
        self.job.feedback = [self.relocate_traceback({key: copy.deepcopy(value)
                             for key, value in row.items() if key not in ('step', 'phase')})
                             for row in history if row.get('step') == 3 and row['phase'] == 'check']
        self.assertFalse(any(row.get('reason') == 'invalid_plan' for row in self.job.feedback))
        before = copy.deepcopy((self.job.feedback, self.job.history))
        messages = self.job.context()
        context = self.assert_complete(messages)
        self.assertIs(context['repair_representation_xor'], True)
        self.assertEqual(context['sqlite_migration']['selected_data'], self.binding)
        self.assertNotIn('Repeated missing-literal edits', context['current_task'])
        schema = jobs.plan_schema_for_messages(messages)
        files, edits = schema['anyOf']
        self.assertEqual(files['properties']['edits']['maxItems'], 0)
        self.assertEqual(edits['properties']['files']['maxItems'], 0)
        failed = [row for row in context['last_feedback']
                  if row.get('profile') == 'python_test' and row.get('ok') is False]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]['path'], 'tests')
        self.assertEqual((self.job.feedback, self.job.history), before)

    def test_actual_unchanged_repair_keeps_errors_and_complete_source_in_budget(self):
        terminal = ROOT / 'output/ear-102/persistent-collision-dev-2026-10-10/native-retry/terminal-freeze'
        campaign = json.loads((terminal / 'campaign-before.json').read_text())
        self.source = {path.relative_to(terminal / 'sources').as_posix(): path.read_text()
                       for path in (terminal / 'sources').rglob('*') if path.is_file()}
        for path, text in self.source.items():
            self.workspace.write_file(path, text)
        self.job.contract = campaign['contract']
        receipt = campaign['copied_data_receipt']
        self.binding = {key: copy.deepcopy(receipt[key]) for key in
                        ('data_id', 'generation', 'original_sha256')}
        self.binding['current'] = copy.deepcopy(receipt['current']['metadata'])
        self.job.migration_binding = self.binding
        self.workspace.data_store.return_value.inspect.return_value = copy.deepcopy(self.binding)
        history = json.loads((terminal / 'history.json').read_text())['history']
        self.job.history = copy.deepcopy(history[:-1])
        prerequisites = next(row['host_context_prerequisites'] for row in reversed(history)
                             if row.get('phase') == 'generation')
        self.workspace.prerequisites = Mock(return_value=copy.deepcopy(prerequisites))
        self.job.feedback = [self.relocate_traceback({key: copy.deepcopy(value)
                             for key, value in row.items() if key not in ('step', 'phase')})
                             for row in history if row.get('step') == 3 and row['phase'] == 'check']
        self.job.feedback.append({'ok': False, 'reason': 'source_change_required'})
        self.campaign = campaign
        before = copy.deepcopy((self.job.feedback, self.job.history, self.binding))
        messages = self.job.context()
        context = self.assert_complete(messages)
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - context_size(messages), 128)
        self.assertEqual(context['sqlite_migration']['selected_data'], self.binding)
        self.assertIs(context['repair_representation_xor'], True)
        self.assertIn('actual source repair', context['current_task'])
        self.assertIn('meaningful tests', context['current_task'])
        self.assertEqual(context['last_feedback'][-1],
                         {**self.job.feedback[-1], 'stdout': '', 'stderr': ''})
        failed = next(row for row in context['last_feedback'] if row.get('profile') == 'python_test')
        self.assertFalse(failed['ok'])
        self.assertEqual(failed['stderr_omitted_causes'], 0)
        self.assertEqual(failed['stderr_causes'], [
            ['sqlite3.OperationalError: near "notnull": syntax error', ['tests/test_migration.py:65']]])
        self.assertEqual(context['last_feedback_success_defaults'], jobs.SUCCESS_FEEDBACK_DEFAULTS)
        self.assertEqual([(row.get('profile'), row.get('path'),
                           row.get('ok', context['last_feedback_success_defaults']['ok']))
                          for row in context['last_feedback']],
                         [(row.get('profile'), row.get('path'), row['ok'])
                          for row in self.job.feedback])
        self.assertEqual((self.job.feedback, self.job.history, self.binding), before)
        # A different source diagnosis still needs its own exact repair advice.
        self.job.feedback[-1] = {'ok': False, 'reason': 'edit_source_overlap'}
        with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
            self.job.context()

    def test_independent_critic_full_source_contracts_fingerprint_and_freshness(self):
        messages = self.job.review_messages()
        context = self.assert_complete(messages)
        self.assertEqual(context['selected_data'], self.binding)
        self.assertIn('handleRequest(req,res)', context['runtime_environment'])
        self.assertIn('BEGIN/COMMIT/ROLLBACK', context['migration_environment'])
        self.assertNotIn('last_feedback', context)
        self.assertEqual(context['host_contract_bindings']['runtime_environment'],
                         hashlib.sha256(jobs.NODE_PREVIEW_SPEC.encode()).hexdigest())
        self.job.review_report = {key: context[key] for key in
                                 ('review_fingerprint', 'source_fingerprint', 'request_sha256')}
        self.job.review_report.update(finish=False, summary='A source-bound concern.')
        self.assertIsNotNone(self.job.current_review())
        self.workspace.write_file('tests/test_migration.py', self.source['tests/test_migration.py'] + '\n')
        self.assertIsNone(self.job.current_review())

    def configure_actual_passed_checks_with_static_concern(self):
        terminal = ROOT / 'output/ear-102/unchanged-context-dev-2026-10-10/native-retry/terminal-freeze'
        self.campaign = json.loads((terminal / 'campaign-before.json').read_text())
        self.source = {p.relative_to(terminal / 'sources').as_posix(): p.read_text()
                       for p in (terminal / 'sources').rglob('*') if p.is_file()}
        for path, text in self.source.items():
            self.workspace.write_file(path, text)
        receipt = self.campaign['copied_data_receipt']
        self.binding = {key: copy.deepcopy(receipt[key]) for key in
                        ('data_id', 'generation', 'original_sha256')}
        self.binding['current'] = copy.deepcopy(receipt['current']['metadata'])
        self.job.contract = self.campaign['contract']
        self.job.migration_binding = self.binding
        self.workspace.data_store.return_value.inspect.return_value = copy.deepcopy(self.binding)
        history = json.loads((terminal / 'history.json').read_text())['history']
        self.job.history = copy.deepcopy(history[:-1])
        prerequisites = next(row['host_context_prerequisites'] for row in reversed(history)
                             if row.get('phase') == 'generation')
        self.workspace.prerequisites = Mock(return_value=copy.deepcopy(prerequisites))
        self.job.feedback = [{key: copy.deepcopy(value) for key, value in row.items()
                              if key not in ('step', 'phase')}
                             for row in history if row.get('step') == 2 and row['phase'] == 'check']
        report = next(row for row in history if row['phase'] == 'review')
        self.job.model = report['model']
        self.actual_review_input_sha256 = report['review_input_sha256']
        self.job.review_report = {key: copy.deepcopy(value) for key, value in report.items()
                                  if key not in ('step', 'phase', 'scope', 'metrics',
                                                 'review_input_sha256', 'base_review_input_sha256')}
        self.job.review_status = 'concern'
        self.assertIsNotNone(self.job.current_review())
        self.assertEqual(sum(len(text.encode()) for text in self.source.values()), 20097)

    def test_actual_passed_python_tests_and_static_concern_fit_without_promoting_or_discarding_source(self):
        self.configure_actual_passed_checks_with_static_concern()
        original = copy.deepcopy((self.job.feedback, self.job.history, self.job.review_report, self.binding))
        compact = jobs.compact_migration_feedback
        with patch('developer_jobs.compact_migration_feedback', side_effect=lambda item, bounded, *args:
                   (bounded, False) if item.get('profile') == 'python_test' else compact(item, bounded, *args)):
            with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
                self.job.context()
        messages = self.job.context()
        context = self.assert_complete(messages)
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - context_size(messages), 64)
        self.assertFalse(context['model_review']['finish'])
        self.assertEqual(context['model_review']['summary_sha256'], self.job.review_report['summary_sha256'])
        self.assertIn('possibly mistaken static concern', context['current_task'])
        self.assertEqual(context['sqlite_migration']['selected_data'], self.binding)
        python = next(row for row in context['last_feedback'] if row['profile'] == 'python_test')
        observed = next(row for row in self.job.feedback if row['profile'] == 'python_test')
        self.assertEqual(python['stderr_counts'], {'tests': 8, 'pass': 8, 'skipped': 0})
        self.assertEqual(python['stderr_raw_bytes'], len(observed['stderr'].encode()))
        self.assertEqual(python['stderr_sha256'], hashlib.sha256(observed['stderr'].encode()).hexdigest())
        defaults = context['last_feedback_success_defaults']
        self.assertEqual([(row['profile'], row['path'], row.get('ok', defaults['ok']))
                          for row in context['last_feedback']],
                         [(row['profile'], row['path'], row['ok']) for row in self.job.feedback])
        self.assertFalse(next(row for row in context['last_feedback']
                              if row['profile'] == 'sqlite_migrate')['promoted'])
        self.assertEqual((self.job.feedback, self.job.history, self.job.review_report, self.binding), original)

    def test_large_passed_python_context_retains_completed_reconsideration_repair(self):
        self.configure_actual_passed_checks_with_static_concern()
        identity = self.job.review_identity(self.job.review_messages())
        self.job._review_attempt = {'identity': identity, 'checks': self.job.check_identity(),
                                   'report': self.job.review_report, 'reviewer': self.job.reviewer}
        self.job._review_reconsidered.add(identity)
        self.job._review_reconsideration_completed.add(identity)
        self.assertTrue(self.job.review_repair_required())
        original = copy.deepcopy((self.job.feedback, self.job.history, self.job.review_report, self.binding))
        messages = self.job.context()
        context = self.assert_complete(messages)
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - context_size(messages), 64)
        self.assertTrue(context['review_repair_required'])
        self.assertFalse(context['model_review']['finish'])
        self.assertIn('concrete defects', context['current_task'])
        self.assertIn('changed source', context['current_task'])
        self.assertIn('preserve', context['current_task'].lower())
        branches = jobs.plan_schema_for_messages(messages)['anyOf']
        self.assertTrue(all(row['properties']['finish']['enum'] == [False] for row in branches))
        self.assertEqual((self.job.feedback, self.job.history, self.job.review_report, self.binding), original)
        self.job.feedback.append({'ok': False, 'reason': 'edit_source_overlap'})
        with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
            self.job.context()

    def test_python_success_projection_rejects_unknown_skipped_failed_and_inconsistent_reports(self):
        self.configure_actual_passed_checks_with_static_concern()
        observed = next(row for row in self.job.feedback if row['profile'] == 'python_test')
        hashes = {path: hashlib.sha256(text.encode()).hexdigest() for path, text in self.source.items()}
        changes = [{'stdout': 'extra output'}, {'stderr': 'Ran 8 tests in 0.005s\n\nOK\n'},
                   {'stderr': observed['stderr'] + 'unexpected\n'},
                   {'stderr': observed['stderr'].replace('Ran 8 tests', 'Ran 7 tests')},
                   {'stderr': observed['stderr'].replace('Ran 8 tests', 'Ran ' + '9' * 5000 + ' tests')},
                   {'stderr': observed['stderr'].replace('... ok', "... skipped 'reason'", 1)},
                   {'stderr': observed['stderr'].replace('... ok', '... ERROR', 1)},
                   {'stderr': observed['stderr'].replace('0.005s', '9' * 400 + 's')},
                   {'ok': False}, {'exit_code': 1}, {'timed_out': True}, {'cancelled': True}]
        for changed in changes:
            item = {**copy.deepcopy(observed), **changed}
            bounded = {key: copy.deepcopy(value) for key, value in item.items() if key != 'artifacts'}
            with self.subTest(changed=list(changed)):
                self.assertEqual(jobs.compact_migration_feedback(item, bounded, self.binding, hashes),
                                 (bounded, False))

    def test_actual_concern_can_receive_bounded_reconsideration_without_losing_source_or_authority(self):
        self.configure_actual_passed_checks_with_static_concern()
        base = self.job.review_messages()
        original = self.assert_complete(base)
        # The historical model report retains its original input identity. The
        # corrected reviewer instruction is a new input, not a replay of it.
        self.assertEqual(self.actual_review_input_sha256,
                         'c10ac0b19a6f62504b9bd44bfafae5b1b048afa8a49bbb9df78c6b6670f12cac')
        current_input_sha256 = self.job.review_identity(base)
        self.assertNotEqual(current_input_sha256, self.actual_review_input_sha256)
        for key in ('review_fingerprint', 'source_fingerprint', 'request_sha256'):
            self.assertEqual(original[key], self.job.review_report[key])
        material = {'prior_concern': self.job.review_report['summary'],
                    'actor_response': 'é' * 48 + 'x' * 1952,
                    'base_review_input_sha256': current_input_sha256}
        before = copy.deepcopy((base, material, self.job.review_report, self.job.history))
        messages = with_reconsideration(base, material)
        context = decode_context(messages[1]['content'])
        self.assertLessEqual(context_size(messages), jobs.CONTEXT_BYTES)
        # Headroom guard; 256 B after the requirement-coverage sentence in the review prompt.
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - context_size(messages), 256)
        self.assertEqual({key: context[key] for key in original}, original)
        self.assertEqual(context['reconsideration']['base_review_input_sha256'], material['base_review_input_sha256'])
        for key in ('prior_concern', 'actor_response'):
            row = context['reconsideration'][key]
            self.assertEqual(row['sha256'], hashlib.sha256(material[key].encode()).hexdigest())
            self.assertEqual(row['raw_bytes'], len(material[key].encode()))
            start, end = row['excerpt'].split('\n[claim excerpt; middle omitted]\n')
            self.assertTrue(material[key].startswith(start))
            self.assertTrue(material[key].endswith(end))
            self.assertEqual(row['omitted_bytes'], row['raw_bytes'] - len((start + end).encode()))
        self.assertEqual((base, material, self.job.review_report, self.job.history), before)
        self.assertFalse(self.job.review_report['finish'])
        self.assertEqual(jobs.review_schema()['properties']['files']['maxItems'], 0)
        self.assertEqual(jobs.review_schema()['properties']['checks']['maxItems'], 0)
        for change in ({'runtime_environment': original['runtime_environment'] + '\nCustom API'},
                       {'host_support': {'path': 'unknown-host-api'}}, {'runtime': 'rust'}):
            altered = [base[0], {'role': 'user', 'content': framed_context({**original, **change})}]
            with self.subTest(change=list(change)), self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
                with_reconsideration(altered, material)

    def test_oversized_reconsideration_stays_closed(self):
        messages = self.job.review_messages()
        material = {'prior_concern': '😀' * 2000, 'actor_response': 'A' * 2000,
                    'base_review_input_sha256': 'a' * 64}
        with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
            with_reconsideration(messages, material)

    def test_rust_instruction_is_original_and_unknown_host_api_not_compacted(self):
        self.assertEqual(hashlib.sha256(jobs.actor_instruction('rust').encode()).hexdigest(),
                         '0376e67bc13a7e87ec62b004bfc7d39ace5d50539822449434c422482467273b')
        from developer_review import build_review_messages
        with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
            build_review_messages(self.campaign['contract']['request'], 'node', 'backend',
                self.source, None, selected_data=self.binding,
                migration_environment='Custom API ' + 'x' * 8000)


if __name__ == '__main__':
    unittest.main()
