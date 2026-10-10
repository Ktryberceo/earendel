"""Actual file/FD import regressions; no models, GUI, services or personal roots."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_projects as projects
from developer_projects import import_project, ProjectImportError
from developer_workspace import MAX_FILES, MAX_FILE_BYTES, MAX_SOURCE_BYTES, Workspace


class ProjectSnapshots(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-project-import-')
        self.addCleanup(self.temp.cleanup)
        # macOS /var and /tmp aliases are intentionally not granted authority.
        self.base = Path(self.temp.name).resolve()
        self.source = self.base / 'selected'
        self.source.mkdir()
        self.destination = self.base / 'managed-copy'

    def file(self, relative, payload='export const value = 1;\n'):
        path = self.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload.encode() if isinstance(payload, str) else payload)
        return path

    def assert_no_copy(self):
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.base.glob('.earendel-import-*')), [])

    def rejected(self, reason, **kwargs):
        with self.assertRaisesRegex(ProjectImportError, '^' + reason + '$'):
            import_project(self.source, self.destination, **kwargs)
        self.assert_no_copy()

    def test_actual_frontend_tree_exact_bytes_hashes_and_original_preserved(self):
        fixture = {'index.html': '<!doctype html><h1>Caffè & tè</h1>\n',
                   'src/app.js': 'export const status = "ready";\n',
                   'src/style.css': 'body { color: #123; }\n',
                   'package.json': '{"scripts":{"test":"node --test"}}\n',
                   'README.md': '# Local app\n',
                   'tests/app.test.js': 'import assert from "node:assert";\n'}
        originals = {}
        for name, text in fixture.items():
            path = self.file(name, text)
            originals[name] = (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns)
        receipt = import_project(self.source, self.destination)
        self.assertTrue(receipt['original_unchanged'])
        self.assertEqual(receipt['excluded'], {'rows': [], 'counts': {}})
        self.assertEqual(len(receipt['files']), len(fixture))
        for row in receipt['files']:
            payload, inode, modified = originals[row['path']]
            self.assertEqual((self.destination / row['path']).read_bytes(), payload)
            self.assertEqual(row['bytes'], len(payload))
            self.assertEqual(row['sha256'], hashlib.sha256(payload).hexdigest())
            self.assertEqual((self.source / row['path']).read_bytes(), payload)
            self.assertEqual((self.source / row['path']).stat().st_ino, inode)
            self.assertEqual((self.source / row['path']).stat().st_mtime_ns, modified)
            self.assertEqual(stat.S_IMODE((self.destination / row['path']).stat().st_mode), 0o600)
        canonical = json.dumps(receipt['files'], sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode()
        self.assertEqual(receipt['source_fingerprint'], hashlib.sha256(canonical).hexdigest())
        self.assertEqual([row['path'] for row in Workspace(self.destination).list_files()], sorted(fixture))
        (self.destination / 'src/app.js').write_text('changed copy')
        self.assertEqual((self.source / 'src/app.js').read_bytes(), originals['src/app.js'][0])

    def test_secrets_dependencies_and_binary_assets_excluded_without_open(self):
        self.file('app.js')
        skipped = ['.env', '.env.local', '.git/config', '.svn/wc.db', 'credentials.json',
                   'id_rsa', 'cert.key', 'secrets/token', 'node_modules/pkg/index.js',
                   'target/build.rs', 'build/app', '.earendel/state.json', '__pycache__/x.pyc',
                   'dist/app.js', 'cache/state.json', 'assets/photo.png', 'assets/font.woff2']
        for name in skipped:
            self.file(name, b'\xffPRIVATE unread contents')
        opened = []
        original_open = os.open
        def tracked(name, *args, **kwargs):
            opened.append(str(name))
            return original_open(name, *args, **kwargs)
        with patch.object(projects.os, 'open', side_effect=tracked):
            receipt = import_project(self.source, self.destination)
        self.assertEqual([r['path'] for r in receipt['files']], ['app.js'])
        self.assertEqual(sum(receipt['excluded']['counts'].values()), len(receipt['excluded']['rows']))
        self.assertEqual(receipt['excluded']['counts']['unsupported_binary_asset'], 2)
        for leaf in ('.env', '.env.local', '.git', '.svn', 'credentials.json', 'id_rsa',
                     'cert.key', 'secrets', 'node_modules', 'target', 'build', '.earendel',
                     '__pycache__', 'dist', 'cache', 'photo.png', 'font.woff2'):
            self.assertNotIn(leaf, opened)
        self.assertNotIn('PRIVATE', json.dumps(receipt))
        self.assertFalse((self.destination / 'assets/photo.png').exists())

    def test_binary_only_is_not_a_supported_project(self):
        self.file('logo.png', b'\x89PNG')
        self.rejected('no_sources')

    def test_existing_destination_file_directory_and_symlink_never_overwritten(self):
        self.file('app.js')
        for kind in ('file', 'directory', 'symlink'):
            with self.subTest(kind=kind):
                if kind == 'file':
                    self.destination.write_text('keep')
                elif kind == 'directory':
                    self.destination.mkdir()
                else:
                    self.destination.symlink_to(self.source, target_is_directory=True)
                with self.assertRaisesRegex(ProjectImportError, '^destination_exists$'):
                    import_project(self.source, self.destination)
                if kind == 'file':
                    self.assertEqual(self.destination.read_text(), 'keep')
                if kind == 'directory':
                    self.assertEqual(list(self.destination.iterdir()), [])
                    self.destination.rmdir()
                else:
                    self.destination.unlink()
                self.assertEqual(list(self.base.glob('.earendel-import-*')), [])

    def test_destination_created_at_publish_is_not_replaced_even_empty(self):
        self.file('app.js')
        publish = projects._publish
        def race(parent, temporary, name):
            self.destination.mkdir()
            return publish(parent, temporary, name)
        with patch.object(projects, '_publish', side_effect=race):
            with self.assertRaisesRegex(ProjectImportError, '^destination_exists$'):
                import_project(self.source, self.destination)
        self.assertEqual(list(self.destination.iterdir()), [])
        self.assertEqual(list(self.base.glob('.earendel-import-*')), [])

    def test_source_root_or_ancestor_symlink_rejected(self):
        self.file('app.js')
        alias = self.base / 'alias'
        alias.symlink_to(self.source, target_is_directory=True)
        for root in (alias, alias / 'sub'):
            with self.subTest(root=root), self.assertRaisesRegex(ProjectImportError, '^unsafe_path$'):
                import_project(root, self.destination)
        self.assert_no_copy()

    def test_directory_file_symlink_hardlink_and_fifo_rejected(self):
        original = self.file('app.js')
        outsider = self.base / 'outside.txt'
        outsider.write_text('outside unchanged')
        candidate = self.source / 'bad'
        for kind, reason in (('file_symlink', 'unsafe_path'), ('directory_symlink', 'unsafe_path'),
                             ('hardlink', 'hardlinked_file'), ('fifo', 'nonregular_file')):
            with self.subTest(kind=kind):
                if kind == 'file_symlink':
                    candidate.symlink_to(outsider)
                elif kind == 'directory_symlink':
                    candidate.symlink_to(self.base, target_is_directory=True)
                elif kind == 'hardlink':
                    os.link(outsider, candidate)
                else:
                    os.mkfifo(candidate)
                self.rejected(reason)
                candidate.unlink()
                self.assertEqual(outsider.read_text(), 'outside unchanged')
                self.assertEqual(original.read_text(), 'export const value = 1;\n')

    def test_destination_inside_source_and_traversal_rejected(self):
        self.file('app.js')
        with self.assertRaisesRegex(ProjectImportError, '^destination_overlap$'):
            import_project(self.source, self.source / 'new')
        with self.assertRaisesRegex(ProjectImportError, '^unsafe_path$'):
            import_project(self.source / '..' / 'selected', self.destination)
        with self.assertRaisesRegex(ProjectImportError, '^unsafe_path$'):
            import_project(Path('selected'), self.destination)
        self.assert_no_copy()

    def test_symlink_destination_ancestor_rejected(self):
        self.file('app.js')
        alias = self.base / 'alias'
        alias.symlink_to(self.base, target_is_directory=True)
        with self.assertRaisesRegex(ProjectImportError, '^unsafe_path$'):
            import_project(self.source, alias / 'copy')
        self.assertFalse((self.base / 'copy').exists())
        self.assert_no_copy()

    def test_invalid_source_path_and_utf8_fail_atomically(self):
        self.file('a-good.js')
        bad = self.file('b-invalid.js', b'\xff')
        self.rejected('binary_source')
        bad.unlink()
        self.file('unsafe:name.js')
        self.rejected('unsafe_path')
        self.assertEqual((self.source / 'a-good.js').read_text(), 'export const value = 1;\n')

    def test_per_file_count_and_total_bounds(self):
        path = self.file('huge.js', b'a' * (MAX_FILE_BYTES + 1))
        self.rejected('file_too_large')
        path.unlink()
        for index in range(MAX_FILES + 1):
            self.file(f'{index:03}.js', '')
        self.rejected('source_limit')
        for path in self.source.iterdir():
            path.unlink()
        for index in range(MAX_SOURCE_BYTES // MAX_FILE_BYTES):
            self.file(f'{index:03}.js', b'a' * MAX_FILE_BYTES)
        self.file('last.js', 'x')
        self.rejected('source_limit')

    def test_exact_bounds_are_accepted(self):
        for index in range(MAX_FILES):
            self.file(f'{index:03}.js', b'a' * MAX_FILE_BYTES if index < MAX_SOURCE_BYTES // MAX_FILE_BYTES else b'')
        receipt = import_project(self.source, self.destination)
        self.assertEqual(len(receipt['files']), MAX_FILES)
        self.assertEqual(sum(row['bytes'] for row in receipt['files']), MAX_SOURCE_BYTES)

    def test_metadata_scan_bound_includes_exclusions(self):
        self.file('app.js')
        for index in range(4):
            self.file(f'.hidden-{index}', 'unread')
        with patch.object(projects, 'MAX_SCAN_ENTRIES', 3):
            self.rejected('scan_limit')

    def test_casefold_and_unicode_equivalent_aliases_fail_when_filesystem_permits(self):
        for first, second in (('App.js', 'app.js'), ('café.js', 'cafe\u0301.js')):
            with self.subTest(names=(first, second)):
                self.file(first, 'first')
                self.file(second, 'second')
                names = [p.name for p in self.source.iterdir()]
                if len(names) == 2:
                    self.rejected('path_alias')
                # APFS may already make the pair one actual file; no second alias exists there.
                for path in self.source.iterdir():
                    path.unlink()

    def test_cancel_before_read_and_after_first_copy_leaves_no_destination(self):
        self.file('a.js')
        self.file('b.js')
        event = threading.Event()
        event.set()
        self.rejected('cancelled', cancel_event=event)
        event.clear()
        write = projects._write_file
        def cancel_after_copy(*args):
            write(*args)
            event.set()
        with patch.object(projects, '_write_file', side_effect=cancel_after_copy):
            self.rejected('cancelled', cancel_event=event)
        event.clear()
        self.assertTrue(import_project(self.source, self.destination, cancel_event=event)['original_unchanged'])

    def test_cancel_at_final_identity_boundary_prevents_publication(self):
        self.file('app.js')
        event = threading.Event()
        check = projects._check_chain
        def cancel_at_boundary(chain):
            check(chain)
            event.set()
        with patch.object(projects, '_check_chain', side_effect=cancel_at_boundary):
            self.rejected('cancelled', cancel_event=event)

    def test_changed_source_between_copy_and_verification_rejected(self):
        path = self.file('app.js', 'original')
        write = projects._write_file
        def change_after_copy(*args):
            write(*args)
            path.write_text('external change')
        with patch.object(projects, '_write_file', side_effect=change_after_copy):
            self.rejected('source_changed')
        self.assertEqual(path.read_text(), 'external change')

    def test_file_renamed_during_fd_read_rejected_without_following_replacement(self):
        path = self.file('app.js', 'original')
        read = os.read
        fired = False
        def rename_during_read(descriptor, count):
            nonlocal fired
            if not fired:
                fired = True
                path.rename(self.source / '.saved-original')
                path.write_text('replacement')
            return read(descriptor, count)
        with patch.object(projects.os, 'read', side_effect=rename_during_read):
            self.rejected('source_changed')
        self.assertEqual((self.source / '.saved-original').read_text(), 'original')
        self.assertEqual(path.read_text(), 'replacement')

    def test_directory_swapped_for_symlink_before_open_fails_closed(self):
        self.file('sub/app.js')
        outside = self.base / 'outside'
        outside.mkdir()
        (outside / 'app.js').write_text('outside unchanged')
        operation = os.open
        fired = False
        def swap(name, *args, **kwargs):
            nonlocal fired
            if name == 'sub' and not fired:
                fired = True
                (self.source / 'sub').rename(self.source / '.saved-sub')
                (self.source / 'sub').symlink_to(outside, target_is_directory=True)
            return operation(name, *args, **kwargs)
        with patch.object(projects.os, 'open', side_effect=swap):
            self.rejected('unsafe_path')
        self.assertEqual((outside / 'app.js').read_text(), 'outside unchanged')

    def test_selected_root_renamed_and_replaced_after_snapshot_is_rejected(self):
        self.file('app.js', 'original')
        scan = projects._scan
        count = 0
        def rename_after_scan(*args, **kwargs):
            nonlocal count
            result = scan(*args, **kwargs)
            count += 1
            if count == 1:
                self.source.rename(self.base / 'retained-original')
                self.source.mkdir()
                (self.source / 'app.js').write_text('new root')
            return result
        with patch.object(projects, '_scan', side_effect=rename_after_scan):
            self.rejected('source_changed')
        self.assertEqual((self.base / 'retained-original/app.js').read_text(), 'original')
        self.assertEqual((self.source / 'app.js').read_text(), 'new root')

    def test_source_ancestor_renamed_and_replaced_with_symlink_is_rejected(self):
        holder = self.base / 'selection-parent'
        holder.mkdir()
        self.source.rename(holder / 'selected')
        self.source = holder / 'selected'
        self.file('app.js', 'original')
        outsider = self.base / 'outside-parent'
        (outsider / 'selected').mkdir(parents=True)
        (outsider / 'selected/app.js').write_text('outside unchanged')
        scan, count = projects._scan, 0
        def rename_ancestor(*args, **kwargs):
            nonlocal count
            result = scan(*args, **kwargs)
            count += 1
            if count == 1:
                holder.rename(self.base / 'retained-parent')
                holder.symlink_to(outsider, target_is_directory=True)
            return result
        with patch.object(projects, '_scan', side_effect=rename_ancestor):
            self.rejected('source_changed')
        self.assertEqual((outsider / 'selected/app.js').read_text(), 'outside unchanged')
        self.assertEqual((self.base / 'retained-parent/selected/app.js').read_text(), 'original')

    def test_earlier_file_changed_later_in_final_byte_pass_is_detected(self):
        earlier = self.file('a.js', 'original')
        self.file('b.js')
        read, count = projects._read_file, 0
        def mutate_checked_file(parent, name, *args):
            nonlocal count
            payload = read(parent, name, *args)
            if name == 'b.js':
                count += 1
                if count == 2:
                    earlier.write_text('external later change')
            return payload
        with patch.object(projects, '_read_file', side_effect=mutate_checked_file):
            self.rejected('source_changed')
        self.assertEqual(earlier.read_text(), 'external later change')

    def test_cancel_during_actual_read_removes_staging(self):
        self.file('app.js', 'a' * 40000)
        event, read = threading.Event(), os.read
        def cancel_during_read(*args):
            payload = read(*args)
            event.set()
            return payload
        with patch.object(projects.os, 'read', side_effect=cancel_during_read):
            self.rejected('cancelled', cancel_event=event)

    def test_staging_descriptor_open_failure_removes_empty_staging(self):
        self.file('app.js')
        operation = os.open
        def fail_stage(name, *args, **kwargs):
            if str(name).startswith('.earendel-import-'):
                raise OSError('private open failure')
            return operation(name, *args, **kwargs)
        with patch.object(projects.os, 'open', side_effect=fail_stage):
            self.rejected('import_io_failed')

    def test_write_io_failure_and_publish_failure_cleanup_and_recovery(self):
        self.file('app.js')
        with patch.object(projects, '_write_file', side_effect=OSError('private error text')):
            self.rejected('import_io_failed')
        with patch.object(projects, '_publish', side_effect=ProjectImportError('publication_failed')):
            self.rejected('publication_failed')
        self.assertTrue(import_project(self.source, self.destination)['original_unchanged'])

    def test_same_sources_fingerprint_stable_across_different_roots(self):
        self.file('src/app.js')
        first = import_project(self.source, self.destination)
        second = import_project(self.source, self.base / 'second')
        self.assertEqual(first['source_fingerprint'], second['source_fingerprint'])


if __name__ == '__main__':
    unittest.main()
