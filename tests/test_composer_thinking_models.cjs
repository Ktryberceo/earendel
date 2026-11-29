// The composer's levels are the selected model's own (2026-11-29): the engine's table lists what its
// template has, «Massimo» above the old 1,536-token ceiling, a named effort travels as "effort:<v>",
// and a chat that changes model keeps the nearest level that model has.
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
const session = {selectedModels: JSON.stringify(['qwen3.6:35b-coding'])};
context.sessionStorage = {getItem: (k) => (k in session ? session[k] : null)};
const budget = (en, it) => ({en, it, hint_en: en + ' hint', hint_it: it + ' hint'});
const TABLE = {models: {
  'qwen3.6:35b-coding': {title: 'Qwen3.6 35B-A3B', levels: [
    {id: 'spento', ...budget('Off', 'Spento')}, {id: 'minimo', ...budget('Quick', 'Rapido')}, {id: 'basso', ...budget('Balanced', 'Equilibrato')},
    {id: 'medio', ...budget('Careful', 'Accurato')}, {id: 'alto', ...budget('Deep', 'Profondo')}, {id: 'massimo', ...budget('Longest', 'Massimo')}]},
  'effort-model': {title: 'Effort Model', levels: [{id: 'spento', ...budget('Off', 'Spento')}, {id: 'low', ...budget('Low', 'Poco')}, {id: 'high', ...budget('High', 'Molto')}]},
}};
context.fetch = function (input, init) {
  const request = input instanceof Request ? new Request(input, init) : new Request(new URL(input, location.href), init);
  sent.push(request);
  if (request.url.endsWith('/earendel/reasoning')) return Promise.resolve({ok: true, json: () => Promise.resolve(TABLE)});
  if (request.url.includes('/earendel/reasoning/applied?turn=')) {
    return Promise.resolve({ok: true, json: () => Promise.resolve({turns: {'a-1': {model: 'Qwen3.6 35B-A3B', level: 'massimo', tokens: 12288}}})});
  }
  return Promise.resolve({ok: true});
};
vm.runInNewContext(code, context);


const click = (node) => node.listeners.click({preventDefault() {}, stopPropagation() {}});
const tick = () => timers.forEach((f) => f());
const flush = () => new Promise((r) => setTimeout(r, 0));
const chat = 'http://127.0.0.1:47321/api/chat/completions';
// A chat that picked Massimo before this page loaded keeps it while the table loads.
location.pathname = '/c/kept';
storage['earendel-thinking:kept'] = JSON.stringify({on: true, level: 'massimo', picked: true});
(async () => {
  tick();
  assert.deepEqual(JSON.parse(storage['earendel-thinking:kept']), {on: true, level: 'massimo', picked: true}, 'not overwritten on the first tick');
  await flush(); await flush();
  tick();
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'massimo', 'still Massimo once the table arrived');
  location.pathname = '/';
  delete storage['earendel-thinking-next'];
  // Nothing chosen: the model's line of the table (the coordinator's chat_default).
  TABLE.models['qwen3.6:35b-coding'].chat_default = 'alto';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'alto', 'the table default when nothing was chosen');
  delete TABLE.models['qwen3.6:35b-coding'].chat_default;
  const menu = body.children.find((c) => c.id === 'earendel-thinking-menu');
  const rows = () => menu.children.filter((c) => c.attributes.role === 'menuitemradio');
  const names = () => rows().map((row) => row.children[0].childNodes ? row.children[0].textContent : row.children[0].textContent);
  assert.deepEqual(rows().map((r) => r.children[0].textContent), ['Automatico', 'Rapido', 'Equilibrato', 'Accurato', 'Profondo', 'Massimo'],
    'Heavy: the four chat levels and Massimo above them, off left to the switch');
  // Massimo reaches the host as its own level.
  click(rows()[5]);
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'massimo');
  // Another model with named efforts: its own levels, the nearest kept, sent as effort:<value>.
  session.selectedModels = JSON.stringify(['effort-model']);
  tick();
  assert.deepEqual(rows().map((r) => r.children[0].textContent), ['Automatico', 'Poco', 'Molto']);
  assert.equal(rows()[2].attributes['aria-checked'], 'true', 'Massimo became the most this model has');
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'effort:high');
  // Back: the nearest again; Automatico stays Automatico everywhere.
  click(rows()[1]);
  session.selectedModels = JSON.stringify(['qwen3.6:35b-coding']);
  tick();
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'minimo');
  click(rows()[0]);
  session.selectedModels = JSON.stringify(['effort-model']);
  tick();
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'auto');
  // A model the table does not know: the four chat levels.
  session.selectedModels = JSON.stringify(['cloud/anthropic/x']);
  tick();
  assert.deepEqual(rows().map((r) => r.children[0].textContent), ['Automatico', 'Rapido', 'Equilibrato', 'Accurato', 'Profondo']);
  const nearest = context.window.__earendelThinkingNearest;
  const L = (...ids) => ids.map((id) => ({id}));
  assert.equal(nearest(L('auto', 'a', 'b', 'c'), L('auto', 'x', 'y', 'z', 'w', 'v'), 'y'), 'b');
  assert.equal(nearest(L('auto', 'a', 'b'), L('auto', 'x'), 'x'), 'b');
  // Each answer says beside its model the level it ran at, as the engine applied it.
  const box = element('div');
  box.id = 'message-a-1';
  const name = element('div');
  const answer = element('div');
  box.appendChild(name);
  box.appendChild(answer);
  Object.defineProperty(answer, 'previousElementSibling', {get: () => name});
  box.getElementsByClassName = (c) => (c === 'chat-assistant' ? [answer] : []);
  name.getElementsByClassName = (c) => name.children.filter((x) => x.className === c);
  context.document.querySelectorAll = () => [box];
  const byId = context.document.getElementById;
  context.document.getElementById = (id) => (id === 'message-a-1' ? box : byId(id));
  context.window.__earendelThinkingAnswers();
  await flush(); await flush(); await flush();
  const mark = name.children.find((c) => c.className === 'earendel-level');
  assert.ok(mark, 'a mark beside the model name');
  assert.equal(mark.textContent, 'ragionamento: Massimo');
  assert.match(mark.title, /^Qwen3\.6 35B-A3B, ragionamento: Massimo$/);
  assert.deepEqual(JSON.parse(storage['earendel-level:a-1']), {model: 'Qwen3.6 35B-A3B', level: 'massimo'}, 'kept once known');
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
