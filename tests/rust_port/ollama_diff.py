"""Differential: the developer job's model transport in Python vs its Rust port.

    cd tests && python3 rust_port/ollama_diff.py [--cases 5000] [--seed 20261025]

One scripted fake Ollama (a local asyncio server on a free port) answers both implementations
of `developer_tools.chat_turn`, `developer_jobs.generate_plan` and
`developer_tools.thinking_supported` with the same bytes: random fragment boundaries,
Content-Length, chunked and close-delimited bodies, malformed heads, chunks and frames, oversize
bodies and lines, error frames after HTTP 200, model mismatch, missing `done`, think budgets,
slow and stalled streams with timeouts, connections closed mid-chunk, live-view and progress
callbacks (one that raises). Compared: the result or the exception (class, message, `metrics`
without timings but with their presence, `plan_error`, `response_value`), the callback calls,
the `_THINKS` cache and the request bytes the fake received.

Normalised: the two LimitOverrunError messages of `readline` (which one Python raises depends
on how much it had buffered), the urllib User-Agent version (Rust sends the shipped 3.12's) and
RecursionError messages (3.15 words them differently). Never contacts Ollama's port.
"""
import argparse
import asyncio
import json
from pathlib import Path
import random
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import bridge  # noqa: E402,F401
import shim  # noqa: E402
from ported import PORTED  # noqa: E402
import developer_jobs as jobs  # noqa: E402
import developer_tools as tools  # noqa: E402

MODEL = 'diff-model'
MAX = jobs.MAX_PLAN_BYTES
PYTHON = {'chat': tools.chat_turn, 'plan': jobs.generate_plan, 'show': tools.thinking_supported}
RUST = {'chat': shim._proxy(tools, 'chat_turn', tools.chat_turn, PORTED['ollama_tools']),
        'plan': shim._proxy(jobs, 'generate_plan', jobs.generate_plan, PORTED['ollama_jobs']),
        'show': shim._proxy(tools, 'thinking_supported', tools.thinking_supported, PORTED['ollama_tools'])}
LIMIT_MESSAGES = {'Separator is found, but chunk is longer than limit', 'Separator is not found, and chunk exceed the limit'}
TIMINGS = ('firstcontent_ms', 'lastcontent_ms', 'elapsed_ms')
UA = b'Python-urllib/%d.%d' % sys.version_info[:2]


class Fake:
    """Serves one scripted reply per connection and records the request bytes."""

    def __init__(self):
        self.script, self.requests, self.active = [], [], 0
        self.idle = asyncio.Event()
        self.idle.set()

    async def start(self):
        self.server = await asyncio.start_server(self.handle, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def handle(self, reader, writer):
        self.active += 1
        self.idle.clear()
        try:
            head = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 10)
            size = int(next(line.split(b':', 1)[1] for line in head.split(b'\r\n')
                            if line.lower().startswith(b'content-length:')))
            self.requests.append(head + await asyncio.wait_for(reader.readexactly(size), 10))
            for action, value in self.script:
                if action == 'send':
                    writer.write(value)
                    await writer.drain()
                elif action == 'sleep':
                    await asyncio.sleep(value)
                elif action == 'stall':
                    await reader.read()
        except (ConnectionError, asyncio.IncompleteReadError, TimeoutError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            self.active -= 1
            if not self.active:
                self.idle.set()


# ---- scripted replies ----------------------------------------------------------------------------

TEXTS = ['', ' ', 'ok ', 'caffè 🐍', '中文', 'line\nbreak', '\t', 'x' * 300, '{"files":', ' ', 'é' * 40]


def frame(rng, done=False, **extra):
    message = {'role': 'assistant'}
    if rng.random() < 0.9:
        message['content'] = rng.choice(TEXTS)
    if rng.random() < 0.4:
        message['thinking'] = rng.choice(TEXTS)
    value = {'model': MODEL, 'created_at': '2026-10-25T00:00:00Z', 'message': message, 'done': done}
    value.update(extra)
    return value


def dumps(value):
    return json.dumps(value, ensure_ascii=rng_ascii[0]).encode()


rng_ascii = [False]

# Raw NDJSON lines that break one rule each (bytes, so json.dumps cannot tidy them).
BAD_LINES = [
    b'{bad json}', b'[1, 2]', b'42', b'"text"', b'null',
    b'{"model": "diff-model", "done": "true", "message": {"content": "x"}}',
    b'{"model": "other-model", "done": false, "message": {"content": "x"}}',
    b'{"model": "diff-model", "done": false}',
    b'{"model": "diff-model", "done": false, "message": "x"}',
    b'{"model": "diff-model", "done": false, "message": {"content": 1}}',
    b'{"model": "diff-model", "done": false, "message": {"content": null}}',
    b'{"model": "diff-model", "done": false, "message": {"thinking": []}}',
    b'{"model": "diff-model", "done": false, "message": {"tool_calls": {"a": 1}}}',
    b'{"model": "diff-model", "done": false, "message": {"tool_calls": "call"}}',
    b'{"model": "diff-model", "done": false, "message": {"tool_calls": {}}}',
    b'{"model": "diff-model", "done": false, "message": {"tool_calls": 0}}',
    b'{"model": "diff-model", "done": false, "message": {"content": "a\\ud800b"}}',
    b'{"model": "diff-model", "done": false, "message": {"thinking": "\\udc00\\udc01x"}}',
    b'{"model": "diff-model", "done": false, "message": {"tool_calls": [{"f": "\\ud83d"}]}}',
    b'{"model": "diff-model", "done": false, "message": {"tool_calls": [{"x": NaN, "y": -Infinity}]}}',
    b'{"model": "diff-model", "done": false, "message": {"content": "\\ud83d\\udc0d ok"}}',
    b'{"model": 7, "done": false, "message": {}}',
    b'{"error": "runner crashed"}', b'{"error": {"code": 500, "why": [true, null, 1.5]}}',
    b'{"error": null}', b'{"error": "' + b'e' * 400 + b'"}', b'{"error": "\\ud800 lone"}',
    b'{"model": "diff-model", "done": false, "message": {"content": "x"}, "\\u0000py": 1}',
    b'\xef\xbb\xbf{"model": "diff-model", "done": false, "message": {"content": "bom"}}',
    b'{"model": "diff-model", "done": false, "message": {"content": "\xff"}}',
    b'{"model": "diff-model", "model": "diff-model", "done": false, "message": {"content": "dup"}}',
    b'{"done": false, "message": {"content": "no model"}}',
    b'   ', b'\r', b'{"model": "diff-model", "done": false, "message": {"content": "crlf"}}\r',
    b'{"model": "diff-model", "done": false, "message": {"tool_calls": [' + b'[' * 5000 + b']' * 5000 + b']}}',
    b'{"model": "diff-model", "done": false, "x": ' + b'[' * 1000000 + b']' * 1000000 + b'}',
]

FINAL_EXTRAS = [
    {}, {'done_reason': 'stop', 'eval_count': 9, 'total_duration': 500, 'load_duration': 5},
    {'done_reason': 'length', 'prompt_eval_count': 1.5, 'eval_duration': -1, 'prompt_eval_duration': True},
    {'eval_count': 10 ** 30, 'total_duration': -0.0, 'load_duration': '7', 'done_reason': None},
    {'done_reason': {'nested': [1, 2]}, 'eval_count': 0},
]
FINAL_RAW = [b'{"model": "diff-model", "done": true, "message": {"content": ""}, "eval_count": Infinity, '
             b'"total_duration": NaN, "load_duration": -Infinity, "done_reason": "stop"}']


def plan_text(rng):
    plan = {'files': [{'path': 'main.rs', 'content': 'fn main(){println!("caffè");}'}],
            'checks': [{'profile': 'rust_build', 'path': 'main.rs'}], 'finish': True, 'summary': 'complete'}
    return rng.choice([json.dumps(plan), json.dumps(plan, ensure_ascii=False), '{}', '{"files": [], "checks": []',
                       '[1, 2]', '{PRIVATE malformed', json.dumps({**plan, 'checks': [{'profile': 'shell', 'path': 'x'}]}),
                       json.dumps({'files': [], 'checks': [], 'finish': False, 'summary': 'review only'}),
                       '﻿{}', 'NaN', json.dumps({'fixture': True, 'n': 1.0})])


def ndjson(rng, kind):
    """A list of NDJSON lines (bytes, no newline) and whether the last ends with one."""
    lines = []
    if kind == 'plan':
        text = plan_text(rng)
        cuts = sorted(rng.sample(range(len(text) + 1), min(len(text) + 1, rng.randint(0, 4))))
        parts = [text[a:b] for a, b in zip([0] + cuts, cuts + [len(text)])]
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            value = {'model': MODEL, 'message': {'content': part}, 'done': last}
            if rng.random() < 0.3:
                value['message']['thinking'] = rng.choice(TEXTS)
            if last:
                value.update(rng.choice(FINAL_EXTRAS))
            lines.append(dumps(value))
    else:
        for _ in range(rng.randint(0, 6)):
            value = frame(rng)
            if rng.random() < 0.2:
                value['message']['tool_calls'] = [{'function': {'name': 'list_files', 'arguments': {'path': rng.choice(TEXTS)}}}]
            lines.append(dumps(value))
        if rng.random() < 0.85:
            lines.append(dumps(frame(rng, done=True, **rng.choice(FINAL_EXTRAS))) if rng.random() < 0.9
                         else rng.choice(FINAL_RAW))
    roll = rng.random()
    if roll < 0.35:
        lines.insert(rng.randint(0, len(lines)), rng.choice(BAD_LINES))
    elif roll < 0.42:
        lines.append(dumps(frame(rng)))           # a frame after done
    elif roll < 0.47:
        lines.insert(rng.randint(0, len(lines)), b'')
    elif roll < 0.52 and kind == 'chat':
        lines = [dumps({'model': MODEL, 'done': False, 'message': {'content': '', 'thinking': 'x' * 400}})] * rng.randint(1, 6) + lines
    elif roll < 0.55:
        size = MAX + rng.choice([-60, 1, 10])     # the 1 MiB output or reasoning cap
        key = rng.choice(['content', 'thinking'])
        lines.insert(0, dumps({'model': MODEL, 'done': False, 'message': {key: 'y' * size}}))
    elif roll < 0.57:
        lines.insert(0, b'{"model": "diff-model", "done": false, "message": {"content": "' + b'z' * (2 * MAX + 70000))
    return lines, rng.random() < 0.85


def chunked(rng, body):
    out, i = [], 0
    while i < len(body):
        n = rng.choice([1, 3, 11, 64, 500, 4096, 70000])
        piece = body[i:i + n]
        ext = rng.choice([b'', b'', b';fixture=yes', b' ', b';a=b;c'])
        out.append(b'%x%s\r\n%s\r\n' % (len(piece), ext, piece))
        i += n
    trailer = rng.choice([b'', b'', b'X-Fixture: done\r\n', b'A: 1\r\nB: 2\r\n'])
    return b''.join(out) + b'0\r\n' + trailer + b'\r\n'


STATUS = [b'HTTP/1.1 200 OK', b'HTTP/1.1 200', b'HTTP/1.0 200 OK', b'HTTP/1.1 0200 OK', b'HTTP/2 200 OK',
          b'HTTP/1.1 404 Not Found', b'HTTP/1.1 500 Internal', b'HTTP/1.1 \xb200 OK', b'garbage', b'HTTP/1.1 2x0 OK',
          b'', b'HTTP/1.1  200  OK', b'HTTP/1.1\x1c200 OK', b'HTTP/1.1 ' + b'0' * 4400 + b'200 OK']


def head_for(rng, framing, body):
    status = rng.choice(STATUS) if rng.random() < 0.12 else b'HTTP/1.1 200 OK'
    headers = [b'Content-Type: application/x-ndjson', b'Date: Sat, 25 Oct 2026 10:00:00 GMT']
    if framing == 'length':
        headers.append(b'Content-Length: %d' % len(body))
    elif framing == 'chunked':
        headers.append(b'Transfer-Encoding: chunked')
    roll = rng.random()
    if roll < 0.04:
        headers.append(b'Broken header line')
    elif roll < 0.08:
        headers.append(rng.choice([b'Content-Length: 5', b'Transfer-Encoding: gzip', b'X-Dup: a', b'content-type: again']))
    elif roll < 0.10:
        headers.append(b'X-Latin: caf\xe9 \xa0')
    elif roll < 0.12:
        headers.append(b'X-Big: ' + b'h' * rng.choice([70000, 2 * MAX + 10]))
    elif roll < 0.13:
        headers = [b'Content-Length: ' + rng.choice([b'-1', b'abc', b'', b'0' * 4400 + b'1', b'99999999999999999999'])]
    elif roll < 0.14:
        headers = [b'Transfer-Encoding: Chunked', b'Content-Length: 0']
    return status + b'\r\n' + b''.join(h + b'\r\n' for h in headers) + b'\r\n'


def corrupt_chunked(rng, wire):
    """Damage chunked framing: bad size line, missing CRLF, bad trailer."""
    choice = rng.randrange(6)
    if choice == 0:
        return wire.replace(b'\r\n', b'\r\nzz\r\n', 1)
    if choice == 1:
        return b'-1\r\n' + wire
    if choice == 2:
        i = wire.find(b'\r\n', wire.find(b'\r\n') + 2)
        return wire[:i] + b'XY' + wire[i + 2:] if i > 0 else wire
    if choice == 3:
        return wire[:-2] + b'not a trailer\r\n\r\n'
    if choice == 4:
        return b'1' * (2 * MAX + 5) + b'\r\n' + wire
    return wire.replace(b'\r\n', b'\n', 1)


def fragments(rng, data, pauses=True):
    """Send `data` in random pieces, sometimes with small pauses."""
    actions, i = [], 0
    while i < len(data):
        n = rng.choice([1, 2, 7, 13, 100, 1500, 65536, 1 << 20])
        actions.append(('send', data[i:i + n]))
        if pauses and rng.random() < 0.03:
            actions.append(('sleep', rng.choice([0.001, 0.005, 0.02])))
        i += n
    return actions


def stream_script(rng, kind):
    lines, final_newline = ndjson(rng, kind)
    body = b'\n'.join(lines) + (b'\n' if final_newline and lines else b'')
    framing = rng.choice(['length', 'chunked', 'eof'])
    wire_body = chunked(rng, body) if framing == 'chunked' else body
    roll = rng.random()
    if framing == 'chunked' and roll < 0.12:
        wire_body = corrupt_chunked(rng, wire_body)
    head = head_for(rng, framing, body)
    if framing == 'length' and roll < 0.05:
        head = head.replace(b'Content-Length: %d' % len(body), b'Content-Length: %d' % (len(body) + 7))
    data = head + wire_body
    actions = fragments(rng, data)
    end, timeout = 'close', 5
    roll = rng.random()
    if roll < 0.06:            # stalled: the timeout decides
        cut = rng.randint(0, len(data))
        actions = fragments(rng, data[:cut], pauses=False) + [('stall', None)]
        timeout = rng.choice([0.15, 0.3])
        end = 'stall'
    elif roll < 0.12:          # closed mid-way (mid-chunk, mid-head, mid-line)
        actions = fragments(rng, data[:rng.randint(0, len(data))])
    elif roll < 0.14:          # complete, then the server keeps the connection open
        actions = fragments(rng, data, pauses=False) + [('stall', None)]
        timeout = 0.3
        end = 'stall'
    elif roll < 0.16:          # slow but in time
        actions = [a for piece in fragments(rng, data) for a in (piece, ('sleep', 0.002))]
    return actions, timeout, end


SHOW_BODIES = [b'{"capabilities": ["completion", "tools"]}', b'{"capabilities": ["tools", "thinking"]}',
               b'{"capabilities": ["thinking"], "details": {"family": "qwen"}}', b'{"capabilities": "thinking"}',
               b'{"capabilities": null}', b'{"license": "x"}', b'[1]', b'"str"', b'{bad', b'', b'NaN',
               b'{"capabilities": ["\\ud800", "thinking"]}', b'\xef\xbb\xbf{"capabilities": []}',
               b'{"capabilities": ["thinking"]}' + b' ' * 100000, b'{"error": "model not found"}',
               b'[' * 1000000 + b']' * 1000000, '{"capabilities": ["thinking"], "x": "é"}'.encode('utf-16')]
SHOW_STATUS = [b'HTTP/1.1 200 OK', b'HTTP/1.1 404 Not Found', b'HTTP/1.1 500 Error', b'HTTP/1.1 204 No Content',
               b'HTTP/1.0 200 OK', b'HTTP/2.0 200 OK', b'HTTP/1.1 99 Low', b'HTTP/1.1 2000 OK', b'ICY 200 OK',
               b'HTTP/1.1 +200 OK', b'HTTP/1.1 2_00 OK', b'garbage', b'HTTP/1.1 302 Found']


def show_script(rng):
    body = rng.choice(SHOW_BODIES)
    status = rng.choice(SHOW_STATUS) if rng.random() < 0.3 else b'HTTP/1.1 200 OK'
    framing = rng.choice(['length', 'chunked', 'eof'])
    headers = [b'Content-Type: application/json; charset=utf-8']
    if framing == 'length':
        headers.append(b'Content-Length: %d' % (len(body) + rng.choice([0, 0, 0, 5, -1 if body else 0])))
    elif framing == 'chunked':
        headers.append(b'Transfer-Encoding: chunked')
    roll = rng.random()
    if roll < 0.05:
        headers += [b'X-H%d: v' % i for i in range(150)]
    elif roll < 0.08:
        headers.append(b'X-Long: ' + b'l' * 70000)
    wire = chunked(rng, body) if framing == 'chunked' else body
    if framing == 'chunked' and rng.random() < 0.15:
        wire = rng.choice([b'zz\r\n' + wire, wire[:len(wire) // 2], b'0x10;q\r\n' + b'a' * 16 + b'\r\n0\r\n\r\n',
                           b' 1_0 \r\n' + b'b' * 16 + b'\r\n0\r\n\r\n'])
    prefix = b'HTTP/1.1 100 Continue\r\nX: y\r\n\r\n' if rng.random() < 0.05 else b''
    data = prefix + status + b'\r\n' + b''.join(h + b'\r\n' for h in headers) + b'\r\n' + wire
    roll = rng.random()
    if roll < 0.04:
        data = rng.choice([b'', b'HTTP/1.1 200 OK\r\n', b'x' * 70000])
    elif roll < 0.08:
        data = data[:rng.randint(0, len(data))]
    elif roll < 0.083:         # stalled: urllib's 5 s socket timeout
        return fragments(rng, data[:rng.randint(0, len(data))], pauses=False) + [('stall', None)]
    return fragments(rng, data)


# ---- cases -------------------------------------------------------------------------------------

MESSAGES = [[], [{'role': 'user', 'content': 'exact brief'}],
            [{'role': 'system', 'content': 'sistema'}, {'role': 'user', 'content': 'caffè 🐍 "quoted" \\ \n\t '}],
            [{'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': 'read_file', 'arguments': {'path': 'a'}}}]},
             {'role': 'tool', 'content': '\x00\x1f\x7f'}]]


def make_case(rng, index):
    rng_ascii[0] = rng.random() < 0.3
    roll = rng.random()
    if roll < 0.12:
        return {'kind': 'show', 'args': {'model': rng.choice(['coder', 'heavy', 'mé', 'qwen3.6:35b'])}, 'script': show_script(rng),
                'timeout': None, 'end': 'close'}
    kind = 'plan' if roll < 0.40 else 'chat'
    script, timeout, end = stream_script(rng, kind)
    if kind == 'chat':
        args = {'model': MODEL, 'messages': rng.choice(MESSAGES), 'tools': rng.choice([[], tools.TOOLS[:2]]),
                'timeout': timeout, 'think': rng.choice([False, True, None, 'high']),
                'num_predict': rng.choice([8192, 16384, 1]), 'num_ctx': rng.choice([None, 0, 32768]),
                'model_sampling': rng.choice([False, True]),
                'think_budget': rng.choice([None, None, 0, 100, 1000, 16 * 1024])}
        if rng.random() < 0.15:
            args['format_schema'] = {'type': 'object', 'properties': {'a': {'type': 'string'}}}
    else:
        profile = rng.choice(['implement', 'implement', 'review', 'structured'])
        args = {'model': MODEL, 'messages': rng.choice(MESSAGES), 'timeout': timeout, 'response_profile': profile,
                'model_default_thinking': rng.choice([False, False, True])}
        if profile == 'structured':
            args['response_schema'] = {'type': 'object'}
            args['response_validator'] = rng.choice([lambda v: v, _strict_validator])
            if rng.random() < 0.3:
                args['structured_presence_penalty'] = 0
            if rng.random() < 0.3:
                args['structured_thinking'] = True
        if rng.random() < 0.03:
            args['model_default_thinking'] = rng.choice(['true', 1])
    callbacks = {'live': rng.random() < 0.5, 'observer': rng.choice([None, 'record', 'record', ('ValueError', 2),
                                                                      ('RuntimeError', 1), ('TimeoutError', 1)])}
    return {'kind': kind, 'args': args, 'script': script, 'callbacks': callbacks, 'end': end}


def _strict_validator(value):
    if not isinstance(value, dict) or 'files' not in value:
        raise ValueError('structured_invalid')
    return {'validated': sorted(value)}


def normal(value):
    if isinstance(value, dict):
        return {k: (v is None if k in TIMINGS else normal(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(normal(v) for v in value)
    return value


def message(error):
    text = str(error)
    if text in LIMIT_MESSAGES:
        return 'LimitOverrun'
    if isinstance(error, RecursionError):
        return 'RecursionError'
    return text


async def run(fake, implementation, case):
    fake.script, fake.requests = case['script'], []
    calls, tokens = [], []
    callbacks = case.get('callbacks') or {}
    if callbacks.get('live'):
        tokens.append((tools.LIVE, tools.LIVE.set(lambda kind, text: calls.append(('live', kind, text)))))
    observer = callbacks.get('observer')
    if observer:
        def observe(progress, seen=[0]):  # noqa: B006 - per-case counter
            seen[0] += 1
            calls.append(('progress', dict(progress)))
            if observer != 'record' and seen[0] >= observer[1]:
                raise {'ValueError': ValueError, 'RuntimeError': RuntimeError, 'TimeoutError': TimeoutError}[observer[0]]('observer stop')
        tokens.append((jobs._STREAM_PROGRESS, jobs._STREAM_PROGRESS.set(observe)))
    args = dict(case['args'])
    if case['kind'] == 'show':
        tools._THINKS.clear()
    args['port'] = case.get('port', fake.port)
    try:
        outcome = ('ok', repr(normal(await implementation(**args))))
    except Exception as error:  # noqa: BLE001 - the outcome under comparison
        outcome = ('raise', type(error).__name__, message(error), repr(normal(getattr(error, 'metrics', None))),
                   repr(getattr(error, 'plan_error', None)), repr(getattr(error, 'response_value', '<none>')))
    finally:
        for var, token in reversed(tokens):
            var.reset(token)
    await asyncio.wait_for(fake.idle.wait(), 15)
    requests = [r.replace(UA, b'Python-urllib/3.12') for r in fake.requests]
    return outcome, requests, calls, dict(tools._THINKS) if case['kind'] == 'show' else None


async def main_async(args):
    fake = Fake()
    await fake.start()
    closed = await asyncio.start_server(lambda r, w: None, '127.0.0.1', 0)
    refused_port = closed.sockets[0].getsockname()[1]
    closed.close()
    await closed.wait_closed()
    rng = random.Random(args.seed)
    differences, kinds, outcomes = [], {}, {}
    started = time.monotonic()
    for index in range(args.cases):
        case = make_case(rng, index)
        if rng.random() < 0.01:
            case['port'] = refused_port
        python = await run(fake, PYTHON[case['kind']], case)
        rust = await run(fake, RUST[case['kind']], case)
        kinds[case['kind']] = kinds.get(case['kind'], 0) + 1
        label = python[0][0] if python[0][0] == 'ok' else f'{python[0][1]}:{python[0][2][:40]}'
        outcomes[label] = outcomes.get(label, 0) + 1
        if python != rust:
            differences.append((index, case, python, rust))
            if len(differences) <= args.show:
                print(f'--- case {index} ({case["kind"]}) args={ {k: v for k, v in case["args"].items() if k != "messages"} }')
                print('script:', repr(case['script'])[:600])
                for name, side in (('python', python), ('rust', rust)):
                    print(f'{name}: outcome={side[0]}')
                    print(f'{name}: calls={repr(side[2])[:400]} thinks={side[3]}')
                if python[1] != rust[1]:
                    print('python request:', [r[:300] for r in python[1]])
                    print('rust request:  ', [r[:300] for r in rust[1]])
    fake.server.close()
    print(f'{args.cases} cases {kinds} in {time.monotonic() - started:.0f} s, Python {sys.version.split()[0]}')
    for label, count in sorted(outcomes.items(), key=lambda item: -item[1]):
        print(f'  {count:6d}  {label}')
    print('Rust calls:', dict(shim.CALLS))
    print(f'{len(differences)} differences')
    return 1 if differences else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', type=int, default=5000)
    parser.add_argument('--seed', type=int, default=20261025)
    parser.add_argument('--show', type=int, default=10)
    return asyncio.run(main_async(parser.parse_args()))


if __name__ == '__main__':
    sys.exit(main())
