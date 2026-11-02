// Prodotto names tools in words (packaging/loader.js "Tool calls"; final26: "search_web" and
// "fetch_url" stayed technical): Open WebUI's line "Vedi risultato di search_web" reads "Ha usato:
// Ricerca sul web", a running "Executing fetch_url..." reads "Sta usando: Lettura di una pagina
// web…", and Tecnica puts Open WebUI's own text back.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Tool calls, Impostazioni');
assert.ok(start > 0, 'the section exists');
const next = source.indexOf('\n// ', source.indexOf('})();', start));
const code = source.slice(start, next > 0 ? next : undefined);

const texts = [];
const text = (value) => { const node = {nodeValue: value}; texts.push(node); return node; };
const html = {attributes: {}, getAttribute(k) { return this.attributes[k] || null; }};
const messages = {};
const document = {
  documentElement: html,
  getElementById: (id) => (id === 'messages-container' ? messages : null),
  querySelectorAll: () => [],
  createTreeWalker: () => { let i = 0; return {nextNode: () => texts[i++] || null}; },
  createElement: () => ({}),
  head: {appendChild() {}},
  addEventListener() {},
};
const context = {document, setInterval() {}, window: {}};
vm.runInNewContext(code, context);
const tools = context.window.__earendelTools;

assert.equal(tools.human('search_web'), 'Ricerca sul web');
assert.equal(tools.human('fetch_url'), 'Lettura di una pagina web');
assert.equal(tools.human('run_command'), 'Comando sul Mac');
assert.equal(tools.human('github_list_issues'), 'Github list issues', 'an unknown tool: its words, no underscores');

const done = text('Vedi risultato di search_web');
const running = text('Executing fetch_url...');
const other = text('search_web è uno strumento');
html.attributes['data-earendel-tools'] = 'product';
tools.mark();
assert.equal(done.nodeValue, 'Ha usato: Ricerca sul web');
assert.equal(running.nodeValue, 'Sta usando: Lettura di una pagina web…');
assert.equal(other.nodeValue, 'search_web è uno strumento', 'other text is left alone');
tools.mark();
assert.equal(done.nodeValue, 'Ha usato: Ricerca sul web', 'a second pass changes nothing');
html.attributes['data-earendel-tools'] = 'technical';
tools.mark();
assert.equal(done.nodeValue, 'Vedi risultato di search_web', 'Tecnica: Open WebUI\'s own words');
assert.equal(running.nodeValue, 'Executing fetch_url...');
html.attributes['data-earendel-tools'] = 'product';
tools.mark();
assert.equal(done.nodeValue, 'Ha usato: Ricerca sul web', 'and back');

// final26 G-119: several calls fold into Open WebUI's "Utilizzato" (Explored) with a summary
// "5 search_web, 2 fetch_url" in a text node of its own; Prodotto names them in words there too.
const label = text('Utilizzato');
const summary = text('5 search_web, 2 fetch_url, Ran 2 analyses');
const loose = text('3 search_web');
tools.mark();
assert.equal(summary.nodeValue, 'Ricerca sul web (5), Lettura di una pagina web (2), Ran 2 analyses');
assert.equal(label.nodeValue, 'Utilizzato');
assert.equal(loose.nodeValue, '3 search_web', 'a summary only after the group label');
html.attributes['data-earendel-tools'] = 'technical';
tools.mark();
assert.equal(summary.nodeValue, '5 search_web, 2 fetch_url, Ran 2 analyses', 'Tecnica: the summary as Open WebUI wrote it');
html.attributes['data-earendel-tools'] = 'product';
tools.mark();
summary.nodeValue = '6 search_web, 2 fetch_url';
tools.mark();
assert.equal(summary.nodeValue, 'Ricerca sul web (6), Lettura di una pagina web (2)', 'a count the page wrote again is read again');
console.log('ok');
