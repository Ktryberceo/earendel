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
