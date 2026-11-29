"""Audit 2026-11-29: one failed sign-in at launch (the chat's account answered late) left Arc's
approvals, its activity, the routines and the panels' token empty for the whole session: showChat
started them with "", and the later sign-ins (reloadChat after a failed load, a native panel's own
sign-in) updated only the workspace client. One ChatWindow.setToken now carries a new token to all of
them, and the first sign-in is tried again a few times before the chat opens without one.
The window is not built here (EarendelWindow.swift needs the app): the wiring is read from the source;
`swiftc -typecheck` on the build's sources compiles it."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
SWIFT = (ROOT / 'packaging/EarendelWindow.swift').read_text()


def body(signature: str) -> str:
    start = SWIFT.index(signature)
    end = SWIFT.index('\n    }\n', start)
    return SWIFT[start:end]


class ChatSignIn(unittest.TestCase):
    def test_one_place_gives_a_token_to_everything_that_needs_it(self):
        setter = body('private func setToken(_ token: String)')
        for part in ('heavyToken = token', 'client.token = token', 'arcActivity.start(token: token)',
                     'clientApprovals.start(token: token)', 'startRoutines(token: token)'):
            self.assertIn(part, setter)
        # A good token is never replaced by an empty one.
        self.assertIn('guard !token.isEmpty || heavyToken.isEmpty else { return }', setter)

    def test_the_chat_opens_through_it(self):
        show = body('private func showChat(session: LocalSession?)')
        self.assertIn('let token = session?.token ?? ""', show)
        self.assertIn('guard webView == nil else { return setToken(token) }', show)
        self.assertTrue(show.rstrip().endswith('setToken(token)'), 'the services start once the chat is in place')
        for part in ('clientApprovals.start(', 'arcActivity.start(', 'startRoutines('):
            self.assertNotIn(part, show, 'only setToken starts them')

    def test_a_later_sign_in_reaches_everything(self):
        reload = body('private func reloadChat()')
        self.assertIn('if let token = session?.token { self.setToken(token) }', reload)
        self.assertNotIn('self.client.token = token', reload)
        panel = body('private func panelSessionToken() async -> String')
        self.assertRegex(panel, r'if !token\.isEmpty \{ await MainActor\.run \{ self\.setToken\(token\) \} \}')

    def test_the_first_sign_in_is_tried_again_before_the_chat_opens_without_one(self):
        prepare = body('private func prepare() async')
        self.assertIn('await signInWithRetries()', prepare)
        retries = body('private func signInWithRetries() async -> LocalSession?')
        self.assertIn('localAccount() != nil', retries)
        self.assertRegex(retries, r'Task\.sleep')


if __name__ == '__main__':
    unittest.main()
