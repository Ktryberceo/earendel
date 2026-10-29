// The loaded model is named only by the app's status bar (S4 defect 3, 2026-10-29): nothing is
// drawn beside Open WebUI's model selector. An old pinned link still never selects a missing Heavy.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/heavy-discovery.js', 'utf8');
assert.doesNotMatch(source, /earendel-heavy|Installato|insertAdjacentElement|MutationObserver/);

let clickHandler = null;
let state = {state: 'absent', installed: false};
const context = {
  location: {origin: 'http://127.0.0.1:47321', href: 'http://127.0.0.1:47321/c/1'},
  document: {addEventListener(name, handler) { if (name === 'click') clickHandler = handler; },
    createElement() { throw new Error('heavy-discovery must not draw'); }},
  localStorage: {getItem: () => 't'},
  fetch: async () => ({ok: true, json: async () => state}),
  URL,
};
vm.runInNewContext(source, context);
assert.ok(clickHandler, 'the stale-link guard is installed');
const link = {href: 'http://127.0.0.1:47321/?model=qwen3.6:35b-coding'};
const click = async () => {
  let prevented = false;
  await clickHandler({target: {closest: () => link}, preventDefault() { prevented = true; }, stopImmediatePropagation() {}});
  return prevented;
};
(async () => {
  assert.equal(await click(), true);
  assert.equal(context.location.href, '/earendel/open-heavy', 'a missing Heavy opens the Heavy page');
  state = {state: 'installed', installed: true};
  context.location.href = 'http://127.0.0.1:47321/c/1';
  await click();
  assert.equal(context.location.href, link.href, 'an installed Heavy follows the link');
  console.log('PASS: no second mark beside the selector; a stale Heavy link is still guarded');
})().catch(error => { console.error(error); process.exitCode = 1; });
