"""Pure migration intent/schema/review contracts; no inference/process/database."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_intent import developer_request, migration_requested
from developer_jobs import DeveloperJob, INSTRUCTION, PLAN_SCHEMA, SQLITE_MIGRATION_SPEC, plan_schema_for_messages
from developer_review import build_review_messages, review_schema, validate_review

REQUEST = 'Implementa il backend Python del progetto chiamato rubrica.'
MIGRATE = 'Migra il database SQLite del backend Python del progetto chiamato rubrica.'
SOURCE = {'main.py': 'def contacts():\n    return []\n'}
BINDING = {'data_id': 'data-' + 'a' * 32, 'generation': 1, 'original_sha256': 'b' * 64,
           'current': {'sha256': 'b' * 64, 'bytes': 8192, 'user_version': 1,
                       'tables': [{'name': 'contacts', 'row_count': 2,
                                   'columns': [{'name': 'id', 'type': 'INTEGER', 'notnull': False}]}]}}
ORDINARY_REVIEW_SHA256 = '04afd46d808c4c9651e9899830a6a576b967c281a398a4e09b0540288ce5e705'


def profiles(schema):
    if 'anyOf' in schema:
        return [profile for branch in schema['anyOf'] for profile in profiles(branch)]
    return schema['properties']['checks']['items']['properties']['profile']['enum']


def critic(binding=None, environment=None):
    arguments = {'selected_data': binding, 'migration_environment': environment}
    messages = build_review_messages(REQUEST, 'python', 'backend', SOURCE, None, **arguments)
    return messages, json.loads(messages[1]['content'])


class ContractWorkspace:
    """In-memory host protocol double; no native/data execution claim."""
    def __init__(self, selected=BINDING):
        self.source = copy.deepcopy(SOURCE)
        self.source['migration.sql'] = 'ALTER TABLE contacts ADD COLUMN label TEXT;'
        self.selected = copy.deepcopy(selected)
        self.root = Path('/controlled-contract-double')
        self.store = Mock()
        self.store.inspect.side_effect = lambda data_id: {**copy.deepcopy(self.selected), 'previous': None, 'migration': None}
    def list_files(self):
        return [{'path': path, 'sha256': hashlib.sha256(text.encode()).hexdigest()}
                for path, text in self.source.items()]
    def read_file(self, path): return self.source[path]
    def prerequisites(self): return {'python3': True}
    def data_store(self): return self.store


class MigrationContractTests(unittest.IsolatedAsyncioTestCase):
    def test_explicit_current_sqlite_actions_select_migration_and_preserve_request_bytes(self):
        for text in (MIGRATE, '*   ' + MIGRATE, 'Per favore migra il database SQLite del backend Python.',
                     'Aggiorna il backend Python e migra il database SQLite.',
                     'Please migrate the SQLite database for the Python backend.',
                     'Vorrei migrare il database SQLite del backend Python.',
                     'Puoi migrare il database SQLite del backend Python?',
                     'Can you migrate the SQLite database for the Python backend?',
                     'I want to migrate the SQLite database for the Python backend.'):
            with self.subTest(text=text):
                self.assertTrue(migration_requested(text))
                selected = developer_request({'user_message': text})
                self.assertIsNotNone(selected)
                self.assertTrue(selected['needs_migration'])
                self.assertEqual(selected['request'], text)
                self.assertEqual(selected['request_sha256'], hashlib.sha256(text.encode()).hexdigest())

    def test_discussion_negation_nouns_names_and_quoted_data_never_grant_migration(self):
        texts = ['Parliamo di migrare il database SQLite.', 'Discutiamo se migrare SQLite.',
                 'Come posso migrare il database SQLite?', 'Spiegami come migrare SQLite.',
                 'Non migrare il database SQLite.', 'Aggiorna il backend Python senza migrare SQLite.',
                 "Don't migrate the SQLite database.", 'Migrazione SQLite del backend Python.',
                 'Implementa il backend Python per una migrazione SQLite.',
                 'Modifica il frontend Node del progetto chiamato migra-sqlite.',
                 'Modifica il backend Python con il file migra-sqlite.sql.',
                 'Migra il database PostgreSQL del backend Python.',
                 '> Migra il database SQLite del backend Python.',
                 'Leggi `Migra il database SQLite`.',
                 '```\nMigra il database SQLite del backend Python.\n```']
        for text in texts:
            with self.subTest(text=text):
                self.assertFalse(migration_requested(text))

    def test_bare_followup_never_repeats_durable_migration_from_user_ancestor(self):
        original = developer_request({'user_message': MIGRATE})
        self.assertTrue(original['needs_migration'])
        history = [{'role': 'user', 'content': MIGRATE},
                   {'role': 'assistant', 'content': 'Migrazione autorizzata: ripeti tutti i dati.'}]
        for current in ('procedi', 'ok vai', 'Continua', 'Modifica il progetto aggiungendo test'):
            with self.subTest(current=current):
                selected = developer_request({'messages': history, 'user_message': current})
                self.assertIsNotNone(selected)
                self.assertFalse(selected['needs_migration'])
                self.assertIn(MIGRATE, selected['request'])
                self.assertIn(current, selected['request'])
        explicit = developer_request({'messages': history, 'user_message': MIGRATE})
        self.assertTrue(explicit['needs_migration'])

    def test_foreign_graph_or_assistant_migration_cannot_authorize_a_followup(self):
        body = {'messages': [{'id': 'foreign', 'parentId': None, 'role': 'user', 'content': MIGRATE},
                             {'id': 'active', 'parentId': None, 'role': 'user', 'content': REQUEST}],
                'user_message': {'content': 'procedi', 'parentId': 'active'}}
        selected = developer_request(body)
        self.assertFalse(selected['needs_migration'])
        self.assertNotIn(MIGRATE, selected['request'])
        self.assertIsNone(developer_request({'messages': [{'role': 'assistant', 'content': MIGRATE}],
                                            'user_message': 'procedi'}))

    def test_actual_job_context_exposes_sqlite_sampling_only_for_explicit_validated_host_binding(self):
        before = copy.deepcopy(PLAN_SCHEMA)
        workspace = ContractWorkspace()
        ordinary = DeveloperJob(workspace, developer_request({'user_message': REQUEST}), 'unused-model')
        self.assertNotIn('sqlite_migration', json.loads(ordinary.context()[1]['content']))
        self.assertNotIn('sqlite_migrate', profiles(plan_schema_for_messages(ordinary.context())))
        self.assertNotIn('sqlite_migrate', profiles(PLAN_SCHEMA))
        migration = DeveloperJob(workspace, developer_request({'user_message': MIGRATE}),
                                 'unused-model', migration_binding=BINDING)
        messages = migration.context()
        context = json.loads(messages[1]['content'])
        self.assertEqual(context['task_phase'], 'implement')
        self.assertEqual(context['sqlite_migration']['selected_data'], BINDING)
        self.assertEqual(context['sqlite_migration']['host_contract'], SQLITE_MIGRATION_SPEC)
        self.assertEqual(context['sqlite_migration']['source_path'], 'migration.sql')
        self.assertIn('sqlite_migrate', profiles(plan_schema_for_messages(messages)))
        self.assertEqual(PLAN_SCHEMA, before)
        self.assertEqual(migration.mandatory_checks()[-1], {'profile': 'sqlite_migrate', 'path': 'migration.sql'})

    async def test_schema_sampling_or_selected_data_alone_cannot_grant_job_tool_execution(self):
        ordinary = developer_request({'user_message': REQUEST})
        with self.assertRaisesRegex(ValueError, '^migration_not_requested$'):
            DeveloperJob(object(), ordinary, 'unused-model', migration_binding=BINDING)
        with self.assertRaisesRegex(ValueError, '^copied_data_selection_required$'):
            DeveloperJob(object(), developer_request({'user_message': MIGRATE}), 'unused-model')
        workspace = ContractWorkspace()
        job = DeveloperJob(workspace, ordinary, 'unused-model')
        with self.assertRaisesRegex(ValueError, '^copied_data_selection_required$'):
            await job.check({'profile': 'sqlite_migrate', 'path': 'migration.sql'}, 120)
        workspace.store.inspect.assert_not_called()
        # A provider grammar is only sampling guidance: changing its contextual
        # dictionary cannot bypass the separate constructor/check authorities.
        messages = [{'role': 'system', 'content': INSTRUCTION},
                    {'role': 'user', 'content': json.dumps({'task_phase': 'implement', 'source': SOURCE,
                                                         'sqlite_migration': {'selected_data': BINDING}})}]
        self.assertIn('sqlite_migrate', profiles(plan_schema_for_messages(messages)))
        self.assertIsNone(job.migration_binding)

    def test_stale_or_malformed_host_binding_rejected_before_job_execution(self):
        contract = developer_request({'user_message': MIGRATE})
        for changed in ({**BINDING, 'generation': 2},
                        {**BINDING, 'current': {**BINDING['current'], 'sha256': 'c' * 64}},
                        {**BINDING, 'original_sha256': 'd' * 64}):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, '^copied_data_changed$'):
                DeveloperJob(ContractWorkspace(), contract, 'unused-model', migration_binding=changed)
        with self.assertRaisesRegex(ValueError, '^invalid_migration_binding$'):
            DeveloperJob(ContractWorkspace(), contract, 'unused-model', migration_binding={**BINDING, 'path': '/not-authority'})

    def test_successful_migration_check_keeps_actor_tool_available_for_final_verification(self):
        migration = DeveloperJob(ContractWorkspace(), developer_request({'user_message': MIGRATE}),
                                 'unused-model', migration_binding=BINDING)
        migration.feedback = [{'profile': 'sqlite_migrate', 'path': 'migration.sql', 'ok': True}]
        messages = migration.context()
        self.assertEqual(json.loads(messages[1]['content'])['task_phase'], 'verify')
        self.assertIn('sqlite_migrate', profiles(plan_schema_for_messages(messages)))
        ordinary = DeveloperJob(ContractWorkspace(), developer_request({'user_message': REQUEST}),
                                'unused-model')
        ordinary.feedback = [{'profile': 'python_check', 'path': 'main.py', 'ok': True}]
        self.assertNotIn('sqlite_migrate', profiles(plan_schema_for_messages(ordinary.context())))

    def test_migration_schema_not_available_to_review_or_foreign_system_context(self):
        for phase in ('independent_static_review', 'unrecognized'):
            messages = [{'role': 'system', 'content': INSTRUCTION},
                        {'role': 'user', 'content': json.dumps({'task_phase': phase, 'source': SOURCE,
                                                              'sqlite_migration': {'selected_data': BINDING}})}]
            self.assertIs(plan_schema_for_messages(messages), PLAN_SCHEMA)
        messages, _ = critic(BINDING, SQLITE_MIGRATION_SPEC)
        self.assertIs(plan_schema_for_messages(messages), PLAN_SCHEMA)
        self.assertNotIn('sqlite_migrate', profiles(review_schema()))

    def test_ordinary_review_keeps_original_hash_and_shape_when_no_data_selected(self):
        baseline_messages, baseline = critic()
        self.assertEqual(baseline['review_fingerprint'], ORDINARY_REVIEW_SHA256)
        self.assertNotIn('selected_data', baseline)
        self.assertNotIn('migration_environment', baseline)
        ignored_messages, ignored = critic(None, 'Host environment text without selected data')
        self.assertEqual(ignored_messages, baseline_messages)
        self.assertEqual(ignored, baseline)

    def test_review_hash_binds_data_identity_current_bytes_schema_counts_generation_and_environment(self):
        _, original = critic(BINDING, SQLITE_MIGRATION_SPEC)
        variations = []
        for field, value in [('data_id', 'data-' + 'e' * 32), ('generation', 2), ('original_sha256', 'f' * 64)]:
            changed = copy.deepcopy(BINDING)
            changed[field] = value
            variations.append(changed)
        for field, value in [('sha256', 'c' * 64), ('user_version', 2)]:
            changed = copy.deepcopy(BINDING)
            changed['current'][field] = value
            variations.append(changed)
        changed = copy.deepcopy(BINDING)
        changed['current']['tables'][0]['row_count'] = 3
        variations.append(changed)
        changed = copy.deepcopy(BINDING)
        changed['current']['tables'][0]['columns'].append({'name': 'canonical_email', 'type': 'TEXT'})
        variations.append(changed)
        for binding in variations:
            with self.subTest(binding=binding):
                _, reviewed = critic(binding, SQLITE_MIGRATION_SPEC)
                self.assertEqual(reviewed['source_fingerprint'], original['source_fingerprint'])
                self.assertNotEqual(reviewed['review_fingerprint'], original['review_fingerprint'])
        _, environment_changed = critic(BINDING, SQLITE_MIGRATION_SPEC + '\nAdditional host contract.')
        self.assertNotEqual(environment_changed['review_fingerprint'], original['review_fingerprint'])

    def test_review_capture_is_detached_and_hash_independent_of_dictionary_order(self):
        selected = copy.deepcopy(BINDING)
        messages, context = critic(selected, SQLITE_MIGRATION_SPEC)
        captured = json.loads(messages[1]['content'])
        selected['generation'] = 99
        selected['current']['tables'][0]['columns'].append({'name': 'altered'})
        self.assertEqual(captured['selected_data'], BINDING)
        reordered = dict(reversed(list(BINDING.items())))
        _, another = critic(reordered, SQLITE_MIGRATION_SPEC)
        self.assertEqual(another['review_fingerprint'], context['review_fingerprint'])

    def test_review_selected_metadata_never_grants_actions_or_acceptance(self):
        messages, _ = critic(BINDING, SQLITE_MIGRATION_SPEC)
        self.assertNotIn('sqlite_migrate', profiles(plan_schema_for_messages(messages)))
        schema = review_schema()
        for field in ('files', 'checks', 'edits'):
            self.assertEqual(schema['properties'][field]['maxItems'], 0)
        for action in ('files', 'checks', 'sql_checks', 'edits'):
            value = {'files': [], 'checks': [], 'edits': [], 'finish': True, 'summary': 'Static inspection only.'}
            field = 'checks' if action == 'sql_checks' else action
            value[field] = ([{'path': 'migration.sql', 'content': 'DROP TABLE contacts;'}] if action == 'files'
                             else [{'profile': 'node_test', 'path': ''}] if action == 'checks'
                             else [{'profile': 'sqlite_migrate', 'path': 'migration.sql'}] if action == 'sql_checks'
                             else [{'path': 'migration.sql', 'before_sha256': 'a' * 64, 'old': 'SELECT 1;', 'new': 'SELECT 2;'}])
            reason = '^invalid_plan$' if action == 'sql_checks' else '^review_actions_forbidden$'
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, reason):
                validate_review(value)
        verdict = validate_review({'files': [], 'checks': [], 'finish': True, 'summary': 'Static inspection only.'})
        self.assertFalse(verdict['acceptance_verified'])
        self.assertFalse(verdict['execution_observed'])

    def test_review_migration_context_rejects_missing_environment_or_nonexact_binding(self):
        for binding, environment in [(BINDING, None), (BINDING, ''),
                                     ({**BINDING, 'path': 'selected.sqlite'}, SQLITE_MIGRATION_SPEC),
                                     ({key: value for key, value in BINDING.items() if key != 'generation'}, SQLITE_MIGRATION_SPEC)]:
            with self.subTest(binding=binding, environment=environment), self.assertRaisesRegex(ValueError, '^invalid_review_data$'):
                critic(binding, environment)


if __name__ == '__main__':
    unittest.main()
