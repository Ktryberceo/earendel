"""Native app: the quit request that stops a window's work carries the local login, because the
Rust host stops a window only for the account that owns it."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class NativeStopLoginTests(unittest.TestCase):
    def test_quit_uses_the_chat_windows_sheet_and_accepts_keyboard_answers(self):
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        body = re.search(r'func applicationShouldTerminate\(.*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('ConfirmAction.present(alert, on: chat.window)', body)
        self.assertNotIn('alert.runModal()', body)
        dialog = (ROOT / 'packaging/SidebarControls.swift').read_text()
        self.assertIn('beginSheetModal(for: window', dialog)
        self.assertIn('keyEquivalent = "\\r"', dialog)
        self.assertIn('keyEquivalent = "\\u{1b}"', dialog)

    def test_quit_stop_sends_the_window_and_the_login(self):
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        quit_handler = re.search(r'func applicationShouldTerminate\(.*?\n    \}\n', swift, re.S)
        self.assertIsNotNone(quit_handler)
        body = quit_handler.group(0)
        self.assertIn('/earendel/stop', body)
        self.assertIn('forHTTPHeaderField: "X-Earendel-Window"', body)
        self.assertIn('"Bearer " + chat.localToken, forHTTPHeaderField: "Authorization"', body)

    def test_quit_asks_before_stopping_running_work(self):
        # Audit 2026-11-29: the red button and Cmd-Q ended a running job without a question.
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        body = re.search(r'func applicationShouldTerminate\(.*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('quitNeedsQuestion(runningTurns: chat.arcActivity.runningTurns, relaunching: Relaunch.underway)', body)
        # Cancel leaves everything running: nothing is stopped before the answer.
        self.assertRegex(body, r'guard response == \.alertFirstButtonReturn else \{\s*sender.reply\(toApplicationShouldTerminate: false\)\s*return\s*\}\s*self.chat.showStopping\(\)\s*finishQuit\(\)')
        self.assertLess(body.index('func finishQuit()'), body.index('chat.stopSetup()'))
        self.assertLess(body.index('func finishQuit()'), body.index('/earendel/stop'))
        # The red button goes through the same question, and the window stays when the person cancels.
        close = re.search(r'func windowShouldClose\(.*?\n    \}\n', swift, re.S).group(0)
        self.assertIn('NSApp.terminate(nil)', close)
        self.assertIn('return false', close)
        self.assertIn('window.delegate = self', swift)
        relaunch = (ROOT / 'packaging/Relaunch.swift').read_text()
        self.assertLess(relaunch.index('underway = true'), relaunch.index('quit()'))


if __name__ == '__main__':
    unittest.main()
