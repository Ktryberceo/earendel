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
// The "+" itself, as Open WebUI 0.11.4 builds it (common/Dropdown.svelte, MessageInput.svelte): a
// <span role="button" aria-haspopup style="display:contents"> with no name around the Tooltip's div
// around <button id="input-menu-button" aria-label="More">. Live on final27 VoiceOver found no "+".
const attributes = (initial) => ({attributes: {...initial}, parentElement: null, setAttribute(k, v) { this.attributes[k] = String(v); },
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }, removeAttribute(k) { delete this.attributes[k]; },
  // Only "[name]" selectors, from the element itself up, as the DOM's closest.
  closest(selector) {
    const wanted = selector.match(/^\[([a-z-]+)\]$/)[1];
    for (let node = this; node; node = node.parentElement) if (wanted in node.attributes) return node;
    return null;
  }});
const wrapper = attributes({role: 'button', 'aria-haspopup': 'true', 'aria-expanded': 'false', style: 'display: contents; cursor: pointer;'});
const tooltip = attributes({});
const plus = attributes({type: 'button', id: 'input-menu-button', 'aria-label': 'More'});
plus.parentElement = tooltip;
tooltip.parentElement = wrapper;
const document = {documentElement: {}, querySelectorAll: (selector) => (selector === '[class*="h-[1.6875rem]"]' ? items : []),
  getElementById: (id) => (id === 'input-menu-button' ? plus : null)};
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

// The "+" is one button with a role and an Italian name; the nameless wrapper steps aside and its
// open state is told on the button.
assert.equal(plus.attributes['aria-label'], 'Allega e altro');
assert.equal(plus.attributes['aria-haspopup'], 'menu');
assert.equal(plus.attributes['aria-expanded'], 'false');
assert.equal(wrapper.attributes.role, 'none', 'the wrapper is not a second, nameless button');
assert.equal(wrapper.getAttribute('aria-haspopup'), null);
wrapper.setAttribute('aria-expanded', 'true');
context.window.__earendelInputMenu.tidy(document);
assert.equal(plus.attributes['aria-expanded'], 'true', 'open, as the menu is');
console.log('ok');
