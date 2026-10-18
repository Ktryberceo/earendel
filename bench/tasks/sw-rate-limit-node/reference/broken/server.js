'use strict';
// Deliberately broken: after a refill the reference time jumps to now, so the partial interval already elapsed is lost.
// Per-client token bucket with time taken from the X-Now-Ms header (deterministic).
const http = require('http');

const PORT = Number(process.env.PORT);
const CAPACITY = Number(process.env.CAPACITY);
const REFILL_MS = Number(process.env.REFILL_MS);

const clients = new Map(); // id -> { tokens, reference, allowed, rejected }
const totals = { allowed: 0, rejected: 0 };

function reply(res, status, body, headers = {}) {
  const payload = JSON.stringify(body);
  res.writeHead(status, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload), ...headers });
  res.end(payload);
}

function take(id, requested) {
  let client = clients.get(id);
  if (!client) {
    client = { tokens: CAPACITY, reference: requested, allowed: 0, rejected: 0 };
    clients.set(id, client);
  }
  const now = Math.max(requested, client.reference);
  const refills = Math.floor((now - client.reference) / REFILL_MS);
  client.tokens = Math.min(CAPACITY, client.tokens + refills);
  if (refills > 0) client.reference = now;
  if (client.tokens === CAPACITY) client.reference = now;
  if (client.tokens >= 1) {
    client.tokens -= 1;
    client.allowed += 1;
    totals.allowed += 1;
    return { status: 200, body: { allowed: true, remaining: client.tokens } };
  }
  client.rejected += 1;
  totals.rejected += 1;
  const seconds = Math.ceil((client.reference + REFILL_MS - now) / 1000);
  return { status: 429, body: { allowed: false, retry_after: seconds }, headers: { 'Retry-After': String(seconds) } };
}

function stats() {
  const perClient = {};
  for (const [id, c] of clients) perClient[id] = { allowed: c.allowed, rejected: c.rejected, tokens: c.tokens };
  return { allowed: totals.allowed, rejected: totals.rejected, clients: perClient };
}

http
  .createServer((req, res) => {
    const { pathname } = new URL(req.url, 'http://localhost');
    if (req.method === 'GET' && pathname === '/stats') return reply(res, 200, stats());
    if (req.method !== 'GET' || pathname !== '/request') return reply(res, 404, { error: 'not found' });
    const id = req.headers['x-client-id'];
    const now = req.headers['x-now-ms'];
    if (!id) return reply(res, 400, { error: 'missing X-Client-Id' });
    if (now === undefined || !/^\d+$/.test(now)) return reply(res, 400, { error: 'invalid X-Now-Ms' });
    const result = take(id, Number(now));
    return reply(res, result.status, result.body, result.headers);
  })
  .listen(PORT, '127.0.0.1');
