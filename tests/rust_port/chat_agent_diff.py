"""Differential: chat_agent in Python vs its Rust port (host/crates/host/src/chat_agent.rs).

    cd tests && <python3.12> -B rust_port/chat_agent_diff.py [--seed 20261025] [--variants 6]

Every request of bench/routing/*.json (attachments become chat files) goes through
`route_request` with the real transport on both sides (urllib `_stream` in Python, OllamaHttp in
Rust) against one scripted fake Ollama on a free local port: tool calls of every kind with
random and hostile arguments, text answers short and long, truncation (and the retry without
thinking for Light), error frames, non-dict chunks, invalid JSON and undecodable lines, HTTP
errors, chunked, sized and close-delimited bodies and a connection cut mid-chunk. Bodies vary
the chat model, project mode, Open WebUI history and the native app's history, and follow-ups
of earlier requests, so the route memo, the project note and the attachment note are exercised.

Compared after every call: the route or the exception (type and message), the body's route, the
route memo (`developer_intent._ROUTES`), the routes file bytes and the exact request bytes the
fake received (one request or two). Normalised: `elapsed_ms` and the fake's port in Host.
Also: `_action_from_call` and `first_action` on fuzzed chunk streams through Python fakes.
Never contacts Ollama's port.
"""
import argparse
import collections
import copy
import json
import os
from pathlib import Path
import random
import socket
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
os.environ.pop('EARENDEL_AGENT_OFF', None)
import shim  # noqa: E402
from ported import PORTED  # noqa: E402
import chat_agent as agent  # noqa: E402
import developer_intent as di  # noqa: E402

SPEC = PORTED['chat_agent']
RUST = {name: shim._proxy(agent, name, getattr(agent, name), SPEC) for name in SPEC['functions']}
PY = {name: getattr(agent, name) for name in SPEC['functions']}
SETS = ['requests.json', 'heldout-h1.json', 'heldout-h1-en.json', 'tuning.json', 'commands-c1.json',
        'attachments-a1.json', 'native-app-sample.json']


class FakeOllama:
    """Answers each connection with the next scripted reply and records the request bytes."""

    def __init__(self):
        self.server = socket.socket()
        self.server.bind(('127.0.0.1', 0))
        self.server.listen(16)
        self.port = self.server.getsockname()[1]
        self.script, self.requests, self.lock = [], [], threading.Lock()
        threading.Thread(target=self.serve, daemon=True).start()

    def load(self, replies):
        with self.lock:
            self.script, self.requests = list(replies), []

    def serve(self):
        while True:
            client, _ = self.server.accept()
            threading.Thread(target=self.answer, args=(client,), daemon=True).start()

    def answer(self, client):
        try:
            data = b''
            while b'\r\n\r\n' not in data:
                piece = client.recv(65536)
                if not piece:
                    return
                data += piece
            head, body = data.split(b'\r\n\r\n', 1)
            size = int(next(l.split(b':', 1)[1] for l in head.split(b'\r\n') if l.lower().startswith(b'content-length:')))
            while len(body) < size:
                body += client.recv(65536)
            with self.lock:
                self.requests.append(head.replace(f':{self.port}'.encode(), b':PORT') + b'\r\n\r\n' + body)
                reply = self.script.pop(0) if self.script else ('raw', b'HTTP/1.1 500 Internal Server Error\r\nContent-Length: 0\r\n\r\n')
            kind, payload = reply
            if kind == 'raw':
                client.sendall(payload)
            elif kind in ('chunked', 'sized', 'close', 'cut'):
                lines = [p if isinstance(p, bytes) else json.dumps(p).encode() + b'\n' for p in payload]
                if kind == 'chunked' or kind == 'cut':
                    out = b'HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nTransfer-Encoding: chunked\r\n\r\n'
                    for line in lines:
                        out += b'%x\r\n' % len(line) + line + b'\r\n'
                    out += b'0\r\n\r\n' if kind == 'chunked' else b'40\r\n{"mess'
                elif kind == 'sized':
                    joined = b''.join(lines)
                    out = b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n' % len(joined) + joined
                else:
                    out = b'HTTP/1.0 200 OK\r\n\r\n' + b''.join(lines)
                try:
                    client.sendall(out)
                except OSError:
                    pass
        except OSError:
            pass
        finally:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            client.close()


def call(name, **arguments):
    return [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': name, 'arguments': arguments}}]}},
            {'message': {'content': ''}, 'done': True}]


def text_chunks(reply, size=8):
    return [{'message': {'content': reply[i:i + size]}} for i in range(0, len(reply), size)] + [
        {'message': {'content': ''}, 'done': True}]


WORDS = ['Rust', 'python', 'NODE', ' ', '', 'è', '🙂', 'x' * 400, '.PDF', 'csv', 'exe', 'İ', 'unknown', None, 3, True]


def scripted(rng, item, model):
    """Replies for one request: one or two (retry) connections."""
    expected = item.get('expected') or {}
    choice = rng.randrange(16)
    framing = rng.choice(['chunked', 'chunked', 'sized', 'close'])
    word = lambda: rng.choice(WORDS)  # noqa: E731
    if choice == 0:
        chunks = call('start_project', task=item['text'][:rng.randrange(1, 400)], runtime=expected.get('runtime') or word(),
                      graphical=expected.get('graphical') if rng.random() < 0.7 else word(),
                      save_to_desktop=expected.get('desktop') if rng.random() < 0.7 else word())
    elif choice == 1:
        chunks = call('run_command', command=rng.choice(['ffmpeg -i in/a.mov out/a.mp4', '  ', 'x' * 2500, word()]))
    elif choice == 2:
        chunks = call('create_file', format=word() if rng.random() < 0.5 else rng.choice(['.PDF', ' md ', 'xlsx', '..csv']))
    elif choice == 3:
        chunks = call('reply', kind=rng.choice(['question', 'answer', None, 'Question']))
    elif choice == 4:
        chunks = text_chunks(rng.choice(['Ciao!', 'Certo, ' * 40, '   ', '\n']), rng.randrange(1, 20))
    elif choice == 5:
        chunks = [{'message': {'thinking': 'x'}}, {'message': {'content': ''}, 'done': True, 'done_reason': 'length'}]
        replies = [(framing, chunks)]
        if model == 'qwen3.5:9b':
            replies.append((framing, call('start_project', task='t', runtime='node', graphical=False, save_to_desktop=False)))
        return replies
    elif choice == 6:
        chunks = [{'error': 'model not found'}]
    elif choice == 7:
        chunks = [{'message': {'content': ''}, 'done': True}]
    elif choice == 8:
        chunks = [{'message': {'tool_calls': [{'function': {'name': 'start_project', 'arguments': '{"runtime": "rust", "task": "x"'}}]}},
                  {'message': {'tool_calls': [{'function': {'name': 'create_file', 'arguments': '{"format": "md"}'}}]}}]
    elif choice == 9:
        chunks = [b'not json\n', {'message': {'content': 'x'}}]
    elif choice == 10:
        chunks = [b'\xff\xfe\n']
    elif choice == 11:
        return [('raw', rng.choice([b'HTTP/1.1 500 Internal Server Error\r\nContent-Length: 0\r\n\r\n',
                                   b'HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\n\r\n{}',
                                   b'HTTP/1.1 503 Gateway timed out\r\nContent-Length: 0\r\n\r\n']))]
    elif choice == 12:
        return [('cut', [{'message': {'content': 'Ci'}}])]
    elif choice == 13:
        chunks = [{'message': {'tool_calls': [{'function': {'name': 'unknown_tool'}}]}}, {'message': {'content': 'ok'}, 'done': True}]
    elif choice == 14:
        chunks = [{'message': {'content': 'a'}}, [1, 2], {'done': True}]
    else:
        chunks = [{'message': {'content': ''}}, b'\n', b'   \r\n', {'message': {'content': 'Sì. ' * 50}}, {'done': True}]
    return [(framing, chunks)]


def body_for(rng, item, previous):
    model = rng.choice(agent.CHAT_MODELS + ('unknown', None))
    files = [{'type': 'file', 'id': f'f{i}', 'name': name} for i, name in enumerate(item.get('attachments') or [])]
    shape = rng.randrange(4)
    history = None
    if shape == 0:
        body = {'user_message': item['text'], 'model': model}
    elif shape == 1:
        body = {'user_message': {'id': 'u1', 'content': item['text'], 'files': files}, 'model': model}
    elif shape == 2:
        body = {'messages': [{'role': 'user', 'content': previous}, {'role': 'assistant', 'content': 'Fatto.'},
                             {'role': 'user', 'content': item['text']}], 'model': model, 'files': files}
    else:
        body = {'user_message': {'id': 'u2', 'role': 'user', 'content': item['text'], 'parentId': 'a1'}, 'messages': [],
                'model': model}
        history = [{'role': 'user', 'content': previous}, {'role': 'assistant', 'content': 'Progetto verificato.'}]
    if rng.random() < 0.1:
        body[agent.ROUTE_KEY] = {'route': 'develop', 'source': 'model', 'text_sha256': agent.text_sha256(item['text'])}
    return body, history, agent.agent_model(body)


def outcome(function, *args, **kwargs):
    try:
        return ('ok', function(*args, **kwargs))
    except Exception as error:  # noqa: BLE001 - compared
        return ('raise', type(error).__name__, str(error))


def strip_elapsed(value):
    if isinstance(value, dict):
        return {k: strip_elapsed(v) for k, v in value.items() if k != 'elapsed_ms'}
    if isinstance(value, list):
        return [strip_elapsed(v) for v in value]
    if isinstance(value, tuple):
        return tuple(strip_elapsed(v) for v in value)
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seed', type=int, default=20261025)
    parser.add_argument('--variants', type=int, default=6)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    fake = FakeOllama()
    agent.OLLAMA_URL = f'http://127.0.0.1:{fake.port}'
    folder = tempfile.TemporaryDirectory()
    routes_file = Path(folder.name) / '.earendel-routes.json'
    agent.ROUTES_FILE = routes_file
    cases = differences = 0
    tally = collections.Counter()

    def report(kind, detail, py, rs):
        nonlocal differences
        differences += 1
        if differences <= 12:
            print('DIFF', kind, detail[:160], '\n  py', repr(py)[:600], '\n  rs', repr(rs)[:600])

    items = [item for name in SETS for item in json.loads((ROOT / 'bench/routing' / name).read_text())['requests']]
    previous = ''
    started = time.monotonic()
    for variant in range(args.variants):
        for item in items:
            body, history, model = body_for(rng, item, previous)
            replies = scripted(rng, item, model)
            project = rng.random() < 0.15
            before = copy.deepcopy(di._ROUTES)
            file_before = routes_file.read_bytes() if routes_file.exists() else None
            results = {}
            for side, functions in (('py', PY), ('rs', RUST)):
                di._ROUTES.clear()
                di._ROUTES.update(copy.deepcopy(before))
                if file_before is None:
                    routes_file.unlink(missing_ok=True)
                else:
                    routes_file.write_bytes(file_before)
                fake.load(replies)
                local = copy.deepcopy(body)
                got = outcome(functions['route_request'], local, project_mode=project, history=copy.deepcopy(history))
                time.sleep(0.002)
                results[side] = (strip_elapsed(got), strip_elapsed(local), copy.deepcopy(di._ROUTES),
                                 routes_file.read_bytes() if routes_file.exists() else None, list(fake.requests))
            cases += 1
            got_py = results['py'][0]
            tally[got_py[1] if got_py[0] == 'raise' else (got_py[1] or {}).get('unavailable_reason') or (got_py[1] or {}).get('route')
                  if isinstance(got_py[1], dict) or got_py[1] is None else 'other'] += 1
            tally['http requests'] += len(results['py'][4])
            labels = ('route', 'body', 'routes', 'routes file', 'request bytes')
            for label, py, rs in zip(labels, results['py'], results['rs']):
                if label == 'routes':
                    py, rs = strip_elapsed(py), strip_elapsed(rs)
                if py != rs:
                    report(label, item['text'], py, rs)
            di._ROUTES.clear()
            di._ROUTES.update(copy.deepcopy(results['py'][2]))
            previous = item['text']
    print(f'route_request: {cases} cases, {differences} differences ({time.monotonic() - started:.0f} s)')
    print('  outcomes:', dict(tally))

    # first_action through Python stream fakes, and _action_from_call, on fuzzed chunks.
    pieces = [None, 0, 1, '', 'x', [], {}, [1], {'a': 1}, 'start_project', '{"task": 5}', '{bad', '[1]', True, 2.5]
    total_before = differences
    fuzz = 0
    for _ in range(4000):
        def value():
            return rng.choice(pieces)

        def piece():
            shape = rng.randrange(6)
            if shape == 0:
                return {'function': {'name': rng.choice(['start_project', 'run_command', 'reply', 'create_file', value()]),
                                     'arguments': rng.choice([value(), {'task': value(), 'runtime': value(), 'graphical': value(),
                                                                         'save_to_desktop': value(), 'command': value(),
                                                                         'kind': value(), 'format': value()}])}}
            if shape == 1:
                return value()
            return {'function': value()} if shape == 2 else {'function': {'name': value(), 'arguments': value()}}
        fuzz += 1
        candidate = piece()
        py, rs = outcome(PY['_action_from_call'], copy.deepcopy(candidate)), outcome(RUST['_action_from_call'], copy.deepcopy(candidate))
        if py != rs:
            report('_action_from_call', repr(candidate), py, rs)
        chunks = []
        for _ in range(rng.randrange(1, 5)):
            chunk = rng.choice([{'message': {'content': value()}}, {'message': {'tool_calls': rng.choice([[piece()], value()])}},
                                {'message': value()}, value(), {'error': value()}, {'done': value(), 'done_reason': rng.choice(['length', None])},
                                {'message': {'content': 'abc ' * rng.randrange(60)}, 'done': value()}])
            chunks.append(chunk)
        error = rng.choice([None, None, None, TimeoutError('timed out'), OSError('refused'), ValueError('bad'), KeyError('k')])
        model = rng.choice(['qwen3.5:9b', 'qwen3.8:27b', 7])

        def stream(payload, timeout, chunks=chunks, error=error):
            if error is not None and rng.random() < 0.5:
                raise error
            yield from copy.deepcopy(chunks)
            if error is not None:
                raise error
        state = rng.getstate()
        py = outcome(PY['first_action'], [{'role': 'user', 'content': 'x'}], model=model, project_mode=rng.random() < 0.3, stream=stream)
        rng.setstate(state)
        rs = outcome(RUST['first_action'], [{'role': 'user', 'content': 'x'}], model=model, project_mode=rng.random() < 0.3, stream=stream)
        if py != rs:
            report('first_action', repr(chunks)[:160], py, rs)
    print(f'_action_from_call/first_action fuzz: {fuzz} cases, {differences - total_before} differences')
    folder.cleanup()
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
