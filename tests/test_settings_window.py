"""Impostazioni: one window with a section per group of settings (packaging/SettingsWindow.swift,
SettingsSections.swift). SettingsCheck.swift drives it without the app: every Earendel menu entry
opens its section and tab, the saved settings round-trip, the engine file keeps its other keys, the
buttons reach the work window's hooks. Set EARENDEL_SETTINGS_RENDER to a directory to also get PNGs.
The wiring tests read the sources. No app launch; the embedded pages may ask the local host (GET)."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
SOURCES = ('WindowChrome.swift', 'Palette.swift', 'SidebarControls.swift', 'Workspace.swift', 'Downloads.swift',
           'CloudModels.swift', 'WorkspaceViews.swift', 'CapabilitiesPage.swift', 'SettingsControls.swift', 'AgentsPanel.swift', 'Avatars.swift',
           'WorkspaceLocal.swift', 'MemoryPage.swift', 'ConnectorsPage.swift', 'ConnectedApps.swift', 'ConnectedAppsView.swift',
           'CloudSettingsView.swift', 'SettingsSections.swift', 'AppearanceSettings.swift', 'SettingsKit.swift', 'QuickEntry.swift', 'LayoutPresets.swift', 'AppShortcuts.swift', 'ArcSettings.swift', 'ArcActivity.swift',
           'TerminalFont.swift', 'SettingsArcPages.swift', 'SettingsWindow.swift', 'SettingsCheck.swift')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class SettingsWindow(unittest.TestCase):
    def test_sections_menu_entries_and_saved_settings(self):
        render = os.environ.get('EARENDEL_SETTINGS_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'settings-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *[str(PACKAGING / name) for name in SOURCES], '-framework', 'Cocoa', '-framework', 'WebKit', '-framework', 'Carbon'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            env = dict(os.environ, **({'EARENDEL_SETTINGS_RENDER': render} if render else {}))
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def setUp(self):
        self.window = (PACKAGING / 'EarendelWindow.swift').read_text()

    def test_the_build_compiles_the_sections(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        for name in ('SettingsSections.swift', 'LayoutPresets.swift', 'SettingsWindow.swift', 'CloudSettingsView.swift', 'ConnectedAppsView.swift'):
            self.assertIn('packaging/' + name, sources)
        self.assertNotIn('packaging/SettingsCheck.swift', sources)  # its own @main

    def test_every_menu_entry_opens_its_section(self):
        # The app menu is built from settingsMenuEntries; none of its entries acts on its own any more.
        self.assertIn('for (index, entry) in settingsMenuEntries.enumerated()', self.window)
        self.assertIn('#selector(ChatWindow.showSettingsSection(_:))', self.window)
        self.assertIn('settings.show(entry.section, pane: entry.pane)', self.window)
        self.assertRegex(self.window, r'"Impostazioni…"[^\n]*#selector\(ChatWindow\.showSettings\(_:\)\), keyEquivalent: ","')
        self.assertIn('sidebar.onSettings = { [weak self] in self?.showSettings(nil) }', self.window)
        for gone in ('toggleDeveloperEngine', 'toggleArcNotifications', 'toggleKeepAwake', 'ConnectedAppsWindow', 'CloudSettingsWindow',
                     'Usa il motore di sviluppo precedente'):
            self.assertNotIn(gone, self.window)

    def test_the_settings_window_gets_the_work_windows_actions(self):
        for hook in ('settings.onDownloadHeavy = { [weak self] in self?.installHeavy(nil) }',
                     'settings.onOpenProjects = { [weak self] in self?.openProjects(nil) }',
                     'settings.onVerify = { [weak self] host in self?.verifyEarendel(over: host) }',
                     'settings.onExportDiagnostics = { [weak self] host in self?.exportRuntimeDiagnostics(over: host) }',
                     'settings.onBackup = { [weak self] in self?.makeBackup(nil) }'):
            self.assertIn(hook, self.window)


if __name__ == '__main__':
    unittest.main()
