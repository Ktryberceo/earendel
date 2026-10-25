"""Differential: scripted developer turns through Python's developer_runtime and through Rust's.

    python3.12 -B tests/rust_port/runtime/turns_diff.py --scratch <dir> [--python <interpreter>] [scenario ...]

Each implementation runs every scenario in its own fresh process (`--worker python|rust`), with
HOME, the projects directory and the Desktop inside the scratch directory, against a fake Open
WebUI (an HTTP server on 127.0.0.1, port 0) that keeps chats and files as Open WebUI does. The
task loop is the real `task_loop` module (begin_turn, declare_message, ...). The job is a
scripted DeveloperJob (`ScriptedJob`): it notifies, streams live events, reports progress,
waits, raises or returns the scenario's result. On the Rust side every developer_runtime
function runs in Rust (runtime_glue) and `loop.exchange` is Rust's own Open WebUI client.

Compared per scenario, byte for byte after normalising random identifiers (multipart
boundaries, task ids) and the scratch root: every HTTP request the fake Open WebUI received
(request line, headers, body), every reply written to the caller, the progress events seen by
the trace, the job's constructor arguments and calls, the Desktop copy calls and the files on the
scratch Desktop, every file under the projects directory (receipts, evidence), and the turn's
final state. Never contacts the real Open WebUI, task module or Ollama.
"""
import argparse
import asyncio
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
APP_PYTHON = ROOT.parent.parent.parent / 'output/dist-0.2.23/Earendel.app/Contents/Resources/python/bin/python3'

WINDOW = '00000000-0000-0000-0000-000000000000'
AUTH = 'Bearer fixture-token'
PROMPT_RUST = 'costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop'
PROMPT_NODE = 'Crea un backend Node con build e test.'
PROMPT_PY = 'Crea un programma Python che conti le righe di un file CSV, con build e test.'
SUPPORT = {'path': 'earendel_macos.rs', 'source_sha256': 'a' * 64, 'workspace_sha256': 'b' * 64}
REVIEW = {'state': 'model_review_completed', 'finish': True, 'model': 'qwen3.6:35b-coding',
          'review_fingerprint': 'c' * 64, 'source_fingerprint': 'd' * 64, 'request_sha256': 'e' * 64,
          'summary_sha256': 'f' * 64, 'acceptance_verified': False, 'execution_observed': False}
BRIEF = {'goal': 'Un gioco snake giocabile', 'requirements': ['frecce per muovere', 'punteggio visibile'],
         'assumptions': ['finestra 800x600'], 'questions': []}
BLOCKING = {'goal': 'Contare le righe', 'requirements': ['legge un CSV'], 'assumptions': [],
            'questions': [{'question': 'Il file ha una riga di intestazione?', 'blocking': True,
                           'options': ['sì', 'no']}]}
PROGRESS = {'phase': 'generation', 'round': 1, 'round_limit': 12, 'output_bytes': 27, 'thinking_bytes': 0,
            'checks_started': 0, 'checks_completed': 0, 'checks_passed': 0, 'checks_failed': 0,
            'phase_elapsed_ms': 200, 'last_event_age_ms': 30, 'last_fragment_age_ms': 30, 'prompt': 'PRIVATE'}


def ok_result(payload=b'fixture zip bytes', history=None, **extra):
    return {'ok': True, 'payload': payload, 'name': 'progetto.zip', 'sha256': hashlib.sha256(payload).hexdigest(),
            'history': history if history is not None else [
                {'step': 1, 'phase': 'check', 'profile': 'rust_build', 'ok': True, 'exit_code': 0},
                {'step': 2, 'phase': 'check', 'profile': 'rust_test', 'ok': True, 'exit_code': 0}], **extra}


def failed(reason, history=None, **extra):
    return {'ok': False, 'reason': reason, 'history': history or [], **extra}


def snapshot():
    source = b'fn main() {}\n'
    rows = [{'path': 'main.rs', 'bytes': len(source), 'sha256': hashlib.sha256(source).hexdigest()}]
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        info = zipfile.ZipInfo('sources/main.rs', date_time=(2026, 10, 25, 0, 0, 0))
        archive.writestr(info, source)
    payload = output.getvalue()
    return {'payload': payload, 'sha256': hashlib.sha256(payload).hexdigest(), 'sources': rows}


# Scenario: turns (each a user message with a job script), server overrides, actions.
SCENARIOS = {
    'success_rust_desktop': {'turns': [{'prompt': PROMPT_RUST, 'live': True, 'steps': [
        ('notify', 'Progetto: preparo il contesto.'), ('progress', PROGRESS), ('sink', 'turn', '1'),
        ('sink', 'thinking', 'Devo leggere <main.rs>.\nPoi compilo.'), ('sleep', 1.3), ('sink', 'step', '✓ scrive `main.rs`'),
        ('sleep', 1.3)], 'result': ok_result(review_concerns=None), 'support': SUPPORT, 'review': REVIEW, 'brief': BRIEF}]},
    'success_node_concerns': {'turns': [{'prompt': PROMPT_NODE, 'steps': [('notify', 'Progetto: verifico.')],
        'result': ok_result(history=[{'phase': 'check', 'profile': 'rust_build', 'ok': False},
                                     {'phase': 'check', 'profile': 'node_test', 'ok': True}],
                            review_concerns='Not delivered. Verified problems:\n- totals  are   wrong')}]},
    'clarification': {'turns': [{'prompt': PROMPT_PY, 'steps': [], 'result': failed('needs_clarification', brief=BLOCKING)}],
                      'after': [('pending_clarification', 'Sì, ha l intestazione')]},
    'fail_model_timeout_partial': {'turns': [{'prompt': PROMPT_RUST, 'steps': [],
        'result': failed('local_model_timeout', review_status='pending'), 'export': 'snapshot'}]},
    'fail_build_no_sources': {'turns': [{'prompt': PROMPT_RUST, 'steps': [],
        'result': failed('fixture_build_failed'), 'export': 'source_creation_required'}]},
    'fail_missing_creation': {'turns': [{'prompt': PROMPT_RUST, 'steps': [], 'result': failed('correction_limit',
        history=[{'phase': 'source', 'ok': False, 'reason': 'source_creation_required'}])}]},
    'fail_review_no_progress': {'turns': [{'prompt': PROMPT_NODE, 'steps': [],
        'result': failed('review_no_progress', review_status='concern')}]},
    'fail_review_concern': {'turns': [{'prompt': PROMPT_NODE, 'steps': [], 'result': failed('other', review_status='concern')}]},
    'fail_correction_limit_checks_ok': {'turns': [{'prompt': PROMPT_RUST, 'steps': [], 'result': failed('correction_limit',
        history=[{'phase': 'check', 'profile': 'rust_build', 'ok': True}, {'phase': 'check', 'profile': 'rust_test', 'ok': True}])}]},
    'engine_error': {'turns': [{'prompt': PROMPT_RUST, 'steps': [('notify', 'Progetto: genero.'), ('raise', 'ValueError', 'engine_crashed')]}]},
    'internal_exception': {'turns': [{'prompt': PROMPT_RUST, 'steps': [('raise', 'KeyError', 'boom')]}]},
    'publication_timeout': {'turns': [{'prompt': PROMPT_RUST, 'steps': [('expire', 0.4)], 'result': ok_result()}],
                            'server': {'delay_content': 1.5}},
    'cancellation': {'turns': [{'prompt': PROMPT_RUST, 'steps': [('progress', PROGRESS), ('wait_forever',)], 'stop': True}]},
    'upload_mismatch': {'turns': [{'prompt': PROMPT_RUST, 'steps': [], 'result': ok_result()}], 'server': {'mutate_content': True}},
    'publication_refused': {'turns': [{'prompt': PROMPT_NODE, 'steps': [], 'result': ok_result()}], 'server': {'refuse_save_after': 2}},
    'continuation_keyword': {'turns': [
        {'prompt': PROMPT_RUST, 'steps': [], 'result': ok_result(), 'support': SUPPORT},
        {'prompt': 'ok vai e aggiungi il punteggio', 'continue': True, 'steps': [], 'result': ok_result(b'second zip')}]},
    'continuation_routed_correction': {'routes': True, 'turns': [
        {'prompt': 'Mi scrivi un programma in Node che conti i confermati per tavolo dal file degli invitati?',
         'steps': [], 'result': ok_result(history=[{'phase': 'check', 'profile': 'node_test', 'ok': True}])},
        {'prompt': 'I conti tornano, ma per ogni tavolo voglio il numero dei confermati, non solo i nomi.', 'continue': True,
         'steps': [], 'result': ok_result(b'second zip', history=[{'phase': 'check', 'profile': 'node_test', 'ok': True}])}]},
    'continuation_unrelated_branch': {'turns': [
        {'prompt': PROMPT_RUST, 'steps': [], 'result': ok_result()},
        {'prompt': 'Crea un nuovo gioco Rust giocabile.', 'continue': True, 'steps': [], 'result': ok_result(b'other')}]},
    'replay_verified': {'turns': [{'prompt': PROMPT_RUST, 'steps': [], 'result': ok_result()}], 'after': [('replay',)]},
    'replay_partial': {'turns': [{'prompt': PROMPT_RUST, 'steps': [], 'result': failed('developer_deadline'), 'export': 'snapshot'}],
                       'after': [('replay',)]},
    'replay_changed': {'turns': [{'prompt': PROMPT_RUST, 'steps': [], 'result': ok_result()}], 'after': [('replay_changed',)]},
    'unauthenticated': {'turns': [{'prompt': PROMPT_RUST, 'auth': False}]},
    'model_busy': {'turns': [{'prompt': PROMPT_RUST}], 'server': {'busy': True}},
    'attachments': {'turns': [{'prompt': PROMPT_PY, 'steps': [], 'result': ok_result(history=[{'phase': 'check', 'profile': 'python_test', 'ok': True}]),
        'files': [{'type': 'image', 'url': 'data:image/png;base64,' + base64.b64encode(b'\x89PNG fixture').decode()},
                  {'type': 'file', 'id': 'upload-1', 'name': 'invitati.csv'}]}],
        'server': {'files': {'upload-1': b'nome,tavolo\nAnna,1\n'}}},
}


# ---------------------------------------------------------------------------------------------
# Fake Open WebUI

class FakeWebUI:
    def __init__(self, options):
        self.options = options
        self.requests = []
        self.chats = {}
        self.files = dict(options.get('files', {}))
        self.counter = 0
        self.saves = 0

    async def start(self):
        self.server = await asyncio.start_server(self.handle, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    async def handle(self, reader, writer):
        try:
            data = b''
            while b'\r\n\r\n' not in data:
                chunk = await reader.read(65536)
                if not chunk:
                    return
                data += chunk
            head, body = data.split(b'\r\n\r\n', 1)
            lines = head.decode('iso-8859-1').split('\r\n')
            method, path, _ = lines[0].split(' ', 2)
            headers = {}
            for line in lines[1:]:
                name, value = line.split(':', 1)
                headers[name.strip().lower()] = value.strip()
            length = int(headers.get('content-length', '0'))
            while len(body) < length:
                chunk = await reader.read(length - len(body))
                if not chunk:
                    break
                body += chunk
            self.requests.append({'head': lines, 'body': body})
            status, payload = await self.answer(method, path, headers, body)
            writer.write(f'HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {len(payload)}\r\n'
                         f'Connection: close\r\n\r\n'.encode() + payload)
            await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()

    async def answer(self, method, path, headers, body):
        if headers.get('authorization') != AUTH:
            return 401, b'{"detail":"unauthorized"}'
        if path == '/api/v1/auths/':
            return 200, b'{"id":"owner-1","name":"Giuseppe"}'
        if path == '/api/tasks':
            return 200, b'{"tasks":["busy"]}' if self.options.get('busy') else b'{"tasks":[]}'
        if path.startswith('/api/tasks/chat/'):
            return 200, b'{"task_ids":[]}'
        if method == 'POST' and path == '/api/v1/chats/new':
            self.counter += 1
            chat_id = f'chat-new-{self.counter}'
            self.chats[chat_id] = json.loads(body)['chat']
            return 200, json.dumps({'id': chat_id}).encode()
        match = re.fullmatch(r'/api/v1/chats/([^/]+)/messages/([^/]+)/event', path)
        if match:
            return 200, b'true'
        match = re.fullmatch(r'/api/v1/chats/([^/]+)', path)
        if match:
            chat_id = match.group(1)
            if method == 'GET':
                if chat_id not in self.chats:
                    return 404, b'{"detail":"missing"}'
                return 200, json.dumps({'id': chat_id, 'chat': self.chats[chat_id]}).encode()
            self.saves += 1
            if self.options.get('refuse_save_after') and self.saves > self.options['refuse_save_after']:
                return 500, b'{"detail":"refused"}'
            self.chats[chat_id] = json.loads(body)['chat']
            return 200, json.dumps({'id': chat_id}).encode()
        if method == 'POST' and path.startswith('/api/v1/files/'):
            boundary = headers['content-type'].split('boundary=', 1)[1].encode()
            part = body.split(b'--' + boundary)[1]
            content = part.split(b'\r\n\r\n', 1)[1][:-2]
            self.counter += 1
            file_id = f'file-{self.counter}'
            self.files[file_id] = content
            return 200, json.dumps({'id': file_id}).encode()
        match = re.fullmatch(r'/api/v1/files/([^/]+)/content', path)
        if match:
            if self.options.get('delay_content'):
                await asyncio.sleep(self.options['delay_content'])
            content = self.files.get(match.group(1))
            if content is None:
                return 404, b'{"detail":"missing"}'
            return 200, content + (b'!' if self.options.get('mutate_content') else b'')
        if method == 'DELETE' and path.startswith('/api/v1/files/'):
            self.files.pop(path.rsplit('/', 1)[1], None)
            return 200, b'true'
        return 404, b'{"detail":"unknown"}'


# ---------------------------------------------------------------------------------------------
# The scripted job, workspace and sessions

class Record:
    def __init__(self):
        self.events = []

    def add(self, *event):
        self.events.append(list(event))


RECORD = Record()


def make_job_class(turn_script, message_id):
    class ScriptedJob:
        MAX_INPUT_FILES = 4

        def __init__(self, workspace, contract, model, notify=None, prepared_support=None, **kwargs):
            RECORD.add('job', os.fspath(getattr(workspace, 'root', '')), contract.get('request'), model,
                       callable(notify), prepared_support, sorted(kwargs))
            self.cancel = asyncio.Event()
            self.deadline = time.monotonic() + 10 ** 6
            self.support = turn_script.get('support')
            self.review_report = turn_script.get('review')
            self.migration_result = None
            self.brief = turn_script.get('brief')
            self.progress_observer = None
            self.preferences_path = None
            self._notify = notify
            if turn_script.get('live'):
                self.live_sink = None

        def progress_snapshot(self, now=None):
            return PROGRESS

        def context(self):
            RECORD.add('context')
            return []

        def add_inputs(self, inputs):
            RECORD.add('inputs', [[name, None if data is None else hashlib.sha256(data).hexdigest()] for name, data in inputs])

        async def run(self):
            import task_loop
            for step in turn_script.get('steps', []):
                kind = step[0]
                if kind == 'notify':
                    await self._notify(step[1])
                elif kind == 'sink':
                    self.live_sink(step[1], step[2])
                elif kind == 'progress':
                    self.progress_observer(step[1])
                elif kind == 'sleep':
                    await asyncio.sleep(step[1])
                elif kind == 'expire':
                    task_loop.ACTIVE[message_id]['deadline'] = time.monotonic() + step[1]
                elif kind == 'raise':
                    raise {'ValueError': ValueError, 'KeyError': KeyError, 'OSError': OSError}[step[1]](step[2])
                elif kind == 'wait_forever':
                    STARTED.set()
                    await asyncio.Event().wait()
            RECORD.add('preferences', os.fspath(self.preferences_path) if self.preferences_path else None)
            return copy.deepcopy(turn_script['result'])
    return ScriptedJob


STARTED = None
EXPORT = {'mode': None}


class FakeWorkspace:
    def __init__(self, root):
        self.root = Path(root)
        RECORD.add('workspace', os.fspath(self.root))

    async def admission(self):
        return {'ok': True, 'prerequisites': {'tools': {'rustc': '/x', 'clang': '/x', 'node': '/x', 'python': '/x'}}}

    def copy_app_to(self, directory, name='Progetto'):
        target = Path(directory) / f'{name}.app'
        target.mkdir(parents=True, exist_ok=True)
        (target / 'Info.plist').write_text('fixture')
        RECORD.add('desktop_copy', os.fspath(directory), name)
        return target

    def export_source_zip(self, reason):
        RECORD.add('export', reason)
        if EXPORT['mode'] == 'snapshot':
            return snapshot()
        raise ValueError(EXPORT['mode'] or 'no_export')


class FakeSessions:
    def stop_project(self, root):
        RECORD.add('stop_project', os.fspath(root))

    def migration_binding(self, user, slug):
        return None


class Trace:
    def __init__(self):
        self.skill = None

    def emit(self, kind, **fields):
        RECORD.add('trace', kind, fields)

    def finish(self, outcome):
        RECORD.add('trace_finish', outcome)


class Writer:
    def __init__(self):
        self.values = []

    def write(self, value):
        self.values.append(value)

    async def drain(self):
        pass


# ---------------------------------------------------------------------------------------------
# Worker

TURN_KEYS = ('outcome', 'phase', 'notice', 'settled', 'stop_ok', 'developer_activity_state', 'developer_activity_error',
             'developer_terminal_ack', 'developer_published', 'developer_failure_reason', 'developer_cleanup',
             'developer_lifecycle_finished', 'developer_upload_id', 'developer_started', 'developer_receipt',
             'developer_host_support', 'developer_partial_export', 'developer_response', 'chat_id', 'cancelled')


PORT = {'value': None}


def normalize(text, root):
    text = text.replace(root, '<ROOT>')
    if PORT['value']:
        text = text.replace(f'127.0.0.1:{PORT["value"]}', '<UPSTREAM>')
    text = re.sub(r'earendel-project-[0-9a-f]{32}', '<TASK>', text)
    text = re.sub(r'earendel-[0-9a-f]{32}', '<BOUNDARY>', text)
    return text


def files_under(path, root):
    out = {}
    for item in sorted(Path(path).rglob('*')):
        if item.is_file():
            data = item.read_bytes()
            try:
                text = data.decode()
            except UnicodeDecodeError:
                text = 'sha256:' + hashlib.sha256(data).hexdigest()
            out[normalize(os.fspath(item), root)] = normalize(progress_order(text), root)
    return out


def progress_order(text):
    """runtime_diagnostics.JOB_AGES is a set: in Python the order of the three age keys in a
    receipt's `progress` follows string hashing (random per process); Rust's is fixed. Only that
    object's key order is canonicalised; every other byte is compared."""
    try:
        value = json.loads(text)
    except ValueError:
        return text
    if not isinstance(value, dict) or not isinstance(value.get('progress'), dict):
        return text
    ages = ('phase_elapsed_ms', 'last_event_age_ms', 'last_fragment_age_ms')
    progress = value['progress']
    value['progress'] = {**{k: v for k, v in progress.items() if k not in ages},
                         **{k: progress[k] for k in ages if k in progress}}
    canonical = json.dumps(value, ensure_ascii=False, indent=2)
    original = json.loads(text)
    original['progress'] = dict(sorted(original['progress'].items()))
    value_sorted = dict(value)
    value_sorted['progress'] = dict(sorted(value['progress'].items()))
    assert original == value_sorted
    return canonical


async def run_scenario(name, scenario, base, impl):
    global STARTED
    import developer_runtime as runtime
    import developer_intent
    import developer_sessions
    import developer_settings
    import developer_workspace
    import heavy_model
    import task_loop
    root = os.fspath(base)
    home = base / 'home'
    (home / 'Desktop').mkdir(parents=True)
    projects = base / 'projects'
    os.environ['HOME'] = os.fspath(home)
    os.environ['EARENDEL_PROJECTS_DIR'] = os.fspath(projects)
    server = FakeWebUI(scenario.get('server', {}))
    await server.start()
    PORT['value'] = server.port
    upstream = f'http://127.0.0.1:{server.port}'
    os.environ['EARENDEL_CHAT_UPSTREAM'] = upstream
    if impl == 'rust':
        import runtime_glue
        runtime_glue.RUST_HTTP = upstream
    RECORD.events = []
    STARTED = asyncio.Event()
    task_loop.ACTIVE.clear()
    developer_intent.clear_routes()
    developer_settings.engine = lambda: 'plan'
    heavy_model.inventory = lambda: {}
    developer_sessions.sessions = lambda: FakeSessions()
    developer_workspace.Workspace = FakeWorkspace
    model = task_loop.verification.CHAT_MODELS[1]
    headers = {'authorization': AUTH, 'x-earendel-window': WINDOW}
    observations = {'dispatch': [], 'turns': [], 'after': []}
    parent, chat_id = None, f'chat-{name}'
    server.chats[chat_id] = {'title': 'Chat', 'models': [model], 'messages': [], 'history': {'currentId': None, 'messages': {}}}
    previous_bodies = []
    for index, script in enumerate(scenario['turns']):
        user_id, reply_id = f'user-{index}', f'reply-{index}'
        if scenario.get('routes'):
            developer_intent.remember_route(script['prompt'], {'route': 'develop', 'runtime': 'node', 'graphical': False,
                                                               'desktop': False, 'source': 'model'})
        user = {'id': user_id, 'role': 'user', 'content': script['prompt'], 'parentId': parent if script.get('continue') else None,
                'timestamp': 1761350400 + index}
        if script.get('files'):
            user['files'] = script['files']
        history = server.chats[chat_id]['history']['messages']
        history[user_id] = dict(user)
        body = {'id': reply_id, 'chat_id': chat_id, 'model': model, 'user_message': user}
        if scenario.get('routes') and script.get('continue'):
            import chat_agent
            body[chat_agent.ROUTE_KEY] = {'route': 'develop', 'runtime': 'node', 'graphical': False, 'desktop': False,
                                          'source': 'model', 'text_sha256': chat_agent.text_sha256(script['prompt'])}
        runtime.DeveloperJob = make_job_class(script, reply_id)
        EXPORT['mode'] = script.get('export')
        writer, trace = Writer(), Trace()
        use_headers = headers if script.get('auth', True) else {'x-earendel-window': WINDOW}
        stop = None
        dispatched = asyncio.create_task(runtime.dispatch(task_loop, writer, body, use_headers, trace))
        await asyncio.sleep(0)
        turn = task_loop.ACTIVE.get(reply_id)
        if script.get('stop'):
            await asyncio.wait_for(STARTED.wait(), 10)
            turn = task_loop.ACTIVE[reply_id]
            turn['cancelled'] = True
            stop = await runtime.stop_owned(turn)
        answered = await asyncio.wait_for(dispatched, 20)
        turn = turn or task_loop.ACTIVE.get(reply_id)
        for _ in range(400):
            if turn is None or (turn['stopped_event'].is_set() and task_loop.ACTIVE.get(reply_id) is not turn
                                and (turn.get('task') is None or turn['task'].done())):
                break
            await asyncio.sleep(0.025)
        await asyncio.sleep(0.1)
        observations['dispatch'].append({'answered': answered, 'stop': stop, 'still_active': reply_id in task_loop.ACTIVE,
                                         'replies': [normalize(repr(v), root) for v in writer.values], 'skill': trace.skill})
        snapshot_turn = {key: normalize(json.dumps(turn.get(key), sort_keys=True, default=repr), root)
                         for key in TURN_KEYS} if turn else None
        observations['turns'].append(snapshot_turn)
        previous_bodies.append((body, use_headers))
        parent = reply_id
    for action in scenario.get('after', []):
        if action[0] == 'pending_clarification':
            last = scenario['turns'][-1]
            body = {'chat_id': chat_id, 'user_message': {'id': 'answer', 'role': 'user', 'content': action[1],
                                                          'parentId': f'reply-{len(scenario["turns"]) - 1}'}}
            found = await runtime.pending_clarification(task_loop, body, headers)
            observations['after'].append(['pending', normalize(json.dumps(found, sort_keys=True), root), last['prompt']])
        elif action[0] in ('replay', 'replay_changed'):
            body, use_headers = copy.deepcopy(previous_bodies[-1])
            if action[0] == 'replay_changed':
                body['user_message']['content'] += ' e aggiungi un punteggio'
            task_loop.ACTIVE.clear()
            writer = Writer()
            answered = await runtime.dispatch(task_loop, writer, body, use_headers, Trace())
            await asyncio.sleep(0.2)
            observations['after'].append(['replay', answered, [normalize(repr(v), root) for v in writer.values]])
    await server.stop()
    observations['requests'] = [{'head': [normalize(line, root) for line in r['head']],
                                 'body': normalize(r['body'].decode('utf-8', 'replace'), root)} for r in server.requests]
    observations['events'] = json.loads(normalize(json.dumps(RECORD.events, default=repr), root))
    observations['files'] = files_under(base, root)
    return observations


def worker(impl, names, scratch, out):
    os.environ['EARENDEL_AGENT_OFF'] = '1'
    os.environ['EARENDEL_DIAGNOSTICS_DIR'] = os.fspath(Path(scratch) / impl / 'diagnostics')
    os.environ['HOME'] = os.fspath(Path(scratch) / impl / 'home-start')
    for path in (ROOT / 'tests', ROOT / 'scripts', HERE.parent, HERE.parent / 'jobs', HERE):
        sys.path.insert(0, os.fspath(path))
    if impl == 'rust':
        import runtime_glue
        import shim
        shim.rebind(runtime_glue.install())
    results = {}
    for name in names:
        base = Path(scratch) / impl / name
        base.mkdir(parents=True)
        try:
            results[name] = asyncio.run(run_scenario(name, SCENARIOS[name], base.resolve(), impl))
        except Exception as error:  # noqa: BLE001 - a crash is a result
            import traceback
            results[name] = {'crash': traceback.format_exc()[-2000:]}
    Path(out).write_text(json.dumps(results, indent=1, ensure_ascii=False))


def diff(a, b, path=''):
    if type(a) is not type(b):
        return [f'{path}: {a!r:.300} != {b!r:.300}']
    if isinstance(a, dict):
        out = []
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                out.append(f'{path}/{key}: only in {"python" if key in a else "rust"}')
            else:
                out.extend(diff(a[key], b[key], f'{path}/{key}'))
        return out
    if isinstance(a, list):
        out = [] if len(a) == len(b) else [f'{path}: {len(a)} items != {len(b)}']
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(diff(x, y, f'{path}[{i}]'))
        return out
    if a == b:
        return []
    if isinstance(a, str) and isinstance(b, str):
        i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return [f'{path} @{i}: {a[max(0, i - 80):i + 120]!r} != {b[max(0, i - 80):i + 120]!r}']
    return [f'{path}: {a!r:.400} != {b!r:.400}']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('scenarios', nargs='*')
    parser.add_argument('--worker')
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--out')
    parser.add_argument('--python', default=os.fspath(APP_PYTHON) if APP_PYTHON.exists() else sys.executable)
    args = parser.parse_args()
    names = args.scenarios or list(SCENARIOS)
    if args.worker:
        worker(args.worker, names, args.scratch, args.out)
        return 0
    scratch = Path(args.scratch) / f'turns-{os.getpid()}'
    reports = {}
    for impl in ('python', 'rust'):
        out = scratch / f'{impl}.json'
        scratch.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', HOME=os.fspath(scratch / impl / 'home-start'))
        subprocess.run([args.python, '-B', os.fspath(Path(__file__).resolve()), '--worker', impl, '--scratch',
                        os.fspath(scratch), '--out', os.fspath(out), *names], env=env, check=False, timeout=1800)
        reports[impl] = json.loads(out.read_text())
    total = 0
    for name in names:
        py, rs = reports['python'].get(name), reports['rust'].get(name)
        found = diff(py, rs)
        total += len(found)
        requests = len((py or {}).get('requests', []))
        crash = ' CRASH' if 'crash' in (py or {}) or 'crash' in (rs or {}) else ''
        print(f'{name}: {requests} requests, {len(found)} differences{crash}')
        for line in found[:12]:
            print('   ', line)
    print(f'interpreter: {args.python}')
    print(f'total differences: {total}')
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
