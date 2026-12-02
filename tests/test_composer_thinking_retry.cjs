// The engine's reasoning table, when its first request fails, is asked again 5 s later, not a minute
// later: until it is known a chat's stored named effort cannot be read and is sent as
// Automatico.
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
let asked = 0, stall = false;
let abortProbe;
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
  URL, Request, Headers, JSON, AbortSignal: {timeout() { const c = new AbortController(); abortProbe = () => c.abort(); return c.signal; }},
  Date: {now: () => clock},
};
context.window = context;
const session = {selectedModels: JSON.stringify(['effort-model'])};
context.sessionStorage = {getItem: (k) => (k in session ? session[k] : null)};
const budget = (en, it) => ({en, it, hint_en: en + ' hint', hint_it: it + ' hint'});
const TABLE = {models: {
  'qwen3.6:35b-coding': {title: 'Qwen3.6 35B-A3B', levels: [{id: 'spento', ...budget('Off', 'Spento')}, {id: 'acceso', ...budget('On', 'Acceso')}]},
  'effort-model': {title: 'Effort Model', levels: [{id: 'spento', ...budget('Off', 'Spento')}, {id: 'low', ...budget('Low', 'Poco')}, {id: 'high', ...budget('High', 'Molto')}]},
}};
context.fetch = function (input, init) {
  const request = input instanceof Request ? new Request(input, init) : new Request(new URL(input, location.href), init);
  sent.push(request);
  if (request.url.endsWith('/earendel/reasoning')) { asked += 1;
    if (stall) return new Promise((_, reject) => request.signal.addEventListener('abort', () => reject(new Error('stalled'))));
    return Promise.resolve(asked === 1 ? {ok: false, status: 502} : {ok: true, json: () => Promise.resolve(TABLE)}); }
  if (request.url.includes('/earendel/reasoning/applied?turn=')) {
    return Promise.resolve({ok: true, json: () => Promise.resolve({turns: {'a-1': {model: 'Qwen3.6 35B-A3B', level: 'acceso', tokens: null}}})});
  }
  return Promise.resolve({ok: true});
};
vm.runInNewContext(code, context);
const tick = () => timers.forEach((f) => f());
const settle = () => new Promise((resolve) => setImmediate(resolve));

(async () => {
  await settle();
  assert.equal(asked, 1, 'asked once at start, and the engine failed');
  tick();
  await settle();
  assert.equal(asked, 1, 'not asked again every second');
  clock += 5000;
  tick();
  await settle();
  assert.equal(asked, 2, 'asked again 5 s later, not a minute later');
  await context.window.fetch('http://127.0.0.1:47321/api/chat/completions', {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'effort:high', 'the chat\'s stored effort is sent');
  tick();
  await settle();
  assert.equal(asked, 2, 'once known, the table is not asked every second');
  // A chat opened on the same model whose stored effort that model does not have: repaired to the
  // nearest level it has, so the label and what is sent agree.
  session.selectedModels = JSON.stringify(['qwen3.6:35b-coding']);
  tick();
  storage['earendel-thinking:chat2'] = JSON.stringify({on: true, level: 'high', picked: true});
  location.pathname = '/c/chat2';
  location.href = 'http://127.0.0.1:47321/c/chat2';
  tick();
  await context.window.fetch('http://127.0.0.1:47321/api/chat/completions', {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'acceso', 'an on/off model is sent On, not an effort it lacks');
  assert.equal(JSON.parse(storage['earendel-thinking:chat2']).level, 'acceso');
  stall = true;
  clock += 60000;
  tick();
  await settle();
  const before = asked;
  if (abortProbe) abortProbe();
  await settle();
  stall = false;
  clock += 5000;
  tick();
  await settle();
  assert.equal(asked, before + 1, 'stalled metadata is retried after the local service recovers');
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
