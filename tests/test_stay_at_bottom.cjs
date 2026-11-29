// The chat stays at the bottom while Arc works unless the person scrolled up (prova guidata
// 2026-11-28, defect 12 a: it did not follow, and sometimes jumped back up). Open WebUI decides from
// every scroll event, so a scroll the page made itself (a block re-rendering, a smooth scroll in
// flight) switched following off. loader.js "Stays at the bottom" changes its mind only on the
// person's own input. Fakes stand in for the DOM.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Stays at the bottom');
const end = source.indexOf('// Steps arrive');
assert.ok(start > 0 && end > start, 'the section exists, before "Steps arrive"');
const code = source.slice(start, end);

function page() {
  const handlers = {};
  let observer = null;
  const list = {id: 'messages-container', scrollHeight: 1000, clientHeight: 500, scrollTop: 500,
    contains(node) { for (let n = node; n; n = n.parentElement) if (n === this) return true; return false; }};
  const message = {tagName: 'DIV', parentElement: list, closest: () => null};
  const toggle = {tagName: 'BUTTON', parentElement: message, closest: (q) => (q.includes('aria-expanded') ? toggle : null)};
  const input = {tagName: 'TEXTAREA', parentElement: null, closest: () => null};
  const document = {body: {}, getElementById: (id) => (id === 'messages-container' ? list : null),
    addEventListener(type, fn) { (handlers[type] = handlers[type] || []).push(fn); }};
  class MutationObserver { constructor(fn) { observer = fn; } observe() {} }
  const location = {pathname: '/c/one'};
  const context = {document, MutationObserver, location, requestAnimationFrame: (fn) => fn()};
  vm.runInNewContext(code, context);
  const fire = (type, event) => (handlers[type] || []).forEach((fn) => fn(event));
  return {
    list, message, toggle, input, location, fire,
    grow(by) { list.scrollHeight += by; observer([{addedNodes: []}]); },
    pageScroll(to) { list.scrollTop = to; fire('scroll', {target: list}); },
    atBottom() { return list.scrollHeight - list.scrollTop - list.clientHeight <= 1; },
  };
}

test('it follows what Arc adds, even after a scroll the page made itself', () => {
  const p = page();
  p.list.scrollHeight = 1300;
  p.pageScroll(600); // a re-render moved the view: 200 px from the bottom, no person involved
  p.grow(100);
  assert.ok(p.atBottom(), `scrollTop ${p.list.scrollTop} of ${p.list.scrollHeight}`);
});

test('scrolled up with the wheel, it stays where the person is; back at the bottom, it follows again', () => {
  const p = page();
  p.fire('wheel', {target: p.message, deltaY: -40});
  p.pageScroll(300);
  p.grow(200);
  assert.equal(p.list.scrollTop, 300, 'reading stays put');
  p.pageScroll(p.list.scrollHeight - p.list.clientHeight);
  p.grow(50);
  assert.ok(p.atBottom());
});

test('a scrollbar dragged up stops following; arrows typed in the message box do not', () => {
  const p = page();
  p.fire('keydown', {target: p.input, key: 'ArrowUp'});
  p.grow(100);
  assert.ok(p.atBottom(), 'arrow keys in the box move the cursor, not the chat');
  p.fire('pointerdown', {target: p.list});
  p.pageScroll(200);
  p.fire('pointerup', {target: p.list});
  p.grow(100);
  assert.equal(p.list.scrollTop, 200);
});

test('Page Up stops following; opening a step to read it does too', () => {
  const p = page();
  p.fire('keydown', {target: p.message, key: 'PageUp'});
  p.grow(100);
  assert.equal(p.list.scrollTop, 500);
  const q = page();
  q.fire('click', {target: q.toggle});
  q.grow(300);
  assert.equal(q.list.scrollTop, 500, 'the opened step stays in view');
});

test('the page opening a block for the transcript level is not the person reading up', () => {
  // loader.js "Transcript view" opens and closes blocks with their own header (a click the page makes).
  const p = page();
  p.fire('click', {target: p.toggle, isTrusted: false});
  p.grow(300);
  assert.ok(p.atBottom(), `scrollTop ${p.list.scrollTop} of ${p.list.scrollHeight}`);
});

test('a wheel upwards on a chat still too short to scroll keeps following', () => {
  const p = page();
  p.list.scrollHeight = 400; p.list.scrollTop = 0;
  p.fire('wheel', {target: p.message, deltaY: -40});
  p.grow(400);
  assert.ok(p.atBottom());
});

test('another chat starts at the bottom again', () => {
  const p = page();
  p.fire('wheel', {target: p.message, deltaY: -40});
  p.location.pathname = '/c/two';
  p.grow(100);
  assert.ok(p.atBottom());
});
