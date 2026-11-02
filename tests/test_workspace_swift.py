"""The native workspace (design docs/design/journal-and-workspace-ui.md §3): its pure logic runs
(packaging/WorkspaceCheck.swift) and every app source listed by the build script compiles together.
Skipped where Swift is not installed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ['-target', 'arm64-apple-macosx13.0']


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class WorkspaceSwift(unittest.TestCase):
    def test_pure_logic(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'workspace-check'
            subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary),
                            str(ROOT / 'packaging/WindowChrome.swift'), str(ROOT / 'packaging/Workspace.swift'),
                            str(ROOT / 'packaging/L10n.swift'), str(ROOT / 'packaging/WorkspaceCheck.swift')],
                           check=True, capture_output=True, timeout=300)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('PASS', result.stdout)

    def test_the_app_sources_compile_together(self):
        script = (ROOT / 'scripts/build-mac-app.sh').read_text()
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', script, re.M)
        self.assertIn('packaging/Workspace.swift', sources)
        self.assertIn('packaging/WorkspaceViews.swift', sources)
        result = subprocess.run(['swiftc', '-typecheck', '-parse-as-library', *TARGET, *sources],
                                cwd=ROOT, capture_output=True, text=True, timeout=600)
        self.assertEqual(result.returncode, 0, result.stderr[-4000:])


if __name__ == '__main__':
    unittest.main()
