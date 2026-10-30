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

function element(tag) {
  return {tagName: tag, children: [], style: {}, textContent: '', parentElement: null, attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    insertBefore(c) { c.parentElement = this; this.children.unshift(c); return c; },
    appendChild(c) { c.parentElement = this; this.children.push(c); return c; },
    remove() { if (!this.parentElement) return; const l = this.parentElement.children; l.splice(l.indexOf(this), 1); this.parentElement = null; },
    get firstChild() { return this.children[0] || null; },
    get isConnected() { return !!this.parentElement; }};
}

function page() {
  let now = 1_000_000;
  const ticks = [];
  const messages = {};
  const location = {pathname: '/'};
  const sent = [];
  const window = {fetch: async (input, init) => { sent.push([input, init]); return {ok: true}; }};
  vm.runInNewContext(code, {window, location, Date: {now: () => now}, JSON,
    setInterval(f) { ticks.push(f); return ticks.length; }, clearInterval() {},
    document: {createElement: element, getElementById: (id) => messages[id] || null}});
  return {window, location, messages, sent, tick: () => ticks.forEach((f) => f()), advance(ms) { now += ms; },
    line(id) { const m = messages['message-' + id]; return m && m.children.find((c) => c.attrs['data-earendel-first']) || null; }};
}

test('a new session shows the routing line and the time from the send', async () => {
  const p = page();
  const body = JSON.stringify({id: 'm1', chat_id: '', messages: [{role: 'user', content: 'Ciao'}]});
  const answer = p.window.fetch('/api/chat/completions', {method: 'POST', body});
  assert.equal(p.sent.length, 1, 'the request goes out unchanged');
  assert.equal(p.sent[0][1].body, body);
  p.messages['message-m1'] = element('div');  // Open WebUI draws the answer's box
  p.tick();
  const label = handle.match(/"instradamento" => "([^"]+)"/)[1];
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

test('the line is inside the answer, never floating over the chat', () => {
  assert.doesNotMatch(code, /position\s*:\s*(fixed|absolute)/);
  assert.doesNotMatch(code, /innerHTML/);
  assert.match(code, /getElementById\("message-" \+ id\)/);
});

test('a message in an existing chat leaves it to the host', () => {
  const p = page();
  p.location.pathname = '/c/existing';
  p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm2', chat_id: 'existing'})});
  p.messages['message-m2'] = element('div');
  p.tick();
  assert.equal(p.line('m2'), null);
});

test('other requests are untouched', () => {
  const p = page();
  p.window.fetch('/api/v1/chats/new', {method: 'POST', body: '{"chat":{}}'});
  p.window.fetch(new String('/api/chat/completions'), {method: 'POST', body: 'not json'});
  p.messages['message-x'] = element('div');
  p.tick();
  assert.equal(p.sent.length, 2);
});
