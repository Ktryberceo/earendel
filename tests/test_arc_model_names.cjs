// loader.js: Arc's models are named by the model each uses now (founder, 2026-11-29: hovering «Arc
// Heavy» in the menu showed «Arc Heavy (qwen3.6:35b-coding)», the caller's name, while Inkling 2 Mini
// Q8_0 served Heavy). The engine's levels (GET /earendel/status → downloads) name the menu entries and
// the tooltips lose the caller's id.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf("// Arc's three models by the model each uses now");
assert.ok(start >= 0, 'the loader names Arc models by their model');
const section = source.slice(start, source.indexOf('\n})();', start) + 6);

const STATUS = { downloads: { models: [
  { name: 'qwen3.5:9b', label: 'Arc Light', role: 'light', title: 'Gemma 4 E4B', quant: 'Q8_0' },
  { name: 'qwen3.8:27b', label: 'Arc Medium', role: 'medium', title: 'Qwen3.8 27B', quant: 'Q8_0' },
  { name: 'qwen3.6:35b-coding', label: 'Arc Heavy', role: 'heavy', title: 'Inkling 2 Mini', quant: 'Q8_0' },
  { name: 'qwen3-embedding:4b', label: 'Documenti', role: 'embedding', title: 'Qwen3-embedding 4B', quant: '' },
] } };
const MODELS = { data: [
  { id: 'qwen3.5:9b', name: 'Arc Light' }, { id: 'qwen3.6:35b-coding', name: 'Arc Heavy' },
  { id: 'cloud/anthropic/claude-haiku-5-5', name: 'Claude Haiku 5.5' },
] };

class Response {
  constructor(body, init) { this.body = body; this.status = (init && init.status) || 200; this.ok = this.status < 300; }
  json() { return Promise.resolve(JSON.parse(this.body)); }
  clone() { return new Response(this.body, { status: this.status }); }
}

function load(status, env = {}) {
  const calls = [];
  const window = {
    fetch(input, options) {
      const url = typeof input === 'string' ? input : input.url;
      calls.push(url);
      if (url === '/earendel/status' && status === 'stalled') {
        return new Promise((_, reject) => options.signal?.addEventListener('abort', () => reject(new Error('silent'))));
      }
      if (url === '/earendel/status' && typeof status === 'function') return status();
      if (url === '/earendel/status') return Promise.resolve(status ? new Response(JSON.stringify(status)) : new Response('{}', { status: 503 }));
      if (url === '/api/models') return Promise.resolve(new Response(JSON.stringify(MODELS)));
      return Promise.resolve(new Response('{}'));
    },
  };
  Object.assign(window, env.window);
  vm.runInNewContext(section, { ...env, window, Response, URL, AbortSignal: {timeout: () => AbortSignal.timeout(1)}, location: { origin: 'http://localhost:47322' }, localStorage: { getItem: () => 't' } });
  return { window, calls };
}

// 2026-11-29: «Q8_0» made the names too long for the menu and the composer; these labels say «Q8»
// (the engine's full value stays in Settings and in the tooltips).
test('the menu names each Arc model by the model the engine serves for it', async () => {
  const { window } = load(STATUS);
  const body = await (await window.fetch('/api/models')).json();
  assert.deepEqual(body.data.map((m) => m.name), ['Arc Light · Gemma 4 E4B Q8', 'Arc Heavy · Inkling 2 Mini Q8', 'Claude Haiku 5.5']);
  assert.ok(body.data.every((m) => !/\n/.test(m.name)), 'the composer and the heading show one line');
  assert.ok(!JSON.stringify(body.data.map((m) => m.name)).includes('qwen'), 'never a caller name');
});

test("Open WebUI's tooltips lose the caller's id", async () => {
  const { window } = load(STATUS);
  await window.__earendelArcNames.load();
  const tip = window.__earendelArcNames.tooltip;
  assert.equal(tip('Arc Heavy · Inkling 2 Mini Q8_0 (qwen3.6:35b-coding)'), 'Arc Heavy · Inkling 2 Mini Q8_0');
  assert.equal(tip('Arc Heavy (qwen3.6:35b-coding)'), 'Arc Heavy');
  assert.equal(tip('qwen3.6:35b-coding'), 'Arc Heavy · Inkling 2 Mini Q8_0', 'the icon tooltip names the model');
  assert.equal(tip('Claude Haiku 5.5 (cloud/anthropic/claude-haiku-5-5)'), null, 'other tooltips are left alone');
  assert.equal(tip('Arc Heavy · Inkling 2 Mini Q8 (qwen3.6:35b-coding)'), 'Arc Heavy · Inkling 2 Mini Q8_0', 'the row tooltip keeps the full quantisation');
  assert.equal(tip('Arc Heavy · Inkling 2 Mini Q8'), 'Arc Heavy · Inkling 2 Mini Q8_0', 'the heading tooltip too');
  assert.equal(tip('Arc Heavy · Inkling 2 Mini Q8_0'), null, 'a tooltip already full is left alone');
});

test("the menu row's two lines: the level, then the model with its quantisation", async () => {
  const { window } = load(STATUS);
  await window.__earendelArcNames.load();
  assert.deepEqual(JSON.parse(JSON.stringify(window.__earendelArcNames.parts('qwen3.6:35b-coding'))), { level: 'Arc Heavy', model: 'Inkling 2 Mini · Q8' });
  assert.equal(window.__earendelArcNames.parts('cloud/anthropic/claude-haiku-5-5'), null);
});

test('without the engine the names stay as stored', async () => {
  const { window } = load(null);
  const body = await (await window.fetch('/api/models')).json();
  assert.deepEqual(body.data.map((m) => m.name), ['Arc Light', 'Arc Heavy', 'Claude Haiku 5.5']);
});

test('a stalled engine status leaves the local model menu usable', async () => {
  const { window } = load('stalled');
  const menu = await Promise.race([
    window.fetch('/api/models').then(response => response.json()),
    new Promise(resolve => setTimeout(() => resolve('status blocked the menu'), 150))
  ]);
  assert.deepEqual(menu, MODELS);
});

test("two model lists opened together both await the engine's active role", async () => {
  const { window, calls } = load(STATUS);
  const names = await Promise.all([window.fetch('/api/models'), window.fetch('/api/models')]);
  for (const response of names) assert.equal((await response.json()).data[1].name, 'Arc Heavy · Inkling 2 Mini Q8');
  assert.equal(calls.filter(url => url === '/earendel/status').length, 1);
});

test('an assigned Heavy updates the already mounted selector and its shared model list', async () => {
  let onMount, requests = [], mounted = false;
  const selector = { firstElementChild: { dispatchEvent(event) {
    assert.equal(event.type, 'mouseenter');
    requests.push(window.fetch('/api/models').then(r => r.json()));
  } } };
  const { window } = load(STATUS, {
    document: { querySelector: () => mounted ? selector : null },
    MouseEvent: class { constructor(type) { this.type = type; } },
    window: { __earendelDom: { on(callback) { onMount = callback; }, within() { return []; } } },
  });
  const first = await (await window.fetch('/api/models')).json();
  assert.equal(first.data[1].name, 'Arc Heavy · Inkling 2 Mini Q8');
  const assigned = STATUS.downloads.models.map(m => m.role === 'heavy' ? { ...m, title: 'Gemma 4 E4B' } : m);
  window.__earendelArcNames.update(assigned);
  mounted = true;
  onMount([]);
  const changed = await requests[0];
  assert.equal(changed.data[1].name, 'Arc Heavy · Gemma 4 E4B Q8');
  assert.equal(window.__earendelArcNames.parts(changed.data[1].id).model, 'Gemma 4 E4B · Q8');
  window.__earendelArcNames.update(STATUS.downloads.models);
  assert.equal((await requests[1]).data[1].name, first.data[1].name);
  assert.equal(requests.length, 2);
});

test('a late status request cannot overwrite a role the engine just applied', async () => {
  let complete;
  const { window } = load(() => new Promise(resolve => { complete = resolve; }));
  const old = window.fetch('/api/models');
  const assigned = STATUS.downloads.models.map(m => m.role === 'heavy' ? { ...m, title: 'Gemma 4 E4B' } : m);
  window.__earendelArcNames.update(assigned);
  complete(new Response(JSON.stringify(STATUS)));
  assert.equal((await (await old).json()).data[1].name, 'Arc Heavy · Gemma 4 E4B Q8');
});
