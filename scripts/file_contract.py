"""Conservative file-action intent and verifiable tool receipts; no model verdicts."""
import json
import os
import re
from frontend_prototype import frontend_prototype, FRONTEND_ID, FRONTEND_VERSION, FRONTEND_INPUT_ERROR, FRONTEND_UNAVAILABLE, FRONTEND_INSTRUCTION, FRONTEND_INSTRUCTION_EN, verify_prototype
from developer_intent import developer_request, route_of

def earendel_english():
    """Earendel in English: EARENDEL_LANGUAGE, else the app's `language` file beside arc-settings.json;
    Italian without either (as the host's earendel_i18n). reasoning and write_file_tool, inlined after this
    module in the chat's bundles, use it too."""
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



SKILL_ID = 'document.text.export'
SKILL_VERSION = '1.0.0'
SKILL_INPUT_ERROR = ('Per esportare il testo esatto, usa un solo blocco ```text con 1–4096 byte UTF-8 '
                     'e un nome come nota.txt (lettere, numeri, trattino o underscore).')
SKILL_UNAVAILABLE = 'Esportazione TXT esatta non disponibile: verifica accesso, modello locale e strumenti Earendel aggiornati.'
_LITERAL = r'(?:con questo testo esatto|contenente esattamente|with this exact text|containing exactly)'
_TEXT_HEADER = re.compile(
    r'(?:crea|esporta|salva) un file TXT(?: chiamato (?P<it>[^\n]+?))? ' + _LITERAL + r':\s*\n|'
    r'(?:create|export|save) a TXT file(?: named (?P<en>[^\n]+?))? ' + _LITERAL + r':\s*\n', re.I)


def current_text(body):
    direct = body.get('user_message')
    text = _file_text(direct.get('content')) if isinstance(direct, dict) else _file_text(direct)
    return text or next((_file_text(m.get('content')) for m in reversed(body.get('messages') or [])
                        if isinstance(m, dict) and m.get('role') == 'user'), '')


def text_export(body):
    """Select only the documented literal-block entry. Payload never supplies intent."""
    text = current_text(body).replace('\r\n', '\n')
    outer = text.split('```', 1)[0]
    # Inline legacy exact-content exports are not the new colon/block entry.
    if (_DISCUSSION.search(outer) or not re.match(r'\s*(?:crea|esporta|salva|create|export|save)\b', outer, re.I)
            or not re.search(r'\bTXT\b', outer, re.I)
            or not re.search(_LITERAL + r'\s*:', outer, re.I)):
        return None
    contract = {'operation': 'write_file', 'suffix': '.txt', 'skill_id': SKILL_ID,
                'skill_version': SKILL_VERSION}
    bad = {**contract, 'skill_error': 'input_invalid'}
    match = _TEXT_HEADER.match(text.lstrip())
    if not match:
        return bad
    name = match.group('it') or match.group('en') or 'nota.txt'
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.txt', name):
        return bad
    block = text.lstrip()[match.end():]
    # Exclude exactly the two framing LFs; preserve every payload code point.
    fenced = re.fullmatch(r'```(?:text|txt)\n(.*?)\n```[ \t\n]*', block, re.S)
    if not fenced or re.search(r'(?m)^```', fenced.group(1)):
        return bad
    content = fenced.group(1)
    try:
        size = len(content.encode('utf-8'))
    except UnicodeError:
        return bad
    if (not content.strip() or not 1 <= size <= 4096 or '\ufeff' in content
            or any(ord(c) < 32 and c not in '\t\n' for c in content)):
        return bad
    if body.get('files') or (isinstance(body.get('user_message'), dict) and body['user_message'].get('files')):
        return bad
    return {**contract, 'name': name, 'content': content}


def restrict_text_export(body, contract):
    """Discard client tool/feature authority before Open WebUI snapshots payload tools."""
    if contract.get('skill_error'):
        raise ValueError(skill_input_error(contract))
    text = current_text(body)
    # This operation needs only this user's supplied block. Old attachments,
    # tool exchanges and document instructions are not skill inputs.
    body['messages'] = [m for m in body.get('messages', []) if isinstance(m, dict) and m.get('role') == 'system'] + [
        {'role': 'user', 'content': text}]
    for key in ('tools', 'functions', 'function_call', 'tool_choice', 'tool_servers',
                'terminal_id', 'skill_ids', 'folder_id', 'files', 'metadata', 'model_item',
                'earendel_file_contract', 'skill_id', 'skill_version'):
        body.pop(key, None)
    body['tool_ids'] = ['write_file']
    body['features'] = {}


def skill_tool_error(message):
    """Only fixed structured writer errors; never persist provider exception text."""
    for item in message.get('output') or []:
        if not isinstance(item, dict) or item.get('type') != 'function_call_output':
            continue
        value = item.get('output')
        if isinstance(value, list):
            value = '\n'.join(str(p.get('text') or '') for p in value if isinstance(p, dict))
        try:
            value = json.loads(value) if isinstance(value, str) else value
        except (ValueError, TypeError):
            continue
        if isinstance(value, dict) and value.get('skill_error') in (
                'input_mismatch', 'permission_denied', 'storage_failed', 'invalid_design'):
            return value['skill_error']
    return None

FILE_FAILURE = 'Non ho creato il file: in questa chat non ne è stato salvato nessuno.'
FILE_INSTRUCTION = (
    'Questa richiesta richiede un allegato reale. Chiama write_file adesso con il contenuto completo '
    'richiesto e un nome con estensione {suffix}, o quella del formato chiesto se è un altro (per esempio .tex per LaTeX, '
    '.sql per SQL); per cambiare un file già creato in questa chat usa il suo stesso nome. Usa il contesto della conversazione. '
    'Non sostituire lo strumento con istruzioni o dichiarazioni di successo. '
    'Il salvataggio sul Mac avviene solo quando la persona usa Scarica.'
)
SKILL_FILE_INSTRUCTION = (
    'Questa richiesta TXT usa il testo e il nome già acquisiti e validati dal server. '
    'Chiama write_file senza argomenti adesso; non copiare né riscrivere il testo negli argomenti. '
    'Attendi il risultato dello strumento prima di dichiarare un allegato. '
    'Il salvataggio sul Mac avviene solo quando la persona usa Scarica.'
)

# The same in the English app (the host's file_contract.rs FILE_INSTRUCTION_EN, SKILL_FILE_INSTRUCTION_EN).
FILE_INSTRUCTION_EN = (
    'This request needs a real attachment. Call write_file now with the complete requested content '
    'and a name with the {suffix} extension, or the one of the format asked for if it is another (for example .tex for '
    'LaTeX, .sql for SQL); to change a file already made in this chat use its same name. Use the conversation\'s context. '
    'Do not replace the tool with instructions or claims of success. '
    'Saving on the Mac happens only when the person uses Download.'
)
SKILL_FILE_INSTRUCTION_EN = (
    'This TXT request uses the text and the name already acquired and validated by the server. '
    'Call write_file with no arguments now; do not copy or rewrite the text in the arguments. '
    'Wait for the tool\'s result before declaring an attachment. '
    'Saving on the Mac happens only when the person uses Download.'
)


WEB_FILE_NOTE = ('La richiesta nomina una pagina, un sito o il web: leggili prima con fetch_url o search_web, '
                 'poi chiama write_file con il contenuto.')
WEB_FILE_NOTE_EN = ('The request names a page, a site or the web: read them first with fetch_url or search_web, '
                    'then call write_file with the content.')
_WEB_WORDS = {'web', 'website', 'sito', 'online', 'internet', 'cercalo', 'cercala', 'cerca', 'search', 'url', 'link'}
_NOT_DOMAINS = {'pdf', 'csv', 'txt', 'md', 'json', 'html', 'htm', 'docx', 'xlsx', 'pptx', 'doc', 'xls', 'py', 'js', 'ts',
                'css', 'xml', 'yaml', 'yml', 'sh', 'swift', 'rs', 'epub'}


def names_web_source(text):
    """The request names a web page to read: a URL, a domain («earendel.io»), the web or a site. A file
    turn that does keeps the web tools (live 2026-11-29). The host's file_contract::names_web_source."""
    text = text or ''
    if any(w in _WEB_WORDS for w in re.split(r'[^\w]+|_', text.lower()) if w):
        return True
    for token in text.split():
        token = re.sub(r'^[^\w/.:]+|[^\w/.:]+$', '', token).rstrip('.')
        if '://' in token or token.lower().startswith('www.'):
            return True
        stem, dot, tld = token.rpartition('.')
        if dot and stem and 2 <= len(tld) <= 6 and all('a' <= c <= 'z' for c in tld) and tld not in _NOT_DOMAINS:
            return True
    return False


def web_file_note():
    return WEB_FILE_NOTE_EN if earendel_english() else WEB_FILE_NOTE


def skill_input_error(contract):
    return FRONTEND_INPUT_ERROR if contract.get('skill_id') == FRONTEND_ID else SKILL_INPUT_ERROR


def skill_unavailable(contract):
    return FRONTEND_UNAVAILABLE if contract.get('skill_id') == FRONTEND_ID else SKILL_UNAVAILABLE


def skill_payload_matches(payload, contract):
    if contract.get('skill_id') == FRONTEND_ID:
        return verify_prototype(payload, contract)
    return contract.get('skill_id') == SKILL_ID and contract.get('skill_version') == SKILL_VERSION and payload == contract['content'].encode('utf-8')


def file_instruction(contract):
    if contract.get('skill_id') == FRONTEND_ID:
        return FRONTEND_INSTRUCTION_EN if earendel_english() else FRONTEND_INSTRUCTION
    if earendel_english():
        return SKILL_FILE_INSTRUCTION_EN if contract.get('skill_id') else FILE_INSTRUCTION_EN.format(**contract)
    return SKILL_FILE_INSTRUCTION if contract.get('skill_id') else FILE_INSTRUCTION.format(**contract)
_FORMAT = re.compile(r'\b(pdf|csv|txt|md|json|html|docx|xlsx|pptx|epub|py|js|ts|css|xml|yaml|yml|sh|swift|rs)\b', re.I)
_CONTENT_START = re.compile(
    r'\b(?:contenente|contenenti|containing|con\s+(?:(?:il|questo|seguente)\s+)?testo|'
    r'with\s+(?:(?:the|this|following)\s+)?text)\b', re.I)
_ACTION = re.compile(
    r'\b(?:crea(?:re|rmi|mi|lo)?|genera(?:re|rmi|mi|lo)?|prepara(?:re|rmi|mi|lo)?|fammi|farmi|fai|fallo|'
    r'salva(?:re|rmi|mi|lo)?|esporta(?:re|rmi|mi|lo)?|converti(?:re|mi|lo)?|trasforma(?:re|mi|lo)?|'
    r'costruisc\w*|costruire|metti\w*|mettere|dammi|vorrei|voglio|create|generate|make|save|export|convert|prepare|give me|i want)\b', re.I)
_DISCUSSION = re.compile(
    r"\b(?:non\s+(?:\w+\s+){0,2}(?:crea\w*|costru\w*|mett\w*|genera\w*|salva\w*|esporta\w*|voglio)|"
    r"senza\s+(?:creare|costruire|mettere|generare|salvare)|do not|don['’]t|without\s+(?:creating|saving)|"
    r"come\s+(?:(?:si|posso|faccio\s+a)\s+)?(?:creare|crea|costru\w*|mett\w*|generare|salvare|esportare)|"
    r"how\s+(?:to|do|can)|spiega|spiegami|explain|tutorial|istruzioni|instructions|"
    r"cosa significa|what does)\b", re.I)


def _file_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return '\n'.join(str(p.get('text') or '') for p in value if isinstance(p, dict))
    return ''


def requested_file(body, use_routes=True):
    """Only action turns. Historical mentions alone never authorize a write.

    Exact skill formats come first. Then the router's decision for this message
    selects; the keyword rules below decide only when no model has read it.
    """
    skill = frontend_prototype(body)
    if skill is None:
        skill = text_export(body)
    if skill is not None:
        return skill
    route = route_of(body) if use_routes else None
    if route is not None:
        if route.get('route') != 'file':
            return None
        suffix = _keyword_suffix(body)
        if route.get('file_format'):
            suffix = '.' + route['file_format']
        return {'operation': 'write_file', 'suffix': suffix or '.txt'}
    if developer_request(body, use_routes=False):
        return None
    return _keyword_file(body)


# Words that point at the attachment («il file allegato», «the attached file»), never a bare «file».
_POINTERS = re.compile(r'\b(?:(?:file|tabella|documento)\s+)?allegat[oaie]\b|\b(?:the\s+)?attached\s+(?:file|table|document)\b|'
                       r'\b(?:the\s+)?attachment\b', re.I)


def _attached_names(body):
    """The names of the files attached to the body or to its messages, lowercase."""
    groups = [body.get('files')]
    direct = body.get('user_message')
    if isinstance(direct, dict):
        groups.append(direct.get('files'))
    groups += [m.get('files') for m in body.get('messages') or [] if isinstance(m, dict)]
    names = set()
    for group in groups:
        for item in group if isinstance(group, list) else []:
            if not isinstance(item, dict):
                continue
            inner = item.get('file') if isinstance(item.get('file'), dict) else {}
            name = item.get('name') or inner.get('filename') or (inner.get('meta') or {}).get('name')
            if isinstance(name, str) and name.strip():
                names.add(name.strip().lower())
    return names


def _without_attached(body, intent):
    """The request without the attached files' names and the words that only point at them: «Dal file
    allegato utenze.csv: quanto ho speso? Dammi i totali» asks for no .csv (live final27y)."""
    names = _attached_names(body)
    if not names:
        return intent
    for name in sorted(names, key=len, reverse=True):
        intent = re.sub(re.escape(name), ' ', intent, flags=re.I)
    return _POINTERS.sub(' ', intent)


def _keyword_suffix(body):
    contract = _keyword_file(body, require_action=False)
    return (contract or {}).get('suffix', '')


def _keyword_file(body, require_action=True):
    messages = body.get('messages') or []
    direct = body.get('user_message')
    text = _file_text(direct.get('content')) if isinstance(direct, dict) else _file_text(direct)
    if not text:
        text = next((_file_text(m.get('content')) for m in reversed(messages)
                     if isinstance(m, dict) and m.get('role') == 'user'), '')
    # Quoted examples and code are data, not imperative requests.
    intent = re.sub(r'```.*?```|["“].*?["”]', '', text, flags=re.S)
    # A document can contain instructions; that noun is not itself a request
    # for advice about creating files. Keep negation/how-to guards intact.
    intent = re.sub(
        r'\b(?:con|contenente|contenenti|containing|with)\s+'
        r'(?:(?:queste|le|seguenti|delle|these|the|following)\s+)*'
        r'(?:istruzioni|instructions|tutorial)\b', '', intent, flags=re.I)
    intent = _without_attached(body, intent)
    if require_action and (_DISCUSSION.search(intent) or not _ACTION.search(intent)):
        return None
    # An explicitly introduced document payload is data: its format words do
    # not override the output format in the preceding creation request.
    request_clause = _CONTENT_START.split(intent, maxsplit=1)[0]
    formats = _FORMAT.findall(request_clause)
    suffix = '.' + formats[-1].lower() if formats else ''
    if not suffix and re.search(r'\b(?:salvalo|esportalo|crealo|fallo|save it|export it|create it)\b', intent, re.I):
        for message in reversed(messages):
            if not isinstance(message, dict) or message.get('role') not in ('user', 'assistant'):
                continue
            prior = _file_text(message.get('content'))
            if prior == text:
                continue
            formats = _FORMAT.findall(prior)
            if formats:
                suffix = '.' + formats[-1].lower()
                break
    if not suffix and re.search(r'\b(?:file|nota|documento|note|document)\b', intent, re.I):
        suffix = '.txt'
    return {'operation': 'write_file', 'suffix': suffix} if suffix else None


def receipts(message):
    """Pair structured successful receipts with their actual write_file call."""
    output = message.get('output') or []
    calls = {item.get('call_id') for item in output if isinstance(item, dict)
             and item.get('type') == 'function_call' and item.get('name') == 'write_file'}
    found = {}
    for item in output:
        if not isinstance(item, dict) or item.get('type') != 'function_call_output':
            continue
        if item.get('call_id') not in calls or item.get('status') != 'completed':
            continue
        value = item.get('output')
        if isinstance(value, list):
            value = '\n'.join(str(p.get('text') or '') for p in value if isinstance(p, dict))
        try:
            value = json.loads(value) if isinstance(value, str) else value
        except (ValueError, TypeError):
            continue
        if isinstance(value, dict) and value.get('ok') is True and value.get('operation') == 'write_file':
            card = value.get('file')
            if isinstance(card, dict) and card.get('id') and value.get('sha256'):
                found[card['id']] = value
    return list(found.values())
