"""A scripted fake Ollama for the review benchmark parity proof (no GPU, never the real engine).

Serves POST /api/chat (streamed, chunked NDJSON as Ollama sends it) on a free loopback port and
logs every request (method, path, raw head, raw body) as one JSON line, so two runs can be
compared byte for byte. Only the review v2 steps are answered, recognised by their schema
(`format`): extract, trace, difference search, judge.

Every answer is drawn from a random generator seeded by the request body and how many times that
exact body was seen before (`reset` clears the counts): the same request gets the same answer on
both hosts, a repeated review gets new answers (as a model's repeat may), and a host that sends a
different request gets a different review. The draws cover the reviewer's paths: accept and
reject; partial traces (the retry); quotes found in the source and not; defects; judged, unjudged
and judge-says-met claims; claims naming a test the host saw pass; and the failures the
generation handles (done_reason "length", invalid JSON, a schema-invalid answer, an upstream
error, a thinking call that hits its cap and falls back).
"""
import hashlib
import json
import random
import re
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler

REAL_PORT = 11434
WORDS = ('window', 'grid', 'colour', 'reset', 'neural', 'map', 'weights', 'train', 'epoch', 'loss', 'button', 'csv',
         'header', 'column', 'sum', 'mean', 'error', 'exit', 'code', 'input', 'file', 'output', 'stdin', 'test')
NUMBERED = re.compile(r'^(\d+)\. ', re.M)
TEST_NAME = re.compile(r'\btest_\w+|\btests::\w+')


def _text(rng, low, high):
    return ' '.join(rng.choice(WORDS) for _ in range(rng.randint(low, high)))


def _lines(messages):
    text = '\n'.join(str(m.get('content', '')) for m in messages if m.get('role') == 'user')
    return text, [line.strip() for line in text.splitlines() if 12 <= len(line.strip()) <= 300]


class Script:
    def __init__(self):
        self.lock = threading.Lock()
        self.seen = {}

    def reset(self):
        with self.lock:
            self.seen = {}

    def rng(self, body):
        digest = hashlib.sha256(body).hexdigest()
        with self.lock:
            count = self.seen.get(digest, 0)
            self.seen[digest] = count + 1
        return random.Random(f'{digest}:{count}')

    def quote(self, rng, lines):
        roll = rng.random()
        if lines and roll < 0.7:
            return rng.choice(lines)[:400]
        return '' if roll < 0.85 else _text(rng, 3, 8)

    def answer(self, request, rng):
        """(content, thinking, done_reason) or ('error', message)."""
        keys = set(request['format'].get('properties', {}))
        text, lines = _lines(request['messages'])
        tests = TEST_NAME.findall(text)
        roll = rng.random()
        if request.get('think') and roll < 0.25:
            return 'length', ''
        if roll < 0.03:
            return 'length', ''
        if roll < 0.05:
            return 'content', '{"requirements": ['
        if roll < 0.06:
            return 'error', 'model runner has unexpectedly stopped'
        if 'requirements' in keys:
            value = {'requirements': [{'requirement': _text(rng, 2, 8), 'expected': _text(rng, 3, 12)}
                                      for _ in range(rng.randint(1, 6))]}
        elif 'traces' in keys:
            count = max([int(n) for n in NUMBERED.findall(text)] or [1])
            numbers = list(range(1, count + 1))
            if rng.random() < 0.15:
                numbers = numbers[:max(1, count // 3)]
            weights = (0.75, 0.12, 0.13)
            value = {'traces': [{'number': n, 'actual': _text(rng, 2, 10),
                                 'status': rng.choices(('met', 'partial', 'not_met'), weights)[0],
                                 'quote': self.quote(rng, lines)} for n in numbers],
                     'defects': [{'description': _text(rng, 3, 9), 'quote': self.quote(rng, lines)}
                                 for _ in range(rng.choice((0, 0, 0, 1, 2)))]}
        elif 'difference_found' in keys:
            found = rng.random() < 0.2
            detail = _text(rng, 3, 12) + (f' {rng.choice(tests)} fails' if found and tests and rng.random() < 0.3 else '')
            value = {'difference_found': found, 'difference': detail if found else '',
                     'quote': self.quote(rng, lines) if found else ''}
        elif 'verdicts' in keys:
            claims = max([int(n) for n in NUMBERED.findall(text.split('Return only')[0])] or [1])
            numbers = [n for n in range(1, claims + 1) if rng.random() < 0.9]
            if numbers and rng.random() < 0.1:
                numbers.append(numbers[0])
            value = {'verdicts': [{'claim': n, 'real': rng.random() < 0.6, 'material': rng.random() < 0.7,
                                   'explanation': _text(rng, 3, 15) + (f' {rng.choice(tests)} would fail'
                                                                        if tests and rng.random() < 0.1 else ''),
                                   'code_meets_request': rng.random() < 0.3} for n in numbers]}
        else:
            value = {}
        if roll < 0.08:
            value = {**value, 'extra': True}
        return 'content', json.dumps(value, ensure_ascii=False)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def _record(self, body):
        head = self.requestline + '\r\n' + ''.join(f'{k}: {v}\r\n' for k, v in self.headers.items())
        entry = {'method': self.command, 'path': self.path, 'head': head,
                 'body': body.decode('utf-8', 'surrogateescape') if body else ''}
        with self.server.log_lock:
            with open(self.server.log_path, 'a', encoding='utf-8', errors='surrogateescape') as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + '\n')

    def _send_json(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def do_GET(self):  # noqa: N802
        self._record(b'')
        self._send_json({'error': 'not found'}, 404)

    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        self._record(body)
        if self.path != '/api/chat':
            return self._send_json({'error': 'not found'}, 404)
        request = json.loads(body)
        if request.get('format') is None:
            return self._send_json({'error': 'the review fake answers structured steps only'}, 400)
        rng = self.server.script.rng(body)
        kind, content = self.server.script.answer(request, rng)
        model = request['model']
        frames = []
        if request.get('think'):
            frames.append({'model': model, 'created_at': '2026-10-25T00:00:00Z',
                           'message': {'role': 'assistant', 'content': '', 'thinking': _text(rng, 5, 30)}, 'done': False})
        if kind == 'error':
            frames.append({'error': content})
        else:
            if content:
                frames.append({'model': model, 'created_at': '2026-10-25T00:00:01Z',
                               'message': {'role': 'assistant', 'content': content}, 'done': False})
            frames.append({'model': model, 'created_at': '2026-10-25T00:00:02Z',
                           'message': {'role': 'assistant', 'content': ''}, 'done': True,
                           'done_reason': 'length' if kind == 'length' else 'stop', 'total_duration': 2_000_000_000,
                           'load_duration': 1_000_000, 'prompt_eval_count': 1000, 'prompt_eval_duration': 500_000_000,
                           'eval_count': 200, 'eval_duration': 1_000_000_000})
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-ndjson')
        self.send_header('Transfer-Encoding', 'chunked')
        self.send_header('Connection', 'close')
        self.end_headers()
        for frame in frames:
            # frame_delay > 0 keeps the client mid-stream for a while (callback regression).
            time.sleep(self.server.frame_delay)
            data = (json.dumps(frame, ensure_ascii=False) + '\n').encode()
            self.wfile.write(f'{len(data):x}\r\n'.encode() + data + b'\r\n')
            self.wfile.flush()
        self.wfile.write(b'0\r\n\r\n')
        self.close_connection = True


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(log_path):
    """Start the fake in a thread; `server.server_address[1]` is its port, `server.script.reset()`
    clears the answer counts, `server.log_path` may be changed between runs, `server.frame_delay`
    (seconds before each streamed frame) slows the answers."""
    server = Server(('127.0.0.1', 0), Handler)
    if server.server_address[1] == REAL_PORT:
        server.server_close()
        raise SystemExit('refusing to serve on 11434 (the real Ollama port)')
    server.script, server.log_path, server.log_lock = Script(), str(log_path), threading.Lock()
    server.frame_delay = 0
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
