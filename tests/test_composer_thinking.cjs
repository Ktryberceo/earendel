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
const body = element('body');
const location = {href: 'http://127.0.0.1:47321/', origin: 'http://127.0.0.1:47321', pathname: '/'};
const context = {
  location,
  localStorage: {getItem: (k) => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); }},
  document: {readyState: 'complete', head, body, createElement: element,
    getElementById: (id) => (id === 'message-input-container' ? container : head.children.find((c) => c.id === id) || null),
    addEventListener(name, callback) { documentListeners[name] = callback; }},
  setInterval(callback) { timers.push(callback); },
  innerWidth: 1280, innerHeight: 400,
  addEventListener(name, callback) { documentListeners['window:' + name] = callback; },
  URL, Request, Headers, JSON,
};
context.window = context;
context.fetch = function (input, init) { sent.push(new Request(input, init)); return Promise.resolve({ok: true}); };
vm.runInNewContext(code, context);

const click = (node) => node.listeners.click({preventDefault() {}, stopPropagation() {}});
const root = group.children[1];
assert.equal(root.id, 'earendel-thinking', 'right after the model selector');
assert.equal(group.children[2], send);
const trigger = root.children[0];
// The menu is a layer of its own on <body>, never inside the composer (final26: transparent, under
// Open WebUI's suggestions).
const menu = body.children.find((c) => c.id === 'earendel-thinking-menu');
assert.ok(menu && root.children.length === 1, 'the menu lives on <body>');
assert.match(trigger.textContent, /^Automatico/, 'default: on, Automatico (the host picks the level from the message)');
assert.equal(menu.getAttribute('hidden'), '');
const toggle = menu.children.find((c) => c.attributes.role === 'menuitemcheckbox');
const levels = menu.children.filter((c) => c.attributes.role === 'menuitemradio');
assert.deepEqual(levels.map((row) => row.children[0].textContent), ['Automatico', 'Rapido', 'Equilibrato', 'Accurato', 'Profondo'], 'names in words');
assert.ok(levels.slice(1).every((row) => /token/.test(row.children[0].children[0].textContent)), 'the tokens as the detail');
assert.equal(toggle.attributes['aria-checked'], 'true');
// A named button that opens a menu; redrawn only when the choice changes, so the text VoiceOver is
// reading is not rebuilt every second (final27: «Automatico» missing from the accessibility tree).
assert.equal(trigger.tag, 'button');
assert.equal(trigger.attributes['aria-haspopup'], 'menu');
assert.match(trigger.attributes['aria-label'], /^Ragionamento: Automatico/);
const drawn = trigger.children.length;
timers.forEach((tick) => tick());
timers.forEach((tick) => tick());
assert.equal(trigger.children.length, drawn, 'nothing changed, nothing redrawn');

const chat = 'http://127.0.0.1:47321/api/chat/completions';
(async () => {
  await context.window.fetch(chat, {method: 'POST', body: '{"x":1}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'auto', 'not chosen: the host decides');
  assert.equal(await sent.at(-1).text(), '{"x":1}', 'the body is untouched');
  // final26 saved the old default (alto) for every chat it opened, unpicked: that still reads as automatic.
  location.pathname = '/c/old-chat';
  storage['earendel-thinking:old-chat'] = JSON.stringify({on: true, level: 'alto'});
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'auto');
  storage['earendel-thinking:old-chat'] = JSON.stringify({on: true, level: 'alto', picked: true});
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'alto', 'a picked Profondo stays');
  location.pathname = '/';

  // A new chat: the choice is kept as the next chats' start, and saved for the chat once it has an id.
  click(trigger);
  assert.equal(menu.getAttribute('hidden'), null);
  click(levels[2]);
  assert.equal(menu.getAttribute('hidden'), '', 'picking a level closes the menu');
  assert.match(trigger.textContent, /^Equilibrato/);
  assert.equal(levels[2].attributes['aria-checked'], 'true');
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'basso');
  location.pathname = '/c/chat-a';
  timers.forEach((tick) => tick());
  assert.deepEqual(JSON.parse(storage['earendel-thinking:chat-a']), {on: true, level: 'basso', picked: true});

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
  assert.match(trigger.textContent, /^Accurato/);
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'medio');
  location.pathname = '/c/chat-a';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'spento');

  // A damaged or unknown saved value falls back to the default.
  storage['earendel-thinking:chat-a'] = '{"on":true,"level":"ultra"}';
  storage['earendel-thinking-next'] = 'not json';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'auto');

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
  // The menu stays inside the window (final22: it opened past its edge): above the button when there
  // is room, else below, moved left from the right edge, scrolling when the window is too short.
  const spot = context.window.__earendelThinkingSpot;
  const view = {width: 1280, height: 800};
  let at = spot({left: 900, right: 990, top: 700, bottom: 724}, {width: 232, height: 300}, view);
  assert.deepEqual([at.left, at.top, at.scrolls], [758, 392, false], 'above the button, right edges aligned');
  at = spot({left: 1220, right: 1300, top: 700, bottom: 724}, {width: 232, height: 300}, view);
  assert.equal(at.left, 1280 - 232 - 8, 'moved left from the window edge');
  at = spot({left: 900, right: 990, top: 40, bottom: 64}, {width: 232, height: 300}, view);
  assert.equal(at.top, 72, 'no room above: below the button');
  at = spot({left: 900, right: 990, top: 150, bottom: 174}, {width: 232, height: 300}, {width: 1280, height: 320});
  assert.ok(at.top >= 8 && at.top + at.maxHeight <= 312, 'no room above or below: inside the window ' + JSON.stringify(at));
  at = spot({left: 10, right: 60, top: 100, bottom: 124}, {width: 232, height: 600}, {width: 200, height: 300});
  assert.ok(at.left >= 8 && at.maxHeight === 284 && at.scrolls && at.top === 8, 'a tiny window: it scrolls ' + JSON.stringify(at));
  for (let i = 0; i < 200; i++) {
    const w = 200 + (i * 37) % 1400, h = 200 + (i * 53) % 900;
    const x = (i * 97) % w, y = (i * 71) % h;
    const s = spot({left: x, right: x + 60, top: y, bottom: y + 24}, {width: 232, height: 300}, {width: w, height: h});
    assert.ok(s.left >= 8 && s.top >= 8 && s.top + s.maxHeight <= h - 8 + 0.001, 'inside ' + JSON.stringify([w, h, x, y, s]));
  }
  // Opening places it, as a fixed layer at the computed spot; a resize places it again.
  trigger.getBoundingClientRect = () => ({left: 1180, right: 1270, top: 40, bottom: 64});
  menu.offsetWidth = 232;
  menu.scrollHeight = 300;
  click(trigger);
  assert.deepEqual([menu.style.position, menu.style.left, menu.style.top], ['fixed', '1038px', '72px'], 'below the button, inside');
  context.innerHeight = 300;
  documentListeners['window:resize']();
  assert.deepEqual([menu.style.top, menu.style.maxHeight, menu.style.overflowY], ['8px', '284px', 'auto'], 'a shorter window: it scrolls');
  // Opaque and above everything: the stylesheet gives the layer its own solid surface, the top z-index.
  const css = head.children.find((c) => c.id === 'earendel-thinking-style').textContent;
  assert.match(css, /#earendel-thinking-menu\{position:fixed;z-index:2147483000;[^}]*background-color:var\(--surface\)/);
  assert.match(css, /--surface:#ffffff/);
  assert.match(css, /html\.dark #earendel-thinking-menu\{[^}]*--surface:#1c1c1e/);
  // Above the whole composer: the field you write in stays clear.
  container.getBoundingClientRect = () => ({left: 300, right: 1270, top: 200, bottom: 290});
  context.innerHeight = 800;
  trigger.getBoundingClientRect = () => ({left: 1180, right: 1270, top: 260, bottom: 284});
  menu.scrollHeight = 150;
  documentListeners['window:resize']();
  assert.equal(menu.style.top, (200 - 8 - 150) + 'px', 'it ends 8 px above the composer, not over its field');
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
