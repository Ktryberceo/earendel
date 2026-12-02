// The composer's rows are the selected model's own (founder, 2026-11-29): Automatico and On for a model
// with only on and off, its named efforts for one that has them (sent as "effort:<v>"); a chat that
// changes model keeps the nearest level that model has. A stored old level means On.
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
let recorded = false;
let cloudIdentity = {model: 'GPT-6.2-Sol', provider: 'ChatGPT', id: 'cloud/chatgpt/gpt-6.2-sol'};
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
  URL, Request, Headers, JSON, AbortSignal,
};
context.window = context;
const session = {selectedModels: JSON.stringify(['qwen3.6:35b-coding'])};
context.sessionStorage = {getItem: (k) => (k in session ? session[k] : null)};
const budget = (en, it) => ({en, it, hint_en: en + ' hint', hint_it: it + ' hint'});
const TABLE = {models: {
  'qwen3.6:35b-coding': {title: 'Qwen3.6 35B-A3B', levels: [{id: 'spento', ...budget('Off', 'Spento')}, {id: 'acceso', ...budget('On', 'Acceso')}]},
  'effort-model': {title: 'Effort Model', levels: [{id: 'spento', ...budget('Off', 'Spento')}, {id: 'low', ...budget('Low', 'Poco')}, {id: 'high', ...budget('High', 'Molto')}]},
}};
context.fetch = function (input, init) {
  const request = input instanceof Request ? new Request(input, init) : new Request(new URL(input, location.href), init);
  sent.push(request);
  if (request.url.endsWith('/earendel/reasoning')) return Promise.resolve({ok: true, json: () => Promise.resolve(TABLE)});
  if (request.url.endsWith('turn=cloud-id')) return Promise.resolve({ok: true, json: async () => ({turns: {'cloud-id': cloudIdentity}})});
  if (request.url.includes('/earendel/reasoning/applied?turn=')) {
    return Promise.resolve({ok: true, json: () => Promise.resolve({turns: recorded ? {[request.url.endsWith('turn=pending') ? 'pending' : 'a-1']: {model: 'Qwen3.6 35B-A3B', slot: 'Arc Heavy', quant: 'Q8_0', level: 'acceso', tokens: null}} : {}})});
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
storage['earendel-thinking:kept'] = JSON.stringify({on: true, level: 'effort:x', picked: true});
(async () => {
  tick();
  assert.deepEqual(JSON.parse(storage['earendel-thinking:kept']), {on: true, level: 'effort:x', picked: true}, 'not overwritten on the first tick');
  await flush(); await flush();
  tick();
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  // A model's effort stored before the table arrived is kept through the load (here no model has it,
  // so once the table is known it becomes Automatico, written by the person's next choice only).
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'auto');
  // An old level stored in an older chat is Automatico.
  storage['earendel-thinking:kept'] = JSON.stringify({on: true, level: 'massimo', picked: true});
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'auto');
  location.pathname = '/';
  delete storage['earendel-thinking-next'];
  // Nothing chosen: the model's line of the table (the coordinator's chat_default).
  TABLE.models['qwen3.6:35b-coding'].chat_default = 'acceso';
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'acceso', 'the table default when nothing was chosen');
  delete TABLE.models['qwen3.6:35b-coding'].chat_default;
  const menu = body.children.find((c) => c.id === 'earendel-thinking-menu');
  const rows = () => menu.children.filter((c) => c.attributes.role === 'menuitemradio');
  const names = () => rows().map((row) => row.children[0].childNodes ? row.children[0].textContent : row.children[0].textContent);
  assert.deepEqual(rows().map((r) => r.children[0].textContent), ['Automatico', 'Acceso'],
    'a model with only on and off: no levels of ours, off left to the switch');
  click(rows()[1]);
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'acceso');
  // Another model with named efforts: its own levels, the nearest kept, sent as effort:<value>.
  session.selectedModels = JSON.stringify(['effort-model']);
  tick();
  assert.deepEqual(rows().map((r) => r.children[0].textContent), ['Automatico', 'Poco', 'Molto']);
  assert.equal(rows()[0].attributes['aria-checked'], 'true', 'On on a model with efforts: Automatico decides');
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'auto');
  click(rows()[2]);
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'effort:high');
  const localChoice = storage['earendel-thinking-next'];
  session.selectedModels = JSON.stringify(['cloud/chatgpt/account-model']);
  tick();
  assert.deepEqual(rows().map((r) => r.children[0].textContent), ['Gestito dal modello']);
  const toggle = menu.children.find(c => c.getAttribute('role') === 'menuitemcheckbox');
  assert.equal(toggle.getAttribute('disabled'), '');
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), null);
  TABLE.models['cloud/chatgpt/account-model'] = {levels:[{id:'high', en:'high', it:'high'}]};
  session.selectedModels = JSON.stringify(['effort-model']); tick();
  session.selectedModels = JSON.stringify(['cloud/chatgpt/account-model']); tick();
  assert.deepEqual(rows().map((r) => r.children[0].textContent), ['Gestito dal modello','high']);
  click(rows()[1]);
  await context.window.fetch(chat, {method:'POST', body:'{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'effort:high');
  TABLE.models['cloud/chatgpt/can-disable'] = {levels:[{id:'spento', en:'Off', it:'Spento'},{id:'low', en:'low', it:'low'}]};
  session.selectedModels = JSON.stringify(['cloud/chatgpt/can-disable']); tick();
  assert.equal(toggle.getAttribute('disabled'), null);
  click(toggle);
  await context.window.fetch(chat, {method:'POST', body:'{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'spento');
  session.selectedModels = JSON.stringify(['cloud/chatgpt/account-model']); tick();
  await context.window.fetch(chat, {method:'POST', body:'{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'effort:high');
  assert.equal(storage['earendel-thinking-next'], localChoice);
  session.selectedModels = JSON.stringify(['effort-model']); tick();
  await context.window.fetch(chat, {method:'POST', body:'{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'effort:high');
  // Back: the nearest again; Automatico stays Automatico everywhere.
  click(rows()[1]);
  session.selectedModels = JSON.stringify(['qwen3.6:35b-coding']);
  tick();
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'acceso', 'an effort on a model with only on and off: On');
  click(rows()[0]);
  session.selectedModels = JSON.stringify(['effort-model']);
  tick();
  await context.window.fetch(chat, {method: 'POST', body: '{}'});
  assert.equal(sent.at(-1).headers.get('X-Earendel-Thinking'), 'auto');
  // A model the table does not know: the four chat levels.
  session.selectedModels = JSON.stringify(['cloud/anthropic/x']);
  tick();
  assert.deepEqual(rows().map((r) => r.children[0].textContent), ['Automatico', 'Acceso']);
  const nearest = context.window.__earendelThinkingNearest;
  const L = (...ids) => ids.map((id) => ({id}));
  assert.equal(nearest(L('auto', 'a', 'b', 'c'), L('auto', 'x', 'y', 'z', 'w', 'v'), 'y'), 'b');
  assert.equal(nearest(L('auto', 'acceso'), L('auto', 'x', 'y'), 'y'), 'acceso');
  assert.equal(nearest(L('auto', 'a', 'b'), L('auto', 'acceso'), 'acceso'), 'auto');
  // Each answer says beside its model the level it ran at, as the engine applied it.
  const box = element('div');
  box.id = 'message-a-1';
  const name = element('div');
  const heading = element('span');
  heading.textContent = 'Arc Medium · Qwen3.8 27B Q8';
  const content = element('div');
  box.querySelector = (selector) => ({'#response-message-model-name': heading, '#response-content-container': content})[selector] || null;
  const answer = element('div');
  box.appendChild(name);
  box.appendChild(answer);
  Object.defineProperty(answer, 'previousElementSibling', {get: () => name});
  box.getElementsByClassName = (c) => (c === 'chat-assistant' ? [answer] : []);
  name.getElementsByClassName = (c) => name.children.filter((x) => x.className === c);
  context.document.querySelectorAll = () => [box];
  const byId = context.document.getElementById;
  context.document.getElementById = (id) => (id === 'message-a-1' ? box : byId(id));
  let now = Date.now();
  context.Date = {now: () => now};
  for (let i = 0; i < 3; i++) {
    context.window.__earendelThinkingAnswers();
    await flush();
    now += 16000;
  }
  assert.equal(heading.textContent, 'Arc Medium · Qwen3.8 27B Q8');
  content.textContent = 'Risposta del modello appena caricato';
  recorded = true;
  context.window.__earendelThinkingAnswers();
  await flush(); await flush(); await flush();
  const mark = name.children.find((c) => c.className === 'earendel-level');
  assert.equal(heading.textContent, 'Arc Heavy · Qwen3.6 35B-A3B Q8', 'visible name uses the model that answered');
  heading.textContent = 'Arc Medium · Qwen3.8 27B Q8';
  context.window.__earendelThinkingAnswers();
  assert.equal(heading.textContent, 'Arc Heavy · Qwen3.6 35B-A3B Q8', 'a re-render still uses the stored identity');
  assert.ok(mark, 'a mark beside the model name');
  assert.equal(mark.textContent, 'ragionamento: Acceso');
  assert.match(mark.title, /^Qwen3\.6 35B-A3B, ragionamento: Acceso$/);
  assert.deepEqual(JSON.parse(storage['earendel-level:a-1']), {model: 'Qwen3.6 35B-A3B', slot: 'Arc Heavy', quant: 'Q8_0', level: 'acceso'}, 'kept once known');
  box.id = 'message-cloud-id';
  context.document.getElementById = (id) => id === box.id ? box : byId(id);
  heading.textContent = 'Arc Heavy · Inkling 2 Mini Q8';
  context.window.__earendelThinkingAnswers();
  await flush();
  assert.equal(heading.textContent, 'GPT-6.2-Sol · ChatGPT', 'the applied cloud reply replaces the local heading');
  heading.textContent = 'Arc Heavy · Inkling 2 Mini Q8';
  context.window.__earendelThinkingAnswers();
  assert.equal(heading.textContent, 'GPT-6.2-Sol · ChatGPT');
  assert.equal(name.children.filter((c) => c.className === 'earendel-level').length, 0);
  // A later tool round for this assistant message used a local fallback.
  cloudIdentity = {slot: 'Arc Light', model: 'Gemma', quant: 'Q8_0', level: 'acceso'};
  now += 60000;
  context.window.__earendelThinkingAnswers();
  await flush();
  assert.equal(heading.textContent, 'Arc Light · Gemma Q8', 'the final answering model supersedes the earlier cloud round');
  const requests = () => sent.filter((r) => r.url.endsWith('turn=cloud-id')).length;
  const count = requests();
  context.window.__earendelThinkingAnswers();
  assert.equal(requests(), count, 'a redraw uses the cache without another request');
  cloudIdentity = null;
  now += 60000;
  context.window.__earendelThinkingAnswers();
  await flush();
  assert.equal(heading.textContent, 'Arc Light · Gemma Q8', 'engine eviction preserves the last observed identity');
  // The pending project already had text during the first three probes.
  box.id = 'message-pending';
  heading.textContent = 'Requested cloud model';
  content.textContent = 'This project is queued.';
  recorded = false;
  const start = sent.length;
  for (let i = 0; i < 3; i++) {
    now += 16000;
    context.window.__earendelThinkingAnswers();
    await flush();
  }
  assert.equal(heading.textContent, 'Requested cloud model');
  now += 61000;
  recorded = true;
  context.window.__earendelThinkingAnswers();
  await flush();
  assert.equal(heading.textContent, 'Arc Heavy · Qwen3.6 35B-A3B Q8', 'a long queue still finds the accepted actor');
  assert.equal(sent.slice(start).filter(r => r.url.endsWith('turn=pending')).length, 4);
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
