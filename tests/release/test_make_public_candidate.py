"""Exercise the release command only on disposable local histories."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'


class PublicCandidateTest(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.root = Path(space.name)
        self.repo = self.root / 'private'
        self.repo.mkdir()
        self.git('init', '-qb', 'main')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'planted@example.invalid')
        self.policy = self.root / 'scripts/public-candidate'
        self.policy.mkdir(parents=True)
        shutil.copytree(SCRIPTS / 'public-candidate', self.policy, dirs_exist_ok=True)
        shutil.copy2(SCRIPTS / 'make-public-candidate.sh', self.policy.parent)
        self.config = json.loads((self.policy / 'policy.json').read_text())
        self.config['emails'] = ['public@example.invalid']
        self.config['sealed'] = ['hidden-fixture/']  # the fixture's private path is a sealed one
        (self.policy / 'policy.json').write_text(json.dumps(self.config))
        (self.policy / 'gitleaks-allowlist.tsv').write_text('')
        self.private_path = 'hidden-fixture'
        self.secret = 'fixture private phrase'
        (self.root / 'mailmap').write_text('<public@example.invalid> <planted@example.invalid>\n')
        (self.root / 'replace').write_text(self.secret + '==>public text\n')
        (self.root / 'paths').write_text(self.private_path + '/\n')
        (self.repo / self.private_path).mkdir()
        (self.repo / self.private_path / 'old').write_text('protected fixture blob')
        (self.repo / 'ordinary').write_text(self.secret)
        self.commit(self.secret)
        for ref in self.config['refs']:
            if ref.startswith('refs/tags/'):
                self.git('tag', '-a', ref.removeprefix('refs/tags/'), '-m', self.secret)
            elif ref != 'refs/heads/main':
                self.git('branch', ref.removeprefix('refs/heads/'))
        self.git('switch', '-qc', 'discard')
        (self.repo / self.private_path / 'old').write_text('discarded branch blob')
        self.commit('discarded')
        self.git('switch', '-q', 'main')
        self.out = self.root / 'candidate.git'

    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', *args], cwd=cwd or self.repo, stderr=subprocess.PIPE)

    def commit(self, msg):
        self.git('add', '.')
        self.git('commit', '-qm', msg)

    def run_candidate(self, fault=None):
        result = subprocess.run([self.policy.parent / 'make-public-candidate.sh', self.out,
                                 *[self.root / f for f in ('mailmap', 'replace', 'paths')]],
                                cwd=self.repo, capture_output=True, text=True)
        output = result.stdout + result.stderr
        for private in (self.private_path, self.secret, 'planted@example.invalid'):
            self.assertNotIn(private, output)
        if fault:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(fault, output)
            self.assertFalse(self.out.exists())
        else:
            self.assertEqual(result.returncode, 0, output)

    def test_candidate(self):
        self.run_candidate()
        self.assertEqual(set(self.git('for-each-ref', '--format=%(refname)', cwd=self.out).decode().splitlines()), set(self.config['refs']))
        self.assertEqual(self.git('remote', cwd=self.out), b'')
        self.assertEqual(self.git('show', 'HEAD:ordinary', cwd=self.out), b'public text')
        self.assertIn(b'public text', self.git('cat-file', '-p', 'v0.1.0', cwd=self.out))
        self.assertTrue(Path(str(self.out) + '.report.json').is_file())
        self.assertEqual(json.loads(Path(str(self.out) + '.gitleaks.json').read_text()), [])

    def test_blob_from_discarded_ref_survives_under_another_name(self):
        (self.repo / 'copy').write_text('discarded branch blob')
        self.commit('copy')
        self.run_candidate('removed blob')

    def test_a_bulk_removed_folder_may_hold_a_copy_of_a_public_file(self):
        # Old output folders are removed by path; a byte-identical copy of an ordinary source file
        # there does not make that source file private.
        (self.root / 'paths').write_text(self.private_path + '/\nleftovers/\n')
        (self.repo / 'leftovers').mkdir()
        (self.repo / 'leftovers' / 'copy').write_text('public text')
        self.commit('leftovers')
        self.run_candidate()
        self.assertEqual(self.git('show', 'HEAD:ordinary', cwd=self.out), b'public text')
        self.assertNotIn(b'leftovers', self.git('ls-tree', '-r', '--name-only', 'HEAD', cwd=self.out))

    def test_unmapped_address(self):
        self.git('config', 'user.email', 'another@example.invalid')
        self.git('commit', '--allow-empty', '-qm', 'address')
        self.run_candidate('identity')

    def test_binary_residue(self):
        (self.repo / 'binary').write_bytes(b'\x00' + self.secret.encode())
        self.commit('binary')
        self.run_candidate('blob text')

    def test_message_residue(self):
        message = 'private fixture message only'
        self.git('commit', '--allow-empty', '-qm', message)
        with (self.root / 'replace').open('a') as replacements:
            replacements.write(message + '==>' + message + '\n')
        self.run_candidate('message text')

    def test_gitleaks_match_and_count(self):
        (self.repo / 'key.txt').write_text('token = "ghp_' + sha256(b'fixture only').hexdigest()[:36] + '"\n')
        self.commit('scanner fixture')
        self.run_candidate('gitleaks allowlist')
        leakfile = Path(str(self.out) + '.gitleaks.json')
        self.assertEqual(json.loads(leakfile.read_text()), [{'RuleID': 'github-pat', 'File': 'key.txt'}])
        leakfile.unlink()
        (self.policy / 'gitleaks-allowlist.tsv').write_text('github-pat\twrong.txt\n')
        self.run_candidate('gitleaks allowlist')
        leakfile.unlink()
        (self.policy / 'gitleaks-allowlist.tsv').write_text('github-pat\tkey.txt\n' * 2)
        self.run_candidate('gitleaks allowlist')
        leakfile.unlink()
        (self.policy / 'gitleaks-allowlist.tsv').write_text('github-pat\tkey.txt\n')
        self.run_candidate()

    def test_missing_ref(self):
        self.git('tag', '-d', 'v0.1.1')
        self.run_candidate('refs')

    def auditor(self):
        spec = importlib.util.spec_from_file_location('fixture_audit', self.policy / 'build.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_removed_prefix_in_old_tree_even_after_deletion(self):
        self.git('rm', '-qr', self.private_path)
        self.commit('gone from tip')
        audit = self.auditor()
        with self.assertRaisesRegex(audit.Failed, 'removed path'):
            audit.inventory(self.repo, ((self.private_path.encode(),),), reject_paths=True)

    def test_unreachable_object_in_candidate_store(self):
        self.run_candidate()
        forbidden = self.root / 'forbidden'
        forbidden.write_text('unique removed object')
        oid = self.git('hash-object', '-w', forbidden, cwd=self.out).strip()
        audit = self.auditor()
        with self.assertRaisesRegex(audit.Failed, 'removed blob'):
            audit.inspect_objects(self.out, {oid}, {}, {b'public@example.invalid'})

    def test_fsck_fails_closed_on_corrupt_candidate(self):
        audit = self.auditor()
        original = audit.git

        def corrupt_before_fsck(repo, *args, **kwargs):
            if args[0] == 'fsck':
                invalid = Path(repo) / 'objects' / 'ab' / ('1' * 38)
                invalid.parent.mkdir(exist_ok=True)
                invalid.write_bytes(b'corrupt loose object')
            return original(repo, *args, **kwargs)

        with patch.object(audit, 'git', corrupt_before_fsck), patch.object(Path, 'cwd', return_value=self.repo):
            with self.assertRaisesRegex(audit.Failed, 'git fsck'):
                audit.build(self.out, *(self.root / f for f in ('mailmap', 'replace', 'paths')))
        self.assertFalse(self.out.exists())

    def test_committed_copy_of_private_input(self):
        shutil.copyfile(self.root / 'mailmap', self.repo / 'ordinary-map')
        self.commit('accidentally tracked release input')
        self.run_candidate('private input')
