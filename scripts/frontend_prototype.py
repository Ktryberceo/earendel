"""EAR-102 bounded local frontend prototypes: model data, trusted executable code."""
import base64
import hashlib
import html
import json
import os
import re

FRONTEND_ID = 'frontend.prototype.create'
FRONTEND_VERSION = '1.0.0'
FRONTEND_INPUT_ERROR = ('Per creare il prototipo usa: Crea un prototipo frontend chiamato nome.html '
                     'con questo brief:, seguito da un solo blocco ```text di 1–4096 byte UTF-8.')
FRONTEND_UNAVAILABLE = 'Prototipo frontend non disponibile: verifica modello locale e strumenti Earendel aggiornati.'
FRONTEND_SPEC_ERROR = 'prototype_spec_invalid'
FRONTEND_INSTRUCTION = (
    'Crea un prototipo frontend locale per il brief validato di questa richiesta. '
    'Chiama write_file con content contenente SOLO un oggetto JSON valido, senza Markdown o HTML. '
    'Il server costruisce e verifica il file HTML con un renderer sicuro. '
    'Schema esatto (nessun campo aggiuntivo): {"version":1,"title":"titolo",'
    '"description":"descrizione","layout":"catalog","accent":"indigo","items":[]}. '
    'layout deve essere catalog, form o faq; accent indigo, teal, amber o rose. '
    'Rispetta esattamente titolo, nomi, quantità, categorie, risposte e tipi dei campi richiesti nel brief. '
    'Non aggiungere altri elementi, non espandere i nomi, non cambiare numeri, accenti o punteggiatura. '
    'Le categorie devono essere copiate letteralmente: non abbreviare, tradurre o correggere i valori. '
    'Se una FAQ elenca Etichetta (risposta), question è soltanto Etichetta e answer è soltanto risposta, '
    'senza trasformare le etichette in domande o aggiungere spiegazioni, giorni, condizioni o altri fatti. '
    'Prima della chiamata controlla ciascun valore rispetto al brief. '
    'Le descrizioni devono essere generiche: non inventare potenze, dimensioni, materiali, prezzi, '
    'certificazioni o altre specifiche tecniche non fornite nel brief. '
    'Usa 1–12 elementi: se il brief elenca elementi, inserisci soltanto quelli. Per catalog ogni elemento ha esattamente '
    '{"title":"titolo","description":"descrizione","tag":"categoria"}; '
    'per form {"label":"etichetta","type":"text","required":true}, '
    'con type text, email o textarea e required booleano; '
    'per faq {"question":"domanda","answer":"risposta"}. '
    'Titolo, etichetta e domanda: massimo 120 caratteri; descrizione e risposta: 800; categoria: 40. '
    'Sono prototipi dimostrativi: catalogo filtrabile, modulo con validazione locale o FAQ espandibili. '
    'Nessuna API, invio, acquisto, pubblicazione, immagine esterna o JavaScript personalizzato. '
    'Il nome del file è già acquisito dal server. Non usare altri strumenti. '
    'Chiama write_file una sola volta. Dopo il risultato ok:true, il lavoro è concluso: '
    'non richiamare alcuno strumento e non generare altro JSON. Termina subito con una breve frase '
    'che invita a usare Scarica. Se il risultato è un errore, termina riportando l’errore. '
    'Attendi il risultato dello strumento prima di dichiarare il file disponibile.'
)
# The same rules in the English app (the host's frontend_prototype.rs FRONTEND_INSTRUCTION_EN).
FRONTEND_INSTRUCTION_EN = 'Create a local frontend prototype for this request\'s validated brief. Call write_file with content containing ONLY a valid JSON object, with no Markdown or HTML. The server builds and checks the HTML file with a safe renderer. Exact schema (no extra fields): {"version":1,"title":"title","description":"description","layout":"catalog","accent":"indigo","items":[]}. layout must be catalog, form or faq; accent indigo, teal, amber or rose. Keep exactly the title, names, quantities, categories, answers and field types requested in the brief. Do not add other items, do not expand the names, do not change numbers, accents or punctuation. Categories must be copied literally: do not shorten, translate or correct the values. If a FAQ lists Label (answer), question is only Label and answer is only answer, without turning the labels into questions or adding explanations, days, conditions or other facts. Before the call check each value against the brief. Descriptions must be generic: do not invent power, sizes, materials, prices, certifications or other technical specifications not given in the brief. Use 1–12 items: if the brief lists items, put in only those. For catalog each item has exactly {"title":"title","description":"description","tag":"category"}; for form {"label":"label","type":"text","required":true}, with type text, email or textarea and required a boolean; for faq {"question":"question","answer":"answer"}. Title, label and question: at most 120 characters; description and answer: 800; category: 40. These are demonstration prototypes: a filterable catalog, a form with local validation or expandable FAQs. No API, sending, purchase, publication, external image or custom JavaScript. The file\'s name is already acquired by the server. Do not use other tools. Call write_file only once. After the ok:true result, the work is done: do not call any tool again and do not generate more JSON. End at once with a short sentence inviting to use Download. If the result is an error, end by reporting the error. Wait for the tool\'s result before declaring the file available.'
_fp_HEADER = re.compile(r'(?:crea un prototipo frontend(?: chiamato (?P<it>[^\n]+?))? con questo brief:|'
                     r'create a frontend prototype(?: named (?P<en>[^\n]+?))? with this brief:)\s*\n', re.I)
_fp_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.html')
_fp_ACCENTS = {'indigo': '#484bd8', 'teal': '#11776d', 'amber': '#9d5c0d', 'rose': '#b4315b'}


def _fp_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return '\n'.join(p.get('text', '') for p in value if isinstance(p, dict) and isinstance(p.get('text', ''), str))
    return ''


def _fp_current_text(body):
    direct = body.get('user_message')
    text = _fp_text(direct.get('content')) if isinstance(direct, dict) else _fp_text(direct)
    return text or next((_fp_text(m.get('content')) for m in reversed(body.get('messages') or [])
                         if isinstance(m, dict) and m.get('role') == 'user'), '')


def _fp_valid_text(value, maximum, allow_empty=False):
    return (isinstance(value, str) and (allow_empty or bool(value.strip())) and len(value) <= maximum
            and '\ufeff' not in value and not any(ord(c) < 32 and c not in '\n\t' for c in value)
            and not any(0xD800 <= ord(c) <= 0xDFFF for c in value))


def frontend_prototype(body):
    """Only the current explicit documented imperative selects this skill."""
    text = _fp_current_text(body).replace('\r\n', '\n').lstrip()
    if not re.match(r'(?:crea un prototipo frontend|create a frontend prototype)\b', text, re.I):
        return None
    contract = {'operation': 'write_file', 'suffix': '.html', 'skill_id': FRONTEND_ID,
                'skill_version': FRONTEND_VERSION}
    bad = {**contract, 'skill_error': 'input_invalid'}
    match = _fp_HEADER.match(text)
    if not match:
        return bad
    name = match.group('it') or match.group('en') or 'prototipo.html'
    fenced = re.fullmatch(r'```text\n(.*?)\n```[ \t\n]*', text[match.end():], re.S | re.I)
    if not _fp_NAME.fullmatch(name) or not fenced:
        return bad
    brief = fenced.group(1)
    if not _fp_valid_text(brief, 4096) or re.search(r'(?m)^```', brief) or len(brief.encode('utf-8')) > 4096:
        return bad
    if body.get('files') or (isinstance(body.get('user_message'), dict) and body['user_message'].get('files')):
        return bad
    return {**contract, 'name': name, 'brief': brief}


def _fp_keys(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError(FRONTEND_SPEC_ERROR)


def _fp_unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(FRONTEND_SPEC_ERROR)
        result[key] = value
    return result


def _fp_json(content):
    try:
        if not isinstance(content, str) or len(content.encode('utf-8')) > 196608:
            raise ValueError(FRONTEND_SPEC_ERROR)
        return json.loads(content, object_pairs_hook=_fp_unique_pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError(FRONTEND_SPEC_ERROR)))
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise ValueError(FRONTEND_SPEC_ERROR) from exc


def validate_spec(content):
    """Validate data only; unknown fields, HTML source and executable code are rejected."""
    spec = _fp_json(content) if isinstance(content, str) else content
    _fp_keys(spec, ('version', 'title', 'description', 'layout', 'accent', 'items'))
    if type(spec['version']) is not int or spec['version'] != 1:
        raise ValueError(FRONTEND_SPEC_ERROR)
    if not _fp_valid_text(spec['title'], 120) or not _fp_valid_text(spec['description'], 800):
        raise ValueError(FRONTEND_SPEC_ERROR)
    if (not isinstance(spec['layout'], str) or spec['layout'] not in ('catalog', 'form', 'faq')
            or not isinstance(spec['accent'], str) or spec['accent'] not in _fp_ACCENTS):
        raise ValueError(FRONTEND_SPEC_ERROR)
    if not isinstance(spec['items'], list) or not 1 <= len(spec['items']) <= 12:
        raise ValueError(FRONTEND_SPEC_ERROR)
    for item in spec['items']:
        if spec['layout'] == 'catalog':
            _fp_keys(item, ('title', 'description', 'tag'))
            valid = _fp_valid_text(item['title'], 120) and _fp_valid_text(item['description'], 800) and _fp_valid_text(item['tag'], 40)
        elif spec['layout'] == 'form':
            _fp_keys(item, ('label', 'type', 'required'))
            valid = (_fp_valid_text(item['label'], 120) and isinstance(item['type'], str) and item['type'] in ('text', 'email', 'textarea')
                     and type(item['required']) is bool)
        else:
            _fp_keys(item, ('question', 'answer'))
            valid = _fp_valid_text(item['question'], 120) and _fp_valid_text(item['answer'], 800)
        if not valid:
            raise ValueError(FRONTEND_SPEC_ERROR)
    # A fresh JSON copy prevents callers mutating the validated input under rendering.
    try:
        return json.loads(json.dumps(spec, ensure_ascii=False, allow_nan=False))
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise ValueError(FRONTEND_SPEC_ERROR) from exc


def _fp_binding(contract):
    if (not isinstance(contract, dict) or contract.get('operation') != 'write_file'
            or contract.get('suffix') != '.html' or contract.get('skill_id') != FRONTEND_ID
            or contract.get('skill_version') != FRONTEND_VERSION or contract.get('skill_error')
            or not isinstance(contract.get('name'), str) or not _fp_NAME.fullmatch(contract['name'])
            or not _fp_valid_text(contract.get('brief'), 4096)):
        raise ValueError('prototype_contract_invalid')
    brief = contract['brief'].encode('utf-8')
    if len(brief) > 4096:
        raise ValueError('prototype_contract_invalid')
    return {'skill_id': FRONTEND_ID, 'skill_version': FRONTEND_VERSION, 'name': contract['name'],
            'brief_sha256': hashlib.sha256(brief).hexdigest()}


def _fp_escape(value):
    return html.escape(value, quote=True)


def _fp_canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')


_fp_CSS = '''*{box-sizing:border-box} :root{font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#23282d;background:#f4f4f0;line-height:1.5}body{margin:0}button,input,textarea,select{font:inherit}button{cursor:pointer}a,button,input,textarea,select{outline-offset:4px} :focus-visible{outline:3px solid var(--accent)}header{background:#fff;border-bottom:1px solid #ddd;padding:18px max(24px,calc((100vw - 1120px)/2));display:flex;justify-content:space-between;align-items:center;gap:16px}.brand{font-size:16px;font-weight:750;display:flex;align-items:center;gap:10px}.mark{height:24px;width:24px;border-radius:7px;background:var(--accent);display:inline-block}.local{font-size:12px;color:#59625f}.local:before{content:"";display:inline-block;background:#358168;width:7px;height:7px;border-radius:50%;margin-right:7px}main{max-width:1120px;margin:auto;padding:60px 24px 44px}.eyebrow{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--accent);font-weight:750}h1{font-size:clamp(32px,5vw,56px);line-height:1.08;letter-spacing:-.045em;max-width:850px;margin:14px 0 18px}h2{font-size:20px;letter-spacing:-.02em}.description{color:#59625f;font-size:18px;max-width:760px;white-space:pre-wrap}.workspace{margin-top:36px}.toolbar{display:flex;gap:16px;align-items:end;margin-bottom:22px}.field{display:grid;gap:8px;font-size:14px;font-weight:600}.toolbar .field:first-child{flex:1}.field input,.field select,.field textarea{width:100%;border:1px solid #b8bfba;border-radius:8px;padding:12px;background:#fff;color:#23282d;min-width:0}.field textarea{min-height:120px;resize:vertical}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}.card,.form-panel,.faq{background:#fff;border:1px solid #d8ded7;border-radius:14px;padding:24px}.card{display:flex;flex-direction:column;gap:12px}.card h2,.card p{margin:0}.card p,.answer{color:#59625f;white-space:pre-wrap;overflow-wrap:anywhere}.tag{font-size:12px;color:var(--accent);font-weight:650}.card button{margin-top:auto;align-self:flex-start}.button{border:1px solid var(--accent);background:var(--accent);color:#fff;border-radius:8px;padding:11px 18px;font-weight:650}.secondary{background:#fff;color:var(--accent)}.form-panel{max-width:700px}.form-panel .field{margin-bottom:20px}.form-actions{display:flex;gap:12px;flex-wrap:wrap}.note{color:#59625f;font-size:13px}.status{min-height:28px;margin:18px 0 0;white-space:pre-wrap;overflow-wrap:anywhere}.faq{padding:0;overflow:hidden;max-width:850px}.faq-item+.faq-item{border-top:1px solid #d8ded7}.question{width:100%;text-align:left;border:0;background:#fff;color:#23282d;padding:22px 24px;display:flex;justify-content:space-between;gap:16px;font-weight:650}.question:after{content:"+";color:var(--accent)}.question[aria-expanded="true"]:after{content:"−"}.answer{padding:0 24px 24px;margin:0}footer{max-width:1120px;padding:22px 24px 38px;margin:auto;border-top:1px solid #d8ded7;color:#59625f;font-size:12px}[hidden]{display:none!important}@media(max-width:850px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:560px){main{padding-top:36px}.grid{grid-template-columns:1fr}.toolbar{align-items:stretch;flex-direction:column}header{padding:16px 24px}.local{max-width:100px}.card,.form-panel{padding:20px}}'''
_fp_JS = '''"use strict";
const status=document.getElementById("status");
const search=document.getElementById("search");
if(search){const filter=document.getElementById("filter");const cards=Array.from(document.querySelectorAll(".card"));const apply=()=>{let shown=0;const q=search.value.toLocaleLowerCase().trim();for(const card of cards){const visible=(!q||card.textContent.toLocaleLowerCase().includes(q))&&(!filter.value||card.dataset.tag===filter.value);card.hidden=!visible;if(visible)shown++;}status.textContent=shown===1?"1 risultato":shown?shown+" risultati":"Nessun risultato. Modifica la ricerca o la categoria.";};search.addEventListener("input",apply);filter.addEventListener("change",apply);document.querySelectorAll(".detail").forEach(button=>button.addEventListener("click",()=>{status.textContent="Selezionato: "+button.closest(".card").querySelector("h2").textContent+". Dimostrazione locale: nessun acquisto o invio effettuato.";}));apply();}
const form=document.getElementById("demo-form");
if(form){form.addEventListener("submit",event=>{event.preventDefault();status.textContent="Dati validi. Dimostrazione completata localmente: nessun dato inviato o salvato.";});form.addEventListener("reset",()=>{status.textContent="Modulo ripristinato.";});}
document.querySelectorAll(".question").forEach(button=>button.addEventListener("click",()=>{const expanded=button.getAttribute("aria-expanded")==="true";button.setAttribute("aria-expanded",String(!expanded));document.getElementById(button.getAttribute("aria-controls")).hidden=expanded;}));'''
_fp_JS_EN = '''"use strict";
const status=document.getElementById("status");
const search=document.getElementById("search");
if(search){const filter=document.getElementById("filter");const cards=Array.from(document.querySelectorAll(".card"));const apply=()=>{let shown=0;const q=search.value.toLocaleLowerCase().trim();for(const card of cards){const visible=(!q||card.textContent.toLocaleLowerCase().includes(q))&&(!filter.value||card.dataset.tag===filter.value);card.hidden=!visible;if(visible)shown++;}status.textContent=shown===1?"1 result":shown?shown+" results":"No results. Change the search or the category.";};search.addEventListener("input",apply);filter.addEventListener("change",apply);document.querySelectorAll(".detail").forEach(button=>button.addEventListener("click",()=>{status.textContent="Selected: "+button.closest(".card").querySelector("h2").textContent+". Local demonstration: nothing bought or sent.";}));apply();}
const form=document.getElementById("demo-form");
if(form){form.addEventListener("submit",event=>{event.preventDefault();status.textContent="Valid data. Demonstration completed locally: no data sent or saved.";});form.addEventListener("reset",()=>{status.textContent="Form reset.";});}
document.querySelectorAll(".question").forEach(button=>button.addEventListener("click",()=>{const expanded=button.getAttribute("aria-expanded")==="true";button.setAttribute("aria-expanded",String(!expanded));document.getElementById(button.getAttribute("aria-controls")).hidden=expanded;}));'''

# The prototype's own words, in the language it is rendered in (the host's FP_UI, FP_UI_EN).
_fp_UI = {
    'lang': 'it', 'select': 'Seleziona', 'search': 'Cerca', 'search_placeholder': 'Cerca nel catalogo',
    'category': 'Categoria', 'all': 'Tutte', 'required': ' (obbligatorio)',
    'form_note': 'Prova il modulo: i dati restano nella pagina e non vengono inviati.', 'form_try': 'Prova il modulo',
    'form_reset': 'Ripristina', 'local': 'Prototipo locale', 'eyebrow': 'Anteprima interattiva', 'aria': 'Prototipo',
    'footer': 'Prototipo Earendel · Funziona offline · Interazioni dimostrative, senza servizi esterni.', 'js': _fp_JS,
}
_fp_UI_EN = {
    'lang': 'en', 'select': 'Select', 'search': 'Search', 'search_placeholder': 'Search the catalog',
    'category': 'Category', 'all': 'All', 'required': ' (required)',
    'form_note': 'Try the form: the data stays in the page and is not sent.', 'form_try': 'Try the form',
    'form_reset': 'Reset', 'local': 'Local prototype', 'eyebrow': 'Interactive preview', 'aria': 'Prototype',
    'footer': 'Earendel prototype · Works offline · Demonstration interactions, with no external services.', 'js': _fp_JS_EN,
}


def _fp_english():
    """Earendel in English: EARENDEL_LANGUAGE, else the app's `language` file beside arc-settings.json;
    Italian without either. Its own copy: this module is inlined before any other plug-in code."""
    forced = os.environ.get('EARENDEL_LANGUAGE', '').strip()
    if forced in ('en', 'it'):
        return forced == 'en'
    settings = os.environ.get('EARENDEL_ARC_SETTINGS')
    if not settings:
        return False
    try:
        with open(os.path.join(os.path.dirname(settings), 'language'), encoding='utf-8') as handle:
            return handle.read(16).strip() == 'en'
    except OSError:
        return False


def _fp_workspace(spec, ui=None):
    ui = _fp_UI if ui is None else ui
    items = spec['items']
    if spec['layout'] == 'catalog':
        tags = sorted({item['tag'] for item in items})
        options = ''.join('<option value="' + _fp_escape(tag) + '">' + _fp_escape(tag) + '</option>' for tag in tags)
        cards = ''.join('<article class="card" data-tag="' + _fp_escape(item['tag']) + '"><span class="tag">' + _fp_escape(item['tag']) + '</span><h2>' + _fp_escape(item['title']) + '</h2><p>' + _fp_escape(item['description']) + '</p><button class="button secondary detail" type="button">' + ui['select'] + '</button></article>' for item in items)
        return ('<div class="toolbar"><label class="field" for="search">' + ui['search'] + '<input id="search" type="search" placeholder="'
                + ui['search_placeholder'] + '" autocomplete="off"></label><label class="field" for="filter">' + ui['category']
                + '<select id="filter"><option value="">' + ui['all'] + '</option>' + options + '</select></label></div><div class="grid">' + cards + '</div>')
    if spec['layout'] == 'form':
        fields = []
        for index, item in enumerate(items):
            ident = 'field-' + str(index)
            required = ' required' if item['required'] else ''
            control = ('<textarea id="' + ident + '" maxlength="2000"' + required + '></textarea>' if item['type'] == 'textarea' else '<input id="' + ident + '" type="' + item['type'] + '" maxlength="200"' + required + '>')
            fields.append('<label class="field" for="' + ident + '">' + _fp_escape(item['label']) + (ui['required'] if item['required'] else '') + control + '</label>')
        return ('<form id="demo-form" class="form-panel"><p class="note">' + ui['form_note'] + '</p>' + ''.join(fields)
                + '<div class="form-actions"><button class="button" type="submit">' + ui['form_try'] + '</button><button class="button secondary" type="reset">'
                + ui['form_reset'] + '</button></div></form>')
    return '<div class="faq">' + ''.join('<section class="faq-item"><h2><button type="button" class="question" aria-expanded="false" aria-controls="answer-' + str(index) + '">' + _fp_escape(item['question']) + '</button></h2><p class="answer" id="answer-' + str(index) + '" hidden>' + _fp_escape(item['answer']) + '</p></section>' for index, item in enumerate(items)) + '</div>'


def _fp_requested_title(brief):
    """Copy an unambiguous explicit title from the user's brief, never the model."""
    lines = re.findall(r'(?im)^titolo:\s*([^\n]+)$', brief)
    quoted = re.findall(r'\bintitolat[oa]\s+["“]([^"”]+)["”]', brief, re.I)
    plain = re.findall(r'\bintitolat[oa]\s+(?=[^\s"“])(.+?)(?=\s+con\s|\.\s|\.$|\n|$)', brief, re.I)
    candidates = lines + quoted + plain
    if len(candidates) == 1 and _fp_valid_text(candidates[0].strip(), 120):
        return candidates[0].strip()
    return None


def _fp_declared_categories(brief):
    """Read bounded literal category clauses; uncertainty never guesses names."""
    groups = re.findall(r'([^,.;\n]+?)\s+(?:nella categoria|in the category)\s+([^,.;\n]+)', brief, re.I)
    declarations = {}
    complete = bool(groups)
    for names, category in groups:
        if re.search(r'\b(?:non|not)\b', names, re.I):
            complete = False
            continue
        subjects = re.split(r'\s+(?:con|with)\s+', names, flags=re.I)[-1]
        declared = {name.strip().strip('"“”') for name in
                    re.split(r'\s+(?:e|and)\s+', subjects, flags=re.I)}
        category = category.strip().strip('"“”')
        if not _fp_valid_text(category, 40) or not all(_fp_valid_text(name, 120) for name in declared):
            complete = False
            continue
        for name in declared:
            declarations.setdefault(name, set()).add(category)
    if any(len(categories) != 1 for categories in declarations.values()):
        complete = False
    return declarations, complete and bool(declarations)


def render_prototype(content, contract, ui=None):
    """Return canonical portable HTML bytes, never execute model-supplied source; in Earendel's language."""
    ui = (_fp_UI_EN if _fp_english() else _fp_UI) if ui is None else ui
    spec = validate_spec(content)
    binding = _fp_binding(contract)
    # Like the owned filename, an explicit title is input data, not generated prose.
    title = _fp_requested_title(contract['brief'])
    if title is not None:
        spec['title'] = title
    if spec['layout'] == 'catalog':
        declarations, complete = _fp_declared_categories(contract['brief'])
        if complete:
            # Explicit complete names are user data, not prose to repair. Fail
            # before storage when a model adds, omits, duplicates or expands one.
            actual = [item['title'] for item in spec['items']]
            if len(actual) != len(set(actual)) or set(actual) != set(declarations):
                raise ValueError(FRONTEND_SPEC_ERROR)
        for item in spec['items']:
            categories = declarations.get(item['title'], set())
            if len(categories) == 1:
                item['tag'] = next(iter(categories))
    css = ':root{--accent:' + _fp_ACCENTS[spec['accent']] + '}' + _fp_CSS
    digest = lambda value: base64.b64encode(hashlib.sha256(value.encode('utf-8')).digest()).decode('ascii')
    policy = "default-src 'none'; style-src 'sha256-" + digest(css) + "'; script-src 'sha256-" + digest(ui['js']) + "'; connect-src 'none'; img-src 'none'; font-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'"
    data = _fp_canonical({'binding': binding, 'spec': spec})
    result = ('<!doctype html>\n<html lang="' + ui['lang'] + '"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="' + _fp_escape(policy) + '"><title>' + _fp_escape(spec['title']) + '</title><style>' + css + '</style></head><body><header><div class="brand"><span class="mark" aria-hidden="true"></span>' + _fp_escape(spec['title']) + '</div><span class="local">' + ui['local'] + '</span></header><main><p class="eyebrow">' + ui['eyebrow'] + '</p><h1>' + _fp_escape(spec['title']) + '</h1><p class="description">' + _fp_escape(spec['description']) + '</p><section class="workspace" aria-label="' + ui['aria'] + '">' + _fp_workspace(spec, ui) + '<p id="status" class="status" role="status" aria-live="polite"></p></section></main><footer>' + ui['footer'] + '</footer><script id="earendel-prototype" type="application/json">' + data + '</script><script>' + ui['js'] + '</script></body></html>\n')
    return result.encode('utf-8')


def verify_prototype(payload, contract):
    """Trust only exact canonical renderer bytes bound to this request's brief/name."""
    try:
        if not isinstance(payload, bytes) or not 1 <= len(payload) <= 262144:
            return False
        text = payload.decode('utf-8')
        matches = re.findall(r'<script id="earendel-prototype" type="application/json">(.*?)</script>', text, re.S)
        if len(matches) != 1:
            return False
        data = _fp_json(matches[0])
        _fp_keys(data, ('binding', 'spec'))
        # Rendered in either language: the app's language may have changed since the file was written.
        if data['binding'] != _fp_binding(contract):
            return False
        for ui in (_fp_UI, _fp_UI_EN):
            if render_prototype(data['spec'], contract, ui) == payload:
                return True
            # The previous exporter used the plural for one match. Keep its exact bytes and CSP valid.
            legacy_js = ui['js'].replace('shown===1?"1 risultato":', '').replace('shown===1?"1 result":', '')
            if render_prototype(data['spec'], contract, dict(ui, js=legacy_js)) == payload:
                return True
        return False
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        return False
