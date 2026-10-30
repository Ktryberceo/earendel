"""The chat's first action is the model's: it calls a tool or it answers.

No selector stands in front of the model. The model the person chose (Light, Medium or
Heavy) reads the recent conversation with two tools available through Ollama tool calling:

- ``start_project`` starts the existing developer job (tool loop, build, tests, review);
- ``create_file`` takes the existing file-action path (one attachment in the chat).

Text instead of a tool call means "answer in the chat" (a reply, an explanation, or a
question back when the request is unclear); the turn then continues on the normal chat
path, which also brings attachments, web search and memory. The task module asks once
per turn, before anything else reads the request, and carries the result in the body as
``earendel_route`` so the developer runtime, the file path, the reasoning choice and the
Open WebUI filter follow the same decision. A client-supplied route is discarded first.

The "Progetto" button is an explicit override: only ``start_project`` is offered.

Keyword rules (developer_intent, file_contract) decide nothing here. Their opinion is
kept only to flag a likely mismatch in the diagnostics.
"""
import hashlib
import json
import os
import re
from pathlib import Path
import time
import urllib.error
import urllib.request

import developer_intent

OLLAMA_URL = os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/')
DEFAULT_MODEL = 'qwen3.5:9b'
CHAT_MODELS = ('qwen3.5:9b', 'qwen3.8:27b', 'qwen3.6:35b-coding')
# The whole first action, model load included, must fit here; past it the turn goes to
# the chat path (docs/research/m1-0-routing/README.md has the measured times).
AGENT_TIMEOUT_S = float(os.environ.get('EARENDEL_AGENT_TIMEOUT_S', '90'))
# Text longer than this without a tool call is an answer: stop and let the chat path write it.
ANSWER_CHARS = 160
OUTPUT_TOKENS = 600
# Light is fast enough to reason first and gains most from it (tuning 28→32 of 33);
# Heavy's reasoning outruns the output cap and Medium is too slow for it.
THINK_MODELS = ('qwen3.5:9b',)
HISTORY_MESSAGES = 6
HISTORY_CHARS = 1500
ROUTE_KEY = 'earendel_route'
PROJECT_HEADER = 'x-earendel-project'
RUNTIMES = ('rust', 'python', 'node')
FILE_FORMATS = ('pdf', 'csv', 'txt', 'md', 'json', 'html', 'docx', 'xlsx', 'py', 'js', 'ts', 'css',
                'xml', 'yaml', 'yml', 'sh', 'swift', 'rs')

SYSTEM = (
    'You are Arc, an assistant running locally on the user\'s Mac. Choose your first action '
    'for the user\'s latest message by calling exactly one tool:\n'
    '- start_project: the user asks for software to be written, changed or fixed and kept '
    '(an app, program, tool, game, service, library or script, new or an existing project);\n'
    '- run_command: the user wants a job done now on their files or data with an installed '
    'program (media conversion, cutting, extracting, inspecting, counting, a quick computation), '
    'not a program written for them, and not to read an attached document or look at an attached image;\n'
    '- create_file: the user explicitly asks for a file (a document, spreadsheet, PDF, CSV '
    'or similar to keep or download);\n'
    '- reply: everything else, answered in the chat: questions, explanations, how-to, advice, '
    'what an attached document says or an attached image shows (the chat reads attachments and sees images), '
    'discussion, searches, translations, texts written in the chat (messages, stories, poems), '
    'code examples shown in the chat; also when the user '
    'tells you not to create or change anything yet, and when the request is too unclear to act '
    'on (then ask one short question).\n'
    'What the requested software must or must not do belongs to its specification; it is not '
    'an instruction to you.'
)
PROJECT_SYSTEM = ('The user switched on project mode: this message is a software project. '
                  'Call start_project.')
START_PROJECT = {'type': 'function', 'function': {
    'name': 'start_project',
    'description': 'Start the local project job when the user asks for software to be written, '
                   'changed or fixed: it writes, builds and tests the code in a controlled workspace '
                   '(minutes). Not for running a program once on the user\'s files (run_command), '
                   'and not for code examples or explanations shown in the chat.',
    'parameters': {'type': 'object', 'properties': {
        'task': {'type': 'string', 'description': 'The software to build or change, in at most 15 words.'},
        'runtime': {'type': 'string', 'enum': ['rust', 'python', 'node', 'unknown'],
                    'description': 'Language the user named or clearly implied (node for '
                                   'JavaScript/TypeScript); unknown otherwise.'},
        'graphical': {'type': 'boolean', 'description': 'The software shows a window or visual interface.'},
        'save_to_desktop': {'type': 'boolean', 'description': 'The user wants the result on the Desktop.'},
    }, 'required': ['task', 'runtime', 'graphical', 'save_to_desktop']}}}
REPLY = {'type': 'function', 'function': {
    'name': 'reply',
    'description': 'Answer in the chat, or ask one short question when the request is unclear.',
    'parameters': {'type': 'object', 'properties': {
        'kind': {'type': 'string', 'enum': ['answer', 'question']},
    }, 'required': ['kind']}}}
RUN_COMMAND = {'type': 'function', 'function': {
    'name': 'run_command',
    'description': 'Run one installed program (ffmpeg, ffprobe, python3, node) once, in a private '
                   'folder of this chat without network. The attached files are in in/; write every '
                   'result file into out/, which is returned to the user as attachments; what the '
                   'program prints is shown too. One program and its arguments: no shell, no pipes. '
                   'Not for reading a PDF or text file or looking at an image: reply already sees them. '
                   'Data the user wrote in the message go in inputs, small text files created in in/ first '
                   '(for example to run the program delivered in this chat on them).',
    'parameters': {'type': 'object', 'properties': {
        'command': {'type': 'string', 'description': 'Program and arguments, with paths in in/ and out/.'},
        'inputs': {'type': 'array', 'description': 'Text files to create in in/ before the program runs.',
                   'items': {'type': 'object', 'properties': {'name': {'type': 'string'}, 'text': {'type': 'string'}},
                             'required': ['name', 'text']}},
    }, 'required': ['command']}}}
CREATE_FILE = {'type': 'function', 'function': {
    'name': 'create_file',
    'description': 'Create one document or data file as a chat attachment, only when the user asks for a file.',
    'parameters': {'type': 'object', 'properties': {
        'format': {'type': 'string', 'description': 'File extension, for example pdf, docx, xlsx, csv, md, txt, json.'},
    }, 'required': ['format']}}}


class AgentUnavailable(Exception):
    """No first action from the model; the reason is a short fixed code."""


def text_sha256(text):
    return hashlib.sha256((text or '').encode('utf-8')).hexdigest()


def _stream(payload, timeout):
    """Yield Ollama stream chunks; the caller may stop early."""
    request = urllib.request.Request(OLLAMA_URL + '/api/chat', data=json.dumps(payload).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for line in response:
            line = line.strip()
            if line:
                yield json.loads(line.decode('utf-8'))


INPUT_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}')


def _inputs(value):
    """run_command's inputs: at most four small text files with plain names (owui-native live test,
    2026-10-30: "se gli passo 5, 6, 10 e 7 cosa stampa?" had no way to give the delivered program data)."""
    found = []
    for item in value if isinstance(value, list) else []:
        if len(found) == 4:
            break
        if not isinstance(item, dict):
            continue
        name, text = item.get('name'), item.get('text')
        if isinstance(name, str) and isinstance(text, str) and INPUT_NAME.fullmatch(name) and len(text) <= 65536:
            found.append({'name': name, 'text': text})
    return found


def _action_from_call(call):
    function = (call or {}).get('function') or {}
    arguments = function.get('arguments')
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            arguments = {}
    arguments = arguments if isinstance(arguments, dict) else {}
    if function.get('name') == 'start_project':
        runtime = arguments.get('runtime')
        return {'route': 'develop', 'runtime': runtime if runtime in RUNTIMES else None,
                'graphical': arguments.get('graphical') is True,
                'desktop': arguments.get('save_to_desktop') is True,
                'file_format': '', 'task': str(arguments.get('task') or '')[:300]}
    if function.get('name') == 'run_command':
        command = str(arguments.get('command') or '').strip()
        if not command:
            return None
        action = {'route': 'command', 'runtime': None, 'graphical': False, 'desktop': False,
                  'file_format': '', 'task': '', 'command': command[:2000]}
        inputs = _inputs(arguments.get('inputs'))
        if inputs:
            action['inputs'] = inputs
        return action
    if function.get('name') == 'reply':
        return {'route': 'chat', 'runtime': None, 'graphical': False, 'desktop': False,
                'file_format': '', 'task': '', 'reply': 'question' if arguments.get('kind') == 'question' else 'answer'}
    if function.get('name') == 'create_file':
        fmt = str(arguments.get('format') or '').lower().strip().lstrip('.')
        return {'route': 'file', 'runtime': None, 'graphical': False, 'desktop': False,
                'file_format': fmt if fmt in FILE_FORMATS else '', 'task': ''}
    return None


def think_for(model):
    """Thinking before the first action, where the model is fast enough to afford it."""
    return model in THINK_MODELS


def first_action(messages, model=DEFAULT_MODEL, project_mode=False, timeout=AGENT_TIMEOUT_S, stream=_stream):
    """The model's first action for this conversation. Raises AgentUnavailable.

    Reasoning that fills the whole output cap gets one retry without it: Light then chose in
    3-4 s where it had reasoned for 15-30 s and given nothing (0.2.14 native round, 2026-10-24)."""
    started = time.monotonic()
    try:
        return _first_action(messages, model, project_mode, timeout, stream, think_for(model))
    except AgentUnavailable as error:
        left = timeout - (time.monotonic() - started)
        if str(error) != 'truncated' or not think_for(model) or left <= 0:
            raise
    return _first_action(messages, model, project_mode, left, stream, False)


def _first_action(messages, model, project_mode, timeout, stream, think):
    system = SYSTEM + ('\n' + PROJECT_SYSTEM if project_mode else '')
    payload = {'model': model, 'stream': True, 'think': think,
               # Ollama emits a tool call only once it is complete: the cap must leave room
               # for the arguments (200 tokens cut long calls off, bench/routing 2026-10-18).
               'options': {'temperature': 0, 'num_predict': OUTPUT_TOKENS},
               'tools': [START_PROJECT] if project_mode else [START_PROJECT, CREATE_FILE, RUN_COMMAND, REPLY],
               'messages': [{'role': 'system', 'content': system}] + messages}
    deadline = time.monotonic() + timeout
    text = ''
    try:
        for chunk in stream(payload, timeout):
            if not isinstance(chunk, dict) or chunk.get('error'):
                raise AgentUnavailable('model_error')
            message = chunk.get('message') or {}
            for call in message.get('tool_calls') or []:
                action = _action_from_call(call)
                if action is not None:
                    return action
            text += message.get('content') or ''
            if chunk.get('done') and not text.strip() and chunk.get('done_reason') == 'length':
                raise AgentUnavailable('truncated')
            if len(text.strip()) >= ANSWER_CHARS or chunk.get('done'):
                break
            if time.monotonic() > deadline:
                raise AgentUnavailable('timeout')
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise AgentUnavailable('timeout' if 'timed out' in str(error) else 'unreachable') from None
    except ValueError:
        raise AgentUnavailable('invalid_response') from None
    if not text.strip():
        raise AgentUnavailable('empty')
    return {'route': 'chat', 'runtime': None, 'graphical': False, 'desktop': False,
            'file_format': '', 'task': ''}


def keyword_opinion(body):
    """What the old keyword rules would have chosen; logged, never obeyed."""
    import file_contract
    plain = {k: v for k, v in body.items() if k != ROUTE_KEY}
    if developer_intent.developer_request(plain, use_routes=False) is not None:
        return 'develop'
    contract = file_contract.requested_file(plain, use_routes=False)
    return 'file' if contract and not contract.get('skill_id') else 'chat'


def conversation(body, history=None):
    """Recent turns, oldest first, ending with the current user message (bounded)."""
    current = developer_intent._current(body)
    if history is None:
        history = [m for m in body.get('messages') or [] if isinstance(m, dict)]
    turns = []
    for message in history:
        role = message.get('role')
        if role not in ('user', 'assistant'):
            continue
        text = developer_intent._text(message.get('content'))
        if text.strip():
            turns.append({'role': role, 'content': text[:HISTORY_CHARS]})
    if turns and turns[-1]['role'] == 'user' and turns[-1]['content'] == current[:HISTORY_CHARS]:
        turns.pop()
    import chat_commands
    notes = [note for note in (project_note(body, current, history), chat_commands.attachment_note(body)) if note]
    return turns[-HISTORY_MESSAGES:] + [{'role': 'user', 'content': '\n\n'.join([current] + notes)}]


def project_note(body, current, history=None):
    """Tell the model when its previous turn in this chat started a project. Without it Light read a
    correction of a delivered script as "I have not written it yet" and rewrote the script inside
    run_command until it ran out of tokens (0.2.13 native round, 2026-10-24). The native app sends
    only the current message: its earlier turns are the saved history."""
    priors = developer_intent._branch_users(body, current) or [
        developer_intent._text(m.get('content')) for m in history or [] if isinstance(m, dict) and m.get('role') == 'user']
    for prior in reversed(priors):
        route = developer_intent.route_of({}, prior)
        if route is None:
            continue
        if route.get('route') != 'develop':
            return ''
        runtime = route.get('runtime') if route.get('runtime') in RUNTIMES else 'software'
        # Naming start_project here made Light deliberate past its output cap on plain questions.
        return f'[Il progetto {runtime} di questa chat è già scritto, verificato e consegnato.]'
    return ''


# Which model takes the first action for each chat model. Heavy (a coding model) started
# projects or files for vague, read-only and writing requests (93-96 %), with or without
# thinking; Light thinking first chose right on all 157 measured requests. Heavy still
# writes the answer and does the project work. docs/research/m1-0-routing/README.md.
AGENT_MODELS = {'qwen3.6:35b-coding': 'qwen3.5:9b'}


def chat_model(body):
    model = body.get('model') if isinstance(body, dict) else None
    return model if model in CHAT_MODELS else DEFAULT_MODEL


def agent_model(body):
    model = chat_model(body)
    return AGENT_MODELS.get(model, model)


def route_request(body, project_mode=False, history=None, decide=None):
    """Ask once; store the action in body[ROUTE_KEY] and remember it by text."""
    if not isinstance(body, dict):
        return None
    body.pop(ROUTE_KEY, None)
    current = developer_intent._current(body)
    # Test runs (scripts/check.sh) set this so no test reaches a live model.
    if os.environ.get('EARENDEL_AGENT_OFF') == '1' and decide is None:
        return None
    if not developer_intent.normalize_developer_intent(current):
        return None
    model = agent_model(body)
    decide = decide or (lambda messages, project: first_action(messages, model=model, project_mode=project))
    started = time.monotonic()
    reason = ''
    try:
        action = decide(conversation(body, history), project_mode)
        source = 'project' if project_mode else 'model'
    except AgentUnavailable as error:
        reason = str(error)
        # The model gave no action in time. Project mode still means a project; anything
        # else continues as chat, where the person sees the answer or the failure.
        action = {'route': 'develop' if project_mode else 'chat', 'runtime': None, 'graphical': False,
                  'desktop': False, 'file_format': '', 'task': ''}
        source = 'project_unavailable' if project_mode else 'unavailable'
    if project_mode:
        action = {**action, 'route': 'develop'}
    route = {**action, 'source': source, 'model': model, 'text_sha256': text_sha256(current),
             'elapsed_ms': int((time.monotonic() - started) * 1000),
             'keyword': keyword_opinion(body)}
    if reason:
        route['unavailable_reason'] = reason
    body[ROUTE_KEY] = route
    developer_intent.remember_route(current, route)
    if route['route'] == 'develop':
        save_routes()
    return route


# Project routes survive a restart of the app (a person tries the program and writes the
# correction the next day). The task module names the private file at start.
ROUTES_FILE = None


def load_routes(path):
    global ROUTES_FILE
    ROUTES_FILE = Path(path)
    try:
        developer_intent.restore_routes(json.loads(ROUTES_FILE.read_text(encoding='utf-8'))
                                        if not ROUTES_FILE.is_symlink() else {})
    except (OSError, ValueError):
        pass


def save_routes():
    if ROUTES_FILE is None or ROUTES_FILE.is_symlink():
        return
    temporary = ROUTES_FILE.with_name(ROUTES_FILE.name + '.tmp')
    try:
        temporary.unlink(missing_ok=True)
        with os.fdopen(os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w', encoding='utf-8') as output:
            json.dump(developer_intent.kept_routes(), output)
        temporary.replace(ROUTES_FILE)
    except OSError:
        pass  # memory still holds the route for this run


def project_mode_requested(headers):
    return str((headers or {}).get(PROJECT_HEADER, '')).strip() == '1'
