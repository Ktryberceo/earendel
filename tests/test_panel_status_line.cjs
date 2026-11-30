// loader.js, native side panels: the host's status line written in italics in a live answer is activity,
// hidden from the quiet chat when it is what the status stack says now. The two are computed at
// different moments and carry clocks («Installing express… 2 min», main 1d2acbfe), so an exact match
// left the line in the chat whenever a second had passed between them.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const section = source.slice(source.indexOf('// Native right panels: Open WebUI'), source.indexOf('// End native right panels.'));

const window = {};
vm.runInNewContext(section, {window, document: {}});
const {isStatus} = window.__earendelPanelTranscript;

test('the italic status matches the stack whatever its clocks say', () => {
  const data = {step: 'Installing express… 2 min', detail: 'Installing express… 2 min · Data received 1.200 B'};
  assert.equal(isStatus('Installing express… 3 min', data), true, 'the tool in flight, a minute later');
  assert.equal(isStatus('Installing express… 3 min · Data received 4.800 B', data), true, 'the whole line, later');
  assert.equal(isStatus('Writing index.html… 4 s', {step: 'Writing index.html… 3 s', detail: ''}), true);
});

test('a delivery in italics is not taken for the status', () => {
  const data = {step: 'Installing express… 2 min', detail: 'Installing express… 2 min'};
  assert.equal(isStatus('The server listens on port 3000.', data), false);
  assert.equal(isStatus('Installing react… 2 min', data), false, 'another subject is another line');
  assert.equal(isStatus('', data), false);
  assert.equal(isStatus('Installing express… 2 min', null), false, 'no stack, nothing is hidden');
});
