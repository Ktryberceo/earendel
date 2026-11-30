// loader.js, native side panels: the text the right-hand panel shows for a job's steps (textOf, read
// by details()). Live 2026-11-30 (dist-alpha-ac85df72, «Make a PNG chart…»): clicking «What Arc did»
// showed each step's output with Open WebUI's code-block chrome run into the text: «Collapse / Save /
// Copy / 9 / 1 / ›» and line numbers. The fixture is the block as Open WebUI 0.11.4 draws it
// (CodeBlock.svelte: a sticky toolbar with the language and its buttons, then the editor, CodeMirror's
// gutters beside its lines), and a diff card (diff cards: the hidden code block, the card's source).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const section = source.slice(source.indexOf('// Native right panels: Open WebUI'), source.indexOf('// End native right panels.'));

// A small DOM with real child nodes, enough for textOf's walk.
class Text { constructor(text) { this.nodeType = 3; this.nodeValue = text; } get textContent() { return this.nodeValue; } }
class El {
  constructor(tag, cls = '', children = [], extra = {}) {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.className = cls;
    this.childNodes = children.map((c) => (typeof c === 'string' ? new Text(c) : c));
    this.style = extra.style || {};
    this.dataset = extra.dataset || {};
    this.classList = { contains: (c) => this.className.split(/\s+/).includes(c) };
  }
  get children() { return this.childNodes.filter((c) => c.nodeType === 1); }
  get textContent() { return this.childNodes.map((c) => c.textContent).join(''); }
  matches(sel) {
    return sel.split(',').map((s) => s.trim()).some((s) => (s.startsWith('.') ? this.classList.contains(s.slice(1)) : this.tagName === s.toUpperCase()));
  }
  querySelector(sel) {
    for (const c of this.children) { if (c.matches(sel)) return c; const deep = c.querySelector(sel); if (deep) return deep; }
    return null;
  }
}
const el = (tag, cls, children, extra) => new El(tag, cls, children, extra);

function textOf(node) {
  const window = {};
  vm.runInNewContext(section, {window, document: {getElementById: () => null}, Node: {}, Array});
  return window.__earendelPanelTranscript.textOf(node);
}

// One code block of Open WebUI 0.11.4 as the editor draws it (edit on: Collapse, Save, Copy).
function codeBlock(lines) {
  const toolbar = el('div', 'sticky top-0 left-0 right-0 py-1.5 px-3.5 gap-2 flex items-center justify-end w-full z-10 text-xs', [
    el('div', 'flex-1 truncate', [el('span', 'truncate text-ellipsis', [''])]),
    el('div', 'flex items-center gap-0.5 shrink-0', [
      el('button', 'flex gap-1 items-center', [el('div', '-translate-y-[0.5px]', [el('svg', '', [])]), el('div', '', ['Collapse'])]),
      el('button', 'save-code-button', ['Save']),
      el('button', 'copy-code-button', ['Copy']),
    ]),
  ]);
  const gutters = el('div', 'cm-gutters', [
    el('div', 'cm-gutter cm-lineNumbers', lines.map((_, i) => el('div', 'cm-gutterElement', [String(i + 1)]))),
    el('div', 'cm-gutter cm-foldGutter', [el('div', 'cm-gutterElement', [el('span', '', ['›'])])]),
  ]);
  const content = el('div', 'cm-content', lines.map((line) => el('div', 'cm-line', [line])));
  const editor = el('div', 'cm-editor', [el('div', 'cm-scroller', [gutters, content])]);
  return el('div', 'relative flex flex-col rounded-2xl border my-0.5 overflow-clip', [
    toolbar, el('div', 'language- rounded-t-2xl -mt-8 rounded-b-2xl overflow-hidden', [el('div', 'pt-6.5', []), editor]),
  ]);
}

test('a step\'s command and output are plain lines, with nothing of the code block\'s toolbar or gutters', () => {
  const step = el('p', '', ['✓ runs: python3 make_chart.py · 1 s']);
  const block = codeBlock(['$ python3 make_chart.py', 'Wrote chart.png (1200x800)']);
  const holder = el('div', '', [step, block]);
  const text = textOf(holder);
  assert.equal(text, '✓ runs: python3 make_chart.py · 1 s\n\n$ python3 make_chart.py\nWrote chart.png (1200x800)');
  for (const chrome of ['Collapse', 'Save', 'Copy', '›']) assert.ok(!text.includes(chrome), `«${chrome}» is the toolbar's: ${text}`);
});

test('a diff card reads as its diff once, not as its drawing and its hidden code block', () => {
  const diff = '--- a/main.py\n+++ b/main.py\n@@ -1 +1 @@\n-a\n+b';
  const card = el('div', 'earendel-diff', [el('div', '', ['main.py']), el('div', '', ['+1 −1']), el('div', '', ['1', '-a'])], {dataset: {source: diff}});
  const hidden = codeBlock(diff.split('\n'));
  hidden.style.display = 'none';
  const text = textOf(el('div', '', [el('p', '', ['✓ delivers the work · 0 s']), card, hidden]));
  assert.equal(text, '✓ delivers the work · 0 s\n\n' + diff);
});

test('a block whose editor is not drawn yet keeps every other line: only the toolbar is left out', () => {
  const block = codeBlock(['x']);
  const languageBox = block.childNodes[1];
  languageBox.childNodes = languageBox.childNodes.filter((c) => !c.classList.contains('cm-editor'));
  const text = textOf(el('div', '', [el('p', '', ['✓ runs: ls · 0 s']), block, el('p', '', ['✓ delivers the work · 0 s'])]));
  assert.equal(text, '✓ runs: ls · 0 s\n\n✓ delivers the work · 0 s');
});
