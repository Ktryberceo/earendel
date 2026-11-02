// The composer's "+" menu (packaging/loader.js, final26): Open WebUI's items that cannot work in the
// app or duplicate another are hidden, the rest are named for what they do. Built here as Open WebUI
// 0.11.4 builds them: an item div with the h-[1.6875rem] class, an icon, the label as text.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// The composer\'s "+" menu');
assert.ok(start > 0, 'the section exists');
const code = source.slice(start);
assert.doesNotMatch(code, /innerHTML/, 'labels are text, never markup');

const text = (value) => ({nodeType: 3, nodeValue: value, childNodes: []});
const element = (children) => ({nodeType: 1, childNodes: children, style: {}, attributes: {}, setAttribute(k, v) { this.attributes[k] = v; }});
const item = (label) => element([element([]), element([text(label)])]);
const labels = ['Carica File', 'Capture', 'Allega pagina web', 'Allega file', 'Allega note', 'Allega conoscenza', 'Riferimenti chat'];
const items = labels.map(item);
const document = {documentElement: {}, querySelectorAll: (selector) => (selector === '[class*="h-[1.6875rem]"]' ? items : [])};
const context = {document, setInterval() {}, setTimeout, window: {}};
vm.runInNewContext(code, context);
context.window.__earendelInputMenu.tidy(document);

const shown = items.filter((i) => i.style.display !== 'none').map((i) => i.childNodes[1].childNodes[0].nodeValue);
assert.deepEqual(shown, ['Allega un file dal Mac', 'Allega una pagina web (indirizzo)', "Allega un'altra chat"]);
for (const hidden of items.filter((i) => i.style.display === 'none')) assert.equal(hidden.attributes['aria-hidden'], 'true');
const names = new Set(shown);
assert.equal(names.size, shown.length, 'no two items alike');
// English labels too, and a second pass changes nothing.
const english = ['Upload Files', 'Capture', 'Attach Webpage', 'Attach Files', 'Attach Notes', 'Attach Knowledge', 'Reference Chats'].map(item);
items.splice(0, items.length, ...english);
context.window.__earendelInputMenu.tidy(document);
context.window.__earendelInputMenu.tidy(document);
assert.deepEqual(english.filter((i) => i.style.display !== 'none').map((i) => i.childNodes[1].childNodes[0].nodeValue),
  ['Allega un file dal Mac', 'Allega una pagina web (indirizzo)', "Allega un'altra chat"]);

// Live on final27c the menu never showed: Open WebUI 0.11.4's DropdownMenu.svelte, the menu's own
// box, has "[&>button]:h-[1.6875rem]" in its class, so the item selector finds the box too, before
// its items. The box holds every label, "Allega file" among them, and must never be hidden.
const live = ['Carica File', 'Capture', 'Allega pagina web', 'Allega file', 'Allega note', 'Allega conoscenza', 'Riferimenti chat'].map(item);
const box = element(live);
box.querySelector = (selector) => (selector === '[class*="h-[1.6875rem]"]' ? live[0] : null);
for (const one of live) one.querySelector = () => null;
items.splice(0, items.length, box, ...live);
context.window.__earendelInputMenu.tidy(document);
assert.notEqual(box.style.display, 'none', 'the menu itself stays shown');
assert.equal(box.attributes['aria-hidden'], undefined);
assert.deepEqual(live.filter((i) => i.style.display !== 'none').map((i) => i.childNodes[1].childNodes[0].nodeValue),
  ['Allega un file dal Mac', 'Allega una pagina web (indirizzo)', "Allega un'altra chat"]);
console.log('ok');
