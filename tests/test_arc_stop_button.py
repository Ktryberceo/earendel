"""2026-10-30 live test: the chat's Stop button disappeared once the chat handed the project job to
the host, so the person could not stop it. While `GET /earendel/running` lists the open chat, the
composer's send button shows as Open WebUI's own Stop (same place, same look), and it stops through
the chat's own stop route, with the window and the login the host checks for that job.

2026-11-05 (Giuseppe): the earlier floating red pill was detached from the composer, styled outside
the theme and a third way to stop the same job; no floating element remains."""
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

    def stop_block(self):
        start = self.script.index('earendel-arc-stop')
        return self.script[self.script.rfind('(function() {', 0, start):self.script.index('setInterval(poll, 2000);', start)]

    def test_no_floating_pill_the_stop_takes_the_send_buttons_place(self):
        block = self.stop_block()
        self.assertNotIn('position:fixed', block.replace(' ', ''))
        self.assertNotIn('#b42318', block)
        self.assertNotIn('document.body.appendChild', block)
        # Open WebUI's composer: its send button, and its own Stop's look while an answer streams.
        self.assertIn("document.getElementById('send-message-button')", block)
        self.assertIn('rounded-full p-[0.3125rem]', block)
        self.assertIn('M2.25 12c0-5.385 4.365-9.75 9.75-9.75', block)
        self.assertIn("send.insertAdjacentElement('afterend', button)", block)
        self.assertIn("send.style.display = visible ? 'none' : ''", block)
        # No composer, no Stop.
        self.assertIn('if (!send)', block)

    def test_the_stop_is_named_for_voiceover_and_the_live_check(self):
        block = self.stop_block()
        self.assertIn("button.setAttribute('aria-label', label)", block)
        self.assertIn("button.title = label", block)

    def test_the_button_stops_through_the_chat_stop_route_with_window_and_login(self):
        click = self.script[self.script.index('earendel-arc-stop'):]
        # window.fetch (not originalFetch): the override adds X-Earendel-Window to stop routes.
        self.assertIn("window.fetch('/api/tasks/chat/' + encodeURIComponent(", click)
        self.assertIn("'Authorization': 'Bearer ' + (localStorage.getItem('token') || '')", click)

    def test_a_pending_stop_never_silences_another_chat_and_a_refusal_frees_it(self):
        # Build d3769b0d: `if (!chat || stopping) return;` kept one chat's pending Stop for all of them.
        block = self.stop_block()
        self.assertIn('if (!chat || stopping === chat) return;', block)
        self.assertNotIn('if (!chat || stopping) return;', block)
        self.assertIn('if (!r.ok && stopping === target) stopping = null;', block)
        self.assertIn('if (stopping !== null && stopping !== id) stopping = null;', block)

    def test_the_button_is_named_in_the_persons_language(self):
        self.assertIn('Arresta il lavoro di Arc', self.script)
        # The English comes from the table, keyed by the Italian (docs/i18n.md).
        self.assertIn('L("Arresta il lavoro di Arc")', self.script)
        table = (ROOT / 'packaging' / 'en.lproj' / 'Localizable.strings').read_text()
        self.assertIn('"Arresta il lavoro di Arc" = "Stop Arc\'s job";', table)


if __name__ == '__main__':
    unittest.main()
