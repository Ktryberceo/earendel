"""The cloud gate's native side (design docs/design/cloud-models.md): the pure logic behind the
status bar's chip and the Modelli cloud window runs (packaging/CloudCheck.swift), and the app's
sources still compile together with it. Skipped where Swift is not installed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ['-target', 'arm64-apple-macosx13.0']


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class CloudSwift(unittest.TestCase):
    def test_pure_logic(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'cloud-check'
            subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary),
                            str(ROOT / 'packaging/CloudModels.swift'), str(ROOT / 'packaging/L10n.swift'), str(ROOT / 'packaging/CloudCheck.swift')],
                           check=True, capture_output=True, timeout=300)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('PASS', result.stdout)

    def test_the_build_lists_the_cloud_sources(self):
        script = (ROOT / 'scripts/build-mac-app.sh').read_text()
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', script, re.M)
        self.assertIn('packaging/CloudModels.swift', sources)
        self.assertIn('packaging/CloudSettingsView.swift', sources)
        self.assertNotIn('packaging/CloudCheck.swift', sources, 'the check has its own @main')


if __name__ == '__main__':
    unittest.main()
