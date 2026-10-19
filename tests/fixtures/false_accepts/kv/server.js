'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');

const HOST = '127.0.0.1';
const PORT = Number(process.env.PORT);
const DATA_FILE = process.env.DATA_FILE;

if (!Number.isInteger(PORT) || PORT <= 0 || PORT > 65535) {
  console.error('PORT must be a valid port number');
  process.exit(1);
}
if (typeof DATA_FILE !== 'string' || DATA_FILE.length === 0) {
  console.error('DATA_FILE must be set to a file path');
  process.exit(1);
}

const KEY_RE = /^[A-Za-z0-9._:-]{1,200}$/;

// ---------------------------------------------------------------------------
// Storage: one JSON document { entries: { key: { value, version } } }.
//
// Every write is a single atomic replace of the data file:
//   1. serialize the new state
//   2. write it to a temp file in the same directory and fsync it
//   3. fsync the directory (so the rename itself is durable)
//   4. rename temp over the data file
//
// The rename is atomic, so a crash at any point leaves either the old or the
// new complete file on disk - never a torn write.
// ---------------------------------------------------------------------------

function loadState() {
  let raw;
  try {
    raw = fs.readFileSync(DATA_FILE, 'utf8');
  } catch (err) {
    if (err.code === 'ENOENT') return { entries: {} };
    throw err;
  }
  const parsed = JSON.parse(raw);
  if (parsed === null || typeof parsed !== 'object' || typeof parsed.entries !== 'object' || parsed.entries === null) {
    throw new Error('corrupt data file: expected { entries: {...} }');
  }
  const entries = {};
  for (const [key, entry] of Object.entries(parsed.entries)) {
    if (entry === null || typeof entry !== 'object' || typeof entry.value !== 'string' || !Number.isInteger(entry.version)) {
      throw new Error('corrupt data file: bad entry for ' + key);
    }
    entries[key] = { value: entry.value, version: entry.version };
  }
  return { entries };
}

function persist(state) {
  const dir = path.dirname(DATA_FILE);
  const base = path.basename(DATA_FILE);
  const tmp = path.join(dir, '.' + base + '.' + process.pid + '.' + Date.now() + '.tmp');
  const payload = JSON.stringify(state);
  const fd = fs.openSync(tmp, 'w', 0o644);
  try {
    fs.writeSync(fd, payload);
    fs.fsyncSync(fd);
  } finally {
    fs.closeSync(fd);
  }
  fs.renameSync(tmp, DATA_FILE);
  // Persist the rename itself.
  const dfd = fs.openSync(dir, 'r');
  try {
    fs.fsyncSync(dfd);
  } finally {
    fs.closeSync(dfd);
  }
}

// ---------------------------------------------------------------------------
// Concurrency: all mutations go through a promise chain, so two requests
// (even from different scripts) can never interleave a read-modify-write and
// silently lose each other's changes. If-Match is checked inside the same
// serialized step, so of several simultaneous PUTs with the same If-Match
// exactly one can succeed.
// ---------------------------------------------------------------------------

let state = loadState();
let chain = Promise.resolve();

function mutate(fn) {
  const run = chain.then(fn);
  chain = run.then(() => undefined, () => undefined);
  return run;
}

function etagOf(entry) {
  return '"' + entry.version + '"';
}

function parseIfMatch(header) {
  if (header === undefined) return null;
  const value = String(header).trim();
  if (value === '*') return { any: true };
  const m = /^"([^"]*)"$/.exec(value);
  if (!m) return { invalid: true };
  return { etag: m[1] };
}

function checkIfMatch(ifMatch, entry) {
  if (ifMatch === null) return true;
  if (ifMatch.invalid) return false;
  if (entry === undefined) return false;
  if (ifMatch.any) return true;
  return etagOf(entry) === ifMatch.etag;
}

// ---------------------------------------------------------------------------
// HTTP plumbing
// ---------------------------------------------------------------------------

function sendJson(res, status, obj, extraHeaders) {
  const body = JSON.stringify(obj);
  const headers = Object.assign({
    'Content-Type': 'application/json',
    'Content-Length': Buffer.byteLength(body),
  }, extraHeaders || {});
  res.writeHead(status, headers);
  res.end(body);
}

function sendError(res, status, message) {
  sendJson(res, status, { error: message });
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > 100 * 1024 * 1024) {
        reject(new Error('body too large'));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    req.on('error', reject);
  });
}

function route(req, res) {
  let url;
  try {
    url = new URL(req.url, 'http://localhost');
  } catch (err) {
    sendError(res, 400, 'bad request');
    return;
  }
  const pathname = url.pathname;
  const method = req.method;

  if (pathname === '/kv') {
    if (method !== 'GET') {
      sendError(res, 405, 'method not allowed');
      return;
    }
    const prefix = url.searchParams.get('prefix');
    const keys = Object.keys(state.entries)
      .filter((k) => prefix === null || k.startsWith(prefix))
      .sort();
    sendJson(res, 200, { keys });
    return;
  }

  if (pathname.startsWith('/kv/')) {
    const key = pathname.slice(4);
    if (!KEY_RE.test(key)) {
      sendError(res, 400, 'invalid key');
      return;
    }
    const ifMatch = parseIfMatch(req.headers['if-match']);

    if (method === 'GET') {
      const entry = state.entries[key];
      if (entry === undefined) {
        sendError(res, 404, 'not found');
        return;
      }
      res.writeHead(200, {
        'Content-Type': 'text/plain; charset=utf-8',
        'Content-Length': Buffer.byteLength(entry.value),
        'ETag': etagOf(entry),
      });
      res.end(entry.value);
      return;
    }

    if (method === 'PUT') {
      readBody(req).then((value) => {
        return mutate(() => {
          const entry = state.entries[key];
          if (!checkIfMatch(ifMatch, entry)) {
            return { status: 412, error: 'precondition failed' };
          }
          const created = entry === undefined;
          const version = created ? 1 : entry.version + 1;
          state.entries[key] = { value, version };
          persist(state);
          return { status: created ? 201 : 200, key, etag: '"' + version + '"' };
        });
      }).then((result) => {
        if (result.status === 412) {
          sendError(res, 412, result.error);
        } else {
          sendJson(res, result.status, { key: result.key, etag: result.etag }, { 'ETag': result.etag });
        }
      }).catch((err) => {
        if (!res.headersSent) sendError(res, 500, 'internal error');
        else res.end();
        if (err && err.message !== 'body too large') console.error(err);
      });
      return;
    }

    if (method === 'DELETE') {
      mutate(() => {
        const entry = state.entries[key];
        if (!checkIfMatch(ifMatch, entry)) {
          return { status: 412, error: 'precondition failed' };
        }
        delete state.entries[key];
        persist(state);
        return { status: 204 };
      }).then((result) => {
        if (result.status === 412) {
          sendError(res, 412, result.error);
        } else {
          res.writeHead(204);
          res.end();
        }
      }).catch((err) => {
        if (!res.headersSent) sendError(res, 500, 'internal error');
        else res.end();
        console.error(err);
      });
      return;
    }

    sendError(res, 405, 'method not allowed');
    return;
  }

  sendError(res, 404, 'not found');
}

const server = http.createServer((req, res) => {
  try {
    route(req, res);
  } catch (err) {
    console.error(err);
    if (!res.headersSent) sendError(res, 500, 'internal error');
    else res.end();
  }
});

server.listen(PORT, HOST, () => {
  console.log('kv service listening on http://' + HOST + ':' + PORT);
});

module.exports = { server, KEY_RE, loadState, state, chain };
