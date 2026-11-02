"""Finestra and Aiuto menus (final26): the standard Window items, and Aiuto di Earendel, a native
window with the app's own help (packaging/HelpWindow.swift, checked by HelpCheck.swift). No app
launch, no model, no network."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class HelpWindowCheck(unittest.TestCase):
    def test_the_help_window_opens_with_every_section(self):
        sources = [str(PACKAGING / name) for name in ('WindowChrome.swift', 'HelpWindow.swift', 'L10n.swift', 'HelpCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'help-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary), *sources,
                                    '-framework', 'Cocoa'], capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def setUp(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        start = window.index('private func installMenus()')
        self.menus = window[start:window.index('\n}\n', start)]
        self.window = window

    def test_finestra_has_the_standard_items_and_lists_the_windows(self):
        finestra = self.menus[self.menus.index('NSMenu(title: L("Finestra"))'):self.menus.index('NSApp.windowsMenu = window')]
        for title, selector in [('Riduci a icona', 'NSWindow.performMiniaturize'), ('Zoom', 'NSWindow.performZoom'),
                                ('Porta tutto in primo piano', 'NSApplication.arrangeInFront')]:
            # A text the person reads goes through L("…") (docs/i18n.md); Zoom is the same in both.
            self.assertRegex(finestra, re.escape(f'"{title}"') + r'\)?' + re.escape(f', action: #selector({selector}(_:))'))
        self.assertIn('NSUserInterfaceItemIdentifier("minimize")', finestra)
        self.assertIn('NSApp.windowsMenu = window', self.menus)

    def test_aiuto_opens_earendels_help(self):
        aiuto = self.menus[self.menus.index('NSMenu(title: L("Aiuto"))'):self.menus.index('NSApp.helpMenu = help')]
        self.assertIn('EarendelHelp.title, action: #selector(ChatWindow.showHelp(_:)), keyEquivalent: "?"', aiuto)
        self.assertIn('NSUserInterfaceItemIdentifier("help")', aiuto)
        self.assertIn('#selector(ChatWindow.replayOnboarding(_:))', aiuto)
        self.assertIn('#selector(ChatWindow.showShortcutsSettings(_:))', aiuto)
        self.assertIn('NSApp.helpMenu = help', self.menus)
        self.assertIn('helpWindow.show()', self.window)
        # The menus come before the person's keys are applied, so Scorciatoie covers them too.
        self.assertLess(self.menus.index('NSApp.helpMenu = help'), self.menus.index('AppShortcuts.apply(to: main)'))
        shortcuts = (PACKAGING / 'AppShortcuts.swift').read_text()
        self.assertIn('AppShortcut("minimize", L("Riduci a icona"), L("Finestra"), kVK_ANSI_M)', shortcuts)
        self.assertIn('AppShortcut("help", L("Aiuto di Earendel"), L("Aiuto"), kVK_ANSI_Slash, [.command, .shift])', shortcuts)

    def test_the_build_compiles_the_help(self):
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', (ROOT / 'scripts/build-mac-app.sh').read_text(), re.M)
        self.assertIn('packaging/HelpWindow.swift', sources)
        self.assertNotIn('packaging/HelpCheck.swift', sources)



class HelpText(unittest.TestCase):
    def test_the_help_describes_this_app(self):
        # final26 live: the help named Ollama (the engine is Earendel's own) and sent the person to
        # Impostazioni › Spazio di lavoro to import a folder (it is the Progetti window's button).
        help_text = (PACKAGING / 'HelpWindow.swift').read_text()
        self.assertNotIn('Ollama', help_text)
        self.assertNotIn('Spazio di lavoro', help_text)
        self.assertIn('Importa cartella…', help_text)
        self.assertIn('Importa cartella…', (PACKAGING / 'DeveloperWindow.swift').read_text())

if __name__ == '__main__':
    unittest.main()
