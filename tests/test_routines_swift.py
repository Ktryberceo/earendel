"""The Routine page (packaging/RoutinesView.swift): reading the host's routines, the Italian
wording, AA contrast in light and dark with the logo's colours only, and the layout of the list,
the empty state and the editor. RoutinesCheck.swift lays it out in a window that is never shown;
set EARENDEL_ROUTINES_RENDER to a directory to also get the PNGs. No app launch, no model, no
network. The host side is tested in host/crates/host/src/routines/."""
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
class RoutinesPage(unittest.TestCase):
    def test_list_editor_empty_state_and_contrast(self):
        sources = [str(PACKAGING / name) for name in
                   ('Palette.swift', 'SidebarControls.swift', 'RoutinesView.swift', 'L10n.swift', 'RoutinesCheck.swift')]
        render = os.environ.get('EARENDEL_ROUTINES_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'routines-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'WebKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary), *([render] if render else [])], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class RoutinesWiring(unittest.TestCase):
    def test_the_build_the_sidebar_and_the_window_use_the_page(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertIn('packaging/RoutinesView.swift', sources)
        self.assertNotIn('packaging/RoutinesCheck.swift', sources)  # its own @main
        views = (PACKAGING / 'WorkspaceViews.swift').read_text()
        self.assertIn('SidebarActionRow(symbol: "clock.arrow.circlepath", title: L("Routine"), keys: [])', views)
        # The row sits under the other page rows, after Capacità (coordinator's order, 2026-10-30).
        self.assertIn('NSStackView(views: [newRow, agentsRow, artifactsRow, capabilitiesRow, routinesRow, memoryRow, terminalRow, connectorsRow])', views)
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('.routines: { [weak self] in self?.showRoutines() }', window)
        self.assertIn('sidebar.onRoutines = ', (PACKAGING / 'WorkspacePages.swift').read_text())
        # The routines get every sign-in through setToken, not only the launch's (test_chat_sign_in).
        self.assertIn('startRoutines(token: token)', window)
        # Opening a chat leaves the page: navigating hides the page before the chat moves (other pages are hidden there too).
        self.assertRegex(window, r'private func navigate\(to path: String\) \{\n(?:[ \t]+[^\n]*\n)*?[ \t]+pages\.reveal\(nil\)\n(?:[ \t]+[^\n]*\n)*?[ \t]+let source = ')

    def test_runs_open_in_an_unseen_page_with_the_windows_scripts_and_report_back(self):
        page = (PACKAGING / 'RoutinesView.swift').read_text()
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        for route in ('"/claim"', '"/started"', '"/failed"'):
            self.assertIn(route, page)
        self.assertIn('URLQueryItem(name: "q", value: text)', page)
        self.assertIn('addUserScript(startupScript(session: LocalSession(token: token', window)
        self.assertIn('view.alphaValue = 0', window)
        # It carries the login: only the local chat, no downloads, no new windows.
        self.assertIn('view.navigationDelegate = self', page)
        self.assertIn('routineNavigationAllowed(action.request.url)', page)
        self.assertIn('windowFeatures: WKWindowFeatures) -> WKWebView? { nil }', page)


if __name__ == '__main__':
    unittest.main()
