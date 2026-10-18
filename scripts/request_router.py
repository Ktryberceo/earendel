"""Route a chat request with a language model; keyword rules are only the fallback.

Arc Light reads the whole request and answers a small structured form: develop,
file or chat, plus the developer fields (runtime, graphical, Desktop). The task
module routes once per request, before any other decision, and carries the
result in the request body as ``earendel_route`` so every later check in this
process and in Open WebUI reads the same decision. A client-supplied route is
always discarded first.

The explicit "Progetto" mode in the chat input skips the question of whether
this is development: it is. The model still fills runtime and flags.

Regex intent rules (developer_intent, file_contract) decide only when the model
cannot answer in time; the route then says ``source: fallback``.
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

import developer_intent

OLLAMA_URL = os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/')
ROUTER_MODEL = os.environ.get('EARENDEL_ROUTER_MODEL', 'qwen3.5:9b')
# Measured on the M2 Max (docs/research/m1-0-routing/README.md): warm answers take
# 0.5-1.5 s, a cold load of Light next to a resident Heavy about 6 s. Past this the
# user waits for nothing; the keyword fallback answers at once.
ROUTER_TIMEOUT_S = float(os.environ.get('EARENDEL_ROUTER_TIMEOUT_S', '20'))
ROUTE_KEY = 'earendel_route'
PROJECT_HEADER = 'x-earendel-project'
RUNTIMES = ('rust', 'python', 'node')
FILE_FORMATS = ('pdf', 'csv', 'txt', 'md', 'json', 'html', 'docx', 'xlsx', 'py', 'js', 'ts', 'css',
                'xml', 'yaml', 'yml', 'sh', 'swift', 'rs')

SYSTEM = (
    'You route messages sent to Arc, a local assistant on a Mac. Arc can:\n'
    '- develop: start a software job that writes, builds and tests code in a project '
    '(an app, program, tool, game, service, library or script);\n'
    '- file: create one document or data file as a chat attachment (note, text, PDF, CSV, '
    'spreadsheet...), not a software project;\n'
    '- chat: answer in the conversation (questions, explanations, advice, discussion, plans).\n'
    'Read the whole message and fill the form.\n'
    'forbids_action: true only if the user tells Arc itself not to create, build or change '
    'anything now. What the requested software must or must not do is part of its '
    'specification, not an instruction to Arc.\n'
    'route: the action the user asks Arc to take now. If forbids_action is true, route is chat.\n'
    'runtime: the language the user names or clearly implies for the software '
    '(rust, python, node for JavaScript/TypeScript); none otherwise.\n'
    'graphical: the software must show a window or visual interface.\n'
    'desktop: the user wants the result put on the Desktop.\n'
    'file_format: the extension of the requested file for route file, otherwise empty.'
)
SCHEMA = {
    'type': 'object',
    'properties': {
        'forbids_action': {'type': 'boolean'},
        'route': {'type': 'string', 'enum': ['develop', 'file', 'chat']},
        'runtime': {'type': 'string', 'enum': ['rust', 'python', 'node', 'none']},
        'graphical': {'type': 'boolean'},
        'desktop': {'type': 'boolean'},
        'file_format': {'type': 'string'},
    },
    'required': ['forbids_action', 'route', 'runtime', 'graphical', 'desktop', 'file_format'],
}


class RouterUnavailable(Exception):
    """The model did not give a usable answer; the reason is a short fixed code."""


def text_sha256(text):
    return hashlib.sha256((text or '').encode('utf-8')).hexdigest()


def _post(payload, timeout):
    request = urllib.request.Request(OLLAMA_URL + '/api/chat', data=json.dumps(payload).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def classify(text, previous='', timeout=ROUTER_TIMEOUT_S, model=ROUTER_MODEL, post=_post):
    """One structured model answer for this message. Raises RouterUnavailable."""
    message = text if not previous else (
        'Previous user message (context only):\n' + previous[:1500] + '\n\nMessage to route:\n' + text)
    payload = {'model': model, 'stream': False, 'think': False, 'format': SCHEMA,
               'options': {'temperature': 0, 'num_predict': 120},
               'messages': [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': message}]}
    try:
        answer = post(payload, timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise RouterUnavailable('timeout' if 'timed out' in str(error) else 'unreachable') from None
    except ValueError:
        raise RouterUnavailable('invalid_response') from None
    if not isinstance(answer, dict) or answer.get('error'):
        raise RouterUnavailable('model_error')
    try:
        form = json.loads((answer.get('message') or {}).get('content') or '')
    except ValueError:
        raise RouterUnavailable('invalid_json') from None
    if (not isinstance(form, dict) or form.get('route') not in ('develop', 'file', 'chat')
            or not all(isinstance(form.get(k), bool) for k in ('forbids_action', 'graphical', 'desktop'))):
        raise RouterUnavailable('invalid_form')
    route = 'chat' if form['forbids_action'] else form['route']
    runtime = form.get('runtime') if form.get('runtime') in RUNTIMES else None
    fmt = str(form.get('file_format') or '').lower().lstrip('.')
    return {'route': route, 'forbids_action': form['forbids_action'], 'runtime': runtime,
            'graphical': form['graphical'], 'desktop': form['desktop'],
            'file_format': fmt if fmt in FILE_FORMATS else ''}


def fallback(body):
    """Keyword rules, used only when no model answered."""
    import file_contract
    plain = {k: v for k, v in body.items() if k != ROUTE_KEY}
    developer = developer_intent.developer_request(plain, use_routes=False)
    if developer is not None:
        route = 'develop'
    else:
        contract = file_contract.requested_file(plain, use_routes=False)
        route = 'file' if contract and not contract.get('skill_id') else 'chat'
    return {'route': route, 'forbids_action': False,
            'runtime': (developer or {}).get('runtime'),
            'graphical': bool((developer or {}).get('needs_launch')),
            'desktop': bool((developer or {}).get('export_desktop')), 'file_format': ''}


def _previous_user(body, current):
    users = [developer_intent._text(m.get('content')) for m in body.get('messages') or []
             if isinstance(m, dict) and m.get('role') == 'user']
    if users and users[-1] == current:
        users.pop()
    return users[-1] if users else ''


def router_model(chat_model=None):
    """Light, unless Ollama keeps one model at a time (Macs under 32 GB): loading Light
    there would evict the conversation's model on every turn, so route with that model."""
    slots = os.environ.get('OLLAMA_MAX_LOADED_MODELS') or os.environ.get('EARENDEL_MODEL_SLOTS')
    if slots == '1' and chat_model in ('qwen3.5:9b', 'qwen3.8:27b', 'qwen3.6:35b-coding'):
        return chat_model
    return ROUTER_MODEL


def route_request(body, project_mode=False, classify_fn=None):
    """Decide once; store the route in body[ROUTE_KEY] and remember it by text."""
    if not isinstance(body, dict):
        return None
    body.pop(ROUTE_KEY, None)
    current = developer_intent._current(body)
    if not developer_intent.normalize_developer_intent(current):
        return None
    if classify_fn is None:
        model = router_model(body.get('model'))
        classify_fn = lambda text, previous: classify(text, previous, model=model)
    started = time.monotonic()
    reason = ''
    try:
        decided = classify_fn(current, _previous_user(body, current))
        source = 'model'
    except RouterUnavailable as error:
        decided, source, reason = fallback(body), 'fallback', str(error)
    if project_mode:
        decided = {**decided, 'route': 'develop', 'forbids_action': False}
        source = 'project' if source == 'model' else 'project_fallback'
    route = {**decided, 'source': source, 'text_sha256': text_sha256(current),
             'elapsed_ms': int((time.monotonic() - started) * 1000)}
    if reason:
        route['fallback_reason'] = reason
    body[ROUTE_KEY] = route
    developer_intent.remember_route(current, route)
    return route


def project_mode_requested(headers):
    return str((headers or {}).get(PROJECT_HEADER, '')).strip() == '1'
