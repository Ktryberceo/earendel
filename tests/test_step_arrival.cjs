// A job's steps arrive with a short fade and rise (founder, 2026-11-27: «comparsa fluida» as items
// arrive, like Claude Code). loader.js "Steps arrive": only blocks newly added to the latest answer,
// never at the page's load, never inline text, and nothing with Reduce Motion (the CSS's media query
// and the app's own reduce-motion rule cancel the animation). Fakes stand in for the DOM.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Steps arrive');
const end = source.indexOf('// Voice conversation microphone');
assert.ok(start > 0 && end > start, 'the section exists, before the voice sections');
const code = source.slice(start, end);

function el(tag, parent) {
  const node = {nodeType: 1, tagName: tag, parentElement: parent || null, children: [],
    classList: {set: new Set(), add(c) { this.set.add(c); }, contains(c) { return this.set.has(c); }},
    contains(other) { for (let n = other; n; n = n.parentElement) if (n === this) return true; return false; }};
  if (parent) parent.children.push(node);
  return node;
}

function page() {
  let clock = 1000;
  let observer = null;
  const head = {appended: [], appendChild(s) { this.appended.push(s); }};
  const body = el('BODY');
  const older = el('DIV', body);
  const latest = el('DIV', body);
  const document = {head, body, documentElement: {}, getElementById: (id) => head.appended.find((s) => s.id === id) || null,
    getElementsByClassName: (name) => (name === 'chat-assistant' ? [older, latest] : []), createElement: () => ({}),
    addEventListener() {}};
  class MutationObserver { constructor(fn) { observer = fn; } observe() {} }
  const context = {document, MutationObserver, Date: {now: () => clock}};
  vm.runInNewContext(code, context);
  return {head, older, latest, add(nodes) { observer(nodes.map((n) => ({addedNodes: [n]}))); }, later(ms) { clock += ms; }};
}

test('a new step block in the latest answer arrives with the animation', () => {
  const p = page();
  assert.ok(p.head.appended[0].textContent.includes('@keyframes earendel-arrive'));
  assert.ok(p.head.appended[0].textContent.includes('prefers-reduced-motion: reduce'));
  // A step without arguments or output (Open WebUI's open box, «rounded-2xl … p-2.5») shows no empty box.
  assert.ok(p.head.appended[0].textContent.includes('.rounded-2xl.p-2\\.5:empty{display:none}'), p.head.appended[0].textContent);
  p.later(3000);
  const step = el('DIV', p.latest);
  const words = el('SPAN', p.latest);
  const old = el('DETAILS', p.older);
  p.add([step, words, old]);
  assert.equal(step.classList.contains('earendel-arrive'), true, 'the new block');
  assert.equal(words.classList.contains('earendel-arrive'), false, 'inline text does not move');
  assert.equal(old.classList.contains('earendel-arrive'), false, 'an earlier answer stays still');
  const inner = el('P', step);
  p.add([inner]);
  assert.equal(inner.classList.contains('earendel-arrive'), false, 'inside an arriving block, once');
});

test('nothing moves while the page loads', () => {
  const p = page();
  const first = el('DIV', p.latest);
  p.add([first]);
  assert.equal(first.classList.contains('earendel-arrive'), false);
});
