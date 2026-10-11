"""Check aliases resolve actual command inputs without granting admission."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_workspace import Workspace, WorkspaceError


class CheckIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='earendel-check-identity-')
        self.addCleanup(self.temp.cleanup)
        self.workspace = Workspace(Path(self.temp.name) / 'project')
        # Command resolution only; no generated code is executed by these tests.
        self.workspace._tools['node'] = '/fixture/node'
        self.workspace._node_isolation_supported = True

    def test_single_default_node_file_equals_explicit_exact_command(self):
        self.workspace.write_file('server.test.mjs', '// source\n')
        default = self.workspace.check_identity('node_test', '')
        explicit = self.workspace.check_identity('node_test', 'server.test.mjs')
        self.assertEqual(default, ('node_test', ('server.test.mjs',)))
        self.assertEqual(default, explicit)
        self.assertEqual(self.workspace._commands('node_test', ''),
                         self.workspace._commands('node_test', 'server.test.mjs'))

    def test_multi_file_default_is_distinct_from_each_explicit_file(self):
        paths = ('nested/a.test.cjs', 'b.test.js', 'c.test.mjs')
        for path in paths:
            self.workspace.write_file(path, '// source\n')
        self.workspace.write_file('ignored.js', '// not a default test\n')
        default = self.workspace.check_identity('node_test', '')
        self.assertEqual(default, ('node_test', tuple(sorted(paths))))
        for path in paths:
            self.assertNotEqual(default, self.workspace.check_identity('node_test', path))

    def test_nested_single_file_and_explicit_non_default_suffix_follow_commands(self):
        self.workspace.write_file('tests/deep/example.test.js', '// source\n')
        self.assertEqual(self.workspace.check_identity('node_test', ''),
                         self.workspace.check_identity('node_test', 'tests/deep/example.test.js'))
        self.workspace.write_file('manual.js', '// admitted explicit command input\n')
        self.assertEqual(self.workspace.check_identity('node_test', 'manual.js'),
                         ('node_test', ('manual.js',)))
        self.assertNotEqual(self.workspace.check_identity('node_test', ''),
                            self.workspace.check_identity('node_test', 'manual.js'))

    def test_python_default_alias_is_tests_but_other_directories_are_distinct(self):
        self.workspace.write_file('tests/test_example.py', '# source\n')
        self.workspace.write_file('other/test_example.py', '# source\n')
        self.assertEqual(self.workspace.check_identity('python_test', ''), ('python_test', 'tests'))
        self.assertEqual(self.workspace.check_identity('python_test', ''),
                         self.workspace.check_identity('python_test', 'tests'))
        self.assertNotEqual(self.workspace.check_identity('python_test', ''),
                            self.workspace.check_identity('python_test', 'other'))

    def test_rust_check_identity_uses_entire_admitted_command_sequence(self):
        for path in ('main.rs', 'other.rs'):
            self.workspace.write_file(path, 'fn main() {}\n')
        self.workspace._tools.update({'rustc': '/fixture/rustc', 'clang': '/fixture/clang'})
        self.workspace._sdk = '/fixture/sdk'
        for profile in ('rust_build', 'rust_test'):
            commands, _ = self.workspace._commands(profile, '')
            identity = self.workspace.check_identity(profile, '')
            self.assertEqual(identity, (profile, tuple(tuple(argv) for argv in commands)))
            self.assertEqual(identity, self.workspace.check_identity(profile, 'main.rs'))
            self.assertNotEqual(identity, self.workspace.check_identity(profile, 'other.rs'))
        self.assertNotEqual(self.workspace.check_identity('rust_build', ''),
                            self.workspace.check_identity('rust_test', 'main.rs'))
        test_commands, _ = self.workspace._commands('rust_test', '')
        self.assertEqual(len(test_commands), 2)
        self.assertEqual(test_commands[1], [str(self.workspace.root / 'build/tests')])
        with patch.object(self.workspace, '_execute', side_effect=AssertionError('identity never executes')):
            self.workspace.check_identity('rust_test', '')
        self.assertFalse(self.workspace._running)
        self.assertEqual(self.workspace._verified, {})

    def test_rust_check_identity_invalid_inputs_and_missing_prerequisites_remain_raw(self):
        self.workspace.write_file('main.rs', 'fn main() {}\n')
        self.workspace._tools.update({'rustc': '/fixture/rustc', 'clang': '/fixture/clang'})
        self.workspace._sdk = '/fixture/sdk'
        for profile in ('rust_build', 'rust_test'):
            for path in ('missing.rs', '../main.rs', './main.rs', '.env', 'a//b.rs'):
                with self.subTest(profile=profile, path=path):
                    self.assertEqual(self.workspace.check_identity(profile, path), (profile, path))
                    with self.assertRaises(WorkspaceError):
                        self.workspace._commands(profile, path)
            for tool, reason in (('rustc', 'missing_rustc'), ('clang', 'missing_macos_sdk')):
                with patch.dict(self.workspace._tools, {tool: None}):
                    self.assertEqual(self.workspace.check_identity(profile, ''), (profile, ''))
                    with self.assertRaisesRegex(WorkspaceError, '^' + reason + '$'):
                        self.workspace._commands(profile, '')
            with patch.object(self.workspace, '_sdk', None):
                self.assertEqual(self.workspace.check_identity(profile, 'main.rs'), (profile, 'main.rs'))
                with self.assertRaisesRegex(WorkspaceError, '^missing_macos_sdk$'):
                    self.workspace._commands(profile, 'main.rs')

    def test_rust_check_identity_rechecks_source_admission_without_caching(self):
        self.workspace.write_file('main.rs', 'fn main() {}\n')
        self.workspace._tools.update({'rustc': '/fixture/rustc', 'clang': '/fixture/clang'})
        self.workspace._sdk = '/fixture/sdk'
        admitted = self.workspace.check_identity('rust_build', '')
        outside = Path(self.temp.name) / 'outside.rs'
        outside.write_text('fn main() {}\n')
        (self.workspace.root / 'main.rs').unlink()
        (self.workspace.root / 'main.rs').symlink_to(outside)
        for profile in ('rust_build', 'rust_test'):
            for path in ('', 'main.rs'):
                self.assertEqual(self.workspace.check_identity(profile, path), (profile, path))
                with self.assertRaises(WorkspaceError):
                    self.workspace._commands(profile, path)
        (self.workspace.root / 'main.rs').unlink()
        self.workspace.write_file('main.rs', 'fn main() {}\n')
        self.assertEqual(self.workspace.check_identity('rust_build', ''), admitted)
        (self.workspace.root / 'foreign.bin').write_bytes(b'\xff')
        for profile in ('rust_build', 'rust_test'):
            self.assertEqual(self.workspace.check_identity(profile, ''), (profile, ''))
        with self.assertRaises(WorkspaceError):
            self.workspace._sources()
        self.assertEqual(outside.read_text(), 'fn main() {}\n')

    def test_other_profiles_keep_raw_identity_even_when_defaults_exist(self):
        self.workspace.write_file('main.rs', '// source\n')
        for profile in ('cargo_build', 'cargo_test', 'node_check',
                        'python_check', 'launch_gui', 'launch_cli', 'sqlite_migrate', 'unknown'):
            for path in ('', 'main.rs', '../invalid'):
                self.assertEqual(self.workspace.check_identity(profile, path), (profile, path))

    def test_missing_files_tools_and_isolation_keep_raw_identity(self):
        for profile, path in (('node_test', ''), ('node_test', 'absent.js'),
                              ('python_test', ''), ('python_test', 'tests')):
            self.assertEqual(self.workspace.check_identity(profile, path), (profile, path))
            with self.assertRaises(WorkspaceError):
                self.workspace._commands(profile, path)
        self.workspace.write_file('a.test.js', '// source\n')
        for node, isolation in ((None, True), ('/fixture/node', False)):
            self.workspace._tools['node'] = node
            self.workspace._node_isolation_supported = isolation
            self.assertEqual(self.workspace.check_identity('node_test', ''), ('node_test', ''))
            with self.assertRaises(WorkspaceError):
                self.workspace._commands('node_test', '')

    def test_invalid_paths_preserve_original_rejection_and_raw_identity(self):
        self.workspace.write_file('a.test.js', '// source\n')
        self.workspace.write_file('tests/test_a.py', '# source\n')
        for profile in ('node_test', 'python_test'):
            for path in ('../outside', './a.test.js', 'a//b', 'a\\b', '/tmp/a',
                         '.earendel/history/x', '.env', 'a:b', 'a\0b'):
                self.assertEqual(self.workspace.check_identity(profile, path), (profile, path))
                with self.assertRaises(WorkspaceError):
                    self.workspace._commands(profile, path)

    def test_same_name_becomes_directory_then_foreign_symlink_not_cached_alias(self):
        self.workspace.write_file('a.test.js', '// source\n')
        admitted = self.workspace.check_identity('node_test', 'a.test.js')
        source = self.workspace.root / 'a.test.js'
        source.unlink()
        source.mkdir()
        self.assertNotEqual(self.workspace.check_identity('node_test', 'a.test.js'), admitted)
        self.assertEqual(self.workspace.check_identity('node_test', 'a.test.js'), ('node_test', 'a.test.js'))
        with self.assertRaises(WorkspaceError):
            self.workspace._commands('node_test', 'a.test.js')
        source.rmdir()
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('// unchanged\n')
        source.symlink_to(outside)
        self.assertEqual(self.workspace.check_identity('node_test', 'a.test.js'), ('node_test', 'a.test.js'))
        self.assertEqual(self.workspace.check_identity('node_test', ''), ('node_test', ''))
        with self.assertRaises(WorkspaceError):
            self.workspace._commands('node_test', 'a.test.js')
        self.assertEqual(outside.read_text(), '// unchanged\n')

    def test_hardlink_binary_and_parent_symlink_ineligible_sources_keep_raw(self):
        self.workspace.write_file('a.test.js', '// source\n')
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('// unchanged\n')
        os.link(outside, self.workspace.root / 'other.js')
        self.assertEqual(self.workspace.check_identity('node_test', 'a.test.js'), ('node_test', 'a.test.js'))
        (self.workspace.root / 'other.js').unlink()
        (self.workspace.root / 'binary.bin').write_bytes(b'\xff')
        self.assertEqual(self.workspace.check_identity('node_test', ''), ('node_test', ''))
        (self.workspace.root / 'binary.bin').unlink()
        (self.workspace.root / 'linked').symlink_to(Path(self.temp.name), target_is_directory=True)
        self.assertEqual(self.workspace.check_identity('node_test', ''), ('node_test', ''))

    def test_invalid_argument_types_return_raw_without_resolving_or_executing(self):
        with patch.object(self.workspace, '_commands', side_effect=AssertionError('must not resolve')):
            for profile, path in ((None, ''), ([], ''), ('node_test', None), ('python_test', [])):
                self.assertEqual(self.workspace.check_identity(profile, path), (profile, path))

    def test_read_only_identity_retains_sources_and_workspace_state(self):
        self.workspace.write_file('a.test.mjs', '// source\n')
        before_files = self.workspace.list_files()
        before = copy.deepcopy((self.workspace._verified, self.workspace._packaged_app,
                                self.workspace._running, self.workspace._api_sessions))
        with patch.object(self.workspace, '_execute', side_effect=AssertionError('no execution')):
            self.workspace.check_identity('node_test', '')
            self.workspace.check_identity('node_test', 'a.test.mjs')
        self.assertEqual(self.workspace.list_files(), before_files)
        self.assertEqual((self.workspace._verified, self.workspace._packaged_app,
                          self.workspace._running, self.workspace._api_sessions), before)


if __name__ == '__main__':
    unittest.main()
