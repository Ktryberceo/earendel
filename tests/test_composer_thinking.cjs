// Ragionamento in the composer: a switch and four levels beside the model, saved per chat; every chat
// request carries the choice in X-Earendel-Thinking (the host and the chat filter turn it into the
// engine's thinking budget: tests/test_chat_thinking.py, task_loop tests).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Ragionamento in the composer');
const end = source.indexOf('// "Progetto" mode');
assert.ok(start > 0 && end > start, 'the section sits before the Progetto mode');
const code = source.slice(start, end);

const storage = {};
const sent = [];
const timers = [];
const documentListeners = {};
function element(tag) {
  return {tag, style: {}, children: [], attributes: {}, textContent: '', parentElement: null, listeners: {}, className: '', id: '',
    setAttribute(key, value) { this.attributes[key] = String(value); },
    getAttribute(key) { return key in this.attributes ? this.attributes[key] : null; },
    removeAttribute(key) { delete this.attributes[key]; },
    appendChild(child) { if (child.parentElement) child.parentElement.removeChild(child); child.parentElement = this; this.children.push(child); return child; },
    removeChild(child) { this.children.splice(this.children.indexOf(child), 1); child.parentElement = null; return child; },
    insertBefore(child, ref) {
      if (child.parentElement) child.parentElement.removeChild(child);
      const at = ref ? this.children.indexOf(ref) : -1;
      child.parentElement = this;
      if (at < 0) this.children.push(child); else this.children.splice(at, 0, child);
      return child;
    },
    addEventListener(name, callback) { this.listeners[name] = callback; },
    focus() {},
    get firstElementChild() { return this.children[0] || null; },
    get lastChild() { return this.children[this.children.length - 1] || null; },
    get nextSibling() { const l = this.parentElement && this.parentElement.children; return l ? l[l.indexOf(this) + 1] || null : null; },
    get previousElementSibling() { const l = this.parentElement && this.parentElement.children; return l ? l[l.indexOf(this) - 1] || null : null; }};
}
const container = element('div');
const group = element('div');
const model = element('div');
const send = element('button');
group.appendChild(model);
group.appendChild(send);
container.querySelector = (selector) => (selector === 'div.self-end' ? group : null);
const head = element('head');
const location = {href: 'http://127.0.0.1:47321/', origin: 'http://127.0.0.1:47321', pathname: '/'};
const context = {
  location,
  localStorage: {getItem: (k) => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); }},
  document: {readyState: 'complete', head, createElement: element,
    getElementById: (id) => (id === 'message-input-container' ? container : head.children.find((c) => c.id === id) || null),
    addEventListener(name, callback) { documentListeners[name] = callback; }},
  setInterval(callback) { timers.push(callback); },
  URL, Request, Headers, JSON,
};
context.window = context;
context.fetch = function (input, init) { sent.push(new Request(input, init)); return Promise.resolve({ok: true}); };
vm.runInNewContext(code, context);

const click = (node) => node.listeners.click({preventDefault() {}, stopPropagation() {}});
const root = group.children[1];
assert.equal(root.id, 'earendel-thinking', 'right after the model selector');
assert.equal(group.children[2], send);
const [trigger, menu] = root.children;
assert.match(trigger.textContent, /^Alto/, 'default: on, Alto (the chat ceiling measured on Heavy)');
assert.equal(menu.getAttribute('hidden'), '');
const toggle = menu.children.find((c) => c.attributes.role === 'menuitemcheckbox');
const levels = menu.children.filter((c) => c.attributes.role === 'menuitemradio');
assert.deepEqual(levels.map((row) => row.children[0].textContent), ['Minimo', 'Basso', 'Medio', 'Alto']);
assert.equal(toggle.attributes['aria-checked'], 'true');

const chat = 'http://127.0.0.1:47321/api/chat/completions';
(async () => {
  await context.window.fetch(chat, {method: 'POST', body: '{"x":1}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'alto');
  assert.equal(await sent.at(-1).text(), '{"x":1}', 'the body is untouched');

  // A new chat: the choice is kept as the next chats' start, and saved for the chat once it has an id.
  click(trigger);
  assert.equal(menu.getAttribute('hidden'), null);
  click(levels[1]);
  assert.equal(menu.getAttribute('hidden'), '', 'picking a level closes the menu');
  assert.match(trigger.textContent, /^Basso/);
  assert.equal(levels[1].attributes['aria-checked'], 'true');
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'basso');
  location.pathname = '/c/chat-a';
  timers.forEach((tick) => tick());
  assert.deepEqual(JSON.parse(storage['earendel-thinking:chat-a']), {on: true, level: 'basso'});

  // Off for this chat: every level is unavailable and the request says "spento".
  click(toggle);
  assert.equal(toggle.attributes['aria-checked'], 'false');
  assert.match(trigger.textContent, /^Spento/);
  assert.ok(levels.every((row) => row.attributes.disabled === ''));
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'spento');

  // Another chat keeps its own; chat-a is still off when it comes back.
  storage['earendel-thinking:chat-b'] = JSON.stringify({on: true, level: 'medio'});
  location.pathname = '/c/chat-b';
  timers.forEach((tick) => tick());
  assert.match(trigger.textContent, /^Medio/);
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'medio');
  location.pathname = '/c/chat-a';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'spento');

  // A damaged or unknown saved value falls back to the default.
  storage['earendel-thinking:chat-a'] = '{"on":true,"level":"ultra"}';
  storage['earendel-thinking-next'] = 'not json';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'alto');

  // Only same-origin chat requests carry it.
  await context.window.fetch('http://127.0.0.1:47321/api/v1/chats/1', {method: 'GET'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), null);
  await context.window.fetch('https://example.com/api/chat/completions', {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), null);

  // Put back beside the model when the composer re-renders; Escape closes the menu.
  group.removeChild(root);
  timers.forEach((tick) => tick());
  assert.equal(group.children[1], root);
  click(trigger);
  documentListeners.keydown({key: 'Escape'});
  assert.equal(menu.getAttribute('hidden'), '');
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
