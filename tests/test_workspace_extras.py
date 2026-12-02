"""Avatars, Impostazioni, Memoria and Terminale (packaging/Avatars.swift, SettingsWindow.swift,
MemoryPage.swift, TerminalPage.swift, WorkspaceLocal.swift). WorkspaceExtrasCheck.swift drives them
without the app: the account's journals and receipts in a temporary folder laid out as the host
writes them, the avatars drawn and measured (logo palette, AA), the settings window through its
controls, the two pages fed with states. Set EARENDEL_EXTRAS_RENDER to a directory to also get PNGs.
The wiring tests read the sources. No app launch, no host, no network."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
NEW = ('Avatars.swift', 'QuickEntry.swift', 'LayoutPresets.swift', 'ModelSearch.swift', 'LocalModelLibrary.swift', 'SettingsWindow.swift', 'MemoryPage.swift', 'TerminalPage.swift', 'WorkspaceLocal.swift')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class WorkspaceExtras(unittest.TestCase):
    def test_avatars_settings_memory_and_terminal(self):
        sources = [str(PACKAGING / name) for name in
                   ('WindowChrome.swift', 'Palette.swift', 'SidebarControls.swift', 'Workspace.swift', 'Downloads.swift',
                    'CloudModels.swift', 'WorkspaceViews.swift', 'CapabilitiesPage.swift', 'SettingsControls.swift', 'AgentsPanel.swift', 'SettingsSections.swift', 'AppearanceSettings.swift', 'SettingsKit.swift', 'SettingsList.swift',
                    'CloudSettingsView.swift', 'ProviderAccounts.swift', 'ProvidersPage.swift', 'ConnectedApps.swift', 'ConnectedAppsView.swift', 'ConnectorsPage.swift', 'AppShortcuts.swift', 'ArcSettings.swift', 'TerminalFont.swift', 'SettingsArcPages.swift', 'VoicePreview.swift', 'ArcActivity.swift', *NEW, 'EngineAddress.swift', 'L10n.swift', 'WorkspaceExtrasCheck.swift')]
        render = os.environ.get('EARENDEL_EXTRAS_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'extras-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *sources, '-framework', 'Cocoa', '-framework', 'WebKit'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            env = dict(os.environ, **({'EARENDEL_EXTRAS_RENDER': render} if render else {}))
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def setUp(self):
        self.window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.views = (PACKAGING / 'WorkspaceViews.swift').read_text()

    def test_the_build_compiles_the_new_sources(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        for name in NEW:
            self.assertIn('packaging/' + name, sources)
        self.assertNotIn('packaging/WorkspaceExtrasCheck.swift', sources)  # its own @main
        self.assertLess(sources.index('packaging/Avatars.swift'), sources.index('packaging/WorkspaceViews.swift'))

    def test_the_sidebar_has_memoria_terminale_and_the_settings_row(self):
        self.assertIn('SidebarActionRow(symbol: "brain.head.profile", title: L("Memoria"), keys: [])', self.views)
        self.assertIn('SidebarActionRow(symbol: "list.bullet.clipboard", title: L("Attività di Arc"), keys: [])', self.views)
        self.assertIn('SidebarActionRow(symbol: "gearshape", title: L("Impostazioni"), keys: ["⌘", ","])', self.views)
        # Arc's avatar on Agenti, the person's on Impostazioni, both following the saved choice.
        self.assertIn('(agentsRow, AvatarArt.arc(avatars.arc, side: 20))', self.views)
        self.assertIn('(settingsRow, AvatarArt.person(avatars, side: 20))', self.views)
        pages = (PACKAGING / 'WorkspacePages.swift').read_text()
        self.assertIn('case artifacts, capabilities, routines, memory, terminal', pages)
        self.assertIn('sidebar.onMemory = { open(.memory) }', pages)
        self.assertIn('sidebar.onTerminal = { open(.terminal) }', pages)

    def test_the_window_opens_the_pages_and_the_settings(self):
        self.assertIn('pages.register(.memory) { [weak self] in self?.memory.view }', self.window)
        # Attività di Arc (every chat's work) over the chat; the side panel's Background activity is
        # the open chat's own (founder, 2026-11-30).
        self.assertIn('.terminal: { [weak self] in if let self, let chat = self.webView { self.terminal.show(over: chat, token: self.client.token) } }', self.window)
        self.assertIn('panelHost.place(panelActivity.view)', self.window)
        self.assertIn('sidebar.onSettings = { [weak self] in self?.showSettings(nil) }', self.window)
        # Impostazioni… under the app menu, ⌘, as on every Mac app.
        self.assertRegex(self.window, r'"Impostazioni…"[^\n]*#selector\(ChatWindow\.showSettings\(_:\)\), keyEquivalent: ","')
        # Opening a conversation leaves every page, the new ones included.
        self.assertRegex(self.window, r'private func navigate\(to path: String\) \{\n\s+capabilities\.hide\(\)\n\s+memory\.hide\(\)\n\s+terminal\.hide\(\)')

    def test_the_chat_gets_the_avatars_and_the_project_files(self):
        # The page learns both from the app (loader.js draws them); nothing reaches the host but
        # the person's own profile image, through Open WebUI's own profile route.
        self.assertIn('window.__earendelAvatars', self.window)
        self.assertIn('window.__earendelProjectFiles', self.window)
        self.assertIn('/api/v1/auths/update/profile"', self.window)
        # The list comes from the host (ai/at-references), so it names the project the turn reads.
        self.assertIn('"/earendel/chat-files?chat=" + query', self.window)
        local = (PACKAGING / 'WorkspaceLocal.swift').read_text()
        self.assertNotIn('.earendel-jobs', local.split('///', 1)[0] + ''.join(l for l in local.splitlines(True) if '//' not in l))

    def test_the_window_opens_a_path_as_data_not_as_code(self):
        # A job's chat id comes from the journal: navigate(to:) passes the path as a JSON string.
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        body = window[window.index('private func navigate(to path: String)'):]
        body = body[:body.index('\n    }\n')]
        self.assertIn('JSONSerialization.data(withJSONObject: path, options: [.fragmentsAllowed])', body)
        self.assertNotIn("('\\(path)')", body)
        self.assertIn('flatMap(plainChatID)', (PACKAGING / 'WorkspaceLocal.swift').read_text())

    def test_the_pages_read_what_exists(self):
        terminal = (PACKAGING / 'TerminalPage.swift').read_text()
        self.assertIn('"/earendel/agents"', terminal)
        self.assertIn('"/earendel/agents/\\(path)/stop"', terminal)
        self.assertIn('WorkspaceLocal.journals(account: account, limit: limit, project: project)', terminal)
        memory = (PACKAGING / 'MemoryPage.swift').read_text()
        # personal_memory.rs (ai/personal-memory): a list of entries and proposals.
        self.assertIn('static let base = "/earendel/memory"', memory)
        for route in ('"/entries"', '"/entries/" + id', '"/confirm"', '"/cloud"', '"DELETE"'):
            self.assertIn(route, memory)

    def test_the_new_strings_are_italian(self):
        english = re.compile(r'"(?:[^"\\]|\\.)*\b(?:Settings|Memory|Save|Cancel|Stop|Running|Exit|Remove|Choose|Loading|Back)\b(?:[^"\\]|\\.)*"')
        for name in NEW:
            text = (PACKAGING / name).read_text()
            shown = [line for line in text.splitlines() if '"' in line and not line.strip().startswith('//')
                     and 'forKey' not in line and 'Notification.Name' not in line and 'label: "' not in line]
            self.assertEqual([l for l in shown if english.search(l)], [], name)


if __name__ == '__main__':
    unittest.main()
