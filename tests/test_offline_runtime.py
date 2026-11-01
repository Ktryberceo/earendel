"""The window's offline behaviour (packaging/EarendelWindow.swift): no Docker probe, no Ollama download
offer under the embedded engine, a backup made by earendel-setup without Docker or gpg.

The Swift sources are read as text for what they must or must not say, and type-checked with swiftc
when it is there (the build compiles the same files). The app is never launched.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOW = (ROOT / 'packaging/EarendelWindow.swift').read_text()
# The files the build compiles into the app's binary (scripts/build-mac-app.sh, its swiftc call).
_SWIFTC = re.search(r'^swiftc .*?-framework', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M | re.S).group(0)
SOURCES = re.findall(r'packaging/(\w+\.swift)', _SWIFTC)


def function(name):
    match = re.search(r'^(?:private )?func ' + name + r'\(.*?^\}\n', WINDOW, re.M | re.S)
    if not match:
        raise AssertionError(f'{name} not found in EarendelWindow.swift')
    return match.group(0)


class Window(unittest.TestCase):
    def test_docker_is_asked_only_when_setup_chose_the_chat_in_docker(self):
        body = function('localAccount')
        self.assertIn('mode == "docker"', body)
        self.assertNotIn('mode != "native"', body)

    def test_the_old_heavy_panel_is_gone_and_heavy_downloads_like_the_others(self):
        # final26 point 10: no separate Heavy window; the engine downloads Heavy in the background and
        # Impostazioni › Modelli di Arc offers «Scarica e configura» where it stopped.
        for gone in ('installHeavy', 'refreshHeavy', 'heavyActionPressed', '--install-heavy', 'Apri chat Heavy', 'heavyTimer', 'scheduledTimer(withTimeInterval: 3'):
            self.assertNotIn(gone, WINDOW)
        # Modelli di Arc lives under Fornitori › Arc since the Fornitori rework (test_settings_window).
        self.assertIn('settings.show(.providers, pane: 3)', WINDOW)

    def test_the_backup_runs_earendel_setup_without_docker_or_gpg(self):
        body = function('runBackup')
        self.assertIn('earendel-setup', body)
        self.assertIn('"backup"', body)
        self.assertNotIn('stackRoot', body)
        self.assertNotIn('backup.sh', body)
        self.assertNotIn('/opt/homebrew', body)

    @unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
    def test_the_window_type_checks(self):
        result = subprocess.run(['swiftc', '-typecheck', '-parse-as-library', '-target', 'arm64-apple-macosx13.0',
                                 *[str(ROOT / 'packaging' / s) for s in SOURCES]],
                                capture_output=True, text=True, timeout=600)
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])


if __name__ == '__main__':
    unittest.main()
