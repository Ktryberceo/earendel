// The page's DOM watchers while an answer streams (audit 2026-11-29: «whole-document scans on every
// DOM change»). Measured here on the sections that watched the page with their own observers (the
// model menu, the avatars, the "+" menu, the usage tooltip, the arriving steps): 1,000 changes, each
// delivered as Open WebUI's streaming does (one batch per task), with and without the shared watcher
// (window.__earendelDom, one per animation frame). Counted: observer callbacks, section runs and
// document-wide querySelectorAll calls. Behaviour stays: a tooltip, a menu item and a step added in
// a frame are handled in that frame, before the paint.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');

function section(from, to) {
  const start = source.indexOf(from);
  const end = to ? source.indexOf(to, start) : source.length;
  assert.ok(start >= 0 && end > start, 'section ' + from);
  return source.slice(start, end);
}
const HUB = section('// One watcher of the page', '// Puts Scarica next to a file');
const SECTIONS = [
  section('// The model selector, t3code-inspired', '// No model pulls through Ollama'),
  section('// Avatars in the chat', '// @ references in the composer'),
  section('// The composer\'s "+" menu', '// Dates in the chat\'s language'),
  section('// Steps arrive', '// Voice conversation microphone'),
  section('// The ⓘ under an answer'),
];

// A small DOM: elements with a tag, classes, children; selectors the sections use.
function el(tag, className, parent) {
  const node = {nodeType: 1, tagName: tag, className: className || '', children: [], parentElement: null, isConnected: true,
    attributes: {}, style: {}, textContent: '', childNodes: [],
    classList: {add(c) { node.className += ' ' + c; }, contains(c) { return node.className.split(/\s+/).includes(c); }},
    setAttribute(k, v) { this.attributes[k] = String(v); }, getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; },
    hasAttribute(k) { return k in this.attributes; },
    appendChild(child) { child.parentElement = this; this.children.push(child); this.childNodes.push(child); return child; },
    contains(other) { for (let n = other; n; n = n.parentElement) if (n === this) return true; return false; },
    closest(selector) { for (let n = this; n; n = n.parentElement) if (matches(n, selector)) return n; return null; },
    querySelectorAll(selector) { return all(this, selector); },
    querySelector(selector) { return all(this, selector)[0] || null; }};
  if (parent) parent.appendChild(node);
  return node;
}
function matches(n, selector) {
  if (n.nodeType !== 1) return false;
  const has = (c) => n.className.split(/\s+/).includes(c);
  if (selector === '.tippy-content pre') return n.tagName === 'PRE' && !!(n.parentElement && n.parentElement.closest('.tippy-content-box'));
  if (selector === '.tippy-content-box') return has('tippy-content');
  if (selector === '[class*="h-[1.6875rem]"]') return n.className.includes('h-[1.6875rem]');
  if (selector === 'img.assistant-message-profile-image') return n.tagName === 'IMG' && has('assistant-message-profile-image');
  return false;
}
function all(root, selector) {
  const found = [];
  const walk = (n) => n.children.forEach((c) => { if (matches(c, selector)) found.push(c); walk(c); });
  walk(root);
  return found;
}

function page({hub}) {
  const counts = {scans: 0, callbacks: 0};
  const observers = [];
  const frames = [];
  const timers = [];
  const html = el('HTML');
  const head = el('HEAD', '', html);
  const body = el('BODY', '', html);
  const answer = el('DIV', 'chat-assistant', body);
  el('IMG', 'assistant-message-profile-image', answer);
  const document = {documentElement: html, head, body, readyState: 'complete',
    querySelectorAll(selector) { counts.scans += 1; return all(html, selector); },
    getElementById: () => null,
    getElementsByClassName: (name) => all(html, '').concat(name === 'chat-assistant' ? [answer] : []),
    createElement: (tag) => el(tag.toUpperCase()), addEventListener() {}};
  class MutationObserver {
    constructor(callback) { this.callback = callback; observers.push(this); }
    observe() {}
  }
  let clock = 0;
  const context = {document, MutationObserver, console, Promise, JSON, Math, location: {pathname: '/c/x'},
    Date: {now: () => clock},
    localStorage: {getItem: () => null}, sessionStorage: {getItem: () => null},
    requestAnimationFrame(f) { frames.push(f); return frames.length; }, cancelAnimationFrame() {},
    setTimeout(f, ms) { timers.push({f, ms: ms || 0}); return timers.length; }, clearTimeout() {}, setInterval() { return 0; },
    fetch: () => new Promise(() => {})};
  context.window = context;
  context.window.addEventListener = () => {};
  context.window.__earendelAvatars = {arc: 'data:image/png;base64,AAAA'};
  if (hub) vm.runInNewContext(HUB, context);
  SECTIONS.forEach((code) => vm.runInNewContext(code, context));
  // Each observer callback, counted.
  observers.forEach((o) => { const f = o.callback; o.callback = (records) => { counts.callbacks += 1; return f(records); }; });
  counts.scans = 0;
  clock = 10000;  // past the steps' first 2 s
  return {
    counts, answer, html,
    // One task's batch of DOM changes, then its microtasks and zero-delay timers.
    async change(nodes) {
      const records = [{addedNodes: nodes}];
      observers.forEach((o) => o.callback(records));
      await Promise.resolve();
      await Promise.resolve();
      for (let t = timers.findIndex((x) => x.ms === 0); t >= 0; t = timers.findIndex((x) => x.ms === 0)) timers.splice(t, 1)[0].f();
    },
    frame() { const due = frames.splice(0); due.forEach((f) => f(0)); timers.splice(0); },
  };
}

async function stream(p, changes, perFrame) {
  for (let i = 0; i < changes; i++) {
    const text = {nodeType: 3, nodeValue: 'tok', parentElement: p.answer};
    await p.change([text]);
    if ((i + 1) % perFrame === 0) p.frame();
  }
}

test('1,000 changes while an answer streams: one watcher per frame, no document-wide scans but the avatars\'', async () => {
  const report = {};
  for (const perFrame of [1, 4]) {
    const before = page({hub: false});
    await stream(before, 1000, perFrame);
    const after = page({hub: true});
    await stream(after, 1000, perFrame);
    report[perFrame] = {before: {...before.counts}, after: {...after.counts}};
  }
  console.log('per 1,000 changes:', JSON.stringify(report));
  // Before: five observers, each called on every change; the usage tooltip, the "+" menu and the
  // avatars each scanned the whole document every time.
  assert.equal(report[1].before.callbacks, 5000);
  assert.equal(report[1].before.scans, 3000);
  // After: one observer; the sections run once per frame and only the avatars read the whole page
  // (Open WebUI can set an image's src back without adding a node).
  assert.equal(report[1].after.callbacks, 1000);
  assert.equal(report[1].after.scans, 1000);
  assert.equal(report[4].after.scans, 250, 'four changes in a frame: one pass');
  assert.equal(report[4].before.scans, 3000, 'without the watcher, every change scanned');
});

test('what a frame adds is handled in that frame, before the paint', async () => {
  const p = page({hub: true});
  // A usage tooltip (ResponseMessage.svelte's <pre> in a tippy box).
  const tip = el('DIV', 'tippy-content');
  const pre = el('PRE', '', tip);
  pre.textContent = 'total_duration: 6100000000\neval_count: 64\neval_duration: 3400000000';
  p.html.children[1].appendChild(tip);
  // A "+" menu item to hide, and a new step in the latest answer.
  const item = el('DIV', 'flex h-[1.6875rem] px-3');
  const label = {nodeType: 3, nodeValue: 'Capture', childNodes: [], parentElement: item};
  item.childNodes.push(label);
  p.html.children[1].appendChild(item);
  const step = el('DIV', '', p.answer);
  await p.change([tip, item, step]);
  assert.equal(pre.getAttribute('data-earendel-usage'), null, 'not before the frame');
  p.frame();
  assert.equal(pre.getAttribute('data-earendel-usage'), 'true', 'the tooltip is rewritten in the frame');
  assert.match(pre.textContent, /Risposta in 6,1 s/);
  assert.equal(item.style.display, 'none', 'the menu item is hidden in the frame');
  assert.ok(step.classList.contains('earendel-arrive'), 'the step arrives in the frame');
  // A label set later inside an existing item (a text node added): found through its item.
  const late = el('DIV', 'flex h-[1.6875rem]');
  p.html.children[1].appendChild(late);
  const text = {nodeType: 3, nodeValue: 'Attach Notes', childNodes: [], parentElement: late};
  late.childNodes.push(text);
  await p.change([text]);
  p.frame();
  assert.equal(late.style.display, 'none');
});
