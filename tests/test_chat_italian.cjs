// loader.js on the chat page: Italian for the strings Open WebUI 0.11.4 leaves in English, and the
// header's hairline once the messages scroll (live test on final5).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const italian = source.slice(source.indexOf('// Italian for the chat.'), source.indexOf('// Chat header (chat.css'));
const header = source.slice(source.indexOf('// Chat header (chat.css'), source.indexOf('// Status stack above the composer'));

function textNode(value) { return {nodeType: 3, nodeValue: value, firstChild: null, nextSibling: null}; }
function element(attributes = {}, children = []) {
  const node = {nodeType: 1, attrs: {...attributes}, children,
    getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; },
    setAttribute(name, value) { this.attrs[name] = value; }};
  Object.defineProperty(node, 'firstChild', {get() { return children[0] || null; }});
  children.forEach((child, i) => Object.defineProperty(child, 'nextSibling', {get: () => children[i + 1] || null, configurable: true}));
  return node;
}

function load(locale) {
  const window = {};
  const body = element();
  let observed = null;
  vm.runInNewContext(italian, {window, document: {readyState: 'complete', body, documentElement: {lang: ''}},
    localStorage: {getItem: () => locale}, MutationObserver: class { constructor(f) { observed = f; } observe() {} }});
  return window.__earendelItalian;
}

test('the + menu and the chat chrome read in Italian', () => {
  const it = load('it-IT');
  assert.equal(it.say('Attach Notes'), 'Allega note');
  assert.equal(it.say('  Tool Permissions '), '  Permessi degli strumenti ');
  assert.equal(it.say('Delete Piano.md'), 'Elimina Piano.md');
  assert.equal(it.say('Deleted 2 of 5 items'), 'Eliminati 2 elementi su 5');
  assert.equal(it.say('Attach Files'), null, 'strings Open WebUI already translates are left to it');
  assert.equal(it.say('Nuova chat'), 'Nuova sessione', 'the header says session, like the sidebar');
  // final27: VoiceOver read the model selector as «Selected model: Arc Heavy».
  assert.equal(it.say('Selected model: Arc Heavy'), 'Modello scelto: Arc Heavy');
  assert.equal(it.say('New chat'), 'Nuova sessione');
  // final27f-l: the attachment chip, the sources button, the search modal and the page landmarks
  // were English; «Select a conversation to preview» came out half translated through the
  // «Select {{name}}» pattern.
  assert.equal(it.say('Remove File'), 'Rimuovi il file');
  assert.equal(it.say('Toggle 1 source'), 'Mostra o nascondi 1 fonte');
  assert.equal(it.say('Toggle 3 sources'), 'Mostra o nascondi 3 fonti');
  assert.equal(it.say('search for folders'), 'cerca nelle cartelle');
  assert.equal(it.say('search for pinned chats'), 'cerca nelle sessioni fissate');
  assert.equal(it.say('search for shared chats'), 'cerca nelle sessioni condivise');
  assert.equal(it.say('search for archived chats'), 'cerca nelle sessioni archiviate');
  assert.equal(it.say('Select a conversation to preview'), 'Scegli una sessione da vedere in anteprima');
  assert.equal(it.say('Select Arc Heavy model'), 'Scegli il modello Arc Heavy');
  assert.equal(it.say('Skip to main content'), 'Vai al contenuto principale');
  assert.equal(it.say('Chat Conversation'), 'Conversazione');
  assert.equal(it.say('Nuova sessione'), null, 'no loop on the translated text');
  const label = textNode('Attach Notes');
  const button = element({'aria-label': 'Scroll to bottom', title: 'Ask for approval'}, [label]);
  it.translate(element({}, [button]));
  assert.equal(label.nodeValue, 'Allega note');
  assert.equal(button.attrs['aria-label'], 'Vai alla fine');
  assert.equal(button.attrs.title, 'Chiedi conferma');
  for (const key of it.keys) assert.notEqual(it.say(key.replace(/\{\{\w+\}\}/g, 'x')), null, key);
});

test('another language is left alone', () => {
  const label = textNode('Attach Notes');
  const body = element({}, [label]);
  vm.runInNewContext(italian, {window: {}, document: {readyState: 'complete', body, documentElement: {lang: 'en'}},
    localStorage: {getItem: () => 'en-US'}, MutationObserver: class { observe() {} }});
  assert.equal(label.nodeValue, 'Attach Notes');
});

test('the header gets its hairline once the messages scroll', () => {
  const classes = new Set();
  const nav = {classList: {toggle(name, on) { on ? classes.add(name) : classes.delete(name); }}};
  const list = {scrollTop: 0};
  const window = {};
  vm.runInNewContext(header, {window, setInterval() {},
    document: {addEventListener() {}, querySelector: (q) => (q === 'nav.sticky.top-0.z-30' ? nav : null), getElementById: (id) => (id === 'messages-container' ? list : null)}});
  window.__earendelHeader();
  assert.equal(classes.has('earendel-scrolled'), false);
  list.scrollTop = 40;
  window.__earendelHeader();
  assert.equal(classes.has('earendel-scrolled'), true);
});
