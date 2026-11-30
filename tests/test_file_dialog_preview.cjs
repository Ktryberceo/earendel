// Live 2026-11-30 (output/prova-dal-vivo-2026-11-30, item 1): clicking the chip of a PDF the chat made
// opened Open WebUI's file dialog on its «Content» tab, which said «No content» (the tool stores the
// file, not extracted text); the PDF showed only under «Preview». The dialog now opens on Preview
// when its content tab is empty, once per opening, and a file the chat made that the dialog cannot
// preview from bytes (.md, code, any other type) opens in the loader's own pane, like .txt.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const loader = fs.readFileSync('packaging/loader.js', 'utf8');

const start = loader.indexOf('// The file dialog opens on its preview');
assert.ok(start >= 0, 'the section exists');
const section = loader.slice(start).split('})();')[0] + '})();';

function el(tag, text, children) {
  const node = { tagName: tag, type: tag === 'BUTTON' ? 'button' : undefined, dataset: {}, clicks: 0,
    children: children || [], parentElement: null, previousElementSibling: null,
    click() { this.clicks += 1; } };
  node.children.forEach((child, i) => { child.parentElement = node; child.previousElementSibling = node.children[i - 1] || null; });
  Object.defineProperty(node, 'childElementCount', { get: () => node.children.length });
  Object.defineProperty(node, 'textContent', { get: () => text !== undefined ? text : node.children.map((c) => c.textContent).join('') });
  node.querySelectorAll = () => {
    const all = [];
    (function walk(n) { n.children.forEach((c) => { all.push(c); walk(c); }); })(node);
    return all;
  };
  return node;
}

function dialog(body) {
  const content = el('BUTTON', 'Content');
  const preview = el('BUTTON', 'Preview');
  const bar = el('DIV', undefined, [content, preview]);
  const shown = el('DIV', undefined, [el('DIV', undefined, [el('P', body)])]);
  const root = el('DIV', undefined, [el('DIV', undefined, [el('DIV', undefined, [bar, shown])])]);
  return { root, preview, content, bar };
}

let dialogs = [];
let watcher = null;
const context = {
  // The shared watcher hands over the nodes added since the last frame; within() gives the dialogs
  // among them (a node added inside a dialog stands for its dialog here).
  window: { __earendelDom: { on: (callback) => { watcher = callback; },
    within: (added, selector) => selector === 'div.modal[role="dialog"]' ? dialogs.map((d) => d.root).filter((root) => added.includes(root)) : [] } },
  document: { querySelectorAll: (selector) => selector === 'div.modal[role="dialog"]' ? dialogs.map((d) => d.root) : [] },
};
context.window.document = context.document;
vm.runInNewContext(section, context);
assert.equal(typeof watcher, 'function', 'it listens to the page watcher');

// A PDF the chat made: «No content» on the first tab, so the Preview tab is pressed once.
const pdf = dialog('No content');
dialogs = [pdf];
watcher([pdf.root]);
assert.equal(pdf.preview.clicks, 1);
// The person goes back to Content: it is their choice, nothing is pressed again.
watcher([pdf.root]);
watcher([pdf.root]);
assert.equal(pdf.preview.clicks, 1, 'once per opening');
assert.equal(pdf.content.clicks, 0);

// A file with extracted text (a person's own PDF): the dialog stays as Open WebUI opens it.
const read = dialog('Chapter 1. The text of an uploaded PDF');
dialogs = [read];
watcher([read.root]);
assert.equal(read.preview.clicks, 0);

// A change outside any dialog (an answer streaming) scans no dialog.
const open = dialog('No content');
dialogs = [open];
watcher([{}]);
assert.equal(open.preview.clicks, 0, 'not touched by a change elsewhere');

// A dialog opened again is a new dialog: it opens on Preview again.
const again = dialog('No content');
dialogs = [again];
watcher([again.root]);
assert.equal(again.preview.clicks, 1);

// Files an answer carries that the dialog does not preview from bytes (.md, source files, any other
// type) open in the loader's own pane; a person's own upload keeps the dialog, except .txt as before.
const scarica = loader.slice(loader.indexOf('// Puts Scarica next to a file'));
const rule = scarica.match(/var DIALOG_PREVIEWS = [^\n]+\n\s+function readsItself\(file\) \{[\s\S]*?\n  \}/);
assert.ok(rule, 'the rule is named');
const readsItself = vm.runInNewContext(rule[0] + '; readsItself');
const made = (name) => ({ name, role: 'assistant' });
for (const name of ['nota.txt', 'deck.md', 'script.py', 'App.swift', 'view.tsx', 'setup.ini', 'archive.zip']) assert.ok(readsItself(made(name)), name);
for (const name of ['invoice.pdf', 'budget.xlsx', 'data.csv', 'letter.docx', 'deck.pptx', 'photo.png', 'voice.m4a']) assert.ok(!readsItself(made(name)), name);
assert.ok(!readsItself({ name: 'notes.md', role: 'user' }), "a person's .md keeps the dialog's rendered view");
assert.ok(readsItself({ name: 'nota.txt', role: 'user' }), 'a .txt opens in the pane, as before');
console.log('PASS: the file dialog opens on Preview when Content is empty; other made files open in the pane');
