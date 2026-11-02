// loader.js on the chat page: the lines under an answer in the chat's language (final27c, 2026-11-02):
// the date read «2 Nov at 13:28» in an Italian chat, and the ⓘ showed «total_duration: 6103711166».
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
function section(start, next) {
  const end = next ? source.indexOf(next) : -1;
  return source.slice(source.indexOf(start), end < 0 ? undefined : end);
}
const dates = section('// Dates in the chat', '// The ⓘ under an answer');

function withDates(locale, run, times = 1) {
  // The section patches Date.prototype: a context of its own, whose Date is not Node's.
  const context = vm.createContext({localStorage: {getItem: (key) => (key === 'locale' ? locale : null)}});
  for (let i = 0; i < times; i++) vm.runInContext(dates, context);
  return vm.runInContext(run, context);
}

test('a date without a locale of its own takes the one chosen in the chat', () => {
  // Open WebUI 0.11.4's formatMessageTimestamp: toLocaleString(undefined, …) followed macOS's en-IT.
  const shown = withDates('it-IT', `new Date(2026, 10, 2, 13, 28).toLocaleString(undefined, {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'})`);
  assert.match(shown, /2 nov/);
  assert.doesNotMatch(shown, /Nov|at/);
  const full = withDates('it-IT', `new Date(2026, 10, 2, 13, 28).toLocaleString(undefined, {weekday: 'long', month: 'long', day: 'numeric'})`);
  assert.match(full, /lunedì 2 novembre/);
  assert.match(withDates('it-IT', `new Date(2026, 10, 2).toLocaleDateString()`), /^0?2\/11\/2026$/);
});

test('an explicit locale, no choice, or a broken one change nothing', () => {
  assert.match(withDates('it-IT', `new Date(2026, 10, 2).toLocaleDateString('en-US', {month: 'short'})`), /^Nov$/);
  const plain = new Date(2026, 10, 2, 13, 28).toLocaleString(undefined, {month: 'short', day: 'numeric'});
  assert.equal(withDates(null, `new Date(2026, 10, 2, 13, 28).toLocaleString(undefined, {month: 'short', day: 'numeric'})`), plain);
  assert.equal(withDates('not a locale!', `new Date(2026, 10, 2, 13, 28).toLocaleString(undefined, {month: 'short', day: 'numeric'})`), plain);
  // loader.js may run twice (the page and the app): one wrapper only.
  assert.equal(withDates('it-IT', `Date.prototype.toLocaleString.__earendel && new Date(2026, 10, 2).toLocaleDateString()`, 2), new Intl.DateTimeFormat('it-IT').format(new Date(2026, 10, 2)));
});
