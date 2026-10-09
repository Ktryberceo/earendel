// The editor JSON is the current input, never a saved clipboard/request copy.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');
const source = execFileSync(process.env.PYTHON || 'python3', ['-B', '-c',
  'import sys; sys.path.insert(0,"scripts"); import literal_input; print(literal_input.JAVASCRIPT)'],
  {env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'},encoding:'utf8'});
const context = {};
vm.runInNewContext(source, context);
function document(text) {
  return {type:'doc',content:[{type:'paragraph',content:text.split('\n').flatMap((line,i)=>[
    ...(i ? [{type:'hardBreak'}] : []), ...(line ? [{type:'text',text:line}] : [])])}]};
}
const fixtures = JSON.parse(fs.readFileSync('tests/behavior-fixtures/text-export-v1.json','utf8'));
const cases = fixtures.cases || fixtures;
for (const item of cases) {
  const prompt = item.prompt;
  assert.equal(context.earendelLiteralMarkdown(document(prompt), 'lossy'), prompt, item.id);
}
const f = cases[1].prompt;
assert.equal(context.earendelLiteralMarkdown(document(f.replace('Caffè','Tè')), 'lossy'), f.replace('Caffè','Tè'));
assert.equal(context.earendelLiteralMarkdown(document(''), ''), '');
assert.equal(context.earendelLiteralMarkdown(document('Crea un PDF'), 'existing Markdown'), 'existing Markdown');
assert.equal(context.earendelLiteralMarkdown(document('Non '+f), 'unchanged'), 'unchanged');
const paragraphs = {type:'doc',content:f.split('\n').map(text=>({type:'paragraph',content:text?[{type:'text',text}]:[]}))};
assert.equal(context.earendelLiteralMarkdown(paragraphs, 'lossy'),f);
const semantic = {type:'doc',content:[document(f.split('\n')[0]).content[0],
  {type:'codeBlock',attrs:{language:'text'},content:[{type:'text',text:'Caffè, perché?\nΔοκιμή 日本語 🌍\n'}]}]};
assert.equal(context.earendelLiteralMarkdown(semantic,'lossy'), f);
const view = text=>({state:{doc:{toJSON:()=>document(text)}}});
const paste = text=>({clipboardData:{getData:()=>text}});
assert.equal(context.earendelLiteralPaste(view(''),paste(f)),true);
assert.equal(context.earendelLiteralPaste(view(f),paste('\tnew\n\n')),true);
assert.equal(context.earendelLiteralPaste(view('ordinary'),paste('text')),false);
console.log('Literal input: frozen F01–F07, edits, clear/new turn, rich/plain nodes, paste and non-skill regressions passed');
