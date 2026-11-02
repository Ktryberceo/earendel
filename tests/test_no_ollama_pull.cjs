// loader.js: the chat never offers to pull a model through Ollama (live final27o: typing «grok» in the
// model selector's search showed «Scarica "grok"» labelled «Ollama»). Open WebUI 0.11.4's selector
// shows that row when GET /ollama/api/version answers; Earendel's engine answers it, so the page
// sees no version and no pull request leaves it.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// No model pulls through Ollama.');
assert.ok(start >= 0, 'the loader has its no-pull section');
const section = source.slice(start, source.indexOf('\n})();', start) + 6);

function load() {
  const calls = [];
  const window = {
    fetch(input) { calls.push(typeof input === 'string' ? input : input.url); return Promise.resolve({ ok: true, status: 200 }); },
  };
  class Response { constructor(body, init) { this.body = body; this.status = init.status; this.ok = init.status < 300; } json() { return Promise.resolve(JSON.parse(this.body)); } }
  vm.runInNewContext(section, { window, Response, URL, location: { origin: 'http://localhost:47322' } });
  return { window, calls };
}

test('the selector sees no Ollama version, so it shows no pull row', async () => {
  const { window, calls } = load();
  for (const url of ['/ollama/api/version', 'http://localhost:47322/ollama/api/version', '/ollama/api/pull', '/ollama/api/pull?url_idx=0']) {
    const reply = await window.fetch(url, { method: url.includes('pull') ? 'POST' : 'GET' });
    assert.equal(reply.ok, false, url);
    assert.ok((await reply.json()).detail, url);
  }
  assert.deepEqual(calls, [], 'nothing reaches Open WebUI');
});

test('every other request passes through', async () => {
  const { window, calls } = load();
  await window.fetch('/ollama/api/tags');
  await window.fetch({ url: '/api/models' });
  await window.fetch('/api/chat/completions', { method: 'POST' });
  assert.deepEqual(calls, ['/ollama/api/tags', '/api/models', '/api/chat/completions']);
});
