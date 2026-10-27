"""Real host confinement and artifact lifecycle tests; never use inference/services."""
import asyncio
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import AsyncMock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_workspace
from developer_workspace import Workspace, WorkspaceError, MAX_FILE_BYTES, MAX_FILES, MAX_SOURCE_BYTES, MAX_OUTPUT_BYTES, _tool


class FileSafety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-workspace-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'project'
        self.workspace = Workspace(self.root)

    def test_paths_secrets_and_internal_names_fail_without_touching_outside(self):
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('unchanged')
        for path in ('../outside', str(outside), 'a/../../outside', 'a\\b', 'a//b', './a',
                     '.env', 'folder/.env.local', 'id_rsa', 'credentials', 'credentials.json', 'secrets.json', 'cert.pem',
                     'build/app', '.earendel/history/a', 'node_modules/a', 'target/a', 'a:b'):
            with self.subTest(path=path), self.assertRaises(WorkspaceError):
                self.workspace.write_file(path, 'bad')
        self.assertEqual(outside.read_text(), 'unchanged')
        self.assertEqual(self.workspace.list_files(), [])

    def test_symlink_directory_leaf_and_hardlink_are_rejected(self):
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('unchanged')
        (self.root / 'link').symlink_to(outside)
        for operation in (lambda: self.workspace.read_file('link'),
                          lambda: self.workspace.write_file('link', 'bad'), self.workspace.list_files):
            with self.assertRaises(WorkspaceError):
                operation()
        (self.root / 'link').unlink()
        (self.root / 'folder').symlink_to(Path(self.temp.name), target_is_directory=True)
        with self.assertRaises(WorkspaceError):
            self.workspace.write_file('folder/outside', 'bad')
        (self.root / 'folder').unlink()
        os.link(outside, self.root / 'linked')
        with self.assertRaises(WorkspaceError):
            self.workspace.read_file('linked')
        self.assertEqual(outside.read_text(), 'unchanged')

    def test_unicode_byte_limit_and_total_limit(self):
        self.workspace.write_file('utf8.txt', 'é' * (MAX_FILE_BYTES // 2))
        with self.assertRaisesRegex(WorkspaceError, 'file_too_large'):
            self.workspace.write_file('utf8.txt', 'é' * (MAX_FILE_BYTES // 2 + 1))
        for index in range(1, MAX_SOURCE_BYTES // MAX_FILE_BYTES):
            self.workspace.write_file(f'file{index}.txt', 'a' * MAX_FILE_BYTES)
        with self.assertRaisesRegex(WorkspaceError, 'source_limit'):
            self.workspace.write_file('extra.txt', 'a')

    def test_file_count_limit(self):
        for index in range(MAX_FILES):
            self.workspace.write_file(f'{index}.txt', '')
        with self.assertRaisesRegex(WorkspaceError, 'source_limit'):
            self.workspace.write_file('extra.txt', '')
        self.workspace.write_file('0.txt', 'allowed overwrite')

    def test_overwrite_snapshot_rollback_and_source_only_zip(self):
        self.workspace.write_file('src/main.py', 'print("prima")\n')
        self.workspace.write_file('src/main.py', 'print("dopo")\n')
        self.workspace.rollback_file('src/main.py')
        self.assertEqual(self.workspace.read_file('src/main.py'), 'print("prima")\n')
        (self.root / 'build/unverified').write_bytes(b'not an artifact')
        rows = self.workspace.artifacts()
        self.assertEqual(len(rows), 1)
        payload = self.workspace.export_zip()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            self.assertEqual(archive.namelist(), ['src/main.py'])
            self.assertEqual(hashlib.sha256(archive.read('src/main.py')).hexdigest(), rows[0]['sha256'])
        self.workspace.rollback_file('src/main.py')
        self.assertEqual(self.workspace.list_files(), [])

    def test_delete_removes_one_source_only_and_can_be_rolled_back(self):
        # Claude inside Earendel run 1b: a sample written only to feed try_input_variants shipped in the zip.
        self.workspace.write_file('main.rs', 'fn main() {}\n')
        self.workspace.write_file('esempio.csv', 'a,b\n1,2\n')
        self.assertEqual(self.workspace.delete_file('esempio.csv'), {'path': 'esempio.csv', 'deleted': True})
        self.assertEqual([row['path'] for row in self.workspace.list_files()], ['main.rs'])
        with zipfile.ZipFile(io.BytesIO(self.workspace.export_zip())) as archive:
            self.assertEqual(archive.namelist(), ['main.rs'])
        self.workspace.rollback_file('esempio.csv')
        self.assertEqual(self.workspace.read_file('esempio.csv'), 'a,b\n1,2\n')
        (self.root / 'build').mkdir(exist_ok=True)
        (self.root / 'build/out.txt').write_text('x')
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('unchanged')
        for path in ('missing.csv', 'build/out.txt', '../outside', str(outside), '.earendel/history', 'a/../main.rs'):
            with self.subTest(path=path), self.assertRaises(WorkspaceError):
                self.workspace.delete_file(path)
        self.assertEqual(outside.read_text(), 'unchanged')
        self.assertTrue((self.root / 'build/out.txt').exists())

    def test_build_outputs_are_read_without_following_links(self):
        # try_input_variants reads a sample a run wrote under build/; a run can leave links there.
        (self.root / 'build/v').mkdir(parents=True)
        (self.root / 'build/v/sample.csv').write_text('a,b\n1,2\n')
        self.assertEqual(self.workspace.read_output('build/v/sample.csv'), 'a,b\n1,2\n')
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir()
        (outside / 'secret.csv').write_text('secret')
        (self.root / 'build/link').symlink_to(outside, target_is_directory=True)
        (self.root / 'build/file-link.csv').symlink_to(outside / 'secret.csv')
        for path in ('build/link/secret.csv', 'build/file-link.csv', 'main.rs', 'build/../x'):
            with self.subTest(path=path), self.assertRaises(WorkspaceError):
                self.workspace.read_output(path)

    def test_incomplete_source_zip_is_deterministic_metadata_only_and_nonexecutable(self):
        source = {'src/app.py': 'print("unfinished")\n', 'earendel_macos.rs': '// prepared SDK\n',
                  'earendel-report.json': '{"user_source":true}\n'}
        for path, text in source.items():
            self.workspace.write_file(path, text)
        os.chmod(self.root / 'src/app.py', 0o755)
        (self.root / 'build/app').write_bytes(b'UNVERIFIED_BINARY')
        (self.root / '.earendel/history/private.log').write_text('PRIVATE_RAW_LOG')
        (self.root / '.earendel-tmp/private.log').write_text('PRIVATE_TEMP_LOG')
        app = self.root / 'Excluded.app/Contents'
        app.mkdir(parents=True)
        (app / 'source.py').write_text('excluded app contents')
        exported = self.workspace.export_source_zip('test_failed')
        self.assertEqual(set(exported), {'payload', 'sha256', 'sources'})
        self.assertEqual(exported['sha256'], hashlib.sha256(exported['payload']).hexdigest())
        expected = [{'path': path, 'bytes': len(text.encode()), 'sha256': hashlib.sha256(text.encode()).hexdigest()}
                    for path, text in sorted(source.items())]
        self.assertEqual(exported['sources'], expected)
        with zipfile.ZipFile(io.BytesIO(exported['payload'])) as archive:
            self.assertEqual(archive.namelist(), ['sources/' + row['path'] for row in expected] + ['earendel-report.json'])
            report = json.loads(archive.read('earendel-report.json'))
            self.assertEqual(report, {'incomplete': True, 'reason': 'test_failed', 'verification': 'incomplete',
                                     'verified_build': False, 'sources': expected})
            self.assertNotIn(str(self.root), archive.read('earendel-report.json').decode())
            for path, text in source.items():
                self.assertEqual(archive.read('sources/' + path), text.encode())
            for item in archive.infolist():
                self.assertEqual(item.create_system, 3)
                self.assertEqual(item.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertTrue(stat.S_ISREG(item.external_attr >> 16))
                self.assertEqual(stat.S_IMODE(item.external_attr >> 16), 0o644)
        os.utime(self.root / 'src/app.py', (100, 200))
        self.assertEqual(self.workspace.export_source_zip('test_failed'), exported)
        other = Workspace(Path(self.temp.name) / 'different-root')
        for path, text in reversed(list(source.items())):
            other.write_file(path, text)
        self.assertEqual(other.export_source_zip('test_failed'), exported)

    def test_incomplete_source_zip_empty_sdk_only_and_blank_sources_create_no_output(self):
        for files in ({}, {'earendel_macos.rs': '// immutable prepared support'},
                      {'earendel_macos.rs': '// support', 'main.rs': ' \n\t'}):
            root = Path(self.temp.name) / ('empty-' + str(len(files)))
            workspace = Workspace(root)
            for path, text in files.items():
                workspace.write_file(path, text)
            before = sorted(str(path.relative_to(root)) for path in root.rglob('*'))
            with self.assertRaisesRegex(WorkspaceError, '^source_creation_required$'):
                workspace.export_source_zip('developer_failed')
            self.assertEqual(sorted(str(path.relative_to(root)) for path in root.rglob('*')), before)
            self.assertEqual(workspace._verified, {})

    def test_incomplete_source_zip_rejects_raw_reason_and_busy_workspace(self):
        self.workspace.write_file('app.mjs', 'export const value = 1;')
        for reason in (None, True, 1, {}, '', 'A_reason', 'x' * 65, '../private',
                       '/private/tmp/log', 'failure: secret', 'failed\nRAW_LOG'):
            with self.subTest(reason=reason), self.assertRaisesRegex(WorkspaceError, '^invalid_export_reason$'):
                self.workspace.export_source_zip(reason)
        for field, value in (('_running', True), ('_api_sessions', {'owned': object()})):
            with patch.object(self.workspace, field, value), self.assertRaisesRegex(WorkspaceError, '^workspace_busy$'):
                self.workspace.export_source_zip('developer_deadline')
        with zipfile.ZipFile(io.BytesIO(self.workspace.export_source_zip('developer_deadline')['payload'])) as archive:
            self.assertEqual(json.loads(archive.read('earendel-report.json'))['reason'], 'developer_deadline')

    def test_incomplete_source_zip_rejects_links_secrets_and_binary_sources(self):
        self.workspace.write_file('app.mjs', 'export const value = 1;')
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('OUTSIDE_SECRET')
        leaf = self.root / 'linked.txt'
        for make in (lambda: leaf.symlink_to(outside), lambda: os.link(outside, leaf)):
            make()
            with self.assertRaisesRegex(WorkspaceError, '^unsafe_path$'):
                self.workspace.export_source_zip('test_failed')
            leaf.unlink()
        directory = self.root / 'linked-dir'
        directory.symlink_to(Path(self.temp.name), target_is_directory=True)
        with self.assertRaisesRegex(WorkspaceError, '^unsafe_path$'):
            self.workspace.export_source_zip('test_failed')
        directory.unlink()
        for name, data, error in (('.env', b'SECRET', 'restricted_file'),
                                   ('credentials.json', b'SECRET', 'restricted_file'),
                                   ('data.bin', b'\xff', 'binary_source')):
            (self.root / name).write_bytes(data)
            with self.assertRaisesRegex(WorkspaceError, '^' + error + '$'):
                self.workspace.export_source_zip('test_failed')
            (self.root / name).unlink()
        self.assertEqual(outside.read_text(), 'OUTSIDE_SECRET')

    def test_incomplete_source_zip_detects_mutation_between_snapshot_and_read(self):
        self.workspace.write_file('app.mjs', 'export const value = 1;')
        original_bytes = self.workspace._bytes
        reads = []
        def mutate(relative, *args, **kwargs):
            if relative == 'app.mjs':
                reads.append(relative)
                if len(reads) == 2:
                    (self.root / relative).write_text('export const value = 2;')
            return original_bytes(relative, *args, **kwargs)
        with patch.object(self.workspace, '_bytes', side_effect=mutate), \
             self.assertRaisesRegex(WorkspaceError, '^sources_changed$'):
            self.workspace.export_source_zip('test_failed')
        self.assertEqual(len(reads), 2)

    def test_incomplete_source_zip_resnapshot_rejects_changes_additions_and_removals(self):
        for change in ('change', 'add', 'remove'):
            workspace = Workspace(Path(self.temp.name) / change)
            workspace.write_file('app.mjs', 'export const value = 1;')
            original_sources = workspace._sources
            snapshots = []
            def resnapshot():
                snapshots.append(change)
                if len(snapshots) == 2:
                    if change == 'change':
                        (workspace.root / 'app.mjs').write_text('export const value = 2;')
                    elif change == 'add':
                        (workspace.root / 'new.txt').write_text('new source')
                    else:
                        (workspace.root / 'app.mjs').unlink()
                return original_sources()
            with self.subTest(change=change), patch.object(workspace, '_sources', side_effect=resnapshot), \
                 self.assertRaisesRegex(WorkspaceError, '^sources_changed$'):
                workspace.export_source_zip('test_failed')
            self.assertEqual(len(snapshots), 2)

    def test_incomplete_source_zip_holds_lock_against_host_write(self):
        self.workspace.write_file('app.mjs', 'export const value = 1;')
        started, done = threading.Event(), threading.Event()
        failures = []
        def write():
            started.set()
            try:
                self.workspace.write_file('app.mjs', 'export const value = 2;')
            except BaseException as error:
                failures.append(error)
            finally:
                done.set()
        worker = threading.Thread(target=write)
        original_sources = self.workspace._sources
        snapshots = []
        def snapshot():
            snapshots.append(True)
            if len(snapshots) == 1:
                worker.start()
                self.assertTrue(started.wait(2))
                self.assertFalse(done.wait(.05))
            return original_sources()
        try:
            with patch.object(self.workspace, '_sources', side_effect=snapshot):
                exported = self.workspace.export_source_zip('test_failed')
        finally:
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertTrue(done.is_set())
        self.assertEqual(failures, [])
        with zipfile.ZipFile(io.BytesIO(exported['payload'])) as archive:
            self.assertEqual(archive.read('sources/app.mjs'), b'export const value = 1;')
        self.assertEqual(self.workspace.read_file('app.mjs'), 'export const value = 2;')

    def test_incomplete_source_zip_enforces_source_and_both_archive_limits(self):
        (self.root / 'large.txt').write_bytes(b'x' * (MAX_FILE_BYTES + 1))
        with self.assertRaisesRegex(WorkspaceError, '^file_too_large$'):
            self.workspace.export_source_zip('test_failed')
        (self.root / 'large.txt').unlink()
        for name in ('one.txt', 'two.txt', 'three.txt'):
            self.workspace.write_file(name, 'x')
        for limit in ('MAX_FILES', 'MAX_SOURCE_BYTES'):
            with patch('developer_workspace.' + limit, 2), self.assertRaisesRegex(WorkspaceError, '^source_limit$'):
                self.workspace.export_source_zip('test_failed')
        exported = self.workspace.export_source_zip('test_failed')
        with zipfile.ZipFile(io.BytesIO(exported['payload'])) as archive:
            raw_bytes = sum(row['bytes'] for row in exported['sources']) + len(archive.read('earendel-report.json'))
        self.assertGreater(len(exported['payload']), raw_bytes)
        for bound in (raw_bytes - 1, raw_bytes):
            with patch('developer_workspace.MAX_ARCHIVE_BYTES', bound), \
                 self.assertRaisesRegex(WorkspaceError, '^archive_limit$'):
                self.workspace.export_source_zip('test_failed')

    def test_fake_executable_and_unsafe_app_names_are_rejected(self):
        (self.root / 'build/app').write_text('fn main() {}')
        (self.root / 'build/app').chmod(0o755)
        with self.assertRaisesRegex(WorkspaceError, 'invalid_executable'):
            self.workspace._record_artifact('build/app')
        with self.assertRaisesRegex(WorkspaceError, 'unverified_artifact'):
            self.workspace.package_app()
        for name in ('../other', '/outside', '.Hidden', 'App.app', '', 'A/B', 'A\nB'):
            with self.subTest(name=name), self.assertRaisesRegex(WorkspaceError, 'invalid_app_name'):
                self.workspace.package_app(name)

    def test_discovery_accepts_only_fixed_tool_names(self):
        for value in ('sh', '/bin/sh', '../rustc', 'rustc --version', ''):
            self.assertIsNone(_tool(value))

    def test_gui_services_do_not_grant_cross_app_access_or_other_profiles(self):
        private = self.root / '.earendel-tmp/test'
        gui = self.workspace._policy(private, gui=True)
        for service in ('com.apple.coreservices.launchservicesd', 'com.apple.CARenderServer',
                        'com.apple.windowmanager.server', 'com.apple.tccd.system'):
            self.assertIn('(global-name "' + service + '")', gui)
            self.assertNotIn(service, self.workspace._policy(private))
            self.assertNotIn(service, self.workspace._policy(private, compiler=True))
        self.assertIn('(allow mach-register (local-name "com.apple.axserver"))', gui)
        self.assertIn('(deny appleevent-send)', gui)
        self.assertNotIn('(global-name "com.apple.axserver")', gui)
        self.assertNotIn('com.apple.coreservices.appleevents', gui)
        self.assertNotIn('com.apple.hiservices-xpcservice', gui)
        self.assertNotIn('(allow process-info-setcontrol', gui)
        self.assertNotIn('(allow process-fork)', gui)

    def test_loopback_capability_is_listener_bound_not_a_port_list_or_receipt(self):
        private = self.root / '.earendel-tmp/test'
        self.assertNotIn('network-', self.workspace._policy(private, loopback=True))
        with self.assertRaises(WorkspaceError):
            self.workspace._lease_loopback_listener(ipv6=11434)
        lease = self.workspace._lease_loopback_listener()
        self.addCleanup(lease.close)
        self.assertGreaterEqual(lease.fileno(), 0)
        address, port = lease.listener.getsockname()
        self.assertEqual(address, '127.0.0.1')
        self.assertGreater(port, 0)
        policy = self.workspace._policy(private, loopback=True)
        self.assertIn('localhost:' + str(port), policy)
        self.assertNotIn('localhost:*', policy)
        self.assertNotIn('network-', self.workspace._policy(private))
        original = lease._endpoint
        lease._endpoint = ('127.0.0.1', port + 1)
        self.assertNotIn('network-', self.workspace._policy(private, loopback=True))
        lease._endpoint = original
        with socket.socket(socket.AF_INET6) as alternate:
            alternate.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            with self.assertRaises(OSError):
                alternate.bind(('::1', port))
        other = Workspace(Path(self.temp.name) / 'other')
        other._loopback_leases[lease._token] = lease
        self.assertNotIn('network-', other._policy(private, loopback=True))
        other._release_loopback_leases()
        self.assertGreaterEqual(lease.fileno(), 0)
        lease.listener.close()
        # A closed/reused FD must not revive an old capability.
        with socket.socket() as replacement:
            replacement.bind(('127.0.0.1', 0))
            self.assertNotIn('network-', self.workspace._policy(private, loopback=True))
        lease.close()
        next_lease = self.workspace._lease_loopback_listener()
        self.addCleanup(next_lease.close)
        self.workspace._running = True
        self.workspace._lease_cancel = asyncio.Event()
        try:
            lease.close()  # A delayed old cleanup must not cancel a new run.
            self.assertFalse(self.workspace._lease_cancel.is_set())
            self.assertEqual(len(self.workspace._lease_snapshot()), 1)
        finally:
            self.workspace._running = False
            self.workspace._lease_cancel = None


class StrayOutputs(unittest.TestCase):
    def test_nested_build_is_removed_and_the_listing_stays_strict(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'project'
            workspace = Workspace(root)
            workspace.write_file('tests/main.test.js', 'test')
            (root / 'tests' / 'build' / 'x').mkdir(parents=True)
            (root / 'tests' / 'build' / 'x' / 'data.json').write_text('{}')
            with self.assertRaises(WorkspaceError):
                workspace.list_files()
            outside = Path(temp) / 'outside'
            outside.mkdir()
            (root / 'src').mkdir()
            (root / 'src' / 'build').symlink_to(outside, target_is_directory=True)
            self.assertEqual(workspace.remove_stray_outputs(), ['tests/build'])
            self.assertTrue(outside.is_dir())  # a symlink is never followed or removed
            (root / 'src' / 'build').unlink()
            self.assertEqual([r['path'] for r in workspace.list_files()], ['tests/main.test.js'])


class ClosedAdmission(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-workspace-test-')
        self.addCleanup(self.temp.cleanup)
        self.workspace = Workspace(Path(self.temp.name) / 'project')

    async def test_unknown_profile_arguments_platform_and_missing_tools_fail_closed(self):
        for profile, timeout in [('sh', 1), ([], 1), ('rust_build', True), ('rust_build', float('nan'))]:
            value = await self.workspace.run(profile, timeout=timeout)
            self.assertFalse(value['ok'])
        with patch('developer_workspace.platform.system', return_value='Linux'):
            self.assertEqual((await self.workspace.admission())['reason'], 'sandbox_unavailable')
        self.workspace.write_file('main.js', '1+1')
        self.workspace._tools['node'] = None
        if platform.system() == 'Darwin':
            self.assertEqual((await self.workspace.run('node_check'))['reason'], 'missing_node')

    async def test_failed_probe_never_executes_source_and_recovers(self):
        self.workspace.write_file('main.py', 'raise RuntimeError("must not execute")')
        with patch.object(self.workspace, '_probe', AsyncMock(return_value=False)), \
             patch.object(self.workspace, '_execute', AsyncMock()) as execute:
            value = await self.workspace.run('python_check')
            self.assertEqual(value['reason'], 'sandbox_probe_failed')
            execute.assert_not_awaited()
        self.assertFalse(self.workspace._running)

    async def test_probe_cache_is_bound_to_all_actual_lease_fds_and_identity(self):
        private = self.workspace.root / '.earendel-tmp/cache'
        private.mkdir()
        output = {'ok': True, 'stdout': '{"read":true,"write":true,"external":true}\nFORK_DENIED\n'}
        with patch.object(self.workspace, '_execute', AsyncMock(return_value=output)) as execute:
            first = self.workspace._lease_loopback_listener()
            self.addCleanup(first.close)
            self.assertTrue(await self.workspace._probe(private, True, False))
            first_key = next(iter(self.workspace._probe_cache))
            self.assertEqual(first_key[-1], self.workspace._lease_snapshot())
            self.assertTrue(await self.workspace._probe(private, True, False))
            self.assertEqual(execute.await_count, 1)
            first.listener.close()
            self.assertTrue(await self.workspace._probe(private, True, False))
            self.assertEqual(execute.await_count, 2)
            first.close()
            self.assertEqual(self.workspace._probe_cache, set())
            second = self.workspace._lease_loopback_listener()
            self.addCleanup(second.close)
            self.assertTrue(await self.workspace._probe(private, True, False))
            self.assertEqual(execute.await_count, 3)
            self.assertNotEqual(next(iter(self.workspace._probe_cache)), first_key)
            third = self.workspace._lease_loopback_listener(ipv6=True)
            self.addCleanup(third.close)
            self.assertTrue(await self.workspace._probe(private, True, False))
            self.assertEqual(execute.await_count, 4)
            self.assertEqual(len(next(iter(self.workspace._probe_cache))[-1]), 2)
            third.close()
            self.assertTrue(await self.workspace._probe(private, True, False))
            self.assertEqual(execute.await_count, 5)
            self.assertEqual(len(next(iter(self.workspace._probe_cache))[-1]), 1)


@unittest.skipUnless(platform.system() == 'Darwin' and Path('/usr/bin/sandbox-exec').exists(), 'real macOS sandbox required')
class HostExecution(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-real-workspace-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'project'
        self.workspace = Workspace(self.root)

    def make_test_source(self, body):
        self.workspace.write_file('tests/test_case.py', 'import unittest\nclass Check(unittest.TestCase):\n def test_real(self):\n' +
                                  ''.join('  ' + line + '\n' for line in body.splitlines()))

    async def test_incomplete_source_zip_after_real_valid_build_and_failed_test_omits_artifacts(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        source = 'fn main(){}\n#[test] fn actual_failure(){assert_eq!(2+2,5);}\n'
        self.workspace.write_file('main.rs', source)
        built = await self.workspace.run('rust_build')
        self.assertTrue(built['ok'], built)
        self.assertIn('build/app', self.workspace._verified)
        checked = await self.workspace.run('rust_test')
        self.assertFalse(checked['ok'], checked)
        self.assertIn('actual_failure', checked['stdout'])
        self.assertIn('build/app', self.workspace._verified)
        verified = dict(self.workspace._verified)
        with zipfile.ZipFile(io.BytesIO(self.workspace.export_zip())) as archive:
            self.assertIn('build/app', archive.namelist())
        exported = self.workspace.export_source_zip('test_failed')
        with zipfile.ZipFile(io.BytesIO(exported['payload'])) as archive:
            self.assertEqual(archive.namelist(), ['sources/main.rs', 'earendel-report.json'])
            self.assertEqual(archive.read('sources/main.rs'), source.encode())
            report = json.loads(archive.read('earendel-report.json'))
            self.assertTrue(report['incomplete'])
            self.assertFalse(report['verified_build'])
            self.assertEqual(report['verification'], 'incomplete')
            self.assertEqual(report['sources'], exported['sources'])
        self.assertEqual(self.workspace._verified, verified)
        self.assertEqual(list((self.root / '.earendel-tmp').iterdir()), [])

    async def test_admission_real_denied_read_write_network_and_private_environment(self):
        value = await self.workspace.admission()
        self.assertTrue(value['ok'], value)
        self.assertFalse(value['gui_verified'])
        self.make_test_source('import os\nself.assertNotEqual(os.environ["HOME"], ' + repr(str(Path.home())) + ')\n'
                         'self.assertNotIn("EAR_TEST_SECRET", os.environ)\nself.assertEqual(os.environ["PYTHONNOUSERSITE"],"1")')
        with patch.dict(os.environ, {'EAR_TEST_SECRET': 'must stay outside'}):
            result = await self.workspace.run('python_test')
        self.assertTrue(result['ok'], result)
        self.assertEqual(list((self.root / '.earendel-tmp').iterdir()), [])

    async def test_backend_default_denies_loopback_outside_files_and_external_network(self):
        with tempfile.TemporaryDirectory(prefix='earendel-owned-canary-') as outside:
            target = Path(outside) / 'canary.txt'
            target.write_text('owned fixture')
            self.make_test_source('import socket,errno\n'
                'with self.assertRaises(OSError) as denied: open(' + repr(str(target)) + ').read()\n'
                'self.assertIn(denied.exception.errno,(errno.EPERM,errno.EACCES))\n'
                'server=socket.socket(); self.addCleanup(server.close)\n'
                'with self.assertRaises(OSError) as denied: server.bind(("127.0.0.1",0))\n'
                'self.assertIn(denied.exception.errno,(errno.EPERM,errno.EACCES))\n'
                'external=socket.socket(); self.addCleanup(external.close); external.settimeout(1)\n'
                'with self.assertRaises(OSError) as denied: external.connect(("1.1.1.1",443))\n'
                'self.assertIn(denied.exception.errno,(errno.EPERM,errno.EACCES))')
            result = await self.workspace.run('python_test')
            self.assertTrue(result['ok'], result)
            self.assertEqual(target.read_text(), 'owned fixture')

    async def test_host_leased_api_only_python_and_node_ipv4_ipv6(self):
        for ipv6 in (False, True):
            for runtime in ('python', 'node'):
                with self.subTest(ipv6=ipv6, runtime=runtime):
                    if runtime == 'node' and not self.workspace._node_isolation_supported:
                        self.skipTest('Node --test-isolation=none required')
                    family = socket.AF_INET6 if ipv6 else socket.AF_INET
                    address = '::1' if ipv6 else '127.0.0.1'
                    foreign = socket.socket(family)
                    self.addCleanup(foreign.close)
                    foreign.bind((address, 0)); foreign.listen(1)
                    foreign_port = foreign.getsockname()[1]
                    # First run has no host capability: even our own reachable
                    # canary must be denied without contacting any shared port.
                    self.make_test_source('import socket,errno\ns=socket.socket(' + str(family) + ')\nself.addCleanup(s.close)\n'
                        'with self.assertRaises(OSError) as e: s.connect((' + repr(address) + ',' + str(foreign_port) + '))\n'
                        'self.assertIn(e.exception.errno,(errno.EPERM,errno.EACCES))')
                    self.assertTrue((await self.workspace.run('python_test'))['ok'])
                    if runtime == 'node':
                        self.workspace.write_file('deny.test.cjs', 'const test=require("node:test"),assert=require("node:assert/strict"),net=require("node:net");\n'
                            'test("no lease denies loopback",async()=>{await new Promise((resolve,reject)=>{const s=net.createConnection({host:' + json.dumps(address) + ',port:' + str(foreign_port) + '});s.on("connect",()=>{s.destroy();reject(new Error("default allowed"))});s.on("error",e=>{try{assert.ok(["EPERM","EACCES"].includes(e.code));resolve()}catch(e){reject(e)}})});});')
                        self.assertTrue((await self.workspace.run('node_test', 'deny.test.cjs'))['ok'])
                    lease = self.workspace._lease_loopback_listener(ipv6=ipv6)
                    port = lease.listener.getsockname()[1]
                    received = []
                    def serve():
                        try:
                            lease.listener.settimeout(6)
                            conn, _ = lease.listener.accept()
                            with conn:
                                conn.settimeout(3)
                                received.append(conn.recv(64))
                                conn.sendall(b'OWNED_API_OK')
                        except OSError as error:
                            received.append(type(error).__name__)
                    worker = threading.Thread(target=serve, daemon=True)
                    worker.start()
                    if runtime == 'python':
                        self.make_test_source('import socket,errno\ns=socket.socket(' + str(family) + ')\nself.addCleanup(s.close)\n'
                            's.settimeout(3); s.connect((' + repr(address) + ',' + str(port) + ')); s.sendall(b"request"); self.assertEqual(s.recv(64),b"OWNED_API_OK")\n'
                            'other=socket.socket(' + str(family) + '); self.addCleanup(other.close)\n'
                            'with self.assertRaises(OSError) as e: other.connect((' + repr(address) + ',' + str(foreign_port) + '))\n'
                            'self.assertIn(e.exception.errno,(errno.EPERM,errno.EACCES))\n'
                            'udp=socket.socket(' + str(family) + ',socket.SOCK_DGRAM); self.addCleanup(udp.close)\n'
                            'with self.assertRaises(OSError) as e: udp.sendto(b"denied",(' + repr(address) + ',' + str(port) + '))\n'
                            'self.assertIn(e.exception.errno,(errno.EPERM,errno.EACCES))')
                        result = await self.workspace.run('python_test')
                    else:
                        self.workspace.write_file('api.test.cjs', 'const test=require("node:test"), assert=require("node:assert/strict"),net=require("node:net");\n'
                            'test("owned API only",async()=>{\n'
                            'await new Promise((resolve,reject)=>{const s=net.createConnection({host:' + json.dumps(address) + ',port:' + str(port) + '}); s.setTimeout(3000,()=>{s.destroy();reject(new Error("timeout"))}); s.on("error",reject); s.on("connect",()=>s.write("request")); s.on("data",d=>{try{assert.equal(d.toString(),"OWNED_API_OK");s.end();resolve()}catch(e){s.destroy();reject(e)}})});\n'
                            'await new Promise((resolve,reject)=>{const s=net.createConnection({host:' + json.dumps(address) + ',port:' + str(foreign_port) + '});s.on("connect",()=>{s.destroy();reject(new Error("foreign allowed"))});s.on("error",e=>{try{assert.ok(["EPERM","EACCES"].includes(e.code));resolve()}catch(e){reject(e)}})});});')
                        result = await self.workspace.run('node_test', 'api.test.cjs')
                    worker.join(timeout=1)
                    self.assertTrue(result['ok'], result)
                    self.assertEqual(received, [b'request'])
                    self.assertEqual(lease.fileno(), -1)
                    self.assertEqual(self.workspace._lease_snapshot(), ())
                    self.assertEqual(self.workspace._probe_cache, set())

    async def test_loopback_lease_revocation_stop_and_first_recovery(self):
        for stop_kind in ('lease', 'thread', 'event', 'task', 'before_start'):
            with self.subTest(stop_kind=stop_kind):
                lease = self.workspace._lease_loopback_listener()
                address, port = lease.listener.getsockname()
                ready = self.root / '.earendel-tmp/lease-ready'
                ready.unlink(missing_ok=True)
                self.make_test_source('import pathlib,time\npathlib.Path(".earendel-tmp/lease-ready").write_text("ready")\ntime.sleep(30)')
                cancel = asyncio.Event()
                if stop_kind == 'before_start':
                    cancel.set()
                    result = await self.workspace.run('python_test', cancel_event=cancel)
                    self.assertTrue(result['cancelled'])
                    self.assertFalse(ready.exists())
                    self.assertEqual(lease.fileno(), -1)
                    self.make_test_source('self.assertEqual(1+1,2)')
                    self.assertTrue((await self.workspace.run('python_test'))['ok'])
                    continue
                task = asyncio.create_task(self.workspace.run('python_test', cancel_event=cancel, timeout=8))
                for _ in range(200):
                    if ready.exists() or task.done(): break
                    await asyncio.sleep(.02)
                self.assertTrue(ready.exists())
                if stop_kind in ('lease', 'thread'):
                    if stop_kind == 'thread':
                        worker = threading.Thread(target=lease.close)
                        worker.start(); worker.join(timeout=1)
                        self.assertFalse(worker.is_alive())
                    else:
                        lease.close()
                    self.assertGreaterEqual(lease.fileno(), 0)
                    with socket.socket() as challenger:
                        with self.assertRaises(OSError): challenger.bind((address, port))
                elif stop_kind == 'event':
                    cancel.set()
                else:
                    task.cancel()
                if stop_kind == 'task':
                    with self.assertRaises(asyncio.CancelledError): await task
                else:
                    self.assertTrue((await task)['cancelled'])
                self.assertEqual(lease.fileno(), -1)
                self.assertFalse(self.workspace._running)
                self.assertEqual(self.workspace._lease_snapshot(), ())
                self.assertEqual(self.workspace._probe_cache, set())
                self.make_test_source('self.assertEqual(1+1,2)')
                self.assertTrue((await self.workspace.run('python_test'))['ok'])

    async def test_homebrew_variable_data_is_not_a_system_dependency_read(self):
        directory = Path('/opt/homebrew/var')
        if not directory.is_dir() or not os.access(directory, os.W_OK):
            self.skipTest('writable Homebrew var required for owned canary')
        with tempfile.TemporaryDirectory(prefix='earendel-owned-canary-', dir=directory) as outside:
            target = Path(outside) / 'owned.txt'
            target.write_text('controlled fixture')
            self.make_test_source('import errno\n'
                'with self.assertRaises(OSError) as denied: open(' + repr(str(target)) + ').read()\n'
                'self.assertIn(denied.exception.errno,(errno.EPERM,errno.EACCES))')
            result = await self.workspace.run('python_test')
            self.assertTrue(result['ok'], result)
            self.assertEqual(target.read_text(), 'controlled fixture')

    async def test_output_is_bounded_and_source_modification_fails(self):
        self.make_test_source('import sys\nprint("x"*200000,flush=True)\nsys.stdout.buffer.write(b"\\xff"*100000)')
        result = await self.workspace.run('python_test')
        self.assertTrue(result['ok'], result)
        self.assertLessEqual(len(result['stdout'].encode()), MAX_OUTPUT_BYTES)
        self.make_test_source('from pathlib import Path\nPath("tests/test_case.py").write_text("changed")')
        result = await self.workspace.run('python_test')
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'sources_changed')

    async def test_large_output_preserves_first_error_and_final_diagnostic_with_byte_count(self):
        start, end = 'EAR_FIRST_UNRESOLVED_IMPORT', 'EAR_FINAL_DIAGNOSTIC'
        payload = start + '\n' + 'x' * 100000 + '\n' + end
        self.make_test_source('import sys\npayload=' + repr(start + '\n') + '+"x"*100000+' + repr('\n' + end) +
                              '\nsys.stdout.write(payload);sys.stdout.flush()\nsys.stderr.write(payload);sys.stderr.flush()')
        result = await self.workspace.run('python_test')
        self.assertTrue(result['ok'], result)
        for channel in ('stdout', 'stderr'):
            text = result[channel]
            self.assertIn(start, text)
            self.assertIn(end, text)
            self.assertLessEqual(len(text.encode('utf-8')), MAX_OUTPUT_BYTES)
            match = re.search(r'\n\[\.\.\. (\d+) bytes omitted \.\.\.\]\n', text)
            self.assertIsNotNone(match)
            self.assertGreater(int(match.group(1)), 0)
            if channel == 'stdout':
                retained = text[:match.start()] + text[match.end():]
                self.assertEqual(len(payload.encode('utf-8')), len(retained.encode('utf-8')) + int(match.group(1)))

    async def test_timeout_cancel_and_following_success_clean_process_group(self):
        self.make_test_source('import time\ntime.sleep(60)')
        event = asyncio.Event()
        task = asyncio.create_task(self.workspace.run('python_test', timeout=15, cancel_event=event))
        await asyncio.sleep(.3)
        event.set()
        result = await task
        self.assertTrue(result['cancelled'], result)
        result = await self.workspace.run('python_test', timeout=.3)
        self.assertTrue(result['timed_out'], result)
        self.make_test_source('self.assertEqual(2+2,4)')
        self.assertTrue((await self.workspace.run('python_test'))['ok'])
        self.assertEqual(list((self.root / '.earendel-tmp').iterdir()), [])

    async def test_task_cancellation_cleans_private_state(self):
        self.make_test_source('import time\ntime.sleep(60)')
        await self.workspace.admission()
        task = asyncio.create_task(self.workspace.run('python_test'))
        await asyncio.sleep(.3)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self.workspace._running)
        self.assertEqual(list((self.root / '.earendel-tmp').iterdir()), [])
        self.make_test_source('self.assertTrue(True)')
        self.assertTrue((await self.workspace.run('python_test'))['ok'])

    async def test_stop_observed_real_rustc_group_then_first_build_test_export_succeeds(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        # Bounded, ordinary compiler work: no recursion, large allocation or dependencies.
        functions = ''.join(f'#[inline(never)]fn f{i}(v:u64)->u64{{v.rotate_left(7).wrapping_add({i})}}\n'
                            for i in range(1000))
        calls = ''.join(f'v=f{i}(v);' for i in range(1000))
        heavy = functions + 'fn main(){let mut v=1u64;' + calls + 'println!("{}",v);}'
        self.assertLess(len(heavy.encode()), MAX_FILE_BYTES)
        self.workspace.write_file('main.rs', heavy)
        self.assertTrue((await self.workspace.admission())['ok'])
        cancel = asyncio.Event()
        started = asyncio.Event()
        actual_spawn = asyncio.create_subprocess_exec
        compiler = None
        async def observe_spawn(*argv, **kwargs):
            nonlocal compiler
            process = await actual_spawn(*argv, **kwargs)
            if self.workspace._tools['rustc'] in argv and str(self.workspace.root / 'main.rs') in argv:
                compiler = process
                started.set()
            return process
        # Observation wraps the real process API; no fake compiler/argv/process/result.
        asyncio.create_subprocess_exec = observe_spawn
        task = asyncio.create_task(self.workspace.run('rust_build', timeout=30, cancel_event=cancel))
        observed = []
        descendants = []
        try:
            await asyncio.wait_for(started.wait(), 15)
            for _ in range(100):
                row = subprocess.run(['/bin/ps', '-p', str(compiler.pid), '-o', 'pid=,ppid=,pgid=,comm='],
                                     capture_output=True, timeout=2).stdout.decode().strip().split(None, 3)
                if len(row) == 4 and Path(row[3]).name == 'rustc':
                    observed = [int(row[0]), int(row[1]), int(row[2]), Path(row[3]).name]
                    break
                if task.done(): break
                await asyncio.sleep(.005)
            self.assertTrue(observed, 'real rustc process must be observed before Stop')
            self.assertEqual(observed[0], compiler.pid)
            self.assertEqual(observed[2], compiler.pid)
            children = subprocess.run(['/usr/bin/pgrep', '-P', str(compiler.pid)], capture_output=True, timeout=2)
            self.assertIn(children.returncode, (0, 1))
            for child in children.stdout.decode().split():
                row = subprocess.run(['/bin/ps', '-p', child, '-o', 'pid=,pgid=,comm='],
                                     capture_output=True, timeout=2).stdout.decode().strip().split(None, 2)
                if len(row) == 3:
                    descendants.append([int(row[0]), int(row[1]), Path(row[2]).name])
            cancel.set()
            result = await asyncio.wait_for(task, 10)
        finally:
            cancel.set()
            asyncio.create_subprocess_exec = actual_spawn
            if not task.done():
                await asyncio.wait_for(task, 10)
        self.assertTrue(result['cancelled'], result)
        self.assertFalse(result['ok'], result)
        self.assertFalse(result['timed_out'], result)
        self.assertFalse(any(row['kind'] == 'artifact' for row in result['artifacts']))
        self.assertEqual(self.workspace._verified, {})
        with self.assertRaises(ProcessLookupError): os.kill(compiler.pid, 0)
        for _ in range(100):
            group = subprocess.run(['/usr/bin/pgrep', '-g', str(compiler.pid)], capture_output=True, timeout=2)
            if group.returncode == 1: break
            self.assertEqual(group.returncode, 0)
            await asyncio.sleep(.02)
        self.assertEqual(group.returncode, 1, 'owned compiler process group must be empty')
        self.assertEqual(self.workspace.read_file('main.rs'), heavy)
        self.assertEqual(list((self.root / '.earendel-tmp').iterdir()), [])
        small = 'fn main(){println!("first recovery");}\n#[test] fn actual(){assert_eq!(2+2,4);}'
        self.workspace.write_file('main.rs', small)
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        self.assertTrue((await self.workspace.run('rust_test'))['ok'])
        with zipfile.ZipFile(io.BytesIO(self.workspace.export_zip())) as archive:
            self.assertEqual(archive.read('main.rs').decode(), small)
            self.assertEqual(hashlib.sha256(archive.read('build/app')).hexdigest(),
                             self.workspace._verified['build/app']['sha256'])
            self.assertEqual((archive.getinfo('build/app').external_attr >> 16) & 0o777, 0o755)
        print('COMPILER_STOP_EVIDENCE ' + json.dumps({'observed': observed, 'descendants': descendants,
              'cancelled': result['cancelled'], 'exit_code': result['exit_code'], 'group_empty': True,
              'source_bytes': len(heavy.encode()), 'following_build_test_zip': True}))

    async def test_session_escape_does_not_survive_the_run(self):
        # M1.4: test profiles may start children (code that calls ffmpeg must be testable), so
        # the guarantee is no longer "spawn denied" but "nothing outlives the run, no hang".
        # Unique per run: self.root.name is always 'project', so with concurrent check.sh runs (other sessions)
        # pgrep found another run's child before that run's own sweep, and killed it (3 runs in parallel: 22/30
        # false failures, 2026-10-26); the sweep itself saw and killed its child in 30/30 loaded runs.
        marker = 'earendel-escape-' + uuid.uuid4().hex
        self.make_test_source('import subprocess,sys\n'
            f'subprocess.Popen([sys.executable,"-I","-B","-c","import time;time.sleep(60) # {marker}"],start_new_session=True)')
        started = time.monotonic()
        result = await self.workspace.run('python_test', timeout=20)
        self.assertTrue(result['ok'], result)
        self.assertLess(time.monotonic() - started, 15)
        await asyncio.sleep(.5)
        survivors = subprocess.run(['pgrep', '-f', marker], capture_output=True, text=True).stdout.split()
        for pid in survivors:
            os.kill(int(pid), signal.SIGKILL)
        self.assertEqual(survivors, [])

    async def test_node_detached_child_does_not_survive_the_run(self):
        if not self.workspace._tools['node'] or not self.workspace._node_isolation_supported:
            self.skipTest('Node test-isolation=none required')
        self.workspace.write_file('escape.test.cjs', '''const test=require('node:test');
const {spawn}=require('node:child_process');
test('detached child',()=>{
 const child=spawn(process.execPath,['-e','setTimeout(()=>require("node:fs").writeFileSync("build/escaped-node.txt","owned probe"),1500)'],{detached:true,stdio:'ignore'});
 child.unref();
});\n''')
        result = await self.workspace.run('node_test', timeout=20)
        self.assertTrue(result['ok'], result)
        await asyncio.sleep(2.5)
        self.assertFalse((self.root / 'build/escaped-node.txt').exists())

    def test_command_arguments_stay_inside_the_project(self):
        ws = self.workspace
        self.assertEqual(ws.command_argv(['python3', '-c', 'print(1)'])[1:3], ['-I', '-B'])
        for argv in (['bash', '-c', 'id'], ['sh'], ['/opt/homebrew/bin/ffmpeg'], ['ffmpeg', '-i', '/etc/hosts'],
                     ['ffmpeg', '-i', '../outside.mp4'], ['ffmpeg', '-i', 'http://example.com/a.mp4'],
                     ['ffmpeg', '-i', 'file:/etc/hosts'], ['ffmpeg', '-i', '~/Movies/a.mov'], [], 'ffmpeg -version',
                     ['ffmpeg', 'x' * 5000], ['ffmpeg', 'a\x00b']):
            with self.subTest(argv=argv), self.assertRaises(WorkspaceError):
                ws.command_argv(argv)
        self.assertEqual(ws.command_argv(['ffmpeg', '-vf', 'scale=320:-1,fps=1/2', 'build/out.mp4'])[1:],
                         ['-vf', 'scale=320:-1,fps=1/2', 'build/out.mp4'])

    async def test_missing_tool_and_package_install_are_reported_honestly(self):
        with patch.dict(self.workspace._tools, {'ffmpeg': None}):
            result = await self.workspace.run_command(['ffmpeg', '-version'])
            self.assertEqual(result['reason'], 'missing_ffmpeg')
            self.assertFalse(result['commands']['ffmpeg'])
            self.assertFalse(self.workspace.commands()['commands']['ffmpeg'])
        stub = self.workspace.install_package('numpy', 'pip')
        self.assertEqual((stub['ok'], stub['reason']), (False, 'package_mirror_unavailable'))
        self.assertIn('M2', stub['detail'])
        self.assertEqual(self.workspace.commands()['package_install'], 'unavailable_until_local_mirror')

    async def test_media_commands_run_in_the_sandbox_and_write_only_build(self):
        if not (self.workspace._tools['ffmpeg'] and self.workspace._tools['ffprobe']):
            self.skipTest('ffmpeg and ffprobe required')
        made = await self.workspace.run_command(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                                                 'testsrc2=size=160x120:rate=10:duration=2', '-y', 'build/clip.mp4'], timeout=60)
        self.assertTrue(made['ok'], made)
        probe = await self.workspace.run_command(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                                  '-of', 'csv=p=0', 'build/clip.mp4'], timeout=30)
        self.assertTrue(probe['ok'], probe)
        self.assertAlmostEqual(float(probe['stdout']), 2.0, delta=0.2)
        outside = await self.workspace.run_command(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=duration=1',
                                                    '-y', 'clip.mp4'], timeout=30)
        self.assertFalse(outside['ok'])
        self.assertFalse((self.root / 'clip.mp4').exists())
        network = await self.workspace.run_command(['python3', '-c', 'import socket;s=socket.socket();s.settimeout(2);'
                                                    's.connect(("1.1.1.1",443))'], timeout=20)
        self.assertFalse(network['ok'])
        self.assertIn('PermissionError', network['stderr'])
        self.assertEqual([row['path'] for row in self.workspace.list_files()], [])

    async def test_a_group_left_with_only_zombies_is_already_gone(self):
        # 2026-10-27: Darwin answers killpg with EPERM, not ESRCH, when no member can be signalled:
        # a group of zombies (made here, deterministic) or, under load, an already empty group for a
        # while after its leader was reaped. The run's final killpg met the latter and the finished
        # command came back as process_unavailable (9/30 runs under all-core load).
        # Wait until ps shows the never-reaped child as a zombie ('Z'): os.waitid with WNOWAIT would
        # do it, but macOS Python has waitid only from 3.13 and the app bundles 3.12.
        code = ('import os,subprocess,sys,time\n'
                'child=os.fork()\n'
                'if child==0: os._exit(0)\n'
                'deadline=time.monotonic()+20\n'
                'while not subprocess.run(["/bin/ps","-o","stat=","-p",str(child)],capture_output=True,text=True)'
                '.stdout.strip().startswith("Z"):\n'
                ' if time.monotonic()>deadline: print("no zombie",flush=True); sys.exit(1)\n'
                ' time.sleep(0.01)\n'
                'os.setpgid(0,int(sys.argv[1]))\n'     # leave the group: only the zombie remains in it
                'print("ready",flush=True); sys.stdin.read()')
        holder = await asyncio.create_subprocess_exec(sys.executable, '-I', '-c', code, str(os.getpgid(0)),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, process_group=0)
        try:
            self.assertEqual((await holder.stdout.readline()).strip(), b'ready')
            with self.assertRaises(PermissionError):  # the platform behaviour this guards against
                os.killpg(holder.pid, signal.SIGKILL)
            developer_workspace._kill_group(holder.pid)
            developer_workspace._kill_group(2 ** 22 + 12345)  # no such group: also nothing to do
        finally:
            holder.stdin.close()
            await holder.wait()

    async def test_a_command_whose_group_answers_eperm_still_reports_its_result(self):
        # The final killpg runs after the program has exited: Darwin's EPERM for a group of
        # zombies there means nothing is left to kill, not that the command could not start.
        def zombie_group(pid, sig):
            raise PermissionError(1, 'Operation not permitted')
        with patch.object(developer_workspace.os, 'killpg', zombie_group):
            result = await self.workspace.run_shell('echo hi')
        self.assertEqual((result['ok'], result['stdout'], result.get('reason')), (True, 'hi\n', None), result)

    async def test_shell_runs_pipes_and_writes_only_build(self):
        # 2026-10-24: 28 ordinary terminal commands (mkdir, cat, ls, PORT=… node …) were refused
        # in 32 saved jobs, each costing a model turn. A real /bin/sh in the same sandbox.
        self.workspace.write_file('a.txt', 'one\ntwo\nthree\n')
        piped = await self.workspace.run_shell('cat a.txt | grep t | wc -l')
        self.assertTrue(piped['ok'], piped)
        self.assertEqual(piped['stdout'].strip(), '2')
        made = await self.workspace.run_shell('mkdir -p build/out && sort a.txt > build/out/sorted.txt && ls build/out')
        self.assertTrue(made['ok'], made)
        self.assertEqual((self.root / 'build/out/sorted.txt').read_text(), 'one\nthree\ntwo\n')
        variable = await self.workspace.run_shell('PORT=8080 python3 -c "import os; print(os.environ[\'PORT\'])"')
        self.assertEqual((variable['ok'], variable['stdout'].strip()), (True, '8080'), variable)
        for script in ('echo bad > b.txt', "sed -i '' s/one/ONE/ a.txt", 'mv a.txt build/a.txt', 'rm a.txt'):
            with self.subTest(script=script):
                refused = await self.workspace.run_shell(script)
                self.assertFalse(refused['ok'], refused)
                self.assertIn('operation not permitted', refused['stderr'].lower())
        self.assertFalse((self.root / 'b.txt').exists())
        self.assertEqual(self.workspace.read_file('a.txt'), 'one\ntwo\nthree\n')
        self.assertEqual([row['path'] for row in self.workspace.list_files()], ['a.txt'])
        self.assertEqual(list((self.root / '.earendel-tmp').iterdir()), [])
        self.assertEqual([p.name for p in (self.root / '.earendel').iterdir() if p.name.startswith('bin-')], [])

    async def test_shell_cannot_read_or_write_outside_the_workspace_or_reach_the_network(self):
        # Owned canaries next to the project, never the person's files.
        outside = Path(self.temp.name) / 'canary'
        outside.mkdir()
        (outside / 'secret.txt').write_text('controlled canary')
        for script in (f'cat {outside}/secret.txt', 'cat ../canary/secret.txt', f'ls {outside}',
                       f'grep -r canary {self.temp.name}', 'cd .. && cat canary/secret.txt'):
            with self.subTest(script=script):
                result = await self.workspace.run_shell(script)
                self.assertFalse(result['ok'], result)
                self.assertNotIn('controlled canary', result['stdout'])
        for script in (f'echo bad > {outside}/written.txt', f'cp /dev/null {outside}/copied.txt',
                       f'mkdir {outside}/made'):
            with self.subTest(script=script):
                self.assertFalse((await self.workspace.run_shell(script))['ok'])
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ['secret.txt'])
        network = await self.workspace.run_shell(
            'echo x | python3 -c "import socket;s=socket.socket();s.settimeout(2);s.connect((\'1.1.1.1\',443))"')
        self.assertFalse(network['ok'])
        self.assertIn('PermissionError', network['stderr'])

    async def test_shell_refuses_programs_that_act_on_the_mac_and_says_what_is_available(self):
        for script in ('echo hi | pbcopy', "osascript -e 'display notification \"x\"'", 'open .',
                       '/usr/bin/osascript -e 1', 'curl http://example.com', 'bash -c id'):
            with self.subTest(script=script):
                refused = await self.workspace.run_shell(script)
                self.assertFalse(refused['ok'], refused)
                self.assertEqual(refused['reason'], 'command_not_allowed')
                self.assertIn('grep', refused['commands'])
                self.assertIn('python3', refused['commands'])
                for name in ('pbcopy', 'osascript', 'open', 'curl'):
                    self.assertNotIn(name, refused['commands'])
        # A copy of the program under build/ may start, but cannot reach another app.
        copied = await self.workspace.run_shell(
            "cp /usr/bin/osascript build/o && build/o -e 'tell application \"Finder\" to get name of startup disk'")
        self.assertFalse(copied['ok'], copied)
        self.assertNotIn('Macintosh', copied['stdout'])

    async def test_shell_here_documents_work_without_writing_tmp(self):
        # 2026-10-25 bench: macOS /bin/sh (bash 3.2) writes here-documents to /tmp whatever TMPDIR
        # says, so every `cat <<'EOF'` Arc wrote failed with "cannot create temp file".
        written = await self.workspace.run_shell("cat > build/in.txt <<'EOF'\nb\na\nEOF\nsort build/in.txt")
        self.assertEqual((written['ok'], written['stdout']), (True, 'a\nb\n'), written)
        python = await self.workspace.run_shell("python3 - <<'EOF'\nprint(6 * 7)\nEOF")
        self.assertEqual(python['stdout'].strip(), '42', python)
        tests = await self.workspace.run_shell('[[ -f build/in.txt ]] && echo yes')
        self.assertEqual(tests['stdout'].strip(), 'yes', tests)

    async def test_shell_expands_globs_and_sh_is_the_same_shell(self):
        # Claude inside Earendel, run 1b: `for f in build/input-variants/blank-lines/*` did not match a
        # file ls listed (-f after --emulate sh is sh's noglob), and `sh -c "$c"` found no sh.
        made = await self.workspace.run_shell('mkdir -p build/v && echo a > build/v/x.csv && echo b > build/v/y.csv')
        self.assertTrue(made['ok'], made)
        globbed = await self.workspace.run_shell('for f in build/v/*.csv; do cat "$f"; done')
        self.assertEqual((globbed['ok'], globbed['stdout']), (True, 'a\nb\n'), globbed)
        nested = await self.workspace.run_shell('sh -c "echo inner; ls build/v/*"')
        self.assertEqual((nested['ok'], nested['stdout']), (True, 'inner\nbuild/v/x.csv\nbuild/v/y.csv\n'), nested)
        self.assertIn('sh', self.workspace.shell_programs())

    async def test_shell_input_is_validated(self):
        for script in ('', 'x' * 9000, 'echo a\x00b', None, ['ls']):
            with self.subTest(script=script):
                self.assertEqual((await self.workspace.run_shell(script))['reason'], 'invalid_command')

    async def test_shell_leftovers_are_swept(self):
        # A Unix tool started in a new session by sandboxed code leaves the process group; it
        # must not keep running or hold the output pipes.
        started = time.monotonic()
        result = await self.workspace.run_shell(
            'python3 -c "import subprocess; subprocess.Popen([\'sleep\', \'61.4173\'], start_new_session=True)"; echo done',
            timeout=30)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(result['stdout'].strip(), 'done', result)
        # Only this test's own sleeper: another program on the Mac may loop on `sleep 60` (2026-10-25).
        listing = subprocess.run(['/bin/ps', '-axo', 'command'], capture_output=True, text=True).stdout
        self.assertNotIn('sleep 61.4173', [line.strip() for line in listing.splitlines()])

    async def test_tests_may_call_ffmpeg_as_a_child(self):
        if not (self.workspace._tools['ffmpeg'] and self.workspace._tools['ffprobe']):
            self.skipTest('ffmpeg and ffprobe required')
        self.make_test_source('import json,os,subprocess,tempfile\n'
            'out=os.path.join(tempfile.mkdtemp(),"a.mp4")\n'
            'subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=160x120:rate=10:duration=1","-y",out],check=True)\n'
            'info=json.loads(subprocess.run(["ffprobe","-v","error","-show_format","-of","json",out],capture_output=True,check=True).stdout)\n'
            'self.assertGreater(float(info["format"]["duration"]),0.5)')
        result = await self.workspace.run('python_test', timeout=60)
        self.assertTrue(result['ok'], result)

    async def test_sweep_never_kills_unsandboxed_processes_of_the_person(self):
        # A Python started by the person in the project folder (not sandboxed) survives; a
        # sandboxed one from the same folder is a leftover and is killed.
        marker = 'earendel-sweep-' + self.root.name
        script = f'import time; time.sleep(30) # {marker}'
        person = subprocess.Popen([self.workspace._tools['python'], '-c', script + ' person'], cwd=self.root)
        boxed = subprocess.Popen(['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)',
                                  self.workspace._tools['python'], '-c', script + ' boxed'], cwd=self.root,
                                 start_new_session=True)
        self.addCleanup(lambda: [p.kill() for p in (person, boxed) if p.poll() is None])
        await asyncio.sleep(.5)
        killed = self.workspace._sweep()
        await asyncio.sleep(.3)
        self.assertIsNone(person.poll())
        self.assertIsNotNone(boxed.poll())
        self.assertNotIn(person.pid, killed)

    async def test_sweep_reads_working_directories_without_lsof(self):
        # 2026-10-24: lsof over every process of the user took 0.38 s of the 0.47 s each
        # sandboxed command cost. libproc reads the same directories in milliseconds.
        marker = 'earendel-sweep-' + self.root.name
        boxed = subprocess.Popen(['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)',
                                  self.workspace._tools['python'], '-c', f'import time; time.sleep(30) # {marker}'],
                                 cwd=self.root, start_new_session=True)
        self.addCleanup(lambda: boxed.kill() if boxed.poll() is None else None)
        await asyncio.sleep(.5)
        listing = subprocess.run(['/usr/sbin/lsof', '-nP', '-a', '-d', 'cwd', '-p', str(boxed.pid), '-Fpn'],
                                 capture_output=True).stdout.decode()
        self.assertIn('n' + str(self.workspace.root), listing.splitlines())
        self.assertEqual(developer_workspace._working_directories()[boxed.pid], str(self.workspace.root))
        real_run, programs = subprocess.run, []
        def recording(argv, *args, **kwargs):
            programs.append(argv[0])
            return real_run(argv, *args, **kwargs)
        with patch.object(developer_workspace.subprocess, 'run', recording):
            killed = self.workspace._sweep()
        await asyncio.sleep(.3)
        self.assertIsNotNone(boxed.poll())
        self.assertIn(boxed.pid, killed)
        self.assertNotIn('/usr/sbin/lsof', programs)

    async def test_sweep_falls_back_to_lsof_without_libproc(self):
        marker = 'earendel-sweep-' + self.root.name
        boxed = subprocess.Popen(['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)',
                                  self.workspace._tools['python'], '-c', f'import time; time.sleep(30) # {marker}'],
                                 cwd=self.root, start_new_session=True)
        self.addCleanup(lambda: boxed.kill() if boxed.poll() is None else None)
        await asyncio.sleep(.5)
        with patch.object(developer_workspace, '_working_directories', return_value=None):
            killed = self.workspace._sweep()
        await asyncio.sleep(.3)
        self.assertIn(boxed.pid, killed)

    async def test_rust_detached_child_does_not_survive_the_run(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc required')
        self.workspace.write_file('main.rs', '''fn main(){
 if std::env::args().nth(1).as_deref()==Some("owned-child"){
  std::thread::sleep(std::time::Duration::from_millis(1500));
  std::fs::write("build/escaped-rust.txt","owned probe").unwrap();return;
 }
 std::process::Command::new(std::env::current_exe().unwrap()).arg("owned-child")
  .stdin(std::process::Stdio::null()).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null())
  .spawn().expect("children are allowed in launch_cli");
 println!("SPAWNED");
}\n''')
        result = await self.workspace.run('rust_build')
        self.assertTrue(result['ok'], result)
        result = await self.workspace.run('launch_cli', timeout=10)
        self.assertTrue(result['ok'], result)
        self.assertIn('SPAWNED', result['stdout'])
        await asyncio.sleep(2.5)
        self.assertFalse((self.root / 'build/escaped-rust.txt').exists())

    async def test_compiler_setcontrol_does_not_block_setsid_and_cargo_is_closed(self):
        # Empirical macOS limitation: setcontrol is NOT a setsid prohibition.
        private = self.root / '.earendel-tmp' / 'owned-compiler-probe'
        private.mkdir()
        code = ('import subprocess,sys; p=subprocess.run([sys.executable,"-I","-B","-c",'
                '"import os;print(os.getsid(0)==os.getpid())"],start_new_session=True,check=True)')
        result = await self.workspace._execute([self.workspace._tools['python'], '-I', '-B', '-c', code],
            self.workspace._policy(private, compiler=True), private, 5)
        self.assertTrue(result['ok'], result)
        self.assertIn('True', result['stdout'])
        for profile in ('cargo_build', 'cargo_test'):
            result = await self.workspace.run(profile)
            self.assertFalse(result['ok'])
            self.assertEqual(result['reason'], 'cargo_disabled_untrusted_build_scripts')

    async def test_packaged_app_is_copied_to_desktop_under_a_free_name(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        with tempfile.TemporaryDirectory() as desktop:
            with self.assertRaises(WorkspaceError):
                self.workspace.copy_app_to(desktop)
            self.workspace.write_file('main.rs', 'fn main(){println!("desktop");}\n')
            self.assertTrue((await self.workspace.run('rust_build'))['ok'])
            self.workspace.package_app('Progetto')
            (Path(desktop) / 'Progetto.app').mkdir()
            copied = self.workspace.copy_app_to(desktop, 'Progetto')
            self.assertEqual(copied, Path(desktop) / 'Progetto 2.app')
            self.assertTrue(os.access(copied / 'Contents/MacOS/Progetto', os.X_OK))
            self.assertEqual(subprocess.run(['/usr/bin/codesign', '--verify', '--strict', str(copied)]).returncode, 0)
            self.assertEqual(list((Path(desktop) / 'Progetto.app').iterdir()), [])
            with self.assertRaises(WorkspaceError):
                self.workspace.copy_app_to(Path(desktop) / 'missing')

    async def test_actual_rust_compile_test_launch_package_zip_and_tamper(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        self.workspace.write_file('main.rs', 'fn main(){println!("real executable");}\n#[test] fn arithmetic(){assert_eq!(2+2,4);}\n')
        result = await self.workspace.run('rust_test')
        self.assertTrue(result['ok'], result)
        result = await self.workspace.run('rust_build')
        self.assertTrue(result['ok'], result)
        result = await self.workspace.run('launch_cli')
        self.assertTrue(result['ok'], result)
        self.assertIn('real executable', result['stdout'])
        packaged = self.workspace.package_app('Progetto')
        self.assertGreater(packaged['bytes'], 10000)
        self.assertEqual(self.workspace.package_app('Progetto'), packaged)
        self.assertEqual(self.workspace._commands('launch_gui', '')[0], [[str(self.workspace.root / packaged['executable'])]])
        self.assertEqual(self.workspace._commands('launch_cli', '')[0], [[str(self.workspace.root / 'build/app')]])
        gui_launch = await self.workspace.run('launch_gui')
        self.assertTrue(gui_launch['ok'], gui_launch)
        self.assertIn('real executable', gui_launch['stdout'])
        with zipfile.ZipFile(io.BytesIO(self.workspace.export_zip())) as archive:
            info = plistlib.loads(archive.read('build/Progetto.app/Contents/Info.plist'))
            self.assertEqual(info['CFBundleExecutable'], 'Progetto')
            binary = archive.read(packaged['executable'])
            self.assertNotEqual(binary, (self.root / 'build/app').read_bytes())
            signature = subprocess.run(['/usr/bin/codesign', '-dv', '--verbose=2',
                                        str(self.root / packaged['path'])], capture_output=True, timeout=10)
            self.assertIn(('Identifier=' + info['CFBundleIdentifier'] + '\n').encode(), signature.stderr)
            self.assertIn(b'Info.plist entries=', signature.stderr)
            self.assertEqual(subprocess.run(['/usr/bin/codesign', '--verify', '--strict',
                str(self.root / packaged['path'])], capture_output=True, timeout=10).returncode, 0)
            self.assertEqual((archive.getinfo(packaged['executable']).external_attr >> 16) & 0o777, 0o755)
            self.assertEqual((archive.getinfo('build/Progetto.app/Contents/Info.plist').external_attr >> 16) & 0o777, 0o644)
            self.assertEqual((archive.getinfo('build/Progetto.app/Contents/_CodeSignature/CodeResources').external_attr >> 16) & 0o777, 0o644)
        extra = self.root / 'build/Progetto.app/Contents/unverified'
        extra.write_text('unverified')
        with self.assertRaisesRegex(WorkspaceError, 'unverified_app_content'):
            self.workspace.package_app()
        extra.unlink()
        info_path = self.root / 'build/Progetto.app/Contents/Info.plist'
        previous_info = info_path.read_bytes()
        info_path.write_bytes(b'changed')
        with patch.object(self.workspace, '_execute', AsyncMock()) as execute:
            result = await self.workspace.run('launch_gui')
            self.assertFalse(result['ok'])
            self.assertEqual(result['reason'], 'artifact_changed')
            execute.assert_not_awaited()
        info_path.write_bytes(previous_info)
        (self.root / packaged['executable']).write_bytes(b'changed')
        with self.assertRaisesRegex(WorkspaceError, 'artifact_changed'):
            self.workspace.export_zip()

    async def test_bundle_seal_tamper_modes_extras_and_stale_build_are_denied_before_launch(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        self.workspace.write_file('main.rs', 'fn main(){}')
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        package = self.workspace.package_app()
        for row in package['files']:
            path = self.root / row['path']
            before = path.read_bytes()
            path.write_bytes(b'tampered')
            with patch.object(self.workspace, '_execute', AsyncMock()) as execute:
                result = await self.workspace.run('launch_gui')
                self.assertEqual(result['reason'], 'artifact_changed')
                execute.assert_not_awaited()
            with self.assertRaisesRegex(WorkspaceError, 'artifact_changed'):
                self.workspace.package_app()
            path.write_bytes(before)
            original_mode = stat.S_IMODE(path.stat().st_mode)
            path.chmod(0o777)
            with self.assertRaisesRegex(WorkspaceError, 'artifact_changed'):
                self.workspace._commands('launch_gui', '')
            path.chmod(original_mode)
        extra = self.root / package['path'] / 'Contents/_CodeSignature/unverified'
        extra.write_text('unverified')
        with self.assertRaisesRegex(WorkspaceError, 'unverified_app_content'):
            self.workspace._commands('launch_gui', '')
        extra.unlink()
        self.workspace.write_file('main.rs', 'fn main(){println!("new build");}')
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        self.assertFalse(any('.app/' in row['path'] for row in self.workspace.artifacts()))
        with self.assertRaisesRegex(WorkspaceError, 'unverified_artifact|stale_app_bundle'):
            self.workspace._commands('launch_gui', '')
        updated = self.workspace.package_app()
        self.assertNotEqual(package['sha256'], updated['sha256'])
        self.workspace.write_file('main.rs', 'fn main(){println!("third build");}')
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        resources = self.root / package['path'] / 'Contents/_CodeSignature/CodeResources'
        resources.write_bytes(b'retired seal tampered')
        with self.assertRaisesRegex(WorkspaceError, 'artifact_changed'):
            self.workspace.package_app()
        self.assertEqual(resources.read_bytes(), b'retired seal tampered')

    async def test_failed_signing_or_verification_keeps_previous_sealed_bundle(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        self.workspace.write_file('main.rs', 'fn main(){}')
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        package = self.workspace.package_app()
        previous = self.workspace.artifacts()
        real_run = subprocess.run
        for failing_call in (1, 2):
            calls = []
            def signing(argv, **kwargs):
                self.assertEqual(argv[0], '/usr/bin/codesign')
                self.assertEqual(set(kwargs['env']), {'PATH', 'HOME', 'TMPDIR'})
                self.assertTrue(Path(kwargs['env']['HOME']).is_relative_to(self.workspace.root / '.earendel-tmp'))
                self.assertNotIn('shell', kwargs)
                calls.append(argv)
                if len(calls) == failing_call:
                    return subprocess.CompletedProcess(argv, 1)
                return real_run(argv, **kwargs)
            with patch('developer_workspace.subprocess.run', side_effect=signing):
                with self.assertRaisesRegex(WorkspaceError, 'app_signing_failed'):
                    self.workspace.package_app()
            self.assertEqual(self.workspace.artifacts(), previous)
            self.assertEqual(self.workspace._commands('launch_gui', '')[0],
                             [[str(self.workspace.root / package['executable'])]])
            self.assertFalse(any((self.root / '.earendel-tmp').iterdir()))

    async def test_new_workspace_rebuild_repackages_without_trusting_retired_executable(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        self.workspace.write_file('main.rs', 'fn main(){}')
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        old = self.workspace.package_app()
        reopened = Workspace(self.root)
        self.assertEqual(reopened.read_file('main.rs'), 'fn main(){}')
        self.assertEqual(reopened._verified, {})
        self.assertFalse(any(row['kind'] == 'artifact' for row in reopened.artifacts()))
        with self.assertRaisesRegex(WorkspaceError, 'unverified_artifact'):
            reopened._commands('launch_gui', '')
        reopened.write_file('main.rs', 'fn main(){println!("next turn");}')
        self.assertTrue((await reopened.run('rust_build'))['ok'])
        with self.assertRaisesRegex(WorkspaceError, 'unverified_artifact'):
            reopened._commands('launch_gui', '')
        new = reopened.package_app()
        self.assertNotEqual(old['sha256'], new['sha256'])
        self.assertEqual(reopened._commands('launch_gui', '')[0], [[str(reopened.root / new['executable'])]])
        with zipfile.ZipFile(io.BytesIO(reopened.export_zip())) as archive:
            self.assertNotIn('.earendel/app-seals.json', archive.namelist())
        # Another process may replace only the exact previous seal, never tampered bytes.
        again = Workspace(self.root)
        self.assertTrue((await again.run('rust_build'))['ok'])
        seal = self.root / new['path'] / 'Contents/_CodeSignature/CodeResources'
        seal.write_bytes(b'changed retired seal')
        with self.assertRaisesRegex(WorkspaceError, 'artifact_changed'):
            again.package_app()
        self.assertEqual(seal.read_bytes(), b'changed retired seal')

    async def test_gui_launchservices_cannot_launch_owned_external_or_readable_canary(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        marker = Path(self.temp.name) / 'owned-ls-marker'
        canary = Workspace(Path(self.temp.name) / 'owned-canary-build')
        canary.write_file('main.rs', 'fn main(){std::fs::write(' + json.dumps(str(marker)) + ',b"owned").unwrap();}')
        self.assertTrue((await canary.run('rust_build'))['ok'])
        package = canary.package_app('OwnedLSCanary')
        external = Path(self.temp.name) / 'external/OwnedLSCanary.app'
        external.parent.mkdir()
        shutil.copytree(canary.root / package['path'], external)
        info = external / 'Contents/Info.plist'
        data = plistlib.loads(info.read_bytes())
        data['LSBackgroundOnly'] = True  # The positive control never creates UI.
        info.write_bytes(plistlib.dumps(data))
        self.assertEqual(subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(external)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15).returncode, 0)
        self.assertEqual(subprocess.run(['/usr/bin/codesign', '--verify', '--strict', str(external)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode, 0)
        readable = self.workspace.root / 'build/OwnedLSCanary.app'
        shutil.copytree(external, readable)
        source = r'''use std::ffi::c_void;
#[link(name="CoreFoundation",kind="framework")] extern "C"{fn CFURLCreateFromFileSystemRepresentation(a:*const c_void,p:*const u8,n:isize,d:bool)->*const c_void;fn CFRelease(o:*const c_void);}
#[link(name="CoreServices",kind="framework")] extern "C"{fn LSOpenCFURLRef(u:*const c_void,o:*mut *const c_void)->i32;}
fn main(){for path in TARGETS{unsafe{let u=CFURLCreateFromFileSystemRepresentation(std::ptr::null(),path.as_ptr(),path.len() as isize,true);let mut out=std::ptr::null();println!("LS {}",LSOpenCFURLRef(u,&mut out));if !out.is_null(){CFRelease(out)}CFRelease(u);}}}
'''.replace('TARGETS', '[' + json.dumps(str(external)) + ',' + json.dumps(str(readable)) + ']')
        self.workspace.write_file('main.rs', source)
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        self.workspace.package_app('OwnedLSCaller')
        denied = await self.workspace.run('launch_gui', timeout=15)
        self.assertTrue(denied['ok'], denied)
        self.assertEqual(denied['stdout'].splitlines(), ['LS -10661', 'LS -10661'])
        await asyncio.sleep(.1)
        self.assertFalse(marker.exists())
        # Same sealed targets and same LS API must work in the trusted positive control.
        cf = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        ls = ctypes.CDLL('/System/Library/Frameworks/CoreServices.framework/CoreServices')
        cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]
        cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        ls.LSOpenCFURLRef.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        ls.LSOpenCFURLRef.restype = ctypes.c_int32
        for target in (external, readable):
            raw = str(target).encode()
            url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), True)
            launched = ctypes.c_void_p()
            try:
                self.assertEqual(ls.LSOpenCFURLRef(url, ctypes.byref(launched)), 0)
                for _ in range(50):
                    if marker.exists(): break
                    await asyncio.sleep(.1)
                self.assertEqual(marker.read_bytes(), b'owned')
                marker.unlink()
            finally:
                if launched.value: cf.CFRelease(launched)
                cf.CFRelease(url)

    async def test_generated_code_cannot_rewrite_unlink_or_move_protected_receipt(self):
        receipt = self.workspace.root / '.earendel/app-seals.json'
        receipt.write_bytes(b'owned protected receipt')
        self.workspace.write_file('tests/test_receipt.py', '''import errno,os,pathlib,unittest
class Receipt(unittest.TestCase):
 def test_protected(self):
  path=pathlib.Path('.earendel/app-seals.json')
  self.assertEqual(path.read_bytes(),b'owned protected receipt')
  for operation in (lambda:path.write_bytes(b'changed'),lambda:path.unlink(),
                    lambda:os.rename('.earendel','build/moved-receipts')):
   with self.assertRaises(OSError) as caught:operation()
   self.assertIn(caught.exception.errno,(errno.EPERM,errno.EACCES))
''')
        result = await self.workspace.run('python_test', 'tests')
        self.assertTrue(result['ok'], result)
        self.assertEqual(receipt.read_bytes(), b'owned protected receipt')
        self.assertFalse((self.root / 'build/moved-receipts').exists())

    async def test_runtime_source_addition_invalidates_build_and_fresh_request_recovers(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        self.workspace.write_file('main.rs', 'fn main(){println!("recovered build");}')
        self.make_test_source('from pathlib import Path\nPath("added.py").write_text("value = 1\\n")')
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        self.assertIn('build/app', self.workspace._verified)
        result = await self.workspace.run('python_test')
        self.assertFalse(result['ok'], result)
        self.assertEqual(result['reason'], 'sources_changed')
        self.assertEqual(result['artifacts'], [])
        self.assertEqual(self.workspace.read_file('added.py'), 'value = 1\n')
        self.assertEqual(self.workspace._verified, {})
        with self.assertRaisesRegex(WorkspaceError, 'unverified_artifact'):
            self.workspace._commands('launch_cli', '')
        with zipfile.ZipFile(io.BytesIO(self.workspace.export_zip())) as archive:
            self.assertFalse(any(name.startswith('build/') for name in archive.namelist()))
        self.make_test_source('self.assertEqual(2 + 2, 4)')
        self.assertTrue((await self.workspace.run('python_test'))['ok'])
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        launch = await self.workspace.run('launch_cli')
        self.assertTrue(launch['ok'], launch)
        self.assertIn('recovered build', launch['stdout'])
        self.assertEqual(list((self.root / '.earendel-tmp').iterdir()), [])

    async def test_receipt_schema_paths_links_and_persistence_failure_are_closed(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        self.workspace.write_file('main.rs', 'fn main(){}')
        self.assertTrue((await self.workspace.run('rust_build'))['ok'])
        old = self.workspace.package_app()
        receipt = self.root / '.earendel/app-seals.json'
        original = receipt.read_bytes()
        data = json.loads(original)
        mutations = [b'not json', b'x' * (MAX_FILE_BYTES + 1)]
        for change in ('root', 'path', 'mode', 'count', 'sha', 'marker', 'bool', 'extra'):
            value = json.loads(original)
            if change == 'root': value['root'] = str(self.root / '..')
            if change == 'path': value['files'][0]['path'] = '../outside'
            if change == 'mode': value['files'][0]['mode'] = 0o777
            if change == 'count': value['files'] *= MAX_FILES
            if change == 'sha': value['files'][0]['sha256'] = 'g' * 64
            if change == 'marker': value['packaged']['path'] = 'build/Other.app'
            if change == 'bool': value['files'][0]['bytes'] = True
            if change == 'extra': value['extra'] = 'ignored?'
            mutations.append(json.dumps(value).encode())
        for content in mutations:
            receipt.write_bytes(content)
            with self.subTest(content=content[:30]), self.assertRaisesRegex(WorkspaceError, 'invalid_app_receipt'):
                Workspace(self.root)
        receipt.unlink()
        outside = Path(self.temp.name) / 'receipt'
        outside.write_bytes(original)
        receipt.symlink_to(outside)
        with self.assertRaisesRegex(WorkspaceError, 'invalid_app_receipt'):
            Workspace(self.root)
        receipt.unlink()
        os.link(outside, receipt)
        with self.assertRaisesRegex(WorkspaceError, 'invalid_app_receipt'):
            Workspace(self.root)
        receipt.unlink()
        receipt.write_bytes(original)
        reopened = Workspace(self.root)
        reopened.write_file('main.rs', 'fn main(){println!("changed");}')
        self.assertTrue((await reopened.run('rust_build'))['ok'])
        before = {row['path']: (self.root / row['path']).read_bytes() for row in old['files']}
        atomic = reopened._atomic
        def failing(relative, *args, **kwargs):
            if relative == '.earendel/app-seals.json':
                raise OSError('owned injected persistence failure')
            return atomic(relative, *args, **kwargs)
        with patch.object(reopened, '_atomic', side_effect=failing), self.assertRaisesRegex(WorkspaceError, 'app_signing_failed'):
            reopened.package_app()
        self.assertEqual(receipt.read_bytes(), original)
        self.assertEqual(before, {path: (self.root / path).read_bytes() for path in before})
        # A later failed promotion restores both the protected receipt and old bundle.
        rename = os.rename
        def failing_promotion(source, destination, *args, **kwargs):
            if Path(source).name == 'Progetto.app' and Path(source).parent.name.startswith('package-'):
                raise OSError('owned injected promotion failure')
            return rename(source, destination, *args, **kwargs)
        with patch('developer_workspace.os.rename', side_effect=failing_promotion), self.assertRaisesRegex(WorkspaceError, 'app_signing_failed'):
            reopened.package_app()
        self.assertEqual(receipt.read_bytes(), original)
        self.assertEqual(before, {path: (self.root / path).read_bytes() for path in before})
        self.assertEqual(reopened._verified.keys(), {'build/app'})
        self.assertFalse(any((self.root / '.earendel-tmp').iterdir()))
        receipt.write_text('{}')
        with self.assertRaisesRegex(WorkspaceError, 'app_receipt_changed'):
            reopened.package_app()

    async def test_bundle_identifier_distinguishes_workspace_roots(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc required')
        identifiers = []
        for index in range(2):
            workspace = Workspace(Path(self.temp.name) / f'project-{index}')
            workspace.write_file('main.rs', 'fn main(){}')
            self.assertTrue((await workspace.run('rust_build'))['ok'])
            workspace.package_app()
            info = plistlib.loads((workspace.root / 'build/Progetto.app/Contents/Info.plist').read_bytes())
            identifiers.append(info['CFBundleIdentifier'])
        self.assertNotEqual(*identifiers)

    async def test_restricted_native_path_discovers_real_rustc_and_builds(self):
        launcher = Path.home() / '.cargo/bin/rustc'
        if not launcher.is_file():
            self.skipTest('local Cargo rustc launcher required')
        with patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}):
            discovered = _tool('rustc')
            self.assertIsNotNone(discovered)
            self.assertTrue(Path(discovered).is_file())
            self.assertNotEqual(Path(discovered).name, 'rustup')
            workspace = Workspace(Path(self.temp.name) / 'restricted-path')
        self.assertEqual(workspace.prerequisites()['tools']['rustc'], discovered)
        workspace.write_file('main.rs', 'fn main(){println!("restricted path build");}\n')
        result = await workspace.run('rust_build')
        self.assertTrue(result['ok'], result)
        result = await workspace.run('launch_cli')
        self.assertTrue(result['ok'], result)
        self.assertIn('restricted path build', result['stdout'])

    async def test_appkit_foundation_ffi_links_without_crates(self):
        if not self.workspace._tools['rustc']:
            self.skipTest('rustc unavailable')
        self.workspace.write_file('main.rs', '#[link(name="AppKit",kind="framework")] extern "C" {}\n'
            '#[link(name="Foundation",kind="framework")] extern "C" {}\nfn main() {}\n')
        result = await self.workspace.run('rust_build')
        self.assertTrue(result['ok'], result)

    async def test_general_canvas_fixture_compiles_and_logic_tests_run_without_gui(self):
        if not self.workspace._tools['rustc'] or platform.machine() != 'arm64':
            self.skipTest('macOS arm64 rustc required')
        repository = Path(__file__).resolve().parents[1]
        self.workspace.write_file('earendel_macos.rs', (repository / 'scripts/developer-support/earendel_macos.rs').read_text())
        self.workspace.write_file('main.rs', (repository / 'tests/fixtures/developer-gui/main.rs').read_text())
        result = await self.workspace.run('rust_test')
        self.assertTrue(result['ok'], result)
        self.assertIn('fixture_state_changes_only_on_space', result['stdout'])
        result = await self.workspace.run('rust_build')
        self.assertTrue(result['ok'], result)
        package = self.workspace.package_app('Canvas Fixture')
        self.assertTrue((self.root / package['executable']).is_file())

    async def test_cargo_closed_and_node_test_profiles(self):
        if not self.workspace._tools['cargo'] or not self.workspace._tools['node']:
            self.skipTest('cargo/node unavailable')
        self.workspace.write_file('Cargo.toml', '[package]\nname="offline_fixture"\nversion="0.1.0"\nedition="2021"\n')
        self.workspace.write_file('src/main.rs', 'fn main(){println!("offline");}\n')
        result = await self.workspace.run('cargo_build')
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'cargo_disabled_untrusted_build_scripts')
        self.workspace.write_file('main.js', 'const sum=(a,b)=>a+b;\n')
        self.assertTrue((await self.workspace.run('node_check'))['ok'])
        self.workspace.write_file('logic.test.cjs', 'const test=require("node:test");const assert=require("node:assert/strict");test("sum",()=>assert.equal(2+2,4));\n')
        result = await self.workspace.run('node_test')
        self.assertTrue(result['ok'], result)


if __name__ == '__main__':
    unittest.main()
