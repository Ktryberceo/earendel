"""Pure selection of an explicitly requested local developer workflow.

The caller resolves body.messages to the active branch before selection. Assistant
prose, caller metadata and saved sibling branches confer no permissions.
"""
import hashlib
import re

DEVELOPER_ID = 'developer.project'
DEVELOPER_VERSION = '1.0.0'
# Local 27B models generate ~8-10 tokens/s on an M2 Max: one complete Rust file
# takes ~7 minutes and each repair round several more. Fifteen minutes allowed
# only one repair; an hour lets the compile/fix loop actually converge.
DEVELOPER_LIMIT_S = 3600
DEVELOPER_INPUT_HELP = ('Descrivi il progetto da creare o modificare. Se vuoi usare un linguaggio specifico, indicane il nome. '
                        'Se dai un nome al progetto, usa lettere ASCII, cifre, trattini o underscore. Earendel sceglie la cartella di lavoro locale.')

_DEV_ACTION = re.compile(r'\b(?:costruisc\w*|costruire|realizz\w*|implement\w*|svilupp\w*|'
                     r'crea\w*|genera\w*|modific\w*|aggiorn\w*|corregg\w*|ripara\w*|'
                     r'compil\w*|migr\w*|verifica|verify|check|build|create|make|develop|modify|update|fix)\b', re.I)
_TARGET = re.compile(r'\b(?:app(?:licazione)?|progett\w*|frontend|front[ -]end|backend|back[ -]end|'
                     r'api|gioco|game|sito|website|interfaccia|programma|program|software|'
                     r'eseguibile|executable|build|project|server|servizio|service|sorgenti|sources|sqlite|database)\b', re.I)
_EXCLUDE = re.compile(r"\b(?:non\s+(?:\w+\s+){0,3}(?:costru\w*|crea\w*|implement\w*|"
                      r"svilupp\w*|modific\w*|compil\w*|genera\w*|verific\w*|verify|check|esegu\w*|avvia\w*|mett\w*|salva\w*|esporta\w*|continu\w*|proced\w*)|"
                      r"senza\s+(?:creare|costruire|implementare|compilare)|do not|don't|"
                      r"without\s+(?:creating|building)|come\s+(?:(?:si|posso|faccio\s+a)\s+)?"
                      r"(?:costru\w*|crea\w*|implement\w*|svilupp\w*|compil\w*|verific\w*|verify|check)|"
                      r"how\s+(?:to|do|can)|spiega\w*|explain|tutorial|esempio|example|"
                      r"ipotetic\w*|hypothetical|potresti\s+solo\s+descrivere)\b", re.I)
_CANCEL = re.compile(r'(?:^|[.;!?,])\s*(?:(?:ma|but)\s+)?'
                     r'(?:annulla(?:\s+(?:(?:la|il|questa|questo)\s+)?'
                     r'(?:richiesta|lavoro|progetto|task|operazione|tutto))?|'
                     r'cancel(?:\s+(?:(?:the|this)\s+)?(?:request|task|work|job|operation|everything|it))?|'
                     r'ferma\s+(?:il\s+)?(?:lavoro|progetto|task)|'
                     r'stop(?:\s+(?:(?:the|this)\s+)?(?:work|task|job|operation|everything|it))?)'
                     r'(?=\s*(?:[.;!?]|$))', re.I)
_SOURCE_PRESERVATION = re.compile(
    r"\b(?:non\s+modificare|do\s+not\s+modify|don't\s+modify)\s+"
    r"(?:(?:il\s+file|the\s+file|file)\s+)?"
    r"(?P<path>(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_][A-Za-z0-9_.-]*"
    r"\.(?:rs|py|js|mjs|cjs|ts|tsx|jsx|html|css|json))"
    r"(?=\s*(?:[.;!?]|$)|\s+(?:e|and)\s+(?:non\s+\w*(?:are|ere|ire)\b|"
    r"do\s+not\b|don't\b|(?:mantieni|conserva|preserva|keep|preserve|retain)\b))", re.I)
_FOLLOW = re.compile(r"^(?:(?:ok|s[iì]|yes|bene|va bene)[,!. ]*)?"
                     r"(?:vai|procedi|fallo|continua|go ahead|do it|continue)\b|"
                     r"^(?:e\s+poi\s+)?(?:metti|salva|compila|avvia|esegui|lancia|"
                     r"modific\w*|aggiorn\w*|corregg\w*|ripara\w*|aggiung\w*)\b", re.I)
_BUILD = re.compile(r'\b(?:compil\w*|build|eseguibile|executable|binario|binary)\b', re.I)
_LAUNCH = re.compile(r'\b(?:avvia\w*|esegui\w*|lancia\w*|launch|run|start|giocabile|playable)\b', re.I)
# A Rust program the user wants to see is a native window app, even when the
# request never says "avvia/esegui". Command-line or library requests stay CLI.
_RUST_VISIBLE = re.compile(r'\b(?:finestr\w*|window\w*|desktop|scrivania|schermo|screen|mostr\w*|'
                           r'visualizz\w*|contatore|counter|grafic\w*|gui|display|show\w*|disegn\w*|draw\w*|'
                           r'tempo reale|real[- ]time)\b', re.I)
_RUST_CLI = re.compile(r'\b(?:riga di comando|command[- ]line|cli|terminale|terminal|librer\w*|library|crate)\b', re.I)
_DESKTOP = re.compile(r'\b(?:mett\w*|salva\w*|esporta\w*|copia\w*|put|save|export|copy)\b'
                      r'.{0,120}\b(?:desktop|scrivania)\b|'
                      r'\b(?:eseguibile|binario|executable)\b.{0,30}\b(?:sul|su|on|to)\s+(?:the\s+)?(?:desktop|scrivania)\b', re.I)
_SLUG = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z')


def _text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return '\n'.join(p['text'] for p in value if isinstance(p, dict) and isinstance(p.get('text'), str))
    return ''


def normalize_developer_intent(text):
    """Remove presentation and quoted data only for intent classification."""
    text = _text(text).replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`]*`', ' ', text, flags=re.S)
    text = re.sub(r'(?m)^\s*>.*$', ' ', text)
    text = re.sub(r'"[^"\n]*"|“[^”\n]*”|«[^»\n]*»|(?<!\w)\x27[^\x27\n]*\x27(?!\w)', ' ', text)
    text = re.sub(r'(?m)^\s*(?:[-*+]\s+|\d+[.)]\s+)+', '', text)
    return ' '.join(text.split()).strip(' *')


def _current(body):
    direct = body.get('user_message')
    if direct is not None:
        return _text(direct.get('content')) if isinstance(direct, dict) else _text(direct)
    return next((_text(m.get('content')) for m in reversed(body.get('messages') or [])
                 if isinstance(m, dict) and m.get('role') == 'user'), '')


def _branch_users(body, current):
    messages = [m for m in body.get('messages') or [] if isinstance(m, dict)]
    direct = body.get('user_message')
    # If graph identities remain, only explicit ancestors may be consulted.
    if isinstance(direct, dict) and 'parentId' in direct and any(m.get('id') for m in messages):
        by_id = {m['id']: m for m in messages if isinstance(m.get('id'), str)}
        chain, visited, parent = [], set(), direct.get('parentId')
        while isinstance(parent, str) and parent not in visited and parent in by_id:
            visited.add(parent)
            item = by_id[parent]
            chain.append(item)
            parent = item.get('parentId')
        messages = list(reversed(chain))
    users = [_text(m.get('content')) for m in messages if m.get('role') == 'user']
    if users and users[-1] == current:
        users.pop()
    return users


def _source_only(intent):
    head = re.split(r'\b(?:con\s+(?:questo|il|seguente)\s+contenuto|contenente|with\s+(?:this\s+)?content)\b', intent, maxsplit=1, flags=re.I)[0]
    # A filename such as backend.py or progetto.rs is not a project request.
    target_head = re.sub(r'\b(?:chiamato|named)\s+\S+', ' ', head, flags=re.I)
    target_head = re.sub(r'\b[A-Za-z0-9_.-]+\.(?:rs|py|js|ts|html|css|json|txt|md)\b', ' ', target_head, flags=re.I)
    return (bool(re.match(r'(?:crea\w*|costruisc\w*|costruire|metti\w*|mettere|genera\w*|salva\w*|create|save)\s+(?:un\s+|a\s+)?file\b', head, re.I))
            and not _TARGET.search(target_head))


def _excluded(intent):
    return bool(_EXCLUDE.search(intent) or _CANCEL.search(intent)
                or re.match(r'^(?:parliamo|discutiamo|considera|valuta|discuss|consider)\b', intent, re.I)
                or re.match(r"^(?:non\s+|do\s+not\s+|don't\s+)migr\w*\b", intent, re.I)
                or re.search(r'\bcome\s+(?:(?:si|posso|faccio\s+a)\s+)?migr\w*\b', intent, re.I))


def migration_requested(text):
    """Current explicit SQLite action only; selected data is not authorization."""
    intent = _selection_intent(text)
    # Project names and filenames are data, not durable-action verbs. A bare
    # infinitive inside discussion does not authorize changing copied data.
    intent = re.sub(r'\b(?:progetto|project)\s+(?:chiamato|denominato|named)\s+\S+', ' ', intent, flags=re.I)
    intent = re.sub(r'\b[\w.-]+\.(?:sql|sqlite|sqlite3|db)\b', ' ', intent, flags=re.I)
    if re.match(r'^(?:parliamo|discutiamo|considera|valuta|discuss|consider)\b', intent, re.I):
        return False
    action = re.search(r"(?:^|[.;!?]|\b(?:e|poi|and|then))\s*"
                       r"(?:(?:ok|s[iì]|puoi|per favore|please)\s+)*"
                       r"(?:migra(?:la|lo)?|migrate)(?![\w-])|"
                       r"^(?:(?:voglio|vorrei|puoi)\s+migrare|(?:want to|I want to|can you|could you)\s+migrate)(?![\w-])", intent, re.I)
    return bool(action and not _excluded(intent) and re.search(r'\bsqlite\b', intent, re.I)
                and not re.search(r"\b(?:non\s+(?:\w+\s+){0,3}|do\s+not\s+|don't\s+|senza\s+)migr\w*\b", intent, re.I))


def source_verification_requested(text):
    """An explicit current check with global byte preservation, not a repair.

    This only removes write permission. Quoted instructions, partial-file
    constraints and conflicting requests cannot select the narrower workflow.
    SQL must already exist when the current action requests a migration.
    """
    intent = normalize_developer_intent(text)
    if (not intent or _CANCEL.search(intent)
            or re.search(r'\b(?:spiega\w*|explain|tutorial|esempio|example|ipotetic\w*|hypothetical)\b', intent, re.I)
            or re.match(r'^(?:parliamo|discutiamo|considera|valuta|discuss|consider|how\b|come\b)', intent, re.I)
            or re.search(r"\b(?:non\s+|do\s+not\s+|don't\s+)(?:verific\w*|check|verify|migr\w*|conserv\w*|preserv\w*|keep|retain|mantien\w*)\b", intent, re.I)
            or re.search(r'\b(?:aggiung\w*|add|adding|crea\w*|create|genera\w*|generate|implement\w*|ripara\w*|repair|corregg\w*|fix|riscrivi|rewrite|svilupp\w*|develop)\b', intent, re.I)
            or re.search(r'\b(?:tranne|eccetto|except|excluding)\b', intent, re.I)
            or re.search(r'\b(?:nuov\w*|new|additional)\s+(?:source\s+)?(?:file|test\w*|feature\w*|funzion\w*|endpoint\w*)\b', intent, re.I)
            or re.search(r'\b(?:modific\w*|modify|edit|change|aggiorn\w*|update)\s+(?:(?:il|i|gli|the|existing)\s+)*(?:sorgenti|sources|source|file|files|codice|code)\b', intent, re.I)):
        return False
    preserved = False
    for clause in re.split(r'[.!?;]', intent):
        if re.search(r'\b(?:solo|only|tranne|eccetto|except|excluding)\b', clause, re.I):
            continue
        if (re.search(r'\b(?:conserva|mantieni|preserva|keep|preserve|retain)\b', clause, re.I)
                and re.search(r'\b(?:tutti\s+(?:\w+\s+){0,4}sorgenti|all\s+(?:(?:the|existing|current|original|project)\s+)*(?:sources|source\s+files|files))\b', clause, re.I)
                and re.search(r'\b(?:byte[ -]per[ -]byte|byte[ -]for[ -]byte|invariat\w*|unchanged|intatt\w*)\b', clause, re.I)):
            preserved = True
            break
    if not preserved:
        return False
    if migration_requested(text):
        return bool(re.search(r'\b(?:sql|[\w.-]+\.sql)\b.{0,35}\b(?:esistente|esistenti|existing)\b|'
                              r'\bexisting\s+(?:sql|[\w.-]+\.sql|migration\s+(?:sql|script))\b', intent, re.I))
    return bool(re.search(r'(?:^|[.;!?]|\b(?:e|poi|and|then))\s*(?:please\s+)?(?:verifica|verify|check)\b', intent, re.I))


def _selection_intent(text):
    """Keep narrow secondary source-preservation constraints out of selection.

    Only an earlier explicit positive project action permits masking. Leading
    negations, discussion, contradictory file mentions and other exclusions
    remain barriers. Original request bytes still carry every constraint.
    """
    intent = normalize_developer_intent(text)
    selected = intent
    for match in _SOURCE_PRESERVATION.finditer(intent):
        prefix = selected[:match.start()]
        other = intent[:match.start()] + intent[match.end():]
        same_path = re.search(r'(?<![\w./-])' + re.escape(match['path']) + r'(?![\w/-])', other, re.I)
        if (not _excluded(prefix) and not _source_only(prefix) and not same_path
                and re.search(r'(?:[.;,:!?]\s*(?:(?:ma|but)\s+)?|\b(?:e|and|ma|but)\s+)$', prefix, re.I)
                and _DEV_ACTION.search(prefix) and _TARGET.search(prefix)):
            selected = selected[:match.start()] + ' ' * (match.end() - match.start()) + selected[match.end():]
    return selected


def _explicit(text):
    intent = _selection_intent(text)
    return bool(intent and not _excluded(intent) and not _source_only(intent)
                and _DEV_ACTION.search(intent) and _TARGET.search(intent))


_UNSUPPORTED = re.compile(r'\b(?:in|using|con|with)\s+(?:(?:go|golang|java|kotlin|swift|ruby|php)\b|(?:c\+\+|c#)(?!\w))', re.I)


def _named_runtimes(intent):
    return {runtime for runtime, pattern in [('rust', r'\brust\b'), ('python', r'\bpython(?:3)?\b'),
                                             ('node', r'\b(?:node(?:\.js)?|javascript|typescript|react|vue|svelte)\b')]
            if re.search(pattern, intent, re.I)}


def _default_runtime(request, role, route):
    """The runtime of a project whose language nobody named, or None when someone named one.

    People rarely say "in Python" for a small converter (S4, 2026-10-28: such a request was refused
    with the input help). A program with a window gets Rust, because the host's macOS kit is Rust;
    anything else gets Python. Two languages, an unsupported one, or a frontend/backend role
    keep their own outcome.
    """
    if route.get('runtime') in ('rust', 'python', 'node') or role != 'development':
        return None
    intent = _selection_intent(request)
    if _named_runtimes(intent) or _UNSUPPORTED.search(intent):
        return None
    return 'rust' if route.get('graphical') else 'python'


def _contract(request):
    intent = _selection_intent(request)
    front = bool(re.search(r'\b(?:frontend|front[ -]end|sito|website|interfaccia)\b', intent, re.I))
    back = bool(re.search(r'\b(?:backend|back[ -]end|api|server|servizio|service)\b', intent, re.I))
    role = 'frontend' if front and not back else 'backend' if back and not front else 'development'
    runtimes = _named_runtimes(intent)
    runtime = next(iter(runtimes)) if len(runtimes) == 1 else (None if runtimes else 'node' if role == 'frontend' else 'python' if role == 'backend' else None)
    graphical = runtime == 'rust' and bool(_RUST_VISIBLE.search(intent)) and not _RUST_CLI.search(intent)
    result = {'skill_id': DEVELOPER_ID, 'skill_version': DEVELOPER_VERSION,
              'request': request, 'request_sha256': hashlib.sha256(request.encode('utf-8')).hexdigest(),
              'role': role, 'runtime': runtime, 'project_slug': None,
              'needs_build': bool(_BUILD.search(intent) or graphical
                                  or (runtime == 'rust' and re.search(r'\b(?:giocabile|playable)\b', intent, re.I))),
              'needs_launch': bool(_LAUNCH.search(intent) or graphical), 'export_desktop': bool(_DESKTOP.search(intent)),
              'needs_migration': migration_requested(request),
              'source_readonly': source_verification_requested(request),
              'limit_s': DEVELOPER_LIMIT_S,
              'prerequisites': {'rust': ['cargo', 'rustc'], 'python': ['python3'], 'node': ['node']}.get(runtime, [])}
    names = re.findall(r'\b(?:progetto|project)\s+(?:chiamato|denominato|named)\s+("[^"\n]*"|“[^”\n]*”|\S+)', request, re.I)
    if names:
        names = [n.strip('"“”').rstrip('.,;:') for n in names]
        if len(set(names)) == 1 and _SLUG.fullmatch(names[0]):
            result['project_slug'] = names[0]
        else:
            result.update(skill_error='input_invalid', help=DEVELOPER_INPUT_HELP)
    if len(runtimes) > 1 or runtime is None or _UNSUPPORTED.search(intent) or re.search(r'(?<!\w)/(?:Users|tmp|private|home|var|etc)(?:/|\b)|\b[A-Za-z]:[\\/]', intent):
        result.update(skill_error='input_invalid', help=DEVELOPER_INPUT_HELP)
    return result


# Routes decided by chat_agent for message texts seen by this process, so a
# follow-up can recognise its model-routed ancestor. Bounded, newest last.
_ROUTES = {}
_ROUTES_MAX = 256


# Project routes also survive a restart of the app: chat_agent saves kept_routes() to a private
# file and gives them back through restore_routes(). Only text hashes and decisions are kept.
_KEPT_FIELDS = ('route', 'runtime', 'graphical', 'desktop', 'source', 'text_sha256')


def remember_route(text, route):
    key = hashlib.sha256((text or '').encode('utf-8')).hexdigest()
    _ROUTES.pop(key, None)
    _ROUTES[key] = route
    while len(_ROUTES) > _ROUTES_MAX:
        _ROUTES.pop(next(iter(_ROUTES)))


def kept_routes():
    return {key: {field: route[field] for field in _KEPT_FIELDS if field in route}
            for key, route in _ROUTES.items()
            if isinstance(route, dict) and route.get('route') == 'develop'
            and not route.get('clarifies') and route.get('source') != 'clarification'}


def restore_routes(kept):
    for key, route in (kept.items() if isinstance(kept, dict) else []):
        if isinstance(key, str) and re.fullmatch(r'[0-9a-f]{64}', key) and isinstance(route, dict) \
                and route.get('route') == 'develop':
            _ROUTES.setdefault(key, {field: route[field] for field in _KEPT_FIELDS if field in route})


def clear_routes():
    _ROUTES.clear()


def route_of(body, text=None):
    """The router's decision for this body's current message, or None (use keywords)."""
    text = _current(body) if text is None else text
    key = hashlib.sha256((text or '').encode('utf-8')).hexdigest()
    route = body.get('earendel_route') if isinstance(body, dict) else None
    if isinstance(route, dict) and route.get('text_sha256') == key and route.get('route') in ('develop', 'file', 'chat', 'command'):
        return route
    remembered = _ROUTES.get(key)
    # A clarification carries another turn's original request: valid only in its own body.
    return None if remembered and (remembered.get('clarifies') or remembered.get('source') == 'clarification') else remembered


def _clarifies(body, route):
    """The original request a host clarification route continues, or None.

    Only the host-set route in this very body counts (task_loop strips any client copy), with
    source 'clarification', for a user message whose parent is the receipt's assistant message.
    """
    if not isinstance(body, dict) or body.get('earendel_route') is not route or route.get('source') != 'clarification':
        return None
    direct = body.get('user_message')
    parent = direct.get('parentId') if isinstance(direct, dict) else None
    text = route.get('clarifies')
    if not isinstance(text, str) or not text.strip() or not parent or route.get('parent_id') != parent:
        return None
    return text


def _routed_contract(request, route):
    """A contract for a model-routed request: keyword rules no longer decide selection.

    The model supplies runtime, graphical and Desktop; explicit formats (project
    name, SQLite migration, read-only verification) keep their exact parsers.
    """
    result = _contract(request)
    runtime = route.get('runtime') if route.get('runtime') in ('rust', 'python', 'node') else None
    runtime = runtime or _default_runtime(request, result['role'], route)
    if runtime:
        result['runtime'] = runtime
        result['prerequisites'] = {'rust': ['cargo', 'rustc'], 'python': ['python3'], 'node': ['node']}[runtime]
        named = re.search(r'\b(?:progetto|project)\s+(?:chiamato|denominato|named)\s', request, re.I)
        if result.get('skill_error') and not (named and result['project_slug'] is None):
            result.pop('skill_error', None)
            result.pop('help', None)
    graphical = bool(route.get('graphical')) and result['runtime'] == 'rust'
    # The model's reading decides whether there is a window to watch, not keywords: "me li mostri
    # a gruppi" made a command-line duplicate finder a window app (0.2.8, 2026-10-23).
    result['needs_launch'] = graphical
    result['needs_build'] = bool(result['needs_build'] or graphical)
    result['export_desktop'] = bool(result['export_desktop'] or route.get('desktop'))
    # The project is always made in Earendel's own workspace: a request that places it in one of the
    # person's folders is refused. A folder the program will read ("lo userei su cartelle come
    # questa: /Users/…") is not a place for the project (0.2.17 native round): the job gets the
    # request with the path left out, so neither the actor nor the review reaches for it.
    if result['runtime'] is None or re.search(_PLACED_AT + _HOST_PATH, request, re.I):
        result.update(skill_error='input_invalid', help=DEVELOPER_INPUT_HELP)
    elif re.search(_HOST_PATH, request):
        result['request'] = re.sub(_HOST_PATH + r'\S*', 'una cartella della persona', request)
        result['request_sha256'] = hashlib.sha256(result['request'].encode('utf-8')).hexdigest()
    return result


_HOST_PATH = r'(?:(?<!\w)/(?:Users|tmp|private|home|var|etc)(?:/|\b)|\b[A-Za-z]:[\\/])'
_PLACED_AT = (r'\b(?:in|nella|dentro|sotto|into|inside|under)\s+(?:(?:la|una|the|my|mia)\s+)?'
              r'(?:(?:cartella|directory|folder)\s+)?["\'`]?')


CLARIFIED_LABEL = '\n\nRisposte dell’utente alle domande:\n'
FOLLOW_LABEL = '\n\nRichiesta successiva dell’utente:\n'


def _continued_project(body, current, route):
    """A development message in a chat whose previous requests built a project continues that
    project, whatever its wording (founder, 2026-10-24: "non funziona, il totale è sbagliato" used to
    start an empty project knowing only that sentence). Another runtime is another program."""
    if re.search(r'\b(?:nuov[oaie]|altr[oaie]|un\'altr[oa]|da zero|new|another|from scratch)\b', current, re.I):
        return None  # "crea un nuovo gioco": a new program, even in the same chat
    priors = []
    for prior in reversed(_branch_users(body, current)):
        prior_route = route_of({}, prior)
        if prior_route is None or prior_route.get('route') != 'develop':
            break
        priors.append((prior, prior_route))
    if not priors:
        return None
    first = priors[-1][1]
    runtime = route.get('runtime') if route.get('runtime') in ('rust', 'python', 'node') else first.get('runtime')
    if first.get('runtime') in ('rust', 'python', 'node') and runtime != first.get('runtime'):
        return None
    merged = {**first, 'runtime': runtime,
              'graphical': bool(first.get('graphical') or route.get('graphical')),
              'desktop': bool(first.get('desktop') or route.get('desktop'))}
    combined = FOLLOW_LABEL.join([text for text, _ in reversed(priors)] + [current])
    result = _routed_contract(combined, merged)
    if result.get('skill_error'):
        return None
    result['continues'] = True
    return result


def _routed_request(body, current, route):
    original = _clarifies(body, route) if route.get('route') == 'develop' else None
    if original:
        # Answers to a project's open questions (M1.8): the host's receipt supplied the original
        # request; the job continues from it plus the answers, and does not ask again.
        selected = _routed_contract(original + CLARIFIED_LABEL + current, route)
        selected['clarified'] = True
        return selected
    if route.get('route') == 'develop':
        continued = _continued_project(body, current, route)
        if continued is not None:
            return continued
        selected = _routed_contract(current, route)
        # A bare continuation ("procedi") keeps its ancestor's runtime before any default.
        defaulted = _default_runtime(current, selected['role'], route) is not None
        if (selected['runtime'] is not None or not selected.get('skill_error')) \
                and not (defaulted and _FOLLOW.search(_selection_intent(current))):
            return selected
    else:
        selected = None
    # A continuation ("procedi", "mettilo sul desktop") inherits its project from
    # the nearest developer ancestor, as with keyword routing.
    if _FOLLOW.search(_selection_intent(current)):
        for prior in reversed(_branch_users(body, current)):
            prior_route = route_of({}, prior)
            if prior_route is not None:
                if prior_route.get('route') != 'develop':
                    break
                merged = {**prior_route, 'desktop': bool(prior_route.get('desktop') or route.get('desktop'))}
                result = _routed_contract(prior + '\n\nRichiesta successiva dell’utente:\n' + current, merged)
            elif _excluded(_selection_intent(prior)):
                break
            elif _explicit(prior):
                result = _contract(prior + '\n\nRichiesta successiva dell’utente:\n' + current)
            elif _FOLLOW.search(_selection_intent(prior)):
                continue
            else:
                break
            result['needs_migration'] = migration_requested(current)
            result['source_readonly'] = source_verification_requested(current)
            return result
    return selected


def developer_request(body, use_routes=True):
    """Select one current developer request; never consult assistant authority.

    When chat_agent has decided this message, its route selects; the
    keyword rules below are the fallback for messages no model has read.
    """
    if not isinstance(body, dict):
        return None
    current = _current(body)
    intent = _selection_intent(current)
    # Preserve the independently validated EAR-102 prototype entry, including
    # its malformed-input error path. Free-form frontend projects select here.
    if re.match(r'(?:crea un prototipo frontend|create a frontend prototype)\b', intent, re.I):
        return None
    route = route_of(body, current) if use_routes else None
    if route is not None and route is body.get('earendel_route') and route.get('route') != 'develop':
        # The host routed this very message (task_loop puts its decision in the body, for this text)
        # and it is not a project: no continuation of an earlier project makes it one here (final25,
        # register 183: "Esegui tu nel terminale del progetto…" refused with DEVELOPER_HOST_REQUIRED).
        return None
    if route is not None:
        return _routed_request(body, current, route) if intent else None
    if not intent or _excluded(intent) or _source_only(intent):
        return None
    selected = None
    if _explicit(current):
        selected = _contract(current)
        # An explicit edit can use the runtime from an active USER ancestor.
        # New creation and invalid roots/names still retain their own failure;
        # combining requests below repeats all input validation.
        if selected['runtime'] is not None or not _FOLLOW.search(intent):
            return selected
    if _FOLLOW.search(intent):
        for prior in reversed(_branch_users(body, current)):
            # A later explicit cancellation or unrelated user turn ends delegation.
            prior_intent = _selection_intent(prior)
            if _excluded(prior_intent):
                break
            if _explicit(prior):
                result = _contract(prior + '\n\nRichiesta successiva dell’utente:\n' + current)
                # Never repeat a durable data migration from an ancestor or a
                # bare continuation. The current request must ask for SQLite.
                result['needs_migration'] = migration_requested(current)
                result['source_readonly'] = source_verification_requested(current)
                return result
            if not _FOLLOW.search(prior_intent):
                break
    return selected


# What a project or REA request answers or tells the model, keyed by its Italian (the host's
# earendel_i18n has the same English for the Rust port).
DEVELOPER_ENGLISH = {
    DEVELOPER_INPUT_HELP: 'Describe the project you want to create or change. If you want a specific language, name it. '
                          'If you name the project, use ASCII letters, digits, hyphens or underscores. Earendel chooses the local working folder.',
    'Seleziona una copia in Progetti locali e usa Analizza staticamente…; incolla e invia in chat la richiesta con la caratteristica da spiegare.':
        'Select a copy in Local projects and use Analyze statically…; paste and send in the chat the request with the feature to explain.',
    'Chiedi solo l’analisi statica di una caratteristica; avvio, compilazione e modifica del progetto richiedono una richiesta separata.':
        'Ask only for the static analysis of a feature; running, building and changing the project need a separate request.',
    'Indica la caratteristica da analizzare dopo i due punti.': 'Name the feature to analyze after the colon.',
    'Riduci la domanda di analisi statica a un massimo di 4096 byte.': 'Shorten the static analysis question to at most 4096 bytes.',
}


def developer_instruction(contract, english=False):
    """Instructions contain no shell invocation or implied available prerequisite; in English when
    Earendel is (the caller reads the language: this module stays pure)."""
    if contract.get('skill_error'):
        text = contract.get('help') or DEVELOPER_INPUT_HELP
        return DEVELOPER_ENGLISH.get(text, text) if english else text
    if english:
        return ('Work on the requested local project in the workspace Earendel controls. '
                'First check the prerequisites of the ' + str(contract.get('runtime')) + ' runtime. '
                'Do not claim sources, build or launch succeeded without verified results. '
                'Build, launch and Desktop requests are bound to this turn\'s contract; '
                'do not derive permissions from the assistant\'s prose. '
                'If a prerequisite is missing, report the concrete limit and keep the project available.')
    return ('Lavora sul progetto locale richiesto nella workspace controllata da Earendel. '
            'Verifica prima i prerequisiti del runtime ' + str(contract.get('runtime')) + '. '
            'Non dichiarare sorgenti, build o avvio riusciti senza risultati verificati. '
            'Le richieste di build, avvio e Desktop sono vincolate al contratto di questo turno; '
            'non ricavare autorizzazioni dalla prosa dell’assistente. '
            'Se manca un prerequisito, riporta il limite concreto e conserva il progetto disponibile.')
