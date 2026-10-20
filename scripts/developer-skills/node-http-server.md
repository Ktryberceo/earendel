description: Node HTTP JSON server with node:http only: safe body reading with a size limit, status codes, JSON errors, atomic file persistence, PORT from env, node:test tests.

# Node HTTP server without dependencies

Plain CommonJS, no npm packages (no express). `node_test` runs every `*.test.js` file.
In `node_test` and `run_command` the sandbox forbids sockets: `listen()` fails with `EPERM`,
even on port 0, and a test that just awaits `listen` hangs until the timeout with no output.
So put the behaviour in a pure `route(store, method, pathname, body) -> { status, body }`
and test it directly; test body parsing with `Readable.from([...])`; keep one end-to-end test
on port 0 that skips itself on `EPERM` (it runs for real on a normal machine).

## Rules
- Bind `127.0.0.1`, port from `process.env.PORT`; on `server.on('error')` print the reason to
  stderr and exit 1 instead of hanging.
- Every response is JSON with `Content-Type` and `Content-Length`, errors too:
  `{ "error": "message" }`. 400 invalid JSON or empty body, 404 unknown path or key,
  405 wrong method, 413 body too large, 422 valid JSON of the wrong shape, 500 bug (log it,
  never send the stack). 201 when PUT/POST creates. Validate URL keys with a strict pattern.
- Atomic save: write a temp file in the SAME directory, then `fs.renameSync` over the target.
  A crash leaves the old or the new file, never half of one. Keep data files in `build/`.

## server.js (verified)
```js
'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

const MAX_BODY = 64 * 1024;
class HttpError extends Error { constructor(status, message) { super(message); this.status = status; } }

function readJson(stream, limit = MAX_BODY) {            // any readable stream
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    stream.on('data', (chunk) => {
      size += chunk.length;
      if (size > limit) { reject(new HttpError(413, 'body too large')); stream.destroy(); return; }
      chunks.push(chunk);
    });
    stream.on('end', () => {
      if (size === 0) return reject(new HttpError(400, 'empty body'));
      try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
      catch { reject(new HttpError(400, 'invalid JSON')); }
    });
    stream.on('error', reject);
  });
}
function writeJsonAtomic(file, value) {
  const tmp = path.join(path.dirname(file), `.${path.basename(file)}.${process.pid}.tmp`);
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2) + '\n');
  fs.renameSync(tmp, file);
}
function openStore(file) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  let items = {};
  try { items = JSON.parse(fs.readFileSync(file, 'utf8')); }
  catch (err) { if (err.code !== 'ENOENT') throw err; }    // missing file = empty store
  return {
    get: (key) => items[key],
    has: (key) => Object.hasOwn(items, key),
    set(key, value) { items = { ...items, [key]: value }; writeJsonAtomic(file, items); },
  };
}
function route(store, method, pathname, body) {           // pure: no socket needed
  const match = pathname.match(/^\/items\/([A-Za-z0-9_-]{1,64})$/);
  if (!match) throw new HttpError(404, 'not found');
  const key = match[1];
  if (method === 'GET') {
    if (!store.has(key)) throw new HttpError(404, 'no such item');
    return { status: 200, body: { key, value: store.get(key) } };
  }
  if (method !== 'PUT') throw new HttpError(405, 'method not allowed');
  if (body === null || typeof body !== 'object' || !('value' in body)) {
    throw new HttpError(422, 'expected {"value": ...}');
  }
  const created = !store.has(key);
  store.set(key, body.value);
  return { status: created ? 201 : 200, body: { key, value: body.value } };
}
function createServer(store) {
  return http.createServer(async (req, res) => {
    let status, body;
    try {
      const { pathname } = new URL(req.url, 'http://localhost');
      const input = req.method === 'PUT' || req.method === 'POST' ? await readJson(req) : undefined;
      ({ status, body } = route(store, req.method, pathname, input));
    } catch (err) {
      status = err instanceof HttpError ? err.status : 500;
      body = { error: status === 500 ? 'internal error' : err.message };
      if (status === 500) console.error(err);
    }
    if (res.headersSent) return;
    const text = JSON.stringify(body);
    res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8',
                            'Content-Length': Buffer.byteLength(text) });
    res.end(text);
  });
}
module.exports = { HttpError, readJson, writeJsonAtomic, openStore, route, createServer };
if (require.main === module) {
  const port = Number.parseInt(process.env.PORT ?? '8080', 10);
  const server = createServer(openStore(process.env.DATA_FILE ?? path.join(__dirname, 'build', 'data.json')));
  server.on('error', (err) => { console.error(`cannot listen: ${err.message}`); process.exit(1); });
  server.listen(port, '127.0.0.1', () => console.log(`listening on 127.0.0.1:${server.address().port}`));
}
```

## server.test.js (verified: 2 pass + 1 skip in the sandbox, 3 pass on a normal machine)
```js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { Readable } = require('node:stream');
const { openStore, route, readJson, createServer } = require('./server.js');

const fresh = (name) => {                                   // tests write only under build/
  const f = path.join(__dirname, 'build', 'test-data', name); fs.rmSync(f, { force: true }); return f;
};

test('route: create, update, persist, errors', () => {
  const file = fresh('a.json');
  const store = openStore(file);
  assert.deepEqual(route(store, 'PUT', '/items/a', { value: 1 }), { status: 201, body: { key: 'a', value: 1 } });
  assert.equal(route(store, 'PUT', '/items/a', { value: 2 }).status, 200);
  assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')), { a: 2 });
  assert.throws(() => route(store, 'GET', '/items/zz', undefined), { status: 404 });
  assert.throws(() => route(store, 'PUT', '/items/x', [1]), { status: 422 });
  assert.throws(() => route(store, 'POST', '/items/x', {}), { status: 405 });
});
test('readJson: invalid, empty and oversized bodies', async () => {
  await assert.rejects(readJson(Readable.from([Buffer.from('{nope')])), { status: 400 });
  await assert.rejects(readJson(Readable.from([])), { status: 400 });
  await assert.rejects(readJson(Readable.from([Buffer.alloc(20)]), 10), { status: 413 });
});
test('server over HTTP on port 0', async (t) => {
  const server = createServer(openStore(fresh('c.json')));
  const failed = await new Promise((resolve) => {
    server.once('error', resolve);
    server.listen(0, '127.0.0.1', () => resolve(null));    // port 0: the OS picks a free port
  });
  if (failed) return t.skip(`cannot listen here: ${failed.code}`);
  t.after(() => new Promise((resolve) => server.close(resolve)));   // always close
  const res = await fetch(`http://127.0.0.1:${server.address().port}/items/k`, { method: 'PUT', body: '{' });
  assert.deepEqual([res.status, await res.json()], [400, { error: 'invalid JSON' }]);
});
```
