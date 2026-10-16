// Render actual job observations; clocks alone must never imply completed work.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('(function () {\n  var node = null;');
assert.ok(start > 0);
const code = source.slice(start, source.indexOf('\n})();', start) + 6);
const requests = [];
const timers = [];
let rendered = null;
function element() {
  return {style: {}, children: [], attributes: {}, textContent: '',
    setAttribute(key, value) { this.attributes[key] = value; },
    appendChild(child) { this.children.push(child); },
    remove() { if (rendered === this) rendered = null; }};
}
vm.runInNewContext(code, {
  document: {createElement: element, body: {appendChild(node) { rendered = node; }}},
  setInterval(callback) { timers.push(callback); },
  fetch(url, options) {
    assert.equal(url, '/earendel/task-loop');
    assert.equal(options.credentials, 'same-origin');
    return new Promise((resolve, reject) => requests.push({resolve, reject}));
  },
});
const flush = () => new Promise(setImmediate);
const resolve = async (index, data) => {
  requests[index].resolve({json: async () => data});
  await flush();
};
const head = () => rendered.children[0].textContent;
const detail = () => rendered.children[1].textContent;
const turn = (progress, elapsed = 65000) => ({kind: 'developer', elapsed_ms: elapsed,
  notice: 'Progetto: correggo e verifico.', developer_progress: progress});
const base = {phase: 'generation', round: 2, round_limit: 12, output_bytes: 0,
  thinking_bytes: 0, checks_started: 0, checks_completed: 0, checks_passed: 0,
  checks_failed: 0, phase_elapsed_ms: 3000, last_event_age_ms: 3000,
  last_fragment_age_ms: null};
(async () => {
  timers[0]();
  await resolve(0, {turns: [turn(base)]});
  assert.match(head(), /genero le modifiche.*tentativo 2 di 12/);
  assert.doesNotMatch(head(), /correggo e verifico|verifiche totali concluse/);
  assert.match(detail(), /1:05.*Fase 0:03.*Attendo i primi dati/);
  assert.doesNotMatch(detail(), /%|Dati ricevuti/);
  assert.equal(rendered.children[0].attributes.role, 'status');
  assert.equal(rendered.children[1].attributes['aria-live'], 'off');

  timers[0]();
  await resolve(1, {turns: [turn({...base, phase_elapsed_ms: 45000,
    last_event_age_ms: 45000}, 107000)]});
  assert.match(detail(), /1:47.*Fase 0:45.*Attendo i primi dati/);
  assert.doesNotMatch(head(), /verifiche totali concluse/);

  timers[0]();
  await resolve(2, {turns: [turn({...base, output_bytes: 64, thinking_bytes: 192,
    last_fragment_age_ms: 21000, private_source: 'SECRET', thinking: 'SECRET'})]});
  assert.match(detail(), /Dati ricevuti 256 B.*21 s fa/);
  assert.doesNotMatch(head() + detail(), /SECRET|%|bloccato|completato/);

  timers[0]();
  await resolve(3, {turns: [turn({...base, phase: 'check', checks_started: 3,
    checks_completed: 2, checks_passed: 1, checks_failed: 1})]});
  assert.match(head(), /build e test.*concluse 2\/3 \(1 riuscite, 1 fallite\)/);
  assert.doesNotMatch(detail(), /Attendo i primi dati/);

  // Once an idle poll returns, an older active result/error must not revive/clear it.
  timers[0](); timers[0]();
  await resolve(5, {turns: []});
  assert.equal(rendered, null);
  await resolve(4, {turns: [turn(base)]});
  assert.equal(rendered, null);
  timers[0](); timers[0]();
  await resolve(7, {turns: [{label: 'Rispondo.', elapsed_ms: 9000}]});
  requests[6].reject(new Error('old failure'));
  await flush();
  assert.equal(head(), 'Rispondo.');
  assert.match(detail(), /0:09/);

  // Invalid metadata cannot invent counts, a successful check, or a phase.
  timers[0]();
  await resolve(8, {turns: [turn({...base, round: true, round_limit: 12,
    phase_elapsed_ms: Infinity, output_bytes: -1, thinking_bytes: 'SECRET',
    last_fragment_age_ms: '<img src=x>', checks_started: 1,
    checks_completed: 2, checks_passed: 2, checks_failed: 0})]});
  assert.doesNotMatch(head() + detail(), /tentativo|verifiche concluse|SECRET|img|Infinity|Dati ricevuti/);
  timers[0]();
  await resolve(9, {turns: [turn({...base, phase: '__proto__'})]});
  assert.equal(head(), 'Progetto: correggo e verifico.');
  timers[0]();
  timers[0]();
  await resolve(10, {turns: [turn({...base, round: 3})]});
  assert.match(head(), /tentativo 3 di 12/, 'slow polling must apply the latest available result');
  await resolve(11, {turns: [{...turn(base), outcome: 'annullata', phase: 'annullata', notice: 'Richiesta annullata.'}]});
  assert.equal(head(), 'Richiesta annullata.');
  assert.doesNotMatch(detail(), /Attendo|Dati ricevuti/);
  for (const outcome of ['fallita', 'scaduta', 'risposta']) {
    timers[0]();
    await resolve(requests.length - 1, {turns: [{...turn(base), outcome, phase: outcome,
      notice: outcome === 'risposta' ? '' : 'Esito terminale.'}]});
    if (outcome === 'risposta') assert.equal(rendered, null);
    else assert.equal(head(), 'Esito terminale.');
  }
  timers[0]();
  requests[requests.length - 1].reject(new Error('current failure'));
  await flush();
  assert.equal(rendered, null);
  console.log('PASS: truthful progress, silent wait, check outcomes, privacy, polling order, idle and error');
})().catch(error => { console.error(error); process.exitCode = 1; });
