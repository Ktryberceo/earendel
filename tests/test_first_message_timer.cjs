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
    querySelector(selector) {
      const match = selector[0] === '#' ? (n) => n.id === selector.slice(1)
        : (n) => String(n.className).split(/\s+/).includes(selector.slice(1));
      const walk = (n) => { for (const c of n.children) { if (match(c)) return c; const f = walk(c); if (f) return f; } return null; };
      return walk(this);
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
  // The content (#response-content-container), still empty, with the cursor of a message not done.
  const content = slot.appendChild(element('div', 'w-full flex flex-col relative'));
  content.id = 'response-content-container';
  const cursor = content.appendChild(element('div', 'text-[0.9375rem] leading-relaxed')).appendChild(element('span', 'inline-block animate-pulse'));
  return {box, logo, column, name, slot, content, cursor};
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
  // The chat exists, but the host has posted nothing yet: the line stays and keeps counting (it used
  // to go 2.5 s after the chat's id appeared, leaving nothing on screen while Arc still routed).
  p.location.pathname = '/c/81c7c259';
  p.tick();
  p.advance(4000);
  p.tick();
  assert.equal(p.line('m1') && p.line('m1').textContent, label + ' · Tempo trascorso 0:13', 'kept until the host speaks');
  hostStatus(p.messages['message-m1'].children[1].children[1].children[0].children[0]);
  p.tick();
  assert.equal(p.line('m1'), null, 'gone once the host\'s own line is drawn');
  await answer;
});

test('the line goes on evidence only: the answer\'s text, an error inside a 200 answer, an answer finished empty', async () => {
  const cases = [
    ['text', (a) => { a.content.children[0].textContent = 'Ecco'; a.content.textContent = 'Ecco'; }],
    // The host records the error in the message and Open WebUI draws Error.svelte in the content: the
    // request was a 200, so only the page shows it.
    ['error', (a) => { const e = a.content.appendChild(element('div', 'my-1.5 flex w-full items-start gap-2 rounded-2xl')); e.textContent = 'Open WebUI non risponde'; a.content.textContent = e.textContent; }],
    ['finished empty', (a) => { a.cursor.remove(); }],
  ];
  for (const [name, change] of cases) {
    const p = page();
    await p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm1', chat_id: ''})});
    const a = answerBox();
    p.messages['message-m1'] = a.box;
    p.tick();
    assert.ok(p.line('m1'), name + ': drawn');
    change(a);
    p.tick();
    assert.equal(p.line('m1'), null, name + ': gone');
  }
});

test('a slow model is never hidden by a clock: still routing after 15 minutes, the line still counts', async () => {
  const p = page();
  await p.window.fetch('/api/chat/completions', {method: 'POST', body: JSON.stringify({id: 'm1', chat_id: ''})});
  p.messages['message-m1'] = answerBox().box;
  p.location.pathname = '/c/81c7c259';
  p.advance(15 * 60 * 1000);
  p.tick();
  assert.match(p.line('m1').textContent, /Tempo trascorso 15:00$/);
  assert.doesNotMatch(code, /HANDOVER_MS|600000/, 'no time limit decides it');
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

test('sending immediately describes the displayed request to the native window', async () => {
  const p = page();
  const events = [];
  p.window.webkit = {messageHandlers: {earendelTurn: {postMessage: event => events.push(event)}}};
  const send = (id, chat, messages) => p.window.fetch('/api/chat/completions', {method:'POST', body:JSON.stringify({id, chat_id:chat, messages})});
  await send('m1', '', [{role:'user', content:'Tour de France?'}]);
  assert.equal(events[0]?.title, 'Tour de France?');
  assert.equal(events[0]?.id, 'm1');
  p.location.pathname = '/c/saved';
  await send('m2', 'saved', [{role:'user',content:'One'}, {role:'assistant',content:'Two'}, {role:'user',content:'Three'}]);
  assert.equal(events[1].chat, 'saved');
  assert.equal(events[1].title, '');
});

test('the native status follows admission, tool activity and completion of the same turn', async () => {
  const p = page();
  const events = [];
  p.window.webkit = {messageHandlers:{earendelTurn:{postMessage:event => events.push({...event})}}};
  await p.window.fetch('/api/chat/completions', {body:JSON.stringify({id:'m1', messages:[{role:'user', content:'Cerca'}]})});
  p.messages['message-m1'] = answerBox().box;
  p.location.pathname = '/c/saved';
  p.tick();
  assert.equal(events.at(-1).chat, 'saved');
  const stack = {active:true,message_id:'m1',step:'Penso…'};
  p.window.__earendelNativeStack('saved', stack, 'Cerco sul web…');
  assert.equal(events.at(-1).line, 'Cerco sul web…');
  p.window.__earendelNativeStack('other', {active:false});
  assert.equal(events.at(-1).done, undefined);
  p.window.__earendelNativeStack('saved', {active:false});
  assert.deepEqual(events.at(-1), {id:'m1',done:true});
});

test('a saved first turn keeps its tab identity when another chat is already visible', async () => {
  let accept;
  const p = page(() => new Promise(resolve => { accept = resolve; }));
  const events = [];
  p.window.webkit = {messageHandlers: {earendelTurn: {postMessage: event => events.push({...event})}}};
  const answer = p.window.fetch('/api/chat/completions', {body:JSON.stringify({id:'m1', parent_id:null,
    user_message:{id:'u1', role:'user', content:'Build a timer'}, messages:[{role:'user',content:'Build a timer'}]})});
  assert.equal(events.at(-1).line, 'Decido come gestire la richiesta…');
  p.messages['message-m1'] = answerBox().box;
  p.window.__earendelSavedTurn('m1', 'saved-chat');
  const waiting = 'Attendo che Arc finisca un passo in un’altra chat…';
  p.window.__earendelNativeStack('saved-chat', {active:true,message_id:'m1',step:waiting});
  p.tick();
  assert.ok(p.line('m1').textContent.startsWith(waiting), 'the visible message follows the queue before the URL changes');
  assert.equal(p.window.__earendelDraftChat(), 'saved-chat');
  p.location.pathname = '/c/other-chat';
  events.length = 0;
  accept({ok:true, clone:() => ({json:async () => ({chat_id:'saved-chat', task_ids:[]})})});
  await answer;
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(events.some(e => e.id === 'm1' && e.savedChat === 'saved-chat'));
  assert.equal(p.location.pathname, '/c/other-chat');
});
