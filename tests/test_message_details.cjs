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

const usage = section('// The ⓘ under an answer');
function withUsage() {
  const window = {};
  vm.runInNewContext(usage, {window, document: {documentElement: null}, setTimeout, MutationObserver: undefined, setInterval() {}});
  return window.__earendelUsage;
}

// The <pre> Open WebUI 0.11.4 puts in the ⓘ tooltip (ResponseMessage.svelte: JSON without quotes or braces).
const SEEN = ['total_duration: 6103711166', 'load_duration: 0', 'prompt_eval_count: 1888', 'prompt_eval_duration: 2646031000',
  'eval_count: 64', 'eval_duration: 3400000000', 'approximate_total: "0h0m6s"'].join('\n');

test('the ⓘ says in words how long, how many tokens and how fast', () => {
  const words = withUsage().summary(SEEN);
  assert.equal(words, 'Risposta in 6,1 s\nToken: 1888 letti, 64 scritti\nVelocità: 18,8 token al secondo');
  assert.doesNotMatch(words, /_|duration|eval/);
  // The OpenAI form of the same usage (llama.cpp through Open WebUI).
  assert.equal(withUsage().summary('prompt_tokens: 120\ncompletion_tokens: 30\ntotal_tokens: 150\nprompt_tokens_details: {\n  cached_tokens: 0\n}'),
    'Token: 120 letti, 30 scritti');
  assert.equal(withUsage().summary('response_token/s: 21.37\neval_count: 10'), 'Token: 10 scritti\nVelocità: 21,4 token al secondo');
  assert.equal(withUsage().summary('hello: world'), null, 'not the usage: left alone');
});

test('the tooltip is rewritten once, in place', () => {
  const pre = {textContent: SEEN, attrs: {}, setAttribute(name, value) { this.attrs[name] = value; },
    getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }};
  const other = {textContent: 'console.log(1)', attrs: {}, setAttribute() { throw new Error('touched'); }, getAttribute() { return null; }};
  const root = {querySelectorAll: (selector) => (selector === '.tippy-content pre' ? [pre, other] : [])};
  const ui = withUsage();
  ui.rewrite(root);
  assert.equal(pre.textContent, 'Risposta in 6,1 s\nToken: 1888 letti, 64 scritti\nVelocità: 18,8 token al secondo');
  assert.equal(pre.attrs['data-earendel-usage'], 'true');
  ui.rewrite(root);
  assert.match(pre.textContent, /^Risposta in 6,1 s/, 'the summary is not read again as usage');
});
