"""The Connettori page (packaging/ConnectorsPage.swift) and its sidebar row. ConnectorsCheck.swift lays it
out in a window that is never shown: one row per service the host sends, a token field only for a token
service waiting for its token, a browser button only for an OAuth service, writes off by default, the
waiting writes with Consenti and Rifiuta. Set EARENDEL_CONNECTORS_RENDER to a directory to also get
connectors-light.png and connectors-dark.png. The data and the policy are tested in
host/crates/host/src/connectors/tests.rs. No app launch, no model, no network."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class ConnectorsPage(unittest.TestCase):
    def test_the_page_draws_what_the_host_sends(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'SidebarControls.swift', 'Workspace.swift', 'Downloads.swift',
                    'Avatars.swift', 'CloudModels.swift', 'WorkspaceViews.swift', 'CapabilitiesPage.swift', 'SettingsControls.swift', 'ConnectorsPage.swift', 'L10n.swift', 'ConnectorsCheck.swift')]
        render = os.environ.get('EARENDEL_CONNECTORS_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'connectors-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *sources, '-framework', 'Cocoa', '-framework', 'WebKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary), *([render] if render else [])], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class ConnectorsWiring(unittest.TestCase):
    def test_the_build_the_sidebar_and_the_window_use_the_page(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertIn('packaging/ConnectorsPage.swift', sources)
        self.assertNotIn('packaging/ConnectorsCheck.swift', sources)  # its own @main
        views = (PACKAGING / 'WorkspaceViews.swift').read_text()
        self.assertIn('SidebarActionRow(symbol: "link", title: L("Connettori"), keys: [])', views)
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('pages.register(.connectors)', window)
        self.assertIn('.connectors: { [weak self] in if let self, let chat = self.webView { self.connectors.show(over: chat) } }', window)
        self.assertIn('sidebar.onConnectors = { open(.connectors) }', (PACKAGING / 'WorkspacePages.swift').read_text())
        # Opening any conversation leaves the page.
        self.assertRegex(window, r'private func navigate\(to path: String\) \{\n(?:[ \t]+[^\n]*\n)*?[ \t]+connectors\.hide\(\)\n')
        page = (PACKAGING / 'ConnectorsPage.swift').read_text()
        self.assertIn('"/earendel/connectors"', page)
        # The page never keeps a credential: no Keychain, no defaults, no file.
        for forbidden in ('SecItem', 'UserDefaults', 'write(to', 'FileManager'):
            self.assertNotIn(forbidden, page)


if __name__ == '__main__':
    unittest.main()
