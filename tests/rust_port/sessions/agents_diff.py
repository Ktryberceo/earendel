"""Differential: developer_agents in Python vs Rust (host/crates/job/src/developer_agents/).

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge HOME=<scratch>/home \\
        <app python3.12> -B tests/rust_port/sessions/agents_diff.py [--commands N] [--proxy N]

1. `agent_command` for codex/opencode/goose/unknown with fuzzed binaries, models, prompts and
   scratch paths (relative, `..`, `//`, Unicode, non-UTF-8 bytes, symlinks): argv, environment,
   the written opencode.json and the created CODEX_HOME, or the exception.
2. `sandbox_profile` on the same paths plus symlink chains, loops and missing parts under a
   HOME whose .cargo/.rustup are links: the SBPL text byte for byte, or the exception.
3. `ModelProxy` (thinking on and off) in front of a fake Ollama: scripted raw requests (routes,
   methods, chunked, Content-Length at and around 131072 and 8 MiB, signs, underscores, digit
   limits, header oddities and ISO-8859-1 bytes, heads at the 64 KiB limit, JSON bodies of every
   shape: non-dict, invalid, UTF-16/BOM, NaN, big ints, model/name, reasoning variants, 9,997 and
   9,998 levels), against a fake Ollama that answers at once, streams slowly, or is absent. The
   bytes the client receives, the bytes Ollama receives, `refused` and `requests` must match.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, HERE.parent, HERE.parent / 'jobs', ROOT / 'scripts'):
    sys.path.insert(0, str(path))
import developer_agents  # noqa: E402

PY_COMMAND = developer_agents.agent_command
PY_PROFILE = developer_agents.sandbox_profile
PY_PROXY = developer_agents.ModelProxy
import shim  # noqa: E402
import agents_proxy  # noqa: E402

shim.install(['developer_agents'])
RS_COMMAND = developer_agents.agent_command
RS_PROFILE = developer_agents.sandbox_profile
RS_PROXY = agents_proxy.RustModelProxy


def outcome(function, *args):
    try:
        return ('ok', function(*args))
    except BaseException as error:  # noqa: BLE001 - compared as data
        return ('raise', type(error).__name__, str(error))


def snapshot(home):
    """Files the call left in the agent home (opencode.json, codex/)."""
    out = []
    for path in sorted(Path(home).rglob('*')) if Path(home).exists() else []:
        out.append((str(path.relative_to(home)), path.read_bytes() if path.is_file() else 'dir'))
    return out


def paths(base, rng):
    raw = os.fsencode(base)
    pieces = ['work', 'wörk', 'a b', 'x"y', '..', '.', '', 'link', 'loop', 'missing', '\udce9bad', 'deep/er']
    path = rng.choice([raw, b'relative', b'./rel/../x', raw + b'//double', raw + b'/'])
    for _ in range(rng.randrange(0, 3)):
        path = path + b'/' + os.fsencode(rng.choice(pieces))
    return os.fsdecode(path)


def commands(scratch, n, rng):
    differences = 0
    base = scratch / 'cmd'
    (base / 'real').mkdir(parents=True)
    os.symlink(base / 'real', base / 'link')
    os.symlink(base / 'loop', base / 'loop')
    names = ['codex', 'opencode', 'goose', 'aider', 'Codex']
    models = ['m:tag', 'qwen3.6:35b-coding', 'mödel', 'm"q', 'm\\n', '\U0001f600', '', 'a\udce9']
    prompts = ['do "x"; rm -rf /', 'p', 'ünïcödé\n\tline', '$(whoami) `id`', 'x' * 5000]
    binaries = ['/opt/agent/bin/codex', 'codex', '/bin/sh', './rel/bin/goose', '//x/y', '/', 'a//b/']
    for number in range(n):
        args = [rng.choice(names), rng.choice(binaries), rng.choice(models), rng.choice(prompts)]
        workdir, home = paths(base, rng), str(base / f'home-{number}-py')
        port = rng.choice([11434, 50123, 1, 65535])
        if rng.random() < 0.5:
            workdir = Path(workdir)
        py_home, rs_home = str(base / f'home-{number}-py'), str(base / f'home-{number}-rs')
        a = outcome(PY_COMMAND, *args, workdir, py_home, port)
        b = outcome(RS_COMMAND, *args, workdir, rs_home, port)
        normal = lambda value, h: json.loads(json.dumps(value, default=str).replace(json.dumps(h)[1:-1], '<home>'))
        if normal(a, py_home) != normal(b, rs_home) or snapshot(py_home) != [
                (p, d.replace(rs_home.encode(), py_home.encode()) if isinstance(d, bytes) else d) for p, d in snapshot(rs_home)]:
            differences += 1
            if differences <= 5:
                print('COMMAND DIFF', args, workdir, '\n  py', str(a)[:500], '\n  rs', str(b)[:500])
        del home
    for number in range(n):
        readable = [paths(base, rng) for _ in range(rng.randrange(0, 3))]
        workdir, agent_home = paths(base, rng), paths(base, rng)
        port = rng.choice([11434, 50123])
        a = outcome(PY_PROFILE, workdir, agent_home, readable, port)
        b = outcome(RS_PROFILE, workdir, agent_home, readable, port)
        if a != b:
            differences += 1
            if differences <= 10:
                print('PROFILE DIFF', workdir, agent_home, readable, '\n  py', str(a)[:800], '\n  rs', str(b)[:800])
    return differences


class Upstream:
    """A fake Ollama: records what each connection sent, answers per mode."""

    def __init__(self):
        self.received = []
        self.mode = 'answer'

    async def handle(self, reader, writer):
        data = b''
        try:
            head = await reader.readuntil(b'\r\n\r\n')
            data = head
            length = 0
            for line in head.split(b'\r\n'):
                if line.lower().startswith(b'content-length:'):
                    length = int(line.split(b':', 1)[1])
            data += await reader.readexactly(length)
        except (asyncio.IncompleteReadError, ValueError, ConnectionError):
            pass
        self.received.append(data)
        try:
            if self.mode == 'stream':
                writer.write(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n')
                for i in range(5):
                    writer.write(b'5\r\nchunk\r\n')
                    await writer.drain()
                    await asyncio.sleep(0.01)
                writer.write(b'0\r\n\r\n')
            else:
                body = b'{"ok": true, "echo": %d}' % len(data)
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n' % len(body) + body)
            await writer.drain()
        except ConnectionError:
            pass
        writer.close()


def proxy_cases(rng):
    """Raw requests (bytes) for the proxy."""
    routes = [('GET', '/api/version'), ('GET', '/api/tags'), ('GET', '/api/ps'), ('GET', '/v1/models'),
              ('POST', '/api/show'), ('POST', '/api/chat'), ('POST', '/v1/chat/completions'), ('POST', '/v1/responses'),
              ('POST', '/api/pull'), ('DELETE', '/api/delete'), ('GET', '/api/chat'), ('POST', '/api/chat?x=1'),
              ('post', '/api/chat'), ('POST', '/api/chat/')]
    bodies = [{'model': 'pinned'}, {'model': 'pinned', 'messages': [{'role': 'user', 'content': 'hi'}]},
              {'model': 'other'}, {'name': 'pinned'}, {'model': None, 'name': 'pinned'}, {'model': 'pinned', 'think': True},
              {'model': 'pinned', 'reasoning_effort': 'high', 'x': 1.5}, {'model': 'pinned', 'reasoning': {'effort': 'high', 'summary': 'auto'}},
              {'model': 'pinned', 'reasoning': {'summary': 'auto'}}, {'model': 'pinned', 'reasoning': None},
              {'model': 'pinned', 'reasoning': []}, {'model': 'pinned', 'reasoning': 'high'}, {'model': 'pinned', 'reasoning': [1]},
              {'model': 'pinned', 'big': 10 ** 40, 'f': 1e16, 'g': 1e-5, 'u': 'ü\U0001f600'}, [], 'x', {'model': 'pinned', 'model': 'pinned'}]
    cases = []
    for _ in range(40):
        method, target = rng.choice(routes)
        body = rng.choice(bodies)
        payload = json.dumps(body).encode()
        roll = rng.random()
        if roll < 0.08:
            payload = b'{"model": "pinned", "n": NaN, "i": Infinity}'
        elif roll < 0.14:
            payload = json.dumps(body).encode('utf-16')
        elif roll < 0.18:
            payload = b'\xef\xbb\xbf' + json.dumps(body).encode()
        elif roll < 0.22:
            payload = b'{"model": "pinned", "s": "\\ud800"}'
        elif roll < 0.26:
            payload = b'not json'
        elif roll < 0.30:
            payload = b''
        headers = [f'Host: x', f'Content-Length: {len(payload)}']
        roll = rng.random()
        if roll < 0.1:
            headers.append('Transfer-Encoding: Chunked')
        elif roll < 0.15:
            headers.append('X-Latin: caf\xe9 \xff')
        elif roll < 0.2:
            headers.append('garbage line without colon')
        elif roll < 0.25:
            headers += ['Connection: keep-alive', 'Proxy-Connection: x', 'Keep-Alive: 5', ' content-length : 3']
        elif roll < 0.3:
            headers.append('\xc0X-Upper: \xa0value\xa0')
        rng.shuffle(headers)
        head = f'{method} {target} HTTP/1.1\r\n' + '\r\n'.join(headers) + '\r\n\r\n'
        cases.append(head.encode('iso-8859-1') + payload)
    # Content-Length boundaries and forms.
    big = json.dumps({'model': 'pinned', 'messages': [{'role': 'user', 'content': ''}]})
    for size in (131072, 131073):
        filler = 'x' * (size - len(big))
        payload = json.dumps({'model': 'pinned', 'messages': [{'role': 'user', 'content': filler}]}).encode()
        for path in ('/api/chat', '/v1/chat/completions', '/v1/responses', '/api/show'):
            cases.append(f'POST {path} HTTP/1.1\r\nContent-Length: {len(payload)}\r\n\r\n'.encode() + payload)
    for value in ('8388608', '8388609', '-1', '+2', '1_0', '1__0', '_1', ' 2 ', '0x10', '1' * 4300, '1' * 4301, '', '\xa02',
                  '00000000000000000000000000000000000000000002'):
        body = b'{"model": "pinned"}'[:max(0, min(20, len(value) and 10))]
        cases.append(f'POST /api/chat HTTP/1.1\r\nContent-Length: {value}\r\n\r\n'.encode('iso-8859-1') + body)
    cases.append(b'GET /api/version HTTP/1.1\r\nContent-Length: 8388609\r\n\r\n')
    # Head at the StreamReader limit, a missing end, odd request lines.
    for size in (65530, 65536, 65540, 70000):
        pad = 'X-Pad: ' + 'a' * (size - len('GET /api/tags HTTP/1.1\r\n') - len('X-Pad: '))
        cases.append(f'GET /api/tags HTTP/1.1\r\n{pad}\r\n\r\n'.encode())
    cases += [b'GET /api/tags HTTP/1.1\r\nHost: x\r\n', b'GET\r\n\r\n', b'GET  /api/tags HTTP/1.1\r\n\r\n', b'\r\n\r\n',
              b'GET /api/tags\r\n\r\n']
    # Nesting at CPython 3.12's json limits.
    for depth in (9997, 9998):
        payload = ('{"model": "pinned", "x": ' + '[' * depth + ']' * depth + '}').encode()
        cases.append(f'POST /api/chat HTTP/1.1\r\nContent-Length: {len(payload)}\r\n\r\n'.encode() + payload)
    return cases


async def send(port, data):
    try:
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
    except OSError as error:
        return ('connect', type(error).__name__)
    try:
        writer.write(data)
        await writer.drain()
        if data.endswith(b'\r\n\r\n') or b'\r\n\r\n' in data:
            pass
        writer.write_eof()
    except (ConnectionError, OSError):
        pass
    try:
        response = await asyncio.wait_for(reader.read(), 10)
    except (ConnectionError, OSError):
        response = b'<reset>'
    except asyncio.TimeoutError:
        response = b'<timeout>'
    writer.close()
    return response


async def proxies(n_rounds, rng):
    differences = 0
    total = 0
    upstream = Upstream()
    server = await asyncio.start_server(upstream.handle, '127.0.0.1', 0)
    port = server.sockets[0].getsockname()[1]
    # A closed port: Ollama absent.
    probe = await asyncio.start_server(lambda r, w: None, '127.0.0.1', 0)
    dead = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()
    for round_number in range(n_rounds):
        for thinking in (False, True):
            for mode, target in (('answer', port), ('stream', port), ('absent', dead)):
                upstream.mode = mode if mode != 'absent' else 'answer'
                py_proxy = await PY_PROXY('pinned', upstream_port=target, thinking=thinking).start()
                rs_proxy = await RS_PROXY('pinned', upstream_port=target, thinking=thinking).start()
                for data in proxy_cases(random.Random(rng.random())):
                    results = []
                    for proxy in (py_proxy, rs_proxy):
                        upstream.received.clear()
                        response = await send(proxy.port, data)
                        await asyncio.sleep(0.01)
                        results.append((response, list(upstream.received)))
                    total += 1
                    if results[0] != results[1]:
                        differences += 1
                        if differences <= 8:
                            print('PROXY DIFF', mode, thinking, data[:160], '\n  py', str(results[0])[:400], '\n  rs', str(results[1])[:400])
                state = [(list(p.refused), dict(p.requests)) for p in (py_proxy, rs_proxy)]
                if state[0] != state[1]:
                    differences += 1
                    print('PROXY STATE DIFF', mode, thinking, state)
                await py_proxy.close()
                await rs_proxy.close()
    server.close()
    await server.wait_closed()
    return differences, total


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--commands', type=int, default=300)
    parser.add_argument('--proxy', type=int, default=3, help='rounds of 6 proxy configurations')
    parser.add_argument('--seed', type=int, default=11)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    scratch = Path(tempfile.mkdtemp(prefix='agents-diff-', dir=os.environ.get('AGENTS_DIFF_DIR')))
    try:
        command_diffs = commands(scratch, args.commands, rng)
        proxy_diffs, total = asyncio.run(proxies(args.proxy, rng))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print(f'commands+profiles {2 * args.commands}: {command_diffs} differences; proxy exchanges {total}: {proxy_diffs} differences')
    return 1 if command_diffs or proxy_diffs else 0


if __name__ == '__main__':
    sys.exit(main())
