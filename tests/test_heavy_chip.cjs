// The Heavy mark beside the model selector is a status dot, not a second selector (S4, 2026-10-28).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/heavy-discovery.js', 'utf8');

function node(tag) {
  const el = {tagName: tag.toUpperCase(), children: [], style: {}, attributes: {}, className: '', textContent: '',
    hidden: false, parent: null,
    get firstElementChild() { return this.children[0]; },
    get lastElementChild() { return this.children[this.children.length - 1]; },
    setAttribute(k, v) { this.attributes[k] = v; },
    appendChild(child) { child.parent = this; this.children.push(child); return child; },
    contains(other) { for (let n = other; n; n = n.parent) if (n === this) return true; return false; },
    closest(selector) { for (let n = this; n; n = n.parent) if (selector === '.self-end.flex' && n.isRow) return n; return null; },
    remove() { const list = this.parent.children; list.splice(list.indexOf(this), 1); this.parent = null; },
    insertAdjacentElement(_where, el2) { const list = this.parent.children; el2.parent = this.parent; list.splice(list.indexOf(this) + 1, 0, el2); },
    querySelector(selector) { return all(this).find(n => selector === '.earendel-heavy' && n.className === 'earendel-heavy') || null; },
  };
  Object.defineProperty(el, 'style', {value: {}, writable: true});
  return el;
}
function all(root) { return root.children.flatMap(c => [c, ...all(c)]); }
const row = node('div'); row.isRow = true;
const slot = row.appendChild(node('div'));
const selector = slot.appendChild(node('button'));
let state = {state: 'unknown'};
const context = {
  location: {origin: 'http://127.0.0.1:47321', href: 'http://127.0.0.1:47321/'},
  document: {createElement: node, addEventListener() {},
    querySelectorAll: () => [selector], documentElement: {}},
  localStorage: {getItem: () => 't'},
  fetch: async () => ({ok: true, json: async () => state}),
  MutationObserver: class { observe() {} }, window: {addEventListener() {}}, setInterval() {}, URL,
};
context.window = {addEventListener() {}};
vm.runInNewContext(source.replace("addEventListener('focus', refresh)", "addEventListener('focus', refresh); globalThis.refresh = refresh"), context);
const mark = () => row.children.find(c => c.className === 'earendel-heavy');
const check = async (value) => { state = value; await context.refresh(); await new Promise(setImmediate); return mark(); };
(async () => {
  assert.equal(await check({state: 'unknown'}), undefined, 'nothing until the state is known');
  let m = await check({state: 'ready'});
  assert.equal(m.tagName, 'SPAN');
  assert.match(m.firstElementChild.style.cssText, /background:#30d158/);
  assert.equal(m.lastElementChild.textContent, '');
  assert.equal(m.title, 'Arc Heavy · Pronto in memoria');
  assert.equal(row.children.indexOf(m), 1, 'right beside the selector slot');
  m = await check({state: 'installed'});
  assert.equal(m.tagName, 'SPAN');
  assert.match(m.firstElementChild.style.cssText, /background:#8e8e93/);
  assert.equal(m.lastElementChild.textContent, '');
  m = await check({state: 'downloading', percent: 41.6});
  assert.equal(m.tagName, 'SPAN');
  assert.equal(m.lastElementChild.textContent, 'Heavy · 42%');
  assert.equal(m.title, 'Arc Heavy · Download in corso · parte 42%');
  for (const [s, words] of [['absent', ''], ['interrupted', 'Heavy · Interrotto'], ['error', 'Heavy · Errore']]) {
    m = await check({state: s});
    assert.equal(m.tagName, 'A', s + ' links to the Heavy page');
    assert.equal(m.href, '/earendel/open-heavy');
    assert.equal(m.lastElementChild.textContent, words);
  }
  m = await check({state: 'ready'});
  assert.equal(m.tagName, 'SPAN', 'a ready model is not a link');
  assert.equal(row.children.filter(c => c.className === 'earendel-heavy').length, 1);
  console.log('PASS: Heavy is a status dot; words and the link only when there is something to do');
})().catch(error => { console.error(error); process.exitCode = 1; });
