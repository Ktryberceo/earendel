"""The Capacità page (packaging/CapabilitiesPage.swift) and its sidebar row. CapabilitiesCheck.swift
lays it out in a window that is never shown: one row per tool the host sends, a switch only where
the host offers one, reasons for what is unavailable, models with their context, AA contrast in
both appearances. Set EARENDEL_CAPABILITIES_RENDER to a directory to also get
capabilities-light.png and capabilities-dark.png. The data itself is tested in
host/crates/host/src/capabilities.rs. No app launch, no model, no network."""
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
class CapabilitiesPage(unittest.TestCase):
    def test_the_page_draws_what_the_host_sends(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'SidebarControls.swift', 'Workspace.swift', 'Downloads.swift',
                    'Avatars.swift', 'CloudModels.swift', 'WorkspaceViews.swift', 'CapabilitiesPage.swift', 'L10n.swift', 'CapabilitiesCheck.swift')]
        render = os.environ.get('EARENDEL_CAPABILITIES_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'capabilities-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *sources, '-framework', 'Cocoa', '-framework', 'WebKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary), *([render] if render else [])], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class CapabilitiesWiring(unittest.TestCase):
    def test_the_build_the_sidebar_and_the_window_use_the_page(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertIn('packaging/CapabilitiesPage.swift', sources)
        self.assertNotIn('packaging/CapabilitiesCheck.swift', sources)  # its own @main
        views = (PACKAGING / 'WorkspaceViews.swift').read_text()
        self.assertIn('SidebarActionRow(symbol: "square.grid.2x2", title: L("Capacità"), keys: [])', views)
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('.capabilities: { [weak self] in if let self, let chat = self.webView { self.capabilities.show(over: chat) } }', window)
        self.assertIn('sidebar.onCapabilities = ', (PACKAGING / 'WorkspacePages.swift').read_text())
        # Opening any conversation leaves the page.
        self.assertRegex(window, r'private func navigate\(to path: String\) \{\n\s+capabilities\.hide\(\)')
        page = (PACKAGING / 'CapabilitiesPage.swift').read_text()
        self.assertIn('"/earendel/capabilities"', page)


if __name__ == '__main__':
    unittest.main()
