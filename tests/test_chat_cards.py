"""Native app: Arc's questions and approvals are cards inside the chat, never a native window
(founder request 2026-11-05). Compiles the cards' logic with swiftc and runs its checks, and reads
the wiring: no NSAlert for a confirmation, the page script in its own JavaScript world, the answer
sent by the app. The page script's behaviour is in tests/test_chat_cards.cjs."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


class ChatCardsTests(unittest.TestCase):
    def test_the_cards_logic_checks_pass(self):
        swiftc = shutil.which('swiftc')
        if not swiftc:
            self.skipTest('swiftc missing')
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'chat-cards-check'
            built = subprocess.run(
                [swiftc, '-parse-as-library', str(PACKAGING / 'L10n.swift'), str(PACKAGING / 'ArcActivity.swift'),
                 str(PACKAGING / 'ChatCards.swift'), str(PACKAGING / 'ChatCardsCheck.swift'), '-o', str(binary)],
                capture_output=True, text=True, timeout=300)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'ok')

    def test_no_native_window_asks_anymore(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertNotIn('func showConfirmation', window)
        self.assertNotIn('presentConfirmation', window + (PACKAGING / 'ArcActivity.swift').read_text())
        # The only NSAlerts left in the window are the app's own (backup, downloads, …), none fed by a card.
        self.assertIsNone(re.search(r'alert\.messageText = card\.', window))

    def test_the_page_script_lives_in_its_own_world_and_the_app_answers(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        cards = (PACKAGING / 'ChatCards.swift').read_text()
        # Page scripts cannot reach the handler: it is registered only in the cards' world, main frame only.
        self.assertIn('WKContentWorld.world(name: ChatCardsBridge.worldName)', cards)
        self.assertIn('add(self, contentWorld: world, name: ChatCardsBridge.handlerName)', cards)
        self.assertIn('forMainFrameOnly: true, in: world', cards)
        self.assertIn('message.frameInfo.isMainFrame', cards)
        self.assertIn('chatCards.attach(to: configuration.userContentController)', window)
        # The answer is the app's POST with its token, as before; the host's routes stay closed to pages.
        self.assertIn('func send(_ card: Confirmation, _ answer: CommandAnswer', window)
        self.assertIn('arcActivity.onConfirmations = { [weak self] cards in self?.chatCards.update(cards) }', window)
        build = (ROOT / 'scripts/build-mac-app.sh').read_text()
        self.assertIn('packaging/ChatCards.swift', build)
        self.assertNotIn('packaging/ChatCardsCheck.swift', build)
        self.assertIn('cp packaging/chat-cards.js', build)
        self.assertIn('  chat-cards.js\n', build)
        script = (PACKAGING / 'chat-cards.js').read_text()
        self.assertIn('event.isTrusted', script)
        self.assertIn("attachShadow({mode: 'closed'})", script)
        self.assertNotIn('fetch(', script, 'the page script never calls the host itself')


if __name__ == '__main__':
    unittest.main()
