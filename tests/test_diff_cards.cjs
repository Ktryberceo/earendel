// Diff cards (packaging/loader.js "Diff cards"): every ```diff block the host writes for a changed file
// (developer_runtime/live.rs files_block) becomes a card: name, +N −M, open and close, red and green
// lines with old and new numbers, the first lines of a long diff and "Mostra tutto". The parser and
// the card's nodes are checked here (text only, never markup: a diff is the text of files Arc wrote),
// then a scan of a page shaped like Open WebUI 0.11.4's code block.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Diff cards');
assert.ok(start > 0, 'the section exists');
// The section alone: the fake document below keeps one listener per event, and later sections
// (the transcript view's «…» menu) add document clicks of their own.
const end = source.indexOf('// Tool calls, Impostazioni', start);
const code = source.slice(start, end > start ? end : undefined);
assert.doesNotMatch(source.slice(start), /innerHTML|insertAdjacentHTML|outerHTML/, 'diff text is never parsed as markup');

// A small DOM: enough of Element for scan() and the click handler.
class Element {
  constructor(tag, className = '') {
    this.tagName = tag.toUpperCase(); this.className = className; this.children = []; this.parentElement = null;
    this.dataset = {}; this.style = {}; this._text = ''; this.id = ''; this.attributes = {}; this.type = '';
  }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
  get classList() { const self = this; return {contains: (c) => self.className.split(/\s+/).includes(c)}; }
  appendChild(child) { child.parentElement = this; this.children.push(child); return child; }
  insertBefore(child, ref) { child.parentElement = this; this.children.splice(this.children.indexOf(ref), 0, child); return child; }
  get previousElementSibling() { const l = this.parentElement.children; return l[l.indexOf(this) - 1] || null; }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(''); }
  set textContent(v) { this._text = String(v); this.children = []; }
  matches(selector) {
    return selector.split(',').some((part) => {
      const [tag, cls] = part.trim().split('.');
      return (!tag || this.tagName === tag.toUpperCase()) && (!cls || this.classList.contains(cls));
    });
  }
  querySelectorAll(selector) {
    const out = [];
    const walk = (n) => n.children.forEach((c) => { if (c.matches(selector)) out.push(c); walk(c); });
    walk(this); return out;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  closest(selector) { let n = this; while (n) { if (n.matches && n.matches(selector)) return n; n = n.parentElement; } return null; }
}
const body = new Element('body');
const head = new Element('head');
const listeners = {};
const document = {
  head, documentElement: body, body,
  createElement: (tag) => new Element(tag),
  getElementById: (id) => head.children.find((c) => c.id === id) || null,
  querySelectorAll: (s) => body.querySelectorAll(s),
  addEventListener: (name, f) => { listeners[name] = f; },
};
const context = {document, setInterval() {}, window: {}};
vm.runInNewContext(code, context);
const {parseDiff, fill, scan, COMPACT} = context.window.__earendelDiff;
const all = (n) => [n, ...n.children.flatMap(all)];
const find = (n, cls) => all(n).filter((c) => c.classList.contains(cls));
const lineRows = (card) => find(card, 'line').map((l) => l.className.split(' ')[1] + ':' + l.children.map((c) => c._text).join('|'));
const cardOf = (diff, open, full) => { const card = new Element('div', 'earendel-diff'); fill(card, diff, open, full); return card; };

// Parsing: path from "+++ b/", counts, numbers per side, hunk and remark lines.
const diff = '--- a/src/main.py\n+++ b/src/main.py\n@@ -1,4 +1,4 @@\n import sys\n-print("ciao")\n+print("buongiorno")\n+print(sys.argv)\n def main():\n\\ Diff accorciato: il resto in Rivedi o annulla\n';
const parsed = parseDiff(diff);
assert.equal(parsed.path, 'src/main.py');
assert.equal(parsed.name, 'main.py');
assert.equal(parsed.folder, 'src');
assert.deepEqual([parsed.plus, parsed.minus], [2, 1]);
assert.deepEqual(JSON.parse(JSON.stringify(parsed.rows.map((r) => [r.kind, r.old, r.new]))), [
  ['hunk', '', ''], ['ctx', 1, 1], ['del', 2, ''], ['add', '', 2], ['add', '', 3], ['ctx', 3, 4], ['note', '', ''],
]);
assert.equal(parseDiff('--- /dev/null\n+++ b/nuovo.py\n@@ -0,0 +1 @@\n+x\n').path, 'nuovo.py', 'a new file');
assert.equal(parseDiff('--- a/vecchio.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n').path, 'vecchio.py', 'a removed file');
assert.equal(parseDiff('ciao\nmondo'), null, 'not a diff');
assert.equal(parseDiff('--- a/x\n+++ b/x\n'), null, 'no hunk, no card');

// The card: header with name, folder, +N in green and −M in red, the open state; lines with their
// kind, numbers, sign and text; text stays text.
let card = cardOf(parsed, true, false);
const header = find(card, 'head')[0];
assert.deepEqual(header.children.map((c) => c.className + '=' + c._text), ['icon=', 'name=main.py', 'folder=src', 'plus=+2', 'minus=−1', 'chevron=⌃']);
assert.equal(header.getAttribute('aria-expanded'), 'true');
assert.equal(header.getAttribute('aria-label'), 'Chiudi src/main.py, 2 righe aggiunte, 1 tolte');
assert.deepEqual(lineRows(card), ['hunk:||' + '|@@ -1,4 +1,4 @@', 'ctx:1|1||import sys', 'del:2||−|print("ciao")', 'add:|2|+|print("buongiorno")',
  'add:|3|+|print(sys.argv)', 'ctx:3|4||def main():', 'note:|||Diff accorciato: il resto in Rivedi o annulla']);
assert.equal(find(cardOf(parsed, false, false), 'lines').length, 0, 'closed: the header only');
assert.ok(lineRows(cardOf(parseDiff('--- a/x\n+++ b/x\n@@ -1 +1 @@\n-<script>\n+</div>&\n'), true, false)).includes('del:1||−|<script>'), 'markup stays text');
const long = parseDiff('--- a/l.py\n+++ b/l.py\n@@ -1,40 +1,40 @@\n' + Array.from({length: 40}, (_, i) => '+riga ' + i).join('\n'));
card = cardOf(long, true, false);
assert.equal(find(card, 'line').length, COMPACT, 'a long diff shows its first lines');
assert.equal(find(card, 'more')[0]._text, 'Mostra tutto (27 righe in più)');
assert.equal(find(cardOf(long, true, true), 'line').length, 41, 'Mostra tutto shows them all');

// Colours: Earendel's palette, the signs and counts at AA (4.5:1) on their washes and on the card.
scan();
const css = document.getElementById('earendel-diff-style')._text;
const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
const lum = ([r, g, b]) => [r, g, b].map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)).reduce((s, c, i) => s + c * [0.2126, 0.7152, 0.0722][i], 0);
const over = (rgba, base) => { const [r, g, b, a] = rgba; return base.map((c, i) => [r, g, b][i] * a + c * (1 - a)); };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)]; return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
for (const [theme, card, add, del, addbg, delbg] of [
  ['chiaro', '#ffffff', '#166b2e', '#b3261e', [26 / 255, 127 / 255, 55 / 255, 0.10], [179 / 255, 38 / 255, 30 / 255, 0.10]],
  ['scuro', '#0f2236', '#7fd49a', '#ff8a80', [127 / 255, 212 / 255, 154 / 255, 0.12], [1, 138 / 255, 128 / 255, 0.12]],
]) {
  assert.ok(css.includes(add) && css.includes(del) && css.includes(card), theme + ': colours in the CSS');
  const base = hex(card);
  assert.ok(ratio(hex(add), over(addbg, base)) >= 4.5, theme + ' + on green ' + ratio(hex(add), over(addbg, base)));
  assert.ok(ratio(hex(del), over(delbg, base)) >= 4.5, theme + ' − on red ' + ratio(hex(del), over(delbg, base)));
  assert.ok(ratio(hex(add), base) >= 4.5 && ratio(hex(del), base) >= 4.5, theme + ' counts on the card');
}

// The page: Open WebUI's code block (wrapper and code both "language-diff", a Copy button) becomes a
// card placed before it, the block hidden; a second scan changes nothing; new text redraws.
function codeBlock(text) {
  const wrapper = new Element('div', 'relative');
  const bar = wrapper.appendChild(new Element('div', 'sticky'));
  bar.appendChild(new Element('button', 'copy-code-button'));
  const lang = wrapper.appendChild(new Element('div', 'language-diff rounded-t-2xl'));
  const inner = lang.appendChild(new Element('div', 'language-diff rounded-t-none whitespace-pre'));
  inner.textContent = text;
  return wrapper;
}
const message = body.appendChild(new Element('div', 'markdown-prose'));
const first = message.appendChild(codeBlock(diff));
const other = message.appendChild(codeBlock('print("non è un diff")'));
other.children[1].className = 'language-python';
scan();
assert.equal(message.children.length, 3, 'one card added');
const shownCard = message.children[0];
assert.ok(shownCard.classList.contains('earendel-diff') && find(shownCard, 'name')[0]._text === 'main.py' && first.style.display === 'none', 'the card stands in for the block');
assert.equal(other.style.display, undefined, 'other code blocks are left alone');
scan();
assert.equal(message.children.length, 3, 'a second scan adds nothing');
first.children[1].children[0].textContent = diff.replace('buongiorno', 'buonasera');
scan();
assert.ok(lineRows(shownCard).includes('add:|2|+|print("buonasera")'), 'a streamed change redraws the card');

// Clicks: the header closes and opens; "Mostra tutto" opens every line.
const target = (cls) => ({closest: (s) => (s === '.earendel-diff' ? shownCard : s === cls ? {} : null)});
listeners.click({target: target('.head'), preventDefault() {}});
assert.ok(!find(shownCard, 'lines').length && find(shownCard, 'head')[0].getAttribute('aria-expanded') === 'false', 'closed');
listeners.click({target: target('.head'), preventDefault() {}});
assert.equal(find(shownCard, 'lines').length, 1, 'open again');
shownCard.__diff = long;
listeners.click({target: target('.more'), preventDefault() {}});
assert.equal(find(shownCard, 'line').length, 41, 'all lines');
console.log('ok');
