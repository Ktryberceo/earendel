// The elapsed time shows the moment the first message of a new session is sent (final6 retest).
// The page reaches Open WebUI through the host, which routes the message before passing it on; Open
// WebUI creates the chat only after that, so for the first message (cold model: 11.5 s on final6)
// the host had no chat to post its status to. loader.js draws the routing line itself, from the
// send, until the chat exists and the host's own line takes over.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// First message of a new session');
assert.ok(start > 0, 'the section exists');
const code = source.slice(start, source.indexOf('// Status stack above the composer'));
const handle = fs.readFileSync('host/crates/host/src/task_loop/handle.rs', 'utf8');

function element(tag, className = '') {
  return {tagName: tag, className, children: [], style: {}, textContent: '', parentElement: null, attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    insertBefore(c, ref) {
      if (c.parentElement) c.remove();
      c.parentElement = this;
      const at = ref ? this.children.indexOf(ref) : -1;
      this.children.splice(at < 0 ? this.children.length : at, 0, c);
      return c;
    },
    appendChild(c) { return this.insertBefore(c, null); },
    remove() { if (!this.parentElement) return; const l = this.parentElement.children; l.splice(l.indexOf(this), 1); this.parentElement = null; },
    getElementsByClassName(name) {
      const found = [];
      const walk = (n) => n.children.forEach((c) => {
        if (String(c.className).split(/\s+/).includes(name)) found.push(c);
        walk(c);
      });
      walk(this);
      return found;
    },
    get firstChild() { return this.children[0] || null; },
    get firstElementChild() { return this.children[0] || null; },
    get isConnected() { return !!this.parentElement; }};
}

// An answer as Open WebUI 0.11.4 draws it (ResponseMessage.svelte): the logo, then the text column
// with the name and ".chat-assistant > div", whose first child is the host's status line
// (StatusHistory.svelte, "status-description").
function answerBox() {
  const box = element('div', ' flex w-full message-m1');
  const logo = box.appendChild(element('div', 'shrink-0 ltr:mr-2 rtl:ml-2 hidden @lg:flex mt-0.5 '));
  const column = box.appendChild(element('div', 'flex-auto w-0 pl-1 relative'));
  const name = column.appendChild(element('div', 'self-center font-semibold'));
  const chat = column.appendChild(element('div')).appendChild(element('div', 'chat-assistant w-full min-w-full'));
  const slot = chat.appendChild(element('div'));
  slot.appendChild(element('div', 'w-full'));  // the content, still empty
  return {box, logo, column, name, slot};
}

function hostStatus(slot) {
  const status = element('div', 'text-[0.9375rem] flex flex-col w-full');
  status.appendChild(element('div', 'status-description flex items-center gap-2 py-0.5 w-full text-left'));
  return slot.insertBefore(status, slot.firstChild);
}

function page(answerWith = async () => ({ok: true})) {
  let now = 1_000_000;
  const ticks = [];
  const messages = {};
  const location = {pathname: '/'};
  const sent = [];
  const window = {fetch: (input, init) => { sent.push([input, init]); return answerWith(); }};
  vm.runInNewContext(code, {window, location, Date: {now: () => now}, JSON,
    setInterval(f) { ticks.push(f); return ticks.length; }, clearInterval() {},
    document: {createElement: element, getElementById: (id) => messages[id] || null}});
  return {window, location, messages, sent, tick: () => ticks.forEach((f) => f()), advance(ms) { now += ms; },
    line(id) {
      const m = messages['message-' + id];
      const walk = (n) => n.attrs['data-earendel-first'] ? n : n.children.map(walk).find(Boolean) || null;
      return m ? walk(m) : null;
    }};
}

test('a new session shows the routing line and the time from the send', async () => {
  const p = page();
  const body = JSON.stringify({id: 'm1', chat_id: '', messages: [{role: 'user', content: 'Ciao'}]});
  const answer = p.window.fetch('/api/chat/completions', {method: 'POST', body});
  assert.equal(p.sent.length, 1, 'the request goes out unchanged');
  assert.equal(p.sent[0][1].body, body);
  p.messages['message-m1'] = answerBox().box;  // Open WebUI draws the answer's box
  p.tick();
  const label = handle.match(/"instradamento" => (?:crate::language::pick\()?"([^"]+)"/)[1];
  assert.equal(p.line('m1').textContent, label + ' · Tempo trascorso 0:00', 'the host\'s own words');
  p.advance(9000);
  p.tick();
  assert.equal(p.line('m1').textContent, label + ' · Tempo trascorso 0:09');
  // The chat exists: the host's line takes over shortly after, and ours goes.
  p.location.pathname = '/c/81c7c259';
  p.advance(1000);
  p.tick();
  assert.ok(p.line('m1'), 'kept for a moment, so there is no gap');
  p.advance(3000);
  p.tick();
  assert.equal(p.line('m1'), null, 'gone once the host can post its own line');
  await answer;
});

test('the line sits where the host\'s line will appear: under the name, not beside the logo', () => {
  const p = page();
  p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm1', chat_id: ''})});
  const a = answerBox();
  p.messages['message-m1'] = a.box;
  p.tick();
  const line = p.line('m1');
  assert.equal(line.parentElement, a.slot, 'in the status slot of the text column');
  assert.equal(a.slot.firstChild, line, 'first, as the host\'s line is');
  assert.deepEqual(a.box.children, [a.logo, a.column], 'nothing added beside the logo');
  assert.ok(a.column.children.indexOf(a.name) < a.column.children.indexOf(line.parentElement.parentElement.parentElement),
    'below the name');
  assert.match(line.style.cssText, /font-size:0\.9375rem/, 'the size of Open WebUI\'s status line');
  assert.match(line.className, /text-gray-500/);
  // Open WebUI redraws the content: the line comes back in the same place.
  line.remove();
  p.tick();
  assert.equal(p.line('m1').parentElement, a.slot);
});

test('the host\'s line replaces ours in place, with no second line', () => {
  const p = page();
  p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm1', chat_id: ''})});
  const a = answerBox();
  p.messages['message-m1'] = a.box;
  p.tick();
  assert.ok(p.line('m1'));
  hostStatus(a.slot);
  p.tick();
  assert.equal(p.line('m1'), null, 'ours goes as soon as the host\'s is drawn');
  assert.equal(a.slot.getElementsByClassName('status-description').length, 1);
  assert.equal(a.slot.firstChild.className.split(' ')[0], 'text-[0.9375rem]', 'the host\'s line is first, where ours was');
});

test('an answer without the status slot gets no line rather than a misplaced one', () => {
  const p = page();
  p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm1', chat_id: ''})});
  p.messages['message-m1'] = element('div', 'flex w-full');
  p.tick();
  assert.equal(p.line('m1'), null);
});

test('the line is inside the answer, never floating over the chat', () => {
  assert.doesNotMatch(code, /position\s*:\s*(fixed|absolute)/);
  assert.doesNotMatch(code, /innerHTML/);
  assert.match(code, /getElementById\("message-" \+ id\)/);
});

test('a message in an existing chat leaves it to the host', () => {
  const p = page();
  p.location.pathname = '/c/existing';
  p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm2', chat_id: 'existing'})});
  p.messages['message-m2'] = answerBox().box;
  p.tick();
  assert.equal(p.line('m2'), null);
});

test('other requests are untouched', () => {
  const p = page();
  p.window.fetch('/api/v1/chats/new', {method: 'POST', body: '{"chat":{}}'});
  p.window.fetch(new String('/api/chat/completions'), {method: 'POST', body: 'not json'});
  p.messages['message-x'] = answerBox().box;
  p.tick();
  assert.equal(p.sent.length, 2);
});

test('a request that fails stops the line instead of counting on', async () => {
  for (const [name, answerWith] of [['refused', () => Promise.reject(new TypeError('Load failed'))],
    ['500', async () => ({ok: false, status: 500})]]) {
    const p = page(answerWith);
    const answer = p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm1', chat_id: ''})});
    p.messages['message-m1'] = answerBox().box;
    p.tick();
    assert.ok(p.line('m1'), name + ': drawn from the send');
    await answer.catch(() => {});
    await new Promise((resolve) => setImmediate(resolve));
    p.advance(5000);
    p.tick();
    assert.equal(p.line('m1'), null, name + ': gone once the request failed');
  }
});

test('the page still sees the failure: the wrapper does not swallow it', async () => {
  const p = page(() => Promise.reject(new TypeError('Load failed')));
  await assert.rejects(p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm1', chat_id: ''})}));
});
