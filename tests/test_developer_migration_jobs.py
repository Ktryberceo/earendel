"""Real Node checks and SQLite staging through developer jobs; no inference/UI."""
import asyncio
import copy
import hashlib
import io
import json
from pathlib import Path
import platform
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_intent import developer_request
from developer_jobs import DeveloperJob
from developer_workspace import Workspace
from developer_data import DataError
import developer_data as data_module

SQL = '''ALTER TABLE contacts ADD COLUMN canonical_email TEXT;
UPDATE contacts SET canonical_email=lower(trim(email));
CREATE UNIQUE INDEX contacts_canonical_email ON contacts(canonical_email);
'''
NODE = 'export const normalizeEmail = value => value.trim().toLowerCase();\n'
TEST = '''import {test} from 'node:test';
import assert from 'node:assert/strict';
import {normalizeEmail} from './app.mjs';
test('normalization retains empty and canonical address behavior',()=>{
assert.equal(normalizeEmail('  ADA@EXAMPLE.INVALID  '),'ada@example.invalid');
assert.equal(normalizeEmail(''),'');
});
'''
REQUEST = 'Modifica il backend Node del progetto chiamato copied-db e migra la copia SQLite selezionata aggiungendo canonical_email e un indice univoco.'

@unittest.skipUnless(platform.system() == 'Darwin' and Path('/usr/bin/sandbox-exec').exists(), 'actual macOS sandbox required')
class MigrationJobs(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-migration-job-')
        self.base = Path(self.temp.name).resolve()
        self.workspace = Workspace(self.base / 'project')
        if not self.workspace.prerequisites()['tools']['node']:
            self.temp.cleanup()
            self.skipTest('actual Node required')
        self.original = self.base / 'closed.sqlite'
        with sqlite3.connect(self.original) as db:
            db.execute('PRAGMA user_version=1')
            db.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)')
            db.executemany('INSERT INTO contacts VALUES(?,?,?)', [(1,'Ada',' PRIVATEQZX@EXAMPLE.INVALID '),(9,'Zoë','zoe@example.invalid')])
        db.close()
        self.original_hash = hashlib.sha256(self.original.read_bytes()).hexdigest()
        self.receipt = self.workspace.import_copied_data(self.original, closed_confirmed=True)
        self.binding = {key: copy.deepcopy(self.receipt[key]) for key in ('data_id','generation','original_sha256','current')}
        self.contract = developer_request({'user_message': REQUEST})
        self.assertTrue(self.contract['needs_migration'])
        self.jobs = []

    async def asyncTearDown(self):
        try:
            for job in self.jobs:
                job.close_migration()
            self.assertEqual(hashlib.sha256(self.original.read_bytes()).hexdigest(), self.original_hash)
            self.assertFalse(self.workspace._running)
            self.assertFalse(self.workspace._api_sessions)
            self.assertEqual(self.workspace._migration_stages, {})
            self.assertEqual(list((self.workspace.root / '.earendel').glob('policy-*')), [])
        finally:
            self.temp.cleanup()

    def current(self):
        return self.workspace.data_store().inspect(self.receipt['data_id'])

    def plan(self, sql=SQL, *, finish=True, files=True):
        return {'files': ([{'path':'app.mjs','content':NODE}, {'path':'app.test.mjs','content':TEST}, {'path':'migration.sql','content':sql}] if files else []),
                'checks': [], 'finish': finish, 'summary': 'Fixture source plan, not a model efficacy claim.'}

    def job(self, plans, reviewer=None):
        generator = AsyncMock(side_effect=[(plan,{}) for plan in plans])
        reviewer = reviewer or AsyncMock(return_value=({'files':[],'checks':[],'finish':True,'summary':'Fixture independent static approval.'},{}))
        job = DeveloperJob(self.workspace, self.contract, 'fixture', generator=generator, reviewer=reviewer, migration_binding=self.binding)
        self.jobs.append(job)
        return job, generator, reviewer

    async def test_real_checks_stage_without_promotion_then_final_commit_once_and_rollback(self):
        job, generator, reviewer = self.job([self.plan()])
        result = await job.run()
        self.assertTrue(result['ok'], result)
        self.assertEqual(self.current(), self.receipt)
        self.assertTrue(job._migration_ready)
        checks = [row for row in result['history'] if row['phase']=='check']
        self.assertEqual(checks[-1]['profile'],'sqlite_migrate')
        self.assertTrue(all(row['ok'] and row['exit_code']==0 for row in checks))
        self.assertFalse(checks[-1]['promoted'])
        self.assertEqual(checks[-1]['migration_proof']['candidate']['user_version'],2)
        # Capability and private path never enter model/history/archive.
        raw = json.dumps(result['history'])
        self.assertNotIn(str(self.workspace.root),raw)
        self.assertNotIn('migration',checks[-1].get('execution',{}))
        for messages in (generator.await_args.args[1], reviewer.await_args.args[1]):
            context = json.loads(messages[1]['content'])
            self.assertNotIn(str(self.original),json.dumps(context))
            self.assertNotIn(' PRIVATEQZX@EXAMPLE.INVALID ',json.dumps(context))
        archive = zipfile.ZipFile(io.BytesIO(result['payload']))
        self.assertIn('migration.sql',archive.namelist())
        self.assertFalse(any('.earendel' in name or name.endswith(('.sqlite','.db')) for name in archive.namelist()))
        promoted = job.commit_migration()
        self.assertEqual(promoted['current']['user_version'],2)
        self.assertEqual(promoted['previous'],self.receipt['current'])
        self.assertEqual(job.commit_migration(),promoted)
        self.assertEqual(self.current()['generation'],2)
        area = self.workspace.data_store().root / self.receipt['data_id']
        private_receipt = json.loads((area/'receipt.json').read_text())
        with sqlite3.connect((area/private_receipt['current']['file']).as_uri()+'?mode=ro&immutable=1',uri=True) as db:
            self.assertEqual(db.execute('SELECT id,name,email,canonical_email FROM contacts ORDER BY id').fetchall(),
                [(1,'Ada',' PRIVATEQZX@EXAMPLE.INVALID ','privateqzx@example.invalid'),(9,'Zoë','zoe@example.invalid','zoe@example.invalid')])
        db.close()
        job.close_migration()
        restored = self.workspace.rollback_copied_data(self.receipt['data_id'])
        self.assertEqual(restored['current'],self.receipt['current'])

    async def test_sql_failure_preserves_current_then_first_repair_checks_and_commits(self):
        job, generator, reviewer = self.job([self.plan(SQL+'INSERT INTO absent VALUES(1);'),
            {'files':[{'path':'migration.sql','content':SQL}], 'checks':[], 'finish':True,'summary':'Repair actual SQL error.'}])
        with patch('developer_jobs.MAX_ROUNDS',2):
            result = await job.run()
        self.assertTrue(result['ok'],result)
        checks = [row for row in result['history'] if row['phase']=='check' and row['profile']=='sqlite_migrate']
        self.assertEqual([row['ok'] for row in checks],[False,True])
        self.assertEqual(self.current(),self.receipt)
        self.assertEqual(generator.await_count,2)
        reviewer.assert_awaited_once()
        self.assertEqual(job.commit_migration()['current']['user_version'],2)

    async def test_review_failure_and_no_progress_release_stage_then_first_fresh_retry(self):
        reviewer = AsyncMock(return_value=({'files':[],'checks':[],'finish':False,'summary':'Fixture concern requires behavioral trace.'},{}))
        job, _, _ = self.job([self.plan(),self.plan(files=False)],reviewer)
        with patch('developer_jobs.MAX_ROUNDS',2):
            result = await job.run()
        self.assertFalse(result['ok'],result)
        self.assertEqual(result['reason'],'review_no_progress')
        self.assertEqual(self.current(),self.receipt)
        self.assertEqual(self.workspace._migration_stages,{})
        retry, _, _ = self.job([self.plan(files=False)])
        self.assertTrue((await retry.run())['ok'])
        self.assertEqual(retry.commit_migration()['current']['user_version'],2)

    async def test_cancel_during_review_discards_stage_and_first_retry_commits(self):
        async def cancel_review(*args,**kwargs):
            job.cancel.set()
            return {'files':[],'checks':[],'finish':True,'summary':'Cancelled fixture.'},{}
        job, _, _ = self.job([self.plan()],AsyncMock(side_effect=cancel_review))
        with self.assertRaises(asyncio.CancelledError):
            await job.run()
        self.assertEqual(self.current(),self.receipt)
        self.assertEqual(self.workspace._migration_stages,{})
        retry, _, _ = self.job([self.plan(files=False)])
        self.assertTrue((await retry.run())['ok'])
        self.assertEqual(retry.commit_migration()['current']['user_version'],2)

    async def test_sql_changed_after_success_refuses_commit_and_releases_for_retry(self):
        job, _, _ = self.job([self.plan()])
        self.assertTrue((await job.run())['ok'])
        self.workspace.write_file('migration.sql',SQL+'\n-- changed source\n')
        with self.assertRaisesRegex(ValueError,'review_source_changed'):
            job.commit_migration()
        self.assertEqual(self.current(),self.receipt)
        job.close_migration()
        retry, _, _ = self.job([{'files':[{'path':'migration.sql','content':SQL}], 'checks':[], 'finish':True,'summary':'Restore complete frozen SQL.'}])
        self.assertTrue((await retry.run())['ok'])
        self.assertEqual(retry.commit_migration()['current']['user_version'],2)

    async def test_missing_or_forged_host_binding_refused_before_generation(self):
        with self.assertRaisesRegex(ValueError,'copied_data_selection_required'):
            DeveloperJob(self.workspace,self.contract,'fixture')
        for forged in ({**self.binding,'generation':99},{**self.binding,'path':str(self.original)}):
            with self.assertRaisesRegex(ValueError,'copied_data_changed|invalid_migration_binding'):
                DeveloperJob(self.workspace,self.contract,'fixture',migration_binding=forged)
        ordinary = developer_request({'user_message':'Modifica il backend Node del progetto chiamato copied-db.'})
        with self.assertRaisesRegex(ValueError,'migration_not_requested'):
            DeveloperJob(self.workspace,ordinary,'fixture',migration_binding=self.binding)
        self.assertEqual(self.current(),self.receipt)

    async def test_publication_error_after_pointer_replace_recovers_without_second_sql_execution(self):
        job, _, _ = self.job([self.plan()])
        self.assertTrue((await job.run())['ok'])
        real_publish = data_module._publish
        def failure_after_replace(path, receipt, **kwargs):
            real_publish(path, receipt, **kwargs)
            raise DataError('receipt_publication_failed')
        with patch.object(data_module, '_publish', side_effect=failure_after_replace), \
                patch.object(self.workspace, 'stage_migration', wraps=self.workspace.stage_migration) as stage:
            result = job.commit_migration()
            self.assertEqual(result['current']['user_version'],2)
            self.assertEqual(self.current()['generation'],2)
            stage.assert_not_called()
            self.assertEqual(job.commit_migration(),result)

    async def test_failed_recovery_records_observed_pointer_without_claiming_durability(self):
        job, _, _ = self.job([self.plan()])
        self.assertTrue((await job.run())['ok'])
        real_publish = data_module._publish
        def failure_after_replace(path, receipt, **kwargs):
            real_publish(path, receipt, **kwargs)
            raise DataError('receipt_publication_failed')
        with patch.object(data_module, '_publish', side_effect=failure_after_replace), \
                patch.object(self.workspace, 'recover_migration_promotion', side_effect=DataError('receipt_publication_failed')):
            with self.assertRaisesRegex(DataError,'receipt_publication_failed'):
                job.commit_migration()
        self.assertEqual(self.current()['current']['user_version'],2)
        self.assertTrue(job.migration_result['publication_pending'])
        self.assertEqual(job.migration_result['generation'],2)
        job.close_migration()
        self.assertEqual(self.workspace.rollback_copied_data(self.receipt['data_id'])['current'],self.receipt['current'])
