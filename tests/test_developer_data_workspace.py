"""Real host SQLite/sandbox integration, synthetic fixtures only.

No inference, native UI, bundled app, listeners, dependencies or shared data.
These gates qualify the host stage/promotion boundary, not B03 model efficacy.
"""

import asyncio
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_workspace import Workspace, WorkspaceError
from developer_data import DataError, RUNNER_SOURCE
import developer_data as data_module


MIGRATION_SQL = '''CREATE TABLE contacts_new(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
email TEXT NOT NULL,canonical_email TEXT NOT NULL);
INSERT INTO contacts_new SELECT id,name,email,lower(trim(email)) FROM contacts;
DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
CREATE UNIQUE INDEX contacts_canonical_email ON contacts(canonical_email);
'''
ROWS = [(1, ' Ada ', 'ADA@example.invalid'),
        (3, 'Zoë', ' zoe@example.invalid '), (9, 'Zero', 'zero@example.invalid')]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(platform.system() == 'Darwin' and Path('/usr/bin/sandbox-exec').exists(),
                     'real macOS sandbox required')
class DataWorkspaceSandbox(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='earendel-data-sandbox-')
        self.base = Path(self.temporary.name).resolve()
        self.ws = Workspace(self.base / 'project')
        self.original = self.base / 'closed-selected.sqlite'
        db = sqlite3.connect(self.original)
        db.execute('PRAGMA user_version=1')
        db.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)')
        db.executemany('INSERT INTO contacts VALUES(?,?,?)', ROWS)
        db.commit()
        db.close()
        self.original_sha = sha(self.original)
        self.info = self.ws.import_copied_data(self.original, closed_confirmed=True)
        self.ws.write_file('migration.sql', MIGRATION_SQL)
        self.stages = []
        self.direct_stages = []

    async def asyncTearDown(self):
        try:
            for stage in self.stages:
                try:
                    self.ws.discard_migration(stage)
                except WorkspaceError as error:
                    self.assertEqual(str(error), 'invalid_migration_stage')
            for migration in self.direct_stages:
                try:
                    self.ws.data_store().discard(migration)
                except DataError as error:
                    self.assertEqual(str(error), 'invalid_stage')
            self.assertEqual(sha(self.original), self.original_sha)
            self.assertCleanAdmission()
        finally:
            self.temporary.cleanup()

    def assertCleanAdmission(self):
        self.assertFalse(self.ws._running)
        self.assertFalse(self.ws._api_sessions)
        self.assertFalse(self.ws._loopback_leases)
        self.assertIsNone(self.ws._lease_cancel)
        self.assertIsNone(self.ws._lease_loop)
        self.assertEqual(list((self.ws.root / '.earendel').glob('policy-*')), [])

    def current(self):
        return self.ws.data_store().inspect(self.info['data_id'])

    def active_path(self):
        area = self.ws.data_store().root / self.info['data_id']
        receipt = json.loads((area / 'receipt.json').read_text())
        return area / receipt['current']['file']

    async def stage(self, **kwargs):
        result = await self.ws.stage_migration(self.info['data_id'], 1, **kwargs)
        if result['ok']:
            self.stages.append(result)
        self.assertCleanAdmission()
        return result

    def assertRealV2(self, path):
        db = sqlite3.connect(Path(path).as_uri() + '?mode=ro&immutable=1', uri=True)
        try:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone(), (2,))
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(db.execute('SELECT id,name,email FROM contacts ORDER BY id').fetchall(), ROWS)
            self.assertEqual(db.execute('SELECT canonical_email FROM contacts ORDER BY id').fetchall(),
                             [('ada@example.invalid',), ('zoe@example.invalid',), ('zero@example.invalid',)])
            columns = db.execute('PRAGMA table_info(contacts)').fetchall()
            self.assertEqual([row[1] for row in columns], ['id', 'name', 'email', 'canonical_email'])
            self.assertEqual(columns[3][3], 1)
            indexes = db.execute('PRAGMA index_list(contacts)').fetchall()
            self.assertTrue(any(row[1] == 'contacts_canonical_email' and row[2] == 1 for row in indexes))
        finally:
            db.close()

    async def test_real_sandbox_v1_to_v2_retains_rows_original_previous_and_host_rollback(self):
        original_copy = self.active_path()
        result = await self.stage()
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['execution']['exit_code'], 0)
        self.assertFalse(result['execution']['cancelled'])
        self.assertFalse(result['execution']['timed_out'])
        self.assertRealV2(result['migration'].database)
        self.assertEqual(self.current(), self.info)
        receipt = self.ws.promote_migration(result)
        self.assertRealV2(self.active_path())
        self.assertEqual(receipt['current']['user_version'], 2)
        self.assertEqual(receipt['previous'], self.info['current'])
        self.assertEqual(sha(original_copy), self.original_sha)
        restored = self.ws.rollback_copied_data(self.info['data_id'])
        self.assertEqual(restored['current'], self.info['current'])
        self.assertEqual(restored['previous'], receipt['current'])
        self.assertEqual(sha(self.active_path()), self.original_sha)

    async def test_repeated_stage_checks_leave_version_one_then_single_final_promotion_replays(self):
        first = await self.stage()
        self.assertTrue(first['ok'], first)
        self.assertEqual(self.current()['generation'], 1)
        first_db = first['migration'].database
        self.ws.discard_migration(first)
        self.assertTrue(first_db.exists())  # failure/check evidence intentionally retained
        second = await self.stage()
        self.assertTrue(second['ok'], second)
        self.assertNotEqual(first['migration'].database, second['migration'].database)
        self.assertEqual(first['proof'], second['proof'])
        self.assertEqual(self.current()['current']['user_version'], 1)
        promoted = self.ws.promote_migration(second)
        self.assertEqual(self.ws.promote_migration(second), promoted)
        self.assertEqual(self.current()['generation'], 2)
        self.assertEqual(self.current()['current']['user_version'], 2)

    async def test_real_sql_failure_rolls_back_physical_candidate_and_first_retry_succeeds(self):
        self.ws.write_file('migration.sql', MIGRATION_SQL + 'INSERT INTO missing_table VALUES(1);')
        before = set((self.ws.root / '.earendel-tmp').rglob('candidate.sqlite'))
        result = await self.stage()
        self.assertFalse(result['ok'], result)
        self.assertEqual(result['exit_code'], 1)
        report = json.loads(result['stdout'])
        self.assertEqual(report, {'ok': False, 'reason': 'migration_failed',
            'sqlite_error': {'category': 'sqlite_error', 'code': sqlite3.SQLITE_ERROR,
                             'name': 'SQLITE_ERROR'}})
        candidates = set((self.ws.root / '.earendel-tmp').rglob('candidate.sqlite')) - before
        self.assertEqual(len(candidates), 1)
        self.assertEqual(sha(candidates.pop()), self.original_sha)
        self.assertEqual(self.current(), self.info)
        self.ws.write_file('migration.sql', MIGRATION_SQL)
        retry = await self.stage()
        self.assertTrue(retry['ok'], retry)
        self.assertEqual(self.ws.promote_migration(retry)['current']['user_version'], 2)

    async def test_real_sandbox_returns_safe_syntax_diagnosis_then_accepts_comment_tail_retry(self):
        self.ws.write_file('migration.sql',
            'ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL DEFAULT lower(trim(email));')
        before = set((self.ws.root / '.earendel-tmp').rglob('candidate.sqlite'))
        failed = await self.stage()
        self.assertFalse(failed['ok'], failed)
        self.assertEqual(failed['exit_code'], 1)
        report = json.loads(failed['stdout'])
        self.assertEqual(report, {'ok': False, 'reason': 'migration_failed',
            'sqlite_error': {'category': 'syntax_error', 'code': sqlite3.SQLITE_ERROR,
                             'name': 'SQLITE_ERROR'}})
        self.assertNotIn(str(self.base), failed['stdout'])
        self.assertNotIn('canonical_email', failed['stdout'])
        candidates = set((self.ws.root / '.earendel-tmp').rglob('candidate.sqlite')) - before
        self.assertEqual(len(candidates), 1)
        self.assertEqual(sha(candidates.pop()), self.original_sha)
        self.assertEqual(self.current(), self.info)
        self.ws.write_file('migration.sql', MIGRATION_SQL + '\n-- End of migration\n/* Complete */\n')
        retry = await self.stage()
        self.assertTrue(retry['ok'], retry)
        self.assertEqual(self.ws.promote_migration(retry)['current']['user_version'], 2)

    async def test_pre_cancel_creates_no_stage_and_first_retry_promotes(self):
        event = asyncio.Event()
        event.set()
        before = set((self.ws.root / '.earendel-tmp').rglob('candidate.sqlite'))
        cancelled = await self.stage(cancel_event=event)
        self.assertFalse(cancelled['ok'])
        self.assertTrue(cancelled['cancelled'])
        self.assertEqual(set((self.ws.root / '.earendel-tmp').rglob('candidate.sqlite')), before)
        self.assertEqual(self.current(), self.info)
        event.clear()
        retry = await self.stage(cancel_event=event)
        self.assertTrue(retry['ok'], retry)
        self.assertEqual(self.ws.promote_migration(retry)['current']['user_version'], 2)

    async def test_source_sql_change_after_check_refuses_promotion_and_first_restaged_retry_succeeds(self):
        result = await self.stage()
        self.assertTrue(result['ok'], result)
        self.ws.write_file('migration.sql', MIGRATION_SQL + 'SELECT 1;')
        with self.assertRaisesRegex(WorkspaceError, '^sources_changed$'):
            self.ws.promote_migration(result)
        self.assertEqual(self.current(), self.info)
        self.ws.discard_migration(result)
        retry = await self.stage()
        self.assertTrue(retry['ok'], retry)
        self.assertEqual(self.ws.promote_migration(retry)['current']['user_version'], 2)

    async def test_generated_python_cannot_read_canonical_database_or_receipt(self):
        stage = await self.stage()
        self.assertTrue(stage['ok'], stage)
        self.ws.discard_migration(stage)
        self.assertTrue(stage['migration'].database.exists())
        paths = [str(self.active_path()), str(self.active_path().parent / 'receipt.json'),
                 str(stage['migration'].database), str(stage['migration'].sql)]
        body = ('import errno,unittest\nclass CanonicalDataDenied(unittest.TestCase):\n'
                ' def test_host_records_denied(self):\n'
                '  for path in ' + repr(paths) + ':\n'
                '   with self.subTest(path=path):\n'
                '    with self.assertRaises(OSError) as caught:\n'
                '     with open(path,"rb") as stream: stream.read()\n'
                '    self.assertIn(caught.exception.errno,(errno.EPERM,errno.EACCES))\n')
        self.ws.write_file('tests/test_canonical.py', body)
        checked = await self.ws.run('python_test')
        self.assertTrue(checked['ok'], checked)
        self.assertIn('Ran 1 test', checked['stderr'])
        self.assertEqual(self.current(), self.info)
        self.assertCleanAdmission()

    async def test_actual_migration_policy_denies_frozen_sql_write_and_canonical_read(self):
        private = self.ws.root / '.earendel-tmp' / ('policy-canary-' + uuid.uuid4().hex)
        private.mkdir(mode=0o700)
        migration = self.ws.data_store().prepare_migration(self.info['data_id'], MIGRATION_SQL,
                                                          private, expected_version=1)
        self.direct_stages.append(migration)
        frozen_sql_sha = sha(migration.sql)
        code = '''import errno,json,sys
result={}
for label,path,mode in [('frozen_sql_write',sys.argv[1],'wb'),('canonical_read',sys.argv[2],'rb')]:
 try:
  with open(path,mode) as stream:
   stream.write(b'changed') if mode=='wb' else stream.read()
 except OSError as error: result[label]=error.errno in (errno.EPERM,errno.EACCES)
 else: result[label]=False
print(json.dumps(result,sort_keys=True))
sys.exit(0 if all(result.values()) else 1)
'''
        result = await self.ws._execute([self.ws._tools['python'], '-I', '-B', '-c', code,
            str(migration.sql), str(self.active_path())], self.ws._migration_policy(migration),
            migration.directory, 10)
        self.assertTrue(result['ok'], result)
        self.assertEqual(json.loads(result['stdout']), {'frozen_sql_write': True, 'canonical_read': True})
        self.assertEqual(sha(migration.sql), frozen_sql_sha)
        self.assertEqual(self.current(), self.info)
        self.assertCleanAdmission()

    async def test_data_binary_and_receipts_never_appear_in_actual_source_exports(self):
        result = await self.stage()
        self.assertTrue(result['ok'], result)
        self.ws.promote_migration(result)
        self.assertEqual([row['path'] for row in self.ws.list_files()], ['migration.sql'])
        for exported in (self.ws.export_zip(), self.ws.export_source_zip('migration_failed')['payload']):
            with zipfile.ZipFile(io.BytesIO(exported)) as archive:
                self.assertFalse(any(name.endswith('.sqlite') or '.earendel' in name for name in archive.namelist()))
                self.assertFalse(any(self.original_sha.encode() in archive.read(name) for name in archive.namelist()))
        self.assertTrue(self.active_path().exists())

    async def test_cancel_before_final_promotion_keeps_current_and_first_retry_commits(self):
        result = await self.stage()
        self.assertTrue(result['ok'], result)
        event = asyncio.Event()
        event.set()
        with self.assertRaisesRegex(DataError, '^cancelled$'):
            self.ws.promote_migration(result, cancel_event=event)
        self.assertEqual(self.current(), self.info)
        event.clear()
        self.assertEqual(self.ws.promote_migration(result, cancel_event=event)['current']['user_version'], 2)

    async def test_stop_during_real_runner_reaps_owned_process_group_and_first_retry_succeeds(self):
        self.ws.write_file('migration.sql', '''UPDATE contacts SET name='changed';
WITH RECURSIVE count(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM count WHERE x<100000000)
SELECT sum(x) FROM count;''')
        event = asyncio.Event()
        pids = []
        real_execute = self.ws._execute
        timer = None
        async def observed_execute(argv, policy, private, timeout, cancel_event=None, **kwargs):
            nonlocal timer
            if len(argv) > 4 and argv[4] == RUNNER_SOURCE:
                old_callback = kwargs.get('_on_spawn')
                def spawned(process):
                    nonlocal timer
                    pids.append(process.pid)
                    if old_callback is not None:
                        old_callback(process)
                    timer = asyncio.get_running_loop().call_later(.05, event.set)
                kwargs['_on_spawn'] = spawned
            return await real_execute(argv, policy, private, timeout, cancel_event, **kwargs)
        self.ws._execute = observed_execute  # Instrument actual spawn; no mocked process/policy.
        try:
            stopped = await self.stage(cancel_event=event)
        finally:
            self.ws._execute = real_execute
            if timer is not None:
                timer.cancel()
        self.assertFalse(stopped['ok'], stopped)
        self.assertTrue(stopped['cancelled'], stopped)
        self.assertEqual(len(pids), 1)
        for pid in pids:
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            with self.assertRaises(ProcessLookupError):
                os.killpg(pid, 0)
        self.assertEqual(self.current(), self.info)
        self.ws.write_file('migration.sql', MIGRATION_SQL)
        event.clear()
        retry = await self.stage(cancel_event=event)
        self.assertTrue(retry['ok'], retry)
        self.assertEqual(self.ws.promote_migration(retry)['current']['user_version'], 2)

    async def test_host_stage_wrapper_identity_and_frozen_execution_are_authoritative(self):
        result = await self.stage()
        self.assertTrue(result['ok'], result)
        with self.assertRaisesRegex(WorkspaceError, '^invalid_migration_stage$'):
            self.ws.promote_migration(dict(result))
        self.assertEqual(self.current(), self.info)
        # A returned reporting dictionary is not the host-owned execution proof.
        result['execution']['ok'] = False
        result['execution']['stdout'] = '{"forged":true}'
        result['proof'] = {'forged': 'untrusted reporting value'}
        committed = self.ws.promote_migration(result)
        self.assertEqual(committed['current']['user_version'], 2)
        self.assertRealV2(self.active_path())

    async def test_host_recovers_after_receipt_replace_without_reexecuting_or_advancing_twice(self):
        result = await self.stage()
        self.assertTrue(result['ok'], result)
        real_publish = data_module._publish
        def publication_error_after_replace(path, receipt, **kwargs):
            real_publish(path, receipt, **kwargs)
            raise DataError('receipt_publication_failed')
        with patch.object(data_module, '_publish', side_effect=publication_error_after_replace):
            with self.assertRaisesRegex(DataError, '^receipt_publication_failed$'):
                self.ws.promote_migration(result)
        observed = self.current()
        self.assertEqual(observed['current']['user_version'], 2)
        self.assertEqual(observed['previous'], self.info['current'])
        recovered = self.ws.recover_migration_promotion(result)
        self.assertEqual(recovered, observed)
        self.assertEqual(self.ws.promote_migration(result), recovered)
        self.assertEqual(self.current()['generation'], 2)

    async def test_copied_wrapper_cannot_discard_owned_stage_or_strand_its_lock(self):
        result = await self.stage()
        self.assertTrue(result['ok'], result)
        with self.assertRaisesRegex(WorkspaceError, '^invalid_migration_stage$'):
            self.ws.discard_migration(dict(result))
        self.assertEqual(self.current(), self.info)
        self.assertEqual(self.ws.promote_migration(result)['current']['user_version'], 2)
        self.ws.discard_migration(result)

    async def test_total_stage_deadline_fails_closed_and_first_retry_succeeds(self):
        started = time.monotonic()
        timed_out = await self.stage(timeout=.001)
        self.assertLess(time.monotonic() - started, 2)
        self.assertFalse(timed_out['ok'], timed_out)
        self.assertTrue(timed_out['timed_out'], timed_out)
        self.assertEqual(self.current(), self.info)
        retry = await self.stage()
        self.assertTrue(retry['ok'], retry)
        self.assertEqual(self.ws.promote_migration(retry)['current']['user_version'], 2)

    async def test_host_import_closed_precondition_and_busy_wrappers_during_real_sql_runner(self):
        before = set(self.ws.data_store().root.glob('*/receipt.json'))
        with self.assertRaisesRegex(DataError, '^closed_source_required$'):
            self.ws.import_copied_data(self.original)
        self.assertEqual(set(self.ws.data_store().root.glob('*/receipt.json')), before)
        self.ws.write_file('migration.sql', '''UPDATE contacts SET name='changed';
WITH RECURSIVE count(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM count WHERE x<100000000)
SELECT sum(x) FROM count;''')
        cancel = asyncio.Event()
        spawned = asyncio.Event()
        real_execute = self.ws._execute
        async def observed_execute(argv, policy, private, timeout, cancel_event=None, **kwargs):
            if len(argv) > 4 and argv[4] == RUNNER_SOURCE:
                old_callback = kwargs.get('_on_spawn')
                def running(process):
                    if old_callback is not None:
                        old_callback(process)
                    spawned.set()
                kwargs['_on_spawn'] = running
            return await real_execute(argv, policy, private, timeout, cancel_event, **kwargs)
        self.ws._execute = observed_execute
        task = asyncio.create_task(self.ws.stage_migration(self.info['data_id'], 1, cancel_event=cancel))
        try:
            await asyncio.wait_for(spawned.wait(), 5)
            self.assertTrue(self.ws._running)
            with self.assertRaisesRegex(WorkspaceError, '^workspace_busy$'):
                self.ws.import_copied_data(self.original, closed_confirmed=True)
            with self.assertRaisesRegex(WorkspaceError, '^workspace_busy$'):
                self.ws.rollback_copied_data(self.info['data_id'])
        finally:
            cancel.set()
            stopped = await task
            self.ws._execute = real_execute
        self.assertTrue(stopped['cancelled'], stopped)
        self.assertFalse(stopped['ok'])
        self.assertEqual(self.current(), self.info)
        self.assertCleanAdmission()


if __name__ == '__main__':
    unittest.main()
