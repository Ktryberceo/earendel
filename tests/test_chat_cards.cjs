// chat-cards.js: which cards the chat on screen draws, the line that leads to another chat, and the
// keys that choose a question's option. The drawing itself is checked live (H-047, G-093…G-100).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');

function load() {
  const window = {};
  vm.runInNewContext(fs.readFileSync('packaging/chat-cards.js', 'utf8'), {window});
  const model = window.__earendelCardsModel;
  // Objects from the script's context compared as plain data.
  const plain = (value) => JSON.parse(JSON.stringify(value));
  return {model: (p, chat) => plain(model.model(p, chat)), elsewhereText: model.elsewhereText, keyChoice: model.keyChoice};
}

const words = {elsewhere: 'Arc aspetta una tua risposta in un’altra chat', elsewhereTitled: 'Arc aspetta una tua risposta in «{{title}}»', count: '({{count}} in attesa)'};
const payload = {
  cards: [
    {id: 'ask-1', kind: 'question', chat: 'c-1', buttons: ['Decidi tu', 'C a F', 'F a C']},
    {id: 'cmd-1', kind: 'command', chat: 'c-2', buttons: ['Nega', 'Consenti una volta']},
    {id: 'p1', kind: 'connector', chat: 'c-2', buttons: ['Nega', 'Consenti una volta']},
    {id: 'cmd-2', kind: 'command', buttons: ['Nega', 'Consenti una volta']},
  ],
  closed: [{id: 'ask-0', chat: 'c-1', badge: 'Hai scelto'}, {id: 'cmd-0', chat: 'c-2', badge: 'Negato'}],
  titles: {'c-2': 'Note riunione'},
};

test('the chat on screen draws its own cards and those with no chat; the others are counted', () => {
  const m = load().model(payload, 'c-1');
  assert.deepEqual(m.here.map((c) => c.id), ['ask-1', 'cmd-2']);
  assert.deepEqual(m.lines.map((l) => l.id), ['ask-0']);
  assert.deepEqual(m.elsewhere, {chat: 'c-2', count: 2, title: 'Note riunione'});
  const other = load().model(payload, 'c-2');
  assert.deepEqual(other.here.map((c) => c.id), ['cmd-1', 'p1', 'cmd-2']);
  assert.deepEqual(other.elsewhere, {chat: 'c-1', count: 1, title: ''});
});

test('no chat on screen (a new chat): every card with a chat waits behind the line', () => {
  const m = load().model(payload, null);
  assert.deepEqual(m.here.map((c) => c.id), ['cmd-2']);
  assert.deepEqual(m.lines, []);
  assert.equal(m.elsewhere.count, 3);
});

test('the line names the chat when its title is known, and counts more than one', () => {
  const { elsewhereText } = load();
  assert.equal(elsewhereText(words, {title: 'Note riunione', count: 2}), 'Arc aspetta una tua risposta in «Note riunione» (2 in attesa)');
  assert.equal(elsewhereText(words, {title: '', count: 1}), 'Arc aspetta una tua risposta in un’altra chat');
});

test('1, 2, 3 choose a question’s options; nothing else answers', () => {
  const { keyChoice } = load();
  const question = payload.cards[0];
  assert.equal(keyChoice(question, '1'), 1);
  assert.equal(keyChoice(question, '2'), 2);
  assert.equal(keyChoice(question, '3'), null, 'only two options');
  assert.equal(keyChoice(question, '0'), null, '«Decidi tu» has no number key');
  assert.equal(keyChoice(question, 'Enter'), null);
  assert.equal(keyChoice(payload.cards[1], '1'), null, 'an approval has no number keys');
});

test('the script never calls the host and answers only real clicks', () => {
  const source = fs.readFileSync('packaging/chat-cards.js', 'utf8');
  assert.ok(!source.includes('fetch('));
  assert.ok(!source.includes('XMLHttpRequest'));
  assert.ok(!source.includes('innerHTML'), 'text from the host is never parsed as HTML');
  assert.match(source, /function trusted\(event\) \{ return event && event\.isTrusted === true; \}/);
});

// Audit 2026-11-29: a slow or failed answer never leaves a dead card. The controls follow the app's
// word (state, error, ack), not a blind timer.
test('a card is off while its answer travels and comes back with what went wrong', () => {
  const window = {};
  vm.runInNewContext(fs.readFileSync('packaging/chat-cards.js', 'utf8'), {window});
  const {controls, CLICK_MS} = window.__earendelCardsModel;
  const words = {sending: 'Invio la risposta…', notTaken: 'La risposta non è arrivata all’app: rispondi di nuovo.'};
  const plain = (v) => JSON.parse(JSON.stringify(v));
  const card = {id: 'cmd-1'};
  assert.deepEqual(plain(controls(card, null, 0, words)), {disabled: false, text: '', tone: ''}, 'nothing sent');
  const click = {seq: 4, at: 1000};
  assert.equal(controls(card, click, 1500, words).disabled, true, 'clicked, not yet taken by the app');
  assert.equal(controls({...card, state: 'sending', ack: 4}, click, 60000, words).disabled, true, 'a slow host: off for as long as the app says it is sending, never re-enabled by a timer');
  const failed = plain(controls({...card, state: 'failed', error: 'Earendel non ha confermato la risposta', ack: 4}, click, 30000, words));
  assert.deepEqual(failed, {disabled: false, text: 'Earendel non ha confermato la risposta', tone: 'bad'}, 'the app says what went wrong and the card answers again');
  // An earlier failure, then a new click: off again until the app takes the new one.
  assert.equal(controls({...card, state: 'failed', error: 'x', ack: 4}, {seq: 5, at: 2000}, 2100, words).disabled, true);
  // The click never reached the app (no ack): back on after CLICK_MS, saying so.
  assert.deepEqual(plain(controls(card, click, 1000 + CLICK_MS + 1, words)), {disabled: false, text: words.notTaken, tone: 'bad'});
  // Review 2026-11-29: a card gone from the host's list, its answer being asked again by the app:
  // off, with the app's words, whatever click or timer the page has.
  const confirmingWords = {...words, confirming: 'Earendel non ha ancora confermato la risposta: la chiedo di nuovo…'};
  assert.deepEqual(plain(controls({...card, state: 'confirming', ack: 4}, click, 60000, confirmingWords)), {disabled: true, text: confirmingWords.confirming, tone: ''});
  assert.equal(controls({...card, state: 'confirming', ack: 2}, click, 1000 + CLICK_MS + 1, confirmingWords).text, confirmingWords.confirming, 'never «non è arrivata» on a card being confirmed');
  const source = fs.readFileSync('packaging/chat-cards.js', 'utf8');
  assert.ok(!/sentAt > 6000/.test(source), 'the blind 6 s timer is gone');
  assert.match(source, /message\.seq = clicks/, 'each click carries its number for the ack');
});
