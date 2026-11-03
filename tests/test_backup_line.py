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


if __name__ == '__main__':
    unittest.main()
