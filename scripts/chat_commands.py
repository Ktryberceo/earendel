"""Chat-side commands: one allowlisted program run on the chat's attachments (M1.4).

"Converti questo video", "estrai l'audio", "conta le righe di questo CSV" are not projects:
the chat agent's `run_command` tool sends them here instead of to the developer job.

- Each chat has its own sandbox folder (a Workspace under Application Support). The turn's
  attachments are copied into `build/in/` (never the originals) and the program runs with
  `build/` as its directory: it reads `in/`, writes `out/`, with the workspace policy (no
  network, writes only in build/, allowlisted programs, time and file-size limits).
- Every file the program leaves in `out/` is published through the same authenticated storage
  as project archives: uploaded, read back and compared byte for byte, then attached to the
  reply. The reply text is written by the host from the real exit code, output and files,
  never by a model.
- The turn shows its phase and elapsed time like any other (task_loop progress and the
  in-chat event line).
"""
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import re
import shlex
import shutil
import stat
import time
import urllib.parse
import uuid
from pathlib import Path

from developer_workspace import Workspace

COMMAND_TIMEOUT_S = 600
MAX_INPUT_BYTES = 512 * 1024 * 1024
MAX_OUTPUT_FILE_BYTES = 512 * 1024 * 1024
MAX_OUTPUTS = 8
MAX_TOTAL_OUTPUT_BYTES = 1024 * 1024 * 1024
OUTPUT_EXCERPT_CHARS = 3000
CANCELLED = 'Comando annullato. Nessun file è stato pubblicato.'


def sandboxes_root():
    return Path(os.environ.get('EARENDEL_CHAT_SANDBOX_DIR',
                               str(Path.home() / 'Library/Application Support/Earendel/ChatSandboxes')))


def safe_name(name, taken=()):
    """A plain file name for the sandbox: letters, digits, dot, dash, underscore; unique."""
    base = Path(str(name or 'file')).name
    stem, suffix = os.path.splitext(base)
    stem = re.sub(r'[^A-Za-z0-9._-]+', '_', stem).strip('._-')[:60] or 'file'
    suffix = re.sub(r'[^A-Za-z0-9.]+', '', suffix)[:10]
    candidate, index = stem + suffix, 2
    while candidate in taken:
        candidate, index = f'{stem}-{index}{suffix}', index + 1
    return candidate


def attachments(body):
    """The current turn's attachments as [{'id'|'data', 'name', 'sandbox_name'}], in order."""
    groups = []
    if isinstance(body.get('files'), list):
        groups.append(body['files'])
    direct = body.get('user_message')
    if isinstance(direct, dict) and isinstance(direct.get('files'), list):
        groups.append(direct['files'])
    found, seen, taken = [], set(), []
    for item in (row for group in groups for row in group if isinstance(row, dict)):
        nested = item.get('file') if isinstance(item.get('file'), dict) else {}
        identity = item.get('id') or nested.get('id')
        url = item.get('url') if isinstance(item.get('url'), str) else ''
        if item.get('type') == 'image' and url.startswith('data:'):
            key, entry = url[:64], {'data': url}
            name = item.get('name') or f'immagine{len(found) + 1}' + (mimetypes.guess_extension(url[5:].split(';')[0]) or '.bin')
        elif isinstance(identity, str) and identity:
            key, entry = identity, {'id': identity}
            name = (item.get('name') or nested.get('filename') or (nested.get('meta') or {}).get('name') or 'file')
        else:
            continue
        if key in seen:
            continue
        seen.add(key)
        sandbox_name = safe_name(name, taken)
        taken.append(sandbox_name)
        found.append({**entry, 'name': str(name), 'sandbox_name': sandbox_name})
    return found


def attachment_note(body):
    """What the chat agent is told about the files it can work on."""
    files = attachments(body)
    if not files:
        return ''
    # Naming run_command here made Light rewrite requested programs inside it (2026-10-24).
    return '[File allegati: ' + ', '.join('in/' + f['sandbox_name'] for f in files) + ']'


class ChatSandbox:
    """Per-chat folder: inputs in build/in, outputs in build/out, commands run in build/."""

    def __init__(self, root):
        root = Path(root)
        if root.is_symlink() or root.parent.is_symlink():
            raise ValueError('unsafe_chat_sandbox')
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.workspace = Workspace(root)
        self.inputs = self.workspace.root / 'build' / 'in'
        self.outputs = self.workspace.root / 'build' / 'out'
        self.reset()

    def _real_dir(self, path):
        """A real directory at exactly this path (no symlink anywhere in it), or an error."""
        info = os.lstat(path)
        if not stat.S_ISDIR(info.st_mode) or os.path.realpath(path) != str(path):
            raise ValueError('unsafe_chat_sandbox')

    def reset(self):
        """Fresh in/ and out/ before every run. A previous command may have replaced them with a
        symlink or a file (it can write in build/); remove that, never follow it."""
        build = self.workspace.root / 'build'
        self._real_dir(build)
        for folder in (self.inputs, self.outputs):
            if os.path.lexists(folder):
                if os.path.islink(folder) or not os.path.isdir(folder):
                    os.unlink(folder)
                else:
                    shutil.rmtree(folder)
            folder.mkdir(mode=0o700)
            self._real_dir(folder)

    def add_input(self, sandbox_name, data):
        if safe_name(sandbox_name) != sandbox_name:
            raise ValueError('unsafe_input_name')
        self._real_dir(self.inputs)
        handle = os.open(self.inputs / sandbox_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(handle, 'wb') as out:
            out.write(data)
        return 'in/' + sandbox_name

    def read_outputs(self):
        """[(safe name, bytes)] of the regular files the command left in out/.

        Model-run code could leave symlinks or hard links to files outside the chat folder; the
        host is not sandboxed, so every file is opened without following links, through a handle
        on out/ itself, and must be a regular file with one link and within the size limit."""
        try:
            folder = os.open(self.outputs, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            return []
        found, taken, total = [], [], 0
        try:
            if os.path.realpath(self.outputs) != str(self.outputs):
                return []
            for entry in sorted(os.listdir(folder)):
                if len(found) >= MAX_OUTPUTS:
                    break
                try:
                    # Never open a FIFO or device: opening one could block the host forever.
                    if not stat.S_ISREG(os.lstat(entry, dir_fd=folder).st_mode):
                        continue
                    handle = os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
                except OSError:
                    continue
                with os.fdopen(handle, 'rb') as source:
                    info = os.fstat(source.fileno())
                    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_OUTPUT_FILE_BYTES
                            or total + info.st_size > MAX_TOTAL_OUTPUT_BYTES):
                        continue
                    data = source.read(MAX_OUTPUT_FILE_BYTES + 1)
                if len(data) > MAX_OUTPUT_FILE_BYTES or total + len(data) > MAX_TOTAL_OUTPUT_BYTES:
                    continue
                total += len(data)
                name = safe_name(entry, taken)
                taken.append(name)
                found.append((name, data))
        finally:
            os.close(folder)
        return found

    async def run(self, command, cancel_event=None, timeout=COMMAND_TIMEOUT_S):
        try:
            argv = shlex.split(command)
        except ValueError:
            return {'ok': False, 'reason': 'invalid_command', 'exit_code': None, 'stdout': '', 'stderr': ''}, []
        result = await self.workspace.run_command(argv, cancel_event=cancel_event, timeout=timeout, cwd='build',
                                                  file_limit=MAX_OUTPUT_FILE_BYTES)
        return result, (await asyncio.to_thread(self.read_outputs)) if result.get('ok') else []


def _size(count):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if count < 1024 or unit == 'GB':
            return f'{count:.0f} {unit}' if unit == 'B' else f'{count:.1f} {unit}'.replace('.', ',')
        count /= 1024


def describe(command, result, cards, seconds):
    """The reply, from facts only: command, exit code, real output, published files."""
    shown = command if len(command) <= 300 else command[:297] + '...'
    if result.get('reason') in ('command_not_allowed', 'invalid_command', 'command_path_outside_project',
                                'invalid_command_directory') or (result.get('reason') or '').startswith('missing_'):
        reasons = {'command_not_allowed': 'il programma non è tra quelli consentiti (python3, node, rustc, ffmpeg, ffprobe)',
                   'invalid_command': 'il comando non è scritto correttamente',
                   'command_path_outside_project': 'il comando usa un percorso fuori dalla cartella della chat',
                   'invalid_command_directory': 'la cartella della chat non è disponibile'}
        reason = result['reason']
        why = reasons.get(reason) or f'{reason.removeprefix("missing_")} non è installato su questo Mac'
        return f'Non ho eseguito `{shown}`: {why}. Nessun file è stato creato.'
    output = (result.get('stdout') or '').strip()
    errors = (result.get('stderr') or '').strip()
    if not result.get('ok'):
        state = 'è scaduto il tempo' if result.get('timed_out') else f'uscita {result.get("exit_code")}'
        text = f'Il comando `{shown}` non è riuscito ({state}, {seconds:.1f} s). Nessun file è stato pubblicato.'
        detail = errors or output
        if detail:
            text += '\n\n```\n' + detail[-OUTPUT_EXCERPT_CHARS:] + '\n```'
        return text
    text = f'Ho eseguito `{shown}` nella cartella della chat (uscita 0, {seconds:.1f} s).'
    if cards:
        text += ' File creati: ' + ', '.join(f'{c["name"]} ({_size(c["size"])})' for c in cards) + \
                '. Usa Scarica per salvarli sul Mac.'
    else:
        text += ' Non ha creato file.'
    if output:
        text += '\n\n```\n' + output[:OUTPUT_EXCERPT_CHARS] + ('\n...' if len(output) > OUTPUT_EXCERPT_CHARS else '') + '\n```'
    return text


# Task module integration --------------------------------------------------------------------

async def upload(loop, turn, name, payload):
    """Store bytes through Open WebUI's authenticated files API and read them back."""
    if safe_name(name) != name:
        raise ValueError('unsafe_output_name')   # never into a multipart header
    content_type = mimetypes.guess_type(name)[0] or 'application/octet-stream'
    boundary = 'earendel-' + uuid.uuid4().hex
    raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
           f'Content-Type: {content_type}\r\n\r\n').encode() + payload + f'\r\n--{boundary}--\r\n'.encode()
    status, _, value = await loop.exchange('POST', '/api/v1/files/?process=false',
        {**turn['auth'], 'content-type': 'multipart/form-data; boundary=' + boundary}, raw, timeout=120)
    if status != 200:
        raise ValueError('artifact_storage_failed')
    identity = json.loads(value).get('id')
    if not isinstance(identity, str) or not identity:
        raise ValueError('artifact_storage_failed')
    status, _, actual = await loop.exchange('GET', '/api/v1/files/' + urllib.parse.quote(identity, safe='') + '/content',
                                            turn['auth'], None, timeout=120)
    if status != 200 or actual != payload:
        raise ValueError('artifact_verification_failed')
    return {'type': 'file', 'id': identity, 'name': name, 'size': len(actual), 'content_type': content_type,
            'sha256': hashlib.sha256(actual).hexdigest()}


async def fetch_input(loop, turn, item):
    if 'data' in item:
        header, _, encoded = item['data'].partition(',')
        if ';base64' not in header:
            raise ValueError('attachment_unreadable')
        return base64.b64decode(encoded, validate=True)
    status, _, payload = await loop.exchange('GET', '/api/v1/files/' + urllib.parse.quote(item['id'], safe='') + '/content',
                                             turn['auth'], None, timeout=120)
    if status != 200 or not isinstance(payload, (bytes, bytearray)):
        raise ValueError('attachment_unreadable')
    return bytes(payload)


async def progress(loop, turn, text):
    turn['notice'] = text
    turn['phase'] = 'strumento'
    route = ('/api/v1/chats/' + urllib.parse.quote(turn['chat_id'], safe='') + '/messages/'
             + urllib.parse.quote(turn['message_id'], safe='') + '/event')
    try:
        await loop.exchange('POST', route, {**turn['auth'], 'content-type': 'application/json'},
            json.dumps({'type': 'chat:completion', 'data': {'content': text, 'done': False}}).encode(), timeout=3)
    except (OSError, ValueError, asyncio.TimeoutError):
        pass  # The task-loop progress line still shows the phase.


async def run_turn(loop, turn, body, command, owner):
    trace = turn.get('diagnostics')
    started = time.monotonic()
    cards, result = [], {}
    try:
        await progress(loop, turn, 'Comando: preparo gli allegati nella cartella della chat.')
        # Construction resets in/ and out/ (never following links a previous command left).
        sandbox = await asyncio.to_thread(ChatSandbox, owner / hashlib.sha256(turn['chat_id'].encode()).hexdigest()[:24])
        total = 0
        for item in attachments(body):
            data = await fetch_input(loop, turn, item)
            total += len(data)
            if total > MAX_INPUT_BYTES:
                raise ValueError('attachments_too_large')
            await asyncio.to_thread(sandbox.add_input, item['sandbox_name'], data)
        program = (shlex.split(command) or [''])[0] if command.strip() else ''
        await progress(loop, turn, f'Comando: eseguo {program} nella cartella della chat (senza rete).')
        if trace:
            trace.emit('phase', phase='tool', operation='tool')
        result, outputs = await sandbox.run(command, cancel_event=turn['cancel_event'])
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        if outputs:
            await progress(loop, turn, f'Comando: salvo e verifico {len(outputs)} file.')
            for name, data in outputs:
                cards.append(await upload(loop, turn, name, data))
        text = describe(command, result, cards, time.monotonic() - started)
        ok = await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'], text,
                                        files=cards, file_event=True)
        outcome = 'risposta' if ok and result.get('ok') else 'fallita'
        turn.update(outcome=outcome, phase=outcome, notice='' if outcome == 'risposta' else text, settled=True)
        if trace:
            trace.emit('artifact', tool='other', tool_outcome='verified' if cards else ('completed' if result.get('ok') else 'failed'))
            trace.finish('succeeded' if outcome == 'risposta' else 'failed')
    except asyncio.CancelledError:
        turn.update(outcome='annullata', phase='annullata', notice=CANCELLED, settled=True)
        await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'], CANCELLED, files=[], file_event=True)
        if trace:
            trace.finish('cancelled')
    except (OSError, ValueError) as error:
        reason = str(error) if str(error) in ('attachments_too_large', 'attachment_unreadable', 'unsafe_chat_sandbox',
                                              'artifact_storage_failed', 'artifact_verification_failed',
                                              'unsafe_output_name') else 'io_error'
        text = {'attachments_too_large': 'Gli allegati superano 512 MB: non li ho copiati. Nessun comando eseguito.',
                'attachment_unreadable': 'Non sono riuscito a leggere un allegato della chat. Nessun comando eseguito.',
                }.get(reason, 'Il comando non è stato completato e nessun file verificato è stato pubblicato.')
        turn.update(outcome='fallita', phase='fallita', notice=text, settled=True)
        await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'], text, files=[], file_event=True)
        if trace:
            trace.emit('error', error='io')
            trace.finish('failed')
    finally:
        loop.remember(turn)


async def dispatch(loop, writer, body, headers, trace, route):
    """Own the turn, save the reply placeholder, answer the request, run in the background."""
    auth = loop.auth_from(headers)
    message_id = body.get('assistant_message_id') or body.get('id')
    direct = body.get('user_message')
    if not auth or not isinstance(message_id, str) or not message_id or not isinstance(direct, dict):
        writer.write(loop.reply(403, json.dumps({'detail': 'Accesso Earendel richiesto per eseguire comandi.'})))
        await writer.drain()
        return True
    status, _, raw = await loop.exchange('GET', '/api/v1/auths/', auth, None, timeout=3)
    try:
        user_id = json.loads(raw).get('id') if status == 200 else None
    except ValueError:
        user_id = None
    if not isinstance(user_id, str):
        writer.write(loop.reply(403, json.dumps({'detail': 'Utente locale non disponibile.'})))
        await writer.drain()
        return True
    owned, turn = loop.begin_turn(message_id, body.get('chat_id') or '', headers)
    if not owned or turn is None:
        writer.write(loop.reply(409, json.dumps({'detail': 'Una richiesta è già in corso. Arrestala o attendi il risultato.'})))
        await writer.drain()
        return True
    chat_id = body.get('chat_id') or ''
    user = {key: direct.get(key) for key in ('id', 'role', 'content', 'parentId', 'files', 'timestamp') if key in direct}
    user.setdefault('role', 'user')
    if not isinstance(user.get('id'), str) or not isinstance(user.get('content'), str):
        loop.ACTIVE.pop(message_id, None)
        writer.write(loop.reply(400, json.dumps({'detail': 'Messaggio non valido.'})))
        await writer.drain()
        return True
    if not chat_id:
        chat = {'title': 'Comando', 'models': [body.get('model')], 'messages': [],
                'history': {'currentId': user['id'], 'messages': {user['id']: user}}, 'tags': []}
        status, _, raw = await loop.exchange('POST', '/api/v1/chats/new', {**auth, 'content-type': 'application/json'},
                                             json.dumps({'chat': chat}).encode())
        chat_id = json.loads(raw).get('id') if status == 200 else None
        if not chat_id:
            loop.ACTIVE.pop(message_id, None)
            writer.write(loop.reply(409, json.dumps({'detail': 'Chat non disponibile.'})))
            await writer.drain()
            return True
    status, _, raw = await loop.exchange('GET', '/api/v1/chats/' + urllib.parse.quote(chat_id, safe=''), auth, None)
    saved = json.loads(raw).get('chat') if status == 200 else None
    if not isinstance(saved, dict):
        loop.ACTIVE.pop(message_id, None)
        writer.write(loop.reply(409, json.dumps({'detail': 'Chat non disponibile.'})))
        await writer.drain()
        return True
    history = saved.setdefault('history', {}).setdefault('messages', {})
    existing = history.get(user['id']) or {}
    children = [c for c in existing.get('childrenIds') or [] if isinstance(c, str)]
    history[user['id']] = {**existing, **user, 'childrenIds': list(dict.fromkeys(children + [message_id]))}
    history[message_id] = {'id': message_id, 'parentId': user['id'], 'childrenIds': [], 'role': 'assistant',
                           'model': body.get('model'), 'content': 'Preparo il comando.', 'done': False}
    saved['history']['currentId'] = message_id
    status, _, _ = await loop.exchange('POST', '/api/v1/chats/' + urllib.parse.quote(chat_id, safe=''),
                                       {**auth, 'content-type': 'application/json'}, json.dumps({'chat': saved}).encode())
    if status != 200:
        loop.ACTIVE.pop(message_id, None)
        writer.write(loop.reply(409, json.dumps({'detail': 'Chat non disponibile.'})))
        await writer.drain()
        return True
    task_id = 'earendel-command-' + uuid.uuid4().hex
    now = time.monotonic()
    turn.update(chat_id=chat_id, chat_command=True, kind='command', phase='strumento', outcome='',
                notice='Comando: preparo gli allegati nella cartella della chat.', started_at=now,
                limit_s=COMMAND_TIMEOUT_S + 120, deadline=now + COMMAND_TIMEOUT_S + 120, pending_forward=False,
                provider_tasks={task_id}, cancel_event=asyncio.Event(), diagnostics=trace,
                route=route.get('route', 'command'), route_source=route.get('source', 'model'))
    owner = sandboxes_root() / hashlib.sha256(user_id.encode()).hexdigest()[:24]
    task = asyncio.create_task(run_turn(loop, turn, body, route.get('command') or '', owner))
    turn['task'] = task

    def finished(done):
        if loop.ACTIVE.get(message_id) is turn:
            loop.ACTIVE.pop(message_id, None)
    task.add_done_callback(finished)
    writer.write(loop.reply(200, json.dumps({'status': True, 'chat_id': chat_id, 'task_ids': [task_id]})))
    await writer.drain()
    return True


async def stop(turn):
    """Stop button: cancel the command (its process group is killed by the workspace)."""
    if turn.get('cancel_event'):
        turn['cancel_event'].set()
    task = turn.get('task')
    if task and not task.done():
        task.cancel()
    turn['stop_ok'] = True
    return True
