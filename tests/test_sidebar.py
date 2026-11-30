"""The work window's sidebar (packaging/SidebarControls.swift, SessionsSidebarView in
WorkspaceViews.swift): the "Nuova sessione" row with its shortcut as keycaps, a search field as
tall as a regular control with an AA placeholder and a petrol focus ring, section labels followed by
a rule, a soft selected row. SidebarCheck.swift lays it out in a window that is never shown; set
EARENDEL_SIDEBAR_RENDER to a directory to also get the sidebar and the work window, light and dark,
with the column expanded and collapsed. No app
launch, no model, no network."""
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
class Sidebar(unittest.TestCase):
    def test_the_sidebar_rows_search_and_sections(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'SidebarControls.swift', 'Workspace.swift', 'Downloads.swift',
                    'Avatars.swift', 'CloudModels.swift', 'WorkspaceViews.swift', 'L10n.swift', 'SidebarCheck.swift')]
        render = os.environ.get('EARENDEL_SIDEBAR_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'sidebar-check'
            built = subprocess.run(['swiftc', '-parse-as-library', *TARGET, '-o', str(binary), *sources,
                                    '-framework', 'Cocoa', '-framework', 'WebKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary), *([render] if render else [])], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class SidebarWiring(unittest.TestCase):
    def test_the_build_and_the_window_use_the_new_sidebar(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertLess(sources.index('packaging/SidebarControls.swift'), sources.index('packaging/WorkspaceViews.swift'))
        self.assertNotIn('packaging/SidebarCheck.swift', sources)  # its own @main
        views = (PACKAGING / 'WorkspaceViews.swift').read_text()
        self.assertIn('SidebarActionRow(symbol:', views)
        self.assertIn('let ring = ParticleRing()', views)
        self.assertIn('title: L("Nuova sessione")', views)
        self.assertNotIn('Nuova conversazione', views + (PACKAGING / 'EarendelWindow.swift').read_text())
        # The list speaks of sessions too: no user-facing "conversazione" left in the sidebar strings.
        sidebar = views[views.index('final class SessionsSidebarView'):views.index('// MARK: - Title bar')]
        self.assertNotRegex('\n'.join(l for l in sidebar.splitlines() if '"' in l and '//' not in l), r'[Cc]onversazion')
        self.assertIn('SidebarSearchField(placeholder: L("Cerca…"))', views)
        self.assertNotIn('NSSearchField()', views)
        # Wide enough for "Nuova sessione" beside its keycaps (SidebarCheck checks the fit at 260).
        self.assertIn('static let sidebarWidth: CGFloat = 260', views)

    def test_the_column_collapses_the_macos_way(self):
        # sidebar.left beside the traffic lights and ⌃⌘S under Vista, titled Nascondi/Mostra barra
        # laterale; animated unless reduced motion; the state survives a relaunch in UserDefaults.
        # The geometry (toggle in the bar, chat at full width) is in WindowChromeCheck.swift.
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        controls = (PACKAGING / 'SidebarControls.swift').read_text()
        self.assertIn('"sidebar.left"', controls)
        self.assertIn('L("Nascondi barra laterale") : L("Mostra barra laterale")', controls)
        self.assertRegex(window, r'SidebarToggleButton\.title\(shown: true\), action: #selector\(ChatWindow\.toggleSessions\(_:\)\), '
                                 r'keyEquivalent: "s"\)\.keyEquivalentModifierMask = \[\.command, \.control\]')
        self.assertIn('menuItem.title = SidebarToggleButton.title(shown: sessionsShown)', window)
        self.assertIn('layout.toggle.action = #selector(toggleSessions(_:))', window)
        self.assertIn('layout.alignToggle(in: window)', window)
        toggle = window[window.index('@objc func toggleSessions'):]
        toggle = toggle[:toggle.index('\n    }\n')]
        self.assertIn('UserDefaults.standard.set(!hidden, forKey: "EarendelSessionsHidden")', toggle)
        self.assertIn('applyLayout(animated: true)', toggle)
        self.assertIn('!UserDefaults.standard.bool(forKey: "EarendelSessionsHidden")', window)
        self.assertIn('animated: animated && !EarendelLook.reducesMotion', window)
        # Impostazioni › Aspetto's choice or the Mac's own Reduce motion.
        self.assertIn('reduceMotion || NSWorkspace.shared.accessibilityDisplayShouldReduceMotion', (PACKAGING / 'Palette.swift').read_text())


if __name__ == '__main__':
    unittest.main()


class SessionRenameDelete(unittest.TestCase):
    def test_rename_and_delete_from_the_sidebar_the_tabs_and_the_menu(self):
        # 42 (final26): Rinomina and Elimina everywhere a session is; Elimina always asks first.
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        for wiring in ('sidebar.onRename = { [weak self] row in self?.renameSession(row.chatID, title: row.title) }',
                       'sidebar.onDelete = { [weak self] row in self?.deleteSession(row.chatID, title: row.title) }',
                       'layout.tabs.onMenu = { [weak self] index in self?.tabMenu(index) }',
                       '#selector(ChatWindow.renameShownSession(_:))', '#selector(ChatWindow.deleteShownSession(_:))'):
            self.assertIn(wiring, window)
        delete = window[window.index('private func deleteSession'):]
        delete = delete[:delete.index('\n    }\n')]
        self.assertLess(delete.index('ConfirmAction.ask('), delete.index('"DELETE", "/api/v1/chats/'), 'asks before deleting')
        self.assertIn('.forget(chat)', delete)  # the tab of the deleted session goes, through the one place that changes the shown chat
        rename = window[window.index('private func renameSession'):]
        rename = rename[:rename.index('\n    }\n')]
        self.assertIn('renamedTitle(field.stringValue, current: current)', rename)
        self.assertIn('body: ["chat": ["title": title]]', rename)
        # final26 live: the tab and the sidebar took the new name, the title atop the chat kept the
        # old one. The shown chat reloads once renamed, unless an answer is still coming in it.
        self.assertIn('chat == self.shownChat', rename)
        self.assertIn('self.webView?.reload()', rename)
        self.assertIn('"busy"', rename)
