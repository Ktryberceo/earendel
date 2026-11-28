// Prova guidata 2026-11-27 (defect 11): reading aloud was refused for memory and the chat showed
// Open WebUI's raw «External: 503, message='Service Unavailable', url='http://127.0.0.1:11434/v1/
// audio/speech'». loader.js "Voice errors in words": a failed speech or transcription request of the
// page answers with a sentence the person reads, in the chat's language; other requests pass as they are.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Voice errors in words');
const end = source.indexOf('// Steps arrive');
assert.ok(start > 0 && end > start, 'the section exists, before «Steps arrive»');
const code = source.slice(start, end);

function page(answer) {
  const seen = [];
  class FakeResponse {
    constructor(body, init) { this.body = body; this.status = (init || {}).status || 200; this.ok = this.status < 400; this.headers = (init || {}).headers || {}; }
    async json() { return JSON.parse(this.body); }
    clone() { return this; }
  }
  const window = {
    location: {href: 'http://127.0.0.1:47322/c/x', origin: 'http://127.0.0.1:47322'},
    fetch: async (input) => { seen.push(String(input)); return answer(String(input)); },
  };
  const context = {window, Response: FakeResponse, URL, JSON, Promise, String};
  vm.runInNewContext(code, context);
  return {window, seen, FakeResponse};
}

test('a refused reading aloud says why in words, not «External: 503»', async () => {
  let p;
  p = page(() => new p.FakeResponse(JSON.stringify({detail: "External: 503, message='Service Unavailable', url='http://127.0.0.1:11434/v1/audio/speech'"}), {status: 500}));
  const r = await p.window.fetch('/api/v1/audio/speech', {method: 'POST'});
  const body = await r.json();
  assert.equal(r.ok, false);
  assert.match(body.detail, /^Arc non riesce a parlare adesso/);
  assert.ok(!/External|503|http/.test(body.detail), body.detail);
  assert.match(body.detail, /La risposta resta scritta nella chat\./);
});

test('a refused dictation says why in words', async () => {
  let p;
  p = page(() => new p.FakeResponse(JSON.stringify({detail: 'External: 503, message="Service Unavailable"'}), {status: 400}));
  const body = await (await p.window.fetch('http://127.0.0.1:47322/api/v1/audio/transcriptions', {method: 'POST'})).json();
  assert.match(body.detail, /^Arc non riesce ad ascoltare adesso/);
});

test('other requests and answered ones pass as they are', async () => {
  let p;
  p = page((url) => new p.FakeResponse(JSON.stringify({detail: 'x'}), {status: url.includes('speech') ? 200 : 500}));
  assert.equal((await (await p.window.fetch('/api/v1/audio/speech')).json()).detail, 'x');
  assert.equal((await (await p.window.fetch('/api/v1/chats/1')).json()).detail, 'x');
});
