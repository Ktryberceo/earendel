// The counts in the pinned Open WebUI composer represent tool groups. Its buttons retain
// their actions and its numeric nodes remain owned by Svelte.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// The wrench counts');
const end = source.indexOf('// The composer\'s "+" menu', start);
assert.ok(start > 0 && end > start);

let expanded = 'false';
const count = {textContent: '1'};
const title = {nodeType: 3, nodeValue: ' Tools '};
const unrelated = {nodeType: 3, nodeValue: 'Models'};
let inserted = 0;
const attributes = {};
const events = {};
let tooltip;
const badge = {
  parentElement: {_tippy: {setContent(value) { tooltip = value; }}},
  addEventListener(event, callback) { events[event] = callback; },
  querySelector(selector) { return selector === 'span.text-sm' ? count : this.label; },
  insertBefore(label, anchor) { assert.equal(anchor, count); this.label = label; inserted++; },
  hasAttribute(name) { return name in attributes; },
  setAttribute(name, value) { attributes[name] = value; }
};
let observe;
const dom = {
  on(callback) { observe = callback; },
  within(nodes, selector) { return selector.includes('#message-input-container') ? [badge] : [{previousSibling: title}, {previousSibling: unrelated}]; }
};
const document = {
  documentElement: {},
  createElement() { return {setAttribute() {}}; },
  getElementById() { return {closest() { return {getAttribute() { return expanded; }}; }}; }
};
vm.runInNewContext(source.slice(start, end), {window: {__earendelDom: dom, __earendelText: t => t}, document});
assert.equal(badge.label, undefined, 'the toolbar only shows the wrench and count');
assert.equal(attributes['aria-describedby'], count.id);
assert.equal(count.hidden, true);
events.pointerenter();
assert.equal(tooltip, 'Gruppi attivi nella chat');
assert.equal(title.nodeValue.trim(), 'Tools');
expanded = 'true';
observe([]);
observe([]);
assert.equal(inserted, 0);
assert.equal(title.nodeValue.trim(), 'Gruppi disponibili nella chat');
assert.equal(unrelated.nodeValue, 'Models');
count.textContent = '2';
observe([]);
assert.equal(count.textContent, '2');
console.log('ok');
