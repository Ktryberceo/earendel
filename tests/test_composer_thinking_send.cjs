// The level a chat request carries is checked when it is sent (audit 2026-11-29): never one the
// request's model does not have, also for the first request before the engine's table has loaded and
// right after the model changed, before the menu's own repair ran.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Ragionamento in the composer');
const end = source.indexOf('// Italian for the chat.');
assert.ok(start > 0 && end > start, 'the section sits before the Progetto mode');
const code = source.slice(start, end);

const storage = {};
const sent = [];
let asked = 0;
let clock = 1_000_000;
storage['earendel-thinking:chat1'] = JSON.stringify({on: true, level: 'high', picked: true});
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
const location = {href: 'http://127.0.0.1:47321/c/chat1', origin: 'http://127.0.0.1:47321', pathname: '/c/chat1'};
const context = {
  location,
  localStorage: {getItem: (k) => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); }},
  document: {readyState: 'complete', head, body, createElement: element,
    getElementById: (id) => (id === 'message-input-container' ? container : head.children.find((c) => c.id === id) || null),
    addEventListener(name, callback) { documentListeners[name] = callback; }},
  setInterval(callback) { timers.push(callback); },
  innerWidth: 1280, innerHeight: 400,
  addEventListener(name, callback) { documentListeners['window:' + name] = callback; },
  URL, Request, Headers, JSON, AbortSignal,
  Date: {now: () => clock},
};
context.window = context;
const session = {selectedModels: JSON.stringify(['effort-model'])};
context.sessionStorage = {getItem: (k) => (k in session ? session[k] : null)};
const budget = (en, it) => ({en, it, hint_en: en + ' hint', hint_it: it + ' hint'});
const TABLE = {models: {
  'qwen3.6:35b-coding': {title: 'Qwen3.6 35B-A3B', levels: [{id: 'spento', ...budget('Off', 'Spento')}, {id: 'acceso', ...budget('On', 'Acceso')}]},
  'effort-model': {title: 'Effort Model', levels: [{id: 'spento', ...budget('Off', 'Spento')}, {id: 'low', ...budget('Low', 'Poco')}, {id: 'high', ...budget('High', 'Molto')}]},
  'small-effort': {title: 'Small', levels: [{id: 'spento', ...budget('Off', 'Spento')}, {id: 'low', ...budget('Low', 'Poco')}, {id: 'medium', ...budget('Medium', 'Medio')}]},
  'always-thinks': {title: 'Fixed', levels: [{id: 'acceso', ...budget('On', 'Acceso')}]},
}};
let answerTable = null;  // resolves the table's request when the test says so
context.fetch = function (input, init) {
  const request = input instanceof Request ? new Request(input, init) : new Request(new URL(input, location.href), init);
  sent.push(request);
  if (request.url.endsWith('/earendel/reasoning')) { asked += 1; return new Promise((resolve) => { answerTable = resolve; }); }
  return Promise.resolve({ok: true});
};
context.setTimeout = (callback) => { timers.later = callback; return 1; };
vm.runInNewContext(code, context);
const settle = () => new Promise((resolve) => setImmediate(resolve));
const thinking = () => sent.filter((r) => r.url.endsWith('/api/chat/completions')).at(-1).headers.get('X-Earendel-Thinking');
const chat = (model) => context.window.fetch('http://127.0.0.1:47321/api/chat/completions', {method: 'POST', body: JSON.stringify(model ? {model, messages: []} : {messages: []})});

(async () => {
  await settle();
  assert.equal(asked, 1, 'the table is asked at start');
  // The person sends at once, before the engine's table has answered: the request waits for it
  // instead of going out as Automatico (or with an effort nobody checked).
  const first = chat('effort-model');
  await settle();
  assert.equal(sent.filter((r) => r.url.endsWith('/api/chat/completions')).length, 0, 'held until the table is known');
  answerTable({ok: true, json: () => Promise.resolve(TABLE)});
  await first;
  assert.equal(thinking(), 'effort:high', 'the chat\'s stored effort, checked against the model');
  // The model changed in the selector and the menu has not repaired the stored level yet (no tick):
  // the request's own model decides, and an effort it lacks becomes its nearest.
  session.selectedModels = JSON.stringify(['qwen3.6:35b-coding']);
  await chat();
  assert.equal(thinking(), 'acceso', 'an on/off model is sent On, never «effort:high»');
  await chat('small-effort');
  assert.equal(thinking(), 'effort:medium', 'the body\'s model wins over the selector; high is medium there');
  await chat('always-thinks');
  assert.equal(thinking(), 'acceso', 'a model that cannot stop thinking: On');
  storage['earendel-thinking:chat1'] = JSON.stringify({on: false, level: 'high', picked: true});
  await chat('always-thinks');
  assert.equal(thinking(), 'acceso', 'Off is no level of a model that always thinks');
  await chat('effort-model');
  assert.equal(thinking(), 'spento');
  storage['earendel-thinking:chat1'] = JSON.stringify({on: true, level: 'acceso', picked: true});
  await chat('effort-model');
  assert.equal(thinking(), 'auto', 'On on a model with named efforts: Automatico, as its menu shows');
  await chat('not-in-the-table');
  assert.equal(thinking(), 'acceso', 'a model the table does not list: the row the menu shows');
  storage['earendel-thinking:chat1'] = JSON.stringify({on: true, level: 'high', picked: true});
  await chat('not-in-the-table');
  assert.equal(thinking(), 'acceso', 'an effort known from another model is never sent to a model the table does not list');
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
