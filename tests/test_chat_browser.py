"""The chat's browser (prova guidata 2026-11-27, founder): a page a job delivers in the chat on screen
opens beside it and runs, scripts and sound included, with no click and no play button.
ChatBrowserCheck.swift checks the choice of page and the running view; the wiring tests read the
sources the app is built from."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


class ChatBrowser(unittest.TestCase):
    def test_a_delivered_page_opens_and_runs_in_the_chat(self):
        swiftc = shutil.which('swiftc')
        if not swiftc:
            self.skipTest('swiftc missing')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'chat-browser-check'
            built = subprocess.run([swiftc, '-parse-as-library', *[str(PACKAGING / n) for n in ('ChatBrowser.swift', 'L10n.swift', 'ChatBrowserCheck.swift')],
                                    '-framework', 'Cocoa', '-framework', 'WebKit', '-o', str(binary)],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'ok')

    def test_the_window_opens_the_page_when_the_chats_job_ends(self):
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        self.assertIn('packaging/ChatBrowser.swift', build)
        self.assertNotIn('packaging/ChatBrowserCheck.swift', build)
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('attachChatBrowser(root: root, over: view)', window)
        self.assertIn('chatsThatFinished(before:', window)
        self.assertIn('deliveredWebPage(', window)

    def test_a_globe_in_the_toolbar_opens_the_browser_at_any_time(self):
        # Founder, 2026-11-27: «non vedo un'icona per aprire il browser come è su di te».
        views = (PACKAGING / 'WorkspaceViews.swift').read_text()
        self.assertIn('case .browser: return "globe"', views)
        self.assertIn('browserToggle.trailingAnchor.constraint(equalTo: sessionsToggle.leadingAnchor', views)
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('layout.browserToggle.action = #selector(toggleChatBrowser(_:))', window)
        self.assertIn('layout?.browserToggle.shown = shown', window)


if __name__ == '__main__':
    unittest.main()
