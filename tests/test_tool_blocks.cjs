// loader.js on the chat page: the blocks of a tool call in an answer («Explored fetch_url, write_file»,
// a group of steps; «View Result from fetch_url», a step with its INPUT and OUTPUT) start closed in every
// transcript view and open only when the person clicks them. Founder, 2026-11-29: they were drawn open
// and filled the chat; the view opened every group at every level, and a step Open WebUI drew again
// while the answer streamed came back open. A block the person opened stays open through a re-render.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Transcript view');
const section = source.slice(start, source.indexOf('\n})();\n', start) + 7);

// Open WebUI 0.11.4's markup, reduced: a group is [id$=-detail-group] with a header button carrying an
// aria-label; a step is [id$=-tc] whose first child is a div[role=button] and whose bordered box
// (.rounded-2xl.space-y-2) is there only while open. A click reaches the page's capture listeners
// first, then Svelte toggles the block, as in a browser.
function harness(level) {
  const listeners = [];
  const contains = (parent, node) => { for (let n = node; n; n = n.parent) if (n === parent) return true; return false; };
  const closest = (node, test) => { for (let n = node; n; n = n.parent) if (test(n)) return n; return null; };
  const fire = (target) => listeners.forEach((f) => f({target}));
  function group(id, open) {
    const g = {id, kind: 'group'};
    const attrs = {'aria-expanded': open ? 'true' : 'false', 'aria-label': 'Explored'};
    g.head = {parent: g, getAttribute: (n) => (n in attrs ? attrs[n] : null), contains: (n) => contains(g.head, n),
      closest: (sel) => closest(g.head, (n) => matches(n, sel)),
      click() { fire(this); attrs['aria-expanded'] = attrs['aria-expanded'] === 'true' ? 'false' : 'true'; }};
    g.open = () => attrs['aria-expanded'] === 'true';
    g.head.parentElement = g;
    g.querySelector = (sel) => (sel === 'button[aria-expanded]' ? g.head : null);
    return g;
  }
  function step(id, open, parent) {
    const s = {id, kind: 'step', parent, attrs: {}, isOpen: open};
    s.head = {parent: s, getAttribute: (n) => (n === 'role' ? 'button' : null), contains: (n) => contains(s.head, n),
      querySelector: () => null, closest: (sel) => closest(s.head, (n) => matches(n, sel)),
      click() { fire(this); s.isOpen = !s.isOpen; }};
    s.children = [s.head];
    s.head.parentElement = s;
    s.parentElement = parent || null;
    s.getAttribute = (n) => (n in s.attrs ? s.attrs[n] : null);
    s.setAttribute = (n, v) => { s.attrs[n] = v; };
    s.querySelector = (sel) => (sel === '.rounded-2xl.space-y-2' && s.isOpen ? {firstElementChild: {}} : null);
    s.open = () => s.isOpen;
    return s;
  }
  function matches(node, sel) {
    if (sel === "[id$='-tc']" || sel === "[id$='-tc'], [id$='-tool-call']") return node.kind === 'step';
    if (sel === "[id$='-detail-group']") return node.kind === 'group';
    return false;
  }
  const state = {groups: [], steps: []};
  const visible = () => state.steps.filter((s) => !s.parent || s.parent.open());
  const root = {querySelectorAll: (sel) => (sel === '[id]' ? state.groups.concat(visible()) : sel === "[id$='-tc'], [id$='-tool-call']" ? visible() : [])};
  const html = {'data-earendel-transcript-default': level};
  const styles = [];
  const document = {
    documentElement: {getAttribute: (n) => (n in html ? html[n] : null), setAttribute: (n, v) => { html[n] = v; }},
    head: {appendChild: (node) => styles.push(node)},
    getElementById: (id) => (id === 'messages-container' ? root : id === 'earendel-transcript-style' ? styles[0] || null : null),
    createElement: () => ({}), querySelectorAll: () => [],
    addEventListener: (type, f) => { if (type === 'click') listeners.push(f); }};
  const window = {};
  vm.runInNewContext(section, {window, document, location: {pathname: '/c/chat-one'}, localStorage: {getItem: () => null, setItem() {}},
    setInterval() {}, setTimeout() {}});
  return {view: window.__earendelTranscript, state, group, step, html};
}

for (const level of ['normal', 'reasoning', 'detailed']) {
  test(`${level}: a streamed tool call starts closed, opens on a click, and stays as the person left it`, () => {
    const page = harness(level);
    // Open WebUI draws the group and its step open while the answer streams.
    const explored = page.group('m1-0-detail-group', true);
    const result = page.step('m1-0-tc', true, explored);
    page.state.groups.push(explored);
    page.state.steps.push(result);
    page.view.apply();
    assert.equal(explored.open(), false, 'the group starts closed');
    page.view.apply();
    assert.equal(explored.open(), false, 'and stays closed');
    explored.head.click();  // the person opens the group
    page.view.apply();
    assert.equal(explored.open(), true, 'the group the person opened stays open');
    assert.equal(result.open(), false, 'its step starts closed');
    result.head.click();  // the person opens the step
    page.view.apply();
    assert.equal(result.open(), true, 'the step the person opened stays open');
    // A re-render while streaming: the same step drawn again (open), and a second tool call (open).
    const again = page.step('m1-0-tc', true, explored);
    const second = page.step('m1-1-tc', true, explored);
    page.state.steps = [again, second];
    page.view.apply();
    assert.equal(again.open(), true, 'a re-render does not close the step the person opened');
    assert.equal(second.open(), false, 'nor open the others');
    again.head.click();  // the person closes it
    page.view.apply();
    assert.equal(again.open(), false, 'the step the person closed stays closed');
    const redrawn = page.step('m1-0-tc', true, explored);
    page.state.steps = [redrawn, second];
    page.view.apply();
    assert.equal(redrawn.open(), false, 'and a re-render does not open it again');
  });
}

// Native side panels (merge of codex/chat-panel): the conversation draws no tool block. Steps Open WebUI
// streams open are closed all the same; the group is kept open (its header hidden by the view's style)
// only so the reasoning inside it exists for the answer's one «Reasoning» switch.
for (const level of ['normal', 'reasoning', 'detailed']) {
  test(`${level} with native side panels: steps closed, group header and steps hidden`, () => {
    const page = harness(level);
    page.html['data-earendel-panels'] = 'right';
    const explored = page.group('m1-0-detail-group', false);
    const result = page.step('m1-0-tc', true, explored);
    page.state.groups.push(explored);
    page.state.steps.push(result);
    page.view.apply();
    assert.equal(explored.open(), true, 'the group holds the reasoning, so it is open');
    page.view.apply();  // the steps of a group exist in the page only once it is open: the next pass sees them
    assert.equal(result.open(), false, 'a step streamed open is closed');
    const redrawn = page.step('m1-0-tc', true, explored);
    page.state.steps = [redrawn];
    page.view.apply();
    assert.equal(redrawn.open(), false, 'a re-render does not open it');
    // The panel's details() opens a step's header with a click to read its text: the next passes keep it
    // open (hidden in the chat), so the text is there when read.
    redrawn.head.click();
    page.view.apply();
    page.view.apply();
    assert.equal(redrawn.open(), true, 'a step the panel opened to read stays open');
  });
}
