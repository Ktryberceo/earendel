// Two loader.js sections: Arc's avatar beside its answers, and the composer's @ references. "@" and
// a few letters list the chat's project files (sent by the app); picking one writes "@path" into
// the message as text, never an attachment. While the list shows, its keys are its own and Open
// WebUI's "@" menu is hidden.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Avatars in the chat');
const refs = source.indexOf('// @ references in the composer');
assert.ok(start > 0 && refs > start, 'both sections exist, at the end of loader.js');
const avatars = source.slice(start, refs);
const references = source.slice(refs, source.indexOf('// Diff cards') > refs ? source.indexOf('// Diff cards') : undefined);

function element(tag) {
  return {tagName: tag.toUpperCase(), children: [], style: {}, attributes: {}, textContent: '', title: '', id: '',
    parentElement: null, listeners: {},
    setAttribute(k, v) { this.attributes[k] = String(v); },
    getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; },
    appendChild(c) { if (c.parentElement) c.parentElement.removeChild(c); c.parentElement = this; this.children.push(c); return c; },
    removeChild(c) { this.children.splice(this.children.indexOf(c), 1); c.parentElement = null; return c; },
    addEventListener(name, f) { this.listeners[name] = f; },
    get firstChild() { return this.children[0] || null; }};
}

function page(path = '/c/c1') {
  const listeners = {};
  const classes = new Set();
  const container = element('div');
  const head = element('head');
  const window = {location: {pathname: path}, addEventListener(name, f) { listeners['window:' + name] = f; }};
  const images = [];
  const document = {
    head, body: {classList: {add: (c) => classes.add(c), remove: (c) => classes.delete(c)}}, documentElement: element('html'),
    createElement: element,
    getElementById: (id) => (id === 'message-input-container' ? container : null),
    querySelectorAll: (q) => { document.asked.push(q); return images; },
    addEventListener(name, f, capture) { listeners[name] = f; listeners[name + ':capture'] = capture; },
    asked: [],
  };
  vm.runInNewContext(avatars + references, {window, document, setTimeout, Promise, Event: class { constructor(t) { this.type = t; } }});
  return {window, document, listeners, classes, container, images, head};
}

function textarea(value) {
  const input = element('textarea');
  input.value = value;
  input.selectionStart = value.length;
  input.closest = (q) => (q === '#chat-input' ? input : null);
  input.setRangeText = (text, from, to) => { input.value = input.value.slice(0, from) + text + input.value.slice(to); input.selectionStart = from + text.length; };
  input.dispatchEvent = (e) => { input.dispatched = e.type; };
  return input;
}

function key(input, name) {
  const event = {key: name, target: input, prevented: false, stopped: false,
    preventDefault() { this.prevented = true; }, stopImmediatePropagation() { this.stopped = true; }};
  return event;
}

const FILES = ['src/main.rs', 'README.md', 'docs/main-notes.md', 'tests/test_main.py', 'Cargo.toml'];

test('the query is what follows a lone @ up to the caret', () => {
  const {window} = page();
  const at = window.__earendelAt;
  assert.equal(at.query('Leggi @src/ma'), 'src/ma');
  assert.equal(at.query('@'), '');
  assert.equal(at.query('scrivi a mario@example'), null, 'an e-mail address is not a reference');
  assert.equal(at.query('vedi @main.rs e poi'), null, 'a reference already written is closed');
});

test('names that start with the query come first, then the rest that contains it', () => {
  const at = page().window.__earendelAt;
  assert.deepEqual(Array.from(at.matches(FILES, 'main')), ['src/main.rs', 'docs/main-notes.md', 'tests/test_main.py']);
  assert.deepEqual(Array.from(at.matches(FILES, 'MAIN')).length, 3, 'case does not matter');
  assert.equal(at.matches(Array.from({length: 40}, (_, i) => `f${i}.txt`), '').length, 8, 'at most eight');
  assert.equal(at.insertion('a b/c.txt'), '@`a b/c.txt` ', 'a path with spaces stays one reference');
  assert.equal(at.insertion('src/main.rs'), '@src/main.rs ');
});

test('@ lists the files, the arrows move, Invio writes the path as text', () => {
  const p = page();
  p.window.__earendelProjectFiles = {chat: 'c1', project: 'progetto-1', files: FILES};
  const input = textarea('Leggi @ma');
  assert.equal(p.listeners['keydown:capture'], true, 'keys are taken in the capture phase');
  p.listeners.input({target: input});
  const menu = p.container.children.find((c) => c.id === 'earendel-at-menu');
  assert.ok(menu, 'the list opens above the composer');
  assert.equal(menu.attributes.role, 'listbox');
  const options = menu.children.filter((c) => c.attributes.role === 'option');
  assert.deepEqual(options.map((o) => o.textContent), ['src/main.rs', 'docs/main-notes.md', 'tests/test_main.py']);
  assert.equal(options[0].attributes['aria-selected'], 'true');
  assert.match(menu.children[0].textContent, /^File del progetto progetto-1/);
  assert.ok(p.classes.has('earendel-at-open'), 'Open WebUI\'s own @ menu is hidden meanwhile');
  const down = key(input, 'ArrowDown');
  p.listeners.keydown(down);
  assert.ok(down.prevented && down.stopped, 'the editor never sees the arrow');
  const enter = key(input, 'Enter');
  p.listeners.keydown(enter);
  assert.ok(enter.prevented && enter.stopped, 'Invio does not send the message');
  assert.equal(input.value, 'Leggi @docs/main-notes.md ', 'the path is written, not attached');
  assert.equal(input.dispatched, 'input', 'Open WebUI learns the new text');
  assert.equal(p.container.children.length, 0, 'the list closes');
  assert.ok(!p.classes.has('earendel-at-open'));
});

test('Esc closes; no match says so; other keys go to the editor', () => {
  const p = page();
  p.window.__earendelProjectFiles = {chat: 'c1', project: 'progetto-1', files: FILES};
  const input = textarea('@zzz');
  p.listeners.input({target: input});
  const menu = p.container.children[0];
  assert.match(menu.children[1].textContent, /^Nessun file corrisponde a “zzz”/);
  const letter = key(input, 'a');
  p.listeners.keydown(letter);
  assert.ok(!letter.prevented, 'typing goes on');
  const enter = key(input, 'Enter');
  p.listeners.keydown(enter);
  assert.ok(!enter.prevented, 'with nothing to pick, Invio is the editor\'s');
  const escape = key(input, 'Escape');
  p.listeners.keydown(escape);
  assert.ok(escape.prevented);
  assert.equal(p.container.children.length, 0);
});

test('no list for another chat, a chat without a project, or a new session', () => {
  for (const [path, files] of [['/c/c1', {chat: 'c2', project: 'x', files: FILES}], ['/c/c1', {chat: 'c1', project: '', files: []}],
    ['/', {chat: 'c1', project: 'x', files: FILES}], ['/c/c1', null]]) {
    const p = page(path);
    p.window.__earendelProjectFiles = files;
    p.listeners.input({target: textarea('@ma')});
    assert.equal(p.container.children.length, 0, `${path} ${JSON.stringify(files)}`);
  }
});

test('a reference is text only: no upload, no request, no markup', () => {
  assert.doesNotMatch(references, /fetch\(|XMLHttpRequest|FormData|\/api\/v1\/files|innerHTML/);
  assert.doesNotMatch(avatars, /fetch\(|innerHTML/);
});

test('Arc\'s avatar replaces the answers\' model image once the app sends it', async () => {
  const p = page();
  const img = element('img');
  img.setAttribute('src', '/api/v1/models/model/profile/image?id=qwen3.5:9b');
  p.images.push(img);
  p.window.__earendelAvatars = {arc: 'javascript:alert(1)'};
  p.listeners['window:earendel-avatars']();
  assert.equal(img.getAttribute('src'), '/api/v1/models/model/profile/image?id=qwen3.5:9b', 'only a PNG data URL is used');
  p.window.__earendelAvatars = {arc: 'data:image/png;base64,iVBORw0KGgo=', person: 'data:image/png;base64,AAAA'};
  p.listeners['window:earendel-avatars']();
  assert.equal(img.getAttribute('src'), 'data:image/png;base64,iVBORw0KGgo=');
  assert.equal(img.getAttribute('alt'), 'Arc');
  assert.ok(p.document.asked.every((q) => q === 'img.assistant-message-profile-image'), 'only the answers\' image is touched');
});
