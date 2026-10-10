"""Closed synthetic on-disk SQLite proof; no model/native/sandbox claims."""

import copy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import threading
import unittest
from unittest import mock

from scripts import developer_data as data


SQL = '''CREATE TABLE contacts_new(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
email TEXT NOT NULL,canonical_email TEXT NOT NULL);
INSERT INTO contacts_new SELECT id,name,email,lower(trim(email)) FROM contacts;
DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
CREATE UNIQUE INDEX contacts_canonical_email ON contacts(canonical_email);
'''
ROWS = [(1, ' Ada ', 'ADA@example.invalid'),
        (3, 'Zoë', ' zoe@example.invalid '), (9, 'Zero', 'zero@example.invalid')]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CopiedSQLiteTests(unittest.TestCase):
    def setUp(self):
        # resolve() keeps /tmp's macOS symlink outside the literal safe path.
        self.temporary = tempfile.TemporaryDirectory(prefix='earendel-host-data-')
        self.base = Path(self.temporary.name).resolve()
        self.project = self.base / 'project'
        self.project.mkdir(mode=0o700)
        self.private = self.base / 'private'
        self.private.mkdir(mode=0o700)
        self.original = self.base / 'selected.sqlite'
        connection = sqlite3.connect(self.original)
        connection.execute('PRAGMA user_version=1')
        connection.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)')
        connection.executemany('INSERT INTO contacts VALUES(?,?,?)', ROWS)
        connection.commit()
        connection.close()  # Positive fixture really closed, not sidecar inference.
        self.original_hash = digest(self.original)
        self.store = data.DataStore(self.project)
        self.stages = []

    def tearDown(self):
        for migration in self.stages:
            try:
                self.store.discard(migration)
            except data.DataError:
                pass
        self.assertEqual(digest(self.original), self.original_hash)
        self.temporary.cleanup()

    def imported(self):
        return self.store.import_selected(self.original, closed_confirmed=True)

    def stage(self, info=None, sql=SQL, **kwargs):
        info = info or self.imported()
        migration = self.store.prepare_migration(info['data_id'], sql, self.private,
            expected_version=info['current']['user_version'], **kwargs)
        self.stages.append(migration)
        return migration

    @staticmethod
    def execution(report):
        return {'ok': report['ok'], 'exit_code': 0 if report['ok'] else 1,
                'cancelled': False, 'timed_out': False,
                'stdout': json.dumps(report), 'stderr': ''}

    def result(self, migration, **kwargs):
        return self.execution(data.run_stage_for_test(migration, **kwargs))

    def active_file(self, info):
        area = self.store.root / info['data_id']
        receipt = json.loads((area / 'receipt.json').read_text())
        return area / receipt['current']['file']

    def assertReason(self, reason, function, *args, **kwargs):
        with self.assertRaises(data.DataError) as raised:
            function(*args, **kwargs)
        self.assertEqual(str(raised.exception), reason)

    def test_closed_native_authorization_is_precondition_and_metadata_has_no_rows_or_paths(self):
        self.assertReason('closed_source_required', self.store.import_selected, self.original)
        info = self.imported()
        self.assertEqual(info['current']['user_version'], 1)
        self.assertEqual(info['current']['tables'][0]['row_count'], 3)
        serialized = json.dumps(info)
        self.assertNotIn(str(self.original), serialized)
        self.assertNotIn('ADA@example', serialized)
        self.assertEqual(info['current']['sha256'], self.original_hash)
        self.assertEqual(os.stat(self.active_file(info)).st_mode & 0o777, 0o600)
        self.assertTrue(self.active_file(info).is_relative_to(self.project / '.earendel' / 'data'))

    def test_deliberate_failure_rolls_back_real_stage_first_retry_commits_and_host_rollback_restores(self):
        info = self.imported()
        old_path = self.active_file(info)
        old_hash = digest(old_path)
        failed = self.stage(info, SQL + 'INSERT INTO missing_table VALUES(1);')
        failure = self.result(failed)
        self.assertFalse(failure['ok'])
        self.assertEqual(digest(failed.database), old_hash)
        with sqlite3.connect(failed.database) as check:
            self.assertEqual(check.execute('PRAGMA user_version').fetchone()[0], 1)
            self.assertEqual(check.execute('SELECT * FROM contacts ORDER BY id').fetchall(), ROWS)
            self.assertEqual(len(check.execute('PRAGMA table_info(contacts)').fetchall()), 3)
        self.assertReason('migration_execution_failed', self.store.promote, failed, failure)
        self.store.discard(failed)
        retry = self.stage(info)
        execution = self.result(retry)
        self.assertTrue(execution['ok'])
        proof = self.store.verify_stage(retry, execution)
        self.assertEqual(proof['base_version'], 1)
        self.assertEqual(self.store.inspect(info['data_id']), info)  # verification doesn't promote
        committed = self.store.promote(retry, execution)
        self.assertEqual(committed['current']['user_version'], 2)
        self.assertEqual(committed['previous'], info['current'])
        self.assertEqual(digest(old_path), old_hash)
        with sqlite3.connect(self.active_file(committed)) as check:
            self.assertEqual(check.execute('SELECT id,name,email FROM contacts ORDER BY id').fetchall(), ROWS)
            self.assertEqual(check.execute('SELECT canonical_email FROM contacts ORDER BY id').fetchall(),
                [('ada@example.invalid',), ('zoe@example.invalid',), ('zero@example.invalid',)])
            self.assertEqual(check.execute('PRAGMA user_version').fetchone()[0], 2)
            self.assertEqual(len(check.execute('PRAGMA table_info(contacts)').fetchall()), 4)
            self.assertEqual(check.execute('PRAGMA table_info(contacts)').fetchall()[3][3], 1)
            # Old read projection is compatible; old writers are a declared v2 boundary.
            with self.assertRaises(sqlite3.IntegrityError):
                check.execute('INSERT INTO contacts(id,name,email) VALUES(10,\'Old\',\'old@example.invalid\')')
            with self.assertRaises(sqlite3.IntegrityError):
                check.execute("INSERT INTO contacts VALUES(11,'Duplicate','d@example.invalid','ada@example.invalid')")
        restored = self.store.rollback(info['data_id'])
        self.assertEqual(restored['current'], info['current'])
        self.assertEqual(restored['previous'], committed['current'])
        self.assertTrue(retry.database.exists())
        self.assertEqual(digest(self.original), self.original_hash)

    def test_check_replay_does_not_promote_and_final_promotion_is_idempotent(self):
        info = self.imported()
        migration = self.stage(info)
        execution = self.result(migration)
        self.assertEqual(self.store.verify_stage(migration, execution),
                         self.store.verify_stage(migration, execution))
        self.assertEqual(self.store.inspect(info['data_id'])['generation'], 1)
        committed = self.store.promote(migration, execution)
        self.assertEqual(self.store.promote(migration, execution), committed)
        self.assertEqual(self.store.inspect(info['data_id'])['generation'], 2)
        # A second runner execution on an already migrated stage fails binding.
        self.assertFalse(self.result(migration)['ok'])

    def test_model_sql_cannot_control_host_transaction_files_or_extension_and_triggers_are_explicitly_unsupported(self):
        for sql in ("ATTACH DATABASE 'elsewhere.sqlite' AS other;", 'DETACH DATABASE main;',
                    'PRAGMA user_version=88;', 'BEGIN;', 'COMMIT;', 'ROLLBACK;',
                    'SAVEPOINT evil;', 'RELEASE evil;', "SELECT load_extension('evil');",
                    'CREATE TEMP TABLE evil(value TEXT);',
                    'CREATE TRIGGER evil AFTER INSERT ON contacts BEGIN DELETE FROM contacts; END;',
                    'CREATE VIRTUAL TABLE evil USING fts5(content);',
                    "VACUUM INTO 'export.sqlite';"):
            with self.subTest(sql=sql):
                migration = self.stage(sql='UPDATE contacts SET name=\'changed\';\n' + sql)
                result = self.result(migration)
                self.assertFalse(result['ok'])
                self.assertEqual(digest(migration.database), self.original_hash)
                self.store.discard(migration)
        self.assertFalse((self.project / 'elsewhere.sqlite').exists())
        self.assertFalse((self.project / 'export.sqlite').exists())

    def private_diagnostic_fixture(self):
        marker = 'PRIVATE_ROW_QZX_984'
        connection = sqlite3.connect(self.original)
        try:
            connection.execute('UPDATE contacts SET name=?,email=? WHERE id=1',
                               (marker, marker + '@example.invalid'))
            connection.commit()
        finally:
            connection.close()
        self.original_hash = digest(self.original)
        return self.imported(), marker

    def assert_diagnostic_failure(self, info, marker, sql, category, code, name):
        migration = self.stage(info, sql)
        old_hash = digest(migration.database)
        report = data.run_stage_for_test(migration)
        self.assertEqual(report, {'ok': False, 'reason': 'migration_failed',
            'sqlite_error': {'category': category, 'code': code, 'name': name}})
        serialized = json.dumps(report, ensure_ascii=False)
        for private in (marker, str(self.original), str(migration.database),
                        str(migration.sql), sql):
            self.assertNotIn(private, serialized)
        self.assertEqual(digest(migration.database), old_hash)
        self.assertEqual(self.store.inspect(info['data_id']), info)
        self.store.discard(migration)
        return report

    def test_actual_illegal_default_expression_has_safe_syntax_diagnostic_and_rollback(self):
        info, marker = self.private_diagnostic_fixture()
        self.assert_diagnostic_failure(info, marker,
            'ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL DEFAULT lower(trim(email));',
            'syntax_error', sqlite3.SQLITE_ERROR, 'SQLITE_ERROR')

    def test_actual_required_column_without_default_has_distinct_safe_diagnostic(self):
        info, marker = self.private_diagnostic_fixture()
        self.assert_diagnostic_failure(info, marker,
            'ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL;',
            'required_column_without_default', sqlite3.SQLITE_ERROR, 'SQLITE_ERROR')

    def test_actual_unique_and_not_null_constraints_expose_only_engine_constants(self):
        info, marker = self.private_diagnostic_fixture()
        for sql, category, code, name in (
            ("CREATE UNIQUE INDEX contacts_email_unique ON contacts(email);"
             "UPDATE contacts SET email=(SELECT email FROM contacts WHERE id=1) WHERE id=3;",
             'constraint_unique', sqlite3.SQLITE_CONSTRAINT_UNIQUE, 'SQLITE_CONSTRAINT_UNIQUE'),
            ('UPDATE contacts SET name=NULL WHERE id=1;',
             'constraint_not_null', sqlite3.SQLITE_CONSTRAINT_NOTNULL, 'SQLITE_CONSTRAINT_NOTNULL')):
            with self.subTest(category=category):
                self.assert_diagnostic_failure(info, marker, sql, category, code, name)

    def test_actual_forbidden_operations_and_unknown_errors_do_not_echo_sql_tokens_or_paths(self):
        info, marker = self.private_diagnostic_fixture()
        private_token = 'PRIVATE_ERROR_IDENTIFIER_QZX_713'
        for sql, category, code, name in (
            ("ATTACH DATABASE '" + str(self.base / private_token) + "' AS private_db;",
             'forbidden_operation', sqlite3.SQLITE_AUTH, 'SQLITE_AUTH'),
            ('PRAGMA user_version=88;', 'forbidden_operation', sqlite3.SQLITE_AUTH, 'SQLITE_AUTH'),
            ("SELECT load_extension('" + str(self.base / private_token) + "');",
             'forbidden_operation', sqlite3.SQLITE_ERROR, 'SQLITE_ERROR'),
            ('SELECT ' + private_token + ' FROM contacts;',
             'sqlite_error', sqlite3.SQLITE_ERROR, 'SQLITE_ERROR')):
            with self.subTest(category=category, sql=sql):
                report = self.assert_diagnostic_failure(info, marker, sql, category, code, name)
                self.assertNotIn(private_token, json.dumps(report))
        self.assertFalse((self.base / private_token).exists())

    def test_arbitrary_error_text_and_forged_engine_attributes_are_not_serialized(self):
        namespace = {'__name__': 'earendel_diagnostic_test'}
        exec(compile(data.RUNNER_SOURCE, '<immutable-sql-runner>', 'exec'), namespace)
        diagnose = namespace['sqlite_diagnostic']
        marker = 'PRIVATE_ERROR_TEXT_QZX_619'
        message = str(self.original) + ' ' + marker
        error = sqlite3.OperationalError(message)
        self.assertEqual(diagnose(error), {'category': 'sqlite_error', 'code': None, 'name': None})
        error.sqlite_errorcode = sqlite3.SQLITE_ERROR
        error.sqlite_errorname = marker
        report = diagnose(error)
        self.assertEqual(report, {'category': 'sqlite_error', 'code': sqlite3.SQLITE_ERROR, 'name': None})
        self.assertNotIn(marker, json.dumps(report))
        self.assertNotIn(str(self.original), json.dumps(report))
        for invalid in (True, -1, 65536, marker):
            error.sqlite_errorcode = invalid
            error.sqlite_errorname = 'SQLITE_ERROR'
            self.assertEqual(diagnose(error), {'category': 'sqlite_error', 'code': None, 'name': None})

    def test_single_statement_parser_handles_string_semicolons_and_rejects_partial_or_over_limit(self):
        migration = self.stage(sql="UPDATE contacts SET name='a;b' WHERE id=1; -- comment ;\nSELECT 1;")
        self.assertTrue(self.result(migration)['ok'])
        self.store.discard(migration)
        for sql, reason in (('SELECT 1', 'incomplete_sql'), ('SELECT 1;' * 65, 'statement_limit')):
            stage = self.stage(sql=sql)
            report = data.run_stage_for_test(stage)
            self.assertEqual(report, {'ok': False, 'reason': reason})
            self.store.discard(stage)

    def test_trailing_sql_comments_preserve_complete_migration_and_reject_unfinished_statements(self):
        info = self.imported()
        for tail in ('-- migration complete; no extra command',
                     ' /* trailing ; block */ \n-- final line;\n',
                     '-- first line\n/* second block */ -- last line'):
            with self.subTest(tail=tail):
                migration = self.stage(info, SQL + tail)
                try:
                    execution = self.result(migration)
                    self.assertTrue(execution['ok'])
                    self.store.verify_stage(migration, execution)
                    with sqlite3.connect(migration.database) as check:
                        self.assertEqual(check.execute('SELECT id,name,email FROM contacts ORDER BY id').fetchall(), ROWS)
                        self.assertEqual(check.execute('PRAGMA user_version').fetchone()[0], 2)
                    self.assertEqual(self.store.inspect(info['data_id']), info)
                finally:
                    self.store.discard(migration)
        for tail in ('-- comment\nSELECT 1', '/* block */ SELECT 1', '/* unfinished'):
            with self.subTest(tail=tail):
                migration = self.stage(info, SQL + tail)
                self.assertEqual(data.run_stage_for_test(migration), {'ok': False, 'reason': 'incomplete_sql'})
                self.assertEqual(digest(migration.database), self.original_hash)
                self.store.discard(migration)

    def test_sql_and_db_size_limits(self):
        info = self.imported()
        self.assertReason('invalid_migration', self.store.prepare_migration,
            info['data_id'], ' ' * (data.MAX_SQL_BYTES + 1), self.private, expected_version=1)
        huge = self.base / 'huge.sqlite'
        with huge.open('wb') as stream:
            stream.truncate(data.MAX_DB_BYTES + 1)
        self.assertReason('file_limit', self.store.import_selected, huge, closed_confirmed=True)
        migration = self.stage(info, 'CREATE TABLE large(value BLOB); INSERT INTO large VALUES(zeroblob(8388608));')
        self.assertFalse(self.result(migration)['ok'])
        self.assertEqual(self.store.inspect(info['data_id']), info)
        self.assertLessEqual(migration.database.stat().st_size, data.MAX_DB_BYTES)

    def test_cancelled_stage_and_promotion_leave_current_and_allow_first_retry(self):
        info = self.imported()
        event = threading.Event()
        event.set()
        self.assertReason('cancelled', self.store.prepare_migration, info['data_id'], SQL,
                         self.private, expected_version=1, cancel_event=event)
        migration = self.stage(info)
        self.assertEqual(data.run_stage_for_test(migration, cancel_event=event),
                         {'ok': False, 'reason': 'cancelled'})
        event.clear()
        execution = self.result(migration)
        event.set()
        self.assertReason('cancelled', self.store.promote, migration, execution, cancel_event=event)
        self.assertEqual(self.store.inspect(info['data_id']), info)
        self.store.discard(migration)
        event.clear()
        retry = self.stage(info)
        self.assertEqual(self.store.promote(retry, self.result(retry))['current']['user_version'], 2)

    def test_runner_deadline_interrupts_sql_rolls_back_and_first_retry_succeeds(self):
        info = self.imported()
        migration = self.stage(info, '''UPDATE contacts SET name='changed';
WITH RECURSIVE count(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM count WHERE x<100000000)
SELECT sum(x) FROM count;''')
        report = data.run_stage_for_test(migration, seconds=.01)
        self.assertEqual(report, {'ok': False, 'reason': 'timeout'})
        self.assertEqual(digest(migration.database), self.original_hash)
        self.store.discard(migration)
        retry = self.stage(info)
        self.assertEqual(self.store.promote(retry, self.result(retry))['current']['user_version'], 2)

    def test_import_rejects_leaf_and_parent_symlinks_hardlinks_and_all_sidecars(self):
        linked = self.base / 'linked.sqlite'
        linked.symlink_to(self.original)
        self.assertReason('unsafe_file', self.store.import_selected, linked, closed_confirmed=True)
        alias = self.base / 'alias'
        alias.symlink_to(self.base, target_is_directory=True)
        self.assertReason('unsafe_path', self.store.import_selected, alias / 'selected.sqlite', closed_confirmed=True)
        hard = self.base / 'hard.sqlite'
        os.link(self.original, hard)
        self.assertReason('unsafe_file', self.store.import_selected, self.original, closed_confirmed=True)
        hard.unlink()
        for suffix in ('-wal', '-shm', '-journal'):
            sidecar = Path(str(self.original) + suffix)
            sidecar.write_bytes(b'')
            self.assertReason('sqlite_sidecar', self.store.import_selected, self.original, closed_confirmed=True)
            sidecar.unlink()

    def test_foreign_owner_invalid_db_and_existing_trigger_are_rejected(self):
        info = self.original.stat()
        with mock.patch.object(data.os, 'getuid', return_value=info.st_uid + 1):
            self.assertReason('unsafe_file', self.store.import_selected, self.original, closed_confirmed=True)
        invalid = self.base / 'invalid.sqlite'
        invalid.write_bytes(b'not sqlite')
        self.assertReason('invalid_sqlite', self.store.import_selected, invalid, closed_confirmed=True)
        trigger = self.base / 'trigger.sqlite'
        trigger.write_bytes(self.original.read_bytes())
        with sqlite3.connect(trigger) as db:
            db.execute('CREATE TRIGGER copy AFTER INSERT ON contacts BEGIN SELECT 1; END')
        self.assertReason('unsupported_schema', self.store.import_selected, trigger, closed_confirmed=True)

    def test_unstable_source_identity_is_rejected_before_publication(self):
        real_read = data._read
        calls = 0
        def changed(path, *args, **kwargs):
            nonlocal calls
            raw, identity = real_read(path, *args, **kwargs)
            if Path(path) == self.original:
                calls += 1
                if calls == 2:
                    identity = (*identity[:-1], identity[-1] + 1)
            return raw, identity
        with mock.patch.object(data, '_read', side_effect=changed):
            self.assertReason('file_changed', self.store.import_selected, self.original, closed_confirmed=True)
        self.assertEqual(list(self.store.root.glob('*/receipt.json')), [])

    def test_stage_sql_bytes_identity_report_and_host_version_binding(self):
        info = self.imported()
        self.assertReason('version_changed', self.store.prepare_migration,
            info['data_id'], SQL, self.private, expected_version=2)
        migration = self.stage(info)
        execution = self.result(migration)
        forged = copy.deepcopy(execution)
        forged['stdout'] = '{}'
        self.assertReason('invalid_runner_report', self.store.verify_stage, migration, forged)
        migration.sql.write_text(SQL + 'SELECT 42;', encoding='utf-8')
        self.assertReason('binding_changed', self.store.verify_stage, migration, execution)
        self.assertEqual(self.store.inspect(info['data_id']), info)

    def test_stage_database_replacement_same_bytes_and_hardlink_are_rejected(self):
        migration = self.stage()
        execution = self.result(migration)
        replacement = migration.directory / 'replacement.sqlite'
        replacement.write_bytes(migration.database.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(migration.database)
        self.assertReason('binding_changed', self.store.verify_stage, migration, execution)
        hard = migration.directory / 'hard.sqlite'
        os.link(migration.database, hard)
        self.assertReason('unsafe_file', self.store.verify_stage, migration, execution)

    def test_exclusive_data_admission_across_store_instances_and_release_for_retry(self):
        info = self.imported()
        migration = self.stage(info)
        other = data.DataStore(self.project)
        self.assertReason('data_busy', other.prepare_migration,
            info['data_id'], SQL, self.private, expected_version=1)
        self.assertReason('data_busy', other.rollback, info['data_id'])
        self.store.discard(migration)
        retry = self.stage(info)
        self.assertTrue(self.result(retry)['ok'])

    def test_publication_failure_preserves_current_previous_and_physical_stage_then_retry(self):
        info = self.imported()
        migration = self.stage(info)
        execution = self.result(migration)
        with mock.patch.object(data.os, 'replace', side_effect=OSError('synthetic fs failure')):
            self.assertReason('receipt_publication_failed', self.store.promote, migration, execution)
        self.assertEqual(self.store.inspect(info['data_id']), info)
        self.assertTrue(migration.database.exists())
        self.assertTrue(migration.sql.exists())
        self.assertGreaterEqual(len(list((self.store.root / info['data_id']).glob('version-*.sqlite'))), 2)
        committed = self.store.promote(migration, execution)
        self.assertEqual(committed['current']['user_version'], 2)
        self.assertEqual(committed['previous'], info['current'])

    def test_runner_argv_and_report_are_closed_and_do_not_import_or_echo_project_data(self):
        migration = self.stage()
        argv = migration.argv('/owned/python')
        self.assertEqual(argv[:4], ['/owned/python', '-I', '-B', '-c'])
        self.assertEqual(argv[4], data.RUNNER_SOURCE)
        self.assertNotIn('executescript', data.RUNNER_SOURCE)
        self.assertNotIn('subprocess', data.RUNNER_SOURCE)
        report = data.run_stage_for_test(migration)
        self.assertEqual(set(report), {'ok', 'input_sha256', 'sql_sha256', 'output_sha256', 'user_version'})
        self.assertNotIn('example.invalid', json.dumps(report))

    def test_stop_during_sql_execution_rolls_back_real_stage_and_next_request_succeeds(self):
        migration = self.stage(sql='''UPDATE contacts SET name='changed';
WITH RECURSIVE count(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM count WHERE x<100000000)
SELECT sum(x) FROM count;''')
        event = threading.Event()
        timer = threading.Timer(.02, event.set)
        timer.start()
        try:
            report = data.run_stage_for_test(migration, cancel_event=event)
        finally:
            timer.cancel()
            timer.join()
        self.assertEqual(report, {'ok': False, 'reason': 'cancelled'})
        self.assertEqual(digest(migration.database), self.original_hash)
        info = self.store.inspect(migration.data_id)
        self.store.discard(migration)
        retry = self.stage(info)
        self.assertEqual(self.store.promote(retry, self.result(retry))['current']['user_version'], 2)

    def test_publication_error_after_replace_is_observable_and_recovered_without_second_migration(self):
        info = self.imported()
        migration = self.stage(info)
        execution = self.result(migration)
        real_publish = data._publish
        def after_replace(path, receipt, **kwargs):
            real_publish(path, receipt, **kwargs)
            raise data.DataError('receipt_publication_failed')
        with mock.patch.object(data, '_publish', side_effect=after_replace):
            self.assertReason('receipt_publication_failed', self.store.promote, migration, execution)
        observed = self.store.inspect(info['data_id'])
        self.assertEqual(observed['current']['user_version'], 2)
        self.assertEqual(observed['previous'], info['current'])
        self.assertTrue(migration.database.exists())
        recovered = self.store.recover_promotion(migration)
        self.assertEqual(recovered, observed)
        self.assertEqual(self.store.promote(migration, execution), recovered)
        self.assertEqual(self.store.inspect(info['data_id'])['generation'], 2)

    def test_cancel_before_receipt_publication_preserves_copies_and_retry(self):
        info = self.imported()
        migration = self.stage(info)
        execution = self.result(migration)
        event = threading.Event()
        real_inspect = data._inspect_database
        def stop_after_new_copy(path):
            result = real_inspect(path)
            if Path(path).name.startswith('version-') and result[0]['user_version'] == 2:
                event.set()
            return result
        with mock.patch.object(data, '_inspect_database', side_effect=stop_after_new_copy):
            self.assertReason('cancelled', self.store.promote, migration, execution, cancel_event=event)
        self.assertEqual(self.store.inspect(info['data_id']), info)
        self.assertTrue(migration.database.exists())
        event.clear()
        self.assertEqual(self.store.promote(migration, execution)['current']['user_version'], 2)

    def test_safe_workspace_private_stage_is_supported_and_source_directory_is_denied(self):
        info = self.imported()
        source_area = self.project / 'src'
        source_area.mkdir(mode=0o700)
        self.assertReason('unsafe_stage', self.store.prepare_migration,
            info['data_id'], SQL, source_area, expected_version=1)
        internal = self.project / '.earendel-tmp'
        internal.mkdir(mode=0o700)
        stage = self.store.prepare_migration(info['data_id'], SQL, internal, expected_version=1)
        self.stages.append(stage)
        self.assertTrue(self.result(stage)['ok'])

    def test_invalid_unicode_and_stage_sidecar_are_closed_errors(self):
        info = self.imported()
        self.assertReason('invalid_migration', self.store.prepare_migration,
            info['data_id'], '\ud800;', self.private, expected_version=1)
        migration = self.stage(info)
        execution = self.result(migration)
        Path(str(migration.database) + '-journal').write_bytes(b'pending')
        self.assertReason('sqlite_sidecar', self.store.verify_stage, migration, execution)

    def test_discarded_capability_and_copied_capability_are_rejected(self):
        migration = self.stage()
        execution = self.result(migration)
        clone = copy.copy(migration)
        self.assertReason('invalid_stage', self.store.verify_stage, clone, execution)
        self.store.discard(migration)
        self.assertReason('invalid_stage', self.store.verify_stage, migration, execution)

    def test_runner_failure_cannot_be_promoted_even_with_physical_valid_candidate(self):
        migration = self.stage()
        execution = self.result(migration)
        for key in ('cancelled', 'timed_out'):
            failed = dict(execution, **{key: True})
            self.assertReason('migration_execution_failed', self.store.verify_stage, migration, failed)
        wrong = copy.deepcopy(execution)
        report = json.loads(wrong['stdout'])
        report['output_sha256'] = '0' * 64
        wrong['stdout'] = json.dumps(report)
        self.assertReason('binding_changed', self.store.verify_stage, migration, wrong)

    def test_rollback_publication_failure_keeps_current_then_successfully_restores_old_version(self):
        info = self.imported()
        migration = self.stage(info)
        committed = self.store.promote(migration, self.result(migration))
        with mock.patch.object(data.os, 'replace', side_effect=OSError('synthetic rollback failure')):
            self.assertReason('receipt_publication_failed', self.store.rollback, info['data_id'])
        self.assertEqual(self.store.inspect(info['data_id']), committed)
        restored = self.store.rollback(info['data_id'])
        self.assertEqual(restored['current'], info['current'])

    def test_stop_during_receipt_write_prevents_pointer_replace_then_retry_succeeds(self):
        info = self.imported()
        migration = self.stage(info)
        execution = self.result(migration)
        event = threading.Event()
        receipt_stopped = False
        real_fsync = data.os.fsync
        def stop_at_receipt_fsync(fd):
            nonlocal receipt_stopped
            result = real_fsync(fd)
            # _publish's temporary receipt contains JSON. Real physical DB
            # writes earlier in promotion remain unaffected by this stop.
            info = os.fstat(fd)
            if stat.S_ISREG(info.st_mode) and 0 < info.st_size < 4096:
                receipt_stopped = True
                event.set()
            return result
        with mock.patch.object(data.os, 'fsync', side_effect=stop_at_receipt_fsync):
            self.assertReason('cancelled', self.store.promote, migration, execution, cancel_event=event)
        self.assertTrue(receipt_stopped)
        self.assertEqual(self.store.inspect(info['data_id']), info)
        event.clear()
        self.assertEqual(self.store.promote(migration, execution)['current']['user_version'], 2)

    def test_actual_source_write_during_read_is_rejected(self):
        volatile = self.base / 'volatile.sqlite'
        volatile.write_bytes(self.original.read_bytes())
        real_read = data.os.read
        changed = False
        def mutate_after_read(fd, count):
            nonlocal changed
            result = real_read(fd, count)
            if not changed and result.startswith(b'SQLite format 3\x00'):
                changed = True
                with volatile.open('ab') as stream:
                    stream.write(b'changed')
            return result
        with mock.patch.object(data.os, 'read', side_effect=mutate_after_read):
            self.assertReason('file_changed', self.store.import_selected, volatile, closed_confirmed=True)
        self.assertTrue(changed)
        self.assertEqual(list(self.store.root.glob('*/receipt.json')), [])

    def test_receipt_arbitrary_fields_and_source_stage_locations_rejected(self):
        info = self.imported()
        self.assertReason('unsafe_stage', self.store.prepare_migration,
            info['data_id'], SQL, self.store.root, expected_version=1)
        receipt_path = self.store.root / info['data_id'] / 'receipt.json'
        receipt = json.loads(receipt_path.read_text())
        receipt['secret'] = 'unexpected'
        receipt_path.write_text(json.dumps(receipt))
        self.assertReason('invalid_receipt', self.store.inspect, info['data_id'])


if __name__ == '__main__':
    unittest.main()
