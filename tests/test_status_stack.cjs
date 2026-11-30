// The status stack above the composer (design §3.3): drawn only while the host says this chat's
// turn is active, docked right before the composer in the page flow (never fixed), with the host's
// goal, requirement states and step; folded per chat; Advanced adds the detail line. It never
// guesses: with no answer, or "active": false, there is no stack.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Status stack above the composer');
assert.ok(start > 0);
const code = source.slice(start, source.indexOf('// Diff cards') > start ? source.indexOf('// Diff cards') : undefined);
assert.doesNotMatch(code, /position\s*:\s*fixed/, 'the stack is never a floating box');
assert.doesNotMatch(code, /innerHTML/, 'host text is never parsed as markup');

function node(tag) {
  return {tagName: String(tag).toUpperCase(), children: [], attributes: {}, className: '', textContent: '', id: '',
    parentElement: null, listeners: {}, title: '', type: '',
    setAttribute(k, v) { this.attributes[k] = String(v); },
    appendChild(c) { c.parentElement = this; this.children.push(c); return c; },
    insertBefore(c, before) { if (c.parentElement) c.remove(); c.parentElement = this; this.children.splice(this.children.indexOf(before), 0, c); },
    remove() { if (!this.parentElement) return; const l = this.parentElement.children; l.splice(l.indexOf(this), 1); this.parentElement = null; },
    replaceWith(n) { const p = this.parentElement; const l = p.children; n.parentElement = p; l[l.indexOf(this)] = n; this.parentElement = null; },
    addEventListener(name, f) { this.listeners[name] = f; },
    get isConnected() { return !!this.parentElement; },
    get nextElementSibling() { if (!this.parentElement) return null; const l = this.parentElement.children; return l[l.indexOf(this) + 1] || null; }};
}
// Open WebUI 0.11.4's SvelteKit router (runtime/client/client.js, its click listener): a same-site
// link whose target is empty or _self, without download or data-sveltekit-reload, is taken by the
// router (preventDefault, client-side navigation, then location.href for an unknown path), so the
// window never sees the click as a link activation. Live 2026-11-30 (de314b63): the job line opened nothing.
function routerTakes(a) {
  const target = a.target || '';
  if (target && target !== '_self') return false;
  return !a.download && !('data-sveltekit-reload' in (a.attributes || {}));
}
function text(n) { return [n.textContent, ...n.children.map(text)].join(' ').replace(/\s+/g, ' ').trim(); }
function find(n, pred) { if (pred(n)) return n; for (const c of n.children) { const f = find(c, pred); if (f) return f; } return null; }

const form = node('form');
const composer = form.appendChild(node('div'));
composer.id = 'message-input-container';
const storage = {token: 'tok'};
const requests = [];
let answer = null;
const timers = [];
const head = node('head');
const context = {
  location: {pathname: '/c/chat-1'},
  localStorage: {getItem: k => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); }},
  document: {readyState: 'loading', head, documentElement: node('html'), createElement: node,
    createElementNS: (_ns, tag) => node(tag), addEventListener() {},
    getElementById: id => (id === 'message-input-container' ? composer : find(head, n => n.id === id))},
  fetch: async (url, init) => { requests.push([url, init.headers.Authorization]); return answer === null ? {ok: false} : {ok: true, json: async () => answer}; },
  setInterval(f) { timers.push(f); },
  JSON, String, Object,
};
vm.runInNewContext(code, context);
const tick = async () => { timers[0](); for (let i = 0; i < 5; i++) await new Promise(setImmediate); };
const stack = () => form.children.find(c => c.id === 'earendel-stack');

const working = {active: true, goal: 'Sommo le spese del CSV.', step: 'Scrivere i test',
  detail: 'Progetto: eseguo build e test · Fase 0:12', checks: {passed: 2, failed: 1},
  requirements: [{n: 1, text: 'Il totale è 457,15', state: 'ok'}, {n: 2, text: 'Casa è la più alta', state: 'failed'},
    {n: 3, text: 'Funziona con un file vuoto', state: 'pending'}],
  connectors: [{text: 'Linear · get_issue · riuscito', state: 'ok'},
    {text: 'Linear · create_issue · in attesa della tua conferma', state: 'pending'}]};
(async () => {
  await tick();
  assert.deepEqual(requests[0], ['/earendel/sessions/chat-1/stack', 'Bearer tok']);
  assert.equal(stack(), undefined, 'no answer from the host: no stack');
  assert.ok(find(head, n => n.id === 'earendel-stack-style'), 'the scroll rule for long reasoning is installed');
  assert.match(find(head, n => n.id === 'earendel-stack-style').textContent, /button\[aria-expanded='true'\] \+ div\{max-height:[^}]*overflow-y:auto/);

  answer = {active: false};
  await tick();
  assert.equal(stack(), undefined, 'idle chat: no stack at all');

  answer = working;
  await tick();
  const box = stack();
  assert.ok(box, 'a working chat shows the stack');
  assert.equal(box.nextElementSibling, composer, 'docked right above the composer');
  const shown = text(box);
  for (const words of ['OBIETTIVO', 'Sommo le spese del CSV.', 'REQUISITI', 'Il totale è 457,15', 'ADESSO', 'Scrivere i test']) {
    assert.ok(shown.includes(words), words);
  }
  assert.ok(!shown.includes('Verifiche'), 'Simple mode: no detail line');
  const agents = find(box, n => n.className === 'agents');
  assert.ok(agents && agents.textContent === 'Agenti', 'the stack links the Agenti panel while a job runs');
  assert.equal(agents.href, '/earendel/open-agents', 'the window opens the native panel for this path');
  assert.equal(routerTakes(agents), false, 'the browser, not Open WebUI\'s router, follows the Agenti link');
  const items = [];
  (function walk(n) { if (n.tagName === 'LI') items.push(n); n.children.forEach(walk); })(box);
  assert.deepEqual(items.map(i => i.attributes['aria-label']),
    ['Il totale è 457,15, verificato', 'Casa è la più alta, non verificato', 'Funziona con un file vuoto, da verificare',
     'Linear · get_issue · riuscito', 'Linear · create_issue · in attesa della tua conferma']);
  assert.ok(shown.includes('SERVIZI COLLEGATI'), 'one line per connector call');

  storage['earendel-view-mode'] = 'advanced';
  await tick();
  assert.ok(text(stack()).includes('Verifiche: 2 riuscite, 1 fallite'), 'Advanced adds checks and detail');
  assert.ok(text(stack()).includes('Progetto: eseguo build e test'));

  const ridge = find(stack(), n => n.className === 'ridge');
  ridge.listeners.click({preventDefault() {}});
  assert.equal(storage['earendel-stack-folded:chat-1'], '1', 'the fold is saved per chat');
  await tick();
  assert.equal(text(stack()), 'ADESSO Scrivere i test', 'folded: one line');

  context.document.documentElement.getAttribute = key => key === 'data-earendel-panels' ? 'right' : null;
  answer = {...working, plan: [{}, {}, {}, {}], elapsed_ms: 120000};
  await tick();
  const compact = stack();
  assert.equal(compact.children.length, 1);
  assert.equal(compact.children[0].href, '/earendel/open-agents?chat=chat-1');
  assert.equal(routerTakes(compact.children[0]), false, 'a click on the job line reaches the window as a link activation');
  // Founder, 2026-11-30: the same words and clock as the answer's live line, «what · 2 min 0 s».
  assert.equal(text(compact), 'Scrivere i test · 2 min 0 s');
  assert.ok(!text(compact).includes('Sommo le spese'));
  answer = {...working, step: 'Installing express…', plan: [{}, {}], elapsed_ms: 125000};
  await tick();
  assert.equal(text(stack()), 'Installing express… · 2 min 5 s', 'the tool in flight is what the job line shows, on the turn\'s clock');
  answer = {active: true, plan: [], elapsed_ms: 3000};
  await tick();
  assert.equal(text(stack()), 'Sto pensando… · 3 s', 'no step yet: thinking, with the clock from the first seconds');
  delete context.document.documentElement.getAttribute;
  // A slow or failed answer (Open WebUI busy, a dropped request) keeps the last stack drawn; only a
  // run of failures, or the host's own {active: false}, takes it away.
  answer = null;
  for (let i = 0; i < 4; i++) {
    await tick();
    assert.ok(stack(), 'kept through failed answer ' + (i + 1));
  }
  answer = working;
  await tick();
  answer = null;
  const fetchBefore = context.fetch;
  context.fetch = async () => { throw new TypeError('Load failed'); };
  await tick();
  assert.ok(stack(), 'a network error keeps it too');
  context.fetch = fetchBefore;
  for (let i = 0; i < 5; i++) await tick();
  assert.equal(stack(), undefined, 'gone after five failures in a row');
  answer = working;
  await tick();
  assert.ok(stack(), 'back with the next good answer');
  // An answer that never comes is aborted after 4 s, so the next poll still goes out.
  const timeouts = [];
  context.AbortController = AbortController;
  context.setTimeout = (f, ms) => { timeouts.push([f, ms]); return timeouts.length; };
  context.clearTimeout = () => {};
  context.fetch = (url, init) => { requests.push([url, 'hung']); return new Promise((_, reject) => init.signal.addEventListener('abort', () => reject(new Error('aborted')))); };
  const before = requests.length;
  await tick();
  await tick();
  assert.equal(requests.length, before + 1, 'one poll in flight at a time');
  assert.equal(timeouts.at(-1)[1], 4000);
  timeouts.at(-1)[0]();
  for (let i = 0; i < 5; i++) await new Promise(setImmediate);
  await tick();
  assert.equal(requests.length, before + 2, 'the hung poll was aborted and the next one went out');
  assert.ok(stack(), 'a hung answer counts as one failure, not a removal');
  context.fetch = fetchBefore;
  delete context.AbortController;
  // Another chat whose answer fails never shows the previous chat's stack.
  context.location.pathname = '/c/chat-2';
  answer = null;
  await tick();
  assert.equal(stack(), undefined, 'another chat: the old stack is not kept');
  context.location.pathname = '/c/chat-1';
  answer = working;
  await tick();

  answer = {active: false};
  await tick();
  assert.equal(stack(), undefined, 'the stack goes away when the turn ends');

  context.location.pathname = '/';
  answer = working;
  await tick();
  assert.equal(stack(), undefined, 'no chat on screen: nothing asked, nothing drawn');
  console.log('PASS: the status stack follows the host, docks above the composer and folds per chat');
})().catch(error => { console.error(error); process.exitCode = 1; });
