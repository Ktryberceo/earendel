"""Authenticated host integration for developer.project jobs and real artifacts."""
import asyncio
import hashlib
import json
import os
import re
import time
import urllib.parse
import uuid
from pathlib import Path

from developer_intent import developer_request, DEVELOPER_INPUT_HELP
from developer_jobs import DeveloperJob

ADMISSION = asyncio.Lock()


async def stop_owned(turn):
    job = turn.get('developer_job')
    if job:
        job.cancel.set()
    task = turn.get('task')
    if task and not turn.get('developer_cleanup') and not task.done() and not task.cancelling() and task is not asyncio.current_task():
        task.cancel()
    deadline = time.monotonic() + 10
    while task and task is not asyncio.current_task():
        try:
            await asyncio.wait_for(asyncio.shield(task), max(0.001, deadline - time.monotonic()))
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
        except (asyncio.TimeoutError, OSError, ValueError):
            return False
        following = turn.get('task')
        if following is task:
            break
        task = following
    return bool(turn.get('stop_ok') and turn.get('stopped_event').is_set())


def private_write(path, value):
    raw = json.dumps(value, ensure_ascii=False, indent=2).encode()
    if path.is_symlink():
        raise ValueError('unsafe_job_record')
    temporary = path.with_name(path.name + '.tmp-' + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(raw)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def record_failure(path, value):
    """A full disk must not suppress the terminal UI declaration."""
    try:
        private_write(path, value)
    except (OSError, ValueError):
        return False
    return True


async def active_context(loop, body, headers):
    """Resolve only ancestors of the native current user turn, not other chats."""
    direct = body.get('user_message')
    chat_id = body.get('chat_id')
    if not isinstance(direct, dict) or not chat_id or not direct.get('parentId'):
        return body
    text = str(direct.get('content') or '')
    if not re.match(r'\s*(?:[*\-]\s*)*(?:ok|s[iì]|vai|procedi|continua|metti|salva|compila|avvia|esegui|lancia)\b', text, re.I):
        return body
    status, _, raw = await loop.exchange('GET', '/api/v1/chats/' + urllib.parse.quote(chat_id, safe=''),
                                        headers, None, timeout=3)
    if status != 200:
        raise ValueError('developer_parent_unavailable')
    try:
        saved = loop.messages_of(json.loads(raw))
    except (ValueError, TypeError):
        raise ValueError('developer_parent_unavailable')
    branch, seen, parent = [], set(), direct['parentId']
    while parent and parent not in seen:
        seen.add(parent)
        message = saved.get(parent)
        if not isinstance(message, dict):
            raise ValueError('developer_parent_unavailable')
        branch.append({key: message.get(key) for key in ('id', 'role', 'content', 'parentId')})
        parent = message.get('parentId')
    return {**body, 'messages': list(reversed(branch)) + [direct]}


async def event(loop, turn, text):
    if turn.get('cancelled'):
        return
    turn['phase'] = 'strumento'
    turn['notice'] = text
    trace = turn.get('diagnostics')
    if trace:
        trace.emit('phase', phase='tool', operation='developer')
    route = ('/api/v1/chats/' + urllib.parse.quote(turn['chat_id'], safe='') + '/messages/'
             + urllib.parse.quote(turn['message_id'], safe='') + '/event')
    await loop.exchange('POST', route, {**turn['auth'], 'content-type': 'application/json'},
        json.dumps({'type': 'chat:completion', 'data': {'content': text, 'done': False}}).encode(), timeout=3)


async def upload(loop, turn, result):
    """Upload bytes through existing authenticated storage, then retrieve proof."""
    boundary = 'earendel-' + uuid.uuid4().hex
    name, payload = result['name'], result['payload']
    raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
           'Content-Type: application/zip\r\n\r\n').encode() + payload + f'\r\n--{boundary}--\r\n'.encode()
    status, _, value = await loop.exchange('POST', '/api/v1/files/?process=false',
        {**turn['auth'], 'content-type': 'multipart/form-data; boundary=' + boundary}, raw, timeout=20)
    if status != 200:
        raise ValueError('artifact_storage_failed')
    stored = json.loads(value)
    identity = stored.get('id')
    if not isinstance(identity, str) or not identity:
        raise ValueError('artifact_storage_failed')
    turn['developer_upload_id'] = identity
    route = '/api/v1/files/' + urllib.parse.quote(identity, safe='') + '/content'
    status, _, actual = await loop.exchange('GET', route, turn['auth'], None, timeout=20)
    if status != 200 or actual != payload:
        raise ValueError('artifact_verification_failed')
    return {'type': 'file', 'id': identity, 'name': name, 'size': len(actual), 'content_type': 'application/zip'}


def publication_remaining(turn):
    """Publication uses the original turn ceiling, never a fresh time budget."""
    remaining = turn['deadline'] - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('developer_deadline')
    return remaining


async def terminal_message(loop, turn, text):
    # Cleanup/error reporting needs a short independent allowance after expiry.
    # It must not turn the failed publication into another unbounded task.
    try:
        async with asyncio.timeout(3):
            return await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'],
                                               text, files=[], file_event=True)
    except (OSError, ValueError, TimeoutError):
        return False


def finish_owned(loop, turn, record, identity, chat_id, message_id, done):
    """A cancelled coroutine may never enter run_owned's try/finally."""
    def settled():
        loop.trace_finish(turn)
        if loop.ACTIVE.get(message_id) is turn:
            loop.ACTIVE.pop(message_id, None)
    if done.cancelled() and not turn.get('developer_started'):
        record_failure(record, {'identity': identity, 'chat_id': chat_id, 'state': 'cancelled'})
        turn.update(outcome='annullata', phase='annullata', notice=loop.CANCELLED, settled=True,
                    developer_cleanup=True, stop_ok=False)
        async def cleanup():
            try:
                await terminal_message(loop, turn, loop.CANCELLED)
            finally:
                turn['stop_ok'] = True
                turn['stopped_event'].set()
                settled()
        turn['task'] = asyncio.create_task(cleanup())
        return
    settled()
    if not done.cancelled():
        done.exception()


async def run_owned(loop, body, turn, workspace, record, identity):
    turn['developer_started'] = True
    if 'deadline' not in turn:
        turn['deadline'] = turn.get('started_at', time.monotonic()) + min(turn['developer_contract'].get('limit_s', 900), 900)
    job = DeveloperJob(workspace, turn['developer_contract'], body['model'],
                       notify=lambda text: event(loop, turn, text))
    if hasattr(job, 'deadline'):
        job.deadline = min(job.deadline, turn['deadline'])
    turn['developer_job'] = job
    try:
        publication_remaining(turn)
        await event(loop, turn, 'Verifico gli strumenti e lo spazio del progetto.')
        admission = await workspace.admission()
        if not admission.get('ok'):
            raise ValueError('project_confinement_unavailable')
        tools = admission['prerequisites']['tools']
        required = {'rust': ('rustc', 'clang'), 'python': ('python',), 'node': ('node',)}[turn['developer_contract']['runtime']]
        if any(not tools.get(name) for name in required):
            raise ValueError('project_prerequisite_missing')
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        publication_remaining(turn)
        result = await job.run()
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        history = result.pop('history', [])
        private_write(record.with_name(record.stem + '-evidence.json'), {'identity': identity, 'history': history})
        if not result.get('ok'):
            reason = result.get('reason', 'developer_failed')
            private_write(record, {'identity': identity, 'chat_id': turn['chat_id'], 'state': 'failed', 'reason': reason})
            text = 'Il progetto non ha superato build e test. I sorgenti e gli errori sono conservati; nessun eseguibile verificato.'
            await terminal_message(loop, turn, text)
            turn.update(outcome='fallita', phase='fallita', notice=text, settled=True)
            return
        async with asyncio.timeout(publication_remaining(turn)):
            await event(loop, turn, 'Salvo e verifico il progetto.')
            publication_remaining(turn)
            card = await upload(loop, turn, result)
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        text = ('Progetto creato: sorgenti, build e test verificati. Usa Scarica per salvarlo sul Mac. '
                'L’avvio grafico e il salvataggio sulla Scrivania non sono ancora confermati.')
        async with asyncio.timeout(publication_remaining(turn)):
            ok = await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'], text,
                                           files=[card], guard=turn, file_event=True)
        publication_remaining(turn)
        if not ok:
            raise ValueError('artifact_publication_failed')
        turn['developer_published'] = True
        private_write(record, {'identity': identity, 'chat_id': turn['chat_id'], 'state': 'verified_build', 'file': card,
                              'sha256': result['sha256'], 'launch_observed': False, 'desktop_saved': False})
        publication_remaining(turn)
        turn.update(outcome='risposta', phase='risposta', notice='', settled=True)
        trace = turn.get('diagnostics')
        if trace:
            trace.emit('artifact', tool='project_runner', tool_outcome='verified')
    except asyncio.CancelledError:
        job.cancel.set()
        record_failure(record, {'identity': identity, 'chat_id': turn['chat_id'], 'state': 'cancelled'})
        await terminal_message(loop, turn, loop.CANCELLED)
        turn.update(outcome='annullata', phase='annullata', notice=loop.CANCELLED, settled=True)
        raise
    except (OSError, ValueError, TimeoutError):
        turn['developer_published'] = False
        record_failure(record, {'identity': identity, 'chat_id': turn['chat_id'], 'state': 'failed', 'reason': 'job_or_publication_failed'})
        text = 'Il progetto non è stato completato o salvato correttamente. Non dichiaro un eseguibile disponibile.'
        await terminal_message(loop, turn, text)
        turn.update(outcome='fallita', phase='fallita', notice=text, settled=True)
    finally:
        job.cancel.set()
        clean = True
        identity = turn.get('developer_upload_id')
        if identity and not turn.get('developer_published'):
            try:
                status, _, _ = await loop.exchange('DELETE', '/api/v1/files/' + urllib.parse.quote(identity, safe=''),
                                                 turn['auth'], None, timeout=3)
                clean = status in (200, 204, 404)
            except (OSError, ValueError, TimeoutError):
                clean = False
        turn['stop_ok'] = clean
        turn['stopped_event'].set()
        loop.remember(turn)


async def dispatch(loop, writer, body, headers, trace):
    initial = developer_request(body)
    direct = body.get('user_message')
    followup = (isinstance(direct, dict) and body.get('chat_id') and direct.get('parentId')
                and re.match(r'\s*(?:[*\-]\s*)*(?:ok|s[iì]|vai|procedi|continua|metti|salva|compila|avvia|esegui|lancia)\b', str(direct.get('content') or ''), re.I))
    if initial is None and not followup:
        return False
    auth = loop.auth_from(headers)
    window = headers.get(loop.WINDOW_HEADER, '')
    message_id = body.get('assistant_message_id') or body.get('id')
    if not auth or not re.fullmatch(r'[0-9a-fA-F-]{36}', window) or not isinstance(message_id, str) or not message_id:
        writer.write(loop.reply(403, json.dumps({'detail': 'Accesso e finestra Earendel richiesti per lavorare sul progetto.'})))
        await writer.drain()
        return True
    current = loop.ACTIVE.get(message_id)
    borrowed = bool(loop.turn_busy(current) and current.get('auth') == auth and current.get('window_id') == window)
    if borrowed:
        # A retry already has a cancellable owner. Never replace its job/task.
        turn = current
    else:
        owned, turn = loop.begin_turn(message_id, body.get('chat_id') or '', headers)
        if not owned:
            writer.write(loop.reply(409, json.dumps({'detail': 'Una richiesta è già in corso. Arrestala o attendi il risultato.'})))
            await writer.drain()
            return True
        # The branch lookup and lock wait must be visible to Stop too. The
        # nonempty marker is ownership, never a validated project contract.
        turn.update(developer_contract=initial or {'pending_context': True}, diagnostics=trace,
                    pending_forward=False, task=asyncio.current_task())
    try:
        body = await active_context(loop, body, headers)
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        if developer_request(body) is None:
            return False
        async with ADMISSION:
            if turn.get('cancelled'):
                raise asyncio.CancelledError()
            return await _dispatch(loop, writer, body, headers, trace, claimed=None if borrowed else turn)
    finally:
        if not borrowed and turn.get('task') is asyncio.current_task():
            turn['stop_ok'] = True
            turn['stopped_event'].set()
            if turn.get('cancelled'):
                turn.update(outcome='annullata', phase='annullata', notice=loop.CANCELLED, settled=True)
                loop.remember(turn)
                publish = getattr(loop, 'declare_message', None)
                if callable(publish) and turn.get('chat_id'):
                    try:
                        await publish(turn['chat_id'], turn['message_id'], turn.get('auth') or {},
                                      loop.CANCELLED, files=[], file_event=True)
                    except (OSError, ValueError, TimeoutError):
                        pass
            if loop.ACTIVE.get(message_id) is turn:
                loop.ACTIVE.pop(message_id, None)


async def _dispatch(loop, writer, body, headers, trace, claimed=None):
    """Return False for ordinary chat; fail closed before developer host effects."""
    contract = developer_request(body)
    if contract is None:
        return False
    if contract.get('skill_error'):
        writer.write(loop.reply(400, json.dumps({'detail': DEVELOPER_INPUT_HELP})))
        await writer.drain()
        return True
    auth = loop.auth_from(headers)
    window = headers.get(loop.WINDOW_HEADER, '')
    message_id = body.get('assistant_message_id') or body.get('id')
    direct = body.get('user_message')
    if (not auth or not re.fullmatch(r'[0-9a-fA-F-]{36}', window)
            or not isinstance(message_id, str) or not message_id):
        writer.write(loop.reply(403, json.dumps({'detail': 'Accesso e finestra Earendel richiesti per lavorare sul progetto.'})))
        await writer.drain()
        return True
    for active in list(loop.ACTIVE.values()):
        if active is claimed:
            continue
        if loop.turn_busy(active):
            same = (active.get('message_id') == message_id and active.get('auth') == auth
                    and active.get('window_id') == window and
                    (not body.get('chat_id') or body['chat_id'] == active.get('chat_id')))
            if same and active.get('developer_contract') == contract:
                writer.write(loop.reply(200, json.dumps(active['developer_response'])))
            else:
                writer.write(loop.reply(409, json.dumps({'detail': 'Una richiesta è già in corso. Arrestala o attendi il risultato.'})))
            await writer.drain()
            return True
    if claimed is None:
        owned, turn = loop.begin_turn(message_id, body.get('chat_id') or '', headers)
        if not owned:
            raise ValueError('project_claim_failed')
    else:
        turn = claimed
    if turn.get('cancelled'):
        raise asyncio.CancelledError()
    loop.attach_decision(turn, body, time.monotonic())
    turn.update(developer_contract=contract, diagnostics=trace, pending_forward=False,
                task=asyncio.current_task())
    try:
        return await _admit(loop, writer, body, headers, trace, contract, auth, window, message_id, direct, turn)
    finally:
        if turn.get('task') is asyncio.current_task():
            turn['stop_ok'] = True
            turn['stopped_event'].set()
            if turn.get('cancelled'):
                turn.update(outcome='annullata', phase='annullata', notice=loop.CANCELLED, settled=True)
                loop.remember(turn)
            if loop.ACTIVE.get(message_id) is turn:
                loop.ACTIVE.pop(message_id, None)


async def _admit(loop, writer, body, headers, trace, contract, auth, window, message_id, direct, turn):
    status, _, raw = await loop.exchange('GET', '/api/v1/auths/', auth, None, timeout=3)
    try:
        user_id = json.loads(raw).get('id') if status == 200 else None
    except ValueError:
        user_id = None
    if not isinstance(user_id, str) or body.get('model') not in loop.verification.CHAT_MODELS:
        writer.write(loop.reply(403, json.dumps({'detail': 'Utente o modello locale non disponibile.'})))
        await writer.drain()
        return True
    status, _, tasks = await loop.exchange('GET', '/api/tasks', auth, None, timeout=3)
    if status != 200 or json.loads(tasks).get('tasks') != []:
        writer.write(loop.reply(409, json.dumps({'detail': 'Il modello sta già lavorando. Attendi il risultato prima del progetto.'})))
        await writer.drain()
        return True
    base = Path(os.environ.get('EARENDEL_PROJECTS_DIR', str(Path.home() / 'Library/Application Support/Earendel/Projects')))
    if any(parent.is_symlink() for parent in (base, *base.parents)):
        raise ValueError('unsafe_project_directory')
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    owner = base / hashlib.sha256(user_id.encode()).hexdigest()[:24]
    if owner.is_symlink():
        raise ValueError('unsafe_project_directory')
    owner.mkdir(mode=0o700, exist_ok=True)
    records = owner / '.earendel-jobs'
    if records.is_symlink():
        raise ValueError('unsafe_job_directory')
    records.mkdir(mode=0o700, exist_ok=True)
    record = records / (hashlib.sha256(message_id.encode()).hexdigest() + '.json')
    if record.is_symlink():
        raise ValueError('unsafe_job_record')
    identity = {'request_sha256': contract['request_sha256'], 'model': body['model'], 'window': window}
    if record.exists():
        previous = json.loads(record.read_bytes())
        if previous.get('identity') != identity or (body.get('chat_id') and body['chat_id'] != previous.get('chat_id')):
            code, text = 409, 'La richiesta precedente ha dati diversi. Invia un nuovo turno esplicito.'
        elif previous.get('state') == 'verified_build':
            card = previous['file']
            status, _, actual = await loop.exchange('GET', '/api/v1/files/' + urllib.parse.quote(card['id'], safe='') + '/content', auth, None)
            if status == 200 and hashlib.sha256(actual).hexdigest() == previous['sha256']:
                published = await loop.declare_message(previous['chat_id'], message_id, auth,
                    'Progetto già verificato. Usa Scarica per salvarlo.', files=[card], file_event=True)
                writer.write(loop.reply(200 if published else 409, json.dumps({'status': bool(published), 'chat_id': previous['chat_id'], 'task_ids': []})))
                await writer.drain()
                return True
            code, text = 409, 'L’artefatto precedente non è più verificabile. Il progetto resta conservato.'
        else:
            code, text = 409, 'Il precedente lavoro è interrotto o fallito. Invia un nuovo turno per riprenderlo.'
        writer.write(loop.reply(code, json.dumps({'detail': text})))
        await writer.drain()
        return True
    from developer_workspace import Workspace
    slug = contract['project_slug'] or ('progetto-' + hashlib.sha256(message_id.encode()).hexdigest()[:12])
    workspace = Workspace(owner / slug)
    # Admission probes, tool readiness and actual files precede generation.
    job = DeveloperJob(workspace, contract, body['model'])
    job.context()
    chat_id = body.get('chat_id') or ''
    user = direct if isinstance(direct, dict) else {'id': str(uuid.uuid4()), 'role': 'user',
        'content': contract['request'], 'parentId': None, 'timestamp': int(time.time())}
    if not chat_id:
        chat = {'title': 'Progetto locale', 'models': [body['model']], 'messages': [],
                'history': {'currentId': user['id'], 'messages': {user['id']: user}}, 'tags': []}
        status, _, raw = await loop.exchange('POST', '/api/v1/chats/new',
            {**auth, 'content-type': 'application/json'}, json.dumps({'chat': chat}).encode())
        chat_id = json.loads(raw).get('id') if status == 200 else None
        if not chat_id:
            raise ValueError('project_chat_unavailable')
    status, _, raw = await loop.exchange('GET', '/api/v1/chats/' + urllib.parse.quote(chat_id, safe=''), auth, None)
    if status != 200:
        raise ValueError('project_chat_unavailable')
    saved = json.loads(raw)['chat']
    history = saved.setdefault('history', {}).setdefault('messages', {})
    user = {**user, 'childrenIds': [message_id]}
    history[user['id']] = user
    history[message_id] = {'id': message_id, 'parentId': user['id'], 'childrenIds': [],
        'role': 'assistant', 'model': body['model'], 'content': 'Preparo il progetto locale.', 'done': False}
    saved['history']['currentId'] = message_id
    status, _, _ = await loop.exchange('POST', '/api/v1/chats/' + urllib.parse.quote(chat_id, safe=''),
        {**auth, 'content-type': 'application/json'}, json.dumps({'chat': saved}).encode())
    if status != 200:
        raise ValueError('project_chat_unavailable')
    turn['chat_id'] = chat_id
    trace.skill = {'skill_id': contract['skill_id'], 'skill_version': contract['skill_version']}
    task_id = 'earendel-project-' + uuid.uuid4().hex
    response = {'status': True, 'chat_id': chat_id, 'task_ids': [task_id]}
    turn['developer_response'] = response
    turn['provider_tasks'] = {task_id}
    private_write(record, {'identity': identity, 'chat_id': chat_id, 'state': 'running'})
    task = asyncio.create_task(run_owned(loop, body, turn, workspace, record, identity))
    turn['task'] = task
    def finished(done):
        finish_owned(loop, turn, record, identity, chat_id, message_id, done)
    task.add_done_callback(finished)
    writer.write(loop.reply(200, json.dumps(response)))
    await writer.drain()
    return True
