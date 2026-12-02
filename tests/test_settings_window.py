"""Impostazioni: one window with a section per group of settings (packaging/SettingsWindow.swift,
SettingsSections.swift). SettingsCheck.swift drives it without the app: every Earendel menu entry
opens its section and tab, the saved settings round-trip, the engine file keeps its other keys, the
buttons reach the work window's hooks. Set EARENDEL_SETTINGS_RENDER to a directory to also get PNGs.
The wiring tests read the sources. No app launch; the embedded pages may ask the local host (GET)."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
SOURCES = ('WindowChrome.swift', 'Palette.swift', 'SidebarControls.swift', 'Workspace.swift', 'Downloads.swift',
           'CloudModels.swift', 'WorkspaceViews.swift', 'CapabilitiesPage.swift', 'SettingsControls.swift', 'AgentsPanel.swift', 'Avatars.swift',
           'WorkspaceLocal.swift', 'MemoryPage.swift', 'ConnectorsPage.swift', 'ConnectedApps.swift', 'ConnectedAppsView.swift',
           'CloudSettingsView.swift', 'ProviderAccounts.swift', 'ProvidersPage.swift', 'SettingsSections.swift', 'AppearanceSettings.swift', 'SettingsKit.swift', 'SettingsList.swift', 'QuickEntry.swift', 'LayoutPresets.swift', 'AppShortcuts.swift', 'ArcSettings.swift', 'ArcActivity.swift',
           'TerminalFont.swift', 'SettingsArcPages.swift', 'VoicePreview.swift', 'ModelSearch.swift', 'LocalModelLibrary.swift', 'SettingsWindow.swift', 'EngineAddress.swift', 'L10n.swift', 'SettingsCheck.swift')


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
            # Its language switch writes the host's language file: a temporary one, never the person's.
            support = Path(directory) / 'support'
            env = dict(os.environ, EARENDEL_SUPPORT_DIR=str(support), EARENDEL_TEST_ISOLATION='1',
                       **({'EARENDEL_SETTINGS_RENDER': render} if render else {}))
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120, env=env)
            # The switch ended on Italiano, and that landed in the temporary folder.
            written = (support / 'language').read_text() if (support / 'language').exists() else None
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')
        self.assertEqual(written, 'it\n')


class Wiring(unittest.TestCase):
    def setUp(self):
        self.window = (PACKAGING / 'EarendelWindow.swift').read_text()

    def test_the_build_compiles_the_sections(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        for name in ('SettingsSections.swift', 'LayoutPresets.swift', 'SettingsWindow.swift', 'CloudSettingsView.swift', 'ConnectedAppsView.swift'):
            self.assertIn('packaging/' + name, sources)
        self.assertNotIn('packaging/SettingsCheck.swift', sources)  # its own @main

    def test_the_native_logos_are_the_tiles_official_paths(self):
        # Founder decision 2026-11-25: official logos, unmodified (packaging/provider-icons/SOURCES.md).
        # The native app draws the same path data the selector's tiles carry, at the same place.
        page = (PACKAGING / 'ProvidersPage.swift').read_text()
        sources = (PACKAGING / 'provider-icons/SOURCES.md').read_text()
        sys.path.insert(0, str(ROOT / 'scripts'))
        from provider_logo_layout import layout
        # The mark's bounding box sits on the tile's centre; xAI's hairline tip fades at icon sizes, so
        # its mark moves 2 units right to look centred (packaging/provider-icons/SOURCES.md).
        optical = {'xai': 2.0}
        for family, case in (('openai', '"openai", "chatgpt"'), ('anthropic', '"anthropic"'), ('xai', '"xai"')):
            svg = (PACKAGING / f'provider-icons/{family}.svg').read_text()
            line = re.search(rf'case {re.escape(case)}: return Logo\((.*)\)$', page, re.M).group(1)
            paths = re.findall(r'"(M[^"]+)"', line)
            self.assertEqual(paths, re.findall(r'<path d="([^"]+)"', svg), family)
            x, y, scale = re.search(r'x: ([-\d.]+), y: ([-\d.]+), scale: ([\d.]+)', line).groups()
            self.assertIn(f'translate({x} {y}) scale({scale.lstrip("0")})', svg, family)
            cx, cy, cscale, _ = layout(paths)
            self.assertEqual((float(x), float(y), float(scale)), (round(cx + optical.get(family, 0), 3), cy, cscale), family)
            self.assertIn(f'`{family}.svg`', sources)
        # No cloud badge on any tile: the section and the selector's «Nel cloud» already say it.
        for svg in (PACKAGING / 'provider-icons').glob('*.svg'):
            self.assertNotIn('#f2f5f7', svg.read_text(), svg.name)
        self.assertNotIn('0xf2f5f7', page)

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

    def test_the_chats_heavy_link_opens_where_the_menus_arc_models_goes(self):
        """final26 inventory: the chat's /earendel/open-heavy link must open Arc's models, as the menu
        item does (Modelli › Sul Mac since the t3code proposal)."""
        block = self.window.split('url?.path == "/earendel/open-heavy"', 1)[1][:600]
        shown = re.search(r'settings\.show\(\.(\w+), pane: (\d+)\)', block)
        self.assertIsNotNone(shown, block)
        sections = (PACKAGING / 'SettingsSections.swift').read_text()
        entry = re.search(r'SettingsMenuEntry\(title: L\("Modelli di Arc…"\)[^\n]*section: \.(\w+), pane: (\d+)\)', sections)
        self.assertEqual(shown.groups(), entry.groups(), "the link and the menu item open the same page")
        section, pane = shown.group(1), int(shown.group(2))
        # Since the t3code proposal (2026-11-23) Arc's models are Modelli › Sul Mac.
        pages = re.search(rf'case \.{section}: return \[([^\]]*)\]', sections)
        names = [re.sub(r'^L\("|"\)$', '', n.strip()).strip('"') for n in pages.group(1).split(',')]
        self.assertEqual((section, names[pane]), ("models", "Sul Mac"), names)

    def test_no_label_says_come_oggi(self):
        # Founder decision 2026-11-02: «(come oggi)» leaves the labels; the default is just the default.
        for source in sorted(PACKAGING.glob('*.swift')):
            if not source.name.endswith('Check.swift'):
                self.assertNotIn('(come oggi)', source.read_text(), source.name)

    def test_the_settings_window_gets_the_work_windows_actions(self):
        for hook in (                     'settings.onOpenProjects = { [weak self] in self?.openProjects(nil) }',
                     'settings.onVerify = { [weak self] host in self?.verifyEarendel(over: host) }',
                     'settings.onExportDiagnostics = { [weak self] host in self?.exportRuntimeDiagnostics(over: host) }',
                     'settings.onBackup = { [weak self] in self?.makeBackup(nil) }'):
            self.assertIn(hook, self.window)


if __name__ == '__main__':
    unittest.main()


class ModelCatalogEnglish(unittest.TestCase):
    """Prova guidata 2026-11-27 (defect 9): in the English app every catalog model's description and
    badge was Italian. They come from the engine's catalog keyed by their Italian; the page reads them
    through the app's English table, so each one must be in it."""

    def test_every_catalog_text_has_english(self):
        import re
        root = Path(__file__).resolve().parents[1]
        offers = (root / 'host/crates/engine/src/offers.rs').read_text()
        table = (root / 'packaging/en.lproj/Localizable.strings').read_text()
        abouts = re.findall(r'about: "((?:[^"\\\\]|\\\\.)*)"', offers)
        self.assertGreaterEqual(len(abouts), 15)
        badges = ['Ci sta sul tuo Mac', 'Troppo grande per questo Mac', 'Contesto 256K pieno', 'Contesto fino a %@K', 'Vede le immagini', 'Consigliato']
        missing = [t for t in abouts + badges if f'"{t}" =' not in table]
        self.assertEqual(missing, [], 'add these to packaging/en.lproj/Localizable.strings')
        # The helper lives with the language code (L10n.swift) so every check program that reads cloud
        # models compiles with it.
        language = (root / 'packaging/L10n.swift').read_text()
        self.assertIn('func catalogText(', language)
        window = (root / 'packaging/SettingsWindow.swift').read_text()
        self.assertIn('catalogText(offer.about)', window)
