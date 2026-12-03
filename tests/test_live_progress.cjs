// loader.js, native side panels: a running answer is alive in the conversation (founder, 2026-11-30:
// «ma ora non vediamo proprio più niente in chat, neanche il pensiero in breve, quanto tempo è
// trascorso?»). Live on 46b36dc3 a job 1 min 16 s into its brief showed an empty message: cb13b9bd hid
// the host's italic status line and the reasoning, and 63b2e872 hid that line also before any tool block.
// Now, second by second: one live line with what Arc does and the time since the request; the reasoning
// as one closed line whose header follows the latest thought; the steps as the host's closed grey
// lines; and when the delivery replaces the live view, nothing of the live part is left.
// The fixture is Open WebUI 0.11.4's markup (ResponseMessage.svelte: #message-<id> > … > .chat-assistant
// > #response-content-container; Collapsible.svelte: a holder with a header button[aria-expanded] and,
// only while open, its content; a running reasoning's header carries the .shimmer class).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const stackCode = source.slice(source.indexOf('// Status stack above the composer'), source.indexOf('// Avatars in the chat'));
const transcriptCode = source.slice(source.indexOf('// Transcript view (founder request 14'), source.indexOf('// Native right panels: Open WebUI'));
const panelCode = source.slice(source.indexOf('// Native right panels: Open WebUI'), source.indexOf('// End native right panels.'));

class El {
  constructor(tag, attrs = {}, children = []) {
    this.tagName = tag.toUpperCase();
    this.attrs = {...attrs};
    this.children = [];
    this.parentElement = null;
    this.text = '';
    this.listeners = {};
    this.style = {};
    this.classList = {
      contains: (c) => this.classes().includes(c),
      add: (c) => { if (!this.classes().includes(c)) this.attrs.class = [...this.classes(), c].join(' '); },
      remove: (c) => { this.attrs.class = this.classes().filter((x) => x !== c).join(' '); },
      toggle: (c, on) => (on ? this.classList.add(c) : this.classList.remove(c)),
    };
    children.forEach((c) => this.appendChild(c));
  }
  classes() { return String(this.attrs.class || '').split(/\s+/).filter(Boolean); }
  get nodeType() { return 1; }
  get childNodes() { return (this.text ? [{nodeType: 3, nodeValue: this.text}] : []).concat(this.children); }
  get id() { return this.attrs.id || ''; }
  set id(v) { this.attrs.id = v; }
  get className() { return this.attrs.class || ''; }
  set className(v) { this.attrs.class = v; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return k in this.attrs; }
  addEventListener(name, f) { this.listeners[name] = f; }
  click() { if (this.listeners.click) this.listeners.click({preventDefault() {}}); if (this.onclick) this.onclick(); }
  appendChild(c) { if (c.parentElement) c.remove(); c.parentElement = this; this.children.push(c); return c; }
  prepend(c) { if (c.parentElement) c.remove(); c.parentElement = this; this.children.unshift(c); }
  before(c) { if (c.parentElement) c.remove(); const l = this.parentElement.children; l.splice(l.indexOf(this), 0, c); c.parentElement = this.parentElement; }
  insertBefore(c, ref) { if (c.parentElement) c.remove(); const l = this.children; l.splice(ref ? l.indexOf(ref) : l.length, 0, c); c.parentElement = this; return c; }
  replaceWith(n) { this.before(n); this.remove(); }
  get isConnected() { return !!this.parentElement; }
  remove() { if (!this.parentElement) return; const l = this.parentElement.children; l.splice(l.indexOf(this), 1); this.parentElement = null; }
  get textContent() { return this.text + this.children.map((c) => c.textContent).join(''); }
  set textContent(v) { this.text = v; this.children = []; }
  get nextElementSibling() { const l = this.parentElement ? this.parentElement.children : []; return l[l.indexOf(this) + 1] || null; }
  matches(sel) { return sel.split(',').some((one) => matchOne(this, one.trim())); }
  closest(sel) { for (let n = this; n; n = n.parentElement) if (n.matches(sel)) return n; return null; }
  querySelectorAll(sel) { const out = []; const walk = (n) => n.children.forEach((c) => { if (c.matches(sel)) out.push(c); walk(c); }); walk(this); return out; }
  querySelector(sel) {
    if (sel.startsWith(':scope > ')) return this.children.find((c) => c.matches(sel.replace(/:scope > /g, ''))) || null;
    return this.querySelectorAll(sel)[0] || null;
  }
}
// A compound selector: tag, #id, .class, [attr], [attr^='v'], [attr$='v'], [attr=v], :only-child, :not(…).
function simple(el, sel) {
  let rest = sel.trim();
  const tag = /^[a-z]\w*/i.exec(rest);
  if (tag) { if (el.tagName !== tag[0].toUpperCase()) return false; rest = rest.slice(tag[0].length); }
  while (rest) {
    let m;
    if ((m = /^#([\w-]+)/.exec(rest))) { if (el.id !== m[1]) return false; }
    else if ((m = /^\.([\w-]+)/.exec(rest))) { if (!el.classList.contains(m[1])) return false; }
    else if ((m = /^\[([\w-]+)(?:([\^$]?=)'?([^'\]]*)'?)?\]/.exec(rest))) {
      const value = el.getAttribute(m[1]);
      if (value === null) return false;
      if (m[2] === '=' && value !== m[3]) return false;
      if (m[2] === '^=' && !value.startsWith(m[3])) return false;
      if (m[2] === '$=' && !value.endsWith(m[3])) return false;
    } else if ((m = /^:only-child/.exec(rest))) { if (!el.parentElement || el.parentElement.children.length !== 1) return false; }
    else if ((m = /^:not\(([^)]*\]?)\)/.exec(rest))) { if (simple(el, m[1])) return false; }
    else throw new Error('selector not in the fake DOM: ' + sel);
    rest = rest.slice(m[0].length);
  }
  return true;
}
function matchOne(el, sel) {
  const parts = sel.split(/\s*>\s*/);
  if (parts.length === 2) return simple(el, parts[1]) && !!el.parentElement && simple(el.parentElement, parts[0]);
  return simple(el, sel);
}
const textEl = (tag, text, attrs) => { const e = new El(tag, attrs); e.text = text; return e; };

// Open WebUI's Collapsible: the header button toggles; the content is in the page only while open.
function collapsible(title, content, {running = false} = {}) {
  const holder = new El('div', {class: 'w-full'});
  const button = new El('button', {'aria-expanded': 'false'}, [textEl('span', title, running ? {class: 'shimmer'} : {})]);
  let body = null;
  button.onclick = () => {
    const open = button.getAttribute('aria-expanded') !== 'true';
    button.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) {
      const paragraphs = String(content()).split(/\n\n/).map((part) => textEl('p', part, {dir: 'auto'}));
      body = new El('div', {}, [new El('blockquote', {}, paragraphs)]);
      holder.appendChild(body);
    } else if (body) { body.remove(); body = null; }
  };
  holder.appendChild(button);
  return {holder, button};
}

function world(language) {
  let now = 1_000_000;
  const html = new El('html', {'data-earendel-panels': 'right'});
  const composerParent = new El('form');
  const composer = composerParent.appendChild(new El('div', {id: 'message-input-container'}));
  const content = new El('div', {id: 'response-content-container'});
  const chat = new El('div', {class: 'chat-assistant w-full'}, [new El('div', {}, [content])]);
  const message = new El('div', {id: 'message-m1'}, [new El('div', {}, [chat])]);
  const root = new El('div', {id: 'messages-container'}, [message]);
  const english = language === 'en';
  // The app's own English table (Resources/en.lproj/Loader.strings), as it passes it to the page.
  const EN = JSON.parse(require('node:child_process').execFileSync('plutil', ['-convert', 'json', '-o', '-', 'packaging/en.lproj/Loader.strings']).toString());
  const window = {__earendelText: (text, values) => String(english && EN[text] ? EN[text] : text).replace(/\{\{(\w+)\}\}/g, (m, k) => (values && k in values ? String(values[k]) : m))};
  let answer = null;
  const timers = [];
  const listeners = {};
  const document = {
    readyState: 'loading', documentElement: html, head: new El('head'),
    createElement: (t) => new El(t), createElementNS: (_n, t) => new El(t),
    addEventListener(name, f) { (listeners[name] = listeners[name] || []).push(f); },
    getElementById: (id) => (id === 'message-input-container' ? composer : id === 'messages-container' ? root : id === message.id ? message
      : id === 'earendel-stack' ? composerParent.children.find((c) => c.id === 'earendel-stack') || null : null),
  };
  const Clock = class extends Date {};
  Clock.now = () => now;
  const context = {window, document, Date: Clock, Node: {DOCUMENT_POSITION_PRECEDING: 2}, URL, Array, JSON, String, Object, Math, Number,
    location: {pathname: '/c/chat-1'}, localStorage: {getItem: () => null, setItem() {}},
    fetch: async () => (answer ? {ok: true, json: async () => answer} : {ok: false}),
    setInterval: (f) => timers.push(f), setTimeout: (f) => f(), clearTimeout() {}, AbortController: undefined};
  vm.runInNewContext(stackCode, context);
  vm.runInNewContext(transcriptCode, context);
  vm.runInNewContext(panelCode, context);
  const poll = async (data) => { answer = data; timers[0](); for (let i = 0; i < 5; i++) await new Promise(setImmediate); };
  const scan = () => window.__earendelTranscript.apply('chat-1');
  const live = () => chat.querySelector('.earendel-live-line');
  const lineText = () => live() && live().children[1].textContent;
  const stackText = () => { const box = document.getElementById('earendel-stack'); return box ? box.textContent : null; };
  // The person's click: the page's capture listeners see it before the header's own handler.
  const personClick = (el) => { (listeners.click || []).forEach((f) => f({target: el})); el.click(); };
  return {window, root, message, chat, content, scan, poll, live, lineText, stackText, personClick, tick: (ms) => { now += ms; }};
}

for (const [language, words] of [
  ['en', {thinking: 'Thinking…', reading: 'Reading the request…', writing: 'Writing main.py…', running: 'Thinking', done: 'Thought for 12 seconds',
          first: 'I need a parser for the arguments.', second: 'Then main.py prints the totals.', steps: 'Ran 3 commands', job: 'What Arc did · 4 steps · 1 min 20 s',
          plan: 'Plan · 0 of 2 done', tools: '2 steps'}],
  ['it', {thinking: 'Sto pensando…', reading: 'Leggo la richiesta…', writing: 'Scrivo main.py…', running: 'Sto pensando', done: 'Pensiero per 12 secondi',
          first: 'Mi serve un parser per gli argomenti.', second: 'Poi main.py stampa i totali.', steps: 'Ha eseguito 3 comandi', job: 'Cosa ha fatto Arc · 4 passi · 1 min 20 s',
          plan: 'Piano · 0 di 2 fatti', tools: '2 passi'}],
]) {
  test(`${language}: a running job's message is alive from the first seconds, and only the delivery stays`, async () => {
    const w = world(language);
    // Second 3: nothing from the host in the message yet, the stack's first answer has no step.
    await w.poll({active: true, plan: [], elapsed_ms: 3000});
    w.scan();
    assert.equal(w.lineText(), `${words.thinking} · 3 s`, 'never empty: thinking, with the clock');
    assert.equal(w.live().getAttribute('href'), '/earendel/open-agents?chat=chat-1', 'one click opens the chat\'s activity');
    assert.equal(w.content.nextElementSibling, w.live(), 'under what the answer shows so far');
    assert.equal(w.stackText(), w.lineText(), 'the line above the composer says the same');
    // The clock ticks every second between polls, on the turn's own start.
    w.tick(2000);
    w.scan();
    assert.equal(w.lineText(), `${words.thinking} · 5 s`);
    // The host says what happens now, in the request's language (handle.rs now_text).
    await w.poll({active: true, step: words.reading, plan: [], elapsed_ms: 76000});
    w.scan();
    assert.equal(w.lineText(), `${words.reading} · 1 min 16 s`);
    assert.equal(w.stackText(), w.lineText());

    // The plan's checklist stays in sight while Arc works (live.rs plan_block: bold title, then the list).
    const plan = w.content.appendChild(new El('p', {dir: 'auto'}, [textEl('strong', words.plan)]));
    const checklist = w.content.appendChild(new El('ul', {}, [textEl('li', '▸ main.py'), textEl('li', '○ tests')]));
    w.scan();
    assert.ok(!plan.classList.contains('earendel-activity-block') && !checklist.classList.contains('earendel-activity-block'), 'the task list is shown');

    // The model's reasoning streams in: one closed line whose header is the latest thought.
    let reasoning = words.first;
    const thought = collapsible(`${words.running}...`, () => reasoning, {running: true});
    w.content.appendChild(thought.holder);
    w.scan();
    const head = w.message.querySelector('.earendel-thought');
    assert.ok(head, 'a reasoning line');
    assert.equal(head.getAttribute('aria-expanded'), 'false', 'closed by default');
    assert.ok(!thought.holder.classList.contains('earendel-reasoning-open'), 'its text is out of sight');
    assert.equal(thought.button.getAttribute('aria-expanded'), 'true', 'Open WebUI keeps the text in the page');
    assert.equal(head.children[0].textContent, words.first);
    reasoning = `${words.first}\n\n${words.second}`;
    thought.button.onclick(); thought.button.onclick();  // Open WebUI draws the block again with more text
    w.scan();
    assert.equal(head.children[0].textContent, words.second, 'the header follows the latest thought');
    reasoning = `${words.first}\n\n${'parse the arguments and then '.repeat(6)}write the totals`;
    thought.button.onclick(); thought.button.onclick();
    w.scan();
    assert.ok(head.children[0].textContent.startsWith('…') && head.children[0].textContent.endsWith('write the totals'), 'a long thought shows its newest words');
    assert.ok(head.children[0].textContent.length <= 97);
    reasoning = `${words.first}\n\n${words.second}`;
    thought.button.onclick(); thought.button.onclick();
    w.scan();
    head.click();
    assert.ok(thought.holder.classList.contains('earendel-reasoning-open'), 'a click shows the reasoning');
    head.click();
    assert.ok(!thought.holder.classList.contains('earendel-reasoning-open'));

    // A step done: the host's closed grey line stays in the conversation, as written.
    const steps = collapsible(words.steps, () => '$ pytest');
    w.content.appendChild(steps.holder);
    const note = language === 'en' ? 'I found the parser. I will add the tests.' : 'Ho trovato il parser. Aggiungo i test.';
    const paragraph = w.content.appendChild(textEl('p', note, {dir: 'auto'}));
    const nextSteps = collapsible(words.steps, () => '$ npm test');
    w.content.appendChild(nextSteps.holder);
    // Done thinking: the header says how long.
    thought.button.children[0].text = words.done;
    thought.button.children[0].attrs.class = '';
    await w.poll({active: true, step: words.writing, plan: [], elapsed_ms: 80000});
    w.scan();
    assert.equal(head.children[0].textContent, words.done);
    assert.equal(steps.holder.nextElementSibling, paragraph);
    assert.equal(paragraph.nextElementSibling, nextSteps.holder);
    assert.equal(paragraph.textContent, note);
    assert.ok(!paragraph.hidden && !paragraph.classList.contains('earendel-activity-block'));
    assert.ok(!steps.holder.classList.contains('earendel-activity-block') && steps.button.getAttribute('aria-expanded') === 'false', 'a closed grey line in sight');
    assert.equal(w.lineText(), `${words.writing} · 1 min 20 s`);
    assert.equal(w.message.querySelectorAll('.earendel-live-line').length, 1, 'one live line, however often the page is scanned');

    // The delivery replaces the live view (developer_runtime/answer.rs): result first, then the closed line.
    w.content.children.slice().forEach((c) => c.remove());
    w.content.appendChild(textEl('p', 'main.py adds the numbers in a CSV.'));
    const record = collapsible(words.job, () => note);
    w.content.appendChild(record.holder);
    w.scan();
    assert.equal(w.live(), null, 'the live line goes with the delivery');
    assert.ok(!w.content.textContent.includes(note), 'only the delivery is visible');
    const details = await w.window.__earendelPanelTranscript.details(w.message.id, 'chat-1');
    assert.ok(details.includes(note), 'the native activity panel reads the note from the job record');
    assert.equal(w.message.querySelector('.earendel-thought'), null, 'nothing of the live part is left');
    await w.poll({active: false});
    w.scan();
    assert.equal(w.live(), null);
    assert.equal(w.stackText(), null);
  });

  test(`${language}: a step group starts closed and stays so, even in a slot Open WebUI reused from a thought`, async () => {
    const w = world(language);
    await w.poll({active: true, step: words.thinking, plan: [], elapsed_ms: 1000});
    // Open WebUI keys a message's blocks by position: one Collapsible is a thought while the model thinks,
    // then holds a step group when the live view is written again (live, A-en-dark-3-steps.png).
    const block = collapsible(words.steps, () => '$ ls');
    w.content.appendChild(block.holder);
    w.scan();
    assert.equal(block.button.getAttribute('aria-expanded'), 'false', 'a step group, closed');
    block.button.children[0].text = `${words.running}...`;
    block.button.children[0].attrs.class = 'shimmer';
    w.scan();
    assert.equal(block.button.getAttribute('aria-expanded'), 'true', 'a running thought is kept in the page');
    block.button.children[0].text = words.steps;
    block.button.children[0].attrs.class = '';
    w.scan();
    w.scan();
    assert.equal(block.button.getAttribute('aria-expanded'), 'false', 'the step group is closed');
    assert.equal(w.message.querySelector('.earendel-thought'), null, 'no line of the old thought is left above it');
    // The person opens it: it stays open across passes; closes it: it stays closed.
    w.personClick(block.button);
    w.scan();
    w.scan();
    assert.equal(block.button.getAttribute('aria-expanded'), 'true', 'a group the person opened stays open');
    w.personClick(block.button);
    w.scan();
    assert.equal(block.button.getAttribute('aria-expanded'), 'false');
    // A group Open WebUI draws open by itself is closed again.
    const other = collapsible(words.steps, () => '$ ls');
    w.content.appendChild(other.holder);
    other.button.click();
    w.scan();
    assert.equal(other.button.getAttribute('aria-expanded'), 'false', 'every group starts closed');
  });

  test(`${language}: a chat answer's tool calls drawn from structured output are steps too, closed`, async () => {
    const w = world(language);
    await w.poll({active: true, step: words.thinking, plan: [], elapsed_ms: 1000});
    // Open WebUI 0.11.4 draws an answer with `output` items through StructuredOutputRenderer: a tool call
    // is ToolCallDisplay with the id «…-tool-call», not «…-tc» (live 2026-11-30: the search JSON and the
    // whole fetched page, 22,841 characters, stayed open above the answer).
    const call = (id, open) => {
      const head = new El('div', {role: 'button'});
      const step = new El('div', {id}, [head]);
      let box = open ? step.appendChild(new El('div', {class: 'border rounded-2xl my-1.5 p-2.5 space-y-2'}, [textEl('pre', '{"title": "Download Python"}')])) : null;
      head.onclick = () => { if (box) { box.remove(); box = null; } else box = step.appendChild(new El('div', {class: 'border rounded-2xl my-1.5 p-2.5 space-y-2'})); };
      return step;
    };
    const first = w.content.appendChild(call('chat-1-m1-fc_1-tool-call', true));
    w.content.appendChild(call('chat-1-m1-fc_2-tool-call', false));
    w.scan();
    assert.equal(first.querySelector('.rounded-2xl'), null, 'no tool output is open by default');
    const steps = w.chat.querySelector('.earendel-history-link');
    assert.ok(steps && !steps.hidden, 'counted on the steps line');
    assert.equal(steps.textContent, words.tools);
  });

  test(`${language}: the words the page writes follow the turn's language, not the app's`, async () => {
    const w = world(language);
    // The host names the turn's language (its request's) in the stack: the other one than the app's.
    const english = language !== 'en';
    await w.poll({active: true, step: english ? 'Thinking…' : 'Sto pensando…', plan: [], elapsed_ms: 1000, english});
    const thought = collapsible(`${words.running}...`, () => '', {running: true});
    w.content.appendChild(thought.holder);
    w.scan();
    const head = w.message.querySelector('.earendel-thought');
    assert.equal(head.children[0].textContent, english ? 'Thinking…' : 'Sto pensando…');
    thought.button.children[0].text = language === 'en' ? 'Thought for 12 seconds' : 'Pensiero per 12 secondi';
    thought.button.children[0].attrs.class = '';
    w.scan();
    assert.equal(head.children[0].textContent, english ? 'Thought for 12 seconds' : 'Pensiero per 12 secondi');
    w.content.appendChild(new El('div', {id: 'm1-0-tc'}, [new El('div', {role: 'button'})]));
    w.content.appendChild(new El('div', {id: 'm1-1-tc'}, [new El('div', {role: 'button'})]));
    w.scan();
    assert.equal(w.chat.querySelector('.earendel-history-link').textContent, english ? '2 steps' : '2 passi');
  });

  test(`${language}: a long plain chat answer has the live line and its reasoning line too`, async () => {
    const w = world(language);
    await w.poll({active: true, step: words.thinking, plan: [], elapsed_ms: 1000});
    let reasoning = words.first;
    const thought = collapsible(`${words.running}...`, () => reasoning, {running: true});
    w.content.appendChild(thought.holder);
    w.scan();
    assert.equal(w.lineText(), `${words.thinking} · 1 s`);
    assert.equal(w.message.querySelector('.earendel-thought').children[0].textContent, words.first);
    // Two tool calls of the chat (Open WebUI's blocks, out of the conversation): one closed line counts them.
    w.content.appendChild(new El('div', {id: 'm1-0-tc'}, [new El('div', {role: 'button'})]));
    w.content.appendChild(new El('div', {id: 'm1-1-tc'}, [new El('div', {role: 'button'})]));
    w.scan();
    const steps = w.chat.querySelector('.earendel-history-link');
    assert.ok(steps && !steps.hidden, 'a steps line while the answer runs');
    assert.equal(steps.textContent, words.tools);
    assert.equal(steps.nextElementSibling, w.live(), 'right above the live line');
    // The answer's text arrives; one missed poll keeps the line, a stack silent for longer does not.
    w.content.appendChild(textEl('p', 'The answer, as it arrives.'));
    w.tick(4500);
    w.scan();
    assert.ok(w.live(), 'one slow poll never blanks the line');
    w.tick(2500);
    w.scan();
    assert.equal(w.live(), null, 'a stack not heard from for seconds never leaves the line under a finished answer');
  });
}

// ToolCallDisplay.svelte's narrow-screen name, input key/value rows, output pre and shimmer.
function chatCall(id, name, args, output, running = false) {
  const title = new El('div', {class:'line-clamp-1'}, [textEl('span', name), textEl('span', 'View Result from ' + name)]);
  const head = new El('div', {role:'button'}, [new El('div', {class:running ? 'shimmer' : ''}, [title])]);
  const step = new El('div', {id}, [head]);
  head.onclick = () => {
    const old = step.querySelector('.rounded-2xl');
    if (old) { old.remove(); return; }
    const rows = Object.entries(args).map(([k,v]) => new El('div', {class:'flex gap-2 text-xs'}, [textEl('span', k), textEl('span', v)]));
    step.appendChild(new El('div', {}, [new El('div', {class:'rounded-2xl space-y-2'}, [
      new El('div', {}, [textEl('div', 'Input'), new El('div', {}, rows)]),
      new El('div', {}, [textEl('div', 'Output'), textEl('pre', output)]),
    ])]));
  };
  return step;
}

for (const english of [true, false]) {
  test('plain chat groups in the request language, including after completion: ' + english, async () => {
    const w = world(english ? 'it' : 'en');
    await w.poll({active:true, english, message_id:'m1', elapsed_ms:1000, plan:[]});
    const opener = new El('div', {role:'button', 'aria-label':'Toggle details', 'aria-expanded':'false'});
    const frame = w.content.appendChild(new El('div', {id:'m1-detail-group-0'}, [new El('div', {}, [opener])]));
    const group = new El('div');
    opener.onclick = () => {
      if (group.parentElement) group.remove(); else frame.appendChild(group);
      opener.setAttribute('aria-expanded', String(!!group.parentElement));
    };
    const calls = [
      ['search_web', {query:'pasta'}, 'found'],
      ['search_web', {query:'bread'}, 'more'],
      ['fetch_url', {url:'https://python.org/docs'}, '<script>literal output</script>'],
      ['write_file', {path:'notes.txt'}, JSON.stringify({ok:true, operation:'write_file', file:{id:'n1',name:'notes.txt'}})],
      ['search_document', {text:'total'}, '{"files":[{"name":"budget.xlsx"}]}'],
      ['query_table', {sql:'SELECT 1'}, '1'],
      ['search_web', {query:'rice'}, ''],
    ];
    calls.forEach(([name,args,out], i) => group.appendChild(chatCall('m1-'+i+'-tool-call', name, args, out, i === 6)));
    const titles = () => w.message.querySelectorAll('.earendel-chat-tools').map(e => e.querySelector('summary').textContent);
    const expected = english ? ['Searched the web twice','Read python.org','Wrote notes.txt','Read the attached budget.xlsx','Queried the table','Searching the web for rice…']
      : ['Ha cercato 2 volte sul web','Ha letto python.org','Ha scritto notes.txt','Ha letto l’allegato budget.xlsx','Ha interrogato la tabella','Cerco sul web rice…'];
    w.scan(); w.scan(); w.scan();
    assert.deepEqual(titles(), expected);
    assert.ok(w.lineText().startsWith(expected[5]));
    assert.equal(w.stackText(), w.lineText());
    const lines = w.message.querySelectorAll('.earendel-chat-tools');
    assert.ok(lines.every(e => !e.open));
    assert.equal(w.message.querySelector('.earendel-history-link'), null);
    lines[1].open = true;
    w.scan();
    assert.match(lines[1].querySelector('pre').textContent, /https:\/\/python.org\/docs/);
    assert.match(lines[1].querySelector('pre').textContent, /<script>literal output<\/script>/);
    lines[1].open = false;
    group.querySelector("[id='m1-6-tool-call']").replaceWith(chatCall('m1-6-tool-call', 'search_web', {query:'rice'}, 'done'));
    await w.poll({active:false});
    w.scan(); w.scan();
    assert.deepEqual(titles(), [...expected.slice(0,5), english ? 'Searched the web for rice' : 'Ha cercato sul web rice']);
    assert.ok(w.message.querySelectorAll('.earendel-chat-tools').every(e => !e.open));
  });
}

test('write summary counts delivered files; the disclosure keeps failed and repeated calls', async () => {
  const w = world('it');
  await w.poll({active:true, english:false, message_id:'m1', elapsed_ms:1000, plan:[]});
  const write = (i, name, output) => w.content.appendChild(chatCall('m1-'+i+'-tc','write_file',{path:name},output));
  const result = (id, name) => JSON.stringify({ok:true,operation:'write_file',file:{id,name}});
  const wrap = text => JSON.stringify([{type:'input_text',text}]);
  const error = 'I did not create the file: the complete content is missing.';
  function summary() {
    w.scan(); w.scan();
    return w.message.querySelector('.earendel-chat-tools').querySelector('summary').textContent;
  }
  write(1,'scarto.txt',wrap(error));
  assert.equal(summary(),'Tentativo di scrittura');
  write(2,'nota.txt',wrap(result('id-1','nota.txt')));
  assert.equal(summary(),'Ha scritto nota.txt');
  write(3,'nota.txt',result('id-1','nota.txt'));
  assert.equal(summary(),'Ha scritto nota.txt');
  write(4,'dati.csv',result('id-2','dati.csv'));
  assert.equal(summary(),'Ha scritto 2 file');
  const row = w.message.querySelector('.earendel-chat-tools');
  row.open = true;
  w.scan();
  const trace = row.querySelector('pre').textContent;
  assert.ok(trace.includes(error));
  assert.equal(trace.split('Ingresso\n').length - 1,4);
});

test('prose separates two reads; filenames come from view_file output; a later turn keeps their language', async () => {
  const w = world('en');
  await w.poll({active:true, english:false, message_id:'m1', elapsed_ms:1000, plan:[]});
  const read = id => chatCall(id, 'view_file', {file_id:'opaque'}, '{"filename":"budget.xlsx","content":"private figures"}');
  w.content.appendChild(read('m1-0-tc'));
  w.content.appendChild(textEl('p', 'Reading again.'));
  w.content.appendChild(read('m1-1-tc'));
  const thought = collapsible('Thought for 12 seconds', () => '');
  w.content.appendChild(thought.holder);
  w.scan(); w.scan();
  await w.poll({active:true, english:true, message_id:'m2', elapsed_ms:1000, plan:[]});
  w.scan();
  assert.equal(w.lineText(), null);
  const rows = w.message.querySelectorAll('.earendel-chat-tools');
  assert.equal(rows.length, 2);
  assert.ok(rows.every(row => !row.open && row.querySelector('summary').textContent === 'Ha letto l’allegato budget.xlsx'));
  assert.equal(w.message.querySelector('.earendel-thought').children[0].textContent, 'Pensiero per 12 secondi');
});

for (const language of ['en', 'it']) {
  test(language + ': structured chat reasoning interrupted by a search has a single folded timed disclosure', async () => {
    const w = world(language);
    const token = (text, duration, done) => ({text, attributes:{type:'reasoning', duration, done}});
    const call = {attributes:{type:'tool_calls'}};
    const items = [{type:'detail_group', id:'detail-group-0', tokens:[token('First thought.', '7', 'true'), call,
      token('Check the result.', '', 'false')]}];
    const render = items => {
      const display = vm.runInNewContext(fs.readFileSync('scripts/chat_reasoning.js', 'utf8') + '\nearendelChatDisplay');
      const shown = display(items);
      w.content.textContent = '';
      for (const item of shown) for (const detail of item.tokens || [item.token]) {
        if (detail === call) { w.content.appendChild(new El('div', {id:'m1-detail-group-0-1-tool-call'}, [new El('div', {role:'button'})])); continue; }
        const {duration, done} = detail.attributes;
        const title = detail.attributes.type !== 'reasoning' ? detail.summary : done === 'false' ? 'Thinking...' : duration ? 'Thought for ' + duration + ' seconds' : 'Thought';
        const block = collapsible(title, () => detail.text, {running:done === 'false'});
        block.button.click();
        w.content.appendChild(block.holder);
      }
      w.scan(); w.scan();
      return w.content.querySelectorAll('.earendel-thought');
    };
    await w.poll({active:true, english:language === 'en', message_id:'m1', elapsed_ms:1000, plan:[]});
    let heads = render(items);
    assert.equal(heads.length, 1);
    assert.equal(heads[0].children[0].textContent, 'Check the result.');
    items[0].tokens[2] = token('Check the result.', '5', 'true');
    await w.poll({active:false});
    heads = render(items);
    assert.equal(heads.length, 1);
    assert.equal(heads[0].children[0].textContent, language === 'en' ? 'Thought for 12 seconds' : 'Pensiero per 12 secondi');
    assert.equal(w.content.querySelector('blockquote'), null);
    heads[0].click();
    assert.match(w.content.querySelector('blockquote').textContent, /First thought.*Check the result/);
    assert.equal(w.chat.querySelector('.earendel-history-link'), null);
    // Reading an older saved chat: Open WebUI omitted pre-tool durations. Retain the measured lower bound.
    items[0].tokens[0] = token('First thought.', '', 'true');
    heads = render(items);
    assert.equal(heads[0].children[0].textContent, language === 'en' ? 'Thought for at least 5 seconds' : 'Pensiero per almeno 5 secondi');

  });
}
