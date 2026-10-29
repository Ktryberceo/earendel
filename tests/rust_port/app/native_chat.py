"""Send one chat message to an isolated stack (isolated_stack.py) the way the native app's chat
does: the saved chat holds the turn, the request carries only the current message, its
`user_message` with `parentId`, the window header; then wait for the reply saved in the chat.

    <python3> -B tests/rust_port/app/native_chat.py <scratch> new|<chat_id> <text> [--file <path>] [--model M]

Prints one JSON line: chat_id, route (from the host's diagnostics when present), the reply text and
its files, and the project folders that changed under the isolated HOME.
"""
import json
import mimetypes
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HEAVY = 'qwen3.6:35b-coding'
LIMIT_S = 75 * 60


def load(scratch):
    return json.loads((Path(scratch) / 'stack.json').read_text())


def call(state, method, path, body=None, raw=None, headers=None, timeout=60):
    url = f"http://127.0.0.1:{state['host_port']}{path}"
    sent = {'authorization': f"Bearer {state['token']}", 'x-earendel-window': state['window']}
    if body is not None:
        raw = json.dumps(body).encode()
        sent['content-type'] = 'application/json'
    sent.update(headers or {})
    req = urllib.request.Request(url, data=raw, headers=sent, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        payload, status = e.read(), e.code
    try:
        return status, json.loads(payload or b'null')
    except ValueError:
        return status, payload[:2000].decode(errors='replace')


def upload(state, path):
    boundary = 'iso' + uuid.uuid4().hex
    data = Path(path).read_bytes()
    kind = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{Path(path).name}"\r\n'
           f'Content-Type: {kind}\r\n\r\n').encode() + data + f'\r\n--{boundary}--\r\n'.encode()
    status, stored = call(state, 'POST', '/api/v1/files/?process=false', raw=raw,
                          headers={'content-type': f'multipart/form-data; boundary={boundary}'})
    assert status == 200, (status, stored)
    return {'type': 'file', 'file': stored, 'id': stored['id'], 'url': f"/api/v1/files/{stored['id']}",
            'name': Path(path).name, 'status': 'uploaded', 'size': len(data), 'itemId': str(uuid.uuid4())}


def projects(state):
    base = Path(state['home']) / 'Library/Application Support/Earendel/Projects'
    found = {}
    for folder in base.glob('*/progetto-*'):
        files = sorted(p for p in folder.rglob('*') if p.is_file() and '.earendel' not in p.parts and 'build' not in p.relative_to(folder).parts)
        found[folder.name] = {str(p.relative_to(folder)): p.stat().st_mtime for p in files}
    return found


def send(scratch, chat, text, file=None, model=HEAVY):
    state = load(scratch)
    user_id, reply_id = str(uuid.uuid4()), str(uuid.uuid4())
    files = [upload(state, file)] if file else []
    now = int(time.time())
    user = {'id': user_id, 'parentId': None, 'childrenIds': [reply_id], 'role': 'user', 'content': text,
            'files': files, 'timestamp': now, 'models': [model]}
    reply = {'id': reply_id, 'parentId': user_id, 'childrenIds': [], 'role': 'assistant', 'content': '',
             'model': model, 'modelName': model, 'timestamp': now, 'done': False}
    if chat == 'new':
        history = {'messages': {user_id: user, reply_id: reply}, 'currentId': reply_id}
        status, made = call(state, 'POST', '/api/v1/chats/new', {'chat': {'title': 'Nuova chat', 'models': [model],
                            'history': history, 'messages': [user, reply], 'files': files}})
        assert status == 200, (status, made)
        chat = made['id']
    else:
        status, saved = call(state, 'GET', f'/api/v1/chats/{chat}')
        assert status == 200, (status, saved)
        body = saved['chat']
        parent = body['history']['currentId']
        user['parentId'] = parent
        body['history']['messages'][parent].setdefault('childrenIds', []).append(user_id)
        body['history']['messages'][user_id] = user
        body['history']['messages'][reply_id] = reply
        body['history']['currentId'] = reply_id
        body['messages'] = body.get('messages', []) + [user, reply]
        status, _ = call(state, 'POST', f'/api/v1/chats/{chat}', {'chat': body})
        assert status == 200, status
    before = projects(state)
    started = time.monotonic()
    request = {'stream': True, 'model': model, 'messages': [{'role': 'user', 'content': text}],
               'chat_id': chat, 'id': reply_id, 'session_id': uuid.uuid4().hex, 'files': files,
               'user_message': {k: user[k] for k in ('id', 'parentId', 'role', 'content', 'files', 'timestamp', 'models')},
               'params': {}, 'features': {}, 'background_tasks': {}}
    status, answer = call(state, 'POST', '/api/chat/completions', request, timeout=LIMIT_S)
    content, attached = '', []
    while time.monotonic() - started < LIMIT_S:
        status_chat, saved = call(state, 'GET', f'/api/v1/chats/{chat}')
        message = saved['chat']['history']['messages'].get(reply_id, {}) if status_chat == 200 else {}
        content = message.get('content') or ''
        attached = [f.get('name') for f in message.get('files') or []]
        if message.get('done') and content and not content.startswith('Prepar'):
            break
        time.sleep(5)
    after = projects(state)
    changed = {name: sorted(f for f, t in files_.items() if before.get(name, {}).get(f) != t)
               for name, files_ in after.items() if files_ != before.get(name)}
    result = {'chat_id': chat, 'seconds': round(time.monotonic() - started), 'completion_status': status,
              'completion': answer if isinstance(answer, dict) else str(answer)[:300], 'reply': content[-3000:],
              'files': attached, 'projects_changed': changed}
    print(json.dumps(result, ensure_ascii=False))
    return result


if __name__ == '__main__':
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    args = sys.argv[1:]
    file = args[args.index('--file') + 1] if '--file' in args else None
    model = args[args.index('--model') + 1] if '--model' in args else HEAVY
    send(args[0], args[1], args[2], file, model)
