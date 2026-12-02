// Controls tied to Open WebUI 0.11.4's class names (audit 2026-11-29: they failed in silence). When
// an anchor stops matching, the control's name is said once in the console and the control is shown
// in a fallback place; it goes back to its place when the anchor returns, never twice. (The model
// menu's rail is checked in tests/test_model_picker.cjs.)
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');

function console_() {
  const warnings = [];
  return {warnings, console: {warn: (...a) => warnings.push(a.join(' ')), error() {}, log() {}}};
}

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

test('Ragionamento: no model group for three checks, then at the end of the composer, and back when it returns', () => {
  const code = source.slice(source.indexOf('// Ragionamento in the composer'), source.indexOf('// Italian for the chat.'));
  const container = element('div');
  container.appendChild(element('div'));
  let group = null;
  container.querySelector = (selector) => (selector === 'div.self-end' ? group : null);
  const head = element('head');
  const body = element('body');
  const timers = [];
  const {warnings, console} = console_();
  const location = {href: 'http://127.0.0.1:47321/', origin: 'http://127.0.0.1:47321', pathname: '/'};
  const context = {location, console,
    localStorage: {getItem: () => null, setItem() {}}, sessionStorage: {getItem: () => null},
    document: {readyState: 'complete', head, body, createElement: element,
      getElementById: (id) => (id === 'message-input-container' ? container : head.children.find((c) => c.id === id) || null),
      addEventListener() {}},
    setInterval(callback) { timers.push(callback); }, innerWidth: 1280, innerHeight: 400, addEventListener() {},
    URL, Request, Headers, JSON, fetch: () => Promise.resolve({ok: false})};
  context.window = context;
  vm.runInNewContext(code, context);
  const tick = () => timers.forEach((f) => f());
  const placed = () => container.children.filter((c) => c.id === 'earendel-thinking');
  // vm ran ensure() once at load: one check without the group (a re-render) moves nothing.
  assert.equal(placed().length, 0);
  assert.equal(warnings.length, 0);
  tick(); tick();
  assert.equal(container.children.at(-1).id, 'earendel-thinking', 'at the end of the composer, in sight');
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /Ragionamento/);
  assert.match(warnings[0], /div\.self-end/);
  tick(); tick();
  assert.equal(warnings.length, 1, 'said once');
  // The group is back: the control returns beside the model, and is not left in the fallback too.
  group = element('div');
  group.appendChild(element('div'));
  group.appendChild(element('button'));
  tick();
  assert.equal(group.children[1].id, 'earendel-thinking');
  assert.equal(placed().length, 0);
});

// A tiny element for the «…» menu: children, classes, attributes, the selectors fill() uses.
class Node {
  constructor(tag, className = '') { this.tagName = tag; this.className = className; this.children = []; this.attributes = {}; this.textContent = ''; this.listeners = {}; }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
  appendChild(c) { this.children.push(c); return c; }
  insertBefore(c, ref) { const at = this.children.indexOf(ref); if (at < 0) this.children.push(c); else this.children.splice(at, 0, c); return c; }
  get firstChild() { return this.children[0] || null; }
  addEventListener(name, f) { this.listeners[name] = f; }
  all() { return this.children.flatMap((c) => [c, ...(c.all ? c.all() : [])]); }
  querySelectorAll(selector) {
    const has = (c, name) => String(c.className).split(/\s+/).includes(name);
    if (selector[0] === '.') return this.all().filter((c) => has(c, selector.slice(1)));
    return this.all().filter((c) => c.tagName === selector);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

test('Transcript view: the «…» menu under another class still gets the levels, said once', () => {
  const from = source.indexOf('// Transcript view');
  const code = source.slice(from, source.indexOf('\n})();\n', from) + 7);
  const {warnings, console} = console_();
  const timers = [];
  let listener = null;
  const other = new Node('div', 'dropdown-panel');
  other.setAttribute('role', 'menu');
  other.appendChild(new Node('button', 'flex rounded-xl'));
  // Earendel's own Ragionamento menu stays on <body>, hidden, with role="menu": never a fallback.
  const ours = new Node('div');
  ours.id = 'earendel-thinking-menu';
  ours.setAttribute('role', 'menu');
  ours.hasAttribute = (k) => k === 'hidden';
  other.hasAttribute = () => false;
  let menus = [ours];
  const html = {};
  const document = {
    documentElement: {getAttribute: (k) => (k in html ? html[k] : null), setAttribute: (k, v) => { html[k] = v; }},
    head: {appendChild() {}}, getElementById: () => null, createElement: (tag) => new Node(tag),
    querySelectorAll: (selector) => (selector === '.app-dropdown-menu, [role="menu"]' ? menus : []),
    addEventListener: (name, f) => { if (name === 'click') listener = f; }};
  const window = {};
  vm.runInNewContext(code, {window, document, console, location: {pathname: '/c/chat-one'}, localStorage: {getItem: () => null, setItem() {}},
    setInterval() {}, setTimeout: (f) => timers.push(f)});
  const trigger = {closest: (s) => (s === '#chat-context-menu-button' ? {} : null)};
  const run = () => { while (timers.length) timers.shift()(); };
  // The click that only closes a menu already open (no new menu appears): nothing said, nothing drawn,
  // and Earendel's own hidden menu is never filled.
  listener({target: trigger});
  run();
  assert.equal(warnings.length, 0, 'a click that opened no menu says nothing');
  assert.equal(ours.querySelectorAll('.earendel-transcript-item').length, 0);
  // The «…» click opens a menu Open WebUI no longer marks as before.
  listener({target: trigger});
  menus = [ours, other];
  run();
  assert.equal(other.querySelectorAll('.earendel-transcript-item').length, 3, 'the three levels are in the menu that opened');
  assert.equal(ours.querySelectorAll('.earendel-transcript-item').length, 0, 'never in Earendel\'s own menu');
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /Transcript view/);
  // Closing it: the menu was there before the click, so it is not taken again.
  listener({target: trigger});
  menus = [ours];
  run();
  assert.equal(warnings.length, 1, 'said once, and never for a menu just closed');
});
