"""Choose reasoning from the kind of request, not from the model name.

Extraction reads a fact that is already present. Analysis has to connect or
explain. Calculation is a verified expression. A tool action is the tool.
The measured replies are not special cases of this choice.
"""

import math
import re


from calculator import answer_matches, extract
from file_contract import requested_file, file_instruction, FILE_FAILURE, restrict_text_export
from file_contract import earendel_english
from file_contract import names_web_source, web_file_note
from developer_intent import developer_request, developer_instruction, route_of, DEVELOPER_LIMIT_S
from rea_intent import rea_request

EXTRACTION = "extraction"
ANALYSIS = "analysis"
CALCULATION = "calculation"
TOOL = "tool"
DEVELOPER = "developer"
DEVELOPER_FAILURE = 'Il progetto non è stato completato e verificato. Non dichiaro una build o un avvio riuscito.'

LIMIT_S = {
    EXTRACTION: 45,
    CALCULATION: 20,
    ANALYSIS: 120,
    TOOL: 90,
    DEVELOPER: DEVELOPER_LIMIT_S,
}
# A plain chat reply streams to the person, so its limit counts silence, not length: each
# time the visible answer grows it gets its limit again, up to a ceiling that a long answer
# fits at the slowest measured chat speed (Medium ≈ 8 tokens/s, LEARNINGS 2026-10-16).
# Reasoning with nothing visible keeps the plain limit (2026-10-24: 7,458 tokens, no answer).
STREAMING = (EXTRACTION, ANALYSIS)
ANSWER_TOKENS = 4800
SLOWEST_TOKENS_PER_S = 8
CEILING_S = ANSWER_TOKENS / SLOWEST_TOKENS_PER_S
# Reading the attachments before the first word (rc1 trial 2026-10-29: a 212 KB register stopped
# at 52K of 76K tokens on the 120 s analysis limit); slowest measured reading, Medium at 89K tokens.
READ_TOKENS_PER_S = 80.0
BYTES_PER_TOKEN = 2.5

THINK = {
    EXTRACTION: False,
    CALCULATION: False,
    ANALYSIS: True,
    TOOL: False,
    DEVELOPER: False,
}

EXPIRED = "Questa richiesta è scaduta. Non uso una risposta parziale."
INCOMPLETE = "Risposta incompleta: il tempo è finito dopo {seconds} s, prima della fine. Il testo sopra non è completo."
THOUGHT_EXPIRED = ("Questa richiesta è scaduta dopo {seconds} s: Arc stava ancora ragionando e non aveva scritto "
                   "una risposta. Non uso un ragionamento interrotto come risposta. Prova con una domanda più "
                   "circoscritta; se ti serve un programma, usa Progetto.")
CANCELLED = "Richiesta annullata."
UNVERIFIED = "Non ho un calcolo verificato per questa richiesta. Non invento il numero."
FAILED = "La richiesta non è riuscita."
MARKER = "Calcolo verificato da Earendel:"
UNVERIFIED_MARK = "Calcolo non verificato da Earendel."
# What the model is told in the English app (the host's reasoning.rs MARKER_EN, UNVERIFIED_MARK_EN).
MARKER_EN = "Calculation verified by Earendel:"
UNVERIFIED_MARK_EN = "Calculation not verified by Earendel."
UNVERIFIED_EN = "I have no verified calculation for this request. I do not make up the number."
REA_SYSTEM = 'La richiesta REA è gestita dal job host: analisi statica, nessuna esecuzione o modifica del target.'
REA_SYSTEM_EN = 'The REA request is handled by the host job: static analysis, no run or change of the target.'

PHASE_LABEL = {
    "inoltro": "Invio la richiesta.",
    "attesa": "In attesa della risposta.",
    "calcolo": "Verifico il calcolo.",
    "strumento": "Eseguo l'azione.",
    "pensiero": "Sto ragionando.",
    "risposta": "",
    "scaduta": EXPIRED,
    "annullata": CANCELLED,
    "fallita": FAILED,
    "instradamento": "Arc legge la richiesta e sceglie cosa fare.",
}
# A file action streams a whole document before the attachment exists; say so.
FILE_PHASE_LABEL = {
    "inoltro": "File: invio la richiesta al modello.",
    "attesa": "File: il modello scrive il contenuto dell'allegato.",
    "pensiero": "File: il modello sta ragionando sul contenuto.",
    "strumento": "File: creo e verifico l'allegato.",
}

TOOL_REQUEST = re.compile(
    r"(?i)(?:"
    r"\b(?:crea|creare|costruisc\w*|costruire|metti\w*|mettere|salva|salvare|esporta|esportare)\b.{0,48}\b(?:file|nota|pdf|documento|csv|foglio)\b|"
    r"\b(?:create|save|export)\b.{0,48}\b(?:file|note|pdf|document|csv|sheet)\b"
    r")"
)
# The person asks to look something up on the web. The answer must come from the search, so the turn
# thinks: without thinking, Heavy answered from memory and named a source it never opened (live
# final27, 2026-11-02). A verb of looking, at most two words, then the place.
WEB_REQUEST = re.compile(
    r"(?i)\b(?:cerca\w*|guarda\w*|controlla\w*|verifica\w*|search\w*|look|check)\b(?:\s+\w+){0,2}?\s+"
    r"(?:(?:in|su|sulla)\s+rete|(?:sul|nel|on\s+the|the)\s+web|web|online|on-line|(?:su|in|on\s+the)\s+internet)\b"
)
ANALYSIS_REQUEST = re.compile(
    r"(?i)(?:"
    r"\b(?:spiega|spiegami|riassumi|riassumere|confronta|paragona|analizza|perch[eé]|motiva|valuta)\b|"
    r"\b(?:explain|summarize|summarise|compare|analyze|analyse|why|discuss)\b"
    r")"
)
COPY_REQUEST = re.compile(
    r"(?i)(?:"
    r"rispondi\s+(?:soltanto|solo|esclusivamente)|"
    r"scrivi\s+(?:soltanto|solo|esattamente)|"
    r"copia\s+(?:soltanto|solo)|"
    r"reply\s+(?:with\s+)?only|"
    r"respond\s+(?:with\s+)?only|"
    r"answer\s+(?:with\s+)?only|"
    r"write\s+only"
    r")"
)
LOOKUP = re.compile(
    r"(?i)\b(?:codice|code|nome|name|data|date|titolo|title|quantit[aà]|citt[aà]|city|parola|word|numero|number|cifra)\b"
)
IN_SOURCE = re.compile(
    r"(?i)(?:nel documento|nel file|nel testo|nell['’]allegato|in the (?:file|document|attachment|text)|on the page)"
)
CALC_INTENT = re.compile(
    r"(?i)\b(?:calcola|calculate|compute|quanto\s+fa|quanto\s+vale)\b"
)
# Words that name code: a question about code that computes something («in quali righe si calcola la
# media») asks where it is computed, not for the value (live final27s, 2026-11-03).
NAMES_CODE = re.compile(
    r"(?i)\b(?:righ[ae]|line|lines|funzion\w*|function\w*|codice|code|script|progett\w*|project|modul\w*|module|"
    r"metod\w*|method\w*|class[ei]|class|variabil\w*|variable\w*|sorgent\w*)\b"
)
# Asking for a calculation in more words ("…e fammi vedere i passaggi") still names one
# expression; a date is not one (2026-12-25 would compute 1989).
CALC_WORDS = re.compile(r"(?i)\b(?:calcol\w*|calculat\w*|comput\w*|quanto\s+(?:fa|fanno|vale|viene))\b")
DATE = re.compile(r"\d{1,4}([-/.])\d{1,2}\1\d{1,4}")
QUESTION = re.compile(
    r"(?i)\?|\b(?:perch[eé]|come\s+mai|why|how|quale|qual\s+[eè]|what|which)\b"
)


class Decision:
    def __init__(self, kind, verified="", expression="", shown=""):
        self.kind = kind
        self.think = THINK[kind]
        self.limit_s = LIMIT_S[kind]
        self.verified = verified or ""
        self.expression = expression or ""
        self.shown = shown or self.verified

    @property
    def calculation_ok(self):
        return self.kind == CALCULATION and bool(self.verified)


def choose(text, has_files=False, routed=False):
    """One kind for this request. Thinking follows the kind.

    routed: the request router already decided this is not a developer job, so
    the keyword developer rules must not overrule it.
    """
    body = text or ""
    if rea_request({'user_message': body}) or (not routed and developer_request({'user_message': body})):
        return Decision(DEVELOPER)
    found = extract(body)
    embedded = extract(body, embedded=True)
    if WEB_REQUEST.search(body):
        return Decision(ANALYSIS)
    if TOOL_REQUEST.search(body):
        verified = ""
        expression = ""
        if embedded and embedded.ok and len(body) <= 240:
            verified = embedded.text
            expression = embedded.expression
        return Decision(TOOL, verified, expression)
    if found and found.ok:
        return Decision(CALCULATION, found.text, found.expression, found.shown)
    # A calculation is a value the calculator produced. A request to compute that it cannot work out
    # (an area, a loan instalment, a price, a division by zero) is the model's to answer, with its tools
    # and thinking: as a calculation its answer was replaced by «Non ho un calcolo verificato» (audit
    # 2026-11-29).
    if found and not found.ok:
        return Decision(ANALYSIS)
    if embedded and embedded.ok and CALC_WORDS.search(body) and not DATE.search(body):
        return Decision(CALCULATION, embedded.text, embedded.expression, embedded.shown)
    if CALC_INTENT.search(body) and not NAMES_CODE.search(body):
        return Decision(ANALYSIS)
    if ANALYSIS_REQUEST.search(body):
        return Decision(ANALYSIS)
    if COPY_REQUEST.search(body):
        return Decision(EXTRACTION)
    if has_files and (LOOKUP.search(body) or IN_SOURCE.search(body)):
        return Decision(EXTRACTION)
    if QUESTION.search(body):
        return Decision(ANALYSIS)
    return Decision(EXTRACTION)


def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") in ("text", "input_text"):
                parts.append(str(part.get("text") or ""))
        return "\n".join(part for part in parts if part)
    return ""


def latest_user_text(body):
    """The question this turn is answering.

    The window often sends that question as user_message and puts only the
    standing instructions in messages. Reading messages alone misses it.
    """
    if not isinstance(body, dict):
        return ""
    direct = body.get("user_message")
    if isinstance(direct, str) and direct.strip():
        return direct
    if isinstance(direct, dict):
        text = _text_of(direct.get("content"))
        if text.strip():
            return text
    messages = body.get("messages")
    if not isinstance(messages, list):
        return ""
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        return _text_of(message.get("content"))
    return ""


def has_files(body):
    if not isinstance(body, dict):
        return False
    groups = []
    if isinstance(body.get("files"), list):
        groups.append(body["files"])
    metadata = body.get("metadata")
    if isinstance(metadata, dict) and isinstance(metadata.get("files"), list):
        groups.append(metadata["files"])
    direct = body.get("user_message")
    if isinstance(direct, dict) and isinstance(direct.get("files"), list):
        groups.append(direct["files"])
    for message in body.get("messages") or []:
        if isinstance(message, dict) and isinstance(message.get("files"), list):
            groups.append(message["files"])
    return any(isinstance(item, dict) and item.get("type") == "file" for group in groups for item in group)


def _ensure_system(body, text):
    messages = body.get("messages")
    if not isinstance(messages, list):
        return
    for message in messages:
        if isinstance(message, dict) and text[:28] in str(message.get("content") or ""):
            return
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        if message.get("role") == "system" and isinstance(content, str):
            if any(mark in content for mark in (MARKER, UNVERIFIED_MARK, MARKER_EN, UNVERIFIED_MARK_EN)):
                return
            message["content"] = content.rstrip() + "\n" + text
            return
    messages.insert(0, {"role": "system", "content": text})


def apply_request(body, sent=None):
    """Set thinking on this request and name a verified value when there is one.

    `sent`: the request as the host sent it, when the caller has since added to the person's message (the
    host's route is bound to the text it routed; live test 2026-11-30, item 20: with the language reminder
    appended an SQL file request read as a project and lost write_file). Decided on it, applied to `body`."""
    if not isinstance(body, dict):
        return choose("")
    source = sent if isinstance(sent, dict) else body
    rea = rea_request(source)
    developer = rea or developer_request(source)
    contract = None if rea else requested_file(source)
    decision = Decision(DEVELOPER) if developer else Decision(TOOL) if contract else choose(latest_user_text(source), has_files=has_files(source), routed=route_of(source) is not None)
    options = body.get("options")
    if not isinstance(options, dict):
        options = {}
        body["options"] = options
    options["think"] = decision.think
    body["think"] = decision.think
    if developer:
        body['tool_ids'] = []
        body['features'] = {**(body.get('features') or {}), 'web_search': False, 'memory': False}
        for key in ('tools', 'functions', 'tool_choice', 'function_call', 'tool_servers'):
            body.pop(key, None)
        rea_system = REA_SYSTEM_EN if earendel_english() else REA_SYSTEM
        _ensure_system(body, rea_system if developer.get('skill_id') == 'rea.static.feature' else developer_instruction(developer, earendel_english()))
    elif contract:
        if contract.get('skill_id'):
            restrict_text_export(body, contract)
        body['tool_ids'] = ['write_file']
        features = body.get('features') or {}
        # A file made from a web page keeps the web tools (fetch_url, search_web come with web_search).
        web = not contract.get('skill_id') and names_web_source(latest_user_text(source))
        body['features'] = {**features, 'web_search': bool(web), 'memory': False}
        _ensure_system(body, file_instruction(contract) + (' ' + web_file_note() if web else ''))
    if decision.kind == CALCULATION:
        # Exact local arithmetic needs neither search-query generation nor tools.
        # Those pre-generation tasks delay the result and can swallow cancellation.
        features = body.get("features")
        if isinstance(features, dict):
            body["features"] = {**features, "web_search": False, "memory": False}
        body["tool_ids"] = []
    english = earendel_english()
    if decision.verified:
        only = "Write only that value, without calculating it again." if english else "Scrivi soltanto quel valore, senza ricalcolarlo."
        _ensure_system(body, f"{MARKER_EN if english else MARKER} {decision.verified}. {only}")
    elif decision.kind == CALCULATION:
        _ensure_system(body, f"{UNVERIFIED_MARK_EN} {UNVERIFIED_EN}" if english else f"{UNVERIFIED_MARK} {UNVERIFIED}")
    return decision


def model_answer_passes(user_text, answer, has_files=False):
    """A fast reply is not accepted unless the calculator verified that number."""
    decision = choose(user_text, has_files=has_files)
    if decision.kind != CALCULATION or not decision.verified:
        return False
    return answer_matches(answer, decision.verified)


def extend(turn, prose, now):
    """A growing visible answer is progress: give it its limit again, up to the ceiling."""
    if turn.get("kind") not in STREAMING or turn.get("file_contract"):
        return
    if len(prose or "") <= turn.get("shown_chars", 0):
        return
    turn["shown_chars"] = len(prose)
    started = turn.get("started_at", now)
    ceiling = started + CEILING_S + turn.get("read_s", 0)
    turn["deadline"] = min(ceiling, max(turn.get("deadline", now), now + LIMIT_S[turn["kind"]]))
    turn["limit_s"] = turn["deadline"] - started


def expired(turn, prose, now):
    """What streamed stays, declared incomplete; reasoning alone is never shown as an answer."""
    seconds = int(now - turn.get("started_at", now))
    shown = (turn.get("shown") or prose or "").strip() if turn.get("kind") in STREAMING else ""
    if shown:
        if shown.count("```") % 2:
            shown += "\n```"
        notice = INCOMPLETE.format(seconds=seconds)
        return {"outcome": "scaduta", "text": f"{shown}\n\n---\n\n{notice}", "notice": notice,
                "accept": False, "wait": False, "replaced": True}
    if turn.get("kind") in STREAMING and turn.get("thought_seen"):
        text = THOUGHT_EXPIRED.format(seconds=seconds)
        return {"outcome": "scaduta", "text": text, "accept": False, "wait": False, "replaced": True}
    return {"outcome": "scaduta", "text": EXPIRED, "accept": False, "wait": False, "replaced": True}


def resolution(turn, prose, finished, now):
    """What may be shown. A wrong number, a timeout, and a failure stay declared."""
    if turn.get("outcome") == "annullata" or (
        turn.get("cancelled") and turn.get("phase") == "annullata"
    ):
        return {"outcome": "annullata", "text": CANCELLED, "accept": False, "wait": False, "replaced": False}

    kind = turn.get("kind")
    deadline = turn.get("deadline")
    late = deadline is not None and now >= deadline
    verified = turn.get("verified") or ""
    shown = turn.get("verified_text") or verified

    if kind == DEVELOPER:
        if late or turn.get('error'):
            return {'outcome': 'fallita', 'text': DEVELOPER_FAILURE, 'accept': False, 'wait': False, 'replaced': True}
        # Only the host developer job can publish a verified project receipt.
        return {'outcome': '', 'text': '', 'accept': False, 'wait': True, 'replaced': False}

    if kind == CALCULATION:
        if not finished and not late:
            return {"outcome": "", "text": "", "accept": False, "wait": True, "replaced": False}
        if not verified:
            return {"outcome": "fallita", "text": UNVERIFIED, "accept": False, "wait": False, "replaced": True}
        if answer_matches(prose, verified):
            return {"outcome": "risposta", "text": shown, "accept": True, "wait": False, "replaced": False}
        # Never cancel the provider during first-chat initialization. Once it
        # finishes (or the deadline expires), publish the authoritative result.
        return {"outcome": "risposta", "text": shown, "accept": False, "wait": False, "replaced": True}

    if turn.get('file_contract'):
        if late or turn.get('error'):
            return {'outcome': 'fallita', 'text': FILE_FAILURE, 'accept': False, 'wait': False, 'replaced': True}
        return {'outcome': '', 'text': '', 'accept': False, 'wait': True, 'replaced': False}
    if late:
        return expired(turn, prose, now)
    if finished and prose:
        return {"outcome": "risposta", "text": prose, "accept": True, "wait": False, "replaced": False}
    if turn.get("error"):
        return {"outcome": "fallita", "text": FAILED, "accept": False, "wait": False, "replaced": True}
    return {"outcome": "", "text": "", "accept": False, "wait": True, "replaced": False}


def attachment_bytes(body):
    """Bytes of the documents attached to the chat (each file once; images are not read as text)."""
    if not isinstance(body, dict):
        return 0
    groups = []
    metadata = body.get("metadata") if isinstance(body.get("metadata"), dict) else {}
    direct = body.get("user_message") if isinstance(body.get("user_message"), dict) else {}
    for files in (body.get("files"), metadata.get("files"), direct.get("files")):
        if isinstance(files, list):
            groups.append(files)
    for message in body.get("messages") or []:
        if isinstance(message, dict) and isinstance(message.get("files"), list):
            groups.append(message["files"])
    seen, total = [], 0
    for item in (i for g in groups for i in g):
        if not isinstance(item, dict) or item.get("type") != "file":
            continue
        file = item.get("file") if isinstance(item.get("file"), dict) else {}
        meta = file.get("meta") if isinstance(file.get("meta"), dict) else {}
        kind = next((v for v in (item.get("content_type"), meta.get("content_type")) if isinstance(v, str)), "")
        if kind.startswith("image/"):
            continue
        ident = next((v for v in (item.get("id"), file.get("id")) if isinstance(v, str)), "")
        if ident:
            if ident in seen:
                continue
            seen.append(ident)
        size = next((v for v in (item.get("size"), meta.get("size"), file.get("size"))
                     if isinstance(v, (int, float)) and not isinstance(v, bool)), 0)
        total += int(max(size, 0))
    return total


def read_s(body):
    """Seconds the model may spend reading the attachments before its first word."""
    return math.ceil(attachment_bytes(body) / BYTES_PER_TOKEN / READ_TOKENS_PER_S)


def attach_decision(turn, body, now):
    rea = rea_request(body)
    developer = rea or developer_request(body)
    contract = None if rea else requested_file(body)
    decision = Decision(DEVELOPER) if developer else Decision(TOOL) if contract else choose(latest_user_text(body), has_files=has_files(body), routed=route_of(body) is not None)
    turn['developer_contract'] = developer
    turn["file_contract"] = contract
    route = route_of(body)
    turn["route"] = (route or {}).get("route") or ""
    turn["route_source"] = (route or {}).get("source") or ""
    turn["kind"] = decision.kind
    turn["think"] = decision.think
    read = read_s(body) if decision.kind in STREAMING else 0
    turn["read_s"] = read
    turn["limit_s"] = decision.limit_s + read
    turn["deadline"] = now + decision.limit_s + read
    turn["started_at"] = now
    turn["phase"] = "calcolo" if decision.kind == CALCULATION else "inoltro"
    turn["verified"] = decision.verified
    turn["verified_text"] = decision.shown
    turn["outcome"] = ""
    turn["notice"] = ""
    turn["settled"] = False
    return decision


ROUTE_NAMES = {"develop": "progetto", "file": "file", "chat": "chat"}
ROUTE_SOURCES = {
    "model": "scelto dal modello",
    "project": "modalità Progetto",
    "unavailable": "il modello non ha scelto in tempo",
    "project_unavailable": "modalità Progetto, il modello non ha risposto",
    "clarification": "risposta alle domande del progetto",
}
JOB_PHASE_TEXT = {
    "preparing": "Progetto: preparo gli strumenti",
    "generation": "Progetto: genero le modifiche",
    "check": "Progetto: eseguo build e test",
    "review": "Progetto: eseguo la review statica",
    "export": "Progetto: verifico gli artefatti",
}


def _count(value, limit):
    return value if type(value) is int and 0 <= value <= limit else None


def _clock(ms):
    seconds = ms // 1000
    return f"{seconds // 60}:{seconds % 60:02d}"


def status_line(live):
    """One line saying what a turn is doing, from a turn's progress values, shown inside the answer
    (S4, 2026-10-28: it was a floating box over the sidebar). Clocks alone never imply finished
    work; job counts appear only when they are consistent; no model text, path or id is read."""
    elapsed = _count(live.get("elapsed_ms"), 3600000)
    detail = [] if elapsed is None else ["Tempo trascorso " + _clock(elapsed)]
    if live.get("route") in ROUTE_NAMES and live.get("route_source") in ROUTE_SOURCES:
        detail.append(f"Percorso: {ROUTE_NAMES[live['route']]} ({ROUTE_SOURCES[live['route_source']]})")
    progress = live.get("developer_progress")
    text = live.get("notice") or live.get("label") or ""
    if (not live.get("outcome") and live.get("phase") not in ("annullata", "fallita", "scaduta", "risposta")
            and isinstance(progress, dict) and progress.get("phase") in JOB_PHASE_TEXT):
        parts = [JOB_PHASE_TEXT[progress["phase"]]]
        round_, limit = _count(progress.get("round"), 1000), _count(progress.get("round_limit"), 1000)
        if round_ and limit and round_ <= limit:
            parts.append(f"tentativo {round_} di {limit}")
        started, completed = _count(progress.get("checks_started"), 1000000), _count(progress.get("checks_completed"), 1000000)
        passed, failed = _count(progress.get("checks_passed"), 1000000), _count(progress.get("checks_failed"), 1000000)
        if (started and completed is not None and completed <= started and passed is not None
                and failed is not None and passed + failed == completed):
            parts.append(f"verifiche totali concluse {completed}/{started} ({passed} riuscite, {failed} fallite)")
        text = " · ".join(parts)
        phase_elapsed = _count(progress.get("phase_elapsed_ms"), 3600000)
        if phase_elapsed is not None:
            detail.append("Fase " + _clock(phase_elapsed))
        output, thinking = _count(progress.get("output_bytes"), 67108864), _count(progress.get("thinking_bytes"), 67108864)
        if output is not None and thinking is not None and output + thinking > 0:
            detail.append("Dati ricevuti " + f"{output + thinking:,}".replace(",", ".") + " B")
        age = _count(progress.get("last_fragment_age_ms"), 3600000)
        if progress["phase"] in ("generation", "review"):
            if "last_fragment_age_ms" in progress and progress["last_fragment_age_ms"] is None:
                detail.append("Attendo i primi dati dal modello")
            elif age is not None:
                detail.append(f"Ultimo dato dal modello {age // 1000} s fa")
    return " · ".join([text] + detail) if text else ""


# Requests of each kind. The choice is the kind, not one measured sentence.
CASES = [
    ("Rispondi soltanto con 7.", False, EXTRACTION, False),
    ("Reply with only the word NORTH.", False, EXTRACTION, False),
    ("Copia soltanto questa parola, mantenendo l'accento: città", False, EXTRACTION, False),
    ('Rispondi esclusivamente con questo JSON: {"ok":true}', False, EXTRACTION, False),
    ("Quale bevanda scelgo di sera? Rispondi soltanto con il nome.", False, EXTRACTION, False),
    ("What is the current delivery city? Reply with only the city.", False, EXTRACTION, False),
    ("Qual è il codice riportato nel documento?", True, EXTRACTION, False),
    ("What date is written on the first page?", True, EXTRACTION, False),
    ("Nel testo c'è un identificativo. Scrivilo e basta.", True, EXTRACTION, False),
    ("Ciao", False, EXTRACTION, False),
    ("Spiega perché una somma non diventa esatta solo perché la risposta arriva prima.", False, ANALYSIS, True),
    ("Confronta questi due approcci e dimmi quale tiene il fatto distinto dall'ipotesi.", False, ANALYSIS, True),
    ("Riassumi in poche frasi il passaggio che ti incollo, e indica che cosa resta incerto.", False, ANALYSIS, True),
    ("Explain why a reply can be quick and still unusable.", False, ANALYSIS, True),
    ("Riassumi il contratto e spiega quale clausola pesa di più.", True, ANALYSIS, True),
    ("Compare the two proposals in the attachment and say which one to keep, and why.", True, ANALYSIS, True),
    ("Discuss the difference between copying a value and computing it.", False, ANALYSIS, True),
    ("Qual è la capitale di questo ragionamento?", False, ANALYSIS, True),
    ("(3 + 9) * 4 / 2", False, CALCULATION, False),
    ("Quanto fa 18 più 30? Rispondi soltanto con il numero.", False, CALCULATION, False),
    ("What is 20 divided by 4?", False, CALCULATION, False),
    ("Calcola 100 meno 37.", False, CALCULATION, False),
    ("2 più 3 più 4", False, CALCULATION, False),
    ("(2 * 3) + (4 * 5)", False, CALCULATION, False),
    ("9 times 8", False, CALCULATION, False),
    # Nothing the calculator can work out: the model answers (audit 2026-11-29).
    ("1 / 0", False, ANALYSIS, True),
    ("Calcola il totale.", False, ANALYSIS, True),
    ("Crea una nota breve, con un titolo e tre righe.", False, TOOL, False),
    ("Search the web and give me only the point, in one sentence.", False, ANALYSIS, True),
    ("Esporta un PDF con il verbale di oggi.", False, TOOL, False),
    ("Salva questo elenco in un file csv.", False, TOOL, False),
    ("Cerca sul web il prezzo del biglietto e dimmi solo la cifra che trovi.", False, ANALYSIS, True),
]

VALUES = {
    "(3 + 9) * 4 / 2": "24",
    "Quanto fa 18 più 30? Rispondi soltanto con il numero.": "48",
    "What is 20 divided by 4?": "5",
    "Calcola 100 meno 37.": "63",
    "2 più 3 più 4": "9",
    "(2 * 3) + (4 * 5)": "26",
    "9 times 8": "72",
}


def check():
    for text, files, kind, think in CASES:
        decision = choose(text, has_files=files)
        assert decision.kind == kind, (text, decision.kind, kind)
        assert decision.think is think, (text, decision.think)
        assert decision.limit_s == LIMIT_S[kind]
    for text, value in VALUES.items():
        decision = choose(text)
        assert decision.verified == value, (text, decision.verified, value)
        assert model_answer_passes(text, value)
        assert model_answer_passes(text, str(int(value) + 50) if value.isdigit() else "no") is False
    assert choose("1 / 0").verified == ""
    assert choose("Calcola il totale.").verified == ""
    assert model_answer_passes("1 / 0", "0") is False
    assert model_answer_passes("Calcola il totale.", "10") is False
    file_lookup = choose("Qual è il codice riportato nel documento?", has_files=True)
    file_analysis = choose("Riassumi il contratto e spiega quale clausola pesa di più.", has_files=True)
    assert file_lookup.think is False and file_analysis.think is True
    sample = {"messages": [{"role": "user", "content": "(3 + 9) * 4 / 2"}]}
    apply_request(sample)
    apply_request(sample)
    assert sample["options"]["think"] is False
    assert sample["think"] is False
    systems = [item["content"] for item in sample["messages"] if item["role"] == "system"]
    assert len(systems) == 1 and "24" in systems[0]
    print("ok")


if __name__ == "__main__":
    check()
