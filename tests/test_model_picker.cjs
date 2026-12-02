// The chat's model selector (packaging/loader.js, t3code proposal 2026-11-23): around Open WebUI 0.11.4's
// own menu, a rail of providers, ⌘1…⌘9 and the cloud's spend. The menu is built here as
// ModelSelector/Selector.svelte and ModelItem.svelte build it, wrapper included (LEARNINGS 2026-11-02):
// a fixed portal, the "z-40 … flex flex-col" box, the search row with #model-search-input, the listbox
// and its button[role=option][data-value] rows. Its search, arrows and Enter must stay its own.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');

const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// The model selector, t3code-inspired');
assert.ok(start > 0, 'the section exists');
const section = source.slice(start, source.indexOf('\n})();', start) + 6);
assert.doesNotMatch(section, /innerHTML/, 'text only, never markup');

// A small DOM: tags, classes, attributes, descendant selectors of two parts, closest, events.
function matches(el, part) {
  if (!el || el.nodeType !== 1) return false;
  const m = /^([a-z]+)?((?:\.[\w-]+)*)((?:\[[^\]]+\])*)$/.exec(part);
  if (!m) throw new Error('selector not supported: ' + part);
  if (m[1] && el.tagName !== m[1]) return false;
  for (const c of (m[2].match(/\.[\w-]+/g) || [])) if (!el.className.split(/\s+/).includes(c.slice(1))) return false;
  for (const a of (m[3].match(/\[[^\]]+\]/g) || [])) {
    const [k, v] = a.slice(1, -1).split('=');
    if (!(k in el.attributes)) return false;
    if (v !== undefined && el.attributes[k] !== v.replace(/"/g, '')) return false;
  }
  return true;
}
class El {
  constructor(tag, attrs = {}, children = []) {
    this.nodeType = 1; this.tagName = tag; this.attributes = {}; this.children = []; this.style = {}; this.parentNode = null;
    this.className = ''; this._text = ''; this.listeners = {};
    for (const [k, v] of Object.entries(attrs)) this.setAttribute(k, v);
    for (const c of children) this.appendChild(c);
  }
  setAttribute(k, v) { if (k === 'class') this.className = v; else this.attributes[k] = String(v); }
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
  hasAttribute(k) { return k in this.attributes; }
  get id() { return this.attributes.id; }
  set id(v) { this.attributes.id = v; }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  insertBefore(c, ref) { c.parentNode = this; const i = this.children.indexOf(ref); this.children.splice(i < 0 ? this.children.length : i, 0, c); return c; }
  removeAttribute(k) { delete this.attributes[k]; }
  remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter((x) => x !== this); this.parentNode = null; }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(''); }
  set textContent(v) { this._text = v; this.children = []; }
  all() { return this.children.flatMap((c) => [c, ...c.all()]); }
  querySelectorAll(selector) {
    const parts = selector.trim().split(/\s+/);
    return this.all().filter((el) => {
      if (!matches(el, parts[parts.length - 1])) return false;
      if (parts.length === 1) return true;
      for (let p = el.parentNode; p && p !== this.parentNode; p = p.parentNode) if (matches(p, parts[0])) return true;
      return false;
    });
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  closest(selector) { for (let p = this; p; p = p.parentNode) if (matches(p, selector)) return p; return null; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  dispatchEvent(e) { e.target = e.target || this; for (const fn of this.listeners[e.type] || []) fn(e); if (e.bubbles && this.parentNode) this.parentNode.dispatchEvent(e); return !e.defaultPrevented; }
  focus() { focused = this; }
}
class Input extends El {
  get value() { return this._value || ''; }
  set value(v) { this._value = v; }
}
let focused = null;

function selector(ids) {
  const input = new Input('input', { id: 'model-search-input', class: 'w-full bg-transparent' });
  const rows = ids.map((id) => new El('button', { role: 'option', 'data-value': id, class: 'focus-ring group/item flex h-8 w-full' }, [
    new El('div', { class: 'flex flex-1 flex-col gap-1.5 overflow-hidden' }, [
      new El('div', { class: 'flex items-center gap-2 overflow-hidden' }, [
        new El('div', { class: 'flex items-center min-w-fit' }, [new El('img', { class: 'flex size-4 items-center rounded-full' })]),
        new El('div', { class: 'flex min-w-0 items-center' }, [new El('div', { class: 'flex' }, [new El('div', { class: 'line-clamp-1' })])]),
      ]),
    ]),
  ]));
  const list = new El('div', { role: 'listbox', class: 'min-h-0 flex-1 overflow-y-auto' }, rows);
  const box = new El('div', { class: 'z-40 w-[20rem] max-w-[calc(100vw-1rem)] justify-start rounded-xl flex flex-col overflow-hidden' }, [
    new El('div', { class: 'my-0.5 flex ml-2 mr-0.5 h-[1.6875rem] shrink-0 items-center gap-2' }, [input]),
    new El('div', { class: 'group relative flex min-h-0 flex-1 flex-col' }, [list]),
  ]);
  const portal = new El('div', { style: 'position: fixed; z-index: 9999;' }, [box]);
  return { input, rows, list, box, portal };
}

const MODELS = ['qwen3.5:9b', 'qwen3.8:27b', 'qwen3.6:35b-coding', 'cloud/anthropic/claude-opus-5-5', 'cloud/chatgpt/gpt-6.1-terra'];

function load(extra = {}) {
  const body = new El('body');
  const head = new El('head');
  const ui = selector(MODELS);
  body.appendChild(ui.portal);
  const window = new El('window');
  const chosen = [];
  // Open WebUI's own handlers: the search filters (Fuse) and Enter picks the highlighted row, which
  // is the ranking's first row and, before the filter has run, still the old first row; a click on a
  // row picks that row.
  ui.input.addEventListener('input', () => { ui.searched = ui.input.value; });
  ui.input.addEventListener('keydown', (e) => { if (e.code === 'Enter') chosen.push(ui.rows[0].getAttribute('data-value')); });
  for (const row of ui.rows) {
    row.addEventListener('click', () => chosen.push(row.getAttribute('data-value')));
    row.click = function () { this.dispatchEvent(new Event('click', { bubbles: true })); };
  }
  const document = {
    documentElement: body, head, body,
    getElementById: (id) => body.all().find((e) => e.id === id) || head.all().find((e) => e.id === id) || null,
    createElement: (tag) => new El(tag),
    contains: (el) => body.all().includes(el),
  };
  document.body.contains = document.contains;
  const fetch = async (url) => {
    if (url === '/api/models') return { ok: true, json: async () => ({ data: [...MODELS.map((id) => ({ id })), { id: 'cloud/xai/hidden', info: { meta: { hidden: true } } }] }) };
    if (url === '/earendel/cloud') return { ok: true, json: async () => ({ enabled: true, daily_budget_usd: 5, today: { spent_usd: 1.2 } }) };
    return { ok: false };
  };
  class Event { constructor(type, init = {}) { this.type = type; Object.assign(this, init); this.defaultPrevented = false; } preventDefault() { this.defaultPrevented = true; } stopPropagation() {} }
  const context = {
    window, document, fetch, Event, KeyboardEvent: Event, setTimeout, Date, Math, Number, Object, Array,
    localStorage: { getItem: () => 'token' }, MutationObserver: class { observe() {} },
    ...extra,
  };
  vm.runInNewContext(section, context);
  return { ui, window, document, chosen, Event, picker: window.__earendelPicker };
}

const settle = () => new Promise((r) => setTimeout(r, 60));

test('the open menu gets a rail of its providers, square icons and the spend line', async () => {
  const { ui, picker, document } = load();
  picker.ensure();
  await settle();
  const rail = ui.box.querySelector('.earendel-rail');
  assert.ok(rail, 'a rail');
  const terms = rail.querySelectorAll('button').map((b) => b.getAttribute('data-term'));
  assert.deepEqual(terms, ['', 'Sul Mac', 'Anthropic', 'ChatGPT'], 'all, then one per provider in the selector, hidden models left out');
  assert.match(rail.querySelectorAll('img')[1].getAttribute('src') || rail.querySelectorAll('img')[1].src, /profile\/image\?id=cloud%2Fanthropic/);
  assert.match(ui.box.querySelector('.earendel-foot').textContent, /Cloud oggi1,20 \$ di 5,00 \$ · ☁ = i messaggi escono dal Mac/);
  assert.ok(document.getElementById('earendel-picker-style'), 'its style');
  picker.ensure();
  await settle();
  assert.equal(ui.box.querySelectorAll('.earendel-rail').length, 1, 'once per menu');
});

test('a provider in the rail searches the menu, so its own list and keys stay in charge', async () => {
  const { ui, picker } = load();
  picker.ensure();
  await settle();
  const anthropic = ui.box.querySelectorAll('.earendel-rail button')[2];
  ui.box.querySelector('.earendel-rail').dispatchEvent({ type: 'click', target: anthropic });
  assert.equal(ui.input.value, 'Anthropic');
  assert.equal(ui.searched, 'Anthropic', 'through an input event, as typing');
  assert.equal(focused, ui.input, 'the search keeps the focus, so arrows and Enter work');
  assert.equal(anthropic.getAttribute('aria-pressed'), 'true');
  assert.equal(ui.box.querySelectorAll('.earendel-rail button')[0].getAttribute('aria-pressed'), 'false');
  // Nothing of the menu was replaced or hidden.
  assert.ok(ui.box.querySelector('[role=listbox]') === ui.list && ui.rows.every((r) => r.parentNode === ui.list && r.style.display !== 'none'));
});

test('⌘1…⌘9 show beside the first nine and choose that model’s own row', async () => {
  const { ui, picker, window, chosen, Event } = load();
  picker.ensure();
  await settle();
  assert.deepEqual(ui.rows.map((r) => (r.querySelector('.earendel-jump') || { textContent: '' }).textContent), ['⌘1', '⌘2', '⌘3', '⌘4', '⌘5']);
  const key = new Event('keydown', { key: '4', metaKey: true });
  window.dispatchEvent(key);
  assert.ok(key.defaultPrevented, 'the app does not also get it');
  await settle();
  assert.deepEqual(chosen, ['cloud/anthropic/claude-opus-5-5'], 'searched by id, then that exact row is picked, whatever row is highlighted');
  assert.equal(ui.input.value, 'cloud/anthropic/claude-opus-5-5', 'through the menu’s own search');
  // The menu's own keys pass untouched; a digit without ⌘ is typing.
  for (const init of [{ key: 'ArrowDown' }, { key: 'Enter' }, { key: '4' }, { key: '9', metaKey: true }]) {
    const e = new Event('keydown', init);
    window.dispatchEvent(e);
    assert.equal(e.defaultPrevented, false, JSON.stringify(init) + ': ⌘9 has no model here, the rest are the menu’s');
  }
});

test('⌘digit whose row never appears picks nothing and leaves the search for the person', async () => {
  const { ui, picker, window, chosen, Event } = load();
  picker.ensure();
  await settle();
  ui.rows[3].remove();  // the filter left the row out, or the menu drew it elsewhere
  window.dispatchEvent(new Event('keydown', { key: '4', metaKey: true }));
  await new Promise((r) => setTimeout(r, 700));
  assert.deepEqual(chosen, [], 'no other row is pressed in its place');
  assert.equal(ui.input.value, 'cloud/anthropic/claude-opus-5-5');
});

test('with the menu closed, ⌘digits are left to the app', async () => {
  const { ui, picker, window, chosen, Event } = load();
  picker.ensure();
  await settle();
  ui.portal.remove();
  const key = new Event('keydown', { key: '1', metaKey: true });
  window.dispatchEvent(key);
  await settle();
  assert.equal(key.defaultPrevented, false);
  assert.deepEqual(chosen, []);
});

test('an unchanged selector row causes no further child-list mutation', async () => {
  const { ui, picker } = load();
  picker.ensure();
  await settle();
  const row = ui.rows[0];
  const hint = row.querySelector('.earendel-jump');
  const text = Object.getOwnPropertyDescriptor(El.prototype, 'textContent');
  let replacements = 0;
  Object.defineProperty(hint, 'textContent', {
    get() { return text.get.call(this); },
    set(value) { replacements++; text.set.call(this, value); },
  });
  // Svelte may reuse an existing row for a different model.
  row.setAttribute('data-value', MODELS[2]);
  picker.ensure();
  assert.equal(hint.textContent, '⌘3');
  assert.equal(replacements, 1);
  // Replacing even identical text creates a fresh text child and wakes the observer.
  picker.ensure();
  assert.equal(replacements, 1, 'the observer must reach a stable DOM');
});

// Audit 2026-11-29: a menu box Open WebUI no longer marks «z-40» still gets the rail, and the
// console names the control once instead of failing in silence.
test('a menu box without its class name still gets the rail, said once in the console', async () => {
  const warnings = [];
  const { ui, picker } = load({ console: { warn: (...a) => warnings.push(a.join(' ')), error() {}, log() {} } });
  ui.box.className = ui.box.className.replace('z-40 ', '');
  picker.ensure();
  await settle();
  picker.ensure();
  assert.ok(ui.box.querySelector('.earendel-rail'), 'the rail is in the box around the search field');
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /Model menu rail.*div\.z-40/);
});

// 2026-11-29 (commit 9e04fcd6 named each Arc row «Arc Heavy · Inkling 2 Mini Q8_0»): the text was cut,
// its end wrapped onto a clipped second line and the ⌘ badge wrapped («⌘» above «3»). An Arc row
// shows the level, then the model on a smaller, dimmer line; the badge keeps one line.
test('an Arc row reads on two lines and its ⌘ badge stays on one', async () => {
  const { ui, picker, window, document } = load();
  const PARTS = { 'qwen3.6:35b-coding': { level: 'Arc Heavy', model: 'Inkling 2 Mini · Q8' } };
  window.__earendelArcNames = { parts: (id) => PARTS[id] || null };
  picker.ensure();
  await settle();
  const row = ui.rows[2];
  const lines = row.querySelector('.earendel-arc-name');
  assert.ok(lines, 'the Arc row has its two lines');
  assert.deepEqual(lines.children.map((c) => c.textContent), ['Arc Heavy', 'Inkling 2 Mini · Q8']);
  assert.ok(row.hasAttribute('data-earendel-arc'), "the menu's own one-line name is hidden by the style");
  const name = row.querySelector('.line-clamp-1');
  assert.equal(lines.parentNode, name.parentNode, 'inside the same tooltip target as the name');
  assert.ok(lines.parentNode.children.indexOf(lines) < lines.parentNode.children.indexOf(row.querySelector('.earendel-jump')), 'before the badge');
  assert.equal(ui.rows[3].querySelector('.earendel-arc-name'), null, 'other rows keep their one line');
  const css = document.getElementById('earendel-picker-style').textContent;
  assert.match(css, /\.earendel-jump\{[^}]*white-space:nowrap/, 'the badge never wraps');
  assert.match(css, /\.earendel-jump\{[^}]*flex:none/, 'and keeps its size');
  assert.match(css, /\.earendel-jump\{[^}]*align-self:center/, 'not stretched to the two lines');
  assert.match(css, /\[data-earendel-arc\] \.min-w-0 \.line-clamp-1\{display:none\}/, 'only the name, not the size beside it');
  assert.match(css, /\.earendel-arc-name>span\{[^}]*white-space:nowrap[^}]*text-overflow:ellipsis/, 'each line on one line, an ellipsis only when too long');
  assert.match(css, /\.earendel-arc-name>span\+span\{[^}]*font-size:11px[^}]*opacity:/, 'the model line smaller and dimmer, in both themes');
  // Stable: a second pass changes nothing; a row given another model loses the two lines.
  picker.ensure();
  assert.equal(row.querySelectorAll('.earendel-arc-name').length, 1);
  row.setAttribute('data-value', MODELS[3]);
  picker.ensure();
  assert.equal(row.querySelector('.earendel-arc-name'), null);
  assert.equal(row.hasAttribute('data-earendel-arc'), false);
});

test('choosing a local model asks for its download without a message, by mouse, Enter and shortcut', async () => {
  const { ui, picker, window, chosen, Event } = load();
  const picks = [];
  window.webkit = { messageHandlers: { earendelModelChoice: { postMessage: (body) => picks.push(body.model) } } };
  window.__earendelArcNames = { parts: id => id === MODELS[1] ? { level: 'Arc Medium', model: 'Qwen3.8 27B' } : null };
  picker.ensure();
  await settle();
  assert.deepEqual(picks, [], 'opening the menu starts no transfer');
  ui.rows[1].click();
  ui.rows[0].setAttribute('data-arrow-selected', 'true');
  ui.input.dispatchEvent(new Event('keydown', { code: 'Enter', bubbles: true }));
  window.dispatchEvent(new Event('keydown', { key: '2', metaKey: true }));
  await settle();
  ui.rows[3].click();
  assert.deepEqual(chosen, [MODELS[1], MODELS[0], MODELS[1], MODELS[3]]);
  assert.deepEqual(picks, [MODELS[1], MODELS[0], MODELS[1]]);
  picker.downloads({ [MODELS[1]]: 'downloading 12%' });
  assert.match(ui.rows[1].textContent, /downloading 12%/);
  picker.downloads({});
  assert.doesNotMatch(ui.rows[1].textContent, /downloading/);
});

test('download progress also appears while the engine model titles are unavailable', async () => {
  const { ui, picker } = load();
  const nativeName = ui.rows[1].querySelector('.line-clamp-1');
  nativeName.textContent = 'Arc Medium';
  picker.ensure();
  await settle();
  picker.downloads({ [MODELS[1]]: 'downloading 12%' });
  assert.match(ui.rows[1].textContent, /downloading 12%/);
  picker.downloads({});
  assert.equal(ui.rows[1].querySelector('.earendel-arc-name'), null);
  assert.equal(nativeName.textContent, 'Arc Medium');
});

test('removing a model from a comparison does not request its download', async () => {
  const { ui, picker, window } = load();
  const picks = [];
  window.webkit = { messageHandlers: { earendelModelChoice: { postMessage: (body) => picks.push(body.model) } } };
  const row = ui.rows[1];
  row.setAttribute('aria-selected', 'true');
  row.addEventListener('click', () => Promise.resolve().then(() => row.setAttribute('aria-selected', 'false')));
  picker.ensure();
  row.click();
  await settle();
  assert.deepEqual(picks, []);
});

test('the web picker discloses a one-job scope before accepting a trusted cloud model choice', () => {
  const {ui,picker,window}=load();
  const informed=[];
  window.__earendelWebCloudSelected=id=>informed.push(id);
  picker.ensure();
  assert.match(ui.box.querySelector('.earendel-project-scope')?.textContent || '', /richiesta e i file/);
  ui.box.dispatchEvent({type:'click',target:ui.rows[4],isTrusted:true});
  assert.deepEqual(informed,[MODELS[4]]);
  ui.box.dispatchEvent({type:'click',target:ui.rows[3],isTrusted:false});
  assert.deepEqual(informed,[MODELS[4]]);
});
