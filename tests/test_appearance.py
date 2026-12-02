"""Impostazioni › Aspetto (packaging/AppearanceSettings.swift, the page in SettingsWindow.swift).
AppearanceCheck.swift runs without the app: every accent is AA in both themes, the choices are saved
and travel with Esporta/Importa, the native look follows them, the page's controls save and apply at
once, and the chat's CSS does what it says in a real WKWebView with chat.css and Open WebUI's classes.
Set EARENDEL_APPEARANCE_RENDER to a directory to also get PNGs. The wiring tests read the sources."""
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
           'CloudSettingsView.swift', 'ProviderAccounts.swift', 'ProvidersPage.swift', 'SettingsSections.swift', 'AppearanceSettings.swift', 'SettingsKit.swift', 'SettingsList.swift', 'QuickEntry.swift',
           'LayoutPresets.swift', 'AppShortcuts.swift', 'ArcSettings.swift', 'ArcActivity.swift', 'TerminalFont.swift', 'SettingsArcPages.swift', 'VoicePreview.swift', 'ModelSearch.swift', 'LocalModelLibrary.swift', 'SettingsWindow.swift', 'EngineAddress.swift', 'L10n.swift', 'AppearanceCheck.swift')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class Appearance(unittest.TestCase):
    def test_contrast_saving_native_look_chat_css_and_page(self):
        render = os.environ.get('EARENDEL_APPEARANCE_RENDER')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'appearance-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *[str(PACKAGING / name) for name in SOURCES], '-framework', 'Cocoa', '-framework', 'WebKit', '-framework', 'Carbon'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            env = dict(os.environ, EARENDEL_CHAT_CSS=str(PACKAGING / 'brand/chat.css'), EARENDEL_LOADER_JS=str(PACKAGING / 'loader.js'),
                       **({'EARENDEL_APPEARANCE_RENDER': render} if render else {}))
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def setUp(self):
        self.window = (PACKAGING / 'EarendelWindow.swift').read_text()

    def test_the_build_compiles_the_section(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertIn('packaging/AppearanceSettings.swift', sources)
        self.assertNotIn('packaging/AppearanceCheck.swift', sources)  # its own @main

    def test_the_chat_gets_the_style_at_start_and_on_every_change(self):
        # At document start (every load and reload) and live after a change, without reloading the page.
        self.assertIn('AppearanceSettings(.standard).pageScript(systemReduceMotion:', self.window)
        self.assertIn('forName: AppearanceSettings.changed', self.window)
        self.assertIn('self.reloadWithWorkspaceScript(reload: false)', self.window)
        # The View › Aspetto menu applies the theme the same way.
        self.assertIn('applyEverywhere(AppearanceSettings(.standard), syncReasoning: false)', self.window)

    def test_the_interface_scale_zooms_the_page_with_its_shortcuts(self):
        self.assertIn('view.pageZoom = CGFloat(AppearanceSettings(.standard).interfaceScale) / 100', self.window)
        self.assertIn('self.webView?.pageZoom = CGFloat(look.interfaceScale) / 100', self.window)
        for key in ('"="', '"-"', '"0"'):
            self.assertRegex(self.window, r'#selector\(ChatWindow\.zoomInterface\(_:\)\), keyEquivalent: ' + re.escape(key))
        # One Ingrandisci only (final26 #13).
        self.assertEqual(self.window.count('addItem(withTitle: L("Ingrandisci")'), 1)
        self.assertNotIn('isAlternate', self.window[self.window.index('let zoomIn'):self.window.index('L("Rimpicciolisci")')])

    def test_command_w_closes_the_window_in_front(self):
        close = self.window[self.window.index('@objc func closeTab(_ sender: Any?)'):]
        close = close[:close.index('\n    }\n')]
        self.assertIn('if let front = NSApp.keyWindow, front !== window', close)
        self.assertIn('front.performClose(sender)', close)

    def test_the_chat_style_never_touches_the_bundle(self):
        # CSS variables and rules on Open WebUI's classes, plus its own settings route; no file of the bundle.
        source = (PACKAGING / 'AppearanceSettings.swift').read_text()
        self.assertNotIn('open_webui/frontend', source)
        self.assertIn("/api/v1/users/user/settings/update", source)


if __name__ == '__main__':
    unittest.main()
