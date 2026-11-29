// loader.js on the chat page: the transcript view (Normale, Ragionamento, Dettagliata) hides the
// reasoning in Normale, and only the reasoning. Audit 2026-11-29: every folded block without an
// aria-label was taken for reasoning, so Normale, the default, also hid the host's own folded lines
// («Command run», «Command failed, answer without the command», the finished plan) and any <details>
// a model writes in an answer. Open WebUI 0.11.4 draws both with the same Collapsible; only the
// header's words differ (Collapsible.svelte prints its own «Thought for…» titles for reasoning).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Transcript view');
const section = source.slice(start, source.indexOf('\n})();\n', start) + 7);

// One message with folded blocks, as Open WebUI 0.11.4 draws them: <div class="w-full space-y-2">
// <button type="button" aria-expanded>title</button> … </div>. A click folds or unfolds, as Svelte does.
function block(message, title, open = false) {
  const classes = new Set();
  const holder = {id: '', classList: {
    add: (name) => classes.add(name), remove: (name) => classes.delete(name), contains: (name) => classes.has(name),
    toggle: (name, on) => (on ? classes.add(name) : classes.delete(name))}};
  const attrs = {'aria-expanded': open ? 'true' : 'false'};
  const button = {textContent: title, parentElement: holder, clicks: 0,
    getAttribute: (name) => (name in attrs ? attrs[name] : null),
    closest: (selector) => (selector === "[id^='message-']" ? message : null),
    click() { this.clicks += 1; attrs['aria-expanded'] = attrs['aria-expanded'] === 'true' ? 'false' : 'true'; }};
  return {button, hidden: () => classes.has('earendel-reasoning'), open: () => attrs['aria-expanded'] === 'true'};
}

function page(titles, level, panels = false) {
  const message = {id: 'message-m1'};
  const blocks = titles.map((title) => (Array.isArray(title) ? block(message, title[0], title[1]) : block(message, title)));
  const html = {'data-earendel-transcript-default': level, 'data-earendel-panels': panels ? 'right' : null};
  const styles = [];
  const root = {querySelectorAll: (selector) => (selector === 'button[aria-expanded]:not([aria-label])' ? blocks.map((b) => b.button) : [])};
  const document = {
    documentElement: {getAttribute: (name) => (name in html ? html[name] : null), setAttribute: (name, value) => { html[name] = value; }},
    head: {appendChild: (node) => styles.push(node)},
    getElementById: (id) => (id === 'messages-container' ? root : id === 'earendel-transcript-style' ? styles[0] || null : null),
    createElement: () => ({}), querySelectorAll: () => [], addEventListener() {}};
  const window = {};
  vm.runInNewContext(section, {window, document, location: {pathname: '/c/chat-one'}, localStorage: {getItem: () => null, setItem() {}},
    setInterval() {}, setTimeout() {}});
  const view = window.__earendelTranscript;
  return {view, blocks, css: () => styles[0].textContent, level: (value) => { html['data-earendel-transcript-default'] = value; view.apply(); }};
}

const REASONING = 'Thought for 3 seconds';
const COMMAND = 'Command run';
const FAILED = 'Command failed, answer without the command';
const PLAN = 'Plan · 4 of 4 done';

test('Normale hides the reasoning and keeps the host\'s own folded lines in sight', () => {
  const chat = page([REASONING, COMMAND, FAILED, PLAN, 'The full listing'], 'normal');
  chat.view.apply();
  const [thought, command, failed, plan, written] = chat.blocks;
  assert.match(chat.css(), /html:not\(\[data-earendel-panels=right\]\)\[data-earendel-transcript=normal\] \.earendel-reasoning:not\(:has\(\.shimmer\)\)\{display:none!important\}/);
  assert.equal(thought.hidden(), true, 'the reasoning is the block Normale hides');
  assert.equal(command.hidden(), false, 'which command ran stays in sight');
  assert.equal(failed.hidden(), false, 'a failed command stays in sight');
  assert.equal(plan.hidden(), false, 'the finished plan stays in sight');
  assert.equal(written.hidden(), false, 'a <details> the model wrote stays in sight');
  for (const one of chat.blocks) assert.equal(one.open(), false, 'folded in Normale');
});

test('the reasoning is known by Open WebUI\'s own titles, in English and in Italian', () => {
  const titles = ['Thought for less than a second', 'Thought for 12 seconds', 'Thought for 2 minutes', 'Thought', 'Thinking...',
    'Pensiero per meno di un secondo', 'Pensiero per 12 secondi', 'Pensiero per 2 minuti', 'Pensiero', 'Sto pensando...', '  Thought for 3 seconds\n  '];
  const chat = page(titles, 'normal');
  chat.view.apply();
  chat.blocks.forEach((one, i) => assert.equal(one.hidden(), true, titles[i]));
});

test('a title that is not the reasoning\'s is never hidden', () => {
  // A miss must show more, never less: another language's title, or words that only start alike.
  const titles = ['Dachte 3 Sekunden nach', 'Thoughts on the design', 'Thinking about the schema', 'Analyzed', 'Pensieri sul progetto', ''];
  const chat = page(titles, 'normal');
  chat.view.apply();
  chat.blocks.forEach((one, i) => assert.equal(one.hidden(), false, titles[i]));
});

test('each level folds or opens a plain block once, and leaves what the person did', () => {
  const chat = page([REASONING, [COMMAND, true], PLAN], 'normal');
  chat.view.apply();
  const [thought, command, plan] = chat.blocks;
  assert.equal(command.open(), false, 'Normale folds a block that came open');
  command.button.click();
  chat.view.apply();
  assert.equal(command.open(), true, 'the block the person opened stays open');
  chat.level('reasoning');
  assert.deepEqual(chat.blocks.map((one) => one.open()), [false, false, false], 'Ragionamento: all folded, in place');
  assert.equal(thought.hidden(), true, 'the class stays on the reasoning: only Normale\'s style hides it');
  chat.level('detailed');
  assert.deepEqual(chat.blocks.map((one) => one.open()), [true, true, true], 'Dettagliata opens the reasoning and the plain blocks');
  plan.button.click();
  chat.view.apply();
  assert.equal(plan.open(), false, 'the block the person closed stays closed');
  assert.equal(command.hidden() || plan.hidden(), false);
});

test('a block still running is known by its words, not by its spinner', () => {
  // Collapsible.svelte while the block runs: <button><div class="… shimmer"><div><Spinner/></div>
  // <div>Thinking...</div><div><ChevronDown/></div></div></button>; Spinner.svelte is an <svg> that
  // holds a <style>, so the button's textContent starts with CSS.
  const text = (value) => ({nodeType: 3, nodeValue: value});
  const el = (tagName, childNodes) => ({nodeType: 1, tagName, childNodes});
  const header = (title) => [el('DIV', [
    el('DIV', [el('DIV', [el('svg', [el('style', [text('.spinner_ajPY{transform-origin:center}')]), el('path', [])])])]),
    text(' '), el('DIV', [text(title)]), text(' '), el('DIV', [el('svg', [el('path', [])])])])];
  const chat = page(['?', '?'], 'normal');
  chat.blocks[0].button.childNodes = header('Sto pensando...');
  chat.blocks[1].button.childNodes = header('Running the tests');
  chat.view.apply();
  assert.equal(chat.blocks[0].hidden(), true, 'the reasoning, whose running line Normale keeps through .shimmer');
  assert.equal(chat.blocks[1].hidden(), false);
});

test('a header that turns into the reasoning\'s, or out of it, is read again', () => {
  const chat = page(['Thinking...'], 'normal');
  chat.view.apply();
  assert.equal(chat.blocks[0].hidden(), true);
  chat.blocks[0].button.textContent = COMMAND;
  chat.view.apply();
  assert.equal(chat.blocks[0].hidden(), false);
});

test('native side panels keep command disclosures out of the conversation in detailed mode', () => {
  const chat = page([REASONING, COMMAND, PLAN, 'The full listing'], 'detailed', true);
  chat.view.apply();
  const marked = chat.blocks.map(b => b.button.parentElement.classList.contains('earendel-activity-block'));
  assert.deepEqual(marked, [false, true, true, false]);
  assert.ok(chat.blocks.every(b => !b.open()));
  assert.match(chat.css(), /data-earendel-panels=right.*?earendel-activity-block.*?display:none!important/);
});
