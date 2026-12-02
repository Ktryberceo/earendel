"""2026-10-30 live test: the chat's Stop button disappeared once the chat handed the project job to
the host, so the person could not stop it. While `GET /earendel/running` lists the open chat, the
composer's send button shows as Open WebUI's own Stop (same place, same look), and it stops through
the chat's own stop route, with the window and the login the host checks for that job.

2026-11-05 (the founder): the earlier floating red pill was detached from the composer, styled outside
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
        self.assertIn("originalFetch('/earendel/running', {headers: login(), signal: AbortSignal.timeout(5000)})", self.script)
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
        visible = self.script[self.script.index('const visibleResponse = function()'):self.script.index('      window.fetch = function(input, init)', self.script.index('const visibleResponse = function()'))]
        return visible + self.script[self.script.rfind('(function() {', 0, start):self.script.index('setInterval(poll, 2000);', start)]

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
        self.assertIn("'/api/tasks/chat/' + encodeURIComponent(target) + '/stop'", click)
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

    def run_stop_block(self, composer, answers=('running',), stop='ok', press=None, after=(), wait=0, visible='local', switch=None):
        """The Stop block run in node on a minimal composer: `composer` is 'voice' (empty prompt: Open
        WebUI's voice-mode button where send goes, MessageInput.svelte 0.11.4) or 'send'. Each poll
        gets the next of `answers` from `GET /earendel/running`: 'running' (the open chat runs a job),
        'idle', 'error' (a 503) or 'down' (no answer). With `stop` 'refused' or 'down', the Stop is then
        pressed and the host refuses it or does not answer. `press` presses it whatever `stop` is (with
        'unconfirmed' the host answers 503: the job did not confirm), and each of `after` is one more
        poll after the press; then the timers of `wait` ms or less run. Returns what the page shows, with the note under the composer."""
        import json, shutil, subprocess, tempfile
        node = shutil.which('node')
        if not node:
            self.skipTest('node missing')
        # jsString(stopLabel) stays its name, so the harness tells the button's labels apart.
        named = lambda m: (re.match(r'\\\(jsString\((\w+)\)\)', m.group(0)) or [None, 'X'])[1]
        block = re.sub(r'\\\((?:[^()]|\([^()]*\))*\)', named, self.stop_block()).replace('\\\\', '\\')
        # The failure's template keeps its place for the reason, as L() gives it in either language.
        block = block.replace("'stopFailedNote'", "'stopFailedNote {reason}'")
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
let visible = VISIBLE;
const replies = () => [{ closest: () => ({ id: 'message-' + visible }) }];
global.document = { querySelectorAll: replies, createElement: t => new El(t), getElementById: id => id && [...root.walk()].find(e => e.id === id) || null, body: root };
global.location = { pathname: '/c/abc' };
global.localStorage = { getItem: () => 'tok' };
global.MutationObserver = class { constructor(f) {} observe() {} };
let poll = null;
global.setInterval = f => { poll = f; };
const timers = [];
global.setTimeout = (f, ms) => { timers.push([f, ms || 0]); };
const ANSWERS = ANSWERLIST, STOP = STOPANSWER, PRESS = PRESSED, AFTER = AFTERLIST;
let asked = 0;
const originalFetch = (_, options) => {
  const all = ANSWERS.concat(AFTER);
  const a = all[Math.min(asked++, all.length - 1)];
  if (a === 'stalled') return stalled(options);
  if (a === 'down') return Promise.reject(new Error('down'));
  if (a === 'error') return Promise.resolve({ ok: false, status: 503, json: () => ({}) });
  return Promise.resolve({ ok: true, json: () => ({ chats: a === 'running' ? ['abc'] : [],
    jobs: a === 'running' ? [{ chat: 'abc', message: 'local', task: 'earendel-project-local' }] : [] }) });
};
global.AbortSignal.timeout = ms => {
  const controller = new AbortController();
  setTimeout(() => controller.abort(), ms);
  return controller.signal;
};
const stalled = options => new Promise((resolve, reject) => {
  if (options && options.signal) options.signal.addEventListener('abort', () => reject(new Error('unanswered')));
});
const STATUS = { ok: 200, refused: 403, unconfirmed: 503 };
let stopUrl = null;
global.window = { fetch: (url, options) => (stopUrl = url, STOP === 'stalled' ? stalled(options) : STOP === 'down' ? Promise.reject(new Error('down')) : Promise.resolve({ ok: STOP === 'ok', status: STATUS[STOP],
  json: () => Promise.resolve(STOP === 'refused' ? { detail: 'Il progetto appartiene a un’altra finestra.' } : { status: STOP === 'ok' }) })) };
BLOCK
setInterval(poll, 2000);
})();
const settle = () => new Promise(done => setImmediate(() => setImmediate(() => setImmediate(() => setImmediate(() => setImmediate(done))))));
const find = () => [...root.walk()].find(e => e.id === 'earendel-arc-stop');
(async () => {
  const seen = [];
  for (const _ of ANSWERS) { poll(); await settle(); const s = find(); seen.push(!!s && s.style.display !== 'none'); }
  if (SWITCH) visible = SWITCH;
  let stop = find();
  if ((PRESS === null ? STOP !== 'ok' : PRESS) && stop) { stop.listeners.click({ preventDefault() {} }); await settle(); stop = find(); }
  const pressedNote = (document.getElementById('earendel-arc-stop-note') || {}).textContent || '';
  for (const _ of AFTER) { poll(); await settle(); stop = find(); }
  for (const [f, ms] of timers.splice(0)) if (ms && ms <= WAIT) f();
  await settle(); stop = find();
  const note = document.getElementById('earendel-arc-stop-note');
  const shown = [...root.walk()].filter(e => e.tagName === 'BUTTON' && e.style.display !== 'none').map(e => e.id || e.className.split(' ')[0]);
  console.log(JSON.stringify({ stop: !!stop && stop.style.display !== 'none', placed: !!stop && stop.parentElement === last, shown, seen,
    asked, stopUrl, label: stop ? stop.title : null, aria: stop ? stop.getAttribute('aria-label') : null, disabled: stop ? stop.disabled : null,
    pressedNote, note: note && note.style.display !== 'none' ? note.textContent : '', role: note ? note.getAttribute('role') : null }));
})();
""".replace('COMPOSER', json.dumps(composer)).replace('ANSWERLIST', json.dumps(list(answers))).replace('STOPANSWER', json.dumps(stop)).replace('PRESSED', json.dumps(press)).replace('AFTERLIST', json.dumps(list(after))).replace('WAIT', json.dumps(wait)).replace('BLOCK', block).replace('VISIBLE', json.dumps(visible)).replace('SWITCH', json.dumps(switch))
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as handle:
            handle.write(harness)
        ran = subprocess.run([node, handle.name], capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout.strip().splitlines()[-1])

    def test_the_composer_stops_only_the_visible_project_response(self):
        same = self.run_stop_block('send', press=True)
        self.assertEqual(same['stopUrl'], '/api/tasks/stop/earendel-project-local')
        other = self.run_stop_block('send', press=True, visible='cloud')
        self.assertFalse(other['stop'])
        self.assertIsNone(other['stopUrl'])
        switched = self.run_stop_block('send', press=True, switch='cloud')
        self.assertIsNone(switched['stopUrl'])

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
        self.assertEqual(seen['note'], 'statusUnanswered', seen)
        # The host says the job ended: gone at once.
        self.assertEqual(self.run_stop_block('send', answers=('running', 'idle'))['seen'], [True, False])

    def test_a_refused_or_unanswered_stop_says_so_and_can_be_pressed_again(self):
        for stop in ('refused', 'down'):
            seen = self.run_stop_block('send', stop=stop)
            self.assertTrue(seen['stop'] and not seen['disabled'], f'{stop}: {seen}')
            self.assertEqual((seen['label'], seen['aria']), ('stopFailedLabel', 'stopFailedLabel'), f'{stop}: {seen}')
        self.assertIn('L("Non sono riuscito a fermare il lavoro di Arc: riprova")', self.script)

    def test_a_stuck_running_probe_does_not_start_more_probes(self):
        seen = self.run_stop_block('send', answers=('running', 'stalled', 'stalled', 'stalled'), wait=15000)
        self.assertEqual(seen['asked'], 2, seen)
        self.assertTrue(seen['stop'], seen)

    def test_a_stop_that_never_gets_a_reply_can_be_retried(self):
        seen = self.run_stop_block('send', stop='stalled', press=True, wait=20000)
        self.assertIn('stopUnanswered', seen['note'], seen)
        self.assertFalse(seen['disabled'], seen)

    def test_stop_always_says_stopping_stopped_or_why_it_could_not(self):
        # work-swift-app-2: the outcome was only in the button's tooltip and aria-label. A note under the
        # composer (role="status", read by VoiceOver) says it in words the person sees.
        seen = self.run_stop_block('send', answers=('running',), stop='ok', press=True, after=('running',))
        self.assertEqual(seen['pressedNote'], 'stoppingLabel', seen)
        self.assertEqual((seen['note'], seen['role'], seen['disabled']), ('stoppingLabel', 'status', True), f'still running: still stopping: {seen}')
        # Accepted, and the job still runs 15 s later: said, and the Stop can be pressed again.
        seen = self.run_stop_block('send', answers=('running',), stop='ok', press=True, after=('running',), wait=15000)
        self.assertEqual((seen['note'], seen['disabled']), ('stopNotYet', False), seen)
        seen = self.run_stop_block('send', answers=('running',), stop='ok', press=True, after=('idle',))
        self.assertEqual(seen['note'], 'stoppedLabel', f'the job ended after the stop: said so: {seen}')
        # Refused: the host's own reason (403: the job belongs to another window), then what to do.
        seen = self.run_stop_block('send', stop='refused')
        self.assertEqual(seen['note'], 'stopFailedNote Il progetto appartiene a un’altra finestra.', seen)
        for stop, reason in (('unconfirmed', 'stopUnconfirmed'), ('down', 'stopUnanswered')):
            seen = self.run_stop_block('send', stop=stop, press=True)
            self.assertIn(reason, seen['note'], f'{stop}: {seen}')
            self.assertFalse(seen['disabled'], f'{stop}: pressable again: {seen}')
        # The template and the reasons are in the person's language, English from the table.
        for text in ('Lavoro di Arc fermato.', 'il lavoro non ha confermato l’arresto.', 'il servizio di Earendel non ha risposto.',
                     'Il lavoro di Arc non si è ancora fermato. Premi di nuovo il pulsante per fermarlo.'):
            self.assertIn(f'L("{text}")', self.script)
        self.assertIn('L("Non sono riuscito a fermare il lavoro di Arc: \\("{reason}") Premi di nuovo il pulsante per riprovare.")', self.script)
        # Placed with the composer, never floating over the page.
        block = self.stop_block()
        self.assertIn("box.insertAdjacentElement('beforebegin', note)", block)


if __name__ == '__main__':
    unittest.main()
