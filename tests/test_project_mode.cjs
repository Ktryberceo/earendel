// "Progetto" mode: a visible control; only when on does a chat request carry X-Earendel-Project.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// "Progetto" mode');
assert.ok(start > 0);
const code = source.slice(start);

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
const context = {
  location: {href: 'http://127.0.0.1:47321/c/1', origin: 'http://127.0.0.1:47321'},
  localStorage: {getItem: (k) => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); }},
  document: {readyState: 'complete', createElement: element, getElementById: (id) => (id === 'message-input-container' ? container : null),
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

(async () => {
  const chat = 'http://127.0.0.1:47321/api/chat/completions';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Project'), null);

  button.listeners.click({preventDefault() {}, stopPropagation() {}});
  assert.equal(storage['earendel-project-mode'], '1');
  assert.equal(button.attributes['aria-pressed'], 'true');
  assert.match(row.children[1].textContent, /progetto/);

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

  // Re-inserted when the chat re-renders the input.
  container.children.length = 0;
  row.parentElement = null;
  timers[0]();
  assert.equal(container.children[0], row);

  // The progress line names the route and who chose it.
  const progressStart = source.indexOf('(function () {\n  var node = null;');
  const progress = source.slice(progressStart, source.indexOf('\n})();', progressStart) + 6);
  let rendered = null;
  const ticks = [];
  const replies = [];
  vm.runInNewContext(progress, {
    document: {createElement: element, body: {appendChild(node) { rendered = node; }}, getElementById: () => null},
    window: {innerHeight: 800},
    setInterval(callback) { ticks.push(callback); },
    fetch() { return new Promise((resolve) => replies.push(resolve)); },
  });
  ticks[0]();
  replies[0]({json: async () => ({turns: [{kind: 'tool', phase: 'attesa', label: "File: il modello scrive il contenuto dell'allegato.",
    elapsed_ms: 45000, route: 'file', route_source: 'model'}]})});
  await new Promise(setImmediate);
  assert.match(rendered.children[0].textContent, /^File: il modello scrive/);
  assert.match(rendered.children[1].textContent, /0:45 · Percorso: file \(scelto da Arc Light\)/);
  ticks[0]();
  replies[1]({json: async () => ({turns: [{kind: 'routing', phase: 'instradamento',
    label: 'Arc Light legge la richiesta e sceglie il percorso.', elapsed_ms: 2000, route: 'bogus', route_source: 'x'}]})});
  await new Promise(setImmediate);
  assert.match(rendered.children[0].textContent, /Arc Light legge/);
  assert.equal(rendered.children[1].textContent, 'Tempo trascorso 0:02');
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
