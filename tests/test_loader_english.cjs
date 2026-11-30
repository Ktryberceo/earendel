// loader.js in English (docs/i18n.md): Earendel's own words on the chat page come from the table
// the app passes (window.__earendelEN, Resources/en.lproj/Loader.strings) when the chat is English,
// and stay the Italian written in the code when it is Italian or the table is missing.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const helper = source.slice(0, source.indexOf('// Puts Scarica next to a file'));
const usage = source.slice(source.indexOf('// The ⓘ under an answer'));
const table = JSON.parse(execFileSync('plutil', ['-convert', 'json', '-o', '-', 'packaging/en.lproj/Loader.strings']).toString());

function page(locale, withTable = true) {
  const window = withTable ? {__earendelEN: table} : {};
  const context = {window, localStorage: {getItem: (key) => (key === 'locale' ? locale : null)},
    document: {documentElement: null}, setTimeout, MutationObserver: undefined, setInterval() {}};
  vm.runInNewContext(helper, context);
  vm.runInNewContext(usage, context);
  return window;
}

test('the chat page speaks English when the chat is English', () => {
  const window = page('en-US');
  assert.equal(window.__earendelText('Scarica'), 'Download');
  assert.equal(window.__earendelText('Scarica {{name}}', {name: 'report.pdf'}), 'Download report.pdf');
  assert.equal(window.__earendelUsage.summary('total_duration: 6100000000\nprompt_eval_count: 1888\neval_count: 64\neval_duration: 3400000000'),
    'Answered in 6.1 s\nTokens: 1888 read, 64 written\nSpeed: 18.8 tokens per second');
});

test('Italian stays as written', () => {
  const window = page('it-IT');
  assert.equal(window.__earendelText('Scarica {{name}}', {name: 'report.pdf'}), 'Scarica report.pdf');
  assert.equal(window.__earendelUsage.summary('total_duration: 6100000000\nprompt_eval_count: 1888\neval_count: 64\neval_duration: 3400000000'),
    'Risposta in 6,1 s\nToken: 1888 letti, 64 scritti\nVelocità: 18,8 token al secondo');
});

test('without the table (the browser on 47322) the page keeps the Italian', () => {
  const window = page('en-US', false);
  assert.equal(window.__earendelText('Scarica'), 'Scarica');
});

test('every shipped chat template resolves in both languages with the supplied values', () => {
  const it = page('it-IT'), en = page('en-US');
  for (const [key, translation] of Object.entries(table)) {
    const values = Object.fromEntries(Array.from(key.matchAll(/{{(\w+)}}/g), ([, name]) => [name, 'test-' + name]));
    const filled = template => template.replace(/{{(\w+)}}/g, (_, name) => values[name]);
    assert.equal(it.__earendelText(key, values), filled(key), key);
    assert.equal(en.__earendelText(key, values), filled(translation), key);
  }
});

test('one token read or written uses the singular', () => {
  const usage = 'prompt_eval_count: 1\neval_count: 1';
  assert.equal(page('it-IT').__earendelUsage.summary(usage), 'Token: 1 letto, 1 scritto');
  assert.equal(page('en-US').__earendelUsage.summary(usage), 'Tokens: 1 read, 1 written');
});
