"""Frozen native post-review context, without inference, SQL, or admission."""
import ast
import asyncio
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_jobs as jobs
from developer_intent import developer_request
from developer_workspace import Workspace
from developer_review import with_reconsideration, RECONSIDERATION_BYTES
from developer_context import decode_context, context_size

EVIDENCE = ROOT / 'output/ear-102/sqlite-context-repair-2026-10-10'
RECORDED_RUNS = (ROOT / 'output/ear-102').is_dir()
RECORDED_RUNS_ABSENT = 'the recorded EAR-102 runs of 2026-10-10 (output/ear-102) are not in the public repository: they hold the development Mac\'s paths, and these tests check their exact bytes; they run where that folder exists'
REQUEST = 'Modifica il backend Node del progetto chiamato progetto-26ffee7cb180 e migra la copia SQLite selezionata da v1 a v2. Conserva i sorgenti esistenti e le assertion dei test. Produci migration.sql e test significativi: aggiungi canonical_email TEXT NOT NULL senza DEFAULT, backfill lower(trim(email)) e indice UNIQUE su canonical_email; conserva id, name, email e tutte le righe. Transazione e user_version sono controllati dall’host: non gestirli nel SQL. Dichiara compatibile il vecchio reader e incompatibile il vecchio INSERT a tre colonne. Non installare dipendenze.'
BINDING = {'data_id': 'data-77edc01f54174f538754c5a26aa2bde7', 'generation': 1, 'original_sha256': '1c1a775f1de85dbf839d056eb7c7556895b7e4db00e2b6d791dbb5eff72441f6', 'current': {'schema_sha256': '8678a07a25067352ea736eb536f3b29441d37a9924cef586025ffa5a6b75a705', 'sha256': '1c1a775f1de85dbf839d056eb7c7556895b7e4db00e2b6d791dbb5eff72441f6', 'size': 8192, 'tables': [{'columns': [{'name': 'id', 'not_null': False, 'primary_key': 1, 'type': 'INTEGER'}, {'name': 'name', 'not_null': True, 'primary_key': 0, 'type': 'TEXT'}, {'name': 'email', 'not_null': True, 'primary_key': 0, 'type': 'TEXT'}], 'name': 'contacts', 'row_count': 3}], 'user_version': 1}}

# Representative meaningful test source for context growth only: it is neither
# a migration solution nor evidence of a newly executed/generated model test.
MIGRATION_UNITTEST = '''import sqlite3
import unittest
from pathlib import Path

class Migration(unittest.TestCase):
    def test_v2_rows_and_constraints(self):
        rows = [(1, 'Ada', ' A@EXAMPLE.COM '), (3, 'Béa', 'b@example.com'),
                (9, 'Chi', ' c@example.com ')]
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)')
        db.executemany('INSERT INTO contacts VALUES(?,?,?)', rows)
        sql = Path('migration.sql').read_text()
        self.assertNotIn('DEFAULT', sql.upper())
        db.executescript(sql)
        expected = [(*r, e) for r, e in zip(rows, ('a@example.com', 'b@example.com', 'c@example.com'))]
        self.assertEqual(db.execute('SELECT * FROM contacts ORDER BY id').fetchall(), expected)
        for value in (None, 'a@example.com'):
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('INSERT INTO contacts VALUES(10,?,?,?)', ('Z', 'z@example.com', value))
'''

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
class ContextFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.history = json.loads((EVIDENCE / 'terminal-history-1.json').read_text())['history']
        self.receipt = json.loads((EVIDENCE / 'terminal-receipt-1.json').read_text())
        self.sources = {p.name: p.read_text() for p in sorted((EVIDENCE / 'terminal-source-1').iterdir())}
        self.assertEqual(hashlib.sha256(REQUEST.encode()).hexdigest(), self.receipt['identity']['request_sha256'])
        for row in self.receipt['partial_export']['sources']:
            raw = self.sources[row['path']].encode()
            self.assertEqual((len(raw), hashlib.sha256(raw).hexdigest()), (row['bytes'], row['sha256']))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = Workspace(Path(self.tmp.name).resolve() / 'copy')
        for path, text in self.sources.items():
            self.workspace.write_file(path, text)
        self.workspace.data_store = Mock(return_value=Mock(inspect=Mock(return_value=copy.deepcopy(BINDING))))
        self.job = jobs.DeveloperJob(self.workspace, developer_request({'user_message': REQUEST}),
                                    'qwen3.8:27b', migration_binding=BINDING)
        self.job.history = copy.deepcopy(self.history[:-1])
        self.job.feedback = []
        paths = iter(('app.mjs', 'server.mjs', 'server.test.mjs'))
        for row in self.history:
            if row.get('phase') == 'check':
                item = {k: copy.deepcopy(v) for k, v in row.items() if k not in ('phase', 'step')}
                item['path'] = ('migration.sql' if item['profile'] == 'sqlite_migrate' else
                                next(paths) if item['profile'] == 'node_check' else '')
                self.job.feedback.append(item)
        report = next(row for row in self.history if row.get('phase') == 'review')
        self.job.review_report = {k: copy.deepcopy(v) for k, v in report.items()
                                 if k not in ('step', 'phase', 'scope', 'metrics')}
        # Historical concern predates the Node host-contract binding. Rebind
        # this fixture identity only; it is not a newly executed model review.
        identity = json.loads(self.job.review_messages()[1]['content'])
        for key in ('review_fingerprint', 'source_fingerprint', 'request_sha256'):
            self.job.review_report[key] = identity[key]
        self.job.review_status = 'concern'

    def assert_frozen_repair_fits(self):
        original = copy.deepcopy((self.job.feedback, self.job.history, self.job.review_report))
        with patch('developer_jobs.actor_instruction', return_value=jobs.INSTRUCTION), patch(
                'developer_jobs.compact_migration_feedback', side_effect=lambda item, bounded, *args: (bounded, False)), patch(
                'developer_jobs.compact_actor_prerequisites', side_effect=copy.deepcopy):
            with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
                self.job.context()
        messages = self.job.context()
        self.assertLessEqual(len(json.dumps(messages, ensure_ascii=False).encode()), jobs.CONTEXT_BYTES)
        value = json.loads(messages[1]['content'])
        self.assertEqual(value['source'], self.sources)
        self.assertEqual(value['request'], REQUEST)
        self.assertEqual(value['sqlite_migration']['selected_data'], BINDING)
        self.assertEqual(value['sqlite_migration']['host_contract'], jobs.SQLITE_MIGRATION_SPEC)
        self.assertEqual(value['prerequisites']['frontend_preview'], jobs.NODE_PREVIEW_SPEC)
        self.assertEqual(value['task_phase'], 'repair')
        self.assertFalse(value['model_review']['finish'])
        self.assertEqual(value['model_review']['summary_sha256'], self.job.review_report['summary_sha256'])
        self.assertEqual((self.job.feedback, self.job.history, self.job.review_report), original)
        migration = next(row for row in value['last_feedback'] if row['profile'] == 'sqlite_migrate')
        proof = migration['migration_proof']
        full = next(row for row in self.job.feedback if row['profile'] == 'sqlite_migrate')['migration_proof']
        if 'input_ref' not in proof:
            self.assertEqual(proof, full)
            self.assertTrue(migration['ok'])
            self.assertFalse(migration['promoted'])
            return
        self.assertEqual(proof['input_ref'], 'sqlite_migration.selected_data')
        self.assertEqual(proof['sql_sha256_ref'], 'source_sha256["migration.sql"]')
        self.assertEqual(proof['tables_ref'], 'sqlite_migration.selected_data.current.tables')
        tables = copy.deepcopy(BINDING['current']['tables'])
        for index, columns in proof['append_columns'].items():
            tables[int(index)]['columns'].extend(columns)
        self.assertEqual(tables, full['candidate']['tables'])
        self.assertEqual(proof['candidate'], {k: v for k, v in full['candidate'].items() if k != 'tables'})
        self.assertFalse(migration['promoted'])
        node = next(row for row in value['last_feedback'] if row['profile'] == 'node_test')
        self.assertEqual(node['stdout_counts'], {'tests': 9, 'suites': 0, 'pass': 9, 'fail': 0,
                                               'cancelled': 0, 'skipped': 0, 'todo': 0})
        self.assertEqual(node['stdout_sha256'], hashlib.sha256(self.job.feedback[0]['stdout'].encode()).hexdigest())
        self.assertTrue(node.get('ok', value['last_feedback_success_defaults']['ok']))
        self.assertEqual(value['last_feedback_success_defaults'], jobs.SUCCESS_FEEDBACK_DEFAULTS)

    def test_frozen_terminal_real_workspace_prerequisites_overflow_then_fit(self):
        self.assert_frozen_repair_fits()

    def test_frozen_terminal_minimal_prerequisites_overflow_then_fit(self):
        self.workspace.prerequisites = lambda: {'python3': True}
        # The established path still overflows even with a minimal host report.
        original = copy.deepcopy((self.job.feedback, self.job.history, self.job.review_report))
        with patch('developer_jobs.actor_instruction', return_value=jobs.INSTRUCTION), patch(
                'developer_jobs.compact_migration_feedback', side_effect=lambda item, bounded, *args: (bounded, False)):
            with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
                self.job.context()
        value = json.loads(self.job.context()[1]['content'])
        self.assertEqual(value['source'], self.sources)
        self.assertFalse(value['model_review']['finish'])
        self.assertEqual((self.job.feedback, self.job.history, self.job.review_report), original)

    def compact(self, item, binding=BINDING):
        bounded = copy.deepcopy(item)
        hashes = {path: hashlib.sha256(text.encode()).hexdigest() for path, text in self.sources.items()}
        return jobs.compact_migration_feedback(item, bounded, binding, hashes)

    def test_invalid_node_counts_and_failed_results_are_not_compacted(self):
        valid = self.job.feedback[0]
        for output in (valid['stdout'].replace('ℹ pass 9', 'ℹ pass 8'),
                       valid['stdout'] + '\nℹ tests 9\n', 'all tests passed',
                       valid['stdout'].replace('ℹ tests 9', 'ℹ tests 0'),
                       valid['stdout'].replace('ℹ fail 0', 'ℹ fail 1')):
            with self.subTest(output=output):
                item = {**valid, 'stdout': output}
                result, compacted = self.compact(item)
                self.assertFalse(compacted)
                self.assertEqual(result, item)
                self.assertNotIn('stdout_counts', result)
        for changed in ({'ok': False}, {'exit_code': 1}, {'cancelled': True}, {'timed_out': True}):
            item = {**valid, **changed}
            self.assertEqual(self.compact(item), (item, False))

    def test_tap_counts_are_observed_not_inferred_from_exit_zero(self):
        item = {**self.job.feedback[0], 'stdout': '# tests 3\n# suites 1\n# pass 1\n# fail 0\n# cancelled 0\n# skipped 1\n# todo 1\n'}
        result, compacted = self.compact(item)
        self.assertTrue(compacted)
        self.assertEqual(result['stdout_counts']['tests'], 3)
        self.assertEqual(result['stdout_counts']['pass'], 1)
        self.assertTrue(result.get('ok', jobs.SUCCESS_FEEDBACK_DEFAULTS['ok']))

    def test_foreign_or_stale_migration_proof_stays_integral(self):
        item = next(row for row in self.job.feedback if row['profile'] == 'sqlite_migrate')
        for key, value in (('data_id', 'data-' + 'f' * 32), ('input_sha256', 'f' * 64),
                           ('sql_sha256', 'f' * 64), ('base_version', 2)):
            row = copy.deepcopy(item)
            row['migration_proof'][key] = value
            self.assertEqual(self.compact(row), (row, False))
        self.assertEqual(self.compact(item, None), (item, False))
        row = {**item, 'stdout': '{"ok":true}'}
        self.assertEqual(self.compact(row), (row, False))

    def test_ordinary_context_and_tool_authority_are_unchanged(self):
        ordinary = jobs.DeveloperJob(self.workspace, developer_request({'user_message':
            'Modifica il backend Node del progetto chiamato rubrica.'}), 'qwen3.8:27b')
        ordinary.feedback = copy.deepcopy(self.job.feedback[:1])
        with patch('developer_jobs.compact_migration_feedback', side_effect=AssertionError('ordinary fallback')):
            messages = ordinary.context()
        value = json.loads(messages[1]['content'])
        self.assertNotIn('sqlite_migration', value)
        self.assertNotIn('last_feedback_success_defaults', value)
        self.assertEqual(value['prerequisites']['tools'], self.workspace.prerequisites()['tools'])
        self.assertNotIn('tools_available', value['prerequisites'])
        self.assertIsNone(ordinary._host_context_prerequisites)
        schema = jobs.plan_schema_for_messages(messages)
        self.assertNotIn('sqlite_migrate', json.dumps(schema))
        self.assertIn('sqlite_migrate', json.dumps(jobs.plan_schema_for_messages(self.job.context())))

    def test_node_real_workspace_retains_frozen_sources_plus_meaningful_test_with_margin(self):
        ast.parse(MIGRATION_UNITTEST)
        self.assertGreaterEqual(len(MIGRATION_UNITTEST.encode()), 1000)
        self.assertLess(len(MIGRATION_UNITTEST.encode()), 1250)
        self.workspace.write_file('test_migration.py', MIGRATION_UNITTEST)
        # A synthetic, source-bound concern fixture, not a new model review:
        # adding source legitimately changes its review identity.
        identity = json.loads(self.job.review_messages()[1]['content'])
        for key in ('review_fingerprint', 'source_fingerprint', 'request_sha256'):
            self.job.review_report[key] = identity[key]
        original = copy.deepcopy((self.job.feedback, self.job.history, self.job.review_report))
        with patch('developer_jobs.actor_instruction', return_value=jobs.INSTRUCTION):
            with self.assertRaisesRegex(ValueError, '^project_context_too_large$'):
                self.job.context()
        messages = self.job.context()
        size = len(json.dumps(messages, ensure_ascii=False).encode())
        self.assertGreaterEqual(jobs.CONTEXT_BYTES - size, 128)
        self.assertEqual(messages[0]['content'], jobs.NON_RUST_INSTRUCTION)
        value = json.loads(messages[1]['content'])
        self.assertEqual(value['source'], {**self.sources, 'test_migration.py': MIGRATION_UNITTEST})
        self.assertEqual(value['request'], REQUEST)
        self.assertEqual(value['sqlite_migration']['selected_data'], BINDING)
        self.assertEqual(value['sqlite_migration']['host_contract'], jobs.SQLITE_MIGRATION_SPEC)
        self.assertIn('Python sqlite3/unittest, synthetic DBs; python_test tests', jobs.SQLITE_MIGRATION_SPEC)
        self.assertEqual(value['prerequisites']['frontend_preview'], jobs.NODE_PREVIEW_SPEC)
        self.assertFalse(value['model_review']['finish'])
        self.assertEqual(value['task_phase'], 'repair')
        self.assertEqual((self.job.feedback, self.job.history, self.job.review_report), original)
        self.assertIn('sqlite_migrate', json.dumps(jobs.plan_schema_for_messages(messages)))
        # Every elided outcome field is explicitly recoverable, never guessed.
        defaults = value['last_feedback_success_defaults']
        for row, full in zip(value['last_feedback'], self.job.feedback):
            for field in ('ok', 'exit_code', 'timed_out', 'cancelled'):
                self.assertEqual(row.get(field, defaults[field]), full[field])
        base = self.job.review_messages()
        maximum = with_reconsideration(base, {'prior_concern': self.job.review_report['summary'],
            'actor_response': 'x' * 1952 + 'α' * 48,
            'base_review_input_sha256': self.job.review_identity(base)})
        self.assertLessEqual(context_size(maximum), jobs.CONTEXT_BYTES)
        critic = decode_context(maximum[1]['content'])
        self.assertEqual(critic['source'], value['source'])
        self.assertEqual(critic['request'], REQUEST)
        self.assertEqual(critic['runtime_environment'], jobs.COMPACT_NODE_PREVIEW_SPEC)
        self.assertEqual(critic['migration_environment'], jobs.COMPACT_SQLITE_MIGRATION_SPEC)
        for field, full in (('runtime_environment', jobs.NODE_PREVIEW_SPEC),
                            ('migration_environment', jobs.SQLITE_MIGRATION_SPEC)):
            self.assertEqual(critic['host_contract_bindings'][field], hashlib.sha256(full.encode()).hexdigest())
        original_critic = decode_context(base[1]['content'])
        for key in ('review_fingerprint', 'source_fingerprint', 'request_sha256', 'selected_data'):
            self.assertEqual(critic[key], original_critic[key])

    def test_success_defaults_do_not_change_failed_timed_cancelled_feedback(self):
        for outcome in ({'ok': False, 'exit_code': 1, 'timed_out': False, 'cancelled': False},
                        {'ok': False, 'exit_code': -15, 'timed_out': True, 'cancelled': False},
                        {'ok': False, 'exit_code': -15, 'timed_out': False, 'cancelled': True}):
            with self.subTest(outcome=outcome):
                row = {'profile': 'python_test', 'path': 'tests', 'stdout': 'Ran 1 test; synthetic failure',
                       'stderr': 'specific failure remains', **outcome}
                self.job.feedback = [*self.job.feedback[:5], row]
                original = copy.deepcopy((self.job.feedback, self.job.history, self.job.review_report))
                value = json.loads(self.job.context()[1]['content'])
                actual = value['last_feedback'][-1]
                for field, expected in row.items():
                    self.assertEqual(actual[field], expected)
                self.assertEqual(value['task_phase'], 'repair')
                self.assertFalse(value['model_review']['finish'])
                self.assertEqual(value['source'], self.sources)
                self.assertEqual(value['request'], REQUEST)
                self.assertEqual(value['sqlite_migration']['selected_data'], BINDING)
                self.assertEqual(value['sqlite_migration']['host_contract'], jobs.SQLITE_MIGRATION_SPEC)
                self.assertEqual(value['prerequisites']['frontend_preview'], jobs.NODE_PREVIEW_SPEC)
                self.assertEqual((self.job.feedback, self.job.history, self.job.review_report), original)

    def test_last_fallback_is_independent_of_external_executable_path_lengths(self):
        self.workspace.write_file('test_migration.py', MIGRATION_UNITTEST)
        identity = json.loads(self.job.review_messages()[1]['content'])
        for key in ('review_fingerprint', 'source_fingerprint', 'request_sha256'):
            self.job.review_report[key] = identity[key]
        original = copy.deepcopy((self.job.feedback, self.job.history, self.job.review_report))
        actual = self.workspace.prerequisites()
        original_tools = copy.deepcopy(self.workspace._tools)
        contexts = []
        for prefix in ('/external/Test Dev.app/Contents/Resources/' + 'directory/' * 10,
                       '/external/' + 'long-directory/' * 50):
            metadata = {**copy.deepcopy(actual), 'tools': {
                name: prefix + '/bin/' + name if path else None
                for name, path in actual['tools'].items()}}
            # Explicit unavailable/available host-selected tools: no execution
            # occurs through these synthetic paths or these availability facts.
            metadata['tools']['future_host_tool'] = None
            metadata['tools']['empty_host_tool'] = ''
            self.workspace.prerequisites = lambda: metadata
            with patch('developer_jobs.compact_actor_prerequisites', side_effect=copy.deepcopy):
                # Framing may now fit a previously over-escaped representation.
                # If it fits, the unavailable compactor must not lose tool paths.
                try:
                    fallback = self.job.context()
                except ValueError as error:
                    self.assertEqual(str(error), 'project_context_too_large')
                else:
                    from developer_context import decode_context, context_size
                    full = decode_context(fallback[1]['content'])
                    self.assertEqual(full['prerequisites']['tools'], metadata['tools'])
                    self.assertEqual(full['source'], {**self.sources, 'test_migration.py': MIGRATION_UNITTEST})
                    self.assertLessEqual(context_size(fallback), jobs.CONTEXT_BYTES)
            messages = self.job.context()
            value = json.loads(messages[1]['content'])
            self.assertGreaterEqual(jobs.CONTEXT_BYTES - len(json.dumps(messages, ensure_ascii=False).encode()), 128)
            self.assertEqual(value['prerequisites']['tools_available'],
                             {name: bool(path) for name, path in metadata['tools'].items()})
            self.assertNotIn('tools', value['prerequisites'])
            for key, expected in metadata.items():
                if key != 'tools':
                    self.assertEqual(value['prerequisites'][key], expected)
            self.assertEqual(value['prerequisites']['frontend_preview'], jobs.NODE_PREVIEW_SPEC)
            self.assertEqual(value['source'], {**self.sources, 'test_migration.py': MIGRATION_UNITTEST})
            self.assertEqual(value['request'], REQUEST)
            self.assertEqual(value['sqlite_migration']['selected_data'], BINDING)
            self.assertEqual(value['sqlite_migration']['host_contract'], jobs.SQLITE_MIGRATION_SPEC)
            self.assertFalse(value['model_review']['finish'])
            self.assertEqual(self.job._host_context_prerequisites, metadata)
            self.assertIsNot(self.job._host_context_prerequisites, metadata)
            self.assertEqual(self.workspace._tools, original_tools)
            self.assertEqual((self.job.feedback, self.job.history, self.job.review_report), original)
            contexts.append(messages)
        self.assertEqual(contexts[0], contexts[1])

    def test_unknown_tool_metadata_remains_conservative_and_detached(self):
        for metadata in ({'tools': {'python3': True}, 'sdk': {'version': 1}},
                         {'tools': ['python3']}, {'tools': {1: '/bin/tool'}},
                         {'tools': {'python3': '/bin/python3'}, 'tools_available': {'caller': True}},
                         {'python3': True}):
            with self.subTest(metadata=metadata):
                result = jobs.compact_actor_prerequisites(metadata)
                self.assertEqual(result, metadata)
                self.assertIsNot(result, metadata)

    def test_full_host_prerequisites_are_recorded_only_when_generation_is_attempted(self):
        actual = copy.deepcopy(self.workspace.prerequisites())
        self.job.context()
        self.assertEqual(self.job._host_context_prerequisites, actual)
        before = copy.deepcopy(self.job.history)
        self.assertFalse(any('host_context_prerequisites' in row for row in before))

        async def successful_generation(model, messages, timeout):
            value = json.loads(messages[1]['content'])
            self.assertEqual(value['prerequisites']['tools_available'],
                             {name: bool(path) for name, path in actual['tools'].items()})
            return {'files': [], 'checks': [], 'finish': False, 'summary': 'bounded fixture'}, {}

        self.job.generator = successful_generation
        with patch('developer_jobs.MAX_ROUNDS', 1), patch('developer_jobs.apply_plan_changes',
                                                       side_effect=ValueError('fixture_source_failure')):
            result = asyncio.run(self.job.run())
        self.assertFalse(result['ok'])
        row = next(row for row in self.job.history[len(before):] if row['phase'] == 'generation')
        self.assertEqual(row['host_context_prerequisites'], actual)
        self.assertIsNot(row['host_context_prerequisites'], self.job._host_context_prerequisites)
        self.assertEqual(self.job.history[:len(before)], before)

        async def timed_out_generation(model, messages, timeout):
            raise TimeoutError('local_model_timeout')

        self.job.generator = timed_out_generation
        result = asyncio.run(self.job.run())
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'local_model_timeout')
        failure = self.job.history[-1]
        self.assertEqual(failure['phase'], 'failure')
        self.assertEqual(failure['host_context_prerequisites'], actual)
        self.assertIsNot(failure['host_context_prerequisites'], self.job._host_context_prerequisites)

    def test_runtime_instruction_omits_only_exact_rust_blocks_and_keeps_general_contract(self):
        original_digest = hashlib.sha256(jobs.INSTRUCTION.encode()).hexdigest()
        self.assertEqual(original_digest, '0376e67bc13a7e87ec62b004bfc7d39ace5d50539822449434c422482467273b')
        expected = jobs.INSTRUCTION
        for block in jobs.RUST_INSTRUCTION_BLOCKS:
            self.assertEqual(expected.count(block), 1)
            expected = expected.replace(block, '', 1)
        for runtime in ('node', 'python'):
            self.assertEqual(jobs.actor_instruction(runtime), expected)
            for general in ('Return one top-level object with required files, checks, finish and summary',
                            'network dependencies, installation, raw shell commands or cloud services',
                            'Path-dependent behavior needs real ordered history',
                            'boundary states/full capacity', 'capacity must handle exhaustion and terminate',
                            'Never\ndelete or ignore tests', 'assert expected observable state or output',
                            'source snapshot and feedback, preserving existing unrelated files',
                            'MUST NOT include it in files\nor edits', 'finite', 'meaningful assertions'):
                self.assertIn(general, jobs.actor_instruction(runtime))
            for rust in ('Cargo.toml', 'Canvas drawing', 'Derive Eq/Copy', '#[cfg(test)]',
                         'Match the exact supplied callback signatures', 'path main.rs'):
                self.assertNotIn(rust, jobs.actor_instruction(runtime))
        for runtime in ('rust', 'unknown', '', None):
            self.assertIs(jobs.actor_instruction(runtime), jobs.INSTRUCTION)
        rust_job = jobs.DeveloperJob(self.workspace, {**self.job.contract, 'runtime': 'rust',
            'needs_migration': False}, 'fixture')
        self.assertEqual(rust_job.context()[0]['content'], jobs.INSTRUCTION)
        self.assertEqual(hashlib.sha256(jobs.INSTRUCTION.encode()).hexdigest(), original_digest)

    def test_compact_instruction_schema_requires_known_consistent_runtime(self):
        messages = self.job.context()
        context = json.loads(messages[1]['content'])
        for runtime in ('rust', 'unknown', '', None):
            altered = [messages[0], {'role': 'user', 'content': json.dumps({**context, 'runtime': runtime})}]
            self.assertIs(jobs.plan_schema_for_messages(altered), jobs.PLAN_SCHEMA)
        altered = [{'role': 'system', 'content': jobs.NON_RUST_INSTRUCTION + ' altered'}, messages[1]]
        self.assertIs(jobs.plan_schema_for_messages(altered), jobs.PLAN_SCHEMA)
        legacy = [{'role': 'system', 'content': jobs.INSTRUCTION}, messages[1]]
        self.assertEqual(jobs.plan_schema_for_messages(legacy), jobs.plan_schema_for_messages(messages))


if __name__ == '__main__':
    unittest.main()
