"""«Riavvia ora» after a language change (packaging/Relaunch.swift): live final27f, Earendel quit and
never opened again, because the waiter was a child process and launchd ends an app's job, children
included, when the app exits. The new copy is asked of LaunchServices before the quit and waits for
the old pid. RelaunchCheck.swift runs without launching anything."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class RelaunchCheck(unittest.TestCase):
    def test_the_new_copy_is_a_launch_services_instance_that_waits(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'relaunch-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    str(PACKAGING / 'Relaunch.swift'), str(PACKAGING / 'RelaunchCheck.swift'), '-framework', 'Cocoa'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def setUp(self):
        self.window = (PACKAGING / 'EarendelWindow.swift').read_text()
        start = self.window.index('func relaunch()')
        self.relaunch = self.window[start:self.window.index('\n}\n', start)]

    def test_no_child_process_carries_the_relaunch(self):
        self.assertNotIn('Process()', self.relaunch)
        self.assertNotIn('/bin/sh', self.relaunch)
        self.assertIn('Relaunch.start(', self.relaunch)

    def test_the_new_copy_waits_for_the_old_before_focus_existing_copy(self):
        launch = self.window[self.window.index('func applicationDidFinishLaunching'):self.window.index('func applicationShouldTerminateAfterLastWindowClosed')]
        self.assertLess(launch.index('Relaunch.predecessor()'), launch.index('focusExistingCopy()'))

    def test_the_quit_reply_comes_from_the_run_loop(self):
        should = self.window[self.window.index('func applicationShouldTerminate('):self.window.index('return .terminateLater')]
        self.assertIn('Relaunch.onMain { sender.reply(toApplicationShouldTerminate: true) }', should)
        self.assertNotIn('DispatchQueue.main.async { sender.reply', should)

    def test_the_build_compiles_it(self):
        build = (ROOT / 'scripts' / 'build-mac-app.sh').read_text()
        self.assertIn('packaging/Relaunch.swift', build)
        self.assertNotIn('packaging/RelaunchCheck.swift', build)  # its own @main


if __name__ == '__main__':
    unittest.main()
