"""Skill flows end to end: the Python task module against `earendel-host`, with the real plug-ins.

    python3 -B tests/rust_port/task_loop/skill_flow_diff.py --rust <earendel-host> [--only NAME] [--slow] [--list]

The frontend-prototype and TXT-export skills (test_frontend_integration, test_text_export) run
across three parties: the task module (Python `task_loop` or Rust `earendel-host`), Open WebUI,
and Open WebUI's plug-ins, the `write_file` tool and the `context_budget` filter. The plug-ins stay
Python (STATE.md D5, D7). Here the fake Open WebUI of `http_diff.py` runs the plug-ins exactly as
installed (`pin-chat-models.py` sources, exec'd in a fresh namespace per scenario), on the body
the task module forwarded: filter inlet, filter request on the resolved `write_file` schema, the
scripted model's `write_file` calls, and the continuation request after a frontend write. Only the
model is scripted and only Open WebUI's storage is faked. Everything the plug-ins decide is
recorded as a `PLUGIN` entry next to the HTTP requests, so it is compared too.

Each scenario runs on both sides (same bytes in, same scripted model) and compares, as
`http_diff.py` does, the module's answers, the saved chat, every request that reached the fakes
and the plug-in records. `MAP` names the unchanged Python test(s) each scenario stands for.
Never binds 47321/47322 and never contacts 11434. Exit status 0 when there are no differences.
"""
import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
import http_diff as hd  # noqa: E402
from fakes import FakeOllama, FakeWebUI, response  # noqa: E402

import file_contract as fc  # noqa: E402
import frontend_prototype as fp  # noqa: E402

_spec = importlib.util.spec_from_file_location('skill_flow_pins', ROOT / 'scripts/pin-chat-models.py')
pins = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pins)

MODEL = pins.CHAT_MODELS[0]
HEADERS = hd.AUTH + f'x-earendel-window: {hd.WINDOW}\r\n'.encode()
GENERIC_SPEC = {'type': 'function', 'function': {'name': 'write_file', 'parameters': {
    'type': 'object', 'properties': {'path': {'type': 'string'}, 'content': {'type': 'string'}}}}}
FIXTURES = json.loads((ROOT / 'tests/behavior-fixtures/text-export-v1.json').read_text())['cases']


def installed(source):
    """One plug-in as Open WebUI loads it: its installed source in a fresh namespace."""
    namespace = {'__name__': 'installed_plugin'}
    exec(compile(source, 'installed-plugin', 'exec'), namespace)
    return namespace


class PluginWebUI(FakeWebUI):
    """Open WebUI that runs the installed plug-ins on each forwarded skill completion."""

    def __init__(self):
        self.plans = {}         # assistant message id -> plan(attempt, form, resolved) -> list of write_file kwargs
        self.attempts = {}
        self.tasks_script = {}  # chat id -> [(status, body, states-or-None)], count-based, last repeats
        self.tasks_reads = {}
        self.owner = {}         # chat id -> user_id shown by the API
        self.faults = set()     # auth | load | malformed | save | stale | event-files-500 | event-completion-false
        self.blocks = {}        # point -> (reached Event, release Event); each fires once
        self.chat_gets = {}
        self.store_fails = 0
        self.stored = 0
        self.plugin_log = []
        self.writer = self.budget = None
        super().__init__()
        self._fresh_plugins()

    def _fresh_plugins(self):
        self.writer = installed(pins.file_tool_source())
        self.budget = installed(pins.budget_source())
        fake = self

        async def store(name, payload, user):
            if fake.store_fails:
                fake.store_fails -= 1
                raise OSError('private path /Users/someone/storage')
            if fake.wait_point('store'):
                raise asyncio.CancelledError()  # the stop cancelled Open WebUI's tool task
            fake.stored += 1
            fid = f'file-{fake.stored}'
            content_type = self.writer['mimetypes'].guess_type(name)[0] or 'application/octet-stream'
            fake.files[fid] = ({'id': fid, 'filename': name, 'meta': {'name': name, 'content_type': content_type,
                                                                      'size': len(payload)}}, payload)
            return fid
        self.writer['store'] = store

    def reset(self):
        super().reset()
        for value in (self.plans, self.attempts, self.tasks_script, self.tasks_reads, self.owner, self.chat_gets):
            value.clear()
        self.faults = set()
        for reached, release in self.blocks.values():
            release.set()
        self.blocks = {}
        self.store_fails = 0
        self.stored = 0
        self.plugin_log = []
        self._fresh_plugins()

    def block(self, point):
        reached, release = threading.Event(), threading.Event()
        self.blocks[point] = (reached, release)
        return reached, release

    def wait_point(self, point, timeout=120):
        """Hold the request at `point` until the scenario releases it; True when the client left."""
        if point not in self.blocks:
            return False
        reached, release = self.blocks.pop(point)
        reached.set()
        release.wait(timeout)
        return True

    def record(self, kind, value):
        with self.lock:
            self.plugin_log.append([kind, value])

    def chat_view(self, cid):
        view = super().chat_view(cid)
        if cid in self.owner:
            view['user_id'] = self.owner[cid]
        return view

    # ---------------------------------------------------------------------------------------
    def handle(self, conn, head, body):
        method, target, headers = hd_head(head)
        path = target.split('?', 1)[0]
        send = conn.sendall
        if path == '/api/v1/auths/' and 'auth' in self.faults:
            return send(response(403, {'detail': 'forbidden'}))
        if path == '/api/v1/auths/' and headers.get('authorization'):
            return send(response(200, {'id': 'user-1', 'role': 'admin'}))
        if path.startswith('/api/tasks/chat/') and method == 'GET':
            cid = path[len('/api/tasks/chat/'):]
            script = self.tasks_script.get(cid)
            if script:
                n = self.tasks_reads.get(cid, 0)
                self.tasks_reads[cid] = n + 1
                status, answer, states = script[min(n, len(script) - 1)]
                if states:
                    for mid, value in states.items():
                        self.states[mid] = value
                        self.reads.pop(mid, None)
                if answer is None:
                    return  # connection closed without an answer
                return send(response(status, answer))
        if path in ('/api/chat/completions', '/api/v1/chat/completions') and method == 'POST':
            try:
                data = json.loads(body)
            except ValueError:
                data = None
            mid = (data.get('assistant_message_id') or data.get('id')) if isinstance(data, dict) else None
            if mid in self.plans:
                if 'store' in self.blocks:
                    # Open WebUI answers with the task id and runs the tool in the background.
                    attempt = self.attempts.get(mid, 0) + 1
                    threading.Thread(target=self.run_plugins, args=(data, mid), daemon=True).start()
                    return send(response(200, {'status': True, 'task_ids': [f'task-{mid}-{attempt}'],
                                               'chat_id': data.get('chat_id')}))
                return send(self.run_plugins(data, mid))
        if path.startswith('/api/v1/chats/') and '/messages/' not in path and path != '/api/v1/chats/new':
            cid = path[len('/api/v1/chats/'):]
            if method == 'GET':
                n = self.chat_gets.get(cid, 0) + 1
                self.chat_gets[cid] = n
                if 'load' in self.faults:
                    return send(response(404, {'detail': 'not found'}))
                if 'malformed' in self.faults:
                    return send(response(200, b'[]'))
                if 'stale' in self.faults and n == 2 and cid in self.chats:
                    view = self.chat_view(cid)
                    reply = view['chat']['history']['messages'].get('rejected-assistant')
                    if isinstance(reply, dict):
                        reply['error'] = None
                    return send(response(200, view))
                if self.wait_point('chat-get'):
                    return
            if method == 'POST':
                if 'save' in self.faults:
                    return send(response(503, {'detail': 'unavailable'}))
                if self.wait_point('chat-post') and client_left(conn):
                    return
        if path.endswith('/event') and '/messages/' in path and method == 'POST':
            try:
                event = json.loads(body)
            except ValueError:
                event = {}
            kind = event.get('type') if isinstance(event, dict) else None
            if kind == 'chat:message:files':
                if self.wait_point('files-event') and client_left(conn):
                    return
                if 'event-files-500' in self.faults:
                    return send(response(500, b'false'))
            if kind == 'chat:completion' and 'event-completion-false' in self.faults:
                return send(response(200, b'false'))
        if path.startswith('/api/v1/files/') and path.endswith('/content'):
            if 'chat-get-after-content' in self.blocks:
                # The next chat read is the publication's read (verification, stop, read).
                self.blocks['chat-get'] = self.blocks.pop('chat-get-after-content')
            if self.wait_point('content') and client_left(conn):
                return
        return super().handle(conn, head, body)

    def run_plugins(self, data, mid):
        """Open WebUI's side of one forwarded completion: filter, scripted model, writer."""
        attempt = self.attempts.get(mid, 0) + 1
        self.attempts[mid] = attempt
        cid = data.get('chat_id')
        user = data.get('user_message')
        if isinstance(user, dict) and cid in self.chats and user.get('parentId'):
            # Open WebUI saves the native user turn and its reply node first.
            history = self.chats[cid].setdefault('history', {})
            messages = history.setdefault('messages', {})
            parent = messages.get(user['parentId'])
            if isinstance(parent, dict) and user.get('id') not in parent.setdefault('childrenIds', []):
                parent['childrenIds'].append(user['id'])
            messages[user['id']] = {**user, 'childrenIds': [mid]}
            messages.setdefault(mid, {'id': mid, 'role': 'assistant', 'parentId': user['id'], 'childrenIds': [],
                                      'content': '', 'done': False})
            history['currentId'] = mid
        elif cid in self.chats:
            self.chats[cid].setdefault('history', {}).setdefault('messages', {}).setdefault(
                mid, {'id': mid, 'role': 'assistant', 'content': '', 'done': False})
        outputs, record = asyncio.run(self._plugins(data, mid, cid, attempt))
        self.record(f'attempt {attempt}', record)
        if record.get('rejected'):
            return response(400, {'detail': record['rejected']})
        state = {'content': '' if outputs else record.get('prose', ''), 'done': True, 'files': [], 'output': outputs}
        if cid in self.chats or not cid:
            self.states[mid] = [state]
            self.reads.pop(mid, None)
        return response(200, {'status': True, 'task_ids': [f'task-{mid}-{attempt}'], 'chat_id': cid})

    async def _plugins(self, data, mid, cid, attempt):
        metadata = {'chat_id': cid, 'message_id': mid}
        form = json.loads(json.dumps(data))
        record = {'forwarded_keys': sorted(form), 'tool_ids': form.get('tool_ids'), 'features': form.get('features'),
                  'options_in': form.get('options')}
        try:
            form = await self.budget['Filter']().inlet(form, __user__={'id': 'user-1'}, __metadata__=metadata)
        except ValueError as error:
            record['rejected'] = str(error)
            return [], record
        record['model_messages'] = [(m.get('role'), m.get('content')) for m in form.get('messages') or []]
        record['metadata'] = {k: metadata[k] for k in sorted(metadata)}
        resolved = {'tools': [json.loads(json.dumps(GENERIC_SPEC))], 'options': form.get('options')}
        if resolved['options'] is None:
            resolved.pop('options')
        try:
            resolved = await self.budget['Filter']().request(resolved, __metadata__=metadata)
        except ValueError as error:
            record['rejected'] = str(error)
            return [], record
        record['resolved'] = resolved
        plan = self.plans[mid]
        calls = plan(attempt, form, resolved)
        if isinstance(calls, str):
            record['prose'] = calls
            return [], record
        events = []

        async def emitter(event):
            events.append(event)
        results = await asyncio.gather(*[
            self.writer['Tools']().write_file(**kw, __user__={'id': 'user-1'}, __metadata__=metadata,
                                              __messages__=form.get('messages'), __event_emitter__=emitter)
            for kw in calls], return_exceptions=True)
        outputs = []
        for index, result in enumerate(results):
            call_id = f'call-{attempt}-{index}'
            outputs.append({'type': 'function_call', 'call_id': call_id, 'name': 'write_file', 'status': 'completed'})
            if isinstance(result, BaseException):
                result = f'<{type(result).__name__}>'
            outputs.append({'type': 'function_call_output', 'call_id': call_id, 'status': 'completed', 'output': result})
        record['writes'] = [r if isinstance(r, str) else repr(r) for r in results]
        record['events'] = events
        record['stored'] = sorted((m['filename'], hashlib.sha256(c).hexdigest()) for m, c in self.files.values())
        if metadata.get('earendel_frontend_written'):
            # Open WebUI's continuation after the tool result: the filter ends tool repetition.
            follow = {'tools': [json.loads(json.dumps(GENERIC_SPEC))], 'options': {'temperature': 0.7, 'num_ctx': 32768},
                      'tool_choice': 'required'}
            record['continuation'] = await self.budget['Filter']().request(follow, __metadata__=metadata)
        return outputs, record


def hd_head(head):
    from fakes import head_parts
    return head_parts(head)


def client_left(conn):
    """After a held request: did the task module close its side meanwhile (a cancelled exchange)?"""
    try:
        conn.setblocking(False)
        data = conn.recv(1, socket.MSG_PEEK)
        return data == b''
    except BlockingIOError:
        return False
    except OSError:
        return True
    finally:
        try:
            conn.setblocking(True)
        except OSError:
            pass


class TaggedOllama(FakeOllama):
    def __init__(self):
        self.downloaded = True
        super().__init__()

    def handle(self, conn, head, body):
        method, target, headers = hd_head(head)
        if target.split('?', 1)[0] == '/api/tags' and not self.downloaded:
            return conn.sendall(response(200, {'models': []}))
        return super().handle(conn, head, body)


# ------------------------------------------------------------------------------------------
# requests and scripted model behaviour

BRIEF = 'Un catalogo di corsi di ceramica con ricerca e categorie.'
DESIGN = {'version': 1, 'title': 'Argilla', 'description': 'Corsi di ceramica nel laboratorio.', 'layout': 'catalog',
          'accent': 'teal', 'items': [{'title': 'Tornio', 'description': 'Un corso per iniziare.', 'tag': 'Principianti'},
                                      {'title': 'Smalti', 'description': 'Colori e finiture.', 'tag': 'Avanzati'}]}


def fe_request(brief=BRIEF, name='argilla.html'):
    return f'Crea un prototipo frontend chiamato {name} con questo brief:\n```text\n{brief}\n```'


def te_request(content='Testo.', name='nota.txt'):
    return f'Crea un file TXT chiamato {name} con questo testo esatto:\n```text\n{content}\n```'


def design(**change):
    return json.dumps({**DESIGN, **change}, ensure_ascii=False)


def body(mid, cid, text, **extra):
    return {'id': mid, 'chat_id': cid, 'model': MODEL, 'stream': True, 'messages': [{'role': 'user', 'content': text}],
            **extra}


def saved(side, cid):
    return json.dumps(side.fake.chats.get(cid), sort_keys=True)


def send(side, data, headers=HEADERS):
    return hd.request(side.port, hd.post('/api/chat/completions', data, headers))


def flow(text, plans, extra=None, prepare=None, headers=HEADERS, settle=120, follow=None):
    """One skill turn whose model is `plans[0]`; `follow` is a later turn in a new message."""
    def run(side):
        hd.install_pins(side.fake, MODEL)
        if prepare:
            prepare(side)
        out = []
        for index, plan in enumerate(plans):
            mid, cid = f'm-flow-{index}', 'c-flow'
            if cid not in side.fake.chats:
                side.fake.chats[cid] = {'title': 'x', 'history': {'currentId': None, 'messages': {}}}
            side.fake.chats[cid]['history']['messages'][mid] = {'id': mid, 'role': 'assistant', 'content': '', 'done': False}
            side.fake.plans[mid] = plan
            current = text if index == 0 or follow is None else follow
            out.append(send(side, body(mid, cid, current, **(extra or {})), headers))
            hd.wait_idle(side, settle)
        return out + [saved(side, 'c-flow')]
    return run


def write(**kw):
    return lambda attempt, form, resolved: [kw]


def writes(*kws):
    return lambda attempt, form, resolved: list(kws)


def prose(text=''):
    return lambda attempt, form, resolved: text


def then(first, second):
    return lambda attempt, form, resolved: (first if attempt == 1 else second)(attempt, form, resolved)


# ---- canned receipts (verifier faults), as the tests' proof() builds them -------------------

def canned(kind, fault=None, content='Testo.', other_brief=False, wrong=None):
    """A saved reply carrying a receipt the scenario builds; the verifier must judge it."""
    def run(side):
        hd.install_pins(side.fake, MODEL)
        mid, cid = 'm-canned', 'c-canned'
        if kind == 'frontend':
            text = fe_request()
            contract = fc.requested_file(body(mid, cid, text))
            source = fc.requested_file(body(mid, cid, fe_request('Un catalogo di libri.'))) if other_brief else contract
            payload = fp.render_prototype(design(), source)
            if wrong is not None:
                payload = wrong(payload)
            card = {'type': 'file', 'id': 'one', 'name': contract['name'], 'size': len(payload), 'content_type': 'text/html'}
            skill = (fp.FRONTEND_ID, fp.FRONTEND_VERSION)
        else:
            text = te_request()
            payload = content.encode()
            card = {'type': 'file', 'id': 'one', 'name': 'nota.txt', 'size': len(payload), 'content_type': 'text/plain'}
            skill = (fc.SKILL_ID, fc.SKILL_VERSION)
        receipt = {'ok': True, 'operation': 'write_file', 'file': card, 'sha256': hashlib.sha256(payload).hexdigest(),
                   'skill_id': skill[0], 'skill_version': skill[1]}
        message = {'content': '', 'done': True, 'files': [], 'output': [
            {'type': 'function_call', 'call_id': 'c', 'name': 'write_file', 'status': 'completed'},
            {'type': 'function_call_output', 'call_id': 'c', 'status': 'completed', 'output': json.dumps(receipt)}]}
        metadata = {'id': 'one', 'filename': card['name'], 'meta': dict(card)}
        served = payload
        status = 200
        if fault == 'mime':
            metadata['meta']['content_type'] = 'text/plain' if kind == 'frontend' else 'application/pdf'
        elif fault == 'hash' and kind == 'frontend':
            receipt['sha256'] = '0' * 64
        elif fault == 'hash':
            served = b'X' * len(payload)
        elif fault == 'utf8':
            served = b'\xff' * len(payload)
        elif fault == 'size':
            metadata['meta']['size'] = metadata['meta']['size'] + 1 if kind == 'frontend' else 1
        elif fault == 'name':
            metadata['filename'] = 'other.html' if kind == 'frontend' else 'wrong.txt'
        elif fault == 'version':
            receipt['skill_version'] = '9.0.0'
        elif fault == 'skill':
            receipt['skill_id'] = fc.SKILL_ID
        elif fault == 'call':
            message['output'][1]['call_id'] = 'other'
        elif fault == 'status':
            message['output'][1]['status'] = 'failed'
        elif fault == 'old':
            message['output'] = []
            message['files'] = [card]
        elif fault == 'multiple':
            more = json.loads(json.dumps(receipt))
            more['file'] = {**card, 'id': 'two'}
            message['output'] += [{'type': 'function_call', 'call_id': 'd', 'name': 'write_file', 'status': 'completed'},
                                  {'type': 'function_call_output', 'call_id': 'd', 'status': 'completed', 'output': json.dumps(more)}]
            side.fake.files['two'] = ({**metadata, 'id': 'two'}, served)
        elif fault in ('403', '404'):
            status = int(fault)
        if message['output'] and fault not in ('multiple',):
            message['output'][1]['output'] = json.dumps(receipt)
        side.fake.files['one'] = (metadata, served)
        if status != 200:
            side.fake.files.pop('one')
            side.fake.files['one'] = (metadata, served)
            side.fake.content_status = status
        hd.seed(side.fake, cid, mid, [{'content': '', 'done': False}, message])
        answer = send(side, body(mid, cid, text))
        hd.wait_idle(side, 120)
        return [answer, saved(side, cid)]
    return run


class StatusFiles(PluginWebUI):
    """Adds a content status override (the 403/404 faults of the download oracle)."""

    def __init__(self):
        self.content_status = 200
        super().__init__()

    def reset(self):
        super().reset()
        self.content_status = 200

    def handle(self, conn, head, body):
        method, target, headers = hd_head(head)
        path = target.split('?', 1)[0]
        if path.startswith('/api/v1/files/') and path.endswith('/content') and self.content_status != 200:
            return conn.sendall(response(self.content_status, {'detail': 'no'}))
        return super().handle(conn, head, body)


# ---- cancellation while the module waits on Open WebUI ---------------------------------------

def cancel_at(point, kind='txt', recover=True):
    def run(side):
        hd.install_pins(side.fake, MODEL)
        text = te_request() if kind == 'txt' else fe_request()
        plan = write() if kind == 'txt' else write(content=design())
        mid, cid = 'm-cancel', 'c-cancel'
        hd.seed(side.fake, cid, mid, [])
        side.fake.plans[mid] = plan
        reached, release = side.fake.block(point)
        answer = send(side, body(mid, cid, text))
        held = reached.wait(60)
        stop = hd.request(side.port, hd.post('/earendel/stop', b'', hd.AUTH + f'x-earendel-window: {hd.WINDOW}\r\n'.encode()))
        time.sleep(0.5)
        release.set()
        hd.wait_idle(side, 60)
        out = [answer, b'held' if held else b'never reached', stop, saved(side, cid)]
        if recover:
            # The next explicit request, in a new message, succeeds.
            nid = 'm-cancel-next'
            side.fake.chats[cid]['history']['messages'][nid] = {'id': nid, 'role': 'assistant', 'content': '', 'done': False}
            side.fake.plans[nid] = plan
            out.append(send(side, body(nid, cid, text)))
            hd.wait_idle(side, 120)
            out.append(saved(side, cid))
        return out
    return run


def event_fault(fault):
    def run(side):
        side.fake.faults.add(fault)
        return flow(te_request(), [write()])(side)
    return run


# ---- saved replay / interruption ------------------------------------------------------------

def replay(state):
    def run(side):
        hd.install_pins(side.fake, MODEL)
        mid, cid = 'm-replay', 'c-replay'
        payload = b'Testo.'
        card = {'type': 'file', 'id': 'one', 'name': 'nota.txt', 'size': len(payload), 'content_type': 'text/plain'}
        receipt = {'ok': True, 'operation': 'write_file', 'file': card, 'sha256': hashlib.sha256(payload).hexdigest(),
                   'skill_id': fc.SKILL_ID, 'skill_version': fc.SKILL_VERSION}
        proof = {'content': '', 'done': True, 'files': [], 'output': [
            {'type': 'function_call', 'call_id': 'c', 'name': 'write_file', 'status': 'completed'},
            {'type': 'function_call_output', 'call_id': 'c', 'status': 'completed', 'output': json.dumps(receipt)}]}
        side.fake.files['one'] = ({'id': 'one', 'filename': 'nota.txt', 'meta': dict(card)},
                                  payload if state != 'invalid' else b'Wrong!')
        message = {'id': mid, 'role': 'assistant', 'parentId': f'u-{mid}', **(proof if state != 'interrupted' else
                                                                                {'content': 'interrupted', 'done': False})}
        side.fake.chats[cid] = {'title': 'x', 'history': {'currentId': mid, 'messages': {mid: message}}}
        side.fake.plans[mid] = write()
        answer = send(side, body(mid, cid, te_request()))
        hd.wait_idle(side, 60)
        return [answer, saved(side, cid)]
    return run


# ---- the native composer's rejected TXT turn --------------------------------------------------

def native_saved():
    previous = {'id': 'prior', 'role': 'assistant', 'parentId': 'root', 'childrenIds': ['sibling'],
                'content': 'Analisi precedente', 'files': [{'id': 'rea-archive', 'name': 'analisi-rea.zip'}], 'done': True}
    return {'title': 'Existing', 'messages': [], 'history': {'currentId': 'prior', 'messages': {
        'root': {'id': 'root', 'role': 'user', 'content': 'Analizza', 'parentId': None, 'childrenIds': ['prior']},
        'prior': previous,
        'sibling': {'id': 'sibling', 'role': 'user', 'content': 'Other branch', 'parentId': 'prior', 'childrenIds': []}}}}


def native_rejected(change=None, owner='user-1', auth=True, fault=None, then_success=False):
    def run(side):
        hd.install_pins(side.fake, MODEL)
        chat = native_saved()
        data = {**body('reply', 'chat', te_request('')), 'assistant_message_id': 'rejected-assistant',
                'user_message': {'id': 'rejected-user', 'role': 'user', 'content': te_request(''),
                                 'parentId': 'prior', 'childrenIds': ['forged-child']}}
        if change:
            change(data, chat)
        side.fake.chats['chat'] = chat
        side.fake.owner['chat'] = owner
        if fault:
            side.fake.faults.add(fault)
        headers = (hd.AUTH if auth else b'') + f'x-earendel-window: {hd.WINDOW}\r\n'.encode()
        out = [send(side, data, headers)]
        hd.wait_idle(side, 30)
        out.append(saved(side, 'chat'))
        if then_success:
            side.fake.faults.clear()
            nxt = {**body('reply', 'chat', te_request()), 'assistant_message_id': 'next-assistant',
                   'user_message': {'id': 'next-user', 'role': 'user', 'content': te_request(), 'parentId': 'rejected-assistant'}}
            side.fake.plans['next-assistant'] = write()
            out.append(send(side, nxt, headers))
            hd.wait_idle(side, 120)
            # The same rejected request again must not rewind the later turn.
            out.append(send(side, data, headers))
            hd.wait_idle(side, 30)
            history = side.fake.chats['chat']['history']
            branch, current = [], history.get('currentId')
            while current and current not in branch and current in history['messages']:
                branch.append(current)
                current = history['messages'][current].get('parentId')
            out += [saved(side, 'chat'), json.dumps(branch)]
        return out
    return run


NATIVE_VARIANTS = {
    'missing-assistant': lambda d, s: (d.pop('assistant_message_id'), d.pop('id')),
    'missing-user': lambda d, s: d.pop('user_message'),
    'missing-user-id': lambda d, s: d['user_message'].pop('id'),
    'unknown-parent': lambda d, s: d['user_message'].update(parentId='missing'),
    'cycle': lambda d, s: s['history']['messages']['root'].update(parentId='prior'),
    'collision': lambda d, s: d.update(assistant_message_id='prior'),
    'user-collision': lambda d, s: d['user_message'].update(id='sibling'),
    'missing-parent': lambda d, s: d['user_message'].pop('parentId'),
    'same-ids': lambda d, s: d['user_message'].update(id='rejected-assistant'),
    'first-turn': lambda d, s: d.pop('chat_id'),
}


def native_first_turn(ready=True):
    def run(side):
        hd.install_pins(side.fake, MODEL)
        if not ready:
            side.fake.installed.pop('/api/v1/tools/id/write_file')
        mid = 'm-native-new'
        data = {'id': mid, 'model': MODEL, 'stream': True, 'messages': [{'role': 'user', 'content': te_request()}],
                'user_message': {'id': 'user-message', 'role': 'user', 'content': te_request()}}
        side.fake.plans[mid] = write()
        results = [None, None]

        def one(i):
            results[i] = send(side, data)
        threads = [threading.Thread(target=one, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        hd.wait_idle(side, 120)
        return sorted(results) + [json.dumps(side.fake.chats, sort_keys=True)]
    return run


# ---- readiness --------------------------------------------------------------------------------

def readiness(change):
    def prepare(side):
        change(side)
    return flow(te_request(), [write()], prepare=prepare)


def stale_tool(side):
    side.fake.installed['/api/v1/tools/id/write_file'] = {'id': 'write_file', 'content': 'stale'}


def stale_model(side):
    side.fake.installed['/api/v1/models/model']['params'] = {'function_calling': 'default'}


def model_missing(side):
    side.ollama.downloaded = False


# ---- attempts, corrections and task completion -----------------------------------------------

def tasks_flow(script, plans_first, plans_second, text=None):
    """The first attempt's task status follows `script` (chat c-flow); the plan decides the writes."""
    def prepare(side):
        side.fake.tasks_script['c-flow'] = script
    return flow(text or te_request(), [then(plans_first, plans_second)], prepare=prepare)


EMPTY_DONE = {'content': '', 'done': True, 'output': [], 'files': []}
UNAVAILABLE = {
    '503': (503, {'task_ids': []}),
    'no-key': (200, {}),
    'null': (200, {'task_ids': None}),
    'number': (200, {'task_ids': [7]}),
    'not-json': (200, b'not-json'),
    'closed': (200, None),
}


def attempt_waits(observation):
    status, answer = UNAVAILABLE[observation]
    script = [(200, {'task_ids': ['task-m-flow-0-1']}, None), (status, answer, None),
              (200, {'task_ids': ['unrelated']}, None)]
    return tasks_flow(script, prose(''), write())


def first_completion_waits(side):
    """The first attempt's receipt appears only after the module saw its task finish."""
    hd.install_pins(side.fake, MODEL)
    mid, cid = 'm-first', 'c-first'
    hd.seed(side.fake, cid, mid, [])
    outputs = {}

    def plan(attempt, form, resolved):
        return [{}]
    side.fake.plans[mid] = plan
    answer = None
    # Run the writer through Open WebUI, then hide the reply until the second task check.
    orig = side.fake.run_plugins

    def run_plugins(data, ident):
        result = orig(data, ident)
        outputs['state'] = side.fake.states.get(ident)
        side.fake.states[ident] = [dict(EMPTY_DONE)]
        side.fake.tasks_script[cid] = [(200, {'task_ids': [f'task-{ident}-1']}, None),
                                       (200, {'task_ids': []}, {ident: outputs['state']})]
        return result
    side.fake.run_plugins = run_plugins
    try:
        answer = send(side, body(mid, cid, te_request()))
        hd.wait_idle(side, 120)
    finally:
        side.fake.run_plugins = orig
    return [answer, saved(side, cid)]


def expiry(side):
    """Verification outlives the turn's 90 s deadline: failure, never a corrective continuation."""
    hd.install_pins(side.fake, MODEL)
    mid, cid = 'm-expiry', 'c-expiry'
    hd.seed(side.fake, cid, mid, [])
    side.fake.plans[mid] = write()
    reached, release = side.fake.block('content')
    answer = send(side, body(mid, cid, te_request()))
    reached.wait(60)
    time.sleep(95)
    release.set()
    hd.wait_idle(side, 60)
    return [answer, saved(side, cid)]


# ------------------------------------------------------------------------------------------

FE = 'test_frontend_integration.Boundaries.'
TE = 'test_text_export.Boundaries.'
CLIENT_FORGED = {'tools': [{'function': {'name': 'shell'}}], 'functions': ['shell'], 'tool_servers': ['cloud'],
                 'metadata': {'skill_id': 'forged', 'earendel_file_contract': {'operation': 'write_file', 'suffix': '.html'}},
                 'terminal_id': 'shell', 'skill_ids': ['other'], 'model_item': {'direct': True},
                 'features': {'web_search': True, 'memory': True, 'code_interpreter': True},
                 'options': {'temperature': 0.95, 'num_ctx': 32768, 'top_p': 0.8}}

SCENARIOS = {
    # frontend prototype, real plug-ins
    'fe-e2e': (flow(fe_request(), [write(content=design())], extra={'options': {'temperature': 0.95, 'num_ctx': 32768, 'top_p': 0.8}}),
               [FE + 'test_verifier_accepts_authentic_canonical_artifact', FE + 'test_frontend_temperature_is_per_request_and_preserves_other_provider_options',
                FE + 'test_resolved_schema_requires_design_and_omits_bound_filename', FE + 'test_inlet_preserves_brief_and_strips_metadata_authority',
                FE + 'test_written_frontend_continuation_retains_zero_temperature_boundary']),
    'fe-e2e-forged-client-fields': (flow(fe_request(), [write(content=design())], extra=CLIENT_FORGED),
                                    [FE + 'test_forged_frontend_authority_does_not_mutate_provider_options',
                                     FE + 'test_writer_cannot_downgrade_original_skill_with_metadata']),
    'fe-e2e-two-calls-render-once': (flow(fe_request(), [writes({'content': design()}, {'content': design()})]),
                                     [FE + 'test_writer_renders_once_and_defers_attachment_events']),
    'fe-e2e-changed-design-same-message': (flow(fe_request(), [writes({'content': design()}, {'content': design(title='Un altro titolo')}),
                                                               write(content=design())], follow=fe_request('Un catalogo di libri.')),
                                           [FE + 'test_same_message_rejects_changed_design_or_brief_then_new_message_succeeds']),
    'fe-e2e-invalid-design': (flow(fe_request(), [write(content='<script>alert(1)</script>')]),
                              [FE + 'test_writer_rejects_names_invalid_design_and_forged_identity_without_storage']),
    'fe-e2e-invalid-layout': (flow(fe_request(), [write(content=design(layout='custom'))]),
                              [FE + 'test_writer_rejects_names_invalid_design_and_forged_identity_without_storage']),
    'fe-e2e-other-name': (flow(fe_request(), [write(path='other.html', content=design())]),
                          [FE + 'test_writer_rejects_names_invalid_design_and_forged_identity_without_storage']),
    'fe-e2e-script-downgrade': (flow(fe_request(), [write(path='argilla.html', content='<script>fetch("https://example.invalid")</script>')]),
                                [FE + 'test_writer_cannot_downgrade_original_skill_with_metadata']),
    'fe-e2e-no-content-then-correction': (flow(fe_request(), [then(write(), write(content=design()))]),
                                          [FE + 'test_writer_rejects_names_invalid_design_and_forged_identity_without_storage']),
    'fe-e2e-storage-failure-then-recovery': (flow(fe_request(), [write(content=design()), write(content=design())],
                                                  prepare=lambda side: setattr(side.fake, 'store_fails', 1)),
                                             [FE + 'test_storage_failure_cancellation_and_first_recovery']),
    'fe-cancel-in-storage-then-recovery': (cancel_at('store', 'frontend'), [FE + 'test_storage_failure_cancellation_and_first_recovery']),
    'fe-cancel-after-verification': (cancel_at('chat-post', 'frontend'),
                                     [FE + 'test_cancellation_after_verification_prevents_publication_and_next_turn_succeeds']),
    'fe-cancel-during-verification': (cancel_at('content', 'frontend'),
                                      [FE + 'test_cancellation_after_verification_prevents_publication_and_next_turn_succeeds']),
    # frontend verifier, canned receipts
    'fe-verify-extra-space': (canned('frontend', wrong=lambda p: p + b' '), [FE + 'test_verifier_rejects_consistent_receipt_for_wrong_bytes_and_other_brief']),
    'fe-verify-csp-case': (canned('frontend', wrong=lambda p: p.replace(b'Content-Security-Policy', b'Content-Security-PolicY')),
                           [FE + 'test_verifier_rejects_consistent_receipt_for_wrong_bytes_and_other_brief']),
    'fe-verify-script-page': (canned('frontend', wrong=lambda p: b'<!doctype html><html><script>fetch("/")</script></html>'),
                              [FE + 'test_verifier_rejects_consistent_receipt_for_wrong_bytes_and_other_brief']),
    'fe-verify-other-brief': (canned('frontend', other_brief=True), [FE + 'test_verifier_rejects_consistent_receipt_for_wrong_bytes_and_other_brief']),
    **{f'fe-verify-{fault}': (canned('frontend', fault), [FE + 'test_verifier_rejects_metadata_hash_identity_and_old_attachment_faults'])
       for fault in ('mime', 'hash', 'size', 'name', 'version', 'skill', 'call', 'old')},
    # TXT export, real plug-ins
    'te-e2e': (flow(te_request(), [write()]),
               [TE + 'test_resolved_skill_schema_does_not_advertise_bound_input_arguments', TE + 'test_filter_frozen_payload_and_upstream_tool_bypass',
                TE + 'test_omitted_content_binds_original_block_only_for_skill', TE + 'test_verified_files_event_order_and_cancel_clears_cards',
                TE + 'test_publication_guard_and_event_failure', TE + 'test_readiness_stale_tools_model_settings_and_missing_model',
                TE + 'test_diagnostic_allowlist_drops_payload_and_false_identity']),
    'te-e2e-unicode-fixture': (flow(FIXTURES[1]['prompt'], [write()]), [TE + 'test_filter_frozen_payload_and_upstream_tool_bypass']),
    'te-e2e-limit-4096': (flow(FIXTURES[-1]['prompt'], [write()]), [TE + 'test_omitted_content_binds_original_block_only_for_skill']),
    'te-e2e-limit-short-content': (flow(FIXTURES[-1]['prompt'], [write(path='limite.txt', content='A' * 4095)]),
                                   [TE + 'test_omitted_content_binds_original_block_only_for_skill']),
    'te-e2e-exact-arguments-twice': (flow(te_request(), [writes({'path': 'nota.txt', 'content': 'Testo.'}, {'path': 'nota.txt', 'content': 'Testo.'})]),
                                     [TE + 'test_writer_exact_arguments_deferred_event_and_concurrency']),
    **{f'te-e2e-wrong-args-{label}': (flow(te_request(), [write(path=name, content=text)]),
                                      [TE + 'test_wrong_args_and_forged_metadata_never_store', TE + 'test_no_retry_after_failed_tool_result_or_invalid_receipt'])
       for label, name, text in (('pdf', 'a.pdf', 'Testo.'), ('content', 'nota.txt', 'Wrong'), ('traversal', '../nota.txt', 'Testo.'))},
    'te-e2e-forged-client-fields': (flow(te_request(), [write()], extra=CLIENT_FORGED), [TE + 'test_wrong_args_and_forged_metadata_never_store',
                                                                                      TE + 'test_filter_frozen_payload_and_upstream_tool_bypass',
                                                                                      FE + 'test_txt_and_plain_requests_keep_provider_options_unchanged']),
    'te-e2e-changed-input-same-identity': (flow(te_request(), [writes({}, {'path': 'nota.txt', 'content': 'New'}), write()], follow=te_request('New')),
                                           [TE + 'test_same_identity_changed_input_conflicts_new_identity_succeeds']),
    'te-e2e-storage-failure-then-recovery': (flow(te_request(), [write(), write()], prepare=lambda side: setattr(side.fake, 'store_fails', 1)),
                                             [TE + 'test_store_failure_cancellation_and_recovery', TE + 'test_no_retry_after_failed_tool_result_or_invalid_receipt']),
    'te-cancel-in-storage-then-recovery': (cancel_at('store'), [TE + 'test_store_failure_cancellation_and_recovery']),
    'te-cancel-during-verification': (cancel_at('content'), [TE + 'test_cancellation_between_verification_stop_and_publication']),
    'te-cancel-at-publication-read': (cancel_at('chat-get-after-content'), [TE + 'test_publication_guard_and_event_failure']),
    'te-cancel-at-publication-store': (cancel_at('chat-post'), [TE + 'test_cancellation_between_verification_stop_and_publication',
                                                               TE + 'test_publication_guard_and_event_failure']),
    'te-cancel-at-files-event': (cancel_at('files-event'), [TE + 'test_verified_files_event_order_and_cancel_clears_cards',
                                                           TE + 'test_publication_guard_and_event_failure']),
    'te-files-event-fails': (event_fault('event-files-500'), [TE + 'test_publication_guard_and_event_failure']),
    'te-completion-event-false': (event_fault('event-completion-false'), [TE + 'test_publication_guard_and_event_failure']),
    # TXT verifier, canned receipts
    'te-verify-content-wrong': (canned('txt', content='Wrong'), [TE + 'test_download_content_oracle_rejects_consistent_wrong_receipt']),
    'te-verify-content-newline': (canned('txt', content='Testo.\n'), [TE + 'test_download_content_oracle_rejects_consistent_wrong_receipt']),
    'te-verify-content-right': (canned('txt'), [TE + 'test_download_content_oracle_rejects_consistent_wrong_receipt']),
    **{f'te-verify-{fault}': (canned('txt', fault), [TE + 'test_verification_faults_old_cards_and_multiple_ids'])
       for fault in ('403', '404', 'name', 'mime', 'size', 'hash', 'utf8', 'call', 'status', 'old', 'multiple', 'version')},
    # request validation and the native composer
    'te-invalid-empty-content': (lambda side: [send(side, body('m-empty', 'c-empty', te_request(''))), saved(side, 'c-empty')],
                                 [TE + 'test_invalid_request_does_not_dispatch_or_load_model']),
    'te-native-rejected-then-success': (native_rejected(then_success=True), [TE + 'test_native_rejected_txt_then_success_keeps_connected_history']),
    **{f'te-native-untrusted-{label}': (native_rejected(change), [TE + 'test_native_rejected_txt_untrusted_identity_never_writes'])
       for label, change in NATIVE_VARIANTS.items()},
    'te-native-other-owner': (native_rejected(owner='someone-else'), [TE + 'test_native_rejected_txt_untrusted_identity_never_writes']),
    'te-native-no-auth': (native_rejected(auth=False), [TE + 'test_native_rejected_txt_untrusted_identity_never_writes']),
    **{f'te-native-api-{fault}': (native_rejected(fault=fault), [TE + 'test_native_rejected_txt_api_failure_still_never_dispatches'])
       for fault in ('auth', 'load', 'malformed', 'save')},
    'te-native-readback-stale': (native_rejected(fault='stale'), [TE + 'test_native_rejection_readback_detects_unpublished_error']),
    'te-native-first-turn-concurrent': (native_first_turn(), [TE + 'test_native_first_turn_creates_owned_chat_once_before_dispatch']),
    'te-native-first-turn-unready': (native_first_turn(ready=False), [TE + 'test_native_first_turn_creates_owned_chat_once_before_dispatch']),
    # readiness
    'te-ready-stale-tool': (readiness(stale_tool), [TE + 'test_readiness_stale_tools_model_settings_and_missing_model']),
    'te-ready-stale-model-settings': (readiness(stale_model), [TE + 'test_readiness_stale_tools_model_settings_and_missing_model']),
    'te-ready-model-not-downloaded': (readiness(model_missing), [TE + 'test_readiness_stale_tools_model_settings_and_missing_model']),
    'te-ready-no-auth': (flow(te_request(), [write()], headers=f'x-earendel-window: {hd.WINDOW}\r\n'.encode()),
                         [TE + 'test_readiness_stale_tools_model_settings_and_missing_model']),
    # saved receipts
    'te-replay-valid': (replay('valid'), [TE + 'test_saved_receipt_replay_and_interrupted_attempt_do_not_forward']),
    'te-replay-invalid': (replay('invalid'), [TE + 'test_saved_receipt_replay_and_interrupted_attempt_do_not_forward']),
    'te-replay-interrupted': (replay('interrupted'), [TE + 'test_saved_receipt_replay_and_interrupted_attempt_do_not_forward']),
    # attempts and corrections
    'te-failed-tool-result-no-retry': (flow(te_request(), [write()], prepare=lambda side: setattr(side.fake, 'store_fails', 1)),
                                       [TE + 'test_no_retry_after_failed_tool_result_or_invalid_receipt']),
    'te-correction-then-verified': (flow(te_request(), [then(prose(''), write())]),
                                    [TE + 'test_single_correction_identical_failure_or_verified_success_before_deadline']),
    'te-correction-identical-failure': (flow(te_request(), [prose('')]),
                                        [TE + 'test_single_correction_identical_failure_or_verified_success_before_deadline']),
    **{f'te-attempt-waits-{name}': (attempt_waits(name), [TE + 'test_file_attempt_waits_for_observable_owned_task_completion'])
       for name in UNAVAILABLE},
    'te-first-completion-waits': (first_completion_waits, [TE + 'test_first_file_completion_waits_for_final_receipt_without_correction']),
}

CONCURRENT = {name for name in SCENARIOS if 'cancel' in name}

SLOW = {'te-verification-expiry': (expiry, [TE + 'test_verification_expiry_never_dispatches_corrective_continuation'])}


# Per-run values, and the machine's own measurements in the sample event. `python_version` comes
# from EARENDEL_PYTHON_VERSION, which the app's launcher sets (mac-setup.sh) and this harness
# does not; the Python side reads its own interpreter.
VOLATILE = ('request_id', 'session_id', 'elapsed_ms', 'timestamp', 'disk_free_bytes', 'process_cpu_seconds',
            'rss_peak_bytes', 'python_version')
_fake_log = hd.fake_log


def concurrent_log(side):
    """After a stop, the turn's own cancellation and the window stop each publish the cancelled
    reply (Python: recall's CancelledError path and stop_window's finish), concurrently; their
    requests interleave by timing. Within a run of consecutive requests with the same request
    line, the order is the race, so it is sorted; every request and its bytes still count."""
    entries, out, run = _fake_log(side), [], []
    for entry in entries + [None]:
        if run and (entry is None or entry.split(b'\r\n', 1)[0] != run[0].split(b'\r\n', 1)[0]):
            out += sorted(run)
            run = []
        if entry is not None:
            run.append(entry)
    return out


def diagnostics_lines(side):
    path = side.home / 'diag' / 'events.jsonl'
    return len(path.read_bytes().splitlines()) if path.is_file() else 0


def diagnostics_since(side, before):
    """New diagnostics events, without per-run values; a set, since how many phase/step
    observations a turn writes depends on poll timing."""
    path = side.home / 'diag' / 'events.jsonl'
    lines = path.read_bytes().splitlines()[before:] if path.is_file() else []
    events = set()
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            events.add('<not json>')
            continue
        for key in VOLATILE:
            event.pop(key, None)
        events.add(json.dumps(event, sort_keys=True, ensure_ascii=False))
    return sorted(events)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--rust', required=True)
    parser.add_argument('--python', default=hd.PY312)
    parser.add_argument('--only', action='append')
    parser.add_argument('--slow', action='store_true')
    parser.add_argument('--show', action='store_true')
    parser.add_argument('--list', action='store_true', help='print scenario -> tests and exit')
    args = parser.parse_args()
    every = {**SCENARIOS, **SLOW}
    if args.list:
        for name, (_, tests) in every.items():
            print(name, *tests, sep='\t')
        return 0
    hd.SHOW = args.show
    hd.FakeWebUI = StatusFiles
    hd.FakeOllama = TaggedOllama
    scratch = Path(tempfile.mkdtemp(prefix='skill-diff-', dir=os.environ.get('TL_SCRATCH') or None))
    hd.DUMP = scratch
    scenarios = dict(SCENARIOS)
    if args.slow:
        scenarios.update(SLOW)
    if args.only:
        scenarios = {k: v for k, v in every.items() if k in args.only}
    py = hd.Side('python', [args.python, '-B', str(HERE / 'run_python.py')], scratch, python=args.python)
    rs = hd.Side('rust', [args.rust], scratch, python=args.python)
    failures = 0
    try:
        for name, (function, _tests) in scenarios.items():
            def wrapped(side, function=function):
                side.ollama.downloaded = True
                before = diagnostics_lines(side)
                observed = function(side)
                hd.wait_idle(side)
                # What the plug-ins saw and decided, after the module settled; and the
                # diagnostics this turn wrote (the allowlisted fields only, as a set).
                return observed + ['PLUGIN ' + json.dumps(side.fake.plugin_log, sort_keys=True, ensure_ascii=False),
                                   'DIAG ' + json.dumps(diagnostics_since(side, before), ensure_ascii=False)]
            hd.fake_log = concurrent_log if name in CONCURRENT else _fake_log
            differences = hd.run_scenario(name, wrapped, [py, rs])
            if differences:
                failures += 1
                print(f'DIFF {name}', flush=True)
                for kind, a, b in differences:
                    print(f'  {kind}\n    python: {hd.show(a)}\n    rust:   {hd.show(b)}', flush=True)
            else:
                print(f'same {name}', flush=True)
    finally:
        py.stop()
        rs.stop()
        if not failures:
            shutil.rmtree(scratch, ignore_errors=True)
    print(f'{len(scenarios)} scenarios, {failures} with differences (logs in {scratch})')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
