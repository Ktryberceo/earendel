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


if __name__ == '__main__':
    unittest.main()
