"""The chat's composer keeps what a person types (packaging/ChatTyping.swift). macOS's smart dashes and
quotes are on by default in a WKWebView: a person typing `--help` sent `—help`, and straight quotes became
curly ones (live, 2026-11-26). ChatTypingCheck.swift types into a real web view's textarea; the wiring tests
read the sources the app is built from."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


class ChatTyping(unittest.TestCase):
    def test_double_dash_and_straight_quotes_stay_as_typed(self):
        if not shutil.which('swiftc'):
            self.skipTest('swiftc missing')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'chat-typing-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    str(PACKAGING / 'ChatTyping.swift'), str(PACKAGING / 'ChatTypingCheck.swift'),
                                    '-framework', 'Cocoa', '-framework', 'WebKit'],
                                   capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertEqual(ran.stdout.strip(), 'PASS')


class Wiring(unittest.TestCase):
    def test_the_app_turns_them_off_before_any_web_view(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        main = window.split('static func main() {')[1].split('app.run()')[0]
        self.assertIn('ChatTyping.typeAsWritten()', main)
        self.assertLess(main.index('ChatTyping.typeAsWritten()'), main.index('NSApplication.shared'))
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        self.assertIn('  packaging/ChatTyping.swift \\\n', build)
        self.assertNotIn('packaging/ChatTypingCheck.swift', build)  # its own @main


if __name__ == '__main__':
    unittest.main()
