// "Progetto" mode: a visible control; only when on does a chat request carry X-Earendel-Project.
// It holds for the open session only (final26).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// "Progetto" mode');
assert.ok(start > 0);
const code = source.slice(start, source.indexOf('// Italian for the chat.', start));

const storage = {};
const sent = [];
const timers = [];
function element(tag) {
  return {tag, style: {}, children: [], attributes: {}, textContent: '', parentElement: null, listeners: {},
    setAttribute(key, value) { this.attributes[key] = value; },
    getAttribute(key) { return this.attributes[key]; },
    appendChild(child) { child.parentElement = this; this.children.push(child); },
    insertBefore(child) { child.parentElement = this; this.children.unshift(child); },
    addEventListener(name, callback) { this.listeners[name] = callback; },
    get firstChild() { return this.children[0] || null; }};
}
const container = element('div');
const send = element('button');
const head = element('head');
const context = {
  location: {href: 'http://127.0.0.1:47321/c/1', pathname: '/c/1', origin: 'http://127.0.0.1:47321'},
  localStorage: {getItem: (k) => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); }},
  document: {head, readyState: 'complete', createElement: element, getElementById: (id) => ({'message-input-container':container,'send-message-button':send}[id] || head.children.find(n=>n.id===id)),
    addEventListener() {}},
  setInterval(callback) { timers.push(callback); },
  URL, Request, Headers,
};
context.window = context;
context.fetch = function (input, init) { sent.push(new Request(input, init)); return Promise.resolve({ok: true}); };
vm.runInNewContext(code, context);

const row = container.children[0];
assert.equal(row.id, 'earendel-project-row');
const button = row.children[0];
assert.equal(button.textContent, 'Progetto');
assert.equal(button.attributes['aria-pressed'], 'false');
assert.equal(row.children[1].textContent, 'Destinazione · Chat');
assert.equal(send.attributes['data-earendel-send-label'], 'Invia in chat');

(async () => {
  const chat = 'http://127.0.0.1:47321/api/chat/completions';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), null);

  button.listeners.click({preventDefault() {}, stopPropagation() {}});
  assert.equal(storage['earendel-project-mode:1'], '1');
  assert.equal(button.attributes['aria-pressed'], 'true');
  assert.equal(row.children[1].textContent, 'Destinazione · Progetto');
  assert.equal(send.attributes['aria-label'],'Avvia lavoro sul progetto');

  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), '1');
  assert.equal(await sent.at(-1).text(), '{}');
  // Other requests never carry it.
  await context.window.fetch('http://127.0.0.1:47321/api/v1/chats/1', {method: 'GET'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), null);
  await context.window.fetch('https://example.com/api/chat/completions', {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), null);

  button.listeners.click({preventDefault() {}, stopPropagation() {}});
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), null);

  // Each session keeps its own choice: another chat is off, and the button follows the open one.
  function go(path) { context.location.pathname = path; context.location.href = 'http://127.0.0.1:47321' + path; timers[0](); }
  button.listeners.click({preventDefault() {}, stopPropagation() {}});
  go('/c/2');
  assert.equal(button.attributes['aria-pressed'], 'false', 'another session is off');
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), null);
  go('/c/1');
  assert.equal(button.attributes['aria-pressed'], 'true', 'its own session keeps it');
  // A new chat starts off; turned on before it has an id, the choice goes with that chat.
  go('/');
  assert.equal(button.attributes['aria-pressed'], 'false', 'a new chat starts off');
  button.listeners.click({preventDefault() {}, stopPropagation() {}});
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), '1');
  context.location.pathname = '/c/3';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), '1', 'the new chat keeps it once its id appears');
  assert.equal(storage['earendel-project-mode:3'], '1');
  assert.equal(send.attributes['data-earendel-send-label'], 'Avvia lavoro sul progetto', 'the new chat that kept Project keeps the job CTA');
  await context.window.fetch(chat, {method: 'POST', body: JSON.stringify({user_message:{content:'Summarize'}})});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'),'1','mode, not a Summarize keyword, decides');
  go('/');
  assert.equal(button.attributes['aria-pressed'], 'false', 'the next new chat starts off again');
  assert.equal(send.attributes['aria-label'],'Invia in chat');
  go('/c/2');
  assert.equal(storage['earendel-project-mode:2'], undefined, 'nothing carried into another chat');
  // Turned on in the new-chat screen, then an existing chat opened without sending: it stays off,
  // and so does the next new chat.
  go('/');
  button.listeners.click({preventDefault() {}, stopPropagation() {}});
  assert.equal(button.attributes['aria-pressed'], 'true');
  go('/c/2');
  assert.equal(button.attributes['aria-pressed'], 'false', 'an existing chat does not take the new-chat choice');
  assert.equal(storage['earendel-project-mode:2'], undefined);
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), null);
  go('/');
  assert.equal(button.attributes['aria-pressed'], 'false', 'the choice does not wait for the next new chat');
  // Open WebUI's real order: the chat is created, its id enters the address, then the message is sent.
  button.listeners.click({preventDefault() {}, stopPropagation() {}});
  await context.window.fetch('http://127.0.0.1:47321/api/v1/chats/new', {method: 'POST', body: '{}'});
  context.location.pathname = '/c/4';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), '1', 'the chat created from the new-chat screen keeps it');
  assert.equal(storage['earendel-project-mode:4'], '1');
  go('/c/1');

  // Re-inserted when the chat re-renders the input.
  container.children.length = 0;
  row.parentElement = null;
  timers[0]();
  assert.equal(container.children[0], row);

  // Progress is no longer drawn here: the route line lives in the answer (tests/test_turn_status.py).
  assert.equal(source.indexOf('earendel-progress'), -1);
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
