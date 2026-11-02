"""Quick Entry (packaging/QuickEntry.swift): the global shortcut (default ⌃⌥Spazio), what is
refused and why, the sessions offered, the panel's Invio/Esc and the text kept on a failure.
QuickEntryCheck.swift drives it without the app: no global shortcut is registered, no model, no
network. The wiring tests read the sources: the build compiles it, Impostazioni › Generale shows
the setting, and the chat window sends through the page's own box and button."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class QuickEntryCheck(unittest.TestCase):
    def test_shortcut_conflicts_targets_and_panel(self):
        sources = [str(PACKAGING / name) for name in ('QuickEntry.swift', 'AppShortcuts.swift', 'L10n.swift', 'QuickEntryCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'quick-entry-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *sources, '-framework', 'Cocoa', '-framework', 'Carbon'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class QuickEntryWiring(unittest.TestCase):
    def test_the_build_compiles_it_and_links_carbon(self):
        script = (ROOT / 'scripts/build-mac-app.sh').read_text()
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', script, re.M)
        self.assertIn('packaging/QuickEntry.swift', sources)
        self.assertNotIn('packaging/QuickEntryCheck.swift', sources)  # its own @main
        self.assertIn('-framework Carbon', script)

    def test_generale_has_the_setting(self):
        settings = (PACKAGING / 'SettingsWindow.swift').read_text()
        general = settings[settings.index('private func generalPage()'):settings.index('private func modelsPage()')]
        self.assertIn('QuickEntryShortcutControl(toggle: SettingsControl.toggle(nil, nil)', settings)
        self.assertIn('SettingsRow("quickEntry", control: quickEntry.enabled), quickEntryRow', general)

    def test_the_app_registers_the_shortcut_and_sends_through_the_chat(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('chat.startQuickEntry()', window)
        self.assertIn('QuickEntryHotKeyCenter.shared.action = { [weak self] in self?.quickEntry.toggle() }', window)
        self.assertIn('QuickEntryHotKeyCenter.shared.start()', window)
        send = window[window.index('fileprivate func quickEntrySend'):]
        # A new session the way "+" opens it, a recent one the way a sidebar row does, then the page's script.
        self.assertIn('case .new: newConversation(nil)', send)
        self.assertIn('case .chat: navigate(to: target.path)', send)
        self.assertIn('callAsyncJavaScript(QuickEntrySend.script, arguments: ["text": text, "chat": target.chatID ?? ""]', send)
        # The routines press the same button: one send path for everything that writes to the chat.
        self.assertIn("getElementById('send-message-button')", (PACKAGING / 'RoutinesView.swift').read_text())

    def test_dictation_has_a_place_but_is_not_implemented_here(self):
        entry = (PACKAGING / 'QuickEntry.swift').read_text()
        self.assertIn('var dictate: ((@escaping (String) -> Void) -> Void)?', entry)
        self.assertNotIn('AVFoundation', entry)
        self.assertNotIn('audio/transcriptions', entry)


if __name__ == '__main__':
    unittest.main()
