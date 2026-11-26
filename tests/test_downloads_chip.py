"""Background model downloads in the work window (EAR-132): packaging/Downloads.swift turns the
host's `GET /earendel/status` → `downloads` (embedded engine, ai/progressive-startup) into the
status bar chip, its list and the notification when a model becomes usable. DownloadsCheck.swift
runs on the host test's fixture; the chip in the bar is checked by WindowChromeCheck.swift
(tests/test_setup_screen.py). No app, no engine, no network."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
TARGET = ['-target', 'arm64-apple-macosx13.0']


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class DownloadsChip(unittest.TestCase):
    def test_the_chip_logic(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'downloads-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary),
                                    str(PACKAGING / 'Downloads.swift'), str(PACKAGING / 'L10n.swift'), str(PACKAGING / 'DownloadsCheck.swift')],
                                   capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            runs = {}
            for language in ('it', 'en'):
                env = dict(os.environ, EARENDEL_LANGUAGE=language, EARENDEL_L10N_DIR=str(PACKAGING / 'en.lproj'),
                           EARENDEL_TEST_ISOLATION='1', EARENDEL_SUPPORT_DIR=str(Path(directory) / 'support'))
                runs[language] = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30, env=env)
        for language, ran in runs.items():
            self.assertEqual(ran.returncode, 0, f'{language}: {ran.stderr}')
            self.assertEqual(ran.stdout.strip(), 'PASS', language)


class DownloadsWiring(unittest.TestCase):
    def test_the_window_uses_the_host_routes(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('"/earendel/downloads/pause"', window)
        self.assertIn('"/earendel/downloads/resume"', window)
        self.assertIn('newlyUsable(since: self.lastDownloads)', window)
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertLess(sources.index('packaging/Downloads.swift'), sources.index('packaging/WorkspaceViews.swift'))
        self.assertNotIn('packaging/DownloadsCheck.swift', sources)


if __name__ == '__main__':
    unittest.main()
