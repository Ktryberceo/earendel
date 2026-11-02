"""Impostazioni added by ai/settings-complete: ArcSettingsCheck.swift checks the effect of each
setting without the app (which notification goes out, the menu's keys, the host's file, the chats
auto-archive picks, the terminal's variables, the repositories found, the voice). The wiring tests
read the sources the app is built from. No app launch, no host, no network."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
SOURCES = ('Palette.swift', 'ArcSettings.swift', 'AppShortcuts.swift', 'QuickEntry.swift', 'ArcActivity.swift',
           'TerminalScreen.swift', 'TerminalFont.swift', 'ShellTerminal.swift', 'L10n.swift', 'ArcSettingsCheck.swift')


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class ArcSettingsEffect(unittest.TestCase):
    def test_each_setting_changes_what_the_app_does(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'arc-settings-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *[str(PACKAGING / name) for name in SOURCES], '-framework', 'Cocoa', '-framework', 'Carbon'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def setUp(self):
        self.window = (PACKAGING / 'EarendelWindow.swift').read_text()

    def test_the_build_compiles_the_new_files(self):
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        for name in ('AppShortcuts.swift', 'ArcSettings.swift', 'SettingsArcPages.swift'):
            self.assertIn('packaging/' + name, build)
        self.assertNotIn('packaging/ArcSettingsCheck.swift', build)  # its own @main

    def test_notifications_go_through_their_kind(self):
        self.assertIn('fresh.filter { ArcNotice.of(result: $0.result)?.allowed(.standard) == true }', self.window)
        self.assertIn('guard ArcNotice.background.allowed(.standard) else { return }', self.window)
        self.assertIn('self.arcActivity.sessionsChanged(rows)', self.window)
        self.assertIn('if ArcNotice.approval.allowed(.standard) {', self.window)
        self.assertIn('settings.onTestNotification = { [weak self] done in self?.arcActivity.postTest(done) }', self.window)

    def test_menus_take_the_chosen_keys(self):
        self.assertIn('AppShortcuts.apply(to: main)', self.window)
        changed = self.window[self.window.index('settings.onShortcutsChanged = {'):]
        changed = changed[:changed.index('\n        }\n')]
        self.assertIn('AppShortcuts.apply(to: NSApp.mainMenu)', changed)
        self.assertIn('self?.showShortcutKeys()', changed, 'the sidebar draws the keys in use (final26)')
        for ident in ('"settings"', '"newSession"', '"previousTab"', '"toggleRightColumn"', '"selectAll"'):
            self.assertIn('NSUserInterfaceItemIdentifier(' + ident + ')', self.window)
        self.assertIn('AppShortcuts.isDictation(event)', (PACKAGING / 'QuickEntry.swift').read_text())

    def test_sessions_workspace_and_voice_reach_their_place(self):
        self.assertIn('self.autoArchive(rows)', self.window)
        self.assertIn('picker.directoryURL', (PACKAGING / 'DeveloperWindow.swift').read_text())
        self.assertIn('extra: WorkspaceSettings.env()', (PACKAGING / 'ProjectPanel.swift').read_text())
        self.assertIn('WorkspaceSettings.folderKey', (PACKAGING / 'ProjectPanel.swift').read_text())
        dictation = (PACKAGING / 'QuickEntryDictation.swift').read_text()
        self.assertIn('dictation.stop(language: VoiceSettings.language())', dictation)
        self.assertIn('VoiceSettings.maxSeconds()', dictation)
        self.assertIn('VoiceSettings.chatScript()', self.window)


    def test_arcs_commands_wait_for_the_card(self):
        # final26 points 33 and 40: read at every poll, one card for commands and connectors, in its chat.
        self.assertIn('if running != nil { readConfirmations() }', self.window)
        self.assertIn('arcActivity.presentConfirmation = { [weak self] card, done in self?.showConfirmation(card, done) }', self.window)
        self.assertIn('alert.addButton(withTitle: title).keyEquivalent = index == 0 ? "\\r" : ""', self.window)
        self.assertIn('if let chat = card.chatID, chat != shownChat { openChat(chat) }', self.window)
        self.assertIn('("/earendel/commands", 0), ("/earendel/connectors", 1)', self.window)
        self.assertIn('earendel_host::command_approval::install();', (ROOT / 'host/crates/host/src/bin/earendel-host.rs').read_text())
        self.assertIn('crate::command_approval::installed()', (ROOT / 'host/crates/job/src/tool_loop.rs').read_text())
        self.assertIn('earendel_job::command_approval::installed()', (ROOT / 'host/crates/host/src/chat_commands/sandbox.rs').read_text())


if __name__ == '__main__':
    unittest.main()


class ZoomWiring(unittest.TestCase):
    def test_zoom_reads_the_item_not_its_key(self):
        # 41 (final26): with a changed shortcut, Rimpicciolisci zoomed in, because the action read
        # the item's key. The action and its check read ZoomStep.of(item) only.
        window = (Path(__file__).resolve().parents[1] / 'packaging/EarendelWindow.swift').read_text()
        action = window[window.index('@objc func zoomInterface'):]
        action = action[:action.index('\n    }\n')]
        self.assertIn('ZoomStep.of(sender)', action)
        self.assertNotIn('keyEquivalent', action)
        check = window[window.index('case #selector(zoomInterface(_:)):'):]
        check = check[:check.index('case #selector(chooseAppearance')]
        self.assertIn('ZoomStep.of(menuItem)', check)
        self.assertNotIn('keyEquivalent', check)
