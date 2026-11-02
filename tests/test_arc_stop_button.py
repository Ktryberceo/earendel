"""2026-10-30 live test: the chat's Stop button disappeared once the chat handed the project job to
the host, so the person could not stop it. The window now keeps its own Stop visible while
`GET /earendel/running` lists the open chat, and it stops through the chat's own stop route, with
the window and the login the host checks for that job."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ArcStopButtonTests(unittest.TestCase):
    def setUp(self):
        swift = (ROOT / 'packaging/EarendelWindow.swift').read_text()
        self.script = re.search(r'private func startupScript\(.*?\n\}\n', swift, re.S).group(0)

    def test_the_window_asks_which_chats_run_a_job(self):
        self.assertIn("originalFetch('/earendel/running', {headers: login()})", self.script)
        login = self.script[self.script.index('const login = function()'):][:300]
        self.assertIn("'X-Earendel-Window': '\\(windowSessionID)'", login)
        self.assertIn("'Authorization': 'Bearer ' + (localStorage.getItem('token') || '')", login)

    def test_the_injected_script_is_valid_javascript(self):
        import shutil, subprocess, tempfile
        node = shutil.which('node')
        if not node:
            self.skipTest('node missing')
        body = self.script.split('let source = """', 1)[1].split('"""', 1)[0]
        body = re.sub(r'\\\((?:[^()]|\([^()]*\))*\)', 'X', body).replace('\\\\', '\\')
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as handle:
            handle.write(body)
        checked = subprocess.run([node, '--check', handle.name], capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_the_button_stops_through_the_chat_stop_route_with_window_and_login(self):
        click = self.script[self.script.index('earendel-arc-stop'):]
        # window.fetch (not originalFetch): the override adds X-Earendel-Window to stop routes.
        self.assertIn("window.fetch('/api/tasks/chat/' + encodeURIComponent(", click)
        self.assertIn("'Authorization': 'Bearer ' + (localStorage.getItem('token') || '')", click)

    def test_the_button_is_named_in_the_persons_language(self):
        self.assertIn('Arresta il lavoro di Arc', self.script)
        # The English comes from the table, keyed by the Italian (docs/i18n.md).
        self.assertIn('L("Arresta il lavoro di Arc")', self.script)
        table = (ROOT / 'packaging' / 'en.lproj' / 'Localizable.strings').read_text()
        self.assertIn('"Arresta il lavoro di Arc" = "Stop Arc\'s job";', table)


if __name__ == '__main__':
    unittest.main()
