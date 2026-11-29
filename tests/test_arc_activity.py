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

    def test_the_window_performs_what_service_recovery_decides(self):
        # work-swift-app-2: the decisions are in ServiceRecovery (run above); the window only feeds it
        # the polls, the page's loads and the restarts' ends, and performs its actions.
        swift = (PACKAGING / 'EarendelWindow.swift').read_text()
        for feed in ('self.services.health(code: code, refused: refused)', 'self.services.engine(answered: answered, refused: refused)',
                     'perform(services.pageLoaded())', 'perform(services.pageFailed(cancelled:', 'self.services.restartEnded(ok: code == 0, reason: reason.text)',
                     'perform(services.pressed())', 'services.quit()'):
            self.assertIn(feed, swift)
        # The engine's version at its address (fix/engine-port: 11434 unless another program held it).
        self.assertIn('URLRequest(url: EngineAddress.url("/api/version"))', swift)
        self.assertIn('runPreparation(kind == .engine ? ["--engine"] : [], failure:', swift)
        self.assertIn('if let failure, let reason = preparationFailure(line) { failure(setupText(reason)) }', swift)
        # No decision is left in the window: the old flags are gone.
        for gone in ('serviceWatch', 'autoRestartTried', 'restartingServices', 'navigationFailures'):
            self.assertNotIn(gone, swift)
        # The engine alone: mac-setup.sh --engine runs ensure_ollama (a live engine is left as it is)
        # and exits before anything touches the host.
        setup = (ROOT / 'scripts/mac-setup.sh').read_text()
        branch = setup[setup.index('if [ "${1:-}" = "--engine" ]; then'):]
        branch = branch[:branch.index('\nfi\n')]
        self.assertIn('ensure_ollama', branch)
        self.assertIn('exit 0', branch)
        self.assertNotIn('ensure_task_loop', branch)
        self.assertLess(setup.index('"--engine"'), setup.index('\nif stack_ready; then'))
        ensure_engine = setup[setup.index('ensure_engine() {'):]
        self.assertIn('if engine_is_up; then\n    return 0', ensure_engine[:300])


if __name__ == '__main__':
    unittest.main()
