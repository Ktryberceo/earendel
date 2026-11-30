"""Quick Entry (packaging/QuickEntry.swift): the global shortcut (default ⌃⌥Spazio), what is
refused and why, the sessions offered, the panel's Invio/Esc and the text kept on a failure.
QuickEntryCheck.swift drives it without the app: no global shortcut is registered, no model, no
network. The wiring tests read the sources: the build compiles it, Impostazioni › Generale shows
the setting, and the chat window sends through the page's own box and button."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc not installed')
class QuickEntryCheck(unittest.TestCase):
    def test_shortcut_conflicts_targets_and_panel(self):
        sources = [str(PACKAGING / name) for name in ('QuickEntry.swift', 'AppShortcuts.swift', 'L10n.swift', 'QuickEntryCheck.swift')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'quick-entry-check'
            built = subprocess.run(['swiftc', '-parse-as-library', '-target', 'arm64-apple-macosx13.0', '-o', str(binary),
                                    *sources, '-framework', 'Cocoa', '-framework', 'Carbon'],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stderr[-4000:])
            ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.strip(), 'PASS')


class QuickEntryWiring(unittest.TestCase):
    def test_the_build_compiles_it_and_links_carbon(self):
        script = (ROOT / 'scripts/build-mac-app.sh').read_text()
        sources = re.findall(r'^\s+(packaging/\w+\.swift) \\$', script, re.M)
        self.assertIn('packaging/QuickEntry.swift', sources)
        self.assertNotIn('packaging/QuickEntryCheck.swift', sources)  # its own @main
        self.assertIn('-framework Carbon', script)

    def test_generale_has_the_setting(self):
        settings = (PACKAGING / 'SettingsWindow.swift').read_text()
        general = settings[settings.index('private func generalPage()'):settings.index('private func modelsPage()')]
        self.assertIn('QuickEntryShortcutControl(toggle: SettingsControl.toggle(nil, nil)', settings)
        self.assertIn('SettingsRow("quickEntry", control: quickEntry.enabled), quickEntryRow', general)

    def test_the_app_registers_the_shortcut_and_sends_through_the_chat(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        self.assertIn('chat.startQuickEntry()', window)
        self.assertIn('QuickEntryHotKeyCenter.shared.action = { [weak self] in self?.quickEntry.toggle() }', window)
        self.assertIn('QuickEntryHotKeyCenter.shared.start()', window)
        send = window[window.index('fileprivate func quickEntrySend'):]
        # A new session the way "+" opens it, a recent one the way a sidebar row does, then the page's
        # script, only once the window is on that session (an unsaved file in Files asks first).
        self.assertIn('case .new: openNewSession(stay: stay, then: send)', send)
        self.assertIn('case .chat: switchChat(to: target.path, stay: stay, then: send)', send)
        self.assertIn('callAsyncJavaScript(QuickEntrySend.script, arguments: ["text": text, "chat": target.chatID ?? ""]', send)
        # The routines press the same button: one send path for everything that writes to the chat.
        self.assertIn("getElementById('send-message-button')", (PACKAGING / 'RoutinesView.swift').read_text())

    def run_send_script(self, steps, quiet=900):
        """QuickEntrySend.script in node on a fake page. `steps` is the page at each 150 ms step: a dict
        with `loading` (document not complete), `pending` (the page's requests in flight, counted by the
        window's startup script), `ready` (the box on the wanted page) and `button` (send enabled);
        the last step stays. `quiet` stands for the 60 s of a loaded, idle page that is still not ready."""
        import json
        node = shutil.which('node')
        if not node:
            self.skipTest('node missing')
        script = (PACKAGING / 'QuickEntry.swift').read_text().split('static let script = """', 1)[1].split('"""', 1)[0]
        harness = """
const STEPS = STEPLIST;
let step = 0;
const at = () => STEPS[Math.min(step, STEPS.length - 1)];
global.window = global;
global.fetch = async (url) => {
  if (url !== '/api/config') throw new Error('unexpected probe ' + url);
  if (at().offline) throw new Error('connection refused');
  return {ok:true};
};
const input = { tagName: 'TEXTAREA', value: '', focus() {}, dispatchEvent() {} };
global.document = {
  get readyState() { return at().loading ? 'loading' : 'complete'; },
  getElementById(id) {
    if (id === 'chat-input') return at().ready ? input : null;
    if (id === 'send-message-button') return at().button ? { disabled: false, click() { global.clicked = true; } } : null;
    return null;
  },
  execCommand() {},
};
Object.defineProperty(global, '__earendelPending', { get() { return at().pending || 0; } });
global.location = { get pathname() { return at().ready ? '/' : '/loading'; } };
// The page's clock: each wait moves it on by the time asked, one step of the page per wait.
let clock = 1000000;
Date.now = () => clock;
const realTimeout = setTimeout;
global.setTimeout = (f, ms) => realTimeout(() => { clock += ms || 0; step += 1; f(); }, 0);
const run = async function(text, chat, quietMs) { SCRIPT };
run('ciao', '', QUIET).then(answer => console.log(JSON.stringify({ answer, steps: step, clicked: !!global.clicked })));
""".replace('STEPLIST', json.dumps(steps)).replace('QUIET', json.dumps(quiet)).replace('SCRIPT', script)
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as handle:
            handle.write(harness)
        ran = subprocess.run([node, handle.name], capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout.strip().splitlines()[-1])

    def test_the_send_waits_for_the_page_as_long_as_it_is_loading_or_waiting_for_the_service(self):
        # work-swift-app-2: a fixed 20 s from the press failed a slow Mac or a chat restarting. Now the
        # wait counts only while the page has loaded and has no request in flight.
        loading = [{'loading': True}] * 400 + [{'ready': True, 'button': True}]
        seen = self.run_send_script(loading)
        self.assertEqual((seen['answer'], seen['clicked']), ('sent', True), f'a page loading for 60 s still gets the text: {seen}')
        pending = [{'pending': 2}] * 400 + [{'ready': True, 'button': True}]
        self.assertEqual(self.run_send_script(pending)['answer'], 'sent', 'a page waiting on the service is not given up')
        # Loaded, idle and never ready: given up after the quiet time, the text kept by the panel.
        seen = self.run_send_script([{}])
        self.assertEqual(seen['answer'], 'not-ready', seen)
        self.assertLess(seen['steps'], 20, f'about quiet/150 steps of an idle page: {seen}')
        # The page's own polls (requests now and then) never keep a page that is not ready waiting forever:
        # busy time does not count, but it does not start the count again either.
        seen = self.run_send_script([{'pending': 1}, {}] * 400)
        self.assertEqual(seen['answer'], 'not-ready', seen)
        self.assertLess(seen['steps'], 40, f'given up after the quiet time of its idle moments: {seen}')
        # The send button: the same rule.
        seen = self.run_send_script([{'ready': True}] * 3 + [{'ready': True, 'pending': 1}] * 400 + [{'ready': True, 'button': True}])
        self.assertEqual(seen['answer'], 'sent', seen)

    def test_a_dead_chat_during_quick_entry_returns_without_sending(self):
        for ready in (False, True):
            seen = self.run_send_script([{'pending': 1, 'offline': True, 'ready': ready}] * 500
                                        + [{'ready': True, 'button': True}])
            self.assertEqual((seen['answer'], seen['clicked']), ('offline', False), seen)

    def test_the_window_counts_the_pages_requests_and_refuses_while_the_services_are_down(self):
        window = (PACKAGING / 'EarendelWindow.swift').read_text()
        script = window[window.index('private func startupScript('):]
        self.assertIn('window.__earendelPending = 0;', script)
        self.assertIn('return counted(originalFetch.call(this, input, init));', script)
        send = window[window.index('fileprivate func quickEntrySend'):]
        self.assertIn('QuickEntrySendResult.unavailable(servicesAnswering: services.answering)', send)

    def test_dictation_has_a_place_but_is_not_implemented_here(self):
        entry = (PACKAGING / 'QuickEntry.swift').read_text()
        self.assertIn('var dictate: ((@escaping (String) -> Void) -> Void)?', entry)
        self.assertNotIn('AVFoundation', entry)
        self.assertNotIn('audio/transcriptions', entry)


if __name__ == '__main__':
    unittest.main()
