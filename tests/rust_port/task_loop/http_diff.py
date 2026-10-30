"""Black-box HTTP differential: the Python task module against the `earendel-host` binary.

    python3 tests/rust_port/task_loop/http_diff.py --rust <earendel-host> [--python <3.12.14>] [--only NAME] [--slow]

Each side runs on a free port in front of its own scripted fake Open WebUI and fake Ollama
(`fakes.py`), with its own scratch HOME, projects and diagnostics folders. Every scenario sends
the same bytes to both and compares, after normalising ports, ids and elapsed times:
- the module's answer: status line, headers, body bytes;
- every request that reached the fakes (head and body), in order;
- in the developer-job-delivered scenarios also the uploaded archive, the job receipt and evidence,
  and every file of the learned-skills folder (see `stored` for how JSON files are compared).

Never binds 47321/47322 and never contacts 11434 (the fixed diagnostics address is redirected).
Exit status 0 when there are no differences.
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from fakes import JobOllama, StoreWebUI  # noqa: E402

PY312 = '/Users/user/Repos/Formray/earendel/output/dist-0.2.23/Earendel.app/Contents/Resources/python/bin/python3'
AUTH = b'authorization: Bearer test-token\r\n'
WINDOW = '0f0e0d0c-0b0a-4908-8706-050403020100'


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    if port in (47321, 47322, 11434):
        return free_port()
    return port


class Side:
    def __init__(self, name, argv, scratch, agent=False, python=PY312):
        self.name = name
        # Plain FakeWebUI / FakeOllama until a delivery scenario switches the job script on.
        self.fake = StoreWebUI(store=False)
        self.ollama = JobOllama(scripted=False)
        self.port = free_port()
        self.home = scratch / f'{name}-home'
        self.learned = self.home / 'learned-skills'
        for sub in ('', 'projects', 'diag', 'sandboxes', 'models'):
            (self.home / sub).mkdir(parents=True, exist_ok=True)
        env = {
            'PATH': f'{Path(python).parent}:/usr/bin:/bin:/usr/sbin:/sbin',
            'HOME': str(self.home),
            'PYTHONDONTWRITEBYTECODE': '1',
            'EARENDEL_CHAT_UPSTREAM': f'http://127.0.0.1:{self.fake.port}',
            'OLLAMA_URL': f'http://127.0.0.1:{self.ollama.port}',
            'OLLAMA_MODELS': str(self.home / 'models'),
            'EARENDEL_TEST_DIAGNOSTICS_OLLAMA': f'http://127.0.0.1:{self.ollama.port}',
            'EARENDEL_TEST_TASK_LOOP_PORT': str(self.port),
            'EARENDEL_DIAGNOSTICS_DIR': str(self.home / 'diag'),
            'EARENDEL_PROJECTS_DIR': str(self.home / 'projects'),
            'EARENDEL_NATIVE_PROJECT_ACCESS': str(self.home / 'native-project-access'),
            'EARENDEL_CHAT_SANDBOX_DIR': str(self.home / 'sandboxes'),
            'EARENDEL_LEARNED_SKILLS_DIR': str(self.learned),
            'EARENDEL_SCRIPTS_DIR': str(ROOT / 'scripts'),
            'EARENDEL_RESIDENT_ASSUME_OPEN': '1',
            'EARENDEL_TEST_ISOLATION': '1',
        }
        if not agent:
            env['EARENDEL_AGENT_OFF'] = '1'
        self.log = open(scratch / f'{name}.log', 'ab')
        self.started = time.monotonic()
        self.proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log, cwd=str(scratch))
        self.first_reply = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                answer = request(self.port, b'GET /earendel/task-loop HTTP/1.1\r\nHost: x\r\n\r\n', timeout=3)
                if answer:
                    self.first_reply = time.monotonic() - self.started
                    break
            except OSError:
                time.sleep(0.02)
        if self.first_reply is None:
            raise SystemExit(f'{name} did not answer; see {scratch / (name + ".log")}')

    def rss_kib(self):
        out = subprocess.run(['ps', '-o', 'rss=', '-p', str(self.proc.pid)], capture_output=True, text=True).stdout.strip()
        return int(out or 0)

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.fake.close()
        self.ollama.close()
        self.log.close()


def request(port, data, timeout=30, after=None, shutdown=False):
    """Send `data`, read the whole answer (the module always closes)."""
    with socket.create_connection(('127.0.0.1', port), timeout=timeout) as s:
        s.sendall(data)
        if shutdown:
            s.shutdown(socket.SHUT_WR)
        out = b''
        try:
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                out += chunk
                if after is not None:
                    after(s, out)
        except (socket.timeout, ConnectionResetError) as error:
            out += f'<{type(error).__name__}>'.encode()
        return out


def get(path, extra=b''):
    return b'GET ' + path.encode() + b' HTTP/1.1\r\nHost: localhost\r\n' + extra + b'\r\n'


def post(path, body, extra=b'', content_type=b'application/json'):
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
    return (b'POST ' + path.encode() + b' HTTP/1.1\r\nHost: localhost\r\nContent-Type: ' + content_type
            + b'\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n' + extra + b'\r\n' + body)


def wait_idle(side, limit=40):
    """Until the module shows no turn (polls go to the fake's /api/version, filtered out)."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        answer = request(side.port, get('/earendel/task-loop'))
        try:
            payload = json.loads(answer.split(b'\r\n\r\n', 1)[1])
            if not payload.get('turns'):
                time.sleep(0.3)
                return
        except (ValueError, IndexError):
            pass
        time.sleep(0.2)


# ------------------------------------------------------------------------------------------
# scenarios: each returns a list of observations (bytes or text) for one side


def chat_body(mid, cid, text, model='qwen3.5:9b', **extra):
    return {'id': mid, 'chat_id': cid, 'model': model, 'stream': True,
            'messages': [{'role': 'user', 'content': text}],
            'user_message': {'id': f'u-{mid}', 'role': 'user', 'content': text, 'parentId': None}, **extra}


def seed(fake, cid, mid, states, extra_messages=None):
    messages = {mid: {'id': mid, 'role': 'assistant', 'content': '', 'done': False, 'parentId': f'u-{mid}'}}
    messages.update(extra_messages or {})
    fake.chats[cid] = {'title': 'x', 'history': {'currentId': mid, 'messages': messages}}
    fake.states[mid] = states


def plain(path):
    return lambda side: [request(side.port, get(path))]


def raw(data, **kw):
    return lambda side: [request(side.port, data, **kw)]


def completion(text, states, model='qwen3.5:9b', auth=True, window=False, settle=40, **extra):
    def run(side):
        mid = 'm-' + re.sub(r'\W', '', text)[:12]
        cid = 'c-' + mid
        seed(side.fake, cid, mid, states)
        headers = (AUTH if auth else b'') + (f'x-earendel-window: {WINDOW}\r\n'.encode() if window else b'')
        answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, text, model, **extra), headers))
        wait_idle(side, settle)
        return [answer, json.dumps(side.fake.chats.get(cid), sort_keys=True)]
    return run


def completion_raw(data, cid, mid):
    def run(side):
        seed(side.fake, cid, mid, [{'content': 'Risposta.', 'done': True}])
        answer = request(side.port, post('/api/chat/completions', data, AUTH))
        wait_idle(side)
        return [answer, json.dumps(side.fake.chats.get(cid), sort_keys=True)]
    return run


def file_verified(side):
    import hashlib
    text = 'Crea un file csv con i numeri da 1 a 3.'
    mid, cid = 'm-file', 'c-file'
    content = b'n\n1\n2\n3\n'
    card = {'id': 'file-1', 'name': 'numeri.csv', 'size': len(content), 'content_type': 'text/csv'}
    receipt = {'ok': True, 'operation': 'write_file', 'file': card, 'sha256': hashlib.sha256(content).hexdigest()}
    side.fake.files['file-1'] = ({'id': 'file-1', 'filename': 'numeri.csv', 'meta': {'size': len(content), 'content_type': 'text/csv'}}, content)
    done = {'content': 'Ho creato il file.', 'done': True, 'output': [
        {'type': 'function_call', 'name': 'write_file', 'call_id': 'w1', 'status': 'completed'},
        {'type': 'function_call_output', 'call_id': 'w1', 'status': 'completed', 'output': json.dumps(receipt)}]}
    seed(side.fake, cid, mid, [{'content': '', 'done': False}, done])
    answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, text), AUTH))
    wait_idle(side)
    # The same request again: the saved receipt is revalidated and published, nothing is forwarded.
    again = request(side.port, post('/api/chat/completions', chat_body(mid, cid, text), AUTH))
    wait_idle(side)
    return [answer, again, json.dumps(side.fake.chats.get(cid), sort_keys=True)]


DEV_TEXT = 'costruiscimi un programma python che stampa la tabellina del 7'


def developer_stop(side):
    mid, cid = 'm-devstop', 'c-devstop'
    seed(side.fake, cid, mid, [])
    side.ollama.slow['tabellina del 9'] = 20
    headers = AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()
    text = DEV_TEXT.replace('del 7', 'del 9')
    answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, text), headers))
    time.sleep(2.0)
    health = request(side.port, get('/earendel/task-loop'))
    try:
        turns = json.loads(health.split(b'\r\n\r\n', 1)[1])['turns']
        shape = [sorted(t) + sorted((t.get('developer_progress') or {})) + [t.get('kind'), t.get('route')] for t in turns]
    except (ValueError, IndexError, KeyError):
        shape = health.decode('latin-1')
    other = request(side.port, post('/api/tasks/chat/' + cid + '/stop', b'{}', AUTH + b'x-earendel-window: 00000000-0000-4000-8000-000000000000\r\n'))
    stop = request(side.port, post('/earendel/stop', b'', AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()))
    wait_idle(side, 120)
    return [answer, json.dumps(shape), other, stop, json.dumps(side.fake.chats.get(cid), sort_keys=True)]


def developer_replay(side):
    mid, cid = 'm-devreplay', 'c-devreplay'
    seed(side.fake, cid, mid, [])
    headers = AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()
    first = request(side.port, post('/api/chat/completions', chat_body(mid, cid, DEV_TEXT), headers))
    wait_idle(side, 300)
    again = request(side.port, post('/api/chat/completions', chat_body(mid, cid, DEV_TEXT), headers))
    wait_idle(side, 60)
    return [first, again, json.dumps(side.fake.chats.get(cid), sort_keys=True)]


# A developer job verified and delivered: the fake Ollama scripts the whole job (brief, acceptance
# example, actor turns, review v2) and the fake Open WebUI stores the uploaded archive. Then the
# learned-skills hook: after_job queues the verified job, drain drafts a skill while the person is
# idle and yields to any new request. Each scenario starts from an empty learned-skills folder.

SKILL_DRAFT = {
    'action': 'create', 'name': 'console-number-tables',
    'description': 'Read when a request asks for a terminal program that prints a numeric table.',
    'body': ('## Procedure\n'
             '1. Write the program with one loop over the rows and a single formatted print per row.\n'
             '2. Run the language check on the file before running it.\n'
             '3. Run the program once and compare every printed row with the expected form.\n'
             '4. Finish only after the run printed the whole table.\n\n'
             '## Pitfalls\n'
             '- Off-by-one ranges drop the last row: check the final printed row, because the range end is exclusive.\n'),
    'why': 'A class of small console programs that print computed rows.'}


def stored(path):
    """A file the host wrote, for comparison. JSON is compared as the saved chat is (sort_keys): the
    Python receipt's progress keys come from iterating a set (runtime_diagnostics.JOB_AGES), so their
    order changes with the hash seed. Measured times are not behaviour: every number under a key
    ending in _ms (receipt ages, evidence metrics) and skill usage's "at" (epoch seconds) become 0."""
    def clear(value):
        if isinstance(value, dict):
            return {k: 0 if (k.endswith('_ms') or k == 'at') and isinstance(v, (int, float)) and not isinstance(v, bool)
                    else clear(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clear(v) for v in value]
        return value
    data = path.read_bytes()
    try:
        if path.suffix == '.jsonl':
            return b''.join(json.dumps(clear(json.loads(line)), sort_keys=True, ensure_ascii=False).encode() + b'\n'
                            for line in data.splitlines())
        if path.suffix == '.json':
            return json.dumps(clear(json.loads(data)), sort_keys=True, ensure_ascii=False).encode()
    except ValueError:
        pass
    return data


def learned_files(side):
    """Every file of the learned-skills folder (queue, candidates, log, usage), with its bytes."""
    if not side.learned.is_dir():
        return [b'<no learned-skills folder>']
    return [str(path.relative_to(side.learned)).encode() + b'\n' + stored(path)
            for path in sorted(side.learned.rglob('*')) if path.is_file()]


def job_receipts(side, cid):
    """The job receipt of chat `cid` and its evidence file, with their bytes."""
    found = []
    for path in sorted((side.home / 'projects').glob('*/.earendel-jobs/*.json')):
        if path.name.endswith('-evidence.json'):
            continue
        try:
            receipt = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if receipt.get('chat_id') != cid:
            continue
        for item in (path, path.with_name(path.stem + '-evidence.json')):
            if item.is_file():
                found.append(str(item.relative_to(side.home / 'projects')).encode() + b'\n' + stored(item))
    return found or [b'<no receipt>']


def learning_log(side):
    try:
        return [json.loads(line) for line in (side.learned / 'log.jsonl').read_text().splitlines()]
    except (OSError, ValueError):
        return []


def wait_learning(side, outcomes, limit=60):
    """Until the learned-skills log has a record with one of `outcomes` (the drain ended)."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if any(record.get('outcome') in outcomes for record in learning_log(side)):
            return
        time.sleep(0.2)


def wait_ollama(side, marker, limit=60):
    """Until a request containing `marker` reached the fake Ollama (peeked, not taken)."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        with side.ollama.lock:
            if any(marker in body for _, body in side.ollama.log):
                return True
        time.sleep(0.05)
    return False


def delivered(n, concerns=False, learn=False, then=None):
    """then: None; 'at_once', a new chat request as soon as the delivery is saved (the drain is still
    waiting for the person to be idle); 'writer', a new chat request while the writer call runs."""
    def run(side):
        import hashlib
        shutil.rmtree(side.learned, ignore_errors=True)
        side.fake.store, side.ollama.scripted, side.ollama.review_blocks = True, True, concerns
        if learn:
            side.ollama.resident, side.ollama.writer = ['qwen3.5:9b'], SKILL_DRAFT
        if then == 'writer':
            side.ollama.slow['skill library'] = 6
        mid, cid = f'm-deliver-{n}', f'c-deliver-{n}'
        seed(side.fake, cid, mid, [])
        headers = AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()
        text = f'costruiscimi un programma python che stampa la tabellina del {n}'
        answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, text), headers))
        time.sleep(0.5)
        wait_idle(side, 300)
        observed = [answer]
        if then:
            if then == 'writer':
                observed.append(b'writer call reached Ollama: %r' % wait_ollama(side, b'skill library'))
            nmid, ncid = f'm-after-{n}', f'c-after-{n}'
            seed(side.fake, ncid, nmid, [{'content': 'Una curiosità: il polpo ha tre cuori.', 'done': True}])
            observed.append(request(side.port, post('/api/chat/completions',
                                                    chat_body(nmid, ncid, 'Grazie! Dimmi una curiosità sul mare.'), headers)))
            wait_idle(side)
            if then == 'writer':
                wait_learning(side, ('yielded',))
            observed.append(json.dumps(side.fake.chats.get(ncid), sort_keys=True))
        else:
            # The drain ends with a record: postponed (no resident model) or the writer's outcome.
            wait_learning(side, ('postponed', 'candidate', 'refused', 'error'))
        uploads = [json.dumps(meta, sort_keys=True).encode() + b'\nsha256 ' + hashlib.sha256(content).hexdigest().encode()
                   for meta, content in (side.fake.files[k] for k in sorted(side.fake.files))]
        return (observed + [json.dumps(side.fake.chats.get(cid), sort_keys=True)] + (uploads or [b'<no upload>'])
                + job_receipts(side, cid) + learned_files(side))
    return run


def install_pins(fake, model='qwen3.5:9b'):
    import importlib.util
    spec = importlib.util.spec_from_file_location('diff_pins', ROOT / 'scripts/pin-chat-models.py')
    pins = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / 'scripts'))
    spec.loader.exec_module(pins)
    fake.installed['/api/v1/tools/id/write_file'] = {'id': 'write_file', 'content': pins.file_tool_source()}
    fake.installed['/api/v1/functions/id/context_budget'] = {'id': 'context_budget', 'content': pins.budget_source()}
    fake.installed['/api/v1/models/model'] = {'id': model, 'meta': {'builtinTools': pins.model_body(model, True, True)['meta']['builtinTools']},
                                              'params': {'function_calling': 'native'}}


TXT = 'Crea un file TXT chiamato nota.txt con questo testo esatto:\n```text\nciao mondo\n```'


def txt_proof(fake, content='ciao mondo', name='nota.txt'):
    import hashlib
    payload = content.encode()
    card = {'type': 'file', 'id': 'txt-1', 'name': name, 'size': len(payload), 'content_type': 'text/plain'}
    receipt = {'ok': True, 'operation': 'write_file', 'file': card, 'sha256': hashlib.sha256(payload).hexdigest(),
               'skill_id': 'document.text.export', 'skill_version': '1.0.0'}
    fake.files['txt-1'] = ({'id': 'txt-1', 'filename': name, 'meta': {'size': len(payload), 'content_type': 'text/plain'}}, payload)
    return {'content': '', 'done': True, 'files': [], 'output': [
        {'type': 'function_call', 'call_id': 'c', 'name': 'write_file', 'status': 'completed'},
        {'type': 'function_call_output', 'call_id': 'c', 'status': 'completed', 'output': json.dumps(receipt)}]}


def txt_verified(side):
    mid, cid = 'm-txt', 'c-txt'
    install_pins(side.fake)
    seed(side.fake, cid, mid, [{'content': '', 'done': False}, txt_proof(side.fake)])
    headers = AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()
    answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, TXT), headers))
    wait_idle(side, 120)
    return [answer, json.dumps(side.fake.chats.get(cid), sort_keys=True)]


def txt_native_first_turn(side):
    mid = 'm-txtnew'
    install_pins(side.fake)
    side.fake.states[mid] = [{'content': '', 'done': False}, txt_proof(side.fake)]
    data = {'id': mid, 'model': 'qwen3.5:9b', 'stream': True, 'messages': [{'role': 'user', 'content': TXT}],
            'user_message': {'id': 'u-txtnew', 'role': 'user', 'content': TXT, 'parentId': None}}
    headers = AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()
    answer = request(side.port, post('/api/chat/completions', data, headers))
    wait_idle(side, 120)
    return [answer, json.dumps(side.fake.chats.get('chat-new-1'), sort_keys=True)]


def txt_unready(side):
    mid, cid = 'm-txtno', 'c-txtno'
    seed(side.fake, cid, mid, [])
    answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, TXT), AUTH))
    wait_idle(side)
    return [answer, json.dumps(side.fake.chats.get(cid), sort_keys=True)]


def txt_invalid(side):
    mid, cid = 'm-txtbad', 'c-txtbad'
    parent = {'p-1': {'id': 'p-1', 'role': 'assistant', 'content': 'Ciao.', 'parentId': None, 'childrenIds': []}}
    seed(side.fake, cid, mid, [], parent)
    side.fake.chats[cid]['history']['messages'].pop(mid)
    text = 'Crea un file TXT chiamato ../x.txt con questo testo esatto:\n```text\nciao\n```'
    data = {'id': mid, 'chat_id': cid, 'model': 'qwen3.5:9b', 'messages': [{'role': 'user', 'content': text}],
            'user_message': {'id': 'u-txtbad', 'role': 'user', 'content': text, 'parentId': 'p-1'}}
    answer = request(side.port, post('/api/chat/completions', data, AUTH))
    wait_idle(side)
    return [answer, json.dumps(side.fake.chats.get(cid), sort_keys=True)]


FRONTEND = 'Crea un prototipo frontend chiamato argilla.html con questo brief:\n```text\nUn catalogo di corsi di ceramica con ricerca e categorie.\n```'
DESIGN = {'version': 1, 'title': 'Argilla', 'description': 'Corsi di ceramica nel laboratorio.', 'layout': 'catalog', 'accent': 'teal',
          'items': [{'title': 'Tornio', 'description': 'Un corso per iniziare.', 'tag': 'Principianti'},
                    {'title': 'Smalti', 'description': 'Colori e finiture.', 'tag': 'Avanzati'}]}


def frontend_case(tamper):
    def run(side):
        import hashlib
        sys.path.insert(0, str(ROOT / 'scripts'))
        import file_contract as fc
        import frontend_prototype as fp
        mid, cid = 'm-front' + ('x' if tamper else ''), 'c-front' + ('x' if tamper else '')
        install_pins(side.fake)
        contract = fc.requested_file(chat_body(mid, cid, FRONTEND))
        payload = fp.render_prototype(json.dumps(DESIGN, ensure_ascii=False), contract)
        if tamper:
            payload = payload.replace(b'Argilla', b'Argilla!', 1)
        card = {'type': 'file', 'id': 'html-1', 'name': contract['name'], 'size': len(payload), 'content_type': 'text/html'}
        receipt = {'ok': True, 'operation': 'write_file', 'file': card, 'sha256': hashlib.sha256(payload).hexdigest(),
                   'skill_id': fp.FRONTEND_ID, 'skill_version': fp.FRONTEND_VERSION}
        side.fake.files['html-1'] = ({'id': 'html-1', 'filename': card['name'], 'meta': {'size': len(payload), 'content_type': 'text/html'}}, payload)
        done = {'content': '', 'done': True, 'files': [], 'output': [
            {'type': 'function_call', 'call_id': 'call', 'name': 'write_file', 'status': 'completed'},
            {'type': 'function_call_output', 'call_id': 'call', 'status': 'completed', 'output': json.dumps(receipt)}]}
        seed(side.fake, cid, mid, [{'content': '', 'done': False}, done])
        headers = AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()
        answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, FRONTEND), headers))
        wait_idle(side, 120)
        return [answer, json.dumps(side.fake.chats.get(cid), sort_keys=True)]
    return run


def progress(side):
    mid, cid = 'm-progress', 'c-progress'
    seed(side.fake, cid, mid, [{'content': '<think>penso', 'done': False}] * 3 + [{'content': 'Ecco la risposta.', 'done': True}])
    answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, 'Spiega perché il cielo è blu.'), AUTH))
    seen = []
    for _ in range(3):
        health = request(side.port, get('/earendel/task-loop'))
        seen.append(health)
        time.sleep(0.25)
    wait_idle(side)
    return [answer, *seen[:1], json.dumps(side.fake.chats.get(cid), sort_keys=True)]


def cancel_window(side):
    mid, cid = 'm-cancel', 'c-cancel'
    seed(side.fake, cid, mid, [{'content': '<think>a lungo', 'done': False}])
    headers = AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()
    answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, 'Raccontami una storia lunga.'), headers))
    time.sleep(1.0)
    stop = request(side.port, post('/earendel/stop', b'', AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()))
    wait_idle(side)
    return [answer, stop, json.dumps(side.fake.chats.get(cid), sort_keys=True)]


def cancel_stop_button(side):
    mid, cid = 'm-button', 'c-button'
    seed(side.fake, cid, mid, [{'content': 'scrivo', 'done': False}])
    answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, 'Raccontami un viaggio.'), AUTH))
    time.sleep(1.0)
    stop = request(side.port, post(f'/api/tasks/chat/{cid}/stop', b'{}', AUTH))
    wait_idle(side)
    return [answer, stop, json.dumps(side.fake.chats.get(cid), sort_keys=True)]


def duplicate(side):
    import threading
    mid, cid = 'm-dup', 'c-dup'
    seed(side.fake, cid, mid, [{'content': 'Doppio.', 'done': True}])
    data = post('/api/chat/completions', chat_body(mid, cid, 'Dimmi una parola.'), AUTH)
    results = [None, None]

    def one(i):
        results[i] = request(side.port, data)
    threads = [threading.Thread(target=one, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wait_idle(side)
    return sorted(results)


def upstream_error(side):
    mid, cid = 'm-error', 'c-error'
    seed(side.fake, cid, mid, [])
    side.fake.completion[mid] = (400, {'detail': 'Model not found'})
    answer = request(side.port, post('/api/chat/completions', chat_body(mid, cid, 'Ciao a te.'), AUTH))
    wait_idle(side)
    return [answer]


def websocket(side):
    head = (b'GET /ws/socket.io/?EIO=4&transport=websocket HTTP/1.1\r\nHost: localhost:47321\r\nUpgrade: websocket\r\n'
            b'Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n')
    sent = []

    def after(s, out):
        if b'hello' in out and not sent:
            sent.append(1)
            s.sendall(b'\x81\x85abcd' + bytes([0x01, 0x02, 0x03, 0x04, 0x05]))
            time.sleep(0.2)
            s.sendall(b'bye')
    return [request(side.port, head, after=after, timeout=10)]


def projects_list(side):
    """The accepted path: the native app sends the key file's text (64 hex characters).

    The key file is created on the first control request, so an unauthenticated one comes first.
    Each side has its own random key; the key itself never appears in what is compared.
    """
    key = side.home / 'native-project-access'
    first = request(side.port, get('/earendel/projects', AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()))
    native = key.read_text(encoding='ascii').strip() if key.is_file() else ''
    if not re.fullmatch(r'[0-9a-f]{64}', native):
        return [first, b'<no native key file>']
    headers = AUTH + f'x-earendel-window: {WINDOW}\r\nx-earendel-native: {native}\r\n'.encode()
    empty = request(side.port, get('/earendel/projects', headers))
    # One imported folder, then the list shows it (project ids are random: normalised).
    source = side.home / 'selected' / 'Orto'
    source.mkdir(parents=True, exist_ok=True)
    (source / 'index.html').write_text('<!doctype html><title>Orto</title>\n')
    (source / 'app.js').write_text('console.log("orto");\n')
    (source / '.env').write_text('SECRET=1\n')
    imported = request(side.port, post('/earendel/projects/import', {'path': str(source)}, headers))
    listed = request(side.port, get('/earendel/projects', headers))
    wrong = request(side.port, get('/earendel/projects', AUTH + f'x-earendel-window: {WINDOW}\r\nx-earendel-native: {"0" * 64}\r\n'.encode()))
    return [first, empty] + [re.sub(rb'progetto-[0-9a-f]{12}', b'progetto-<HEX>', item) for item in (imported, listed)] + [wrong]


BIG_HEAD = b'GET /mode/echo HTTP/1.1\r\nX-Big: ' + b'a' * (1024 * 1024 + 10)


SCENARIOS = {
    # plain proxying
    'proxy-json-404': plain('/api/v1/models?x=1'),
    'proxy-chunked': plain('/mode/chunked'),
    'proxy-chunked-hex': plain('/mode/chunked-hex'),
    'proxy-close-delimited': plain('/mode/close'),
    'proxy-short-length': plain('/mode/short'),
    'proxy-negative-length': plain('/mode/negative'),
    'proxy-empty-upstream': plain('/mode/empty'),
    'proxy-partial-head': plain('/mode/partialhead'),
    'proxy-no-status': plain('/mode/nostatus'),
    'proxy-bad-status': plain('/mode/badstatus'),
    'proxy-status-space': plain('/mode/status-space'),
    'proxy-latin1-dup-headers': plain('/mode/latin1'),
    'proxy-big': plain('/mode/big'),
    'proxy-bad-chunk': plain('/mode/badchunk'),
    'proxy-truncated-chunk': plain('/mode/truncchunk'),
    'proxy-head': raw(b'HEAD /mode/big HTTP/1.1\r\nHost: x\r\n\r\n'),
    'proxy-post-length': raw(post('/mode/echo', b'name=caf\xe9&x=1', content_type=b'application/x-www-form-urlencoded')),
    'proxy-post-chunked': raw(b'POST /mode/echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n4\r\nabcd\r\n3;x\r\nefg\r\n0\r\n\r\n'),
    'proxy-absolute-target': raw(b'GET http://example.test/mode/echo?q=1 HTTP/1.1\r\nHost: example.test\r\n\r\n'),
    'proxy-netloc-target': raw(b'GET //other/mode/echo HTTP/1.1\r\nHost: x\r\n\r\n'),
    'proxy-hop-headers': raw(b'GET /mode/echo HTTP/1.1\r\nHost: x\r\nConnection: keep-alive, x-gone\r\nKeep-Alive: 5\r\nTE: trailers\r\n'
                             b'Accept-Encoding: gzip\r\nProxy-Authorization: y\r\nX-Kept: 1\r\nx-kept: 2\r\n\r\n'),
    'proxy-params-path': raw(post('/api/chat/completions;v=1', b'{"x":1}')),
    'proxy-lowercase-method': raw(b'get /mode/echo HTTP/1.1\r\nHost: x\r\n\r\n'),
    'proxy-double-space': raw(b'GET  /mode/echo HTTP/1.1\r\nHost: x\r\n\r\n'),
    # rewriting
    'html-title-and-validators': raw(get('/', b'Accept: text/html\r\nIf-None-Match: "abc"\r\nIf-Modified-Since: x\r\n')),
    'html-chat-page': raw(get('/c/abc', b'Accept: text/html,*/*\r\n')),
    'literal-prefix-asset': raw(get('/earendel/ui/literal-v1/static/loader.js', b'If-None-Match: "js1"\r\n')),
    'literal-chunk-unknown-build': raw(get('/earendel/ui/literal-v1/_app/immutable/chunks/BCYN5LlE.js')),
    'api-config-name': plain('/api/config'),
    # websocket
    'websocket-tunnel': websocket,
    # /earendel/*
    'health': plain('/earendel/task-loop'),
    'heavy-unauthenticated': plain('/earendel/models/heavy'),
    'heavy-status': raw(get('/earendel/models/heavy', AUTH)),
    'verification-unauthenticated': plain('/earendel/verification'),
    'verification-status': raw(get('/earendel/verification', AUTH)),
    'verification-invalid-profile': raw(post('/earendel/verification/start', {'profile': 'other'}, AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode())),
    'verification-stop-idle': raw(post('/earendel/verification/stop', b'', AUTH)),
    'verification-unknown': raw(get('/earendel/verification/what', AUTH)),
    'stop-without-window': raw(post('/earendel/stop', b'')),
    'stop-window-idle': raw(post('/earendel/stop', b'', AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode())),
    'projects-unauthenticated': plain('/earendel/projects'),
    'projects-unknown-route': plain('/earendel/projects/nothing'),
    'projects-list': projects_list,
    'stop-project-task': raw(post('/api/tasks/stop/earendel-project-1', b'{}', AUTH)),
    'stop-chat-no-turn': raw(post('/api/tasks/chat/c-none/stop', b'{}', AUTH)),
    # completions
    'chat-answer': completion('Ciao, come stai?', [{'content': 'Bene, grazie.', 'done': True}]),
    'chat-thinking-then-answer': completion('Spiegami il vento.', [{'content': '<think>uhm', 'done': False}, {'content': '<think>uhm</think>Il vento è aria.', 'done': True}]),
    'chat-progress-polling': progress,
    'calculation-right': completion('Quanto fa 18 più 30?', [{'content': '48', 'done': True}]),
    'calculation-wrong': completion('Quanto fa 18 più 30? Rispondi soltanto con il numero.', [{'content': '47', 'done': True}]),
    'chat-message-error': completion('Che ore sono a Roma?', [{'content': '', 'done': True, 'error': {'content': 'boom'}}]),
    'chat-tool-pending-then-done': completion('Cerca sul web il prezzo del pane.', [
        {'content': '', 'done': True, 'output': [{'type': 'function_call', 'name': 'search_web', 'call_id': 'a', 'status': 'in_progress'}]},
        {'content': 'Costa 3 euro.', 'done': True, 'output': [{'type': 'function_call', 'name': 'search_web', 'call_id': 'a', 'status': 'completed'},
                                                               {'type': 'function_call_output', 'call_id': 'a', 'status': 'completed', 'output': []}]}]),
    'chat-unauthenticated': completion('Ciao senza accesso.', [{'content': 'Ok.', 'done': True}], auth=False),
    'chat-upstream-error': upstream_error,
    'chat-duplicate-forward': duplicate,
    'cancel-by-window': cancel_window,
    'cancel-by-stop-button': cancel_stop_button,
    'heavy-not-installed': completion('Ciao Heavy.', [], model='qwen3.6:35b-coding'),
    'file-action-verified': file_verified,
    'file-action-unverified': completion('Crea un file csv con i numeri da 1 a 3.', [{'content': 'Fatto, ecco il file.', 'done': True}]),
    'developer-unauthorized': completion('costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop', [], auth=False),
    'developer-no-window': completion('costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop', []),
    'developer-job-model-fails': completion('costruiscimi un programma python che stampa la tabellina del 7', [], window=True, settle=300),
    'developer-job-stop-window': developer_stop,
    'developer-job-replay': developer_replay,
    'developer-job-delivered': delivered(3),
    'developer-job-delivered-learns': delivered(4, learn=True),
    'developer-job-delivered-concerns': delivered(5, concerns=True),
    'developer-job-delivered-new-request-at-once': delivered(6, learn=True, then='at_once'),
    'txt-skill-verified': txt_verified,
    'txt-skill-native-first-turn': txt_native_first_turn,
    'txt-skill-unready': txt_unready,
    'txt-skill-invalid-input': txt_invalid,
    'frontend-skill-verified': frontend_case(False),
    'frontend-skill-wrong-bytes': frontend_case(True),
    'text-export-unready': completion('Esporta questo testo come nota.txt:\n```text\nciao mondo\n```', [{'content': 'Ecco.', 'done': True}], window=True),
    'completion-not-json': raw(post('/api/chat/completions', b'not json at all', AUTH)),
    'completion-json-array': raw(post('/api/chat/completions', b'[1, 2, 3]', AUTH)),
    'completion-nan': completion_raw(b'{"id": "m-nan", "x": NaN, "chat_id": "c-nan", "messages": [{"role": "user", "content": "Ciao NaN"}]}', 'c-nan', 'm-nan'),
    # malformed and oversize
    'empty-head': raw(b'\r\n\r\n'),
    'garbage-request-line': raw(b'GARBAGE\r\n\r\n'),
    'oversize-head': raw(BIG_HEAD),
    'oversize-body': raw(b'POST /mode/echo HTTP/1.1\r\nHost: x\r\nContent-Length: 40000000\r\n\r\nabc'),
    'bad-chunked-body': raw(b'POST /mode/echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\nqq\r\nabc\r\n'),
    'partial-head-then-eof': raw(b'GET /mode/echo HTTP/1.1\r\nHost: x', shutdown=True),
    'invalid-ipv6-netloc': raw(b'GET //[::1/mode/echo HTTP/1.1\r\nHost: x\r\n\r\n'),
    'latin1-request-header': raw(b'GET /mode/echo HTTP/1.1\r\nHost: x\r\nX-Name: caf\xe9\r\n\r\n'),
}

SLOW = {'upstream-timeout': plain('/mode/slow')}
# Known differences, run only with --only. A chat request that arrives while the learned-skills
# writer call runs (2026-10-26): both hosts cancel the drain ("yielded", attempts 1), but Python
# answers 409 "Il progetto sta lavorando" because the cancelled drain still holds ADMISSION when
# handle_completion checks it; the Rust host forwards the request.
KNOWN = {'developer-job-delivered-new-request-during-writer': delivered(8, learn=True, then='writer')}
SHOW = False
DUMP = None


# ------------------------------------------------------------------------------------------
# normalising and comparing

def normalise(data, side):
    if isinstance(data, str):
        data = data.encode()
    for port, name in ((side.fake.port, b'<UP>'), (side.port, b'<TL>'), (side.ollama.port, b'<OL>')):
        data = data.replace(str(port).encode(), name)
    if re.search(rb'"elapsed_ms": \d+', data):
        # The number's width changes the length too.
        data = re.sub(rb'"elapsed_ms": \d+', b'"elapsed_ms": 0', data)
        data = re.sub(rb'Content-Length: \d+', b'Content-Length: <N>', data)
    data = re.sub(rb'"timestamp": \d+', b'"timestamp": 0', data)
    data = re.sub(rb'\(uscita (-?\d+), \d+\.\d+ s\)', rb'(uscita \1, <T> s)', data)
    data = re.sub(rb'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', b'<UUID>', data)
    data = re.sub(rb'earendel-(command|project)-[0-9a-f]{32}', rb'earendel-\1-<HEX>', data)
    data = re.sub(rb'boundary=earendel-[0-9a-f]{32}', b'boundary=earendel-<HEX>', data)
    data = re.sub(rb'--earendel-[0-9a-f]{32}', b'--earendel-<HEX>', data)
    # The Python job writes the fixed Ollama address it was redirected from.
    data = data.replace(b'Host: 127.0.0.1:11434', b'Host: 127.0.0.1:<OL>')
    return data


def fake_log(side):
    """The requests that reached the fakes; consecutive identical polls of a saved chat count once
    (how many fall in a wait depends on timing, not on the module)."""
    entries = []
    for head, body in side.fake.take_log() + [(b'OLLAMA ' + h, b) for h, b in side.ollama.take_log()]:
        first = head.split(b'\r\n', 1)[0]
        if first.startswith(b'GET /api/version ') or first.startswith(b'OLLAMA GET /api/'):
            continue
        entry = normalise(head + b'\r\n\r\n' + body, side)
        # Repeated polls and repeated live-view posts (at most one a second) depend on timing.
        if entries and entry == entries[-1] and (first.startswith(b'GET /api/v1/chats/') or first.endswith(b'/event HTTP/1.1')):
            continue
        entries.append(entry)
    return entries


def run_scenario(name, function, sides):
    outcome = {}
    for side in sides:
        side.fake.reset()
        side.ollama.take_log()
        side.ollama.route.clear()
        side.ollama.slow.clear()
        side.ollama.reset_job()
        observed = [normalise(item, side) for item in function(side)]
        wait_idle(side)
        outcome[side.name] = (observed, fake_log(side))
    (py_obs, py_log), (rs_obs, rs_log) = outcome['python'], outcome['rust']
    if SHOW:
        print(f'--- {name}: answer'); [print('   ', show(o, 600)) for o in py_obs]
        print(f'--- {name}: upstream'); [print('   ', show(o, 600)) for o in py_log]
    differences = []
    if (py_obs, py_log) != (rs_obs, rs_log) and DUMP:
        for side_name, (obs, log) in outcome.items():
            with open(DUMP / f'{name}.{side_name}.txt', 'wb') as out:
                for item in obs + [b'=== upstream ==='] + log:
                    out.write(item + b'\n\n-----\n')
    if py_obs != rs_obs:
        differences.append(('answer', py_obs, rs_obs))
    if py_log != rs_log:
        differences.append(('upstream', py_log, rs_log))
    return differences


def show(value, limit=1800):
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + f'... ({len(text)} chars)'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--rust', required=True)
    parser.add_argument('--python', default=PY312)
    parser.add_argument('--only', action='append')
    parser.add_argument('--slow', action='store_true')
    parser.add_argument('--keep', action='store_true')
    parser.add_argument('--agent', action='store_true', help='routing model on (fake Ollama)')
    parser.add_argument('--show', action='store_true', help='print the Python side')
    args = parser.parse_args()
    global SHOW
    SHOW = args.show
    scratch = Path(tempfile.mkdtemp(prefix='tl-diff-', dir=os.environ.get('TL_SCRATCH') or None))
    global DUMP
    DUMP = scratch
    py = Side('python', [args.python, '-B', str(HERE / 'run_python.py')], scratch, agent=args.agent, python=args.python)
    rs = Side('rust', [args.rust], scratch, agent=args.agent, python=args.python)
    print(f'startup to first /earendel/task-loop reply: python {py.first_reply * 1000:.0f} ms, rust {rs.first_reply * 1000:.0f} ms')
    print(f'RSS after start: python {py.rss_kib()} KiB, rust {rs.rss_kib()} KiB')
    scenarios = dict(SCENARIOS)
    if args.agent:
        scenarios = dict(AGENT_SCENARIOS)
    if args.slow:
        scenarios.update(SLOW)
    if args.only:
        scenarios = {k: v for k, v in {**SCENARIOS, **SLOW, **AGENT_SCENARIOS, **KNOWN}.items() if k in args.only}
    failures = 0
    try:
        for name, function in scenarios.items():
            differences = run_scenario(name, function, [py, rs])
            if differences:
                failures += 1
                print(f'DIFF {name}')
                for kind, a, b in differences:
                    print(f'  {kind}\n    python: {show(a)}\n    rust:   {show(b)}')
            else:
                print(f'same {name}')
        print(f'RSS at end: python {py.rss_kib()} KiB, rust {rs.rss_kib()} KiB')
    finally:
        py.stop()
        rs.stop()
        if not args.keep and not failures:
            shutil.rmtree(scratch, ignore_errors=True)
    print(f'{len(scenarios)} scenarios, {failures} with differences (logs in {scratch})')
    return 1 if failures else 0


def routed(marker, call, text_suffix='', window=True):
    def run(side):
        side.ollama.route[marker] = call
        return completion(marker + text_suffix, [{'content': 'Va bene.', 'done': True}], window=window)(side)
    return run


AGENT_SCENARIOS = {
    'route-reply': routed('Ciao Arc, ROUTE-REPLY', {'function': {'name': 'reply', 'arguments': {'kind': 'answer'}}}),
    'route-question': routed('Dimmi ROUTE-QUESTION', {'function': {'name': 'reply', 'arguments': {'kind': 'question'}}}),
    'route-file': routed('Prepara ROUTE-FILE', {'function': {'name': 'create_file', 'arguments': {'format': 'csv'}}}),
    'route-develop': routed('Fammi ROUTE-DEVELOP', {'function': {'name': 'start_project', 'arguments': {'runtime': 'python', 'task': 'x'}}}, window=False),
    'route-command': routed('Esegui ROUTE-COMMAND', {'function': {'name': 'run_command', 'arguments': {'command': 'echo ciao'}}}),
    'route-command-python': routed('Calcola ROUTE-PYTHON', {'function': {'name': 'run_command', 'arguments': {'command': 'python3 -c "print(6*7)"'}}}),
    'route-text-answer': routed('Parla ROUTE-TEXT', {'function': {'name': 'unknown', 'arguments': {}}}),
}

if __name__ == '__main__':
    sys.exit(main())
