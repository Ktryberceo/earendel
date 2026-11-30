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
  assert.equal(it.say('Deleted 1 of 5 items'), 'Eliminato 1 elemento su 5');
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

// Audit 2026-11-29: the translator rewrote every text node of the page that matched a key, so with
// the chat in Italian «Delete the build folder» typed in the composer became «Elimina the build folder»
// under the caret (and that is what was sent), and the same line in an answer was shown translated.
// A page as Open WebUI 0.11.4 draws it (MessageInput/RichTextInput, UserMessage, ResponseMessage,
// ContentRenderer, Sidebar/ChatItem), with just enough of a selector engine for closest and matches.
function tag(name, attributes = {}, children = []) {
  const node = element(attributes, children);
  node.tagName = name.toUpperCase();
  node.parentElement = null;
  const compound = (el, part) => {
    const bits = part.match(/^[a-z]+|#[\w-]+|\.[\w-]+|\[[^\]]+\]|:not\(\[[^\]]+\]\)/g) || [];
    if (bits.join('') !== part) throw new Error('selector not understood: ' + part);
    const attribute = (bit) => {
      const [, key, how, value] = bit.match(/^\[([\w-]+)(?:(\^?=)"([^"]*)")?\]$/);
      const has = el.getAttribute(key);
      if (has === null) return false;
      return how === undefined ? true : how === '=' ? has === value : has.startsWith(value);
    };
    return bits.every((bit) => {
      if (bit[0] === '#') return el.getAttribute('id') === bit.slice(1);
      if (bit[0] === '.') return (el.getAttribute('class') || '').split(/\s+/).includes(bit.slice(1));
      if (bit[0] === '[') return attribute(bit);
      if (bit[0] === ':') return !attribute(bit.slice(5, -1));
      return el.tagName === bit.toUpperCase();
    });
  };
  node.matches = function (selector) {
    return selector.split(',').some((one) => {
      const parts = one.trim().split(/\s+/);
      if (!compound(this, parts.pop())) return false;
      let up = this.parentElement;
      while (parts.length && up) { if (compound(up, parts[parts.length - 1])) parts.pop(); up = up.parentElement; }
      return parts.length === 0;
    });
  };
  node.closest = function (selector) {
    for (let el = this; el; el = el.parentElement) if (el.matches(selector)) return el;
    return null;
  };
  children.forEach((child) => { child.parentElement = node; child.parentNode = node; });
  return node;
}

function chatPage() {
  const said = (value) => textNode(value);
  const page = {
    typed: said('Delete the build folder'), typedAgain: said('Select all rows'),
    sent: said('Delete the build folder'), sentPlain: said('Renamed to final.txt'),
    answer: said('Delete the build folder'), item: said('Select all rows'), code: said('Read only'), inline: said('New chat'),
    command: said('Moved old.log'), diffLine: said('Try Again'), editing: said('Delete x'), title: said('Delete old branches'),
    menu: said('Delete Piano.md'), toast: said('Moved Piano.md'), copy: said('Fork chat'), fileRow: said('Select all rows'),
  };
  page.composer = tag('div', {id: 'chat-input', contenteditable: 'true', 'aria-label': 'Send a Message', translate: 'no'}, [tag('p', {}, [page.typed]), tag('p', {}, [page.typedAgain])]);
  page.link = tag('a', {title: 'Read only', href: '#'}, [said('the docs')]);
  page.fork = tag('button', {'aria-label': 'Fork chat', title: 'Try Again'}, [page.copy]);
  page.pick = tag('button', {'aria-label': 'Select Piano.md', role: 'checkbox'}, [page.fileRow]);
  page.edit = tag('textarea', {id: 'message-edit-u1', placeholder: 'Empty message'}, [page.editing]);
  page.body = tag('body', {}, [
    tag('div', {id: 'sidebar'}, [tag('a', {id: 'sidebar-chat-item', href: '/c/1'}, [tag('div', {dir: 'auto'}, [page.title])])]),
    tag('div', {id: 'messages-container'}, [
      tag('div', {id: 'message-u1', class: 'flex w-full'}, [
        tag('div', {class: 'markdown-prose'}, [tag('p', {dir: 'auto'}, [page.sent])]),
        tag('div', {class: 'whitespace-pre-wrap text-[0.9375rem]', dir: 'auto'}, [page.sentPlain]),
        page.edit]),
      tag('div', {id: 'message-a1', class: 'flex w-full'}, [
        tag('div', {id: 'response-content-container'}, [tag('div', {class: 'markdown-prose'}, [
          tag('p', {dir: 'auto'}, [page.answer, page.link, tag('code', {}, [page.inline])]),
          tag('ul', {}, [tag('li', {class: 'text-start'}, [page.item])]),
          tag('pre', {}, [tag('code', {}, [page.code])])])]),
        tag('div', {class: 'earendel-diff'}, [tag('div', {class: 'line'}, [page.diffLine])]),
        tag('div', {class: 'buttons'}, [page.fork])])]),
    tag('pre', {class: 'terminal'}, [page.command]),
    tag('div', {id: 'message-input-container'}, [page.composer]),
    tag('div', {role: 'menu'}, [tag('button', {}, [page.menu]), page.pick]),
    tag('ol', {'data-sonner-toaster': 'true'}, [tag('li', {}, [page.toast])]),
  ]);
  return page;
}

function italianPage() {
  const page = chatPage();
  let observed = null;
  const window = {};
  vm.runInNewContext(italian, {window, document: {readyState: 'complete', body: page.body, documentElement: {lang: ''}},
    localStorage: {getItem: () => 'it-IT'}, MutationObserver: class { constructor(f) { observed = f; } observe() {} }});
  page.change = (changes) => observed(changes);
  page.it = window.__earendelItalian;
  return page;
}

test('what the person types and what Arc writes is never translated', () => {
  const page = italianPage();
  assert.equal(page.typed.nodeValue, 'Delete the build folder', 'the composer keeps the words typed');
  assert.equal(page.typedAgain.nodeValue, 'Select all rows');
  assert.equal(page.sent.nodeValue, 'Delete the build folder', 'the message sent');
  assert.equal(page.sentPlain.nodeValue, 'Renamed to final.txt', 'the message sent, shown without Markdown');
  assert.equal(page.editing.nodeValue, 'Delete x', 'the message being edited');
  assert.equal(page.answer.nodeValue, 'Delete the build folder', 'a paragraph of the answer');
  assert.equal(page.item.nodeValue, 'Select all rows', 'a list item of the answer');
  assert.equal(page.code.nodeValue, 'Read only', 'a code block');
  assert.equal(page.inline.nodeValue, 'New chat', 'inline code');
  assert.equal(page.link.attrs.title, 'Read only', 'the title Arc gave a link');
  assert.equal(page.command.nodeValue, 'Moved old.log', 'command output');
  assert.equal(page.diffLine.nodeValue, 'Try Again', 'a line of a diff card');
  assert.equal(page.title.nodeValue, 'Delete old branches', 'the session\'s own title in the sidebar');
});

test('the chrome around them still reads in Italian', () => {
  const page = italianPage();
  assert.equal(page.menu.nodeValue, 'Elimina Piano.md');
  assert.equal(page.toast.nodeValue, 'Piano.md spostato');
  assert.equal(page.copy.nodeValue, 'Duplica la sessione', 'a message\'s action, inside the message');
  assert.equal(page.fork.attrs['aria-label'], 'Duplica la sessione');
  assert.equal(page.fork.attrs.title, 'Riprova');
  assert.equal(page.edit.attrs.placeholder, 'Messaggio vuoto', 'a field\'s placeholder is chrome, its text is the person\'s');
  assert.equal(page.pick.attrs['aria-label'], 'Seleziona Piano.md');
});

test('a label-only sentence is never read into visible text', () => {
  // Open WebUI 0.11.4 uses these four only as aria-label (FileEntryRow, ModelItem, Selector, Placeholder);
  // as text they matched a file name, a title or a toast that starts with «Select».
  const page = italianPage();
  assert.equal(page.fileRow.nodeValue, 'Select all rows');
  for (const words of ['Select Arc Heavy model', 'Selected model: Arc Heavy', 'Get information on Arc in the UI']) {
    const label = textNode(words);
    const button = tag('button', {'aria-label': words}, [label]);
    page.it.translate(tag('div', {}, [button]));
    assert.equal(label.nodeValue, words);
    assert.notEqual(button.attrs['aria-label'], words, 'still translated as a label');
  }
});

test('typing in the composer, and an answer that streams, change nothing', () => {
  const page = italianPage();
  page.typed.nodeValue = 'Delete t';
  page.change([{type: 'characterData', target: page.typed}]);
  assert.equal(page.typed.nodeValue, 'Delete t');
  const line = textNode('Renamed to main');
  const paragraph = tag('p', {title: 'Unread'}, [line]);
  paragraph.parentElement = page.answer.parentElement.parentElement;
  page.change([{type: 'childList', addedNodes: [paragraph, line]}]);
  assert.equal(line.nodeValue, 'Renamed to main', 'a paragraph added to the answer');
  assert.equal(paragraph.attrs.title, 'Unread');
  page.change([{type: 'attributes', target: page.link}]);
  assert.equal(page.link.attrs.title, 'Read only');
  page.menu.nodeValue = 'Delete Note.md';
  page.change([{type: 'characterData', target: page.menu}]);
  assert.equal(page.menu.nodeValue, 'Elimina Note.md', 'chrome that changes is still translated');
  page.fork.attrs.title = 'Unread';
  page.change([{type: 'attributes', target: page.fork}]);
  assert.equal(page.fork.attrs.title, 'Da leggere');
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
