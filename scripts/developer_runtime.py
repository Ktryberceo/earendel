"""Authenticated host integration for developer.project jobs and real artifacts."""
import asyncio
import hashlib
import html
import json
import os
import re
import time
import urllib.parse
import uuid
from pathlib import Path

from developer_intent import developer_request, normalize_developer_intent, route_of, DEVELOPER_INPUT_HELP, DEVELOPER_LIMIT_S
from developer_jobs import DeveloperJob
import developer_settings
import heavy_model
from runtime_diagnostics import clean_job_progress
from rea_intent import rea_request


async def pending_clarification(loop, body, headers):
    """The open-questions receipt the current user message answers, or None.

    Host state decides: the user message's parent is an assistant message whose job stopped
    with state needs_clarification in this account's records, in the same chat. No model and
    no keywords are involved; a client cannot forge a receipt.
    """
    direct = body.get('user_message') if isinstance(body, dict) else None
    parent = direct.get('parentId') if isinstance(direct, dict) else None
    auth = loop.auth_from(headers)
    if not isinstance(parent, str) or not parent or not auth or not body.get('chat_id'):
        return None
    try:
        status, _, raw = await loop.exchange('GET', '/api/v1/auths/', auth, None, timeout=3)
        user_id = json.loads(raw).get('id') if status == 200 else None
    except (OSError, ValueError, asyncio.TimeoutError):
        return None
    if not isinstance(user_id, str):
        return None
    base = Path(os.environ.get('EARENDEL_PROJECTS_DIR', str(Path.home() / 'Library/Application Support/Earendel/Projects')))
    path = base / hashlib.sha256(user_id.encode()).hexdigest()[:24] / '.earendel-jobs' / (hashlib.sha256(parent.encode()).hexdigest() + '.json')
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
            return None
        receipt = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    if (not isinstance(receipt, dict) or receipt.get('state') != 'needs_clarification'
            or receipt.get('chat_id') != body.get('chat_id') or not isinstance(receipt.get('request'), str)
            or receipt.get('runtime') not in ('rust', 'python', 'node')):
        return None
    return receipt


def project_request(body):
    """Pure capability selection; a REA request never grants developer actions."""
    return rea_request(body) or developer_request(body)


def is_rea(contract):
    return isinstance(contract, dict) and contract.get("skill_id") == "rea.static.feature"

ADMISSION = asyncio.Lock()
SOURCE_FINALIZATION_SECONDS = 10


async def stop_owned(turn):
    job = turn.get('developer_job')
    if turn.get('rea_cleanup_blocked'):
        if job is None:
            return False
        try:
            async with asyncio.timeout(10):
                await job.close()
            if not job.cleanup_ok:
                return False
            turn['rea_cleanup_blocked'] = False
            path = turn.get('rea_record_path')
            if path:
                value = json.loads(Path(path).read_bytes())
                value['cleanup_unconfirmed'] = False
                private_write(Path(path), value)
            loop = turn.get('rea_loop')
            if loop is None:
                return False
            turn['task'] = asyncio.current_task()
            await finish_lifecycle(loop, turn, True)
            if loop.ACTIVE.get(turn['message_id']) is turn:
                loop.ACTIVE.pop(turn['message_id'], None)
            return bool(turn.get('stop_ok'))
        except (OSError, ValueError, TimeoutError):
            turn['rea_cleanup_blocked'] = True
            return False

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


def desktop_copy(turn, workspace, desktop=None):
    """Copy the verified native app to the Desktop when the request asked for it."""
    contract = turn.get('developer_contract') or {}
    if not (contract.get('export_desktop') and contract.get('needs_launch') and contract.get('runtime') == 'rust'):
        return None
    slug = contract.get('project_slug')
    name = slug if isinstance(slug, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', slug) else 'Progetto'
    try:
        return workspace.copy_app_to(desktop or Path.home() / 'Desktop', name)
    except Exception:
        # The verified ZIP remains the deliverable; never claim a Desktop copy.
        return None


_LEARNING = set()  # background learning tasks, kept referenced until they finish


def learn_after_job(job, result, history, turn, body, job_id, loop=None):
    """M1.24: a native tool-loop job records its skill reads and verdict and, when the host verified it, is
    queued; drafting then waits for the person to be idle (developer_skill_learning.drain under ADMISSION,
    the developer job's own lease), never loads a model and yields to any new request."""
    if result.get('reason') == 'needs_clarification' or not hasattr(job, 'brief'):
        return
    import developer_skill_learning
    contract = turn.get('developer_contract') or {}
    model = getattr(job, 'review_v2_model', None) or body.get('model')
    developer_skill_learning.after_job(job_id, dict(result), list(history), contract.get('request', ''),
                                       contract.get('runtime', ''), model, brief=getattr(job, 'brief', None))
    if loop is None or any(not task.done() for task in _LEARNING):
        return

    def idle():
        return not ADMISSION.locked() and not any(loop.turn_busy(t) for t in getattr(loop, 'ACTIVE', {}).values())
    task = asyncio.create_task(developer_skill_learning.drain(idle, lease=ADMISSION))
    _LEARNING.add(task)
    task.add_done_callback(_LEARNING.discard)


async def yield_learning(limit_s=5):
    """Cancel any skill drafting still running (developer_skill_learning.drain logs it as 'yielded') and wait
    until it has let go of ADMISSION, so the new request is never refused (Rust lead, 2026-10-26: a 409 came
    from checking the lease before the cancelled drain released it). Returns how many were cancelled."""
    running = [task for task in _LEARNING if not task.done()]
    for task in running:
        task.cancel()
    if running:
        await asyncio.wait(running, timeout=limit_s)
    return len(running)


def support_receipt(value):
    """Persist host tool identities only, never model instructions or caller roots."""
    if (not isinstance(value, dict) or value.get('path') != 'earendel_macos.rs'
            or any(not isinstance(value.get(key), str) or not re.fullmatch(r'[0-9a-f]{64}', value[key])
                   for key in ('source_sha256', 'workspace_sha256'))):
        return None
    return {key: value[key] for key in ('path', 'source_sha256', 'workspace_sha256')}


def review_receipt(job):
    """Current job evidence only; never inherited from a caller/ancestor receipt."""
    value = getattr(job, 'review_report', None)
    hashes = ('review_fingerprint', 'source_fingerprint', 'request_sha256', 'summary_sha256')
    if (not isinstance(value, dict) or value.get('state') != 'model_review_completed'
            or type(value.get('finish')) is not bool
            or any(not isinstance(value.get(key), str) or not re.fullmatch(r'[0-9a-f]{64}', value[key]) for key in hashes)
            or value.get('acceptance_verified') is not False or value.get('execution_observed') is not False
            or not isinstance(value.get('model'), str) or len(value['model']) > 128):
        return None
    return {key: value[key] for key in ('state', 'finish', 'model', *hashes,
                                       'acceptance_verified', 'execution_observed')}


def acceptance_receipt(result):
    """The checker's verdict as the receipt keeps it: the host's label and why (never observed outputs).
    The state stays verified_build (a delivered build); labelled_verified says what the chat called it."""
    import developer_checker
    acceptance = result.get('acceptance') if isinstance(result.get('acceptance'), dict) else {}
    return {'labelled_verified': developer_checker.labelled_verified(result),
            'acceptance': {'state': acceptance.get('state') or 'absent', 'reason': acceptance.get('reason'),
                           'checks': acceptance.get('checks', 0), 'ran': acceptance.get('ran', 0)}}


def project_continuation(text):
    intent = normalize_developer_intent(text)
    continuation = re.match(r'(?:puoi\s+|per favore\s+)?(?:ok|s[iì]|vai|procedi|continua|metti|salva|compila|avvia|esegui|lancia|modific\w*|aggiorn\w*|corregg\w*|ripar\w*|aggiung\w*)\b', intent, re.I)
    creation = re.match(r'(?:(?:ok|s[iì]|bene)[,!. ]*)?(?:puoi\s+|per favore\s+)?(?:crea\w*|costruisc\w*|genera\w*|realizz\w*|svilupp\w*|implement\w*|create|make|develop)\b', intent, re.I)
    return bool(continuation and not creation)


def job_receipt(turn, identity, state, **extra):
    binding = turn.get('developer_receipt') or {}
    value = {'identity': identity, 'chat_id': turn['chat_id'], 'state': state,
             **{key: binding[key] for key in ('workspace_slug', 'user_message_id', 'assistant_message_id',
                                             'user_message_sha256', 'user_parent_id')
                if key in binding}, **extra}
    job = turn.get('developer_job')
    snapshot = getattr(job, 'progress_snapshot', None)
    progress = clean_job_progress(snapshot()) if callable(snapshot) else {}
    if progress:
        value['progress'] = progress
    support = support_receipt(getattr(job, 'support', None)) or support_receipt(turn.get('developer_host_support'))
    if support:
        value['host_support'] = support
    review = review_receipt(job)
    if review:
        value['model_review'] = review
    migration = getattr(job, 'migration_result', None) or turn.get('developer_migration_result')
    if migration:
        value['sqlite_migration'] = migration
    return value


def migration_notice(turn):
    migration = getattr(turn.get('developer_job'), 'migration_result', None) or turn.get('developer_migration_result')
    if not migration:
        return ''
    version = migration['current']['user_version']
    if migration.get('publication_pending') is True:
        return (f' È stata osservata la copia SQLite alla versione {version}, ma la persistenza non è confermata. '
                'L’originale e la versione precedente sono conservati; verifica Stato dati in Progetti locali prima di riprovare.')
    return (f' La copia SQLite è già aggiornata alla versione {version}; '
            'l’originale e la versione precedente sono conservati. Usa Stato dati o Ripristina versione precedente in Progetti locali.')


def ancestor_project(records, chat_id, messages, user):
    """Read only host receipts addressed by the authenticated saved ancestor chain."""
    parent, seen = user.get('parentId'), {user['id']}
    while parent:
        if not isinstance(parent, str) or parent in seen:
            raise ValueError('developer_parent_unavailable')
        seen.add(parent)
        message = messages.get(parent)
        if not isinstance(message, dict) or message.get('id', parent) != parent:
            raise ValueError('developer_parent_unavailable')
        if message.get('role') == 'user' and developer_request({
                'user_message': message, 'messages': list(messages.values())}) is None:
            # An intervening unrelated/cancelled user turn ends delegation.
            return None
        if message.get('role') == 'assistant':
            path = records / (hashlib.sha256(parent.encode()).hexdigest() + '.json')
            if path.is_symlink():
                raise ValueError('unsafe_job_record')
            if path.exists():
                try:
                    receipt = json.loads(path.read_bytes())
                except (OSError, ValueError):
                    raise ValueError('developer_receipt_invalid') from None
                if not isinstance(receipt, dict):
                    raise ValueError('developer_receipt_invalid')
                # Old receipts without project binding cannot authorize a reopen.
                if receipt.get('workspace_slug'):
                    previous_user = messages.get(message.get('parentId'))
                    if (receipt.get('chat_id') != chat_id or receipt.get('assistant_message_id') != parent
                            or not isinstance(previous_user, dict) or previous_user.get('role') != 'user'
                            or receipt.get('user_message_id') != message.get('parentId')
                            or previous_user.get('id', message.get('parentId')) != message.get('parentId')
                            or not isinstance(previous_user.get('content'), str)
                            or receipt.get('user_message_sha256') != hashlib.sha256(previous_user['content'].encode()).hexdigest()
                            or receipt.get('user_parent_id') != previous_user.get('parentId')
                            or receipt.get('state') not in ('running', 'failed', 'cancelled', 'verified_build')
                            or not isinstance(receipt['workspace_slug'], str)
                            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', receipt['workspace_slug'])):
                        raise ValueError('developer_receipt_invalid')
                    support = support_receipt(receipt.get('host_support'))
                    if 'host_support' in receipt and support is None:
                        raise ValueError('developer_receipt_invalid')
                    return {key: receipt[key] for key in ('workspace_slug', 'user_message_id', 'assistant_message_id')} | {'host_support': support}
        parent = message.get('parentId')
    return None


async def active_context(loop, body, headers):
    """Resolve only ancestors of the native current user turn, not other chats."""
    direct = body.get('user_message')
    chat_id = body.get('chat_id')
    if not isinstance(direct, dict) or not chat_id or not direct.get('parentId'):
        return body
    text = str(direct.get('content') or '')
    # A message the router sent to a project may correct an earlier one in any words ("I conti
    # tornano, ma…"); its saved branch decides whether it continues (0.2.15 native round).
    routed = route_of(body)
    if not project_continuation(text) and not (routed and routed.get('route') == 'develop'):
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


LIVE_ROWS = 60


def live_line(turn, now):
    """The turn's status line (reasoning.status_line), in the answer itself: what the floating box
    over the sidebar used to show (S4, 2026-10-28: the founder could not reduce or hide it)."""
    import reasoning
    return reasoning.status_line(reasoning.progress_of(turn, now))


def _attribute(value):
    return html.escape(value, quote=True)


def step_blocks(rows, dropped=0):
    """Rows as Open WebUI tool-call blocks: consecutive ones fold into one "N steps" line that opens
    on a row per step, and each row on its command and output tail (checked in Open WebUI 0.11.4;
    nested <details> are not: the first inner close ends the outer block)."""
    if dropped:
        rows = [{'name': f'{dropped} passaggi precedenti'}] + rows
    return '\n'.join(
        f'<details type="tool_calls" done="true" id="step-{index}" name="{_attribute(row["name"])}" '
        f'arguments="{_attribute(json.dumps(row.get("arguments") or {}, ensure_ascii=False))}" '
        f'result="{_attribute(json.dumps(row.get("output") or "", ensure_ascii=False))}">\n'
        '<summary>Tool Executed</summary>\n</details>'
        for index, row in enumerate(rows, start=1))


def with_steps(turn, text):
    """The final answer keeps the job's steps, folded, above the text."""
    live = turn.get('developer_live')
    blocks = live.answer_blocks() if live is not None else ''
    return blocks + '\n\n' + text if blocks else text


class LiveView:
    """What the person sees while a project job works (founder, 2026-10-20): the actor's
    reasoning streaming in a reasoning block (animated while it thinks), the actions it took,
    and the current phase with its clocks. Posted at most once a second, and only when it
    changed; failures never touch the job."""

    def __init__(self, loop, turn):
        self.loop, self.turn = loop, turn
        self.reasoning, self.rows, self.dropped = '', [], 0
        self.thinking, self.turn_started = False, time.monotonic()
        self.last_post, self.pending, self.closed, self.posted = 0.0, None, False, None

    def close(self):
        """The job ended: no live update may land after (and overwrite) the final message."""
        self.closed = True
        if self.pending is not None and not self.pending.done():
            self.pending.cancel()

    def sink(self, kind, text):
        if kind == 'turn':
            self.reasoning, self.thinking, self.turn_started = '', True, time.monotonic()
        elif kind == 'thinking':
            self.reasoning = (self.reasoning + text)[-12000:]
            self.thinking = True
        elif kind == 'text':
            self.thinking = False
        elif kind in ('step', 'call'):
            self.rows.append(text if kind == 'call' else {'name': str(text)})
            if len(self.rows) > LIVE_ROWS:
                self.dropped += len(self.rows) - LIVE_ROWS
                self.rows = self.rows[-LIVE_ROWS:]
            self.thinking = False
        self.schedule()

    def blocks(self):
        return step_blocks(self.rows, self.dropped)

    def schedule(self):
        if self.closed or self.turn.get('cancelled') or (self.pending is not None and not self.pending.done()):
            return
        delay = max(0.0, 1.0 - (time.monotonic() - self.last_post))
        self.pending = asyncio.get_running_loop().create_task(self.flush(delay))

    async def flush(self, delay):
        await asyncio.sleep(delay)
        if self.closed:
            return
        self.last_post = time.monotonic()
        content = self.render()
        if content != self.posted:
            try:
                await post_live(self.loop, self.turn, content)
                self.posted = content
            except (OSError, ValueError, TimeoutError):
                pass
        # The clock keeps moving between steps.
        self.pending = None
        if self.turn.get('started_at') is not None:
            self.schedule()

    def reasoning_block(self, finished=False):
        """The current model turn's whole reasoning (the 12,000 characters kept; S4, 2026-10-28: the
        live view showed only its last 3,500, so a long one lost its beginning)."""
        if not self.reasoning.strip():
            return ''
        safe = self.reasoning.replace('<', '‹').replace('>', '›')
        quoted = '\n'.join('> ' + line if line.strip() else '>' for line in safe.splitlines())
        if self.thinking and not finished:
            return '<details type="reasoning" done="false">\n<summary>Sta ragionando…</summary>\n' + quoted + '\n</details>'
        seconds = max(1, int(time.monotonic() - self.turn_started))
        return (f'<details type="reasoning" done="true" duration="{seconds}">\n'
                '<summary>Ragionamento</summary>\n' + quoted + '\n</details>')

    def note(self, name, text):
        """A folded row at the top of the steps (the brief, once the work is done)."""
        self.rows.insert(0, {'name': name, 'output': text})

    def answer_blocks(self):
        """What the final answer keeps above its text: the last reasoning and the steps, folded."""
        return '\n\n'.join(part for part in (self.reasoning_block(finished=True), self.blocks() if self.rows or self.dropped else '') if part)

    def render(self):
        parts = []
        reasoning = self.reasoning_block()
        if reasoning:
            parts.append(reasoning)
        if self.rows or self.dropped:
            parts.append(self.blocks())
        line = live_line(self.turn, time.monotonic())
        if line:
            parts.append('*' + line + '*')
        return '\n\n'.join(parts)


async def post_live(loop, turn, content):
    route = ('/api/v1/chats/' + urllib.parse.quote(turn['chat_id'], safe='') + '/messages/'
             + urllib.parse.quote(turn['message_id'], safe='') + '/event')
    await loop.exchange('POST', route, {**turn['auth'], 'content-type': 'application/json'},
        json.dumps({'type': 'chat:completion', 'data': {'content': content, 'done': False}}).encode(), timeout=3)


async def event(loop, turn, text):
    if turn.get('cancelled'):
        return
    turn['phase'] = 'strumento'
    turn['notice'] = text
    trace = turn.get('diagnostics')
    if trace:
        trace.emit('phase', phase='tool', operation='developer')
    live = turn.get('developer_live')
    await post_live(loop, turn, live.render() if live is not None else text)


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
            turn['developer_terminal_ack'] = bool(await loop.declare_message(
                turn['chat_id'], turn['message_id'], turn['auth'], with_steps(turn, text), files=[], file_event=True))
    except (OSError, ValueError, TimeoutError):
        turn['developer_terminal_ack'] = False
    return turn['developer_terminal_ack']


def delivery_headline(verification, concerns, acceptance=None):
    """First sentence of a delivery, written by the host (developer_checker.headline): "Progetto
    verificato" only when the independent checker observed the acceptance contract passing on the
    delivered source and no review concern is open (2026-10-28: "verificato" had meant only "no review
    concern"); otherwise "Consegnato con riserve" with the reason, asking for the reply in the same chat."""
    import developer_checker
    return developer_checker.headline(verification, concerns, acceptance)


_LANGUAGES = {'rust': 'Rust', 'python': 'Python', 'node': 'Node'}


def shell_path(path, home):
    """A folder as a person types it in the Terminal: ~ for the home folder, special characters
    escaped (~/Library/Application\\ Support/…). Shown only to the person, in their own chat."""
    text = str(path)
    if home and (text == home or text.startswith(home.rstrip('/') + '/')):
        text = '~' + text[len(home.rstrip('/')):]
    return re.sub(r'([^\w@%+=:,./~-])', r'\\\1', text)


def project_folder(workspace):
    """The delivered project's own folder (the workspace root: account folder, then project folder)
    as typed in the Terminal, or None when the workspace has no folder."""
    root = getattr(workspace, 'root', None)
    return shell_path(root, str(Path.home())) if root else None


ENTRY_COMMANDS = {'rust': './build/app', 'python': 'python3 main.py', 'node': 'node main.js'}


def delivery_text(contract, verification, concerns, desktop_name=None, example=None, project_dir=None, acceptance=None):
    """A delivery written for a person (S4, 2026-10-28): whether it was verified, what it is, and how
    to use it where it already is, in Earendel's project folder: the Terminal command, with the
    output of a run the job really made, never an invented one; the download is only a copy. No
    remark that does not apply to this kind of project, no internal terms, never "created" for a
    project that was only checked."""
    window = bool(contract.get('needs_launch')) and contract.get('runtime') == 'rust'
    kind = ('un’app con finestra' if window else
            {'backend': 'un servizio', 'frontend': 'un sito'}.get(contract.get('role'), 'un programma da riga di comando'))
    language = _LANGUAGES.get(contract.get('runtime'))
    text = delivery_headline(verification, concerns, acceptance) + f' È {kind}' + (f' in {language}.' if language else '.')
    if window:
        if desktop_name:
            return text + f' L’app è sulla Scrivania: {desktop_name}. Aprila con doppio clic; i sorgenti sono anche in Scarica.'
        if project_dir:
            return text + (' Non l’ho ancora vista aprirsi sul tuo Mac e non è sulla Scrivania: è nella cartella build del '
                           f'progetto, che apri dal Terminale con:\n\n```\nopen {project_dir}/build\n```\n\n'
                           'Se vuoi una copia, usa Scarica.')
        return text + (' Non l’ho ancora vista aprirsi sul tuo Mac e non è sulla Scrivania: scarica il progetto con '
                       'Scarica, l’app è nella cartella build, e aprila con doppio clic.')
    command = output = None
    if isinstance(example, dict) and example.get('command') and example.get('output'):
        command = re.sub(r'^build/app\b', './build/app', ' '.join(str(example['command']).split())).replace('`', "'")
        output = ' '.join(str(example['output']).split()).replace('`', "'")
    elif contract.get('runtime') in ENTRY_COMMANDS:
        # Without a recorded run the person still gets the command the brief fixes (rc1 row 36:
        # only `cd` was shown after a correction).
        command = ENTRY_COMMANDS[contract['runtime']]
    if not project_dir:
        return text + ' Scarica il progetto con Scarica: il programma e i sorgenti sono nella cartella.'
    lines = [f'cd {project_dir}'] + ([command] if command else [])
    text += ' Per usarlo, apri il Terminale e scrivi:\n\n```\n' + '\n'.join(lines) + '\n```'
    if output:
        text += f'\n\nDurante le prove `{command}` ha stampato `{output}`.'
    return text + '\n\nSe vuoi una copia, usa Scarica.'


def incomplete_text(text):
    return (text.replace('nessun artefatto pubblicato.', 'nessun eseguibile verificato.')
            + ' Allego un archivio incompleto contenente solo i sorgenti conservati e il rapporto host. '
              'I byte del file sono verificati; questo non certifica build, test o comportamento. '
              'Usa Scarica per salvarlo e continuare il lavoro.')


async def publish_incomplete_sources(loop, turn, workspace, record, identity, reason, text):
    """Bounded file finalization after a failed job; never another model budget.

    Cancellation remains active until ordinary owned-upload cleanup. A retained
    source snapshot is an export, not a successful build or behavioral result.
    """
    exporter = getattr(workspace, 'export_source_zip', None)
    if not callable(exporter):
        return False
    finalization_deadline = time.monotonic() + SOURCE_FINALIZATION_SECONDS
    def remaining():
        if time.monotonic() >= finalization_deadline:
            raise TimeoutError('source_finalization_timeout')
    try:
        async with asyncio.timeout(SOURCE_FINALIZATION_SECONDS):
            if turn.get('cancelled'):
                raise asyncio.CancelledError()
            snapshot = await asyncio.to_thread(exporter, reason)
            remaining()
            if (not isinstance(snapshot, dict) or not isinstance(snapshot.get('payload'), bytes)
                    or not snapshot['payload'] or not isinstance(snapshot.get('sources'), list)
                    or not snapshot['sources']
                    or hashlib.sha256(snapshot['payload']).hexdigest() != snapshot.get('sha256')):
                raise ValueError('invalid_source_export')
            sources = []
            for row in snapshot['sources']:
                if (not isinstance(row, dict) or not isinstance(row.get('path'), str)
                        or type(row.get('bytes')) is not int or row['bytes'] < 0
                        or not isinstance(row.get('sha256'), str)
                        or not re.fullmatch(r'[0-9a-f]{64}', row['sha256'])):
                    raise ValueError('invalid_source_export')
                sources.append({key: row[key] for key in ('path', 'bytes', 'sha256')})
            if turn.get('cancelled'):
                raise asyncio.CancelledError()
            card = await upload(loop, turn, {**snapshot, 'name': 'sorgenti-incompleti.zip'})
            remaining()
            if turn.get('cancelled'):
                raise asyncio.CancelledError()
            partial = {'kind': 'source_snapshot', 'incomplete': True, 'file': card,
                       'sha256': snapshot['sha256'], 'sources': sources}
            acknowledged = await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'],
                with_steps(turn, incomplete_text(text)), files=[card], guard=turn, file_event=True)
            remaining()
            if turn.get('cancelled'):
                raise asyncio.CancelledError()
            if not acknowledged:
                raise ValueError('source_publication_failed')
            private_write(record, job_receipt(turn, identity, 'failed', reason=reason, partial_export=partial))
            remaining()
            turn['developer_terminal_ack'] = True
            turn['developer_published'] = True  # Owned file lifecycle only; state stays failed.
            turn['developer_partial_export'] = partial
            return True
    except (OSError, ValueError, TimeoutError):
        record_failure(record, job_receipt(turn, identity, 'failed', reason=reason))
        return False


def _activity_identity(turn):
    auth = turn.get('auth')
    if (not turn.get('chat_id') or not turn.get('message_id') or not isinstance(auth, dict) or not auth
            or not all(isinstance(k, str) and isinstance(v, str) and v for k, v in auth.items())
            or not isinstance(turn.get('window_id'), str)
            or not re.fullmatch(r'[0-9a-fA-F-]{36}', turn['window_id'])):
        return None
    return (turn['chat_id'], turn['message_id'], tuple(sorted(auth.items())), turn['window_id'])


async def release_activity(loop, turn):
    """Close only this authenticated host turn's WebUI activity after cleanup."""
    def owns():
        return (turn.get('developer_activity_binding') is not None
                and _activity_identity(turn) == turn['developer_activity_binding']
                and getattr(loop, 'ACTIVE', {}).get(turn['message_id']) is turn
                and turn.get('task') is asyncio.current_task())
    def other_busy():
        return any(other is not turn and other.get('chat_id') == turn['chat_id']
                   and loop.turn_busy(other) for other in loop.ACTIVE.values())
    try:
        async with asyncio.timeout(3):
            if not owns():
                raise ValueError('activity_owner_mismatch')
            if other_busy():
                turn['developer_activity_state'] = 'deferred'
                return True
            # This is the existing authenticated per-chat task API, not global
            # task discovery. Synthetic host IDs are never upstream task IDs.
            status, _, raw = await loop.exchange('GET', '/api/tasks/chat/' + urllib.parse.quote(
                turn['chat_id'], safe=''), turn['auth'], None, timeout=3)
            tasks = json.loads(raw) if status == 200 else None
            if (not isinstance(tasks, dict) or not isinstance(tasks.get('task_ids'), list)
                    or not all(isinstance(value, str) and value for value in tasks['task_ids'])):
                raise ValueError('activity_task_query_failed')
            if not owns():
                raise ValueError('activity_owner_mismatch')
            if tasks['task_ids'] or other_busy():
                turn['developer_activity_state'] = 'deferred'
                return True
            status, _, raw = await loop.exchange('POST', '/api/v1/chats/' + urllib.parse.quote(
                turn['chat_id'], safe='') + '/messages/' + urllib.parse.quote(turn['message_id'], safe='') + '/event',
                {**turn['auth'], 'content-type': 'application/json'},
                json.dumps({'type': 'chat:active', 'data': {'active': False}}).encode(), timeout=3)
            if status != 200 or raw.strip() != b'true':
                raise ValueError('activity_event_unacknowledged')
            if not owns():
                raise ValueError('activity_owner_mismatch')
            turn['developer_activity_state'] = 'released'
            return True
    except (OSError, ValueError, TimeoutError):
        turn['developer_activity_state'] = 'failed'
        turn['developer_activity_error'] = 'developer_ui_release_failed'
        return False


async def finish_lifecycle(loop, turn, clean=True):
    # Keep the owner cancellable until its cleanup starts, then protect this
    # bounded acknowledgement from a second Stop cancelling it mid-publication.
    turn['developer_cleanup'] = True
    turn['stop_ok'] = False
    try:
        if turn.get('rea_cleanup_blocked') and not clean:
            released = False
        elif turn.get('developer_activity_required') or turn.get('cancelled'):
            released = await release_activity(loop, turn)
        else:
            # Rejected admission and ordinary-chat fallback never advertised a
            # host task. Releasing their local claim must not clear WebUI work.
            turn['developer_activity_state'] = 'not_started'
            released = True
        turn['stop_ok'] = bool(clean and released and turn.get('developer_terminal_ack', True))
    finally:
        turn['developer_lifecycle_finished'] = True
        if not turn['stop_ok']:
            turn['developer_activity_error'] = 'developer_ui_release_failed'
            turn['notice'] = 'Il progetto è conservato, ma la chiusura del lavoro nell’interfaccia non è confermata.'
            trace = turn.get('diagnostics')
            if trace:
                trace.emit('stop', stop_acknowledged=False)
        turn['stopped_event'].set()
        loop.remember(turn)


def finish_owned(loop, turn, record, identity, chat_id, message_id, done):
    """A cancelled coroutine may never enter run_owned's try/finally."""
    def settled():
        loop.trace_finish(turn)
        if loop.ACTIVE.get(message_id) is turn and not turn.get('rea_cleanup_blocked'):
            loop.ACTIVE.pop(message_id, None)
    if done.cancelled() and not turn.get('developer_started'):
        record_failure(record, job_receipt(turn, identity, 'cancelled'))
        turn.update(outcome='annullata', phase='annullata', notice=loop.CANCELLED, settled=True,
                    developer_cleanup=True, stop_ok=False)
        async def cleanup():
            try:
                await terminal_message(loop, turn, loop.CANCELLED)
            finally:
                try:
                    await finish_lifecycle(loop, turn)
                finally:
                    settled()
        turn['task'] = asyncio.create_task(cleanup())
        return
    settled()
    if not done.cancelled():
        done.exception()


def review_model():
    """Heavy reviews the tool loop when installed; otherwise the job's own model.

    Measured in docs/research/ear-104-developer-actor-2026-10/developer-review-v2.md:
    Medium reviewing its own work takes 6-22 minutes per review, Heavy 5-13 with
    16/17 correct verdicts.
    """
    try:
        return heavy_model.MODEL if heavy_model.MODEL in heavy_model.inventory() else None
    except Exception:
        return None


def developer_job_class(contract):
    """The tool loop with reviewer v2 (default, M1.3) unless the app selects the previous engine.

    The tool loop inherits every host check, packaging and receipt of DeveloperJob
    and replaces the actor and the static review (v2). Migrations and read-only
    verification keep the current engine: the tool loop does not support them.
    """
    if (developer_settings.engine() != 'tools' or contract.get('needs_migration') is True
            or contract.get('source_readonly') is True):
        return DeveloperJob
    from developer_tools import ToolLoopJob
    from developer_review_v2 import with_review_v2
    job_class = with_review_v2(ToolLoopJob, model=review_model())
    job_class.brief_first = True   # spec first (M1.8)
    job_class.acceptance_first = True   # run the program before the review (2026-10-19)
    job_class.contract_first = True   # acceptance contract and independent checker (0.3.1)
    return job_class

async def add_attachments(loop, turn, body, job):
    """The files attached to the message that starts the project reach the job (M1.13).

    M1.11: data programs broke on the first line of the person's real export because the job
    never saw it; attachments reached only the chat's run_command sandbox. Same discovery and
    fetch as chat_commands; the job copies them into build/in/ with its own limits."""
    import chat_commands
    files = chat_commands.attachments(body)
    if not files or not hasattr(job, 'add_inputs'):
        return
    await event(loop, turn, 'Copio nel progetto i file allegati.')
    inputs = []
    for item in files[:getattr(job, 'MAX_INPUT_FILES', 4)]:
        try:
            data = await chat_commands.fetch_input(loop, turn, item)
        except (OSError, ValueError, asyncio.TimeoutError):
            data = None
        inputs.append((item['sandbox_name'], data))
    await asyncio.to_thread(job.add_inputs, inputs)


async def run_owned(loop, body, turn, workspace, record, identity):
    turn['developer_started'] = True
    if 'deadline' not in turn:
        # Room for a slow model's stretched job deadline (developer_tools.DEADLINE_STRETCH); the job keeps its own.
        from developer_tools import DEADLINE_STRETCH
        turn['deadline'] = turn.get('started_at', time.monotonic()) + min(turn['developer_contract'].get('limit_s', DEVELOPER_LIMIT_S), DEVELOPER_LIMIT_S) * DEADLINE_STRETCH
    job = None
    async def notify(text):
        support = support_receipt(getattr(job, 'support', None))
        if support:
            turn['developer_host_support'] = support
            private_write(record, job_receipt(turn, identity, 'running'))
        await event(loop, turn, text)
    try:
        job_class = turn.get('developer_job_class') or DeveloperJob
        job = job_class(workspace, turn['developer_contract'], body['model'],
                           notify=notify,
                           prepared_support=turn.get('developer_host_support'),
                           **({'migration_binding': turn['developer_selected_data']}
                              if turn.get('developer_selected_data') is not None else {}))
        if hasattr(job, 'deadline'):
            job.deadline = min(job.deadline, turn['deadline'])
        if hasattr(job, 'live_sink'):
            turn['developer_live'] = LiveView(loop, turn)
            job.live_sink = turn['developer_live'].sink
        turn['developer_job'] = job
        def observe_progress(value):
            trace = turn.get('diagnostics')
            safe = clean_job_progress(value)
            if trace and safe:
                phase = safe.pop('phase')
                trace.emit('step', job_phase=phase, **safe)
        job.progress_observer = observe_progress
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
        await add_attachments(loop, turn, body, job)
        publication_remaining(turn)
        try:
            result = await job.run()
        finally:
            if turn.get('developer_live') is not None:
                turn['developer_live'].close()
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        history = result.pop('history', [])
        private_write(record.with_name(record.stem + '-evidence.json'), {'identity': identity, 'history': history})
        learn_after_job(job, result, history, turn, body, record.stem, loop)
        if result.get('reason') == 'needs_clarification' and result.get('brief'):
            # Spec first (M1.8): an open question changes the result, so ask before any code.
            # The receipt keeps the original request: the answer continues from it.
            import developer_brief
            contract = turn['developer_contract']
            text = developer_brief.questions_text(result['brief'])
            private_write(record, job_receipt(turn, identity, 'needs_clarification', request=contract['request'],
                runtime=contract['runtime'], graphical=bool(contract.get('needs_launch')),
                desktop=bool(contract.get('export_desktop')), brief=result['brief']))
            async with asyncio.timeout(publication_remaining(turn)):
                ok = await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'],
                                               with_steps(turn, text), files=[], guard=turn, file_event=True)
            turn['developer_terminal_ack'] = bool(ok)
            turn.update(outcome='risposta', phase='risposta', notice='', settled=True)
            return
        if not result.get('ok'):
            reason = result.get('reason', 'developer_failed')
            turn['developer_failure_reason'] = reason
            private_write(record, job_receipt(turn, identity, 'failed', reason=reason))
            text = {
                'local_model_timeout': 'La generazione locale non è terminata entro il tempo disponibile. Il progetto e gli eventuali sorgenti sono conservati; nessun eseguibile verificato.',
                'developer_deadline': 'Il lavoro sul progetto ha raggiunto il limite di tempo totale. Il progetto e gli eventuali sorgenti sono conservati; nessun eseguibile verificato.',
                'project_context_too_large': 'Il contesto del progetto è troppo grande per continuare questa richiesta. Il progetto e gli eventuali sorgenti sono conservati; nessun eseguibile verificato.',
            }.get(reason, 'Il progetto non ha superato build e test. I sorgenti e gli errori sono conservati; nessun eseguibile verificato.')
            if reason in ('local_model_timeout', 'developer_deadline', 'project_context_too_large'):
                # A prior reviewer concern must not hide the actual terminal
                # runtime failure that stopped the next correction step.
                if result.get('review_status') in ('pending', 'incomplete'):
                    text += ' La review statica del comportamento non è stata completata.'
            elif (reason == 'correction_limit' and not any(row.get('phase') == 'check' for row in history)
                    and any(row.get('phase') == 'source' and row.get('reason') == 'source_creation_required'
                            for row in history)):
                text = ('Non è stato creato un sorgente applicativo utilizzabile. Build e test non sono stati avviati. '
                        'Il progetto e i dettagli dei tentativi sono conservati; nessun artefatto pubblicato.')
            elif reason == 'review_no_progress':
                text = ('La review statica del modello ha segnalato un possibile difetto; '
                        'il tentativo di correzione non ha aggiunto modifiche o nuove verifiche. '
                        'I sorgenti e i risultati reali di build e test sono conservati; nessun artefatto pubblicato.')
            elif result.get('review_status') in ('pending', 'incomplete') or reason.startswith('review_'):
                text = ('La review statica del comportamento non è stata completata o non corrisponde più ai sorgenti. '
                        'I sorgenti e i risultati reali di build e test sono conservati; nessun artefatto pubblicato.')
            elif result.get('review_status') == 'concern':
                text = ('La review statica del modello ha segnalato un possibile difetto non risolto. '
                        'I sorgenti e i risultati reali di build e test sono conservati; nessun artefatto pubblicato.')
            elif (reason == 'correction_limit' and any(row.get('phase') == 'check' for row in history)
                    and all(row.get('ok') for row in history if row.get('phase') == 'check')):
                text = ('Il progetto ha raggiunto il limite dei tentativi di correzione senza completare la verifica finale. '
                        'I sorgenti e i risultati reali di build e test sono conservati; nessun eseguibile verificato.')
            published = await publish_incomplete_sources(loop, turn, workspace, record, identity, reason, text)
            if published:
                text = incomplete_text(text)
            else:
                await terminal_message(loop, turn, text)
            turn.update(outcome='fallita', phase='fallita', notice=text, settled=True)
            return
        async with asyncio.timeout(publication_remaining(turn)):
            await event(loop, turn, 'Salvo e verifico il progetto.')
            publication_remaining(turn)
            card = await upload(loop, turn, result)
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        if turn.get('developer_selected_data') is not None:
            publication_remaining(turn)
            # Promotion happens only after actual checks, current static review
            # and authenticated upload/retrieval of the exact source archive.
            turn['developer_migration_result'] = job.commit_migration()
            private_write(record, job_receipt(turn, identity, 'running'))
        built = any(row.get('phase') == 'check' and row.get('ok') is True
                    and row.get('profile') in ('rust_build', 'cargo_build') for row in history)
        verification = 'build e test superati' if built else 'controlli sui sorgenti e test superati'
        desktop = desktop_copy(turn, workspace)
        import developer_tools
        text = delivery_text(turn['developer_contract'], verification, result.get('review_concerns'),
                             desktop.name if desktop else None, developer_tools.example_from(history),
                             project_folder(workspace), result.get('acceptance')) + migration_notice(turn)
        if getattr(job, 'brief', None) and turn.get('developer_live') is not None:
            # The brief was shown in the future tense while the job started; once done it is a
            # folded step, not a promise above the result (S4, 2026-10-28).
            import developer_brief
            turn['developer_live'].note('Cosa avevo previsto', developer_brief.understood(job.brief))
        async with asyncio.timeout(publication_remaining(turn)):
            ok = await loop.declare_message(turn['chat_id'], turn['message_id'], turn['auth'],
                                           with_steps(turn, text), files=[card], guard=turn, file_event=True)
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        publication_remaining(turn)
        if not ok:
            raise ValueError('artifact_publication_failed')
        turn['developer_terminal_ack'] = True
        turn['developer_published'] = True
        private_write(record, job_receipt(turn, identity, 'verified_build', file=card,
                              sha256=result['sha256'], launch_observed=False, desktop_saved=desktop is not None,
                              **acceptance_receipt(result)))
        publication_remaining(turn)
        turn.update(outcome='risposta', phase='risposta', notice='', settled=True)
        trace = turn.get('diagnostics')
        if trace:
            trace.emit('artifact', tool='project_runner', tool_outcome='verified')
    except asyncio.CancelledError:
        if job:
            job.cancel.set()
        record_failure(record, job_receipt(turn, identity, 'cancelled'))
        text = loop.CANCELLED + migration_notice(turn)
        await terminal_message(loop, turn, text)
        turn.update(outcome='annullata', phase='annullata', notice=text, settled=True)
        raise
    except Exception as error:  # noqa: BLE001 - a turn must never stay "in corso" forever
        turn['developer_published'] = False
        if not isinstance(error, (OSError, ValueError, TimeoutError)):
            turn['developer_failure_reason'] = 'internal_error:' + type(error).__name__
        record_failure(record, job_receipt(turn, identity, 'failed',
                                         reason=turn.get('developer_failure_reason', 'job_or_publication_failed')))
        text = ('Il progetto non è stato completato o salvato correttamente. Non dichiaro un eseguibile disponibile.'
                + migration_notice(turn))
        await terminal_message(loop, turn, text)
        turn.update(outcome='fallita', phase='fallita', notice=text, settled=True)
    finally:
        turn['developer_cleanup'] = True
        if job:
            job.cancel.set()
        clean = True
        if job and hasattr(job, 'close_migration'):
            try:
                job.close_migration()
            except (OSError, ValueError):
                clean = False
        identity = turn.get('developer_upload_id')
        if identity and not turn.get('developer_published'):
            try:
                status, _, _ = await loop.exchange('DELETE', '/api/v1/files/' + urllib.parse.quote(identity, safe=''),
                                                 turn['auth'], None, timeout=3)
                clean = clean and status in (200, 204, 404)
            except (OSError, ValueError, TimeoutError):
                clean = False
        await finish_lifecycle(loop, turn, clean)


async def dispatch(loop, writer, body, headers, trace):
    initial = project_request(body)
    direct = body.get('user_message')
    followup = (isinstance(direct, dict) and body.get('chat_id') and direct.get('parentId')
                and project_continuation(str(direct.get('content') or '')))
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
        turn['developer_activity_binding'] = _activity_identity(turn)
    try:
        body = await active_context(loop, body, headers)
        if turn.get('cancelled'):
            raise asyncio.CancelledError()
        if project_request(body) is None:
            return False
        async with ADMISSION:
            if turn.get('cancelled'):
                raise asyncio.CancelledError()
            return await _dispatch(loop, writer, body, headers, trace, claimed=None if borrowed else turn)
    finally:
        if not borrowed and turn.get('task') is asyncio.current_task() and not turn.get('developer_lifecycle_finished'):
            if turn.get('cancelled'):
                turn.update(outcome='annullata', phase='annullata', notice=loop.CANCELLED, settled=True)
                loop.remember(turn)
                await terminal_message(loop, turn, loop.CANCELLED)
            await finish_lifecycle(loop, turn)
            if loop.ACTIVE.get(message_id) is turn:
                loop.ACTIVE.pop(message_id, None)


async def _dispatch(loop, writer, body, headers, trace, claimed=None):
    """Return False for ordinary chat; fail closed before developer host effects."""
    contract = project_request(body)
    if contract is None:
        return False
    if contract.get('skill_error'):
        detail = (contract.get('help') or 'Seleziona il progetto in Progetti locali e indica la caratteristica dopo i due punti.'
                  if is_rea(contract) else DEVELOPER_INPUT_HELP)
        writer.write(loop.reply(400, json.dumps({'reason': contract['skill_error'], 'detail': detail})))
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
    turn['developer_activity_binding'] = _activity_identity(turn)
    try:
        return await _admit(loop, writer, body, headers, trace, contract, auth, window, message_id, direct, turn)
    finally:
        if turn.get('task') is asyncio.current_task() and not turn.get('developer_lifecycle_finished'):
            if turn.get('cancelled'):
                turn.update(outcome='annullata', phase='annullata', notice=loop.CANCELLED, settled=True)
                loop.remember(turn)
                await terminal_message(loop, turn, loop.CANCELLED)
            await finish_lifecycle(loop, turn)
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
    if is_rea(contract):
        # A failed ownership cleanup survives backend restart. Never admit a new
        # analysis merely because its former coroutine/CLI disappeared.
        for stale in records.glob('*.json'):
            if stale.is_symlink():
                raise ValueError('unsafe_job_record')
            if stale.stat().st_size > 1024 * 1024:
                continue
            value = json.loads(stale.read_bytes())
            if value.get('capability') == 'rea.static.feature' and value.get('cleanup_unconfirmed') is True:
                writer.write(loop.reply(409, json.dumps({'reason': 'cleanup_unconfirmed', 'detail':
                    'La chiusura di una precedente analisi non è confermata. Usa Stop se il lavoro è ancora visibile; dopo un riavvio serve una verifica delle risorse registrate prima di riprendere.'})))
                await writer.drain()
                return True
    record = records / (hashlib.sha256(message_id.encode()).hexdigest() + '.json')
    if record.is_symlink():
        raise ValueError('unsafe_job_record')
    identity = {'request_sha256': contract['request_sha256'], 'model': body['model'], 'window': window}
    if record.exists():
        previous = json.loads(record.read_bytes())
        changed_user = (previous.get('user_message_id') and isinstance(direct, dict) and
            (direct.get('role') != 'user' or direct.get('id') != previous['user_message_id']
             or not isinstance(direct.get('content'), str)
             or hashlib.sha256(direct['content'].encode()).hexdigest() != previous.get('user_message_sha256')
             or direct.get('parentId') != previous.get('user_parent_id')
             or previous.get('assistant_message_id') != message_id))
        if changed_user or previous.get('identity') != identity or (body.get('chat_id') and body['chat_id'] != previous.get('chat_id')):
            code, text = 409, 'La richiesta precedente ha dati diversi. Invia un nuovo turno esplicito.'
        elif previous.get('state') in ('verified_build', 'verified_analysis'):
            card = previous['file']
            replay_deadline = time.monotonic() + SOURCE_FINALIZATION_SECONDS
            try:
                async with asyncio.timeout(SOURCE_FINALIZATION_SECONDS):
                    status, _, actual = await loop.exchange('GET', '/api/v1/files/' + urllib.parse.quote(card['id'], safe='') + '/content', auth, None)
                    if time.monotonic() >= replay_deadline:
                        raise TimeoutError('source_finalization_timeout')
                    if turn.get('cancelled'):
                        raise asyncio.CancelledError()
                    if status == 200 and hashlib.sha256(actual).hexdigest() == previous['sha256']:
                        text = ('Analisi statica già verificata. Usa Scarica per salvare il rapporto.'
                                if previous.get('state') == 'verified_analysis' else
                                'Progetto già verificato. Usa Scarica per salvarlo.')
                        if previous.get('sqlite_migration'):
                            text += (' Questa richiesta ha già eseguito la migrazione della copia SQLite; '
                                     'non la rieseguo. Verifica la versione attuale con Stato dati in Progetti locali.')
                        published = await loop.declare_message(previous['chat_id'], message_id, auth,
                            text, files=[card], guard=turn, file_event=True)
                        if time.monotonic() >= replay_deadline:
                            raise TimeoutError('source_finalization_timeout')
                        if turn.get('cancelled'):
                            raise asyncio.CancelledError()
                        turn['developer_activity_required'] = True
                        turn['developer_terminal_ack'] = bool(published)
                        writer.write(loop.reply(200 if published else 409, json.dumps({'status': bool(published), 'chat_id': previous['chat_id'], 'task_ids': []})))
                        await writer.drain()
                        return True
            except (OSError, ValueError, TimeoutError):
                pass
            code, text = 409, 'L’artefatto precedente non è più verificabile. Il progetto resta conservato.'
        elif previous.get('state') == 'failed' and isinstance(previous.get('partial_export'), dict):
            partial = previous['partial_export']
            card = partial.get('file')
            if (partial.get('kind') != 'source_snapshot' or partial.get('incomplete') is not True
                    or not isinstance(card, dict) or card.get('type') != 'file'
                    or not isinstance(card.get('id'), str) or not card['id']
                    or card.get('name') != 'sorgenti-incompleti.zip'
                    or card.get('content_type') != 'application/zip'
                    or type(card.get('size')) is not int or card['size'] <= 0
                    or not isinstance(partial.get('sha256'), str)
                    or not re.fullmatch(r'[0-9a-f]{64}', partial['sha256'])):
                code, text = 409, 'L’archivio incompleto precedente non è verificabile. Il progetto resta conservato.'
            else:
                finalization_deadline = time.monotonic() + SOURCE_FINALIZATION_SECONDS
                try:
                    async with asyncio.timeout(SOURCE_FINALIZATION_SECONDS):
                        status, _, actual = await loop.exchange('GET', '/api/v1/files/' + urllib.parse.quote(
                            card['id'], safe='') + '/content', auth, None)
                        if time.monotonic() >= finalization_deadline:
                            raise TimeoutError('source_finalization_timeout')
                        if (status == 200 and len(actual) == card['size']
                                and hashlib.sha256(actual).hexdigest() == partial['sha256']):
                            if turn.get('cancelled'):
                                raise asyncio.CancelledError()
                            text = incomplete_text('Il lavoro precedente resta incompleto; il fallimento è conservato.')
                            published = await loop.declare_message(previous['chat_id'], message_id, auth, text,
                                files=[card], guard=turn, file_event=True)
                            if time.monotonic() >= finalization_deadline:
                                raise TimeoutError('source_finalization_timeout')
                            if turn.get('cancelled'):
                                raise asyncio.CancelledError()
                            turn.update(outcome='fallita', phase='fallita', notice=text, settled=True,
                                        developer_activity_required=True, developer_terminal_ack=bool(published))
                            writer.write(loop.reply(200 if published else 409, json.dumps({
                                'status': bool(published), 'chat_id': previous['chat_id'], 'task_ids': [],
                                'outcome': 'fallita', 'incomplete': True})))
                            await writer.drain()
                            return True
                except (OSError, ValueError, TimeoutError):
                    pass
                code, text = 409, 'L’archivio incompleto precedente non è più verificabile. Il progetto resta conservato.'
        else:
            code, text = 409, 'Il precedente lavoro è interrotto o fallito. Invia un nuovo turno per riprenderlo.'
        writer.write(loop.reply(code, json.dumps({'detail': text})))
        await writer.drain()
        return True
    chat_id = body.get('chat_id') or ''
    user = direct if isinstance(direct, dict) else {'id': str(uuid.uuid4()), 'role': 'user',
        'content': contract['request'], 'parentId': None, 'timestamp': int(time.time())}
    if (not isinstance(user.get('id'), str) or not user['id'] or user.get('role') != 'user'
            or not isinstance(user.get('content'), str)):
        raise ValueError('developer_user_invalid')
    if not chat_id:
        chat = {'title': 'Progetto locale', 'models': [body['model']], 'messages': [],
                'history': {'currentId': user['id'], 'messages': {user['id']: user}}, 'tags': []}
        status, _, raw = await loop.exchange('POST', '/api/v1/chats/new',
            {**auth, 'content-type': 'application/json'}, json.dumps({'chat': chat}).encode())
        chat_id = json.loads(raw).get('id') if status == 200 else None
        if not chat_id:
            raise ValueError('project_chat_unavailable')
        turn['chat_id'] = chat_id
    status, _, raw = await loop.exchange('GET', '/api/v1/chats/' + urllib.parse.quote(chat_id, safe=''), auth, None)
    if status != 200:
        raise ValueError('project_chat_unavailable')
    saved = json.loads(raw)['chat']
    history = saved.setdefault('history', {}).setdefault('messages', {})
    existing_user = history.get(user['id'])
    if existing_user is not None and (not isinstance(existing_user, dict)
            or any(existing_user.get(key) != user.get(key) for key in ('role', 'content', 'parentId'))):
        raise ValueError('developer_turn_mismatch')
    existing_reply = history.get(message_id)
    if existing_reply is not None and (not isinstance(existing_reply, dict)
            or existing_reply.get('role') != 'assistant' or existing_reply.get('parentId') != user['id']):
        raise ValueError('developer_turn_mismatch')
    if user.get('parentId') is not None and (not isinstance(user['parentId'], str)
            or user['parentId'] not in history or user['parentId'] == user['id']):
        raise ValueError('developer_parent_unavailable')
    # An explicit current name selects an owned project. Otherwise only a host
    # receipt on this saved branch can select a previous workspace.
    current = project_request({'user_message': user['content']}) or {}
    previous = (ancestor_project(records, chat_id, history, user)
                if not is_rea(contract) and (project_continuation(user['content']) or current.get('project_slug')
                                             or contract.get('continues')) else None)
    slug = (current.get('project_slug') or (previous or {}).get('workspace_slug')
            or contract.get('project_slug') or 'progetto-' + hashlib.sha256(message_id.encode()).hexdigest()[:12])
    turn['chat_id'] = chat_id
    turn['developer_receipt'] = {'workspace_slug': slug, 'user_message_id': user['id'],
                                 'assistant_message_id': message_id,
                                 'user_message_sha256': hashlib.sha256(user['content'].encode()).hexdigest(),
                                 'user_parent_id': user.get('parentId')}
    turn['developer_host_support'] = (previous or {}).get('host_support') if previous and previous['workspace_slug'] == slug else None
    # A live preview cannot race the next admitted source write/check. The host
    # stops only previews of this authenticated account's controlled copy.
    import developer_sessions
    from developer_workspace import Workspace
    workspace = None
    if not is_rea(contract):
        await asyncio.to_thread(developer_sessions.sessions().stop_project, owner / slug)
        workspace = Workspace(owner / slug)
    if contract.get('needs_migration') is True:
        try:
            selected_data = developer_sessions.sessions().migration_binding(user_id, slug)
            if selected_data is None:
                raise ValueError('copied_data_selection_required')
        except (OSError, ValueError):
            writer.write(loop.reply(400, json.dumps({'detail':
                'Seleziona una copia SQLite chiusa in Progetti locali → Copia database prima di chiedere la migrazione.'})))
            await writer.drain()
            return True
        turn['developer_selected_data'] = selected_data
    if is_rea(contract):
        # An analysis can only bind an imported, owner-authenticated project.
        # _project checks the receipt. It never creates a target from a model slug.
        try:
            controller = developer_sessions.sessions()
            workspace, imported = await asyncio.to_thread(controller._project, user_id, slug)
            turn['rea_import_receipt'] = imported['import_receipt']
        except (OSError, ValueError):
            writer.write(loop.reply(403, json.dumps({'reason': 'project_owner_mismatch', 'detail':
                'Progetto importato non disponibile per questa finestra. Selezionalo in Progetti locali.'})))
            await writer.drain()
            return True
    else:
        # Tool identity is checked before constructing the complete source context.
        job_class = await asyncio.to_thread(developer_job_class, contract)
        turn['developer_job_class'] = job_class
        try:
            job = job_class(workspace, contract, body['model'],
                               prepared_support=turn['developer_host_support'],
                               **({'migration_binding': turn['developer_selected_data']}
                                  if turn.get('developer_selected_data') is not None else {}))
            if hasattr(job, 'preferences_path'):
                # The person's language and formats, per account next to their projects (M1.16).
                from developer_memory import PREFERENCES_FILE
                job.preferences_path = owner / PREFERENCES_FILE
            if job_class is DeveloperJob:
                # The tool loop reads files on demand and elides its own context,
                # so only the current engine needs the complete context up front.
                job.context()
        except ValueError as error:
            reason = str(error)
            detail = {
                'source_verification_sources_required':
                    'Per verificare senza modifiche seleziona un progetto con sorgenti esistenti. Nessun sorgente viene creato o riscritto.',
                'source_verification_sql_required':
                    'La richiesta conserva tutti i sorgenti, ma migration.sql manca o è vuoto. Seleziona un progetto con la migrazione esistente oppure chiedi esplicitamente di crearla in un nuovo turno.',
                'project_context_too_large':
                    'Il contesto del progetto è troppo grande per questa richiesta. I sorgenti restano invariati; seleziona una copia con i file necessari e riprova.',
            }.get(reason)
            if detail is None:
                raise
            writer.write(loop.reply(400, json.dumps({'reason': reason, 'detail': detail})))
            await writer.drain()
            return True
        identified_support = support_receipt(getattr(job, 'support', None))
        if identified_support is not None:
            # Bind the admitted tool bytes into the initial receipt and worker.
            # A later SDK change must fail the existing receipt check, not be
            # reclassified as ordinary application source by a second constructor.
            turn['developer_host_support'] = identified_support
    children = [child for child in (existing_user or {}).get('childrenIds') or [] if isinstance(child, str)]
    user = {**(existing_user or {}), **user, 'childrenIds': list(dict.fromkeys(children + [message_id]))}
    history[user['id']] = user
    history[message_id] = {'id': message_id, 'parentId': user['id'], 'childrenIds': [],
        'role': 'assistant', 'model': body['model'], 'content': 'Preparo il progetto locale.', 'done': False}
    saved['history']['currentId'] = message_id
    status, _, _ = await loop.exchange('POST', '/api/v1/chats/' + urllib.parse.quote(chat_id, safe=''),
        {**auth, 'content-type': 'application/json'}, json.dumps({'chat': saved}).encode())
    if status != 200:
        raise ValueError('project_chat_unavailable')
    turn['chat_id'] = chat_id
    turn['developer_activity_binding'] = _activity_identity(turn)
    trace.skill = {'skill_id': contract['skill_id'], 'skill_version': contract['skill_version']}
    task_id = 'earendel-project-' + uuid.uuid4().hex
    response = {'status': True, 'chat_id': chat_id, 'task_ids': [task_id]}
    turn['developer_response'] = response
    turn['developer_activity_required'] = True
    turn['provider_tasks'] = {task_id}
    private_write(record, job_receipt(turn, identity, 'running'))
    if is_rea(contract):
        from rea_job import AGGREGATE_EXPLANATION_MODE, run_owned as run_analysis
        runner = run_analysis
        runner_kwargs = {'presence_penalty': 0}
        if body['model'] == loop.verification.CHAT_MODELS[0]:
            runner_kwargs.update(thinking=False, explanation_mode=AGGREGATE_EXPLANATION_MODE)
    else:
        runner = run_owned
        runner_kwargs = {}
    task = asyncio.create_task(runner(loop, body, turn, workspace, record, identity, **runner_kwargs))
    turn['task'] = task
    def finished(done):
        finish_owned(loop, turn, record, identity, chat_id, message_id, done)
    task.add_done_callback(finished)
    writer.write(loop.reply(200, json.dumps(response)))
    await writer.drain()
    return True
