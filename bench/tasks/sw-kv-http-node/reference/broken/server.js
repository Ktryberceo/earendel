'use strict';
// Deliberately broken: PUT checks If-Match, awaits an asynchronous file write and only then updates memory, so concurrent conditional PUTs all pass the check.
// Key-value HTTP service: PUT/GET/DELETE /kv/<key>, GET /kv?prefix=, ETag + If-Match, durable file.
const http = require('http');
const fs = require('fs');

const PORT = Number(process.env.PORT);
const DATA_FILE = process.env.DATA_FILE;
const KEY = /^[A-Za-z0-9._:-]{1,200}$/;

// { rev: last revision handed out, entries: { key: { value, rev } } }
let store = { rev: 0, entries: {} };
if (fs.existsSync(DATA_FILE)) {
  store = JSON.parse(fs.readFileSync(DATA_FILE, 'utf8'));
}

// Synchronous write + rename: the check, the change and the durable copy happen in one turn of the
// event loop, so concurrent requests cannot interleave and a crash leaves the old or the new file.
function save() {
  const temporary = `${DATA_FILE}.tmp`;
  const fd = fs.openSync(temporary, 'w');
  fs.writeSync(fd, JSON.stringify(store));
  fs.fsyncSync(fd);
  fs.closeSync(fd);
  fs.renameSync(temporary, DATA_FILE);
}

const etagOf = (entry) => `"${entry.rev}"`;

function send(res, status, body, headers = {}) {
  const payload = body === undefined ? '' : body;
  res.writeHead(status, { 'Content-Length': Buffer.byteLength(payload), ...headers });
  res.end(payload);
}

function json(res, status, object, headers = {}) {
  send(res, status, JSON.stringify(object), { 'Content-Type': 'application/json', ...headers });
}

const fail = (res, status, message) => json(res, status, { error: message });

function matches(header, entry) {
  if (header === undefined) return true;
  if (!entry) return false;
  const wanted = header.split(',').map((tag) => tag.trim());
  return wanted.includes('*') || wanted.includes(etagOf(entry));
}

function handle(req, res, body) {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname === '/kv') {
    if (req.method !== 'GET') return fail(res, 405, 'method not allowed');
    const prefix = url.searchParams.get('prefix') || '';
    const keys = Object.keys(store.entries).filter((k) => k.startsWith(prefix)).sort();
    return json(res, 200, { keys });
  }
  if (!url.pathname.startsWith('/kv/')) return fail(res, 404, 'not found');
  if (!['GET', 'PUT', 'DELETE'].includes(req.method)) return fail(res, 405, 'method not allowed');
  let key;
  try {
    key = decodeURIComponent(url.pathname.slice(4));
  } catch {
    return fail(res, 400, 'invalid key');
  }
  if (!KEY.test(key)) return fail(res, 400, 'invalid key');
  const entry = store.entries[key];

  if (req.method === 'GET') {
    if (!entry) return fail(res, 404, 'not found');
    return send(res, 200, entry.value, { 'Content-Type': 'text/plain; charset=utf-8', ETag: etagOf(entry) });
  }
  const ifMatch = req.headers['if-match'];
  if (req.method === 'DELETE') {
    if (!entry) return fail(res, ifMatch === undefined ? 404 : 412, ifMatch === undefined ? 'not found' : 'precondition failed');
    if (!matches(ifMatch, entry)) return fail(res, 412, 'precondition failed');
    delete store.entries[key];
    save();
    return send(res, 204);
  }
  if (!matches(ifMatch, entry)) return fail(res, 412, 'precondition failed');
  const updated = { value: body.toString('utf8'), rev: store.rev + 1 };
  const next = { rev: updated.rev, entries: { ...store.entries, [key]: updated } };
  fs.promises.writeFile(DATA_FILE, JSON.stringify(next)).then(() => {
    store.rev = Math.max(store.rev, updated.rev);
    store.entries[key] = updated;
    const etag = etagOf(updated);
    json(res, entry ? 200 : 201, { key, etag }, { ETag: etag });
  });
}

http
  .createServer((req, res) => {
    const chunks = [];
    req.on('data', (chunk) => chunks.push(chunk));
    req.on('end', () => {
      try {
        handle(req, res, Buffer.concat(chunks));
      } catch (error) {
        fail(res, 500, String(error && error.message));
      }
    });
  })
  .listen(PORT, '127.0.0.1');
