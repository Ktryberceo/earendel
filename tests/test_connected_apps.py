"""Native app: approve external clients (MCP apps, ACP editors) the first time they ask. Compiles
the pure logic with swiftc and runs its checks; no app, model or network."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


class ConnectedAppsTests(unittest.TestCase):
    def test_pending_logic_checks_pass(self):
        swiftc = shutil.which('swiftc')
        if not swiftc:
            self.skipTest('swiftc missing')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'connected-apps-check'
            built = subprocess.run(
                [swiftc, '-parse-as-library', str(PACKAGING / 'ConnectedApps.swift'),
                 str(PACKAGING / 'L10n.swift'), str(PACKAGING / 'ConnectedAppsCheck.swift'), '-o', str(binary)],
                capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'ok')

    def test_the_app_is_built_with_the_logic_and_asks(self):
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        self.assertIn('packaging/ConnectedApps.swift', build)
        self.assertNotIn('packaging/ConnectedAppsCheck.swift', build)  # its own @main
        swift = (PACKAGING / 'EarendelWindow.swift').read_text()
        for needle in ('/earendel/clients', '/earendel/clients/approve', '/earendel/clients/revoke',
                       'clientApprovals.start(token:', 'pendingClients(', 'clientPrompt('):
            self.assertIn(needle, swift)
        # App collegate is a tab of Impostazioni › Connessioni.
        self.assertIn('let connectedApps = ConnectedAppsView(token: "")', (PACKAGING / 'SettingsWindow.swift').read_text())

    def test_app_collegate_lists_revokes_and_answers_requests(self):
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        self.assertIn('packaging/ConnectedAppsView.swift', build)
        window = (PACKAGING / 'ConnectedAppsView.swift').read_text()
        for needle in ('class ConnectedAppsView', 'connectedClients(', 'clientRow(',
                       'revokePrompt(', '"/earendel/clients"', '"/earendel/clients/revoke"', '"/earendel/clients/approve"',
                       '"Revoca"', '"Consenti"', '"Non consentire"'):
            self.assertIn(needle, window)


if __name__ == '__main__':
    unittest.main()
