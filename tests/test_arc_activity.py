"""Native app: keep the Mac awake while Arc works and notify when it finishes. Compiles the pure
state logic with swiftc and runs its checks; no app, model or network."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


class ArcActivityTests(unittest.TestCase):
    def test_state_logic_checks_pass(self):
        swiftc = shutil.which('swiftc')
        if not swiftc:
            self.skipTest('swiftc missing')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'arc-activity-check'
            built = subprocess.run(
                [swiftc, '-parse-as-library', str(PACKAGING / 'ArcActivity.swift'),
                 str(PACKAGING / 'L10n.swift'), str(PACKAGING / 'ArcActivityCheck.swift'), '-o', str(binary)],
                capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'ok')

    def test_the_app_is_built_with_the_logic_and_wires_it(self):
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        self.assertIn('packaging/ArcActivity.swift', build)
        self.assertNotIn('packaging/ArcActivityCheck.swift', build)  # its own @main
        swift = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('/earendel/task-loop', swift)
        self.assertIn('/earendel/jobs', swift)
        self.assertIn('.idleSystemSleepDisabled', swift)
        self.assertIn('endActivity', swift)
        self.assertIn('UNUserNotificationCenter.current().delegate = arcActivity', swift)
        # Both settings live in Impostazioni › Generale and are on unless the person turns them off.
        sections = (PACKAGING / 'SettingsSections.swift').read_text()
        settings = (PACKAGING / 'SettingsWindow.swift').read_text()
        self.assertIn('[notifyKey: true, awakeKey: true]', sections)
        self.assertIn('ArcWorkSettings.notifyKey', settings)
        self.assertIn('ArcWorkSettings.awakeKey', settings)
        self.assertIn('settings.onWorkSettingsChanged = { [weak self] in self?.arcActivity.settingsChanged() }', swift)


if __name__ == '__main__':
    unittest.main()
