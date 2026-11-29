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

    def run_stop_block(self, composer, answers=('running',), stop='ok'):
        """The Stop block run in node on a minimal composer: `composer` is 'voice' (empty prompt: Open
        WebUI's voice-mode button where send goes, MessageInput.svelte 0.11.4) or 'send'. Each poll
        gets the next of `answers` from `GET /earendel/running`: 'running' (the open chat runs a job),
        'idle', 'error' (a 503) or 'down' (no answer). With `stop` 'refused' or 'down', the Stop is then
        pressed and the host refuses it or does not answer. Returns what the page shows."""
        import json, shutil, subprocess, tempfile
        node = shutil.which('node')
        if not node:
            self.skipTest('node missing')
        # jsString(stopLabel) stays its name, so the harness tells the button's labels apart.
        named = lambda m: (re.match(r'\\\(jsString\((\w+)\)\)', m.group(0)) or [None, 'X'])[1]
        block = re.sub(r'\\\((?:[^()]|\([^()]*\))*\)', named, self.stop_block()).replace('\\\\', '\\')
        harness = r"""
class El {
  constructor(tag, id, className) { this.tagName = tag.toUpperCase(); this.id = id || ''; this.className = className || '';
    this.style = {display: ''}; this.children = []; this.parentElement = null; this.attrs = {}; this.listeners = {}; this.disabled = false; }
  setAttribute(k, v) { this.attrs[k] = v; } getAttribute(k) { return this.attrs[k]; }
  addEventListener(t, f) { this.listeners[t] = f; }
  get previousElementSibling() { const p = this.parentElement; if (!p) return null; const i = p.children.indexOf(this); return i > 0 ? p.children[i - 1] : null; }
  insertAdjacentElement(pos, el) { if (el.parentElement) el.remove(); const p = this.parentElement; p.children.splice(p.children.indexOf(this) + 1, 0, el); el.parentElement = p; }
  remove() { const p = this.parentElement; if (p) { p.children.splice(p.children.indexOf(this), 1); this.parentElement = null; } }
  append(el) { this.children.push(el); el.parentElement = this; return el; }
  *walk() { for (const c of this.children) { yield c; yield* c.walk(); } }
  querySelectorAll(sel) { return [...this.walk()].filter(e => e.tagName === sel.toUpperCase()); }
  closest() { return null; }
}
const root = new El('div');
const container = root.append(new El('div', 'message-input-container'));
container.append(new El('div', 'chat-input'));
const right = container.append(new El('div'));
right.append(new El('button', 'voice-input-button', 'rounded-full p-1.5 mr-0.5 self-center'));
const last = right.append(new El('div', '', 'flex items-center'));
if (COMPOSER === 'send') last.append(new El('button', 'send-message-button', 'transition rounded-full p-[0.3125rem] self-center'));
else last.append(new El('button', '', 'bg-black text-white transition rounded-full p-[0.3125rem] self-center'));
global.document = { createElement: t => new El(t), getElementById: id => id && [...root.walk()].find(e => e.id === id) || null, body: root };
global.location = { pathname: '/c/abc' };
global.localStorage = { getItem: () => 'tok' };
global.MutationObserver = class { constructor(f) {} observe() {} };
let poll = null;
global.setInterval = f => { poll = f; };
global.setTimeout = () => {};
const ANSWERS = ANSWERLIST, STOP = STOPANSWER;
let asked = 0;
const originalFetch = () => {
  const a = ANSWERS[Math.min(asked++, ANSWERS.length - 1)];
  if (a === 'down') return Promise.reject(new Error('down'));
  if (a === 'error') return Promise.resolve({ ok: false, status: 503, json: () => ({}) });
  return Promise.resolve({ ok: true, json: () => ({ chats: a === 'running' ? ['abc'] : [] }) });
};
global.window = { fetch: () => STOP === 'down' ? Promise.reject(new Error('down')) : Promise.resolve({ ok: STOP === 'ok', status: STOP === 'ok' ? 200 : 403 }) };
BLOCK
setInterval(poll, 2000);
})();
const settle = () => new Promise(done => setImmediate(() => setImmediate(() => setImmediate(done))));
const find = () => [...root.walk()].find(e => e.id === 'earendel-arc-stop');
(async () => {
  const seen = [];
  for (const _ of ANSWERS) { poll(); await settle(); const s = find(); seen.push(!!s && s.style.display !== 'none'); }
  let stop = find();
  if (STOP !== 'ok' && stop) { stop.listeners.click({ preventDefault() {} }); await settle(); stop = find(); }
  const shown = [...root.walk()].filter(e => e.tagName === 'BUTTON' && e.style.display !== 'none').map(e => e.id || e.className.split(' ')[0]);
  console.log(JSON.stringify({ stop: !!stop && stop.style.display !== 'none', placed: !!stop && stop.parentElement === last, shown, seen,
    label: stop ? stop.title : null, aria: stop ? stop.getAttribute('aria-label') : null, disabled: stop ? stop.disabled : null }));
})();
""".replace('COMPOSER', json.dumps(composer)).replace('ANSWERLIST', json.dumps(list(answers))).replace('STOPANSWER', json.dumps(stop)).replace('BLOCK', block)
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as handle:
            handle.write(harness)
        ran = subprocess.run([node, handle.name], capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout.strip().splitlines()[-1])

    def test_the_stop_shows_while_a_job_runs_even_with_an_empty_composer(self):
        # Wiped install, build a04c2a1c (2026-11-26): with nothing typed, Open WebUI shows its voice-mode
        # button where the send button goes, so the Stop that followed #send-message-button never appeared.
        for composer in ('voice', 'send'):
            seen = self.run_stop_block(composer)
            self.assertTrue(seen['stop'] and seen['placed'], f'{composer}: {seen}')
            self.assertEqual(seen['shown'], ['voice-input-button', 'earendel-arc-stop'], f'{composer}: the Stop takes the last button\'s place: {seen}')

    def test_one_failed_poll_keeps_the_stop(self):
        # Audit 2026-11-29: `r.ok ? r.json() : {chats: []}` and `.catch(() => show(false))` took the Stop
        # away on one slow or failed answer while the job kept running.
        for failure in ('error', 'down'):
            seen = self.run_stop_block('send', answers=('running', failure, failure))
            self.assertEqual(seen['seen'], [True, True, True], f'{failure}: {seen}')
        # Several in a row: the window no longer knows, and no Stop is offered for a job it cannot see.
        seen = self.run_stop_block('send', answers=('running', 'down', 'down', 'down'))
        self.assertEqual(seen['seen'], [True, True, True, False], seen)
        # The host says the job ended: gone at once.
        self.assertEqual(self.run_stop_block('send', answers=('running', 'idle'))['seen'], [True, False])

    def test_a_refused_or_unanswered_stop_says_so_and_can_be_pressed_again(self):
        for stop in ('refused', 'down'):
            seen = self.run_stop_block('send', stop=stop)
            self.assertTrue(seen['stop'] and not seen['disabled'], f'{stop}: {seen}')
            self.assertEqual((seen['label'], seen['aria']), ('stopFailedLabel', 'stopFailedLabel'), f'{stop}: {seen}')
        self.assertIn('L("Non sono riuscito a fermare il lavoro di Arc: riprova")', self.script)


if __name__ == '__main__':
    unittest.main()
