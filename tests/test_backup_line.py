"""Night inventory B-071: Impostazioni › Memoria e copia kept «Ultima copia: …» of the copy before
the one just made; the row was written only when Impostazioni loaded. The finished backup now
rewrites it (SettingsWindowController.showLatestBackup)."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BackupLine(unittest.TestCase):
    def test_a_finished_backup_rewrites_the_last_copy_line(self):
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        body = re.search(r'@objc func makeBackup\(.*?\n    \}\n', swift, re.S).group(0)
        after = body.split('runBackup()', 1)[1]
        self.assertIn('settings.showLatestBackup()', after)

    def test_the_settings_load_writes_it_the_same_way(self):
        swift = (ROOT / 'packaging/SettingsWindow.swift').read_text()
        self.assertIn('func showLatestBackup()', swift)
        self.assertEqual(swift.count('backupRow?.say(latestBackup()'), 1, 'one place writes the line')
        self.assertRegex(swift, r'\n        showLatestBackup\(\)\n')

    def test_the_page_says_the_key_is_not_in_the_copy(self):
        # Audit 2026-11-29: the archive opens only with backup.key, kept beside it and not inside it;
        # a copy taken off the Mac without the key does not open, and the page did not say so.
        swift = (ROOT / 'packaging/SettingsWindow.swift').read_text()
        page = re.search(r'private func backupPage\(\).*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('Application Support/Earendel/backup.key', page)
        self.assertIn('footnote:', page)

    def test_one_copy_at_a_time_and_the_row_says_it_is_running(self):
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        body = re.search(r'@objc func makeBackup\(.*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('guard !backingUp else { return }', body)
        before, after = body.split('runBackup()', 1)
        self.assertIn('settings.backup.isEnabled = false', before)
        self.assertIn('settings.backupRow?.say(L("Copia in corso…"))', before)
        self.assertIn('self.settings.backup.isEnabled = true', after)
        self.assertIn('self.backingUp = false', after)


class LeftOutAndRestore(unittest.TestCase):
    """Audit 2026-11-29: the copy dialog names what is left out on purpose (native_backup.rs
    left_out_lines, one per kind of NOT_COPIED), and a copy is restored from the app."""

    def test_the_dialog_names_every_kind_left_out_as_the_backup_says_it(self):
        rust = (ROOT / 'host/crates/setup/src/native_backup.rs').read_text()
        body = re.search(r'pub fn left_out_lines\(\).*?\n\}\n', rust, re.S).group(0)
        lines = re.findall(r'\(LeftOut::\w+, "([^"]+)"\)', body)
        self.assertEqual(len(lines), 6, body)
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        listed = re.search(r'private func backupLeftOut\(\) -> \[String\] \{.*?\n\}\n', swift, re.S).group(0)
        self.assertEqual(re.findall(r'L\("([^"]+)"\)', listed), lines)
        make = re.search(r'@objc func makeBackup\(.*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('backupLeftOut()', make.split('ask.runModal()')[0])

    def test_old_archives_are_selectable_and_explain_recovery_in_both_languages(self):
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        dialog = re.search(r'@objc func restoreBackup\(.*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('"gpg"', dialog.split('panel.runModal()')[0])
        before_confirmation = dialog.split('let ask = NSAlert()')[0]
        self.assertIn('hasSuffix(".tar.gpg")', before_confirmation)
        self.assertIn('legacy.informativeText = legacyBackupRecovery()', before_confirmation)
        strings = (ROOT / 'packaging/en.lproj/Localizable.strings').read_text()
        italian, english = re.search(r'^"([^"\n]*restore\.sh --yes[^"\n]*)" = "([^"\n]+)";', strings, re.M).groups()
        for instruction in [italian, english]:
            for detail in ['0.3.0', 'Docker', 'GnuPG', 'backup.key', 'restore.sh --yes', '0.3.1']:
                self.assertIn(detail, instruction)
        # What the upgrade does not bring over (docker_chats.rs) is said, not only what it imports.
        self.assertIn('impostazioni, allegati e indici dei documenti restano', italian)
        self.assertIn('settings, attachments and document indexes stay', english)
        self.assertIn(italian, (ROOT / 'host/crates/setup/src/native_backup.rs').read_text())
        self.assertIn(italian, (ROOT / 'packaging/SetupModel.swift').read_text())

    def test_the_result_says_how_many_files_were_not_copied(self):
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        make = re.search(r'@objc func makeBackup\(.*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('done.informativeText = result.detail', make)
        self.assertIn('backupSummary(status: status, output: text)', swift)

    def test_the_settings_page_restores_a_copy_and_the_app_opens_again_on_it(self):
        settings = (ROOT / 'packaging/SettingsWindow.swift').read_text()
        self.assertIn('[backupRow, restoreRow]', settings)
        self.assertIn('@objc func restorePressed(_ sender: Any?) { onRestore?() }', settings)
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        self.assertIn('settings.onRestore = { [weak self] in self?.restoreBackup(nil) }', swift)
        flow = re.search(r'    private func restore\(_ archive: URL, key: URL\?\) \{.*?\n    \}\n', swift, re.S).group(0)
        before, after = flow.split('runRestore(archive: archive, key: key)', 1)
        # The window asks ServiceRecovery to hold (ArcActivity.swift: hold sets quitting) so that
        # nothing restarts the host the restore stops.
        self.assertIn('services.hold()', before, 'nothing restarts the host the restore stops')
        restored = after.split('case let .restored', 1)[1].split('case let .needsKey', 1)[0]
        self.assertIn('relaunch()', restored)
        needs = after.split('case let .needsKey', 1)[1].split('case let .failed', 1)[0]
        self.assertIn('self.restore(archive, key: chosen)', needs, 'the key of the Mac that made the copy is asked for')
        self.assertIn('self.services.release(stopped: stopped)', after, 'a restore that did not happen lets the services come back')
        self.assertIn('["backup", "restore", archive.path]', swift)
        self.assertIn('if case let .failed(_, servicesStopped) = outcome { stopped = servicesStopped }', after,
                      'a restore that stopped the services starts them again')
        recovery = (ROOT / 'packaging/ArcActivity.swift').read_text()
        self.assertIn('mutating func hold() { quitting = true }', recovery)
        release = re.search(r'mutating func release\(stopped: Bool\) -> \[ServiceAction\] \{.*?\n    \}\n', recovery, re.S).group(0)
        self.assertIn('quitting = false', release)
        self.assertIn('return begin(.services)', release)
        ask = re.search(r'@objc func restoreBackup\(.*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('quitNeedsQuestion(runningTurns: arcActivity.runningTurns', ask, "Arc's running work is said before it stops")


if __name__ == '__main__':
    unittest.main()
