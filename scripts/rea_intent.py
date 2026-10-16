"""Pure, current-user-only selection of Earendel's static REA capability.

A selected import id identifies a requested input, never ownership or authority.
The host must validate its receipt and owner before reading any project bytes.
No assistant text, metadata, previous turn, branch or target instruction grants
permission. This module has no filesystem, process, network or model access.
"""
import hashlib
import re

REA_ID = 'rea.static.feature'
REA_VERSION = '1.0.0'
REA_LIMIT_S = 900
REA_INPUT_HELP = ('Seleziona una copia in Progetti locali e usa Analizza staticamente…; '
                  'incolla e invia in chat la richiesta con la caratteristica da spiegare.')

_REA_PREFIX = re.compile(
    r"^(?:(?:per\s+favore|please)[, ]+)?"
    r"(?:(?:puoi|potresti)\s+)?"
    r"(?:analizz(?:a|are)\s+staticamente|"
    r"spiega(?:mi)?\s+(?:staticamente|(?:con|tramite)\s+(?:un['’]?)?analisi\s+statica)|"
    r"(?:analyze|analyse|explain)\s+statically)\b", re.I)
_REA_PROJECT = re.compile(
    r"^\s*(?:(?:il|del|the)\s+)?(?:progetto|project)\s+"
    r"(?:(?:chiamato|named)\s+)?(?P<id>[^\s:]+)\s*(?::\s*|$)", re.I)
_REA_PROJECT_ID = re.compile(r'progetto-[a-f0-9]{12}\Z', re.ASCII)
_REA_CANCEL = re.compile(
    r"(?:^|[.;!?\n]|\b(?:ma|but|e\s+poi|and\s+then)\s+)\s*"
    r"(?:stop|annulla|cancel|ferma(?:\s+(?:tutto|l['’]analisi))?)\b|"
    r"\b(?:non\s+analizz(?:are|a)|non\s+procedere|non\s+avviare\s+l['’]analisi|"
    r"do\s+not\s+(?:analyze|analyse)|don't\s+(?:analyze|analyse))\b", re.I)
_REA_UNSAFE = re.compile(
    r"\b(?:avvia|avviare|esegui|eseguire|lancia|lanciare|compila|compilare|"
    r"modifica|modificare|installa|installare|ricostruisci|ricostruire|"
    r"run|execute|launch|build|modify|install|reconstruct)\b", re.I)


def _rea_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return '\n'.join(item['text'] for item in value
                         if isinstance(item, dict) and item.get('type', 'text') == 'text'
                         and isinstance(item.get('text'), str))
    return ''


def _rea_current(body):
    if 'user_message' in body:
        direct = body['user_message']
        # An explicitly supplied message cannot claim another speaker's role.
        if isinstance(direct, dict):
            if direct.get('role', 'user') != 'user':
                return ''
            return _rea_text(direct.get('content'))
        return _rea_text(direct)
    messages = body.get('messages')
    if not isinstance(messages, list):
        return ''
    # The caller has already resolved messages to the active branch. Never walk
    # parent metadata or resurrect an earlier request for a bare continuation.
    return next((_rea_text(item.get('content')) for item in reversed(messages)
                 if isinstance(item, dict) and item.get('role') == 'user'), '')


def _rea_unquoted(text):
    text = re.sub(r'```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`]*`', ' ', text, flags=re.S)
    text = re.sub(r'(?m)^\s*>.*$', ' ', text)
    return re.sub(r'"[^"\n]*"|“[^”\n]*”|«[^»\n]*»|(?<!\w)\x27[^\x27\n]*\x27(?!\w)', ' ', text)


def rea_request(body):
    """Return a bounded static request, an actionable input error, or None.

    Only an explicit current imperative selects this capability. Quoted target
    data is never inspected for authority. Input errors stay on this route so
    the ordinary chat cannot invent an analysis of an absent import.
    """
    if not isinstance(body, dict):
        return None
    request = _rea_current(body)
    prepared = request.replace('\r\n', '\n').replace('\r', '\n').strip()
    prepared = re.sub(r'^(?:[-*+]\s+|\d+[.)]\s+)', '', prepared)
    prefix = _REA_PREFIX.match(prepared)
    if not prefix:
        return None
    active = _rea_unquoted(prepared)
    if _REA_CANCEL.search(active):
        return None
    # Explicit preservation constraints are compatible with a static analysis.
    # Mixed requests to execute/build/change the target are outside this lane.
    boundaries = re.sub(
        r"\b(?:non|senza|without|do\s+not|don't)\s+"
        r"(?:avviare|eseguire|lanciare|compilare|modificare|installare|"
        r"avvia|esegui|lancia|compila|modifica|installa|"
        r"run(?:ning)?|execut(?:e|ing)|launch(?:ing)?|build(?:ing)?|modify(?:ing)?|install(?:ing)?)\b",
        ' ', active, flags=re.I)
    mixed_execution = bool(_REA_UNSAFE.search(boundaries))
    project = _REA_PROJECT.match(prepared[prefix.end():])
    project_id = project.group('id') if project else None
    valid_project = bool(project_id and _REA_PROJECT_ID.fullmatch(project_id))
    question = prepared[prefix.end() + project.end():].strip() if project else ''
    result = {
        'skill_id': REA_ID, 'skill_version': REA_VERSION, 'runtime': 'node',
        'limit_s': REA_LIMIT_S, 'job_timeout_seconds': REA_LIMIT_S,
        'project_slug': project_id if valid_project else None,
        'project_id': project_id if valid_project else None,
        'question': question, 'request': request,
        'request_sha256': hashlib.sha256(request.encode('utf-8')).hexdigest(),
    }
    if mixed_execution:
        # Keep an explicitly static request on the REA error route: returning
        # None here could re-admit its build/edit verbs to a developer workflow.
        result.update(skill_error='unsupported_target',
                      help='Chiedi solo l’analisi statica di una caratteristica; '
                           'avvio, compilazione e modifica del progetto richiedono una richiesta separata.')
    elif not valid_project:
        result.update(skill_error='project_not_selected', help=REA_INPUT_HELP)
    elif not _rea_unquoted(question).strip():
        result.update(skill_error='feature_not_found',
                      help='Indica la caratteristica da analizzare dopo i due punti.')
    elif len(question.encode('utf-8')) > 4096:
        result.update(skill_error='context_too_large',
                      help='Riduci la domanda di analisi statica a un massimo di 4096 byte.')
    return result
