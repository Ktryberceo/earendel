"""Native-selected copied SQLite binding: real data, no shared service/model."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_sessions import ProjectSessions, ProjectSessionError, handle_control
from developer_data import DataError, run_stage_for_test
from developer_workspace import Workspace

WINDOW = '11111111-1111-4111-8111-111111111111'
OTHER_WINDOW = '22222222-2222-4222-8222-222222222222'
SQL = "ALTER TABLE contacts ADD COLUMN canonical_email TEXT; UPDATE contacts SET canonical_email=lower(trim(email));"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DataSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='earendel-data-session-')
        self.base = Path(self.temporary.name).resolve()
        self.original = self.base / 'original-project'
        self.original.mkdir()
        (self.original / 'index.html').write_text('<title>Selected project</title>')
        (self.original / 'app.mjs').write_text('export const original = true;')
        self.source_bytes = {path.name: path.read_bytes() for path in self.original.iterdir()}
        self.database = self.base / 'closed.sqlite'
        self.create_database(self.database)
        self.database_hash = digest(self.database)
        self.controller = ProjectSessions(self.base / 'projects', self.base / 'native-access')
        self.controller.prepare()
        self.key = self.controller.key_path.read_text()
        self.project = self.controller.import_selected('account', WINDOW, str(self.original))
        self.project_id = self.project['project_id']
        self.workspace, _ = self.controller._project('account', self.project_id)
        self.source_rows = self.workspace.list_files()
        self.stages = []

    def tearDown(self):
        for store, migration in self.stages:
            try:
                store.discard(migration)
            except DataError:
                pass
        self.controller.stop_all()
        self.assertEqual(digest(self.database), self.database_hash)
        self.assertEqual({path.name: path.read_bytes() for path in self.original.iterdir()}, self.source_bytes)
        self.assertEqual(self.workspace.list_files(), self.source_rows)
        self.temporary.cleanup()

    @staticmethod
    def create_database(path, version=1):
        connection = sqlite3.connect(path)
        connection.execute('PRAGMA user_version=' + str(version))
        connection.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT,email TEXT)')
        connection.execute("INSERT INTO contacts VALUES(1,'Synthetic Ada',' ADA@example.invalid ')")
        connection.commit()
        connection.close()  # Actual fixture closed before any native confirmation.

    def selected(self, path=None):
        return self.controller.import_selected_data('account', WINDOW, self.project_id,
            str(path or self.database), True)['selected_data']

    def assert_binding(self, binding):
        self.assertEqual(set(binding), {'data_id', 'generation', 'original_sha256', 'current'})
        self.assertRegex(binding['data_id'], '^data-[0-9a-f]{32}$')
        self.assertEqual(binding['current']['tables'][0]['row_count'], 1)
        serialized = json.dumps(binding)
        self.assertNotIn(str(self.base), serialized)
        self.assertNotIn('Synthetic Ada', serialized)
        self.assertNotIn('ADA@example.invalid', serialized)
        self.assertNotIn('version-', serialized)
        self.assertNotIn('previous', binding)
        self.assertNotIn('migration', binding)

    def active_file(self, binding):
        store = self.workspace.data_store()
        area = store.root / binding['data_id']
        receipt = json.loads((area / 'receipt.json').read_text())
        return area / receipt['current']['file']

    def promote(self, binding):
        store = self.workspace.data_store()
        private = self.base / 'owned-stage'
        private.mkdir(mode=0o700, exist_ok=True)
        migration = store.prepare_migration(binding['data_id'], SQL, private,
            expected_version=binding['current']['user_version'])
        self.stages.append((store, migration))
        actual = run_stage_for_test(migration)
        self.assertTrue(actual['ok'])
        execution = {'ok': actual['ok'], 'exit_code': 0, 'cancelled': False,
                     'timed_out': False, 'stdout': json.dumps(actual), 'stderr': ''}
        return store.promote(migration, execution)

    async def route(self, path, body, method='POST', headers=None, user='account', busy=False,
                    admission=None, controller=None):
        class Writer:
            value = b''
            def write(self, value): self.value += value
            async def drain(self): pass
        async def exchange(*args, **kwargs):
            return (200, {}, json.dumps({'id': user}).encode()) if user else (401, {}, b'{}')
        async def read_body(*args):
            return json.dumps(body).encode()
        loop = types.SimpleNamespace(auth_from=lambda headers: {}, exchange=exchange,
            WINDOW_HEADER='x-earendel-window', read_body=read_body,
            developer_runtime=types.SimpleNamespace(ADMISSION=admission or asyncio.Lock()),
            ACTIVE={'busy': {'developer_contract': {'role': 'backend'}}} if busy else {},
            turn_busy=lambda turn: busy,
            reply=lambda code, body: json.dumps({'code': code, 'body': json.loads(body)}).encode())
        writer = Writer()
        headers = headers if headers is not None else {'x-earendel-window': WINDOW, 'x-earendel-native': self.key}
        with patch('developer_sessions.sessions', return_value=controller or self.controller):
            await handle_control(loop, None, writer, method, path, headers, b'')
        return json.loads(writer.value)

    def test_no_selected_database_preserves_existing_project_shape(self):
        self.assertIsNone(self.controller.migration_binding('account', self.project_id))
        self.assertEqual(self.controller.inspect_selected_data('account', self.project_id),
                         {'project_id': self.project_id, 'selected_data': None})
        self.assertEqual(self.controller.list_projects('account')['projects'], [self.project])
        self.assertFalse((self.workspace.root / '.earendel/data').exists())

    def test_real_closed_import_private_reference_and_copy_isolation(self):
        binding = self.selected()
        self.assert_binding(binding)
        self.assertEqual(binding['original_sha256'], self.database_hash)
        self.assertEqual(binding['current']['sha256'], self.database_hash)
        self.assertEqual(binding['generation'], 1)
        self.assertEqual(binding['current']['user_version'], 1)
        self.assertEqual(self.active_file(binding).read_bytes(), self.database.read_bytes())
        self.assertNotEqual(self.active_file(binding), self.database)
        reference_path = self.workspace.root / '.earendel/selected-data.json'
        self.assertEqual(stat.S_IMODE(reference_path.stat().st_mode), 0o600)
        self.assertEqual(json.loads(reference_path.read_text()),
            {'format': 1, 'data_id': binding['data_id'], 'original_sha256': self.database_hash})
        self.assertEqual(self.controller.list_projects('account')['projects'],
                         [{**self.project, 'selected_data': binding}])
        restarted = ProjectSessions(self.controller.base, self.controller.key_path)
        self.assertEqual(restarted.migration_binding('account', self.project_id), binding)

    def test_confirmed_closed_means_exact_true_even_without_sidecars(self):
        for value in (False, None, 1, 'true'):
            with self.subTest(value=value):
                with self.assertRaisesRegex(DataError, '^closed_source_required$'):
                    self.controller.import_selected_data('account', WINDOW, self.project_id,
                                                         str(self.database), value)
        self.assertIsNone(self.controller.migration_binding('account', self.project_id))
        self.assertFalse((self.workspace.root / '.earendel/data').exists())

    def test_replacement_retains_every_prior_copy_and_re_resolves_version(self):
        first = self.selected()
        old_file = self.active_file(first)
        second_original = self.base / 'second.sqlite'
        self.create_database(second_original, version=7)
        second_hash = digest(second_original)
        second = self.selected(second_original)
        self.assertNotEqual(first['data_id'], second['data_id'])
        self.assertEqual(second['current']['user_version'], 7)
        self.assertEqual(self.controller.migration_binding('account', self.project_id), second)
        self.assertEqual(old_file.read_bytes(), self.database.read_bytes())
        self.assertEqual(self.workspace.data_store().inspect(first['data_id'])['generation'], 1)
        self.assertEqual(digest(second_original), second_hash)

    async def test_actual_stage_promotion_then_native_route_rollback_preserves_versions(self):
        binding = self.selected()
        old_file = self.active_file(binding)
        promoted = self.promote(binding)
        current = self.controller.migration_binding('account', self.project_id)
        self.assertEqual(current['current']['user_version'], 2)
        self.assertEqual(current['generation'], 2)
        self.assertEqual(current['current'], promoted['current'])
        promoted_file = self.active_file(current)
        with sqlite3.connect(promoted_file) as check:
            self.assertEqual(check.execute('SELECT canonical_email FROM contacts').fetchall(),
                             [('ada@example.invalid',)])
        response = await self.route('/earendel/projects/data/rollback', {'project_id': self.project_id})
        self.assertEqual(response['code'], 200)
        restored = response['body']['selected_data']
        self.assertEqual(restored['generation'], 3)
        self.assertEqual(restored['current'], binding['current'])
        self.assertEqual(self.controller.migration_binding('account', self.project_id), restored)
        self.assertEqual(digest(old_file), self.database_hash)
        self.assertEqual(digest(promoted_file), promoted['current']['sha256'])
        with sqlite3.connect(old_file) as check:
            self.assertEqual(check.execute('PRAGMA user_version').fetchone(), (1,))
            self.assertEqual(len(check.execute('PRAGMA table_info(contacts)').fetchall()), 3)
        self.assert_binding(restored)

    def test_stops_only_project_owned_resources_before_import_and_rollback(self):
        selected_preview, selected_api = Mock(), Mock()
        other_preview, other_api = Mock(), Mock()
        self.controller._previews[('account', WINDOW)] = (self.workspace.root, selected_preview, selected_api)
        self.controller._previews[('account', OTHER_WINDOW)] = (self.base / 'other-project', other_preview, other_api)
        original = Workspace.import_copied_data
        def after_stop(workspace, *args, **kwargs):
            selected_preview.stop.assert_called_once()
            selected_api.stop.assert_called_once()
            other_preview.stop.assert_not_called()
            other_api.stop.assert_not_called()
            return original(workspace, *args, **kwargs)
        with patch.object(Workspace, 'import_copied_data', after_stop):
            binding = self.selected()
        self.promote(binding)
        self.controller._previews[('account', WINDOW)] = (self.workspace.root, selected_preview, selected_api)
        self.controller.rollback_selected_data('account', WINDOW, self.project_id)
        self.assertEqual(selected_preview.stop.call_count, 2)
        self.assertEqual(selected_api.stop.call_count, 2)
        other_preview.stop.assert_not_called()
        other_api.stop.assert_not_called()

    def test_project_account_boundary_and_forged_reference_fail_closed(self):
        binding = self.selected()
        with self.assertRaisesRegex(ProjectSessionError, '^project_not_found$'):
            self.controller.migration_binding('another-account', self.project_id)
        reference = self.workspace.root / '.earendel/selected-data.json'
        value = json.loads(reference.read_text())
        value['original_sha256'] = '0' * 64
        reference.write_text(json.dumps(value))
        with self.assertRaisesRegex(DataError, '^invalid_selected_data$'):
            self.controller.migration_binding('account', self.project_id)
        value['original_sha256'] = binding['original_sha256']
        value['format'] = True
        reference.write_text(json.dumps(value))
        with self.assertRaisesRegex(DataError, '^invalid_selected_data$'):
            self.controller.migration_binding('account', self.project_id)

    def test_selected_reference_permission_symlink_and_receipt_tamper_are_errors(self):
        binding = self.selected()
        reference = self.workspace.root / '.earendel/selected-data.json'
        raw = reference.read_bytes()
        reference.chmod(0o644)
        with self.assertRaisesRegex(DataError, '^invalid_selected_data$'):
            self.controller.migration_binding('account', self.project_id)
        reference.unlink()
        target = self.base / 'forged-reference.json'
        target.write_bytes(raw)
        reference.symlink_to(target)
        with self.assertRaisesRegex(DataError, '^invalid_selected_data$'):
            self.controller.migration_binding('account', self.project_id)
        reference.unlink()
        reference.write_bytes(raw)
        reference.chmod(0o600)
        path = self.active_file(binding)
        path.write_bytes(b'not a database')
        with self.assertRaises(DataError):
            self.controller.migration_binding('account', self.project_id)

    def test_failed_import_and_reference_publication_preserve_selection_first_retry(self):
        first = self.selected()
        broken = self.base / 'broken.sqlite'
        broken.write_bytes(b'not a database')
        with self.assertRaises(DataError):
            self.selected(broken)
        self.assertEqual(self.controller.migration_binding('account', self.project_id), first)
        with patch.object(Workspace, '_atomic', side_effect=OSError('injected disk failure')):
            with self.assertRaises(OSError):
                self.selected()
        self.assertEqual(self.controller.migration_binding('account', self.project_id), first)
        data_directories = list((self.workspace.root / '.earendel/data').iterdir())
        retry = self.selected()
        self.assertNotEqual(retry['data_id'], first['data_id'])
        self.assertEqual(self.controller.migration_binding('account', self.project_id), retry)
        self.assertTrue(all(path.exists() for path in data_directories))

    async def test_native_data_route_shapes_metadata_and_no_database_inspect(self):
        response = await self.route('/earendel/projects/data/inspect', {'project_id': self.project_id})
        self.assertEqual(response, {'code': 200, 'body': {'project_id': self.project_id, 'selected_data': None}})
        response = await self.route('/earendel/projects/data/import',
            {'project_id': self.project_id, 'path': str(self.database), 'closed_confirmed': True})
        self.assertEqual(response['code'], 200)
        self.assertEqual(set(response['body']), {'project_id', 'selected_data'})
        self.assert_binding(response['body']['selected_data'])
        inspected = await self.route('/earendel/projects/data/inspect', {'project_id': self.project_id})
        self.assertEqual(inspected, response)
        no_previous = await self.route('/earendel/projects/data/rollback', {'project_id': self.project_id})
        self.assertEqual(no_previous['code'], 400)
        self.assertEqual(no_previous['body']['reason'], 'previous_unavailable')

    async def test_unauthorized_browser_invalid_window_and_account_reject_before_mutation(self):
        body = {'project_id': self.project_id, 'path': str(self.database), 'closed_confirmed': True}
        headers_list = [{}, {'x-earendel-window': WINDOW},
                        {'x-earendel-window': WINDOW, 'x-earendel-native': '0' * 64},
                        {'x-earendel-window': 'invalid', 'x-earendel-native': self.key}]
        with patch.object(self.controller, 'import_selected_data', wraps=self.controller.import_selected_data) as call:
            for headers in headers_list:
                response = await self.route('/earendel/projects/data/import', body, headers=headers)
                self.assertEqual(response['code'], 403)
            response = await self.route('/earendel/projects/data/import', body, user=None)
            self.assertEqual(response['code'], 403)
            call.assert_not_called()
        response = await self.route('/earendel/projects/data/import', body, user='foreign-account')
        self.assertEqual(response['code'], 400)
        self.assertEqual(response['body']['reason'], 'project_not_found')
        self.assertIsNone(self.controller.migration_binding('account', self.project_id))
        self.assertFalse((self.workspace.root / '.earendel/data').exists())

    async def test_data_routes_reject_get_queries_extra_keys_and_unconfirmed_true(self):
        malformed = [('/earendel/projects/data', {}, 'GET', 404),
                     ('/earendel/projects/data/inspect?project_id=' + self.project_id, {}, 'GET', 404),
                     ('/earendel/projects/data/inspect', {}, 'GET', 400),
                     ('/earendel/projects/data/import', {'project_id': self.project_id, 'path': str(self.database)}, 'POST', 400),
                     ('/earendel/projects/data/inspect', {'project_id': self.project_id, 'extra': True}, 'POST', 400),
                     ('/earendel/projects/data/rollback', {}, 'POST', 400)]
        for path, body, method, status in malformed:
            with self.subTest(path=path, body=body):
                response = await self.route(path, body, method=method)
                self.assertEqual(response['code'], status)
        for confirmation in (False, 1, 'true', None):
            response = await self.route('/earendel/projects/data/import',
                {'project_id': self.project_id, 'path': str(self.database), 'closed_confirmed': confirmation})
            self.assertEqual(response['code'], 400)
            self.assertEqual(response['body']['reason'], 'closed_source_required')
        self.assertFalse((self.workspace.root / '.earendel/data').exists())

    async def test_busy_admission_and_active_developer_reject_mutations_inspect_remains_readonly(self):
        first = self.selected()
        admission = asyncio.Lock()
        await admission.acquire()
        try:
            for path, body in [('/earendel/projects/data/import', {'project_id': self.project_id,
                        'path': str(self.database), 'closed_confirmed': True}),
                    ('/earendel/projects/data/rollback', {'project_id': self.project_id})]:
                response = await self.route(path, body, admission=admission)
                self.assertEqual(response['code'], 409)
                self.assertEqual(response['body']['reason'], 'project_busy')
        finally:
            admission.release()
        response = await self.route('/earendel/projects/data/import', {'project_id': self.project_id,
            'path': str(self.database), 'closed_confirmed': True}, busy=True)
        self.assertEqual(response['code'], 409)
        inspected = await self.route('/earendel/projects/data/inspect', {'project_id': self.project_id}, busy=True)
        self.assertEqual(inspected['code'], 200)
        self.assertEqual(inspected['body']['selected_data'], first)
        self.assertEqual(self.controller.migration_binding('account', self.project_id), first)

    async def test_actual_stage_lock_blocks_native_rollback_then_first_retry_succeeds(self):
        selected = self.selected()
        self.promote(selected)
        current = self.controller.migration_binding('account', self.project_id)
        store = self.workspace.data_store()
        private = self.base / 'locked-stage'
        private.mkdir(mode=0o700)
        migration = store.prepare_migration(current['data_id'], 'SELECT 1;', private, expected_version=2)
        self.stages.append((store, migration))
        blocked = await self.route('/earendel/projects/data/rollback', {'project_id': self.project_id})
        self.assertEqual(blocked['code'], 409)
        self.assertEqual(blocked['body']['reason'], 'data_busy')
        self.assertEqual(self.controller.migration_binding('account', self.project_id), current)
        store.discard(migration)
        retried = await self.route('/earendel/projects/data/rollback', {'project_id': self.project_id})
        self.assertEqual(retried['code'], 200)
        self.assertEqual(retried['body']['selected_data']['current'], selected['current'])

    async def test_malformed_selected_reference_native_inspection_reports_error_not_null(self):
        self.selected()
        reference = self.workspace.root / '.earendel/selected-data.json'
        reference.write_bytes(b'{not json')
        response = await self.route('/earendel/projects/data/inspect', {'project_id': self.project_id})
        self.assertEqual(response['code'], 400)
        self.assertEqual(response['body']['reason'], 'invalid_selected_data')
        self.assertNotIn('selected_data', response['body'])
        self.assertNotIn(str(self.base), json.dumps(response))

    async def test_data_worker_holds_admission_until_actual_copy_completes_and_cancel_cleanup(self):
        admission = asyncio.Lock()
        entered, release = threading.Event(), threading.Event()
        original = self.controller.import_selected_data
        order = []
        def delayed(*args):
            entered.set()
            if not release.wait(3):
                raise RuntimeError('test_release_missing')
            value = original(*args)
            order.append('data_selected')
            return value
        async def next_job():
            async with admission:
                binding = self.controller.migration_binding('account', self.project_id)
                self.assertIsNotNone(binding)
                order.append('next_job')
        with patch.object(self.controller, 'import_selected_data', side_effect=delayed):
            control = asyncio.create_task(self.route('/earendel/projects/data/import',
                {'project_id': self.project_id, 'path': str(self.database), 'closed_confirmed': True}, admission=admission))
            queued = None
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                self.assertTrue(admission.locked())
                control.cancel()
                queued = asyncio.create_task(next_job())
                await asyncio.sleep(.02)
                self.assertTrue(admission.locked())
                self.assertEqual(order, [])
            finally:
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await control
                if queued is not None:
                    await queued
        self.assertEqual(order, ['data_selected', 'next_job'])
        self.assertFalse(admission.locked())


if __name__ == '__main__':
    unittest.main()
