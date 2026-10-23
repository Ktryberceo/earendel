"""The native chat can attach files (0.2.9 native test, 2026-10-23): WKWebView shows no file picker
unless the UI delegate implements runOpenPanelWith, so "Carica File" silently did nothing."""
import unittest
from pathlib import Path

SWIFT = (Path(__file__).resolve().parents[1] / 'packaging/EarendelWindow.swift').read_text()


class NativeFilePicker(unittest.TestCase):
    def test_the_chat_window_answers_the_pages_file_picker(self):
        self.assertIn('runOpenPanelWith parameters: WKOpenPanelParameters', SWIFT)
        self.assertIn('allowsMultipleSelection = parameters.allowsMultipleSelection', SWIFT)
        self.assertIn('completionHandler(nil)', SWIFT)  # cancel must answer the page too


if __name__ == '__main__':
    unittest.main()
