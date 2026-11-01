"""Usage: python3 scripts/measure-connector-tokens.py <tools/list JSON> <measure dir> <HF model snapshot dir>
(with jinja2 and tokenizers importable, e.g. the bundle's Open WebUI site-packages).
Tokens of the chat prompt with the connector tools before and after, by Qwen's own tokenizer
and chat template. Before: the host's old chat_tools (every tool as service__tool, git bda65c68^).
After: what the host now lists (after-tools.json). Open WebUI prefixes `<server id>_` and sends
{type: function, function: {name, description, parameters}}."""
import json, sys, glob, os
from tokenizers import Tokenizer
from jinja2.sandbox import ImmutableSandboxedEnvironment
tools_file, measure, model_dir = sys.argv[1], sys.argv[2], sys.argv[3]
tok = Tokenizer.from_file(os.path.join(model_dir, 'tokenizer.json'))
env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)
env.filters['tojson'] = lambda v, **k: json.dumps(v, ensure_ascii=False, **{x: k[x] for x in k if x in ('indent',)})
env.globals['raise_exception'] = lambda m: (_ for _ in ()).throw(Exception(m))
template = env.from_string(open(os.path.join(model_dir, 'chat_template.jinja')).read())
def owui(specs):
    return [{'type': 'function', 'function': {'name': 'earendel-connettori_' + t['name'], 'description': t['description'], 'parameters': t['inputSchema']}} for t in specs]
def count(tools):
    messages = [{'role': 'system', 'content': 'Sei Arc.'}, {'role': 'user', 'content': 'Ciao'}]
    text = template.render(messages=messages, tools=tools or None, add_generation_prompt=True)
    return len(tok.encode(text, add_special_tokens=False).ids)
github = json.load(open(tools_file))
def ro(t): return (t.get('annotations') or {}).get('readOnlyHint') is True
def before(tools):
    out = []
    for t in tools:
        kind = '' if ro(t) else ' Modifica dati: la prima volta serve la conferma della persona.'
        out.append({'name': 'github__' + t['name'], 'description': f"[GitHub] {t.get('description','')}{kind}", 'inputSchema': t.get('inputSchema') or {'type': 'object'}})
    return out
after = json.load(open(os.path.join(measure, 'after-tools.json')))
base = count([])
b, a = count(owui(before(github))), count(owui(after))
b_reads = count(owui(before([t for t in github if ro(t)])))
print(f'model template: {model_dir.split("models--")[1].split("/")[0]}')
print(f'no connector tools:            {base} tokens')
print(f'before, all {len(github)} GitHub tools:    {b} tokens (+{b-base})')
print(f'before, only the {sum(map(ro, github))} reads:       {b_reads} tokens (+{b_reads-base})')
print(f'after, names + 2 tools:        {a} tokens (+{a-base})')
for s in json.load(open(os.path.join(measure, 'after-searches.json'))):
    found = json.loads(s['risultato'])
    print(f"  search {s['cosa']!r}: result {len(tok.encode(s['risultato'], add_special_tokens=False).ids)} tokens -> {[t['nome'] for t in found.get('trovati', [])][:3]}")
