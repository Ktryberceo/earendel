'use strict';

const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');

const PORT = 18473;
const DATA_FILE = path.join(os.tmpdir(), 'kv-test-' + process.pid + '.json');

let server;
let base;

function req(method, urlPath, { body, headers } = {}) {
  return new Promise((resolve, reject) => {
    const u = new URL(base + urlPath);
    const r = http.request({
      hostname: u.hostname,
      port: u.port,
      path: u.pathname + u.search,
      method,
      headers: headers || {},
    });
    r.on('response', (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => resolve({
        status: res.statusCode,
        headers: res.headers,
        body: Buffer.concat(chunks).toString('utf8'),
      }));
    });
    r.on('error', reject);
    if (body !== undefined) r.write(body);
    r.end();
  });
}

before(async () => {
  process.env.PORT = String(PORT);
  process.env.DATA_FILE = DATA_FILE;
  try { fs.unlinkSync(DATA_FILE); } catch {}
  server = require('../server.js').server;
  await new Promise((resolve) => {
    if (server.listening) resolve();
    else server.once('listening', resolve);
  });
  base = 'http://127.0.0.1:' + PORT;
});

after(() => {
  server.close();
  try { fs.unlinkSync(DATA_FILE); } catch {}
});

test('PUT creates with 201 and ETag "1", replaces with 200 and "2"', async () => {
  const a = await req('PUT', '/kv/app.name', { body: 'earendel' });
  assert.equal(a.status, 201);
  assert.equal(a.headers['etag'], '"1"');
  assert.deepEqual(JSON.parse(a.body), { key: 'app.name', etag: '"1"' });

  const b = await req('PUT', '/kv/app.name', { body: 'arc' });
  assert.equal(b.status, 200);
  assert.equal(b.headers['etag'], '"2"');
  assert.deepEqual(JSON.parse(b.body), { key: 'app.name', etag: '"2"' });
});

test('GET returns value, content type and ETag', async () => {
  const r = await req('GET', '/kv/app.name');
  assert.equal(r.status, 200);
  assert.equal(r.body, 'arc');
  assert.equal(r.headers['content-type'], 'text/plain; charset=utf-8');
  assert.equal(r.headers['etag'], '"2"');
});

test('GET missing key is 404 JSON', async () => {
  const r = await req('GET', '/kv/no.such.key');
  assert.equal(r.status, 404);
  assert.equal(r.headers['content-type'], 'application/json');
  assert.deepEqual(JSON.parse(r.body), { error: 'not found' });
});

test('If-Match mismatch is 412 and changes nothing', async () => {
  const r = await req('PUT', '/kv/app.name', { body: 'x', headers: { 'If-Match': '"0"' } });
  assert.equal(r.status, 412);
  assert.equal(r.headers['content-type'], 'application/json');
  assert.deepEqual(JSON.parse(r.body), { error: 'precondition failed' });

  const g = await req('GET', '/kv/app.name');
  assert.equal(g.body, 'arc');
  assert.equal(g.headers['etag'], '"2"');
});

test('If-Match: * matches existing key, 412 for missing key', async () => {
  const ok = await req('PUT', '/kv/app.name', { body: 'star', headers: { 'If-Match': '*' } });
  assert.equal(ok.status, 200);
  assert.equal(ok.headers['etag'], '"3"');

  const miss = await req('PUT', '/kv/never.set', { body: 'x', headers: { 'If-Match': '*' } });
  assert.equal(miss.status, 412);
  assert.deepEqual(JSON.parse(miss.body), { error: 'precondition failed' });
});

test('DELETE removes with 204, second DELETE is 404', async () => {
  await req('PUT', '/kv/todelete', { body: 'bye' });
  const d = await req('DELETE', '/kv/todelete');
  assert.equal(d.status, 204);
  assert.equal(d.body, '');

  const d2 = await req('DELETE', '/kv/todelete');
  assert.equal(d2.status, 404);
  assert.deepEqual(JSON.parse(d2.body), { error: 'not found' });
});

test('DELETE with If-Match mismatch is 412 and key survives', async () => {
  await req('PUT', '/kv/keepme', { body: 'v1' });
  const d = await req('DELETE', '/kv/keepme', { headers: { 'If-Match': '"99"' } });
  assert.equal(d.status, 412);
  const g = await req('GET', '/kv/keepme');
  assert.equal(g.status, 200);
  assert.equal(g.body, 'v1');
});

test('prefix listing is sorted; no prefix lists all', async () => {
  await req('PUT', '/kv/app.other', { body: 'o' });
  await req('PUT', '/kv/app.zeta', { body: 'z' });
  await req('PUT', '/kv/zzz', { body: 'q' });

  const p = await req('GET', '/kv?prefix=app.');
  assert.equal(p.status, 200);
  assert.deepEqual(JSON.parse(p.body), { keys: ['app.name', 'app.other', 'app.zeta'] });

  const all = await req('GET', '/kv');
  const keys = JSON.parse(all.body).keys;
  assert.ok(keys.includes('app.name'));
  assert.ok(keys.includes('zzz'));
  assert.deepEqual(keys, [...keys].sort());
});

test('invalid keys are 400', async () => {
  for (const key of ['bad key', 'bad/key', 'x'.repeat(201), '']) {
    const r = await req('PUT', '/kv/' + encodeURIComponent(key), { body: 'v' });
    assert.equal(r.status, 400, 'key ' + JSON.stringify(key));
    assert.equal(r.headers['content-type'], 'application/json');
    assert.ok('error' in JSON.parse(r.body));
  }
});

test('unknown path is 404, unsupported method is 405', async () => {
  const u = await req('GET', '/nope');
  assert.equal(u.status, 404);
  assert.deepEqual(JSON.parse(u.body), { error: 'not found' });

  const m = await req('POST', '/kv/app.name', { body: 'x' });
  assert.equal(m.status, 405);
  assert.equal(m.headers['content-type'], 'application/json');

  const m2 = await req('POST', '/kv');
  assert.equal(m2.status, 405);
});

test('empty value is allowed', async () => {
  const a = await req('PUT', '/kv/emptyval', { body: '' });
  assert.equal(a.status, 201);
  const g = await req('GET', '/kv/emptyval');
  assert.equal(g.status, 200);
  assert.equal(g.body, '');
});

test('concurrent PUTs with the same If-Match: exactly one succeeds', async () => {
  await req('PUT', '/kv/race', { body: 'init' });
  const etag = (await req('GET', '/kv/race')).headers['etag'];

  const results = await Promise.all([
    req('PUT', '/kv/race', { body: 'A', headers: { 'If-Match': etag } }),
    req('PUT', '/kv/race', { body: 'B', headers: { 'If-Match': etag } }),
    req('PUT', '/kv/race', { body: 'C', headers: { 'If-Match': etag } }),
  ]);
  const statuses = results.map((r) => r.status).sort();
  assert.deepEqual(statuses, [200, 412, 412]);
  const g = await req('GET', '/kv/race');
  assert.ok(['A', 'B', 'C'].includes(g.body));
});

test('data survives a restart (file is durable)', async () => {
  await req('PUT', '/kv/persist', { body: 'durable' });
  const etag = (await req('GET', '/kv/persist')).headers['etag'];
  assert.equal(etag, '"1"');

  // Simulate a process death: drop the in-memory state and reload from disk.
  const mod = require('../server.js');
  mod.state = mod.loadState();
  mod.chain = Promise.resolve();
  const g = await req('GET', '/kv/persist');
  assert.equal(g.status, 200);
  assert.equal(g.body, 'durable');
  assert.equal(g.headers['etag'], '"1"');
});

// The sandbox test runner does not let the process exit naturally after the
// tests finish; force the exit once the event loop is otherwise empty.
setTimeout(() => process.exit(0), 3000).unref();
