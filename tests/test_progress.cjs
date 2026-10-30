// Progress lives inside Arc's answer since S4 (2026-10-28): the task module posts a status line
// for every turn and a project's steps as folded rows (tests/test_turn_status.py,
// tests/test_developer_live_view.py). The web loader must not draw a floating box over the chat.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
assert.equal(source.indexOf('earendel-progress'), -1);
// The host writes progress into the answer. The one exception is the first message of a new session,
// before Open WebUI has a chat the host can post to: loader.js then draws the routing line inside the
// answer's own box (tests/test_first_message_timer.cjs checks it never floats).
const first = source.indexOf('// First message of a new session');
const firstEnd = source.indexOf('// Status stack above the composer');
assert.ok(first > 0 && firstEnd > first);
assert.doesNotMatch(source.slice(0, first) + source.slice(firstEnd), /Tempo trascorso|Percorso: /);
const appended = [];
const intervals = [];
const element = () => ({style: {}, children: [], dataset: {}, classList: {contains: () => false},
  setAttribute() {}, appendChild(child) { this.children.push(child); }, addEventListener() {},
  insertBefore() {}, remove() {}});
vm.runInNewContext(source, {
  document: {readyState: 'complete', createElement: element, addEventListener() {},
    getElementById: () => null, querySelectorAll: () => [],
    body: {appendChild(node) { appended.push(node); }}},
  window: {fetch: () => new Promise(() => {})},
  location: {pathname: '/', href: 'http://127.0.0.1/', origin: 'http://127.0.0.1'},
  localStorage: {getItem: () => null, setItem() {}},
  setInterval(callback) { intervals.push(callback); },
  fetch: () => Promise.resolve({ok: true, json: async () => ({turns: [{label: 'Rispondo.', elapsed_ms: 9000}]})}),
  URL, Request: class {}, Headers: class {},
});
(async () => {
  for (const tick of intervals) tick();
  await new Promise(setImmediate);
  assert.equal(appended.length, 0, 'nothing is drawn over the chat while a turn runs');
  console.log('PASS: no floating progress box; progress is in the answer');
})().catch(error => { console.error(error); process.exitCode = 1; });
