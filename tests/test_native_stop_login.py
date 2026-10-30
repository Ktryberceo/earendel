"""Native app: the quit request that stops a window's work carries the local login, because the
Rust host stops a window only for the account that owns it."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class NativeStopLoginTests(unittest.TestCase):
    def test_quit_stop_sends_the_window_and_the_login(self):
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        quit_handler = re.search(r'func applicationShouldTerminate\(.*?\n    \}\n', swift, re.S)
        self.assertIsNotNone(quit_handler)
        body = quit_handler.group(0)
        self.assertIn('/earendel/stop', body)
        self.assertIn('forHTTPHeaderField: "X-Earendel-Window"', body)
        self.assertIn('"Bearer " + chat.localToken, forHTTPHeaderField: "Authorization"', body)


if __name__ == '__main__':
    unittest.main()
