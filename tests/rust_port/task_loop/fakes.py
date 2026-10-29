"""Scripted fakes of Open WebUI and Ollama for the task-module differential.

Each fake is a raw TCP server in this process (threads), speaking HTTP/1.1 byte for byte as
scripted, and recording every request it receives (raw head and body). Message states are
count-based, never time-based: the n-th read of a saved reply returns the n-th scripted state
(the last one repeats), so the number of polls does not depend on timing.
"""
import json
import re
import socket
import threading
import time


def read_request(conn):
    """One request: (head bytes, body bytes). Content-Length or chunked; EOF ends it."""
    data = b''
    while b'\r\n\r\n' not in data:
        chunk = conn.recv(65536)
        if not chunk:
            return data, b''
        data += chunk
    head, rest = data.split(b'\r\n\r\n', 1)
    headers = {}
    for line in head.split(b'\r\n')[1:]:
        if b':' in line:
            name, value = line.split(b':', 1)
            headers[name.strip().lower()] = value.strip()
    if b'chunked' in headers.get(b'transfer-encoding', b'').lower():
        body = b''
        while True:
            while b'\r\n' not in rest:
                chunk = conn.recv(65536)
                if not chunk:
                    return head, body
                rest += chunk
            line, rest = rest.split(b'\r\n', 1)
            size = int(line.split(b';')[0] or b'0', 16)
            if size == 0:
                return head, body
            while len(rest) < size + 2:
                chunk = conn.recv(65536)
                if not chunk:
                    return head, body + rest
                rest += chunk
            body += rest[:size]
            rest = rest[size + 2:]
    length = int(headers.get(b'content-length', b'0') or b'0')
    while len(rest) < length:
        chunk = conn.recv(65536)
        if not chunk:
            break
        rest += chunk
    return head, rest[:length]


def response(status, body=b'', content_type='application/json', extra=()):
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
    elif isinstance(body, str):
        body = body.encode()
    lines = [f'HTTP/1.1 {status} {"OK" if status < 400 else "Error"}', f'Content-Type: {content_type}',
             f'Content-Length: {len(body)}', *extra, 'Connection: close', '', '']
    return '\r\n'.join(lines).encode('latin-1') + body


class Server:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        self.log = []
        self.lock = threading.Lock()
        self.closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self.closed:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        try:
            head, body = read_request(conn)
            if not head:
                return
            with self.lock:
                self.log.append((head, body))
            self.handle(conn, head, body)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self.closed = True
        self.sock.close()

    def take_log(self):
        with self.lock:
            out, self.log = self.log, []
        return out


def head_parts(head):
    first = head.split(b'\r\n', 1)[0].decode('latin-1')
    parts = first.split(' ')
    method, target = (parts + ['', ''])[:2]
    headers = {}
    for line in head.split(b'\r\n')[1:]:
        if b':' in line:
            name, value = line.split(b':', 1)
            headers[name.strip().lower().decode('latin-1')] = value.strip().decode('latin-1')
    return method, target, headers


HTML = (b'<!doctype html><html><head><title>Open WebUI</title>'
        b'<script type="module">import("/_app/immutable/entry/app.js")</script></head><body>x</body></html>')


class FakeWebUI(Server):
    """Open WebUI 0.11.4 as the task module uses it."""

    def __init__(self):
        self.chats = {}
        self.states = {}       # message id -> list of message dicts returned by successive reads
        self.reads = {}
        self.completion = {}   # message id -> answer override for /api/chat/completions
        self.next_chat = 0
        self.files = {}        # file id -> (metadata dict, content bytes)
        self.installed = {}    # Open WebUI plug-in endpoint path -> JSON answer (skill readiness)
        super().__init__()

    def reset(self):
        self.chats.clear(); self.states.clear(); self.reads.clear(); self.completion.clear(); self.next_chat = 0
        self.files.clear(); self.installed.clear()
        self.take_log()

    def message_state(self, mid):
        states = self.states.get(mid)
        if not states:
            return None
        n = self.reads.get(mid, 0)
        self.reads[mid] = n + 1
        return states[min(n, len(states) - 1)]

    def chat_view(self, cid):
        chat = json.loads(json.dumps(self.chats[cid]))
        messages = chat.setdefault('history', {}).setdefault('messages', {})
        for mid in list(messages):
            state = self.message_state(mid) if mid in self.states else None
            if state is not None:
                messages[mid] = {**messages[mid], **state}
        return {'id': cid, 'user_id': 'user-1', 'chat': chat}

    def handle(self, conn, head, body):
        method, target, headers = head_parts(head)
        path = target.split('?', 1)[0]
        authed = bool(headers.get('authorization'))
        send = conn.sendall
        if path == '/api/version':
            return send(response(200, {'version': '0.11.4'}))
        if path == '/api/config':
            return send(response(200, {'name': 'Open WebUI', 'version': '0.11.4', 'features': {'auth': True}}))
        if path == '/api/v1/auths/':
            return send(response(200, {'id': 'user-1', 'role': 'admin'}) if authed else response(401, {'detail': 'Not authenticated'}))
        if path.startswith('/ws/'):
            send(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: fake\r\n\r\n')
            send(b'\x81\x05hello')
            while True:
                data = conn.recv(65536)
                if not data:
                    return
                send(b'\x81' + bytes([len(data) & 0x7f]) + data[:127])
                if b'bye' in data:
                    send(b'\x88\x00')
                    return
        if path == '/' or path.startswith('/c/'):
            return send(response(200, HTML, 'text/html; charset=utf-8', ('ETag: "abc"', 'Last-Modified: Mon, 01 Jan 2024 00:00:00 GMT', 'Cache-Control: max-age=60')))
        if path.startswith('/_app/') or path.startswith('/static/'):
            return send(response(200, b'export const x = 1;\n', 'application/javascript', ('ETag: "js1"',)))
        if path == '/mode/chunked':
            return send(b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nTransfer-Encoding: chunked\r\nX-Mode: chunked\r\n\r\n'
                        b'5;ext=1\r\nhello\r\n1\r\n \r\nA\r\n0123456789\r\n0\r\nTrailer: x\r\n\r\n')
        if path == '/mode/chunked-hex':
            return send(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0x3\r\nabc\r\n_\r\n')
        if path == '/mode/badchunk':
            return send(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\nabc\r\n0\r\n\r\n')
        if path == '/mode/truncchunk':
            return send(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n10\r\nabc')
        if path == '/mode/close':
            return send(b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nX-Mode: close\r\n\r\nclose-delimited body')
        if path == '/mode/short':
            return send(b'HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nonly-this')
        if path == '/mode/negative':
            return send(b'HTTP/1.1 200 OK\r\nContent-Length: -3\r\n\r\nabcdefgh')
        if path == '/mode/empty':
            return
        if path == '/mode/partialhead':
            return send(b'HTTP/1.1 200 OK\r\nX-Half: yes')
        if path == '/mode/nostatus':
            return send(b'HTTPX\r\n\r\n')
        if path == '/mode/badstatus':
            return send(b'HTTP/1.1 2x0 OK\r\nContent-Length: 0\r\n\r\n')
        if path == '/mode/status-space':
            return send(b'HTTP/1.1  200 OK\r\nContent-Length: 2\r\n\r\nok')
        if path == '/mode/latin1':
            return send(b'HTTP/1.1 418 Teapot\r\nX-Name: caf\xe9\r\nX-Dup: one\r\nx-dup: two\r\nContent-Length: 3\r\n\r\nabc')
        if path == '/mode/big':
            payload = bytes(range(256)) * 4096
            return send(response(200, payload, 'application/octet-stream'))
        if path == '/mode/slow':
            time.sleep(23)
            return send(response(200, {'late': True}))
        if path == '/mode/echo':
            return send(response(200, {'method': method, 'body': body.decode('latin-1'), 'target': target}))
        if path in self.installed and method == 'GET':
            return send(response(200, self.installed[path]))
        if path == '/api/tasks':
            return send(response(200, {'tasks': []}))
        if path.startswith('/api/tasks/chat/') and path.endswith('/stop') and method == 'POST':
            return send(response(200, {'status': True}))
        if path.startswith('/api/tasks/stop/') and method == 'POST':
            return send(response(200, {'status': True}))
        if path.startswith('/api/tasks/chat/') and method == 'GET':
            return send(response(200, {'task_ids': []}))
        if path in ('/api/chat/completions', '/api/v1/chat/completions') and method == 'POST':
            try:
                data = json.loads(body)
            except ValueError:
                return send(response(400, {'detail': 'bad json'}))
            mid = data.get('id') if isinstance(data, dict) else None
            if mid in self.completion:
                status, answer = self.completion[mid]
                return send(response(status, answer))
            cid = (data.get('chat_id') if isinstance(data, dict) else None) or 'chat-created'
            return send(response(200, {'status': True, 'task_ids': [f'task-{mid}'], 'chat_id': cid}))
        if path == '/api/v1/chats/new' and method == 'POST':
            self.next_chat += 1
            cid = f'chat-new-{self.next_chat}'
            try:
                self.chats[cid] = json.loads(body).get('chat') or {}
            except ValueError:
                self.chats[cid] = {}
            messages = self.chats[cid].setdefault('history', {}).setdefault('messages', {})
            for mid in self.states:
                messages.setdefault(mid, {'id': mid, 'role': 'assistant', 'content': '', 'done': False})
            return send(response(200, {'id': cid}))
        if path.startswith('/api/v1/chats/'):
            rest = path[len('/api/v1/chats/'):]
            if '/messages/' in rest and rest.endswith('/event') and method == 'POST':
                return send(response(200, b'true'))
            cid = rest
            if method == 'GET':
                if cid not in self.chats:
                    return send(response(404, {'detail': 'not found'}))
                return send(response(200, self.chat_view(cid)))
            if method == 'POST':
                try:
                    self.chats[cid] = json.loads(body).get('chat')
                    for mid in list(self.states):
                        if mid in ((self.chats[cid] or {}).get('history') or {}).get('messages', {}):
                            self.states.pop(mid, None)
                except (ValueError, AttributeError):
                    return send(response(400, {'detail': 'bad'}))
                return send(response(200, {'id': cid}))
        if path.startswith('/api/v1/files/'):
            rest = path[len('/api/v1/files/'):]
            fid, _, tail = rest.partition('/')
            if fid not in self.files:
                return send(response(404, {'detail': 'no file'}))
            meta, content = self.files[fid]
            if tail == 'content':
                return send(response(200, content, meta['meta']['content_type']))
            return send(response(200, meta))
        if path.startswith('/api/v1/'):
            return send(response(404, {'detail': 'Not Found'}))
        return send(response(404, {'detail': 'Not Found'}))


class FakeOllama(Server):
    """Ollama: the routing model's chat stream and the diagnostics reads."""

    def __init__(self):
        self.route = {}   # marker text -> tool call dict (None: plain text answer)
        self.slow = {}    # marker text anywhere in a /api/chat body -> seconds before answering
        super().__init__()

    def handle(self, conn, head, body):
        method, target, headers = head_parts(head)
        path = target.split('?', 1)[0]
        send = conn.sendall
        if path == '/api/version':
            return send(response(200, {'version': '0.30.0'}))
        if path == '/api/tags':
            return send(response(200, {'models': [{'name': 'qwen3.5:9b', 'digest': 'a' * 64, 'size': 1}]}))
        if path == '/api/ps':
            return send(response(200, {'models': []}))
        if path == '/api/chat':
            for marker, seconds in list(self.slow.items()):
                if marker.encode() in body:
                    time.sleep(seconds)
            try:
                payload = json.loads(body)
                text = payload['messages'][-1]['content']
            except (ValueError, KeyError, IndexError, TypeError):
                text = ''
            call = None
            for marker, value in self.route.items():
                if marker in text:
                    call = value
            if call is None:
                call = {'function': {'name': 'reply', 'arguments': {'kind': 'answer'}}}
            lines = [{'model': payload.get('model'), 'message': {'role': 'assistant', 'content': '', 'tool_calls': [call]}, 'done': False},
                     {'model': payload.get('model'), 'message': {'role': 'assistant', 'content': ''}, 'done': True, 'done_reason': 'stop'}]
            data = b''.join(json.dumps(line).encode() + b'\n' for line in lines)
            return send(b'HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nTransfer-Encoding: chunked\r\n\r\n'
                        + f'{len(data):x}'.encode() + b'\r\n' + data + b'\r\n0\r\n\r\n')
        return send(response(404, {'error': 'not found'}))


# A whole developer job, scripted (S4 leak check, then http_diff's delivery scenarios) -----------

def program(n, revision=0):
    text = f'for i in range(1, 11):\n    print(f"{n} x {{i}} = {{{n} * i}}")\n'
    return text + (f'# revisione {revision}\n' if revision else '')


def table(n):
    return ''.join(f'{n} x {i} = {n * i}\n' for i in range(1, 11))


class JobOllama(FakeOllama):
    """FakeOllama plus a scripted developer job: brief, acceptance spec (one example, run by the
    host), actor turns (write main.py, python_check, run it, finish) and the review v2 steps. The
    actor's turn is the number of assistant messages already in the request, so every job starts
    from turn 1 with no shared state.

    `scripted` False answers exactly as FakeOllama. Switches, all off by default:
    - review_blocks: every review traces the requirement as not met, so it refuses; the actor
      revises main.py and finishes again, until the job delivers with the concerns (the third finish);
    - resident: model names /api/ps lists (the learned-skills writer runs only on a resident model);
    - writer: the learned-skills writer's draft (a call whose schema has 'action');
    - slow (FakeOllama's): a marker in a scripted chat body delays its answer too."""

    def __init__(self, scripted=True):
        self.chats = 0
        self.scripted = scripted
        self.review_blocks = False
        self.resident = []
        self.writer = None
        super().__init__()

    def reset_job(self):
        self.scripted, self.review_blocks, self.resident, self.writer = False, False, [], None

    def handle(self, conn, head, body):
        if not self.scripted:
            return super().handle(conn, head, body)
        path = head.split(b' ', 2)[1].split(b'?', 1)[0] if b' ' in head else b''
        if path == b'/api/show':
            data = json.dumps({'capabilities': ['completion', 'tools', 'thinking']}).encode()
            return conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '
                                + str(len(data)).encode() + b'\r\nConnection: close\r\n\r\n' + data)
        if path == b'/api/ps' and self.resident:
            return conn.sendall(response(200, {'models': [{'name': m, 'model': m} for m in self.resident]}))
        if path != b'/api/chat':
            return super().handle(conn, head, body)
        try:
            payload = json.loads(body)
        except ValueError:
            return super().handle(conn, head, body)
        tools = {(t.get('function') or {}).get('name') for t in payload.get('tools') or []}
        self.chats += 1
        if payload.get('format') is not None:
            message = {'role': 'assistant', 'content': json.dumps(self.structured(payload), ensure_ascii=False)}
        elif 'finish' in tools and 'write_file' in tools:
            message = {'role': 'assistant', 'content': '', 'tool_calls': self.actor(payload)}
        else:
            return super().handle(conn, head, body)
        for marker, seconds in list(self.slow.items()):
            if marker.encode() in body:
                time.sleep(seconds)
        model = payload.get('model')
        lines = [{'model': model, 'message': message, 'done': False},
                 {'model': model, 'message': {'role': 'assistant', 'content': ''}, 'done': True, 'done_reason': 'stop',
                  'total_duration': 2_000_000_000, 'prompt_eval_count': 1000, 'eval_count': 200,
                  'eval_duration': 1_000_000_000}]
        data = b''.join(json.dumps(line, ensure_ascii=False).encode() + b'\n' for line in lines)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nTransfer-Encoding: chunked\r\n\r\n'
                     + f'{len(data):x}'.encode() + b'\r\n' + data + b'\r\n0\r\n\r\n')

    @staticmethod
    def number(payload):
        found = re.findall(r'tabellina del (\d+)', json.dumps(payload['messages'], ensure_ascii=False))
        return int(found[0]) if found else 7

    def structured(self, payload):
        keys = set((payload['format'] or {}).get('properties', {}))
        if 'action' in keys and self.writer is not None:
            return self.writer
        n = self.number(payload)
        if {'goal', 'requirements'} <= keys:
            return {'goal': f'Print the multiplication table of {n}.', 'requirements': [f'Print {n} x 1 to {n} x 10.'],
                    'interfaces': [], 'constraints': ['Standard library only.'], 'acceptance': [], 'open_questions': []}
        if 'applicable' in keys:
            return {'applicable': True, 'command': ['python3', 'main.py'], 'oracle': '',
                    'examples': [{'args': [], 'stdin': '', 'stdout': table(n), 'exit_code': 0}]}
        if keys == {'requirements'}:
            return {'requirements': [{'requirement': f'The program prints the table of {n}.',
                                      'expected': f'Ten lines, {n} x 1 to {n} x 10.'}]}
        if 'traces' in keys:
            if self.review_blocks:
                return {'traces': [{'number': 1, 'actual': 'The loop stops before the tenth line.', 'status': 'not_met',
                                    'quote': program(n).splitlines()[0].strip()}], 'defects': []}
            return {'traces': [{'number': 1, 'actual': 'The loop prints the ten lines.', 'status': 'met',
                                'quote': program(n).splitlines()[1].strip()}], 'defects': []}
        if 'difference_found' in keys:
            return {'difference_found': False, 'difference': '', 'quote': ''}
        if 'verdicts' in keys:
            return {'verdicts': []}
        return {}

    def actor(self, payload):
        turn = 1 + sum(1 for m in payload['messages'] if m.get('role') == 'assistant')
        n = self.number(payload)

        def write(revision=0):
            return [{'function': {'name': 'write_file', 'arguments': {'path': 'main.py', 'content': program(n, revision)}}}]
        finish = [{'function': {'name': 'finish', 'arguments': {'summary': f'Wrote main.py, it prints the table of {n}.'}}}]
        steps = [write(),
                 [{'function': {'name': 'run_check', 'arguments': {'profile': 'python_check', 'path': 'main.py'}}}],
                 [{'function': {'name': 'run_command', 'arguments': {'command': 'python3 main.py', 'stdin': ''}}}]]
        if self.review_blocks:
            # Each refusal is answered with a changed source (an unchanged one gets review_no_progress).
            steps += [finish, write(1), finish, write(2)]
        if turn <= len(steps):
            return steps[turn - 1]
        return finish


class StoreWebUI(FakeWebUI):
    """FakeWebUI plus file storage: the job's archive upload (POST /api/v1/files/) and its read-back.
    `store` False answers exactly as FakeWebUI."""

    def __init__(self, store=True):
        self.uploads = 0
        self.store = store
        super().__init__()

    def reset(self):
        super().reset()
        self.uploads, self.store = 0, False

    def handle(self, conn, head, body):
        target = head.split(b' ', 2)[1] if b' ' in head else b''
        if self.store and head.startswith(b'POST ') and target.split(b'?', 1)[0] == b'/api/v1/files/':
            part = body.split(b'\r\n\r\n', 1)[1] if b'\r\n\r\n' in body else b''
            content = part[:part.rfind(b'\r\n--')] if b'\r\n--' in part else part
            self.uploads += 1
            fid = f'upload-{self.uploads}'
            meta = {'id': fid, 'filename': 'progetto.zip', 'meta': {'size': len(content), 'content_type': 'application/zip'}}
            self.files[fid] = (meta, content)
            data = json.dumps(meta).encode()
            return conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '
                                + str(len(data)).encode() + b'\r\nConnection: close\r\n\r\n' + data)
        return super().handle(conn, head, body)
