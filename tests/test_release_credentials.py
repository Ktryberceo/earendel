"""Check the release scripts' configuration before any real build or keychain use."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleaseConfiguration(unittest.TestCase):
    def snippet(self, name, start, end, env, cwd):
        source = (ROOT / 'scripts' / name).read_text()
        prelude = source[source.index(start):source.index(end)]
        return subprocess.run(['/bin/bash', '-eu', '-o', 'pipefail', '-c',
                               prelude + '\necho "${IDENTITY:-${profile:-}}"'],
                              cwd=cwd, env=env, text=True, capture_output=True)

    def test_signing_identity_is_selected_by_the_builder(self):
        with tempfile.TemporaryDirectory() as directory:
            security = Path(directory) / 'security'
            security.write_text('#!/bin/sh\necho \'1) TESTHASH "Developer ID Application: Fixture"\'\n')
            security.chmod(0o755)
            env = {'PATH': f'{directory}:/usr/bin:/bin',
                   'EARENDEL_SIGNING_IDENTITY': 'Developer ID Application: Fixture'}
            result = self.snippet('build-mac-app.sh', 'IDENTITY=', 'DIST=', env, directory)
            self.assertEqual((result.returncode, result.stdout.strip()),
                             (0, env['EARENDEL_SIGNING_IDENTITY']), result.stderr)

    def test_missing_notary_profile_stops_before_submission(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.snippet('notarize-mac-app.sh', 'profile=', 'app=', {}, directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('EARENDEL_NOTARY_PROFILE', result.stderr)

    def test_automatic_selection_requires_exactly_one_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            security = Path(directory) / 'security'
            env = {'PATH': f'{directory}:/usr/bin:/bin'}
            first = 'Developer ID Application: Fixture'
            second = 'Developer ID Application: Second Fixture'
            for names, expected in (([], None), ([first], first), ([first, second], None)):
                with self.subTest(names=names):
                    security.write_text('#!/bin/sh\n' + ''.join(
                        f'echo \'1) HASH "{name}"\'\n' for name in names))
                    security.chmod(0o755)
                    result = self.snippet('build-mac-app.sh', 'IDENTITY=', 'DIST=', env, directory)
                    if expected:
                        self.assertEqual((result.returncode, result.stdout.strip()), (0, expected))
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('EARENDEL_SIGNING_IDENTITY', result.stderr)
