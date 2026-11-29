"""Actual compiler feedback and owned transport cancellation; no model inference."""
import asyncio
import hashlib
import io
import json
import copy
from pathlib import Path
import platform
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_jobs import DeveloperJob, generate_plan, validate_plan, apply_plan_changes, PLAN_SCHEMA, INSTRUCTION, plan_schema_for_messages, rust_error_summary, RUST_ERROR_SUMMARY_BYTES, CONTEXT_BYTES, MACOS_API_EXAMPLE_ID, MACOS_API_EXAMPLE
from developer_intent import developer_request
from developer_workspace import Workspace
from developer_context import decode_context, context_size
RECORDED_RUNS = (Path(__file__).resolve().parents[1] / 'output/ear-102').is_dir()
RECORDED_RUNS_ABSENT = 'the recorded EAR-102 runs of 2026-10-10 (output/ear-102) are not in the public repository: they hold the development Mac\'s paths, and these tests check their exact bytes; they run where that folder exists'


async def approving_reviewer(model, messages, timeout):
    # Explicit no-inference reviewer fixture for historical actor/check proofs.
    return {'files': [], 'checks': [], 'finish': True, 'summary': 'Fixture static review completed.'}, {}


def contract():
    return developer_request({'user_message': 'Costruiscimi un progetto Rust compilabile e giocabile su macOS.'})


# These tests exercise the plan context's overflow, compaction and fallbacks with fixtures sized
# for the 27648-byte budget of the old 32768 window, so they run at that budget. The production
# budget of the 262144 window (256K for every service, 2026-10-29) is pinned and exercised in
# test_context_budget_256k.py.
MECHANICS_BUDGET = 27648
import developer_jobs as _budget_jobs  # noqa: E402
_BUDGET_PATCHES = [patch.object(_budget_jobs, 'CONTEXT_BYTES', MECHANICS_BUDGET)]
CONTEXT_BYTES = MECHANICS_BUDGET  # the name this module imported from developer_jobs


def setUpModule():
    for budget_patch in _BUDGET_PATCHES:
        budget_patch.start()


def tearDownModule():
    for budget_patch in reversed(_BUDGET_PATCHES):
        budget_patch.stop()


class SourceVerificationTests(unittest.IsolatedAsyncioTestCase):
    def sources(self):
        root = Path(__file__).resolve().parents[1] / 'output/ear-102/review-context-dev-2026-10-10/native-retry'
        request = (root / 'request.txt').read_text()
        source = {p.relative_to(root / 'terminal-freeze/sources').as_posix(): p.read_text()
                  for p in (root / 'terminal-freeze/sources').rglob('*') if p.is_file()}
        self.assertEqual(len(request.encode()), 641)
        self.assertEqual(sum(len(text.encode()) for text in source.values()), 20098)
        self.assertEqual(hashlib.sha256(request.encode()).hexdigest(),
                         '973b52218b528a4bd53967e39fe8666a846814e5d2314328305940882e76a8fe')
        return request, source

    def populate(self, workspace, source):
        for path, text in source.items():
            workspace.write_file(path, text)

    @unittest.skipUnless(RECORDED_RUNS, RECORDED_RUNS_ABSENT)
    def test_actual_full_source_context_and_grammar_use_checks_only(self):
        request, source = self.sources()
        selected = developer_request({'user_message': request})
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory).resolve() / 'project')
            self.populate(workspace, source)
            # Rendering alone needs no copied-data capability or SQL execution.
            job = DeveloperJob(workspace, {**selected, 'needs_migration': False}, 'fixture')
            messages = job.context()
            context = decode_context(messages[1]['content'])
            self.assertEqual(context['source'], source)
            self.assertEqual(context['request'], request)
            self.assertTrue(context['source_readonly'])
            self.assertIn('Return files:[]', context['current_task'])
            self.assertGreaterEqual(CONTEXT_BYTES - context_size(messages), 128)
            schema = plan_schema_for_messages(messages)
            self.assertEqual(schema['properties']['files']['maxItems'], 0)
            self.assertEqual(schema['properties']['edits']['maxItems'], 0)
            self.assertEqual(schema['required'], PLAN_SCHEMA['required'])
            self.assertEqual(set(schema), set(PLAN_SCHEMA))
            self.assertEqual(schema['properties']['checks'], PLAN_SCHEMA['properties']['checks'])
            # Unknown/custom actor protocols and Rust never inherit narrowing.
            self.assertIs(plan_schema_for_messages([{'role': 'system', 'content': 'custom'}, messages[1]]), PLAN_SCHEMA)
            rust_context = {**context, 'runtime': 'rust'}
            self.assertNotEqual(plan_schema_for_messages([{'role': 'system', 'content': INSTRUCTION},
                {'role': 'user', 'content': json.dumps(rust_context)}])['properties']['files']['maxItems'], 0)

    def test_host_rejects_even_identical_files_or_edits_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory).resolve() / 'project')
            workspace.write_file('app.mjs', 'export const value = 1;\n')
            original = workspace.read_file('app.mjs')
            plans = [
                {'files': [{'path': 'new.mjs', 'content': 'new'}]},
                {'files': [{'path': 'app.mjs', 'content': original}]},
                {'files': [{'path': 'new.mjs', 'content': 'new'}], 'edits': [{
                    'path': 'app.mjs', 'before_sha256': hashlib.sha256(original.encode()).hexdigest(),
                    'old': 'value = 1', 'new': 'value = 2'}]},
                {'files': [], 'edits': [{'path': 'app.mjs',
                    'before_sha256': hashlib.sha256(original.encode()).hexdigest(), 'old': original, 'new': original}]},
            ]
            for changes in plans:
                with self.subTest(changes=changes), patch.object(workspace, 'write_file', wraps=workspace.write_file) as writer:
                    plan = {'files': [], 'checks': [], 'finish': True, 'summary': 'prose grants no authority', **changes}
                    with self.assertRaisesRegex(ValueError, '^source_preservation_required$'):
                        apply_plan_changes(workspace, plan, source_readonly=True)
                    writer.assert_not_called()
                    self.assertEqual(workspace.read_file('app.mjs'), original)
                    self.assertEqual([row['path'] for row in workspace.list_files()], ['app.mjs'])

    @unittest.skipUnless(RECORDED_RUNS, RECORDED_RUNS_ABSENT)
    def test_missing_existing_sources_or_sql_fails_before_generation_or_writes(self):
        request, _ = self.sources()
        selected = developer_request({'user_message': request})
        binding = {'data_id': 'fixture', 'generation': 1, 'original_sha256': '0' * 64,
                   'current': {'user_version': 1}}
        for source, reason in [({}, 'source_verification_sources_required'),
                               ({'app.mjs': 'export const value=1;'}, 'source_verification_sql_required'),
                               ({'app.mjs': 'export const value=1;', 'migration.sql': ' \n'}, 'source_verification_sql_required')]:
            with self.subTest(source=source), tempfile.TemporaryDirectory() as directory:
                workspace = Workspace(Path(directory).resolve() / 'project')
                self.populate(workspace, source)
                store = Mock(inspect=Mock(return_value=copy.deepcopy(binding)))
                generator, reviewer = AsyncMock(), AsyncMock()
                with patch.object(workspace, 'data_store', return_value=store), \
                        patch.object(workspace, 'write_file', wraps=workspace.write_file) as writer:
                    with self.assertRaisesRegex(ValueError, '^' + reason + '$'):
                        DeveloperJob(workspace, selected, 'fixture', generator=generator,
                                     reviewer=reviewer, migration_binding=binding)
                    writer.assert_not_called()
                    generator.assert_not_awaited()
                    reviewer.assert_not_awaited()
                    store.promote.assert_not_called()

    @unittest.skipUnless(RECORDED_RUNS, RECORDED_RUNS_ABSENT)
    @unittest.skipUnless(platform.system() == 'Darwin' and Path('/usr/bin/sandbox-exec').exists(), 'real macOS sandbox required')
    async def test_actual_existing_sources_real_checks_stage_review_and_promotion_without_source_writes(self):
        request, source = self.sources()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            workspace = Workspace(base / 'project')
            if not workspace.prerequisites()['tools']['node']:
                self.skipTest('actual Node required')
            self.populate(workspace, source)
            original = base / 'closed.sqlite'
            rows = [(1, 'Ada', ' ADA@EXAMPLE.INVALID '), (3, 'Zoë', 'zoe@example.invalid'), (9, 'Renée', 'renee@example.invalid')]
            with sqlite3.connect(original) as db:
                db.execute('PRAGMA user_version=1')
                db.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)')
                db.executemany('INSERT INTO contacts VALUES(?,?,?)', rows)
            db.close()
            original_sha = hashlib.sha256(original.read_bytes()).hexdigest()
            selected = workspace.import_copied_data(original, closed_confirmed=True)
            binding = {key: copy.deepcopy(selected[key]) for key in ('data_id', 'generation', 'original_sha256', 'current')}
            checks = [{'profile': 'python_check', 'path': 'tests/test_migration.py'},
                      {'profile': 'python_test', 'path': 'tests'},
                      {'profile': 'node_test', 'path': 'server.test.mjs'}]
            malicious = {'files': [{'path': 'tests/test_migration.py', 'content': source['tests/test_migration.py'] + '\n'}],
                         'checks': [], 'finish': True, 'summary': 'Attempted copy rejected by host.'}
            plan = {'files': [], 'checks': checks, 'finish': True, 'summary': 'Existing source checks; host decides success.'}
            contexts = []
            async def generator(model, messages, timeout):
                context = decode_context(messages[1]['content']); contexts.append(context)
                self.assertGreaterEqual(CONTEXT_BYTES - context_size(messages), 128)
                self.assertEqual(context['request'], request)
                self.assertEqual(context['source'], source)
                self.assertEqual(context['sqlite_migration']['selected_data'], binding)
                schema = plan_schema_for_messages(messages)
                self.assertEqual(schema['properties']['files']['maxItems'], 0)
                self.assertIn('sqlite_migrate', schema['properties']['checks']['items']['properties']['profile']['enum'])
                self.assertLessEqual(timeout, 900)
                return (malicious if len(contexts) == 1 else plan), {}
            job = DeveloperJob(workspace, developer_request({'user_message': request}), 'fixture',
                generator=generator, reviewer=approving_reviewer, migration_binding=binding)
            with patch.object(workspace, 'write_file', wraps=workspace.write_file) as writer:
                result = await job.run()
                self.assertTrue(result['ok'], result)
                self.assertEqual(len(contexts), 2)
                self.assertEqual(contexts[1]['last_feedback'][-1]['reason'], 'source_preservation_required')
                writer.assert_not_called()
                self.assertEqual(job.source_snapshot(), source)
                checked = [row for row in result['history'] if row['phase'] == 'check']
                self.assertTrue(all(row['ok'] for row in checked))
                self.assertEqual(len(checked), 7)
                self.assertEqual(checked[-1]['profile'], 'sqlite_migrate')
                self.assertIn('Ran 8 tests', next(row for row in checked if row['profile'] == 'python_test')['stderr'])
                self.assertRegex(next(row for row in checked if row['profile'] == 'node_test')['stdout'], r'(?:# |ℹ )pass 9\b')
                self.assertEqual(workspace.data_store().inspect(binding['data_id']), selected)
                after_checks = job.context()
                self.assertGreaterEqual(CONTEXT_BYTES - context_size(after_checks), 128)
                self.assertEqual(decode_context(after_checks[1]['content'])['source'], source)
                # An actual retained long critic finding is synthetic here only
                # as a rendering concern; it confers no new observed verdict.
                old_history = json.loads((Path(__file__).resolve().parents[1] /
                    'output/ear-102/unchanged-context-dev-2026-10-10/native-retry/terminal-freeze/history.json').read_text())['history']
                concern = next(row['summary'] for row in old_history if row.get('phase') == 'review')
                approved_report = copy.deepcopy(job.review_report)
                job.review_report = {**approved_report, 'finish': False, 'summary': concern,
                    'summary_sha256': hashlib.sha256(concern.encode()).hexdigest()}
                with_concern = job.context()
                self.assertGreaterEqual(CONTEXT_BYTES - context_size(with_concern), 128)
                decoded = decode_context(with_concern[1]['content'])
                self.assertEqual(decoded['source'], source)
                self.assertEqual(decoded['sqlite_migration']['selected_data'], binding)
                self.assertFalse(decoded['model_review']['finish'])
                self.assertTrue(decoded['source_readonly'])
                self.assertIn('Preserve every source byte', decoded['current_task'])
                job.review_report = approved_report
                promoted = job.commit_migration()
                self.assertEqual(promoted['generation'], selected['generation'] + 1)
                self.assertEqual(promoted['current']['user_version'], 2)
                self.assertEqual(job.commit_migration(), promoted)
                with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                    self.assertEqual(set(archive.namelist()), set(source))
                    for path, text in source.items():
                        self.assertEqual(archive.read(path), text.encode())
            job.close_migration()
            self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), original_sha)

    async def test_failed_check_does_not_turn_preservation_into_source_repair(self):
        request = 'Verifica il backend Node del progetto chiamato readonly. Conserva invariati tutti i sorgenti.'
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory).resolve() / 'project')
            workspace.write_file('app.mjs', 'export const value=1;\n')
            plan = {'files': [], 'checks': [], 'finish': True, 'summary': 'verify only'}
            job = DeveloperJob(workspace, developer_request({'user_message': request}), 'fixture',
                generator=AsyncMock(return_value=(plan, {})), reviewer=AsyncMock())
            with patch('developer_jobs.MAX_ROUNDS', 2), patch.object(workspace, 'run',
                AsyncMock(return_value={'ok': False, 'exit_code': 1, 'stderr': 'observed test failure'})), \
                patch.object(workspace, 'write_file', wraps=workspace.write_file) as writer:
                result = await job.run()
                self.assertFalse(result['ok'])
                self.assertNotIn('payload', result)
                job.reviewer.assert_not_awaited()
                writer.assert_not_called()
                self.assertTrue(all(row.get('reason') != 'source_change_required' for row in result['history']))
                context = decode_context(job.context()[1]['content'])
                self.assertEqual(context['current_task'], __import__('developer_jobs').SOURCE_VERIFICATION_ACTION)
                self.assertTrue(context['source_readonly'])


class JobTests(unittest.IsolatedAsyncioTestCase):
    def test_native_imported_rust_sources_admit_complete_application_without_sdk_duplication(self):
        root = Path(__file__).resolve().parent / 'fixtures/imported-rust-v1'
        source = (root / 'main.rs').read_text()
        sdk = (Path(__file__).resolve().parents[1] / 'scripts/developer-support/earendel_macos.rs').read_text().split(
            '#[cfg(test)]\nmod tests {', 1)[0]
        self.assertEqual(hashlib.sha256(source.encode()).hexdigest(),
                         'b48917d99173b5e1fc08f99c17de343ac24659895bc11330523540b726666fc5')
        self.assertEqual(hashlib.sha256(sdk.encode()).hexdigest(),
                         '7e49e91b9a4ebe46f8bb48b7be9e46f5b7260505f8262b02d565738d3ab1d0e7')  # data_dir, test_dir (2026-10-29)
        brief = developer_request({'user_message': (root / 'request-template.txt').read_text().replace(
            '{project_slug}', 'progetto-a225dfa3ee85')})
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory).resolve() / 'imported')
            workspace.write_file('main.rs', source)
            workspace.write_file('earendel_macos.rs', sdk)
            before = workspace.list_files()
            job = DeveloperJob(workspace, brief, 'fixture')
            messages = job.context()
            context = decode_context(messages[1]['content'])
            self.assertEqual(context['source'], {'main.rs': source})
            self.assertEqual(context['request'], brief['request'])
            self.assertEqual(context['host_support']['workspace_sha256'], before[0]['sha256'])
            self.assertLessEqual(context_size(messages), CONTEXT_BYTES)
            self.assertNotIn('host_support_example', context)
            self.assertEqual(workspace.list_files(), before)
            with self.assertRaisesRegex(ValueError, 'host_support_immutable'):
                apply_plan_changes(workspace, {'files': [{'path': 'earendel_macos.rs', 'content': sdk}],
                    'edits': [], 'checks': [], 'finish': False, 'summary': 'Attempt SDK replacement'}, support=job.support)
            workspace.write_file('earendel_macos.rs', sdk + '\n// changed import\n')
            with self.assertRaisesRegex(ValueError, 'host_support_changed'):
                job.context()
            receipt = {key: job.support[key] for key in ('path', 'source_sha256', 'workspace_sha256')}
            with self.assertRaisesRegex(ValueError, 'host_support_changed'):
                DeveloperJob(workspace, brief, 'fixture', prepared_support=receipt)

    def test_imported_sdk_name_or_other_version_cannot_grant_host_identity(self):
        sdk_root = Path(__file__).resolve().parents[1] / 'scripts/developer-support/earendel_macos.rs'
        current = sdk_root.read_text().split('#[cfg(test)]\nmod tests {', 1)[0]
        for sdk, graphical in ((current + '\n// other version\n', True), ('fn fake() {}', True), (current, False)):
            with self.subTest(graphical=graphical, size=len(sdk)), tempfile.TemporaryDirectory() as directory:
                workspace = Workspace(Path(directory).resolve() / 'imported')
                workspace.write_file('main.rs', 'fn main() {}')
                workspace.write_file('earendel_macos.rs', sdk)
                before = workspace.list_files()
                job = DeveloperJob(workspace, {**contract(), 'needs_launch': graphical}, 'fixture')
                self.assertIsNone(job.support)
                self.assertEqual(job.source_snapshot()['earendel_macos.rs'], sdk)
                self.assertEqual(workspace.list_files(), before)

    async def test_rust_default_explicit_and_mandatory_checks_execute_each_profile_once(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            prerequisites = workspace.prerequisites()
            if (prerequisites['platform'] != 'Darwin' or not prerequisites['sandbox_available']
                    or not prerequisites['tools']['rustc'] or not prerequisites['tools']['clang']
                    or not prerequisites['sdk']):
                self.skipTest('Actual Rust compiler and macOS sandbox/SDK required')
            source = 'fn main() {}\n#[test] fn arithmetic(){assert_eq!(2+3,5);}\n'
            plan = {'files': [{'path': 'main.rs', 'content': source}],
                'checks': [{'profile': profile, 'path': path}
                           for profile in ('rust_build', 'rust_test') for path in ('', 'main.rs')],
                'finish': True, 'summary': 'Request actual verification.'}
            job = DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture',
                generator=AsyncMock(return_value=(plan, {})), reviewer=approving_reviewer)
            with patch.object(workspace, 'run', wraps=workspace.run) as runner:
                result = await job.run()
            self.assertTrue(result['ok'], result)
            self.assertEqual([(call.args[0], call.args[1]) for call in runner.call_args_list],
                             [('rust_build', ''), ('rust_test', '')])
            checks = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([(row['profile'], row['path']) for row in checks],
                             [('rust_build', ''), ('rust_test', '')])
            self.assertTrue(all(row['ok'] for row in checks))
            self.assertIn('running 1 test', checks[1]['stdout'])
            digest = hashlib.sha256(source.encode()).hexdigest()
            for row in checks:
                self.assertEqual(next(item['sha256'] for item in row['artifacts']
                                      if item['path'] == 'main.rs'), digest)

    async def test_explicit_single_node_test_and_mandatory_suite_execute_once(self):
        request = 'Modifica il backend Node del progetto chiamato identity-check.'
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            if not workspace.prerequisites()['tools']['node']:
                self.skipTest('Node unavailable')
            plan = {'files': [{'path': 'only.test.mjs', 'content':
                'import test from "node:test"; import assert from "node:assert/strict";\n'
                'test("actual arithmetic assertion", () => assert.equal(2 + 3, 5));\n'}],
                'checks': [{'profile': 'node_test', 'path': 'only.test.mjs'}],
                'finish': True, 'summary': 'Request actual verification.'}
            job = DeveloperJob(workspace, developer_request({'user_message': request}), 'fixture',
                generator=AsyncMock(return_value=(plan, {})), reviewer=approving_reviewer)
            result = await job.run()
            self.assertTrue(result['ok'], result)
            checks = [row for row in result['history'] if row['phase'] == 'check']
            tests = [row for row in checks if row['profile'] == 'node_test']
            self.assertEqual(len(tests), 1)
            self.assertEqual(tests[0]['path'], 'only.test.mjs')
            self.assertTrue(tests[0]['ok'])
            self.assertRegex(tests[0]['stdout'], r'(?:# |ℹ )tests 1\b')
            self.assertEqual([(row['profile'], row['path']) for row in checks],
                [('node_test', 'only.test.mjs'), ('node_check', 'only.test.mjs')])

    async def test_existing_node_project_incremental_plans_preserve_checks_and_finalize_only_last(self):
        # Deterministic engine regression, not model efficacy or native UI proof.
        request = ('Modifica il frontend Node del progetto chiamato frontend-existing. '
                   'Completa la pagina della rubrica locale in italiano con HTML e CSS responsive, '
                   'mantieni normalizeName e aggiungi normalizeEmail con test reali. '
                   'Conserva il backend esistente e i file non coinvolti.')
        fixture = Path(__file__).resolve().parent / 'behavior-fixtures' / 'frontend-project-v1'
        original = {path.name: path.read_text() for path in fixture.iterdir() if path.is_file()}
        original['notes.txt'] = 'Appunti esistenti da conservare.\n'
        html = original['index.html'].replace('Pagina esistente da completare.', 'Nome ed email dei contatti.')
        css = original['style.css'] + '\n* { box-sizing: border-box; }\nmain { overflow-wrap: anywhere; }\n'
        logic = original['app.mjs'] + '\nexport function normalizeEmail(value) { return value.trim().toLowerCase(); }\n'
        tests = original['app.test.mjs'] + (
            '\nimport { normalizeEmail } from "./app.mjs";\n'
            'test("email normalization uses actual exported logic", () => {\n'
            '  assert.equal(normalizeEmail("  ADA@EXAMPLE.INVALID  "), "ada@example.invalid");\n'
            '  assert.equal(normalizeEmail(""), "");\n'
            '});\n')
        stage_one = {**original, 'index.html': html, 'style.css': css}
        final_source = {**stage_one, 'app.mjs': logic, 'app.test.mjs': tests}
        plans = [
            {'files': [{'path': 'index.html', 'content': html}, {'path': 'style.css', 'content': css}],
             'checks': [], 'finish': False, 'summary': 'Pagina e stile; logica e test ancora da completare.'},
            {'files': [{'path': 'app.mjs', 'content': logic}, {'path': 'app.test.mjs', 'content': tests}],
             'checks': [], 'finish': True, 'summary': 'Logica e test completati; richiedo verifica.'}]
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            if not workspace.prerequisites()['tools']['node']:
                self.skipTest('Node unavailable; actual incremental checks cannot run')
            for path, content in original.items():
                workspace.write_file(path, content)

            async def reviewer_fixture(model, messages, timeout):
                self.assertEqual(len(contexts), 2)
                data = json.loads(messages[1]['content'])
                self.assertEqual(data['request'], request)
                self.assertEqual(data['source'], final_source)
                self.assertTrue(job.feedback)
                self.assertTrue(all(row['ok'] for row in job.feedback))
                return await approving_reviewer(model, messages, timeout)

            reviewer = AsyncMock(side_effect=reviewer_fixture)

            async def generator(model, messages, timeout):
                data = json.loads(messages[1]['content'])
                contexts.append(data)
                self.assertEqual(data['request'], request)
                reviewer.assert_not_awaited()
                self.assertLessEqual(len(contexts), 2)
                expected = original if len(contexts) == 1 else stage_one
                self.assertEqual(data['source'], expected)
                self.assertEqual(data['source_sha256'], {
                    path: hashlib.sha256(content.encode()).hexdigest() for path, content in expected.items()})
                if len(contexts) == 2:
                    self.assertEqual(len(data['last_feedback']), len(job.feedback))
                    for observed, actual in zip(data['last_feedback'], job.feedback):
                        retained = {key: value for key, value in actual.items()
                                    if key not in ('artifacts', 'prerequisites')}
                        self.assertEqual({key: observed[key] for key in retained}, retained)
                    self.assertEqual({(row['profile'], row['path']) for row in data['last_feedback']}, {
                        ('node_check', 'app.mjs'), ('node_check', 'app.test.mjs'),
                        ('node_check', 'server.mjs'), ('node_test', '')})
                    self.assertTrue(all(row['ok'] and row['exit_code'] == 0 for row in data['last_feedback']))
                    self.assertTrue(any(line.endswith('tests 1')
                                        for row in data['last_feedback'] if row['profile'] == 'node_test'
                                        for line in row.get('stdout', '').splitlines()), data['last_feedback'])
                return plans[len(contexts) - 1], {}

            job = DeveloperJob(workspace, developer_request({'user_message': request}), 'fixture',
                               generator=generator, reviewer=reviewer)
            with patch('developer_jobs.MAX_ROUNDS', 2):
                result = await job.run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 2)
            reviewer.assert_awaited_once()
            for step, count in ((1, 1), (2, 2)):
                checks = [row for row in result['history'] if row.get('step') == step and row['phase'] == 'check']
                self.assertEqual(sorted(row['profile'] for row in checks),
                                 ['node_check', 'node_check', 'node_check', 'node_test'])
                self.assertTrue(all(row['ok'] and row['exit_code'] == 0 for row in checks))
                self.assertTrue(any(line.endswith(f'tests {count}')
                                    for row in checks if row['profile'] == 'node_test'
                                    for line in row.get('stdout', '').splitlines()), checks)
            reviews = [row for row in result['history'] if row['phase'] == 'review']
            self.assertEqual([row['step'] for row in reviews], [2])
            self.assertEqual(job.source_snapshot(), final_source)
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                self.assertEqual(set(archive.namelist()), set(final_source))
                for path, content in final_source.items():
                    self.assertEqual(archive.read(path), content.encode())

    async def test_existing_node_project_checks_nested_modules_without_requiring_main_js(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('src/app.mjs', 'export const add = (left, right) => left + right;')
            workspace.write_file('app.test.mjs',
                'import test from "node:test"; import assert from "node:assert/strict";'
                'import {add} from "./src/app.mjs"; test("actual exported behavior",()=>assert.equal(add(2,3),5));')
            node_contract = developer_request({'user_message': 'Modifica il frontend Node del progetto chiamato frontend-existing.'})
            job = DeveloperJob(workspace, node_contract, 'fixture')
            checks = job.mandatory_checks()
            self.assertEqual({row['path'] for row in checks if row['profile'] == 'node_check'},
                             {'src/app.mjs', 'app.test.mjs'})
            for check in checks:
                result = await workspace.run(check['profile'], check['path'])
                self.assertTrue(result['ok'], result)
            workspace.write_file('src/app.mjs', 'export const add = (left, right) => { missing syntax;')
            result = await workspace.run('node_check', 'src/app.mjs')
            self.assertFalse(result['ok'])
            self.assertIn('SyntaxError', result['stderr'])

    async def test_creation_constraint_reaches_actual_owned_transport_with_options_unchanged(self):
        from test_developer_transport import server_for, wire, body_for_plan, MODEL, PLAN
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            job = DeveloperJob(workspace, contract(), MODEL)
            job.prepare_support()
            messages = job.context()
            self.assertEqual(json.loads(messages[1]['content'])['source'], {})
            async with server_for(wire(body_for_plan())) as (port, requests, _, _):
                actual, _ = await generate_plan(MODEL, messages, port=port)
            self.assertEqual(actual, PLAN)
            sent = requests[0][1]
            self.assertEqual(sent['format'], plan_schema_for_messages(messages))
            self.assertEqual(sent['format']['properties']['files']['minItems'], 1)
            self.assertEqual(sent['format']['properties']['edits']['maxItems'], 0)
            self.assertEqual(sent['messages'], messages)
            self.assertEqual(sent['options'], {'temperature': 0, 'num_ctx': 262144})
            self.assertEqual(sent['model'], MODEL)
            self.assertIs(sent['think'], False)
            self.assertIs(sent['stream'], True)

    async def test_empty_creation_ignoring_schema_is_rejected_before_checks_with_only_sdk(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            contexts = []
            prior = {'profile': 'rust_test', 'path': 'main.rs', 'ok': False,
                     'exit_code': 1, 'stdout': 'retained actual fixture output', 'stderr': ''}
            async def generator(model, messages, timeout):
                data = json.loads(messages[1]['content']); contexts.append(data)
                self.assertEqual(data['source'], {})
                self.assertEqual(plan_schema_for_messages(messages)['properties']['files']['minItems'], 1)
                return {'files': [], 'edits': [], 'checks': [{'profile': 'rust_test', 'path': 'main.rs'}],
                        'finish': True, 'summary': 'main.rs is ready; compile and launch succeeded'}, {}
            reviewer = AsyncMock(side_effect=AssertionError('No application to review'))
            job = DeveloperJob(workspace, contract(), 'fixture', generator=generator, reviewer=reviewer)
            # Host-owned retained feedback must survive a rejected creation,
            # even if an earlier attempt's application source is now absent.
            job.feedback = [prior]
            with patch.object(workspace, 'run', AsyncMock(side_effect=AssertionError('No missing-source execution'))) as checks, \
                 patch('developer_jobs.MAX_ROUNDS', 2):
                result = await job.run()
            self.assertFalse(result['ok'])
            checks.assert_not_awaited(); reviewer.assert_not_awaited()
            self.assertEqual([row['path'] for row in workspace.list_files()], ['earendel_macos.rs'])
            self.assertEqual(hashlib.sha256(workspace.read_file('earendel_macos.rs').encode()).hexdigest(),
                             job.support['workspace_sha256'])
            self.assertEqual([h['reason'] for h in result['history'] if h['phase'] == 'source'],
                             ['source_creation_required', 'source_creation_required'])
            self.assertFalse(any(h['phase'] == 'check' for h in result['history']))
            self.assertEqual(job.feedback, [prior, {'ok': False, 'reason': 'source_creation_required'}])
            self.assertEqual(contexts[1]['last_feedback'][0]['stdout'], prior['stdout'])
            self.assertNotIn('payload', result)

    async def test_rejected_empty_creation_then_real_failed_create_and_actual_edit_succeeds(self):
        source = 'fn value()->i32 { missing_value() }\nfn main(){}\n#[test] fn actual_value(){assert_eq!(value(),3);}'
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(model, messages, timeout):
                data = json.loads(messages[1]['content']); contexts.append(data)
                if len(contexts) == 1:
                    return {'files': [], 'checks': [], 'finish': True, 'summary': 'ready by prose'}, {}
                if len(contexts) == 2:
                    self.assertEqual(data['source'], {})
                    self.assertEqual(data['last_feedback'][0]['reason'], 'source_creation_required')
                    return {'files': [{'path': 'main.rs', 'content': source}], 'checks': [],
                            'finish': True, 'summary': 'actual creation'}, {}
                self.assertEqual(len(contexts), 3)
                self.assertTrue(all(not row['ok'] for row in data['last_feedback']))
                self.assertEqual(data['source']['main.rs'], source)
                self.assertEqual(set(plan_schema_for_messages(messages)), {'anyOf'})
                return {'files': [], 'edits': [{'path': 'main.rs', 'before_sha256': data['source_sha256']['main.rs'],
                        'old': 'missing_value()', 'new': '3'}], 'checks': [],
                        'finish': True, 'summary': 'actual repair'}, {}
            result = await DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture',
                                        generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            checked = [h for h in result['history'] if h['phase'] == 'check']
            self.assertEqual([(h['step'], h['ok']) for h in checked],
                             [(2, False), (2, False), (3, True), (3, True)])
            self.assertIn('actual_value ... ok', checked[-1]['stdout'])
            self.assertEqual(workspace.read_file('main.rs'), source.replace('missing_value()', '3'))

    async def test_blank_application_file_is_not_creation_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(*args, **kwargs):
                return {'files': [{'path': 'empty.rs', 'content': ' \n\t'}], 'checks': [],
                        'finish': True, 'summary': 'empty fixture'}, {}
            with patch.object(workspace, 'run', AsyncMock(side_effect=AssertionError('No application'))), \
                 patch('developer_jobs.MAX_ROUNDS', 1):
                result = await DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture',
                                            generator=generator, reviewer=approving_reviewer).run()
            self.assertFalse(result['ok'])
            self.assertEqual(result['history'][-1]['reason'], 'source_creation_required')
            self.assertFalse(any(h['phase'] == 'check' for h in result['history']))

    async def test_invalid_plan_feedback_repairs_named_field_before_actual_build_and_test(self):
        contexts = []
        private = 'PRIVATE_MODEL_SOURCE'
        async def generator(model, messages, timeout):
            context = json.loads(messages[1]['content'])
            contexts.append(context)
            if len(contexts) == 1:
                return {'files': [{'path': 'main.rs', 'content': private}],
                        'checks': [{'profile': 'cargo_build', 'path': 'main.rs'}],
                        'finish': True, 'summary': private}, {}
            detail = context['last_feedback'][0]['plan_error']
            self.assertEqual(detail['field'], 'checks[0].profile')
            self.assertEqual(detail['reason'], 'unsupported_value')
            self.assertIn('rust_build', detail['allowed'])
            self.assertNotIn('cargo_build', detail['allowed'])
            self.assertEqual(context['source'], {})
            self.assertIn('Correct the rejected plan', context['required_action'])
            self.assertIn('Create the missing', context['required_action'])
            self.assertNotIn('Repair the existing', context['required_action'])
            return {'files': [{'path': 'main.rs', 'content':
                'fn advance(value: &mut u32) { *value += 1; }\nfn main() {}\n'
                '#[cfg(test)] mod tests { use super::*; #[test] fn actual_behavior() { '
                'let mut value = 0; advance(&mut value); assert_eq!(value,1); } }'}],
                'checks': [{'profile': 'rust_build', 'path': 'main.rs'}],
                'finish': True, 'summary': 'corrected check profile'}, {}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            brief = {**contract(), 'needs_launch': False}
            result = await DeveloperJob(workspace, brief, 'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 2)
            self.assertEqual(contexts[1]['task_phase'], 'repair')
            self.assertEqual(contexts[1]['source'], {})
            self.assertEqual(contexts[1]['request'], brief['request'])
            self.assertNotIn(private, json.dumps(contexts[1]) + json.dumps(result['history']))
            rejected = result['history'][0]
            self.assertEqual((rejected['phase'], rejected['reason']), ('plan', 'invalid_plan'))
            self.assertEqual(rejected['plan_error'], contexts[1]['last_feedback'][0]['plan_error'])
            checked = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([row['profile'] for row in checked], ['rust_build', 'rust_test'])
            self.assertTrue(all(row['ok'] for row in checked))
            self.assertIn('running 1 test', checked[1]['stdout'])

    async def test_rejected_sdk_batch_then_missing_source_creation_runs_shared_callback_tests(self):
        source = '''mod earendel_macos;
use earendel_macos::{Application, Canvas, Key};
#[derive(Default)] struct Value(u32);
impl Application for Value {
    fn tick(&mut self, _delta: f64) { self.0 += 1; }
    fn key(&mut self, key: Key) { if key == Key::Space { self.0 = 0; } }
    fn render(&mut self, _canvas: &Canvas) {}
}
fn main() -> Result<(), String> {
    earendel_macos::run("fixture", 320.0, 180.0, Value::default())
}
#[cfg(test)] mod tests { use super::*;
    #[test] fn actual_callback_effects() {
        let mut value = Value::default(); value.tick(0.125);
        assert_eq!(value.0, 1); value.key(Key::Space); assert_eq!(value.0, 0);
    }
}'''
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(model, messages, timeout):
                context = json.loads(messages[1]['content']); contexts.append(context)
                files = [{'path': 'main.rs', 'content': source}]
                if len(contexts) == 1:
                    files.append({'path': 'earendel_macos.rs', 'content': 'invalid replacement SDK'})
                else:
                    self.assertEqual(context['source'], {})
                    self.assertEqual(context['last_feedback'][0]['reason'], 'host_support_immutable')
                    self.assertEqual([row['path'] for row in workspace.list_files()], ['earendel_macos.rs'])
                    self.assertIn('No application source files are currently present', context['current_task'])
                    self.assertIn('Create the missing', context['current_task'])
                    self.assertNotIn('do not repeat', context['current_task'])
                return {'files': files, 'checks': [], 'finish': True, 'summary': 'fixture'}, {}
            job = DeveloperJob(workspace, contract(), 'fixture', generator=generator, reviewer=approving_reviewer)
            result = await job.run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 2)
            self.assertEqual(workspace.read_file('main.rs'), source)
            self.assertEqual(hashlib.sha256(workspace.read_file('earendel_macos.rs').encode()).hexdigest(),
                             job.support['workspace_sha256'])
            self.assertEqual(contexts[1]['request'], job.contract['request'])
            checked = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([row['profile'] for row in checked], ['rust_build', 'rust_test'])
            self.assertTrue(all(row['ok'] for row in checked))
            self.assertIn('actual_callback_effects ... ok', checked[1]['stdout'])

    async def test_rejected_plan_and_source_retain_real_compiler_feedback_until_repair(self):
        source = ('fn main() { missing_function(); }\nfn advance(value: &mut u32) { *value += 1; }\n'
                  '#[cfg(test)] mod tests { use super::*; #[test] fn observable_effect() { '
                  'let mut value=0; advance(&mut value); assert_eq!(value,1); } }')
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(model, messages, timeout):
                context = json.loads(messages[1]['content']); contexts.append(context)
                turn = len(contexts)
                if turn > 1:
                    checks = [row for row in context['last_feedback'] if 'profile' in row]
                    self.assertEqual([row['profile'] for row in checks], ['rust_build', 'rust_test'])
                    self.assertTrue(all(not row['ok'] for row in checks))
                    self.assertIn('missing_function', checks[0]['stderr'])
                    self.assertTrue('missing_function' in checks[1]['stderr'] or
                        checks[1].get('stderr_same_as_sha256') == checks[0]['stderr_sha256'])
                    self.assertEqual(context['source'], {'main.rs': source})
                    self.assertEqual(workspace.read_file('main.rs'), source)
                if turn == 2:
                    return {'files': [{'path': 'main.rs', 'content': 1}], 'checks': [],
                            'finish': False, 'summary': 'invalid file field'}, {}
                if turn == 3:
                    errors = [row for row in context['last_feedback'] if 'profile' not in row]
                    self.assertEqual(len(errors), 1)
                    self.assertEqual(errors[0]['reason'], 'invalid_plan')
                    self.assertEqual(errors[0]['plan_error'], {'field': 'files[0].content',
                        'reason': 'type_mismatch', 'allowed': ['string']})
                    files = [{'path': 'earendel_macos.rs', 'content': 'rejected replacement'}]
                elif turn == 4:
                    errors = [row for row in context['last_feedback'] if 'profile' not in row]
                    self.assertEqual(errors, [{'ok': False, 'reason': 'host_support_immutable',
                                              'stdout': '', 'stderr': ''}])
                    self.assertEqual(context['last_feedback'][:2], contexts[1]['last_feedback'])
                    return {'files': [], 'edits': [{'path': 'main.rs', 'before_sha256': '0'*64,
                        'old': 'missing_function();', 'new': ''}], 'checks': [],
                        'finish': True, 'summary': 'stale source edit'}, {}
                elif turn == 5:
                    errors = [row for row in context['last_feedback'] if 'profile' not in row]
                    self.assertEqual(errors, [{'ok': False, 'reason': 'edit_version_mismatch',
                                              'stdout': '', 'stderr': ''}])
                    self.assertEqual(context['last_feedback'][:2], contexts[1]['last_feedback'])
                    return {'files': [], 'edits': [{'path': 'main.rs',
                        'before_sha256': context['source_sha256']['main.rs'],
                        'old': 'missing_function();', 'new': ''}], 'checks': [],
                        'finish': True, 'summary': 'actual repair'}, {}
                else:
                    files = [{'path': 'main.rs', 'content': source}]
                return {'files': files, 'checks': [], 'finish': True, 'summary': 'fixture'}, {}
            result = await DeveloperJob(workspace, contract(), 'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 5)
            checked = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([row['ok'] for row in checked], [False, False, True, True])
            self.assertIn('observable_effect ... ok', checked[-1]['stdout'])
            self.assertEqual(workspace.read_file('main.rs'), source.replace('missing_function();', ''))

    async def test_first_gui_context_documentation_compiles_and_tests_actual_callbacks(self):
        brief = contract()
        brief['request'] += '\nMantieni questo brief integrale: caffè & tè.'
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'api-example-verification')
            job = DeveloperJob(workspace, brief, 'fixture')
            self.assertNotIn('host_support_example', json.loads(job.context()[1]['content']))
            job.prepare_support()
            before = workspace.list_files()
            sdk = workspace.read_file('earendel_macos.rs')
            context = json.loads(job.context()[1]['content'])
            self.assertEqual(context['host_support_example']['id'], MACOS_API_EXAMPLE_ID)
            self.assertEqual(context['host_support_example']['code'], MACOS_API_EXAMPLE)
            self.assertLessEqual(len(MACOS_API_EXAMPLE.splitlines()), 35)
            self.assertEqual(context['source'], {})
            self.assertEqual(context['source_sha256'], {})
            self.assertEqual(context['request'], brief['request'])
            self.assertEqual(context['last_feedback'], [])
            self.assertEqual(workspace.list_files(), before)
            self.assertEqual(workspace.read_file('earendel_macos.rs'), sdk)
            self.assertNotIn('callbacks_accumulate_small_deltas', sdk)
            self.assertNotIn('#[test]', sdk)
            self.assertEqual(set(job.support), {'path', 'api', 'source_sha256', 'workspace_sha256'})
            self.assertEqual((job.history, job.feedback), ([], []))
            # Only this verification fixture writes the documentation as source.
            # The planner itself must leave the application workspace empty.
            workspace.write_file('main.rs', MACOS_API_EXAMPLE)
            next_context = json.loads(job.context()[1]['content'])
            self.assertNotIn('host_support_example', next_context)
            self.assertEqual(next_context['source'], {'main.rs': MACOS_API_EXAMPLE})
            self.assertEqual(next_context['request'], brief['request'])
            for profile in ('rust_build', 'rust_test'):
                result = await workspace.run(profile, 'main.rs')
                self.assertTrue(result['ok'], result)
                if profile == 'rust_test':
                    self.assertIn('running 1 test', result['stdout'])
                    self.assertIn('callbacks_accumulate_small_deltas ... ok', result['stdout'])
            self.assertEqual(workspace.read_file('main.rs'), MACOS_API_EXAMPLE)
            self.assertEqual(workspace.read_file('earendel_macos.rs'), sdk)

    def test_example_absent_for_feedback_history_or_authenticated_existing_project(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            job = DeveloperJob(workspace, contract(), 'fixture')
            job.prepare_support()
            for result in ({'ok': False, 'profile': 'rust_build', 'stderr': 'error: actual failure'},
                           {'ok': True, 'profile': 'rust_test', 'stdout': 'actual pass'}):
                job.feedback = [result]
                context = json.loads(job.context()[1]['content'])
                self.assertNotIn('host_support_example', context)
                self.assertEqual(context['source'], {})
                self.assertEqual(context['last_feedback'][0]['ok'], result['ok'])
            job.feedback = []
            job.history = [{'round': 1}]
            self.assertNotIn('host_support_example', json.loads(job.context()[1]['content']))
            receipt = {key: job.support[key] for key in ('path', 'source_sha256', 'workspace_sha256')}
            reopened = DeveloperJob(Workspace(workspace.root), contract(), 'fixture', prepared_support=receipt)
            self.assertIsNotNone(reopened.support)
            self.assertNotIn('host_support_example', json.loads(reopened.context()[1]['content']))

    def test_example_absent_for_non_gui_non_rust_or_preexisting_source(self):
        for runtime, launch, existing in (('rust', False, False), ('python', True, False),
                                          ('node', True, False), ('rust', True, True)):
            with self.subTest(runtime=runtime, launch=launch, existing=existing), tempfile.TemporaryDirectory() as directory:
                workspace = Workspace(Path(directory) / 'project')
                source = 'fn main() {} // preserve user source exactly\n'
                if existing:
                    workspace.write_file('main.rs', source)
                brief = {**contract(), 'runtime': runtime, 'needs_launch': launch}
                job = DeveloperJob(workspace, brief, 'fixture')
                job.prepare_support()
                before = workspace.list_files()
                context = json.loads(job.context()[1]['content'])
                self.assertNotIn('host_support_example', context)
                self.assertIsNone(job.support)
                self.assertEqual(workspace.list_files(), before)
                self.assertEqual(context['request'], brief['request'])
                self.assertEqual(context['source'], {'main.rs': source} if existing else {})

    async def test_actual_failed_build_requires_correction_then_verified_executable(self):
        plans = [
            {'files': [{'path': 'main.rs', 'content': 'fn main() { invalid_symbol(); }'}],
             'checks': [], 'finish': True, 'summary': 'Already finished!'},
            {'files': [{'path': 'main.rs', 'content': 'fn main() { println!("fixture"); }\n#[test] fn arithmetic() { assert_eq!(2+2,4); }'}],
             'checks': [], 'finish': True, 'summary': 'finished'},
        ]
        contexts = []
        async def generator(model, messages, timeout):
            contexts.append(json.loads(messages[1]['content']))
            return plans.pop(0), {'fixture': True}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            admission = await workspace.admission()
            self.assertTrue(admission['ok'], admission)
            job = DeveloperJob(workspace, contract(), 'fixture-model', generator=generator, reviewer=approving_reviewer)
            result = await job.run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 2)
            self.assertTrue(any(not item['ok'] for item in contexts[1]['last_feedback']))
            self.assertIn('invalid_symbol', contexts[1]['source']['main.rs'])
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                names = archive.namelist()
                self.assertIn('main.rs', names)
                binary = 'build/Progetto.app/Contents/MacOS/Progetto'
                self.assertIn(binary, names)
                self.assertEqual((archive.getinfo(binary).external_attr >> 16) & 0o777, 0o755)
                self.assertIn(archive.read(binary)[:4], (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf'))
            self.assertFalse(result['launch_observed'])
            self.assertFalse(result['desktop_saved'])

    async def test_stop_closes_only_owned_generation_socket(self):
        connected, closed = asyncio.Event(), asyncio.Event()
        received = []
        async def handler(reader, writer):
            head = await reader.readuntil(b'\r\n\r\n')
            length = int(next(line.split(b':', 1)[1] for line in head.split(b'\r\n') if line.lower().startswith(b'content-length:')))
            received.append(json.loads(await reader.readexactly(length)))
            connected.set()
            await reader.read()
            closed.set()
            writer.close()
            await writer.wait_closed()
        server = await asyncio.start_server(handler, '127.0.0.1', 0)
        try:
            task = asyncio.create_task(generate_plan('selected-fixture', [], port=server.sockets[0].getsockname()[1]))
            await asyncio.wait_for(connected.wait(), 3)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(closed.wait(), 3)
            self.assertEqual(received[0]['model'], 'selected-fixture')
            self.assertTrue(received[0]['stream'])
        finally:
            server.close()
            await server.wait_closed()

    async def test_zero_tests_never_produces_successful_artifact(self):
        async def generator(*args, **kwargs):
            return {'files': [{'path': 'main.rs', 'content': 'fn main() {}'}], 'checks': [],
                    'finish': True, 'summary': 'Tests passed'}, {}
        with tempfile.TemporaryDirectory() as directory:
            result = await DeveloperJob(Workspace(Path(directory) / 'project'), contract(),
                                        'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertFalse(result['ok'])
            self.assertNotIn('payload', result)
            self.assertTrue(any(item.get('reason') == 'no_tests_executed' for item in result['history']))

    def test_model_cannot_grant_shell_or_add_arbitrary_flags(self):
        with self.assertRaises(ValueError):
            validate_plan({'files': [], 'checks': [{'profile': 'shell', 'path': 'touch /tmp/bad'}],
                           'finish': True, 'summary': 'done'})
        with self.assertRaises(ValueError):
            validate_plan({'files': [], 'checks': [], 'finish': True, 'summary': 'done', 'permission': 'all'})

    async def test_support_is_identified_complete_api_immutable_and_has_no_application_tests(self):
        contexts = []
        async def generator(model, messages, timeout):
            contexts.append(json.loads(messages[1]['content']))
            if len(contexts) == 1:
                files = [{'path': 'earendel_macos.rs', 'content': 'replacement'}]
            else:
                files = [{'path': 'main.rs', 'content': 'mod earendel_macos; fn main() {}'}]
            return {'files': files, 'checks': [], 'finish': True, 'summary': 'done'}, {}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            job = DeveloperJob(workspace, contract(), 'fixture', generator=generator, reviewer=approving_reviewer)
            result = await job.run()
            self.assertFalse(result['ok'])
            self.assertNotIn('earendel_macos.rs', contexts[0]['source'])
            self.assertIn('fn render', contexts[0]['host_support']['api'])
            self.assertEqual(contexts[1]['last_feedback'][0]['reason'], 'host_support_immutable')
            self.assertNotIn('#[cfg(test)]', workspace.read_file('earendel_macos.rs'))
            self.assertTrue(any(item.get('reason') == 'no_tests_executed' for item in result['history']))
            workspace.write_file('earendel_macos.rs', 'tampered')
            with self.assertRaisesRegex(ValueError, 'host_support_changed'):
                job.context()

    async def test_final_phase_deadline_or_stop_never_returns_successful_payload(self):
        async def generator(*args, **kwargs):
            return {'files': [{'path': 'main.rs', 'content': 'fn main() {}\n#[test] fn fixture(){assert!(true);}'}],
                    'checks': [], 'finish': True, 'summary': 'done'}, {}
        for stopped in (False, True):
            with self.subTest(stopped=stopped), tempfile.TemporaryDirectory() as directory:
                job = None
                async def notice(value):
                    if value == 'Progetto: verifico gli artefatti.':
                        if stopped:
                            job.cancel.set()
                        else:
                            job.deadline = 0
                job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator, notify=notice, reviewer=approving_reviewer)
                if stopped:
                    with self.assertRaises(asyncio.CancelledError):
                        await job.run()
                else:
                    result = await job.run()
                    self.assertFalse(result['ok'])
                    self.assertEqual(result['reason'], 'developer_deadline')
                    self.assertNotIn('payload', result)

    def test_compiler_feedback_retains_middle_errors_and_deduplicates_identical_output(self):
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture')
            output = 'begin\n' + ('diagnostic\n' * 200) + 'trait-signature-error\n' + ('diagnostic\n' * 200) + 'end'
            job.feedback = [{'profile': 'rust_build', 'stderr': output}, {'profile': 'rust_test', 'stderr': output}]
            data = json.loads(job.context()[1]['content'])['last_feedback']
            self.assertEqual(data[0]['stderr'], output)
            self.assertEqual(data[1]['stderr_same_as_sha256'], data[0]['stderr_sha256'])
            self.assertNotIn('stderr_omitted_bytes', data[0])

    def test_real_compiler_failure_drives_repair_context_without_losing_sources_or_brief(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = 'fn main() { unresolved_function(); }\n'
            workspace.write_file('main.rs', source)
            job = DeveloperJob(workspace, contract(), 'fixture')
            first = json.loads(job.context()[1]['content'])
            self.assertEqual(first['task_phase'], 'implement')
            result = asyncio.run(workspace.run('rust_build', 'main.rs'))
            self.assertFalse(result['ok'])
            job.feedback = [{'profile': 'rust_build', **result}]
            context = json.loads(job.context()[1]['content'])
            self.assertEqual(context['task_phase'], 'repair')
            self.assertIn('FAILED', context['current_task'])
            self.assertEqual(context['source']['main.rs'], source)
            self.assertEqual(context['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
            self.assertEqual(context['request'], job.contract['request'])
            self.assertIn('unresolved_function', context['last_feedback'][0]['stderr'])
            keys = list(context)
            self.assertLess(keys.index('source'), keys.index('last_feedback'))
            self.assertLess(keys.index('host_support'), keys.index('source'))
            job.feedback = [{'profile': 'rust_build', 'ok': True}]
            self.assertEqual(json.loads(job.context()[1]['content'])['task_phase'], 'verify')

    def test_unchanged_project_prefix_precedes_changing_iteration_and_complete_repair_feedback(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = '// caffè 🌍\nfn main(){missing();}'
            workspace.write_file('main.rs', source)
            job = DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture')
            check = {'profile': 'rust_build', 'ok': False,
                     'stderr': 'error[E0425]: cannot find function `missing` in this scope\n --> main.rs:2:11\n'}
            job.feedback = [check]
            job.history = [{'step': 1, 'phase': 'check', 'ok': False}]
            first = job.context()
            initial = json.loads(first[1]['content'])
            job.feedback += [{'ok': False, 'reason': 'edit_source_missing'}]
            job.history += [{'step': 2, 'phase': 'generation'},
                            {'step': 2, 'phase': 'source', 'ok': False, 'reason': 'edit_source_missing'}]
            second = job.context()
            current = json.loads(second[1]['content'])
            stable = ['host_support', 'prerequisites', 'request', 'runtime', 'role', 'source', 'source_sha256']
            dynamic = ['iteration', 'task_phase', 'required_action', 'compiler_errors', 'last_feedback', 'current_task']
            self.assertEqual(list(current), stable + dynamic)
            for field in stable:
                self.assertEqual(current[field], initial[field])
            self.assertEqual(first[1]['content'].split('"iteration":', 1)[0],
                             second[1]['content'].split('"iteration":', 1)[0])
            self.assertEqual((initial['iteration'], current['iteration']), (2, 3))
            self.assertEqual(current['source'], {'main.rs': source})
            self.assertEqual(current['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
            self.assertEqual(current['compiler_errors'], initial['compiler_errors'])
            self.assertEqual(current['last_feedback'][0], initial['last_feedback'][0])
            self.assertEqual(current['last_feedback'][-1]['reason'], 'edit_source_missing')
            self.assertEqual(current['current_task'], current['required_action'])
            legacy_order = ['iteration', 'task_phase', 'required_action', 'compiler_errors', 'last_feedback'] + stable + ['current_task']
            reordered = json.dumps({field: current[field] for field in legacy_order}, ensure_ascii=False)
            self.assertEqual(json.loads(reordered), current)
            self.assertEqual(len(reordered.encode()), len(second[1]['content'].encode()))
            self.assertLessEqual(len(json.dumps(second, ensure_ascii=False).encode()), CONTEXT_BYTES)
            self.assertEqual(set(plan_schema_for_messages(second)), {'anyOf'})

    async def test_real_warning_heavy_compiler_errors_follow_full_source_and_precede_cropped_raw(self):
        source = ('fn main(){\n' + ''.join(f'let _v{i} = (1);\n' for i in range(16))
                  + ''.join(f'unknown_{i}();\n' for i in range(16))
                  + '}\n#[cfg(test)] mod tests { #[test] fn bad(){ test_only_unknown(); } }\n'
                  + '/*' + 'preserved source padding ' * 360 + '*/')
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', source)
            actual = []
            for profile in ('rust_build', 'rust_test'):
                result = await workspace.run(profile, 'main.rs')
                self.assertFalse(result['ok'], result)
                self.assertGreater(result['stderr'].find('error['), 4096)
                self.assertIn('warning: unnecessary parentheses', result['stderr'])
                actual.append({'profile': profile, 'path': 'main.rs', **result})
            job = DeveloperJob(workspace, contract(), 'fixture')
            job.feedback = actual
            job.history = [{'step': 1, 'phase': 'check', **row} for row in actual]
            original_feedback, original_history = json.dumps(job.feedback), json.dumps(job.history)
            messages = job.context()
            context = json.loads(messages[1]['content'])
            summary = context['compiler_errors']
            self.assertEqual(summary['parsed_error_count'], 33)
            self.assertEqual(summary['unique_error_count'], 17)
            self.assertEqual(summary['deduplicated_error_count'], 16)
            self.assertEqual(summary['omitted_error_count'], 0)
            self.assertEqual(len(summary['errors']), 17)
            expected = {f'cannot find function `unknown_{i}` in this scope' for i in range(16)}
            expected.add('cannot find function `test_only_unknown` in this scope')
            self.assertEqual({row['message'] for row in summary['errors']}, expected)
            for row in summary['errors']:
                self.assertEqual(row['code'], 'E0425')
                self.assertTrue(all(location.startswith('main.rs:') for location in row['locations']))
                self.assertEqual(row['profiles'], ['rust_test'] if 'test_only_unknown' in row['message']
                                 else ['rust_build', 'rust_test'])
            self.assertNotIn('warning:', json.dumps(summary))
            self.assertEqual(context['source'], {'main.rs': source})
            self.assertEqual(context['request'], job.contract['request'])
            self.assertEqual(context['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
            self.assertEqual(json.dumps(job.feedback), original_feedback)
            self.assertEqual(json.dumps(job.history), original_history)
            self.assertLess(len(json.dumps(messages, ensure_ascii=False).encode()), CONTEXT_BYTES)
            keys = list(context)
            self.assertLess(keys.index('compiler_errors'), keys.index('last_feedback'))
            self.assertLess(keys.index('source'), keys.index('compiler_errors'))
            self.assertTrue(any(row.get('stderr_omitted_bytes', 0) for row in context['last_feedback']))
            for original, excerpt in zip(actual, context['last_feedback']):
                self.assertEqual(excerpt['stderr_sha256'], hashlib.sha256(original['stderr'].encode()).hexdigest())
                self.assertIn('[output excerpt; middle omitted]', excerpt['stderr'])
            # An initial real error is absent from the head/tail raw excerpt,
            # but remains available in the complete compact cause summary.
            self.assertNotIn('unknown_0', context['last_feedback'][0]['stderr'])

    async def test_real_many_errors_shrink_summary_to_fit_complete_10k_source_and_api(self):
        source = ('fn main(){\n' + ''.join(f'missing_main_{i:02}_with_specific_compiler_cause();\n' for i in range(28))
                  + '}\n#[cfg(test)] mod tests { #[test] fn actual_callbacks(){\n'
                  + ''.join(f'missing_test_{i:02}_with_specific_compiler_cause();\n' for i in range(28))
                  + '} }\n')
        source += '/*' + 'x' * (10648 - len(source.encode()) - 4) + '*/'
        self.assertEqual(len(source.encode()), 10648)
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            job = DeveloperJob(workspace, contract(), 'fixture')
            job.prepare_support()
            sdk = workspace.read_file('earendel_macos.rs')
            workspace.write_file('main.rs', source)
            for profile in ('rust_build', 'rust_test'):
                result = await workspace.run(profile, 'main.rs')
                self.assertFalse(result['ok'], result)
                job.feedback.append({'profile': profile, 'path': 'main.rs', **result})
            job.history = [{'phase': 'check', **row} for row in job.feedback]
            retained = json.dumps((job.feedback, job.history))
            complete_summary = rust_error_summary(job.feedback, workspace.root)
            messages = job.context()
            context = json.loads(messages[1]['content'])
            summary = context['compiler_errors']
            self.assertLess(summary['max_bytes'], RUST_ERROR_SUMMARY_BYTES)
            self.assertEqual(context['source'], {'main.rs': source})
            self.assertEqual(context['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
            self.assertEqual(context['request'], job.contract['request'])
            self.assertEqual(context['host_support'], job.support)
            self.assertNotIn('host_support_example', context)
            self.assertEqual(summary['parsed_error_count'], complete_summary['parsed_error_count'])
            self.assertEqual(summary['unique_error_count'], complete_summary['unique_error_count'])
            self.assertEqual(summary['deduplicated_error_count'], complete_summary['deduplicated_error_count'])
            self.assertGreater(summary['omitted_error_count'], complete_summary['omitted_error_count'])
            self.assertEqual(summary['omitted_error_count'], summary['unique_error_count'] - len(summary['errors']))
            self.assertGreater(len(summary['errors']), 0)
            self.assertIn('missing_main_00', summary['errors'][0]['message'])
            self.assertEqual(summary['errors'], complete_summary['errors'][:len(summary['errors'])])
            self.assertLessEqual(len(json.dumps(summary, ensure_ascii=False).encode()), summary['max_bytes'])
            self.assertLessEqual(len(json.dumps(messages, ensure_ascii=False).encode()), CONTEXT_BYTES)
            for bounded, full in zip(context['last_feedback'], job.feedback):
                self.assertEqual(bounded['stderr_sha256'], hashlib.sha256(full['stderr'].encode()).hexdigest())
                self.assertGreater(bounded.get('stderr_omitted_bytes', 0), 0)
            self.assertEqual(json.dumps((job.feedback, job.history)), retained)
            self.assertEqual(workspace.read_file('main.rs'), source)
            self.assertEqual(workspace.read_file('earendel_macos.rs'), sdk)

    def test_summary_keeps_first_causes_before_later_shorter_causes(self):
        raw = ('error[E0308]: first cause\n --> main.rs:1:1\n'
               + 'error[E0308]: second ' + 'x' * 2000 + '\n --> main.rs:2:1\n'
               + 'error[E0308]: third short cause\n --> main.rs:3:1\n')
        summary = rust_error_summary([{'profile': 'rust_build', 'stderr': raw}], max_bytes=512)
        self.assertEqual([row['message'] for row in summary['errors']], ['first cause'])
        self.assertEqual(summary['omitted_error_count'], 2)
        self.assertEqual(summary['unique_error_count'], 3)

    def test_rust_summary_preserves_type_labels_spans_and_help_without_warning_or_source_noise(self):
        raw = ('warning: noisy ignored\n --> /owned/main.rs:1:1\n'
               '\x1b[31merror[E0308]\x1b[0m: mismatched types\n'
               ' --> /owned/main.rs:12:3\n'
               '12 | untrusted_source_text()\n'
               '   | ^^^^^^^^^^^^^^^^^^^^^ expected `()`, found `Option<bool>`\n'
               '   | ----- earlier borrow occurs here\n'
               '   = note: expected unit type `()`\n'
               '              found enum `Option<bool>`\n'
               'help: remove this expression\n'
               ' ::: /owned/helper.rs:2:4\n'
               'error: aborting due to 1 previous error; 1 warning emitted\n')
        summary = rust_error_summary([{'profile': 'rust_build', 'stderr': raw},
                                      {'profile': 'rust_test', 'stderr': raw}], '/owned')
        self.assertEqual(summary['parsed_error_count'], 2)
        self.assertEqual(summary['unique_error_count'], 1)
        error = summary['errors'][0]
        self.assertEqual(error['locations'], ['main.rs:12:3', 'helper.rs:2:4'])
        self.assertEqual(error['profiles'], ['rust_build', 'rust_test'])
        self.assertIn('expected `()`, found `Option<bool>`', error['details'])
        self.assertIn('found enum `Option<bool>`', error['details'])
        self.assertIn('earlier borrow occurs here', error['details'])
        self.assertIn('help: remove this expression', error['details'])
        self.assertNotIn('untrusted_source_text', json.dumps(summary))
        self.assertNotIn('noisy ignored', json.dumps(summary))
        changed = raw.replace('Option<bool>', 'Option<String>')
        distinct = rust_error_summary([{'profile': 'rust_build', 'stderr': raw},
                                       {'profile': 'rust_test', 'stderr': changed}], '/owned')
        self.assertEqual(distinct['unique_error_count'], 2)

    def test_rust_summary_bounds_unique_causes_with_explicit_omission_count(self):
        raw = ''.join(f'error[E0425]: missing unique_{i}\n --> /owned/main.rs:{i+1}:2\n' for i in range(200))
        summary = rust_error_summary([{'profile': 'rust_build', 'stderr': raw}], '/owned', max_bytes=768)
        self.assertLessEqual(len(json.dumps(summary, ensure_ascii=False).encode()), 768)
        self.assertEqual(summary['unique_error_count'], 200)
        self.assertEqual(summary['parsed_error_count'], 200)
        self.assertGreater(len(summary['errors']), 0)
        self.assertEqual(summary['omitted_error_count'], 200 - len(summary['errors']))
        for invalid in (True, 1, -1):
            with self.assertRaisesRegex(ValueError, 'invalid_diagnostic_limit'):
                rust_error_summary([], max_bytes=invalid)
        huge = rust_error_summary([{'profile': 'rust_build', 'stderr': 'error: ' + '界' * 9000}])
        self.assertEqual(huge['unique_error_count'], 1)
        self.assertEqual(huge['omitted_error_count'], 1)
        self.assertEqual(huge['errors'], [])
        self.assertLessEqual(len(json.dumps(huge, ensure_ascii=False).encode()), RUST_ERROR_SUMMARY_BYTES)

    def test_summary_ignores_non_rust_profiles_and_preserves_context_fail_closed_limit(self):
        self.assertEqual(rust_error_summary([{'profile': 'python_test', 'stderr': 'error: not Rust'}])['parsed_error_count'], 0)
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = '/*' + 'x' * CONTEXT_BYTES + '*/'
            workspace.write_file('main.rs', source)
            job = DeveloperJob(workspace, contract(), 'fixture')
            job.feedback = [{'profile': 'rust_build', 'ok': False,
                             'stderr': 'error[E0425]: missing function\n --> main.rs:1:1'}]
            with self.assertRaisesRegex(ValueError, 'project_context_too_large'):
                job.context()
            self.assertEqual(workspace.read_file('main.rs'), source)

    async def test_transport_timeout_preserves_progress_and_has_no_artifact(self):
        async def generator(*args, **kwargs):
            error = TimeoutError('local_model_timeout')
            error.metrics = {'firstcontent_ms': 12, 'outputbytes': 400, 'thinkingbytes': 0}
            raise error
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator, reviewer=approving_reviewer)
            result = await job.run()
            self.assertFalse(result['ok'])
            self.assertEqual(result['reason'], 'local_model_timeout')
            self.assertEqual(result['metrics']['outputbytes'], 400)
            self.assertEqual(result['history'][-1]['metrics'], result['metrics'])
            self.assertNotIn('payload', result)

    async def test_total_deadline_stops_generator_without_its_own_timer(self):
        dispatched = []
        async def generator(*args, **kwargs):
            dispatched.append(True)
            await asyncio.Event().wait()
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator, reviewer=approving_reviewer)
            job.deadline = __import__('time').monotonic() + 1.1
            result = await job.run()
            self.assertEqual(result['reason'], 'developer_deadline')
            self.assertFalse(result['ok'])
            self.assertNotIn('payload', result)
            self.assertEqual(dispatched, [True])

    def test_authenticated_support_receipt_reopens_without_overwrite_or_context_overflow(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            original = DeveloperJob(workspace, contract(), 'fixture')
            original.prepare_support()
            workspace.write_file('main.rs', 'mod earendel_macos; fn main() {}')
            receipt = {key: original.support[key] for key in ('path', 'source_sha256', 'workspace_sha256')}
            reopened = DeveloperJob(Workspace(workspace.root), contract(), 'fixture', prepared_support=receipt)
            context = json.loads(reopened.context()[1]['content'])
            self.assertNotIn('earendel_macos.rs', context['source'])
            self.assertEqual(context['source']['main.rs'], 'mod earendel_macos; fn main() {}')
            self.assertEqual(context['host_support']['workspace_sha256'], receipt['workspace_sha256'])
            workspace.write_file('earendel_macos.rs', 'tampered')
            with self.assertRaisesRegex(ValueError, 'host_support_changed'):
                DeveloperJob(workspace, contract(), 'fixture', prepared_support=receipt)
            self.assertEqual(workspace.read_file('earendel_macos.rs'), 'tampered')
            with self.assertRaisesRegex(ValueError, 'host_support_receipt_invalid'):
                DeveloperJob(workspace, contract(), 'fixture', prepared_support={**receipt, 'workspace_sha256': '0'*64})
            with self.assertRaisesRegex(ValueError, 'host_support_version_unavailable'):
                DeveloperJob(workspace, contract(), 'fixture', prepared_support={**receipt, 'source_sha256': '0'*64})


class IncrementalPlans(unittest.IsolatedAsyncioTestCase):
    def plan(self, edits=None, files=None):
        return {'files': files or [], 'edits': edits or [], 'checks': [], 'finish': True, 'summary': 'fixture'}

    def edit(self, path, source, old, new):
        return {'path': path, 'before_sha256': hashlib.sha256(source.encode()).hexdigest(), 'old': old, 'new': new}

    async def test_collision_repair_schema_survives_valid_partial_repair_and_actual_failed_checks(self):
        from developer_jobs import decode_context
        original = ('fn value()->i32 { missing_a() + missing_b() }\n'
                    'fn main(){println!("{}",value());}\n'
                    '#[test] fn actual_value(){assert_eq!(value(),3);}')
        partial = original.replace('missing_a()', '1')
        final = partial.replace('missing_b()', '2')
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(model, messages, timeout):
                context = decode_context(messages[1]['content'])
                contexts.append(context)
                turn = len(contexts)
                if turn == 1:
                    self.assertNotIn('repair_representation_xor', context)
                    return self.plan(files=[{'path': 'main.rs', 'content': original}]), {}
                if turn == 2:
                    self.assertNotIn('repair_representation_xor', context)
                    # Real validator rejects this collision before any write.
                    return self.plan([self.edit('main.rs', original, 'missing_a()', '1')],
                                     [{'path': 'main.rs', 'content': partial}]), {}
                self.assertTrue(context['repair_representation_xor'])
                self.assertNotIn('Repeated missing-literal edits', context['required_action'])
                self.assertNotIn('complete current application file', context['required_action'])
                schema = plan_schema_for_messages(messages)
                files, edits = schema['anyOf']
                self.assertEqual(files['properties']['edits']['maxItems'], 0)
                self.assertEqual(edits['properties']['files']['maxItems'], 0)
                if turn == 3:
                    self.assertEqual(context['source']['main.rs'], original)
                    self.assertEqual(context['last_feedback'][-1]['plan_error'],
                                     {'field': 'edits[0].path', 'reason': 'duplicate_path'})
                    return self.plan([self.edit('main.rs', original, 'missing_a()', '1')]), {}
                self.assertEqual(turn, 4)
                self.assertEqual(context['source']['main.rs'], partial)
                # The previous valid repair reset feedback; retain only real
                # failed compiler/test outcomes, never synthesize plan errors.
                self.assertTrue(all('profile' in row for row in context['last_feedback']))
                self.assertTrue(all(row['ok'] is False for row in context['last_feedback']))
                self.assertNotIn('invalid_plan', json.dumps(context['last_feedback']))
                return self.plan([self.edit('main.rs', partial, 'missing_b()', '2')]), {}
            job = DeveloperJob(workspace, {**contract(), 'needs_launch': False},
                               'fixture', generator=generator, reviewer=approving_reviewer)
            result = await job.run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 4)
            self.assertEqual(workspace.read_file('main.rs'), final)
            self.assertEqual([(row['step'], row['ok']) for row in result['history']
                              if row['phase'] == 'check'],
                             [(1, False), (1, False), (3, False), (3, False), (4, True), (4, True)])
            self.assertEqual([row['plan_error'] for row in result['history'] if row['phase'] == 'plan'],
                             [{'field': 'edits[0].path', 'reason': 'duplicate_path'}])
            self.assertIs(plan_schema_for_messages(job.context()), PLAN_SCHEMA)
            fresh = DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture')
            self.assertNotIn('repair_representation_xor', decode_context(fresh.context()[1]['content']))
            self.assertIs(plan_schema_for_messages(fresh.context()), PLAN_SCHEMA)

    def test_observed_collision_intersects_missing_edit_fallback_without_affecting_normal_mixed_plans(self):
        from developer_jobs import decode_context
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'fn main(){missing();}')
            workspace.write_file('other.rs', 'original')
            job = DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture')
            job.feedback = [{'profile': 'rust_build', 'ok': False}]
            collision = {'step': 1, 'phase': 'plan', 'ok': False, 'reason': 'invalid_plan',
                         'plan_error': {'field': 'edits[0].path', 'reason': 'duplicate_path'}}
            missing = lambda step: {'step': step, 'phase': 'source', 'ok': False,
                                    'reason': 'edit_source_missing'}
            job.history = [collision, missing(2), {'step': 3, 'phase': 'generation'}, missing(3)]
            messages = job.context()
            context = decode_context(messages[1]['content'])
            self.assertTrue(context['repair_representation_xor'])
            self.assertEqual(context['repair_strategy'], 'complete_files_after_repeated_missing_edit')
            schema = plan_schema_for_messages(messages)
            self.assertEqual(schema['properties']['files']['minItems'], 1)
            self.assertEqual(schema['properties']['edits']['maxItems'], 0)
            # A different duplicate error cannot fabricate this observed
            # files/edits collision; a new/resumed job has no rejection history.
            for history in ([], [{**collision, 'plan_error': {'field': 'files[1].path',
                                                           'reason': 'duplicate_path'}}],
                            [{**collision, 'phase': 'source'}]):
                job.history = history
                ordinary = job.context()
                self.assertNotIn('repair_representation_xor', decode_context(ordinary[1]['content']))
                branches = plan_schema_for_messages(ordinary)['anyOf']
                self.assertTrue(all(branch['properties']['edits']['maxItems'] == 32
                                    and branch['properties']['files']['maxItems'] == 32 for branch in branches))
            mixed = self.plan([self.edit('other.rs', 'original', 'original', 'changed')],
                              [{'path': 'main.rs', 'content': 'fn main(){}'}])
            validate_plan(mixed)
            apply_plan_changes(workspace, mixed)
            self.assertEqual(workspace.read_file('main.rs'), 'fn main(){}')
            self.assertEqual(workspace.read_file('other.rs'), 'changed')
            job.history = [collision]
            job.feedback = [{'profile': 'rust_build', 'ok': True}]
            self.assertIs(plan_schema_for_messages(job.context()), PLAN_SCHEMA)
            job.feedback = [{'ok': False, 'reason': 'edit_source_missing'}]
            self.assertIs(plan_schema_for_messages(job.context()), PLAN_SCHEMA)

    def test_current_job_collision_marker_survives_final_framed_context(self):
        from developer_jobs import decode_context, COMPACT_NON_RUST_INSTRUCTION, CONTEXT_FRAME_INSTRUCTION
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = '// ' + '"' * 16000 + '\n'
            workspace.write_file('app.mjs', source)
            request = 'Modifica il backend Node del progetto chiamato collision-context.'
            job = DeveloperJob(workspace, developer_request({'user_message': request}), 'fixture')
            job.feedback = [{'profile': 'node_test', 'ok': False, 'stderr': 'observed failure'}]
            job.history = [{'step': 1, 'phase': 'plan', 'ok': False, 'reason': 'invalid_plan',
                            'plan_error': {'field': 'edits[0].path', 'reason': 'duplicate_path'}}]
            messages = job.context()
            self.assertEqual(messages[0]['content'], COMPACT_NON_RUST_INSTRUCTION + CONTEXT_FRAME_INSTRUCTION)
            context = decode_context(messages[1]['content'])
            self.assertEqual(context['source'], {'app.mjs': source})
            self.assertEqual(context['request'], request)
            self.assertTrue(context['repair_representation_xor'])
            self.assertEqual(context['last_feedback'][0]['stderr'], 'observed failure')
            files, edits = plan_schema_for_messages(messages)['anyOf']
            self.assertEqual(files['properties']['edits']['maxItems'], 0)
            self.assertEqual(edits['properties']['files']['maxItems'], 0)

    def test_empty_source_creation_schema_is_bounded_and_other_contexts_unchanged(self):
        baseline = json.loads(json.dumps(PLAN_SCHEMA))
        for phase in ('implement', 'repair'):
            context = {'task_phase': phase, 'source': {}, 'last_feedback': []}
            messages = [{'role': 'system', 'content': INSTRUCTION},
                        {'role': 'user', 'content': json.dumps(context)}]
            schema = plan_schema_for_messages(messages)
            self.assertEqual(schema['properties']['files']['minItems'], 1)
            self.assertEqual(schema['properties']['edits']['maxItems'], 0)
            for field in ('path', 'content'):
                self.assertEqual(schema['properties']['files']['items']['properties'][field]['minLength'], 1)
                del schema['properties']['files']['items']['properties'][field]['minLength']
            del schema['properties']['files']['minItems']
            schema['properties']['edits']['maxItems'] = baseline['properties']['edits']['maxItems']
            self.assertEqual(schema, baseline)
        for context in ({'task_phase': 'verify', 'source': {}, 'last_feedback': []},
                        {'task_phase': 'independent_static_review', 'source': {}, 'last_feedback': []},
                        {'task_phase': 'implement', 'source': None},
                        {'task_phase': 'implement', 'source': {'other.rs': 'existing'}},
                        {'task_phase': 'repair', 'source': {'other.rs': 1}}):
            messages = [{'role': 'system', 'content': INSTRUCTION},
                        {'role': 'user', 'content': json.dumps(context)}]
            self.assertIs(plan_schema_for_messages(messages), PLAN_SCHEMA)
        self.assertEqual(PLAN_SCHEMA, baseline)
        from developer_review import review_schema
        critic = review_schema()
        self.assertEqual(critic['properties']['files']['maxItems'], 0)
        self.assertNotIn('minItems', critic['properties']['files'])

    def test_host_repair_schema_requires_nonempty_change_and_keeps_all_baseline_constraints(self):
        baseline = json.loads(json.dumps(PLAN_SCHEMA))
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            job = DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture')
            self.assertEqual(plan_schema_for_messages(job.context())['properties']['files']['minItems'], 1)
            job.feedback = [{'profile': 'rust_build', 'ok': False}]
            self.assertEqual(plan_schema_for_messages(job.context())['properties']['files']['minItems'], 1)
            workspace.write_file('main.rs', 'fn main() { broken(); }')
            job.feedback = []
            self.assertIs(plan_schema_for_messages(job.context()), PLAN_SCHEMA)
            for feedback in ([{'profile': 'rust_build', 'ok': True}],
                             [{'ok': False, 'reason': 'invalid_plan'}],
                             [{'profile': 'not_a_check', 'ok': False}],
                             [{'profile': 'rust_build', 'ok': 0}]):
                job.feedback = feedback
                self.assertIs(plan_schema_for_messages(job.context()), PLAN_SCHEMA)
            job.feedback = [{'profile': 'rust_build', 'ok': False}]
            messages = job.context()
            schema = plan_schema_for_messages(messages)
            self.assertEqual(set(schema), {'anyOf'})
            self.assertEqual(len(schema['anyOf']), 2)
            files, edits = schema['anyOf']
            self.assertEqual(files['properties']['files']['minItems'], 1)
            self.assertIn('edits', edits['required'])
            self.assertEqual(edits['properties']['edits']['minItems'], 1)
            for plan, expected in ((self.plan(), False),
                                   (self.plan(files=[{'path': 'main.rs', 'content': 'actual source'}]), True),
                                   (self.plan([self.edit('main.rs', 'abc def', 'abc', 'A'),
                                               self.edit('main.rs', 'abc def', 'def', 'D')]), True)):
                validate_plan(plan)
                satisfied = (len(plan['files']) >= files['properties']['files']['minItems']
                             or ('edits' in plan and len(plan['edits']) >= edits['properties']['edits']['minItems']))
                self.assertEqual(satisfied, expected)
            # Only these two branch constraints differ from the complete base.
            del files['properties']['files']['minItems']
            edits['required'].remove('edits'); del edits['properties']['edits']['minItems']
            self.assertEqual(files, baseline); self.assertEqual(edits, baseline)
            self.assertEqual(PLAN_SCHEMA, baseline)
            self.assertIn('nonempty files or edits containing the actual repair', messages[1]['content'])
            for context in ({'task_phase': 'implement', 'source': {'main.rs': 'original'},
                             'last_feedback': [{'profile': 'rust_build', 'ok': False}]},
                            {'task_phase': 'repair', 'source': {'main.rs': 'original'},
                             'last_feedback': [{'profile': [], 'ok': False}]}):
                altered = [messages[0], {'role': 'user', 'content': json.dumps(context)}]
                self.assertIs(plan_schema_for_messages(altered), PLAN_SCHEMA)
            for value in ([], None, [messages[1]], [messages[0], {'role':'user','content':'invalid JSON'}],
                          [messages[0], {'role':'user','content':'[' * 10000}],
                          [messages[0], {'role':'user','content':'x'*(CONTEXT_BYTES+1)}],
                          [{'role':'system','content':'unrelated'}, messages[1]]):
                self.assertIs(plan_schema_for_messages(value), PLAN_SCHEMA)

    def test_first_validation_error_is_precise_bounded_and_contains_no_model_values(self):
        private = 'PRIVATE_MODEL_VALUE'
        base = self.plan()
        file = {'path': private, 'content': private}
        edit = self.edit(private, private, private, private)
        cases = [
            ([], '$', 'type_mismatch'), ({}, 'files', 'missing_field'),
            ({**base, private: private}, '$', 'unexpected_fields'),
            ({**base, 'finish': 1, 'files': private}, 'finish', 'type_mismatch'),
            ({**base, 'summary': [private]}, 'summary', 'type_mismatch'),
            ({**base, 'summary': private * 2001}, 'summary', 'limit_exceeded'),
            ({**base, 'files': private}, 'files', 'type_mismatch'),
            ({**base, 'files': [file] * 33}, 'files', 'limit_exceeded'),
            ({**base, 'checks': private}, 'checks', 'type_mismatch'),
            ({**base, 'checks': [private] * 9}, 'checks', 'limit_exceeded'),
            ({**base, 'files': [private]}, 'files[0]', 'type_mismatch'),
            ({**base, 'files': [{private: private}]}, 'files[0]', 'fields_mismatch'),
            ({**base, 'files': [{**file, 'path': 1}]}, 'files[0].path', 'type_mismatch'),
            ({**base, 'files': [{**file, 'content': [private]}]}, 'files[0].content', 'type_mismatch'),
            ({**base, 'files': [file, {**file, 'path': private.lower()}]}, 'files[1].path', 'duplicate_path'),
            ({**base, 'files': [{**file, 'content': '🌍' * 32769}]}, 'files[0].content', 'limit_exceeded'),
            ({**base, 'files': [{**file, 'content': '\ud800' + private}]}, 'files[0].content', 'invalid_utf8'),
            ({**base, 'edits': private}, 'edits', 'type_mismatch'),
            ({**base, 'edits': [edit] * 33}, 'edits', 'limit_exceeded'),
            ({**base, 'edits': [private]}, 'edits[0]', 'type_mismatch'),
            ({**base, 'edits': [{private: private}]}, 'edits[0]', 'fields_mismatch'),
            ({**base, 'edits': [{**edit, 'path': 1}]}, 'edits[0].path', 'type_mismatch'),
            ({**base, 'edits': [{**edit, 'path': ''}]}, 'edits[0].path', 'limit_exceeded'),
            ({**base, 'edits': [{**edit, 'path': 'x' * 241}]}, 'edits[0].path', 'limit_exceeded'),
            ({**base, 'files': [file], 'edits': [edit]}, 'edits[0].path', 'duplicate_path'),
            ({**base, 'edits': [{**edit, 'before_sha256': 1}]}, 'edits[0].before_sha256', 'type_mismatch'),
            ({**base, 'edits': [{**edit, 'before_sha256': private}]}, 'edits[0].before_sha256', 'invalid_sha256'),
            ({**base, 'edits': [{**edit, 'old': [private]}]}, 'edits[0].old', 'type_mismatch'),
            ({**base, 'edits': [{**edit, 'old': ''}]}, 'edits[0].old', 'limit_exceeded'),
            ({**base, 'edits': [{**edit, 'new': [private]}]}, 'edits[0].new', 'type_mismatch'),
            ({**base, 'edits': [{**edit, 'old': 'x' * (128 * 1024 + 1)}]}, 'edits[0].old', 'limit_exceeded'),
            ({**base, 'edits': [{**edit, 'new': 'x' * (128 * 1024 + 1)}]}, 'edits[0].new', 'limit_exceeded'),
            ({**base, 'checks': [private]}, 'checks[0]', 'type_mismatch'),
            ({**base, 'checks': [{private: private}]}, 'checks[0]', 'fields_mismatch'),
            ({**base, 'checks': [{'profile': 1, 'path': private}]}, 'checks[0].profile', 'type_mismatch'),
            ({**base, 'checks': [{'profile': private, 'path': private}]}, 'checks[0].profile', 'unsupported_value'),
            ({**base, 'checks': [{'profile': 'rust_build', 'path': [private]}]}, 'checks[0].path', 'type_mismatch'),
            ({**base, 'files': [{**file, 'path': 'x' * (1024 * 1024)}]}, '$', 'limit_exceeded'),
        ]
        for value, field, reason in cases:
            with self.subTest(field=field, reason=reason):
                with self.assertRaisesRegex(ValueError, '^invalid_plan$') as caught:
                    validate_plan(value)
                detail = caught.exception.plan_error
                self.assertEqual((detail['field'], detail['reason']), (field, reason))
                self.assertLess(len(json.dumps(detail)), 256)
                self.assertNotIn(private, str(caught.exception) + json.dumps(caught.exception.__dict__))

    def test_complete_file_strategy_requires_job_streak_and_actual_failed_mandatory_check(self):
        baseline = json.loads(json.dumps(PLAN_SCHEMA))
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'fn main() { broken(); }')
            job = DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture')
            job.feedback = [{'profile': 'rust_build', 'ok': False}]
            failure = lambda step: {'step': step, 'phase': 'source', 'ok': False,
                                    'reason': 'edit_source_missing'}
            generation = lambda step: {'step': step, 'phase': 'generation', 'metrics': {}}
            job.history = [generation(1), failure(1), generation(2)]
            self.assertNotIn('repair_strategy', json.loads(job.context()[1]['content']))
            self.assertEqual(set(plan_schema_for_messages(job.context())), {'anyOf'})
            job.history += [failure(2), generation(3)]
            repeated = list(job.history)
            messages = job.context()
            context = json.loads(messages[1]['content'])
            self.assertEqual(context['repair_strategy'], 'complete_files_after_repeated_missing_edit')
            schema = plan_schema_for_messages(messages)
            expected = json.loads(json.dumps(PLAN_SCHEMA))
            expected['properties']['files']['minItems'] = 1
            self.assertEqual(schema, expected)
            self.assertEqual(PLAN_SCHEMA, baseline)
            self.assertIn('meaningful assertions', INSTRUCTION)
            self.assertIn('Never\ndelete or ignore tests', INSTRUCTION)
            # A real check (failed or passed), another source failure, a plan
            # failure, or a successful write breaks this job's consecutive streak.
            for intervening in ({'phase': 'check', 'ok': False}, {'phase': 'check', 'ok': True},
                                {'phase': 'source', 'ok': True},
                                {'phase': 'source', 'ok': False, 'reason': 'edit_source_ambiguous'},
                                {'phase': 'plan', 'ok': False, 'reason': 'invalid_plan'}):
                with self.subTest(intervening=intervening):
                    job.history = repeated + [intervening, generation(4), failure(4)]
                    reset = job.context()
                    self.assertNotIn('repair_strategy', json.loads(reset[1]['content']))
                    self.assertEqual(set(plan_schema_for_messages(reset)), {'anyOf'})
            job.history = repeated
            for feedback in ([], [{'profile': 'rust_build', 'ok': True}],
                             [{'ok': False, 'reason': 'edit_source_missing'}],
                             [{'profile': 'rust_build', 'ok': 0}]):
                with self.subTest(feedback=feedback):
                    job.feedback = feedback
                    self.assertNotIn('repair_strategy', json.loads(job.context()[1]['content']))
                    self.assertIs(plan_schema_for_messages(job.context()), PLAN_SCHEMA)
            job.feedback = [{'profile': 'node_check', 'ok': False}]
            self.assertNotIn('repair_strategy', json.loads(job.context()[1]['content']))
            # Resuming with a failed receipt does not fabricate source-failure history.
            job.feedback = [{'profile': 'rust_build', 'ok': False},
                            {'ok': False, 'reason': 'edit_source_missing'}]
            job.history = []
            self.assertNotIn('repair_strategy', json.loads(job.context()[1]['content']))
            self.assertEqual(set(plan_schema_for_messages(job.context())), {'anyOf'})
            # Missing application source requires creation independently of a
            # repair strategy; it cannot authorize editing nonexistent files.
            empty = [messages[0], {'role': 'user', 'content': json.dumps({**context, 'source': {}})}]
            creation = plan_schema_for_messages(empty)
            self.assertEqual(creation['properties']['files']['minItems'], 1)
            self.assertEqual(creation['properties']['edits']['maxItems'], 0)
            # A strategy cannot narrow existing-source cases without failed
            # actual checks and the repair task phase.
            for changes in ({'last_feedback': [{'ok': False, 'reason': 'edit_source_missing'}]},
                            {'last_feedback': [{'profile': 'rust_build', 'ok': True}]},
                            {'task_phase': 'verify'}):
                altered = [messages[0], {'role': 'user', 'content': json.dumps({**context, **changes})}]
                self.assertIs(plan_schema_for_messages(altered), PLAN_SCHEMA)

    def test_repair_representation_honors_request_and_keeps_fallback_and_readonly_authority(self):
        source = 'fn main() { missing_value(); }'
        feedback = [{'profile': 'rust_build', 'path': 'main.rs', 'ok': False, 'exit_code': 1,
                     'stderr': 'error[E0425]: cannot find function `missing_value` in this scope'}]
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', source)
            for request in ('Riscrivi per intero il solo main.rs, conservando i test.\n',
                            'Correggi soltanto la chiamata errata in main.rs.'):
                with self.subTest(request=request):
                    job = DeveloperJob(workspace, {**contract(), 'request': request,
                                                    'needs_launch': False}, 'fixture')
                    job.feedback = copy.deepcopy(feedback)
                    messages = job.context()
                    context = decode_context(messages[1]['content'])
                    self.assertEqual(messages[0]['content'], INSTRUCTION)
                    self.assertEqual(context['request'], request)
                    self.assertEqual(context['source'], {'main.rs': source})
                    self.assertEqual(context['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
                    self.assertEqual(job.feedback, feedback)
                    self.assertEqual(context['last_feedback'][0]['stderr'], feedback[0]['stderr'])
                    self.assertEqual(context['required_action'], context['current_task'])
                    self.assertIn('explicit requested representation before general preferences', context['current_task'])
                    self.assertIn('complete application files for requested rewrites or coupled repairs', context['current_task'])
                    self.assertIn('exact edits for local repairs', context['current_task'])
                    self.assertNotIn('Prefer exact small edits', context['current_task'])
                    self.assertNotIn('initial creation', context['current_task'])
                    self.assertEqual(set(plan_schema_for_messages(messages)), {'anyOf'})
                    # A files/edits collision narrows representation branches,
                    # but does not override the user's choice of either branch.
                    job.history = [{'step': 1, 'phase': 'plan', 'ok': False,
                                    'reason': 'invalid_plan', 'plan_error': {
                                        'field': 'edits[0].path', 'reason': 'duplicate_path'}}]
                    collision_messages = job.context()
                    collision_context = decode_context(collision_messages[1]['content'])
                    self.assertTrue(collision_context['repair_representation_xor'])
                    self.assertNotIn('repair_strategy', collision_context)
                    self.assertEqual(collision_context['current_task'], context['current_task'])
                    self.assertEqual(collision_context['request'], request)
                    self.assertEqual(collision_context['source'], context['source'])
                    self.assertEqual(collision_context['last_feedback'], context['last_feedback'])
                    branches = plan_schema_for_messages(collision_messages)['anyOf']
                    self.assertTrue(any(branch['properties']['files']['maxItems'] == 0
                                        for branch in branches))
                    self.assertTrue(any(branch['properties']['edits']['maxItems'] == 0
                                        for branch in branches))
                    # Observed fallback requirements take precedence over the
                    # ordinary choice of local edits versus complete files.
                    for reason in ('edit_source_missing', 'source_change_required'):
                        job.history = [{'step': step, 'phase': 'source', 'ok': False, 'reason': reason}
                                       for step in (1, 2)]
                        narrowed = job.context()
                        action = decode_context(narrowed[1]['content'])['current_task']
                        self.assertIn('complete current application file with the actual repair', action)
                        self.assertNotIn('exact edits for local repairs', action)
                        schema = plan_schema_for_messages(narrowed)
                        self.assertEqual(schema['properties']['files']['minItems'], 1)
                        if reason == 'source_change_required':
                            self.assertEqual(schema['properties']['edits']['maxItems'], 0)
            readonly = DeveloperJob(workspace, {**contract(), 'request': 'Riscrivi main.rs completo.',
                                                'runtime': 'node', 'role': 'frontend',
                                                'source_readonly': True}, 'fixture')
            readonly.feedback = [{'profile': 'node_test', 'ok': False}]
            readonly_messages = readonly.context()
            action = decode_context(readonly_messages[1]['content'])['current_task']
            self.assertEqual(action, __import__('developer_jobs').SOURCE_VERIFICATION_ACTION)
            self.assertNotIn('coupled repairs', action)
            schema = plan_schema_for_messages(readonly_messages)
            self.assertEqual(schema['properties']['files']['maxItems'], 0)
            self.assertEqual(schema['properties']['edits']['maxItems'], 0)

    def test_unchanged_source_strategy_requires_consecutive_host_rejections_and_failed_mandatory_check(self):
        baseline = copy.deepcopy(PLAN_SCHEMA)
        source = 'fn main() { missing_value(); }'
        failure = lambda step: {'step': step, 'phase': 'source', 'ok': False,
                                'reason': 'source_change_required'}
        generation = lambda step: {'step': step, 'phase': 'generation', 'metrics': {}}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', source)
            job = DeveloperJob(workspace, {**contract(), 'needs_launch': False}, 'fixture')
            failed = [{'profile': 'rust_build', 'ok': False, 'stderr': 'actual compiler failure'}]
            job.feedback = copy.deepcopy(failed)
            job.history = [generation(1), failure(1), generation(2)]
            self.assertNotIn('repair_strategy', decode_context(job.context()[1]['content']))
            job.history += [failure(2), generation(3)]
            repeated = copy.deepcopy(job.history)
            messages = job.context()
            context = decode_context(messages[1]['content'])
            self.assertEqual(context['repair_strategy'], 'complete_files_after_repeated_unchanged_source')
            self.assertEqual(context['source'], {'main.rs': source})
            self.assertEqual(job.feedback, failed)
            self.assertEqual(context['last_feedback'][0]['stderr'], failed[0]['stderr'])
            self.assertIn('no effective source changes', context['current_task'])
            self.assertIn('Identical source is still rejected', context['current_task'])
            self.assertNotIn('missing-literal', context['current_task'])
            self.assertNotIn('Prefer exact small edits', context['current_task'])
            expected = copy.deepcopy(PLAN_SCHEMA)
            expected['properties']['files']['minItems'] = 1
            expected['properties']['edits']['maxItems'] = 0
            self.assertEqual(plan_schema_for_messages(messages), expected)
            # Only generation events can be skipped when counting the streak.
            for intervening in ({'phase': 'check', 'ok': False}, {'phase': 'check', 'ok': True},
                                {'phase': 'source', 'ok': True},
                                {'phase': 'source', 'ok': False, 'reason': 'edit_source_missing'},
                                {'phase': 'plan', 'ok': False, 'reason': 'invalid_plan'},
                                {'phase': 'review', 'finish': False}, {'phase': 'other'}):
                with self.subTest(intervening=intervening):
                    job.history = repeated + [intervening, generation(4), failure(4)]
                    self.assertNotIn('repair_strategy', decode_context(job.context()[1]['content']))
            job.history = repeated
            for feedback in ([], [{'profile': 'rust_build', 'ok': True}],
                             [{'ok': False, 'reason': 'source_change_required'}],
                             [{'profile': 'node_check', 'ok': False}],
                             [{'profile': 'rust_build', 'ok': 0}]):
                with self.subTest(feedback=feedback):
                    job.feedback = feedback
                    self.assertNotIn('repair_strategy', decode_context(job.context()[1]['content']))
            # Failed receipt feedback alone does not invent this job's history.
            job.feedback = failed
            job.history = []
            self.assertNotIn('repair_strategy', decode_context(job.context()[1]['content']))
            job.history = repeated
            workspace.write_file('main.rs', '   ')
            self.assertNotIn('repair_strategy', decode_context(job.context()[1]['content']))
            # The immutable SDK is excluded, so SDK-only state is still creation.
            workspace = Workspace(Path(directory) / 'sdk-only')
            empty = DeveloperJob(workspace, contract(), 'fixture')
            empty.prepare_support()
            empty.feedback, empty.history = failed, repeated
            empty_messages = empty.context()
            self.assertEqual(decode_context(empty_messages[1]['content'])['source'], {})
            self.assertNotIn('repair_strategy', decode_context(empty_messages[1]['content']))
            self.assertEqual(plan_schema_for_messages(empty_messages)['properties']['files']['minItems'], 1)
            # Read-only verification never activates a source repair strategy.
            workspace = Workspace(Path(directory) / 'readonly')
            workspace.write_file('app.mjs', 'export const value = 1;')
            readonly = DeveloperJob(workspace, {**contract(), 'runtime': 'node', 'role': 'frontend',
                                                'source_readonly': True}, 'fixture')
            readonly.feedback = [{'profile': 'node_test', 'ok': False}]
            readonly.history = repeated
            readonly_messages = readonly.context()
            self.assertNotIn('repair_strategy', decode_context(readonly_messages[1]['content']))
            readonly_schema = plan_schema_for_messages(readonly_messages)
            self.assertEqual(readonly_schema['properties']['files']['maxItems'], 0)
            self.assertEqual(readonly_schema['properties']['edits']['maxItems'], 0)
            self.assertEqual(PLAN_SCHEMA, baseline)

    async def test_complete_file_strategy_is_sent_to_owned_transport_without_changing_model_options(self):
        from test_developer_transport import server_for, wire, body_for_plan, MODEL, PLAN
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'fn main(){missing();}')
            job = DeveloperJob(workspace, {**contract(), 'needs_launch': False}, MODEL)
            job.feedback = [{'profile': 'rust_build', 'ok': False}]
            for reason in ('edit_source_missing', 'source_change_required'):
                with self.subTest(reason=reason):
                    job.history = [{'step': 1, 'phase': 'source', 'ok': False, 'reason': reason},
                                   {'step': 2, 'phase': 'generation'},
                                   {'step': 2, 'phase': 'source', 'ok': False, 'reason': reason}]
                    messages = job.context()
                    async with server_for(wire(body_for_plan())) as (port, received, closed, connected):
                        plan, metrics = await generate_plan(MODEL, messages, port=port, timeout=2)
                    self.assertEqual(plan, PLAN)
                    request = received[0][1]
                    expected = json.loads(json.dumps(PLAN_SCHEMA))
                    expected['properties']['files']['minItems'] = 1
                    if reason == 'source_change_required':
                        expected['properties']['edits']['maxItems'] = 0
                    self.assertEqual(request['format'], expected)
                    self.assertEqual(request['messages'], messages)
                    self.assertEqual(request['model'], MODEL)
                    self.assertEqual(request['think'], False)
                    self.assertEqual(request['options'], {'temperature': 0, 'num_ctx': 262144})

    def test_valid_plan_boundaries_and_explicit_container_instruction_remain_unchanged(self):
        cases = [self.plan(files=[{'path': str(i), 'content': ''} for i in range(32)]),
                 {**self.plan(), 'summary': 'x' * 2000,
                  'checks': [{'profile': 'rust_build', 'path': ''}] * 8},
                 self.plan(files=[{'path': '', 'content': '🌍' * 32768}]),
                 self.plan(edits=[{**self.edit('x' * 240, '', 'x', ''),
                     'old': 'x' * (128 * 1024), 'new': 'x' * (128 * 1024)}]),
                 self.plan(edits=[self.edit(str(i), '', 'x', '') for i in range(32)])]
        for value in cases:
            self.assertIs(validate_plan(value), value)
        self.assertEqual(PLAN_SCHEMA['required'], ['files', 'checks', 'finish', 'summary'])
        self.assertIn('{"files":[],"checks":[],"finish":false,"summary":"..."}', INSTRUCTION)
        self.assertIn('Optional edits is a top-level array', INSTRUCTION)
        self.assertIn('MUST NOT include it in files\nor edits', INSTRUCTION)
        self.assertIn('rejects the whole batch', INSTRUCTION)
        self.assertIn('normal builds and --test builds', INSTRUCTION)
        self.assertIn('assert expected observable state or output', INSTRUCTION)

    def test_legacy_schema_and_optional_exact_edits_retain_provider_contract(self):
        legacy = {'files': [], 'checks': [], 'finish': True, 'summary': 'legacy'}
        self.assertIs(validate_plan(legacy), legacy)
        self.assertNotIn('edits', PLAN_SCHEMA['required'])
        self.assertEqual(PLAN_SCHEMA['properties']['edits']['items']['required'], ['path', 'before_sha256', 'old', 'new'])
        self.assertIn('source_sha256', INSTRUCTION)
        self.assertIn('Never invoke drawing or render from CLI unit tests', INSTRUCTION)
        edit = self.edit('main.rs', 'old', 'old', 'new')
        for edits in ([{**edit, 'old': ''}], [{**edit, 'before_sha256': 'wrong'}],
                      [{**edit, 'new': 'x'*(128*1024+1)}], [{**edit, 'regex': True}], None):
            with self.subTest(edits=type(edits).__name__):
                with self.assertRaisesRegex(ValueError, 'invalid_plan'):
                    validate_plan({**self.plan(), 'edits': edits})
        with self.assertRaisesRegex(ValueError, 'invalid_plan'):
            validate_plan(self.plan([edit], [{'path': 'MAIN.rs', 'content': 'duplicate case alias'}]))

    def test_disjoint_original_edits_are_order_independent_and_write_once_with_unicode(self):
        source = 'caffè🌍 alpha beta gamma'
        edits = [self.edit('main.rs', source, 'caffè🌍', '☕'),
                 self.edit('main.rs', source, 'alpha', 'beta and longer'),
                 self.edit('main.rs', source, 'beta', 'B'),
                 self.edit('main.rs', source, ' gamma', '')]
        expected = '☕ beta and longer B'
        for order in (edits, list(reversed(edits)), [edits[i] for i in (2, 0, 3, 1)]):
            with self.subTest(order=[item['old'] for item in order]), tempfile.TemporaryDirectory() as directory:
                workspace = Workspace(Path(directory) / 'project')
                workspace.write_file('main.rs', source)
                with patch.object(workspace, 'write_file', wraps=workspace.write_file) as write:
                    apply_plan_changes(workspace, self.plan(order))
                self.assertEqual(workspace.read_file('main.rs'), expected)
                write.assert_called_once_with('main.rs', expected)
                workspace.rollback_file('main.rs')
                self.assertEqual(workspace.read_file('main.rs'), source)

    def test_multiple_edits_reject_overlap_conflicting_hash_alias_and_nonoriginal_matches_atomically(self):
        source = 'abcdef aa aa'
        first = self.edit('main.rs', source, 'abc', 'REPLACEMENT')
        cases = [
            ([first, self.edit('main.rs', source, 'bcd', 'x')], 'edit_source_overlap'),
            ([first, first], 'edit_source_overlap'),
            ([first, self.edit('main.rs', source, 'aa', 'x')], 'edit_source_ambiguous'),
            ([first, self.edit('main.rs', source, 'REPLACEMENT', 'x')], 'edit_source_missing'),
            ([first, {**self.edit('main.rs', source, 'def', 'x'), 'before_sha256': '0'*64}], 'invalid_plan'),
            ([first, self.edit('MAIN.rs', source, 'def', 'x')], 'invalid_plan'),
            ([{**first, 'before_sha256': '0'*64},
              {**self.edit('main.rs', source, 'def', 'x'), 'before_sha256': '0'*64}], 'edit_version_mismatch'),
        ]
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', source)
            for edits, reason in cases:
                with self.subTest(reason=reason), patch.object(workspace, 'write_file') as write:
                    with self.assertRaisesRegex(ValueError, '^' + reason + '$'):
                        apply_plan_changes(workspace, self.plan(edits, [{'path': 'new.rs', 'content': 'must not publish'}]))
                    write.assert_not_called()
                self.assertEqual(workspace.read_file('main.rs'), source)
                self.assertNotIn('new.rs', [row['path'] for row in workspace.list_files()])
            unicode_edit = self.edit('café.rs', source, 'abc', 'new')
            with self.assertRaisesRegex(ValueError, 'invalid_plan'):
                validate_plan(self.plan([unicode_edit, {**unicode_edit, 'path': 'cafe\u0301.rs', 'old': 'def'}]))
            with self.assertRaisesRegex(ValueError, 'invalid_plan') as caught:
                validate_plan(self.plan(cases[4][0]))
            self.assertEqual(caught.exception.plan_error,
                {'field': 'edits[1].before_sha256', 'reason': 'conflicting_source_sha256'})

    def test_multi_edit_combined_limits_and_noop_reject_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = 'ab' + 'z'*(128*1024-3)
            workspace.write_file('main.rs', source)
            growing = [self.edit('main.rs', source, 'a', 'aa'), self.edit('main.rs', source, 'b', 'bb')]
            noop = [self.edit('main.rs', source, 'a', 'a'), self.edit('main.rs', source, 'b', 'b')]
            for edits, reason, require in ((growing, 'file_too_large', False), (noop, 'source_change_required', True)):
                with self.subTest(reason=reason), patch.object(workspace, 'write_file') as write:
                    with self.assertRaisesRegex(ValueError, reason):
                        apply_plan_changes(workspace, self.plan(edits), require_source_change=require)
                    write.assert_not_called()
            with patch('developer_workspace.MAX_SOURCE_BYTES', len(source.encode())), patch.object(workspace, 'write_file') as write:
                with self.assertRaisesRegex(ValueError, 'source_limit'):
                    apply_plan_changes(workspace, self.plan([growing[0], noop[1]]))
                write.assert_not_called()
            self.assertEqual(workspace.read_file('main.rs'), source)

    def test_overlap_reports_bounded_original_byte_spans_and_global_indices_without_source(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            private = 'PRIVATE_SOURCE_AND_REPLACEMENT'
            source = '🌍 ' + private + ' abcdef'
            workspace.write_file('main.rs', source)
            workspace.write_file('other.rs', 'original other')
            edits = [self.edit('other.rs', 'original other', 'original', 'changed'),
                     self.edit('main.rs', source, 'bcd', private),
                     self.edit('main.rs', source, 'abcdef', private)]
            before = {str(path.relative_to(workspace.root)): hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in workspace.root.rglob('*') if path.is_file()}
            with patch.object(workspace, 'write_file', wraps=workspace.write_file) as write:
                with self.assertRaisesRegex(ValueError, '^edit_source_overlap$') as caught:
                    apply_plan_changes(workspace, self.plan(edits,
                        [{'path': 'new.rs', 'content': private}]))
                write.assert_not_called()
            start = len(source[:source.index('abcdef')].encode())
            expected = {'field': 'edits', 'reason': 'edit_source_overlap', 'path': 'main.rs',
                        'edit_indices': [2, 1], 'original_spans': [
                            {'start_byte': start, 'end_byte': start + 6},
                            {'start_byte': start + 1, 'end_byte': start + 4}]}
            self.assertEqual(caught.exception.plan_error, expected)
            serialized = json.dumps(caught.exception.__dict__)
            self.assertLess(len(serialized.encode()), 512)
            for hidden in (private, source, edits[0]['before_sha256'], edits[1]['before_sha256']):
                self.assertNotIn(hidden, serialized)
            after = {str(path.relative_to(workspace.root)): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in workspace.root.rglob('*') if path.is_file()}
            self.assertEqual(after, before)
            with self.assertRaisesRegex(ValueError, '^edit_source_overlap$') as many:
                apply_plan_changes(workspace, self.plan([edits[2]] * 32))
            self.assertEqual(many.exception.plan_error['edit_indices'], [0, 1])
            self.assertEqual(len(many.exception.plan_error['original_spans']), 2)
            self.assertLess(len(json.dumps(many.exception.__dict__).encode()), 512)
            workspace.rollback_file('main.rs')
            self.assertNotIn('main.rs', [row['path'] for row in workspace.list_files()])

    def test_multi_edit_rollback_restores_original_once_after_later_file_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = 'alpha beta'; workspace.write_file('first.rs', source)
            workspace.write_file('last.rs', 'last')
            edits = [self.edit('first.rs', source, 'alpha', 'A'),
                     self.edit('first.rs', source, 'beta', 'B'), self.edit('last.rs', 'last', 'last', 'changed')]
            original_write = workspace.write_file
            def failure(path, text):
                if path == 'last.rs':
                    raise OSError('owned_storage_failure')
                return original_write(path, text)
            with patch.object(workspace, 'write_file', side_effect=failure) as write:
                with self.assertRaisesRegex(OSError, 'owned_storage_failure'):
                    apply_plan_changes(workspace, self.plan(edits))
            self.assertEqual(write.call_args_list[0].args, ('first.rs', 'A B'))
            self.assertEqual(workspace.read_file('first.rs'), source)
            self.assertEqual(workspace.read_file('last.rs'), 'last')

    async def test_three_real_compiler_errors_repaired_simultaneously_on_original_sha(self):
        source = ('fn first()->i32 { missing_first() }\nfn second()->i32 { missing_second() }\n'
                  'fn third()->i32 { missing_third() }\nfn main(){println!("{}",first()+second()+third());}\n'
                  '#[test] fn actual_values(){assert_eq!((first(),second(),third()),(1,2,3));}')
        contexts = []
        async def generator(model, messages, timeout):
            context = json.loads(messages[1]['content']); contexts.append(context)
            if len(contexts) == 1:
                return self.plan(files=[{'path': 'main.rs', 'content': source}]), {}
            self.assertEqual(len(contexts), 2)
            self.assertEqual(context['task_phase'], 'repair')
            self.assertEqual(context['source']['main.rs'], source)
            schema = plan_schema_for_messages(messages)
            self.assertEqual(set(schema), {'anyOf'})
            for name in ('missing_first', 'missing_second', 'missing_third'):
                self.assertIn(name, json.dumps(context['compiler_errors']))
            edits = [self.edit('main.rs', source, old, new) for old, new in
                     (('missing_third()', '3'), ('missing_first()', '1'), ('missing_second()', '2'))]
            self.assertGreaterEqual(len(edits), schema['anyOf'][1]['properties']['edits']['minItems'])
            return self.plan(edits), {}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            with patch.object(workspace, 'write_file', wraps=workspace.write_file) as write:
                result = await DeveloperJob(workspace, {**contract(), 'needs_launch': False},
                                            'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(write.call_count, 2)
            checked = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([(row['step'],row['ok']) for row in checked], [(1,False),(1,False),(2,True),(2,True)])
            self.assertIn('actual_values ... ok', checked[-1]['stdout'])
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                self.assertEqual(archive.read('main.rs').decode(), workspace.read_file('main.rs'))
                self.assertIn('build/app', archive.namelist())

    def test_literal_replacement_and_stale_hash_reject_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = 'literal .* [x] $1 and original'
            workspace.write_file('main.rs', source)
            edit = self.edit('main.rs', source, '.* [x] $1', 'literal result')
            apply_plan_changes(workspace, self.plan([edit]))
            self.assertEqual(workspace.read_file('main.rs'), 'literal literal result and original')
            with self.assertRaisesRegex(ValueError, 'edit_version_mismatch'):
                apply_plan_changes(workspace, self.plan([edit]))
            self.assertEqual(workspace.read_file('main.rs'), 'literal literal result and original')

    def test_ambiguous_overlapping_matches_and_missing_old_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'aaa')
            for old, reason, count in (('aa', 'edit_source_ambiguous', 2), ('absent', 'edit_source_missing', 0)):
                with self.subTest(old=old), self.assertRaisesRegex(ValueError, reason) as caught:
                    apply_plan_changes(workspace, self.plan([self.edit('main.rs', 'aaa', old, 'new')]))
                self.assertEqual(caught.exception.plan_error, {'field': 'edits[0].old', 'reason': reason,
                    'path': 'main.rs', 'edit_index': 0, 'literal_occurrences': count,
                    'count_capped_at': 2, 'source_version_matches': True})
                self.assertEqual(workspace.read_file('main.rs'), 'aaa')

    def test_literal_failure_reports_global_index_without_contents_and_changes_no_batch_files(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            private = 'PRIVATE_CURRENT_SOURCE'
            source = '🌍 ' + private + ' abcdef ' + 'aa ' * 20
            workspace.write_file('main.rs', source)
            workspace.write_file('other.rs', 'other original')
            before = {str(path.relative_to(workspace.root)): hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in workspace.root.rglob('*') if path.is_file()}
            for old, reason, count in (('PRIVATE_MISSING_OLD', 'edit_source_missing', 0),
                                      ('aa', 'edit_source_ambiguous', 2)):
                edits = [self.edit('other.rs', 'other original', 'original', 'changed'),
                         self.edit('main.rs', source, 'abcdef', 'changed'),
                         self.edit('main.rs', source, old, 'PRIVATE_NEW_CONTENT')]
                with self.subTest(reason=reason), patch.object(workspace, 'write_file', wraps=workspace.write_file) as write:
                    with self.assertRaisesRegex(ValueError, '^' + reason + '$') as caught:
                        apply_plan_changes(workspace, self.plan(edits,
                            [{'path': 'new.rs', 'content': 'PRIVATE_NEW_FILE'}]))
                    write.assert_not_called()
                self.assertEqual(caught.exception.plan_error, {'field': 'edits[2].old', 'reason': reason,
                    'path': 'main.rs', 'edit_index': 2, 'literal_occurrences': count,
                    'count_capped_at': 2, 'source_version_matches': True})
                metadata = json.dumps(caught.exception.__dict__)
                self.assertLess(len(metadata.encode()), 512)
                for hidden in (private, source, 'PRIVATE_MISSING_OLD', 'PRIVATE_NEW_CONTENT',
                               'PRIVATE_NEW_FILE', edits[2]['before_sha256']):
                    self.assertNotIn(hidden, metadata)
                after = {str(path.relative_to(workspace.root)): hashlib.sha256(path.read_bytes()).hexdigest()
                         for path in workspace.root.rglob('*') if path.is_file()}
                self.assertEqual(after, before)
            stale = {**self.edit('main.rs', source, 'PRIVATE_MISSING_OLD', 'new'),
                     'before_sha256': '0' * 64}
            with self.assertRaisesRegex(ValueError, 'edit_version_mismatch') as caught:
                apply_plan_changes(workspace, self.plan([stale]))
            self.assertFalse(hasattr(caught.exception, 'plan_error'))
            workspace.rollback_file('main.rs')
            self.assertNotIn('main.rs', [row['path'] for row in workspace.list_files()])

    def test_invalid_second_edit_changes_no_files_including_new_full_file(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('first.rs', 'first')
            workspace.write_file('second.rs', 'second')
            plan = self.plan([self.edit('first.rs', 'first', 'first', 'changed'),
                              self.edit('second.rs', 'stale', 'second', 'changed')],
                             [{'path': 'new.rs', 'content': 'new file'}])
            with self.assertRaisesRegex(ValueError, 'edit_version_mismatch'):
                apply_plan_changes(workspace, plan)
            self.assertEqual(workspace.read_file('first.rs'), 'first')
            self.assertEqual(workspace.read_file('second.rs'), 'second')
            self.assertNotIn('new.rs', [row['path'] for row in workspace.list_files()])

    def test_unsafe_missing_and_sdk_paths_never_admit_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            job = DeveloperJob(workspace, contract(), 'fixture')
            job.prepare_support()
            sdk = workspace.read_file('earendel_macos.rs')
            for path in ('../outside.rs', '/tmp/outside.rs', '.env', 'build/app', 'missing.rs',
                         'earendel_macos.rs', 'EARendel_macos.RS'):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    apply_plan_changes(workspace, self.plan([self.edit(path, sdk, sdk[:30], 'replacement')],
                        [{'path': 'new.rs', 'content': 'must not be written'}]), job.support)
                self.assertEqual(workspace.read_file('earendel_macos.rs'), sdk)
                self.assertNotIn('new.rs', [row['path'] for row in workspace.list_files()])

    def test_existing_case_alias_cannot_overwrite_and_rollback_another_source_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'original')
            with self.assertRaisesRegex(ValueError, 'project_path_alias'):
                apply_plan_changes(workspace, self.plan(files=[{'path': 'MAIN.rs', 'content': 'replacement'}]))
            self.assertEqual(workspace.read_file('main.rs'), 'original')
            self.assertEqual([row['path'] for row in workspace.list_files()], ['main.rs'])

    def test_unicode_equivalent_file_and_parent_paths_are_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('café.rs', 'original')
            workspace.write_file('résumé/first.rs', 'first')
            stored = {row['path']: workspace.read_file(row['path']) for row in workspace.list_files()}
            for path in ('cafe\u0301.rs', 're\u0301sume\u0301/second.rs'):
                with self.subTest(path=path), patch.object(workspace, 'write_file') as write:
                    with self.assertRaisesRegex(ValueError, 'project_path_alias'):
                        apply_plan_changes(workspace, self.plan(files=[{'path': path, 'content': 'replacement'}]))
                    write.assert_not_called()
                self.assertEqual({row['path']: workspace.read_file(row['path']) for row in workspace.list_files()}, stored)
            with self.assertRaisesRegex(ValueError, 'invalid_plan'):
                validate_plan(self.plan(files=[{'path': 'café.rs', 'content': 'a'}, {'path': 'cafe\u0301.rs', 'content': 'b'}]))

    def test_planned_and_existing_file_directory_collisions_fail_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('existing.rs', 'original')
            workspace.write_file('folder/child.rs', 'child')
            for paths in (('a.rs', 'a.rs/child.rs'), ('existing.rs/child.rs',), ('folder',)):
                with self.subTest(paths=paths), patch.object(workspace, 'write_file') as write:
                    with self.assertRaisesRegex(ValueError, 'project_path_conflict'):
                        apply_plan_changes(workspace, self.plan(files=[{'path': path, 'content': 'replacement'} for path in paths]))
                    write.assert_not_called()
                self.assertEqual(workspace.read_file('existing.rs'), 'original')
                self.assertEqual(workspace.read_file('folder/child.rs'), 'child')

    def test_growing_edit_over_file_limit_changes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = 'a' + 'z'*(128*1024-1)
            workspace.write_file('main.rs', source)
            with self.assertRaisesRegex(ValueError, 'file_too_large'):
                apply_plan_changes(workspace, self.plan([self.edit('main.rs', source, 'a', 'aa')]))
            self.assertEqual(workspace.read_file('main.rs'), source)

    def test_write_failure_rolls_back_completed_existing_and_new_files(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('first.rs', 'first')
            workspace.write_file('last.rs', 'last')
            original_write = workspace.write_file
            def failure(path, text):
                if path == 'last.rs':
                    raise OSError('fixture_storage_failure')
                return original_write(path, text)
            plan = self.plan([self.edit('last.rs', 'last', 'last', 'changed')],
                [{'path': 'first.rs', 'content': 'changed'}, {'path': 'new.rs', 'content': 'new'}])
            with patch.object(workspace, 'write_file', side_effect=failure):
                with self.assertRaisesRegex(OSError, 'fixture_storage_failure'):
                    apply_plan_changes(workspace, plan)
            self.assertEqual(workspace.read_file('first.rs'), 'first')
            self.assertEqual(workspace.read_file('last.rs'), 'last')
            self.assertNotIn('new.rs', [row['path'] for row in workspace.list_files()])

    async def test_rejected_edit_has_no_build_and_retains_real_failure_feedback(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'fn main() {}')
            async def generator(*args, **kwargs):
                return self.plan([self.edit('main.rs', 'stale source', 'fn main()', 'fn fixed()')]), {}
            job = DeveloperJob(workspace, contract(), 'fixture', generator=generator, reviewer=approving_reviewer)
            with patch('developer_jobs.MAX_ROUNDS', 2), patch.object(workspace, 'run', AsyncMock()) as run:
                result = await job.run()
            run.assert_not_awaited()
            self.assertFalse(result['ok'])
            self.assertNotIn('payload', result)
            self.assertEqual(workspace.read_file('main.rs'), 'fn main() {}')
            self.assertTrue(any(row.get('reason') == 'edit_version_mismatch' for row in result['history']))

    async def test_actual_compiler_failure_is_repaired_by_small_edit_and_reverified_every_round(self):
        contexts = []
        source = ('fn value()->i32 { undefined_symbol() }\n'
                  'fn main(){println!("{}",value());}\n'
                  '#[test] fn actual_logic(){assert_eq!(value(),3);}')
        async def generator(model, messages, timeout):
            data = json.loads(messages[1]['content'])
            contexts.append(data)
            if len(contexts) == 1:
                return {'files': [{'path': 'main.rs', 'content': source}], 'checks': [], 'finish': False, 'summary': 'needs verification'}, {}
            self.assertIn('exact edits for local repairs', data['current_task'])
            edit = {'path': 'main.rs', 'before_sha256': data['source_sha256']['main.rs'], 'old': 'undefined_symbol()', 'new': '3'}
            return self.plan([edit]), {}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            result = await DeveloperJob(workspace, contract(), 'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 2)
            self.assertEqual(contexts[1]['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
            self.assertEqual(workspace.read_file('main.rs'), source.replace('undefined_symbol()', '3'))
            for step, ok in ((1, False), (2, True)):
                checks = [row for row in result['history'] if row.get('step') == step and row['phase'] == 'check']
                self.assertEqual({row['profile'] for row in checks}, {'rust_build', 'rust_test'})
                self.assertTrue(all(row['ok'] == ok for row in checks))
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                self.assertIn('build/Progetto.app/Contents/MacOS/Progetto', archive.namelist())

    async def test_real_syntax_failure_repeated_missing_literals_require_complete_repair(self):
        private = 'PRIVATE_CURRENT_SOURCE'
        block = 'fn value()->i32 { 3 }\n}\nfn main() {}'
        repaired = 'fn value()->i32 { 3 }\nfn main() {}'
        source = '// ' + private + '\n' + block + '\n#[test] fn actual_value(){assert_eq!(value(),3);}'
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(model, messages, timeout):
                context = json.loads(messages[1]['content'])
                contexts.append(context)
                turn = len(contexts)
                if turn == 1:
                    return self.plan(files=[{'path': 'main.rs', 'content': source}]), {}
                self.assertEqual(context['source']['main.rs'], source)
                self.assertEqual(context['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
                checks = [row for row in context['last_feedback'] if 'profile' in row]
                self.assertEqual([row['profile'] for row in checks], ['rust_build', 'rust_test'])
                self.assertTrue(all(row['ok'] is False for row in checks))
                self.assertIn('unexpected closing delimiter', json.dumps(context['compiler_errors']))
                self.assertNotIn('new.rs', context['source'])
                if turn == 2:
                    # Correct version, but imagined old fragment omits the extra brace.
                    return self.plan([self.edit('main.rs', source, repaired, 'PRIVATE_NEW_CONTENT')],
                                     [{'path': 'new.rs', 'content': 'must not be written'}]), {}
                self.assertIn(turn, (3, 4))
                self.assertEqual(checks, contexts[1]['last_feedback'])
                reason, count = 'edit_source_missing', 0
                rejected = context['last_feedback'][-1]
                self.assertEqual(rejected['reason'], reason)
                self.assertEqual(rejected['plan_error'], {'field': 'edits[0].old', 'reason': reason,
                    'path': 'main.rs', 'edit_index': 0, 'literal_occurrences': count,
                    'count_capped_at': 2, 'source_version_matches': True})
                self.assertLess(len(json.dumps(rejected).encode()), 512)
                for hidden in (private, 'PRIVATE_NEW_CONTENT', source, context['source_sha256']['main.rs']):
                    self.assertNotIn(hidden, json.dumps(rejected))
                self.assertIn('current source snapshot, including braces and whitespace', context['required_action'])
                self.assertIn('exact unique literal', context['required_action'])
                self.assertIn('complete repaired file', context['required_action'])
                self.assertEqual(context['required_action'], context['current_task'])
                if turn == 3:
                    self.assertNotIn('repair_strategy', context)
                    self.assertIn('anyOf', plan_schema_for_messages(messages))
                    return self.plan([self.edit('main.rs', source, repaired, 'PRIVATE_NEW_CONTENT')]), {}
                self.assertEqual(context['repair_strategy'], 'complete_files_after_repeated_missing_edit')
                self.assertIn('complete current application file', context['required_action'])
                self.assertNotIn('Prefer exact small edits', context['required_action'])
                schema = plan_schema_for_messages(messages)
                self.assertNotIn('anyOf', schema)
                self.assertEqual(schema['properties']['files']['minItems'], 1)
                unchanged = self.plan(files=[{'path': 'main.rs', 'content': source}])
                with patch.object(workspace, 'write_file', wraps=workspace.write_file) as rejected_write:
                    with self.assertRaisesRegex(ValueError, 'source_change_required'):
                        apply_plan_changes(workspace, unchanged, require_source_change=True)
                    rejected_write.assert_not_called()
                return self.plan(files=[{'path': 'main.rs', 'content': source.replace(block, repaired)}]), {}
            with patch.object(workspace, 'write_file', wraps=workspace.write_file) as write:
                result = await DeveloperJob(workspace, {**contract(), 'needs_launch': False},
                                            'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 4)
            self.assertEqual(write.call_count, 2)
            checked = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([(row['step'], row['ok']) for row in checked],
                             [(1, False), (1, False), (4, True), (4, True)])
            rejected = [row for row in result['history'] if row['phase'] == 'source']
            self.assertEqual([row['reason'] for row in rejected], ['edit_source_missing', 'edit_source_missing'])
            for row, context in zip(rejected, contexts[2:]):
                self.assertEqual(row['plan_error'], context['last_feedback'][-1]['plan_error'])
            self.assertNotIn(private, json.dumps(rejected))
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                self.assertEqual(archive.read('main.rs').decode(), source.replace(block, repaired))
                self.assertIn('build/app', archive.namelist())
                self.assertNotIn('new.rs', archive.namelist())
            workspace.rollback_file('main.rs')
            self.assertEqual(workspace.read_file('main.rs'), source)

    async def test_actual_failed_checks_overlap_precise_feedback_then_merged_repair_passes(self):
        private = 'PRIVATE_CONTAINING_BLOCK'
        block = '// ' + private + '\nfn value()->i32 { missing_value() }'
        repaired = block.replace('missing_value()', '3')
        source = block + '\nfn main(){println!("{}",value());}\n' + \
                 '#[test] fn actual_value(){assert_eq!(value(),3);}'
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(model, messages, timeout):
                context = json.loads(messages[1]['content'])
                contexts.append(context)
                turn = len(contexts)
                if turn == 1:
                    return self.plan(files=[{'path': 'main.rs', 'content': source}]), {}
                self.assertEqual(context['source']['main.rs'], source)
                self.assertEqual(context['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
                checks = [row for row in context['last_feedback'] if 'profile' in row]
                self.assertEqual([row['profile'] for row in checks], ['rust_build', 'rust_test'])
                self.assertTrue(all(row['ok'] is False for row in checks))
                self.assertIn('missing_value', json.dumps(context['compiler_errors']))
                self.assertNotIn('new.rs', context['source'])
                if turn == 2:
                    return self.plan([self.edit('main.rs', source, block, repaired),
                                      self.edit('main.rs', source, 'missing_value()', '3')],
                                     [{'path': 'new.rs', 'content': 'must not be written'}]), {}
                self.assertEqual(turn, 3)
                self.assertEqual(checks, contexts[1]['last_feedback'])
                rejected = context['last_feedback'][-1]
                self.assertEqual(rejected['reason'], 'edit_source_overlap')
                self.assertEqual(rejected['plan_error']['edit_indices'], [0, 1])
                start = source.index('missing_value()')
                self.assertEqual(rejected['plan_error'], {
                    'field': 'edits', 'reason': 'edit_source_overlap', 'path': 'main.rs',
                    'edit_indices': [0, 1], 'original_spans': [
                        {'start_byte': 0, 'end_byte': len(block.encode())},
                        {'start_byte': start, 'end_byte': start + len('missing_value()')}]})
                self.assertLess(len(json.dumps(rejected).encode()), 512)
                for hidden in (private, source, context['source_sha256']['main.rs']):
                    self.assertNotIn(hidden, json.dumps(rejected))
                self.assertIn('ONE edit of the original block', context['required_action'])
                self.assertIn('complete repaired file', context['required_action'])
                self.assertEqual(context['required_action'], context['current_task'])
                return self.plan([self.edit('main.rs', source, block, repaired)]), {}
            with patch.object(workspace, 'write_file', wraps=workspace.write_file) as write:
                result = await DeveloperJob(workspace, {**contract(), 'needs_launch': False},
                                            'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 3)
            self.assertEqual(write.call_count, 2)
            self.assertEqual(workspace.read_file('main.rs'), source.replace(block, repaired))
            checked = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([(row['step'], row['ok']) for row in checked],
                             [(1, False), (1, False), (3, True), (3, True)])
            rejected_history = [row for row in result['history'] if row['phase'] == 'source']
            self.assertEqual(len(rejected_history), 1)
            self.assertEqual(rejected_history[0]['plan_error'], contexts[2]['last_feedback'][-1]['plan_error'])
            self.assertNotIn(private, json.dumps(rejected_history))
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                self.assertEqual(archive.read('main.rs').decode(), source.replace(block, repaired))
                self.assertIn('build/app', archive.namelist())
                self.assertNotIn('new.rs', archive.namelist())
            workspace.rollback_file('main.rs')
            self.assertEqual(workspace.read_file('main.rs'), source)

    async def test_failed_real_checks_reject_empty_and_identical_repairs_until_actual_edit(self):
        source = ('fn value()->i32 { missing_value() }\nfn main(){println!("{}",value());}\n'
                  '#[test] fn actual_value(){assert_eq!(value(),3);}')
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(model, messages, timeout):
                context = json.loads(messages[1]['content'])
                contexts.append(context)
                turn = len(contexts)
                self.assertEqual(context['iteration'], turn)
                if turn == 1:
                    return self.plan(files=[{'path': 'main.rs', 'content': source}]), {}
                checks = [row for row in context['last_feedback'] if 'profile' in row]
                self.assertEqual([row['profile'] for row in checks], ['rust_build', 'rust_test'])
                self.assertTrue(all(not row['ok'] for row in checks))
                self.assertEqual(workspace.read_file('main.rs'), source)
                self.assertEqual(context['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
                self.assertIn('missing_value', json.dumps(context['compiler_errors']))
                self.assertEqual([(row['path'], row['kind']) for row in workspace.artifacts()],
                                 [('main.rs', 'source')])
                if turn > 2:
                    self.assertEqual(context['last_feedback'][:2], contexts[1]['last_feedback'])
                    rejected = [row for row in context['last_feedback'] if 'profile' not in row]
                    self.assertEqual(rejected, [{'ok': False, 'reason': 'source_change_required',
                                                 'stdout': '', 'stderr': ''}])
                    self.assertIn('Checks remain failed; submit an actual source repair', context['required_action'])
                if turn == 2:
                    self.assertIn('explicit requested representation before general preferences', context['current_task'])
                    return self.plan(), {}
                if turn == 3:
                    return self.plan(files=[{'path': 'main.rs', 'content': source}]), {}
                if turn == 4:
                    self.assertEqual(context['repair_strategy'], 'complete_files_after_repeated_unchanged_source')
                    schema = plan_schema_for_messages(messages)
                    self.assertEqual(schema['properties']['files']['minItems'], 1)
                    self.assertEqual(schema['properties']['edits']['maxItems'], 0)
                    # Even after fallback, repeating the full file is no repair.
                    return self.plan(files=[{'path': 'main.rs', 'content': source}]), {}
                self.assertEqual(turn, 5)
                self.assertEqual(context['repair_strategy'], 'complete_files_after_repeated_unchanged_source')
                return self.plan(files=[{'path': 'main.rs', 'content': source.replace('missing_value()', '3')}]), {}
            with patch.object(workspace, 'write_file', wraps=workspace.write_file) as write:
                result = await DeveloperJob(workspace, {**contract(), 'needs_launch': False},
                                            'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 5)
            self.assertEqual(write.call_count, 2)
            self.assertEqual(workspace.read_file('main.rs'), source.replace('missing_value()', '3'))
            checked = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([(row['step'], row['ok']) for row in checked],
                             [(1, False), (1, False), (5, True), (5, True)])
            self.assertIn('actual_value ... ok', checked[-1]['stdout'])
            rejected = [row for row in result['history'] if row['phase'] == 'source']
            self.assertEqual([(row['step'], row['reason']) for row in rejected],
                             [(2, 'source_change_required'), (3, 'source_change_required'),
                              (4, 'source_change_required')])
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                self.assertEqual(archive.read('main.rs').decode(), workspace.read_file('main.rs'))
                self.assertIn('build/app', archive.namelist())

    async def test_unchanged_sources_after_real_passing_checks_can_request_final_verification(self):
        source = ('fn value()->i32 { 3 }\nfn main(){println!("{}",value());}\n'
                  '#[test] fn actual_value(){assert_eq!(value(),3);}')
        contexts = []
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            async def generator(model, messages, timeout):
                context = json.loads(messages[1]['content'])
                contexts.append(context)
                turn = len(contexts)
                self.assertEqual(context['iteration'], turn)
                if turn == 1:
                    return {**self.plan(files=[{'path': 'main.rs', 'content': source}]), 'finish': False}, {}
                if turn == 2:
                    self.assertEqual(context['task_phase'], 'verify')
                    self.assertTrue(all(row['ok'] for row in context['last_feedback']))
                    return {**self.plan(files=[{'path': 'main.rs', 'content': source}]), 'finish': False}, {}
                self.assertEqual(turn, 3)
                self.assertEqual(context['task_phase'], 'repair')
                self.assertEqual(context['last_feedback'][-1]['reason'], 'unfinished_verification_no_progress')
                self.assertTrue(all(row['ok'] for row in context['last_feedback'] if 'profile' in row))
                return self.plan(), {}
            with patch.object(workspace, 'write_file', wraps=workspace.write_file) as write:
                result = await DeveloperJob(workspace, {**contract(), 'needs_launch': False},
                                            'fixture', generator=generator, reviewer=approving_reviewer).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(write.call_count, 1)
            checked = [row for row in result['history'] if row['phase'] == 'check']
            self.assertEqual([row['step'] for row in checked], [1, 1, 3, 3])
            self.assertTrue(all(row['ok'] for row in checked))
            rejected = [row for row in result['history'] if row['phase'] == 'source']
            self.assertEqual([(row['step'], row['reason']) for row in rejected],
                             [(2, 'unfinished_verification_no_progress')])
            self.assertIn('payload', result)

    async def test_clamped_generation_timeout_reserves_cleanup_and_preserves_partial_metrics(self):
        observed = []
        async def generator(*args, **kwargs):
            observed.append(kwargs['timeout'])
            error = TimeoutError('local_model_timeout')
            error.metrics = {'outputbytes': 123, 'firstcontent_ms': 10}
            raise error
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator, reviewer=approving_reviewer)
            job.deadline = __import__('time').monotonic() + 5
            result = await job.run()
        self.assertGreater(observed[0], 3)
        self.assertLessEqual(observed[0], 4)
        self.assertEqual(result['reason'], 'developer_deadline')
        self.assertEqual(result['metrics']['outputbytes'], 123)
        self.assertNotIn('payload', result)

    async def test_real_partial_stream_clamped_by_job_retains_metrics_without_deadline_race(self):
        from test_developer_transport import server_for, record, MODEL
        payload = b'HTTP/1.1 200 OK\r\n\r\n' + record('{"files":')
        async with server_for(payload, stall=True) as (port, _, closed, _):
            async def generator(model, messages, timeout):
                return await generate_plan(model, messages, timeout=timeout, port=port)
            with tempfile.TemporaryDirectory() as directory:
                job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), MODEL, generator=generator, reviewer=approving_reviewer)
                job.deadline = __import__('time').monotonic() + 1.2
                result = await job.run()
            await asyncio.wait_for(closed.wait(), 2)
        self.assertEqual(result['reason'], 'developer_deadline')
        self.assertEqual(result['metrics']['outputbytes'], len('{"files":'))
        self.assertIsNotNone(result['metrics']['firstcontent_ms'])
        self.assertNotIn('payload', result)

    async def test_less_than_cleanup_reserve_never_dispatches_another_generation(self):
        generator = AsyncMock()
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator, reviewer=approving_reviewer)
            job.deadline = __import__('time').monotonic() + 0.5
            result = await job.run()
        generator.assert_not_awaited()
        self.assertEqual(result['reason'], 'developer_deadline')
        self.assertNotIn('payload', result)


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    async def test_fragment_progress_before_completion_and_silent_age(self):
        from test_developer_transport import MODEL, PLAN, record
        import time
        release, connected = asyncio.Event(), asyncio.Event()
        handlers = set()
        first = json.dumps(PLAN)[:20]
        async def handler(reader, writer):
            handlers.add(asyncio.current_task())
            try:
                head = await reader.readuntil(b'\r\n\r\n')
                size = int(next(x.split(b':', 1)[1] for x in head.split(b'\r\n') if x.lower().startswith(b'content-length:')))
                await reader.readexactly(size)
                writer.write(b'HTTP/1.1 200 OK\r\n\r\n' + record(first, thinking='PRIVATE REASONING'))
                await writer.drain(); connected.set()
                await release.wait()
                writer.write(record(json.dumps(PLAN)[20:], done=True))
                await writer.drain()
            finally:
                writer.close(); await writer.wait_closed()
                handlers.discard(asyncio.current_task())
        server = await asyncio.start_server(handler, '127.0.0.1', 0)
        try:
            with tempfile.TemporaryDirectory() as directory:
                job = DeveloperJob(Workspace(Path(directory)/'project'), contract(), MODEL)
                port = server.sockets[0].getsockname()[1]
                async def injected(model, messages, timeout):
                    return await generate_plan(model, messages, timeout=timeout, port=port)
                task = asyncio.create_task(job.generation(injected, []))
                await asyncio.wait_for(connected.wait(), 1)
                for _ in range(100):
                    live = job.progress_snapshot()
                    if live['output_bytes']: break
                    await asyncio.sleep(.001)
                self.assertFalse(task.done())
                self.assertEqual(live['output_bytes'], len(first.encode()))
                self.assertEqual(live['thinking_bytes'], len('PRIVATE REASONING'.encode()))
                later = job.progress_snapshot(now=time.monotonic()+3)
                self.assertEqual(later['output_bytes'], live['output_bytes'])
                self.assertGreaterEqual(later['last_fragment_age_ms'], 3000)
                self.assertNotIn('PRIVATE', json.dumps(later))
                release.set(); actual, metrics = await asyncio.wait_for(task, 1)
                self.assertEqual(actual, PLAN)
                self.assertEqual(job.progress_snapshot()['output_bytes'], metrics['outputbytes'])
        finally:
            release.set(); server.close(); await server.wait_closed()
            if handlers: await asyncio.gather(*list(handlers))

    async def test_silent_stream_timeout_cancel_and_observer_failure_are_isolated(self):
        from test_developer_transport import MODEL, record, wire, server_for
        import time
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory)/'project'), contract(), MODEL)
            job.progress_event('generation', round=1)
            silent = job.progress_snapshot(now=time.monotonic()+2)
            self.assertEqual(silent['output_bytes'],0)
            self.assertIsNone(silent['last_fragment_age_ms'])
            self.assertGreaterEqual(silent['last_event_age_ms'],2000)
            # No body fragments: a socket connection is not model progress.
            async with server_for(b'HTTP/1.1 200 OK\r\n\r\n', stall=True) as (port, _, closed, _):
                async def timeout_generator(model, messages, timeout):
                    return await generate_plan(model,messages,port=port,timeout=.03)
                with self.assertRaises(TimeoutError): await job.generation(timeout_generator,[])
                await asyncio.wait_for(closed.wait(),1)
            self.assertEqual(job.progress_snapshot()['output_bytes'],0)
            self.assertIsNone(job.progress_snapshot()['last_fragment_age_ms'])
            # A partial stream is visible before cancellation and retained afterward.
            job.progress_observer = Mock(side_effect=OSError('telemetry unavailable'))
            async with server_for(wire(record('{"files":', thinking='PRIVATE'),mode='eof'), stall=True) as (port, _, closed, connected):
                async def cancelling_generator(model, messages, timeout):
                    return await generate_plan(model,messages,port=port,timeout=timeout)
                task = asyncio.create_task(job.generation(cancelling_generator,[]))
                await asyncio.wait_for(connected.wait(),1)
                for _ in range(100):
                    if job.progress_snapshot()['output_bytes']: break
                    await asyncio.sleep(.001)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError): await task
                await asyncio.wait_for(closed.wait(),1)
            self.assertEqual(job.progress_snapshot()['output_bytes'],len('{"files":'))
            self.assertNotIn('PRIVATE',json.dumps(job.progress_snapshot()))
            # Subsequent injected generators retain the old signature; no callback leaks.
            fresh = DeveloperJob(Workspace(Path(directory)/'fresh'), contract(), MODEL)
            generator = AsyncMock(return_value=({'fixture':'only'},{}))
            self.assertEqual(await fresh.generation(generator,[]),({'fixture':'only'},{}))
            self.assertEqual(fresh.progress_snapshot()['output_bytes'],0)
            self.assertIsNone(fresh.progress_snapshot()['last_fragment_age_ms'])

    async def test_real_job_transitions_checks_and_review_with_legacy_generators(self):
        observed = []
        async def actor(model, messages, timeout):
            return {'files':[{'path':'main.py','content':'print(1)'}], 'checks':[], 'finish':True, 'summary':'PRIVATE'}, {}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory)/'project')
            job = DeveloperJob(workspace, {'runtime':'python','role':'backend','request':'Create a program'},
                               'fixture', generator=actor, reviewer=approving_reviewer)
            job.progress_observer = lambda value: observed.append(dict(value))
            with patch.object(job, 'check', AsyncMock(return_value={'ok':True, 'stdout':'Ran 1 test in 0.001s\n\nOK'})):
                result = await job.run()
            self.assertTrue(result['ok'], result.get('reason'))
            phases = [row['phase'] for row in observed]
            self.assertIn('generation', phases); self.assertIn('check', phases)
            self.assertIn('review', phases); self.assertIn('export', phases)
            final = job.progress_snapshot()
            self.assertGreater(final['checks_completed'], 0)
            self.assertEqual(final['checks_completed'], final['checks_passed'])
            self.assertEqual(final['checks_started'], final['checks_completed'])
            self.assertNotIn('PRIVATE', json.dumps(observed))


if __name__ == '__main__':
    unittest.main()
