"""The menus' keys on any keyboard layout: ShortcutKeysCheck.swift builds the View menu's shortcut
items as installMenus does, lets AppKit finish launching (when it localizes key equivalents) and
presses ⌘=, ⌘+, ⌘-, ⌘0 and the terminal's ⌃⌘T as US and Italian keyboards send them. Live on final26
with «Italian - Pro» ⌘= had become ⌘* and ⌃` had become ⌃<; on final27c ⌃` could not be pressed at all
(` needs ⌥ there). No app launch, no host, no network."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
SOURCES = ('AppShortcuts.swift', 'QuickEntry.swift', 'L10n.swift', 'ShortcutKeysCheck.swift')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class ShortcutKeys(unittest.TestCase):
    def test_zoom_and_terminal_keys_on_any_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'shortcut-keys-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx14.0', '-o', str(binary),
                                    *[str(PACKAGING / name) for name in SOURCES], '-framework', 'Cocoa', '-framework', 'Carbon'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def test_the_view_menu_has_the_hidden_command_plus(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        menus = window[window.index('private func installMenus()'):window.index('final class ChatWindow')]
        self.assertIn('AppShortcuts.zoomInPlusItem(target: target, action: #selector(ChatWindow.zoomInterface(_:)))', menus)
        self.assertLess(menus.index('AppShortcuts.zoomInPlusItem'), menus.index('AppShortcuts.apply(to: main)'))

    def test_the_build_leaves_the_check_out(self):
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        self.assertNotIn('packaging/ShortcutKeysCheck.swift', build)  # its own @main


if __name__ == '__main__':
    unittest.main()
