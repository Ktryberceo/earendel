// loader.js, native side panels: scan() over an answer as Open WebUI 0.11.4 draws it
// (ResponseMessage.svelte: #message-<id> > … > .chat-<role>; MarkdownTokens.svelte: a paragraph is
// <p dir="auto"> keyed by its position; the host's live line is «*line*», one <em>, live.rs render()).
// Live on de314b63 a project job still generating its first turn had no tool block: scan() returned
// before the italic status was compared with the stack, so the long italic line stayed in the chat
// under the compact job line. The fixture is the real line and stack of that run (shot d3-job-line-1).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const section = source.slice(source.indexOf('// Native right panels: Open WebUI'), source.indexOf('// End native right panels.'));

// A small element: enough of the DOM for the selectors scan() uses.
class El {
  constructor(tag, attrs = {}, children = []) {
    this.tagName = tag.toUpperCase();
    this.attrs = {...attrs};
    this.children = [];
    this.parentElement = null;
    this.text = '';
    this.classList = {
      contains: (c) => this.classes().includes(c),
      add: (c) => { if (!this.classes().includes(c)) this.attrs.class = [...this.classes(), c].join(' '); },
      remove: (c) => { this.attrs.class = this.classes().filter((x) => x !== c).join(' '); },
      toggle: (c, on) => (on ? this.classList.add(c) : this.classList.remove(c)),
    };
    children.forEach((c) => this.appendChild(c));
  }
  classes() { return String(this.attrs.class || '').split(/\s+/).filter(Boolean); }
  get id() { return this.attrs.id || ''; }
  get className() { return this.attrs.class || ''; }
  set className(v) { this.attrs.class = v; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return k in this.attrs; }
  appendChild(c) { c.parentElement = this; this.children.push(c); return c; }
  prepend(c) { c.parentElement = this; this.children.unshift(c); }
  before(c) { if (c.parentElement) c.remove(); const l = this.parentElement.children; l.splice(l.indexOf(this), 0, c); c.parentElement = this.parentElement; }
  remove() { const l = this.parentElement.children; l.splice(l.indexOf(this), 1); this.parentElement = null; }
  get textContent() { return this.text + this.children.map((c) => c.textContent).join(''); }
  set textContent(v) { this.text = v; this.children = []; }
  get nextElementSibling() { const l = this.parentElement ? this.parentElement.children : []; return l[l.indexOf(this) + 1] || null; }
  matches(sel) { return sel.split(',').some((one) => matchOne(this, one.trim())); }
  closest(sel) { for (let n = this; n; n = n.parentElement) if (n.matches(sel)) return n; return null; }
  querySelectorAll(sel) { const out = []; const walk = (n) => n.children.forEach((c) => { if (c.matches(sel)) out.push(c); walk(c); }); walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function simple(el, sel) {
  let m;
  if ((m = /^\[id\^='(.*)'\]$/.exec(sel))) return el.id.startsWith(m[1]);
  if ((m = /^\[id\$='(.*)'\]$/.exec(sel))) return el.id.endsWith(m[1]);
  if ((m = /^\.([\w-]+)$/.exec(sel))) return el.classList.contains(m[1]);
  if ((m = /^(\w+)(:only-child)?$/.exec(sel))) {
    return el.tagName === m[1].toUpperCase() && (!m[2] || (el.parentElement && el.parentElement.children.length === 1));
  }
  throw new Error('selector not in the fake DOM: ' + sel);
}
function matchOne(el, sel) {
  const parts = sel.split(/\s*>\s*/);
  if (parts.length === 2) return simple(el, parts[1]) && !!el.parentElement && simple(el.parentElement, parts[0]);
  return simple(el, sel);
}
function textEl(tag, text, attrs) { const e = new El(tag, attrs); e.text = text; return e; }

const LINE = 'Project: generating the changes · step 1 of 80 · Time elapsed 0:23 · Phase 0:21 · Data received 1,970 B · Last data from the model 0 s ago';
function answerWith(paragraphs) {
  const chat = new El('div', {class: 'chat-assistant w-full min-w-full'}, [new El('div', {}, paragraphs)]);
  const message = new El('div', {class: 'flex w-full message-m1', id: 'message-m1'}, [new El('div', {class: 'flex-auto w-0 pl-1 relative'}, [new El('div', {}, [chat])])]);
  const root = new El('div', {id: 'messages-container'}, [message]);
  return {root, chat};
}
function run(root, stack) {
  const window = {__earendelActiveStack: stack};
  const document = {getElementById: (id) => (id === 'earendel-stack' && stack ? {} : null), createElement: (t) => new El(t)};
  vm.runInNewContext(section, {window, document, Node: {DOCUMENT_POSITION_PRECEDING: 2}, Array});
  window.__earendelPanelTranscript.scan(root, 'chat-1');
}
const hidden = (p) => p.classList.contains('earendel-live-status');

test('a job with no tool block yet: the italic status leaves the chat', () => {
  const status = new El('p', {dir: 'auto'}, [textEl('em', LINE)]);
  const {root} = answerWith([status]);
  run(root, {chat: 'chat-1', data: {active: true, step: 'Project: generating the changes', detail: LINE, elapsed_ms: 24000}});
  assert.equal(hidden(status), true);
  const css = source.slice(source.indexOf('html[data-earendel-panels=right] #messages-container .chat-assistant :is('));
  assert.match(css.slice(0, 200), /\.earendel-live-status\)\{display:none!important\}/, 'the mark hides it');
});

test('the paragraph Open WebUI reuses for the delivery shows again', () => {
  const em = textEl('em', LINE);
  const status = new El('p', {dir: 'auto'}, [em]);
  const {root} = answerWith([status]);
  const stack = {chat: 'chat-1', data: {active: true, step: 'Project: generating the changes', detail: LINE}};
  run(root, stack);
  assert.equal(hidden(status), true);
  run(root, null);
  assert.equal(hidden(status), true, 'a missed poll keeps the same line hidden');
  em.text = 'The page keeps your tasks in the browser.';
  run(root, null);
  assert.equal(hidden(status), false, 'same <p>, the delivery\'s words: shown');
  em.text = 'Done: open index.html.';
  run(root, stack);
  assert.equal(hidden(status), false, 'an italic delivery line is not the status');
});

test('a reused paragraph that no longer holds a lone <em> shows again', () => {
  const stack = {chat: 'chat-1', data: {active: true, step: 'Project: generating the changes', detail: LINE}};
  // Open WebUI replaced the <em> with the delivery's plain words.
  const plain = new El('p', {dir: 'auto'}, [textEl('em', LINE)]);
  run(answerWith([plain]).root, stack);
  assert.equal(hidden(plain), true);
  plain.children = [];
  plain.text = 'Open index.html in your browser: the tasks stay after a reload.';
  run(answerWith([plain]).root, null);
  assert.equal(hidden(plain), false, 'plain text, no <em>: shown');
  // The same words in italics, now with more text after them in the same paragraph.
  const mixed = new El('p', {dir: 'auto'}, [textEl('em', LINE)]);
  run(answerWith([mixed]).root, stack);
  assert.equal(hidden(mixed), true);
  mixed.text = '';
  mixed.appendChild(textEl('span', ' and then the delivery.'));
  run(answerWith([mixed]).root, stack);
  assert.equal(hidden(mixed), false, 'an <em> with other text beside it: shown');
});

test('an answer with activity keeps its history link, which the window receives', () => {
  const tool = new El('div', {id: 'm1-tc'});
  const {root, chat} = answerWith([tool, new El('p', {dir: 'auto'}, [textEl('em', LINE)])]);
  run(root, null);
  const link = chat.querySelector('.earendel-history-link');
  assert.ok(link, 'the activity link is drawn');
  assert.equal(link.target, '_blank', 'Open WebUI\'s router leaves a link with a target to the browser');
});

// Founder, 2026-11-30 («a me interessa sempre il risultato in chat … dentro una sessione per cui l'utente se
// vuole la apre»): a finished job's answer is its result, then the host's one closed block «What Arc did ·
// …» (developer_runtime/answer.rs), a plain <details> Open WebUI draws as a Collapsible. The conversation
// shows the result and one line in the block's place; the line opens the job in the right-hand panel,
// which reads the hidden block (details()).
for (const title of ['What Arc did · 12 steps · 4 min 9 s', 'Cosa ha fatto Arc · 12 passi · 4 min 9 s']) {
  test(`the job's closed block becomes one line under the result (${title.split(' ')[0]})`, () => {
    const result = textEl('p', 'Done. I made example-org-qr.png (PNG, 396 × 396, 679 B).', {dir: 'auto'});
    const facts = textEl('ul', 'example-org-qr.png is unchanged since the last delivery');
    const holder = new El('div', {}, [textEl('button', title, {'aria-expanded': 'false'})]);
    const {root, chat} = answerWith([result, facts, holder]);
    run(root, null);
    assert.equal(holder.classList.contains('earendel-activity-block'), true, 'the block is activity: hidden in the chat, read by the panel');
    assert.equal(result.classList.contains('earendel-activity-block') || facts.classList.contains('earendel-activity-block'), false, 'the result and its facts stay');
    const link = chat.querySelector('.earendel-history-link');
    assert.ok(link, 'one line opens the job');
    assert.equal(link.textContent, title);
    assert.equal(link.nextElementSibling, holder, 'the line sits where the block is, under the result');
    assert.match(link.href, /^\/earendel\/open-agents\?chat=chat-1&message=message-m1$/);
    assert.equal(link.target, '_blank');
    run(root, null);
    assert.equal(chat.querySelectorAll('.earendel-history-link').length, 1, 'a second pass draws no second line');
    assert.equal(link.nextElementSibling, holder);
  });
}

test('a plain details block that is not the job line is left alone', () => {
  const holder = new El('div', {}, [textEl('button', 'Command run', {'aria-expanded': 'false'})]);
  const {root, chat} = answerWith([textEl('p', 'Hello.'), holder]);
  run(root, null);
  assert.equal(holder.classList.contains('earendel-activity-block'), false);
  assert.equal(chat.querySelector('.earendel-history-link'), null);
});
