"""Byte differential of the preview server: the same raw HTTP requests to the Python
`FrontendPreview` (over a Python Workspace) and to the Rust one (earendel-preview-helper), and
the same scripted API backend behind both. Compared byte for byte: the whole response (status
line, headers, body, or the connection closing without one) and the request the backend
received. Normalized only: the preview and backend port numbers (each side has its own) and the
`Date` header value. Run it under the app's 3.12.14 (D6): the `Server` header and the reason
phrases are those of the running interpreter, so under 3.15 they differ by construction
(`--version-neutral` normalizes them).

    EARENDEL_PREVIEW_HELPER=<target>/release/earendel-preview-helper \\
        python3 -B tests/rust_port/preview/http_diff.py [--cases N] [--seed S]
"""
import argparse
import json
from pathlib import Path
import random
import re
import socket
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rust_preview  # noqa: E402
from rust_preview import RustFrontendPreview, RustPreviewWorkspace, _PreviewHelper  # noqa: E402
import developer_workspace  # noqa: E402
import developer_preview  # noqa: E402

FILES = {
    'index.html': '<!doctype html><h1>Anteprima è locale</h1>',
    'style.css': 'body { color: blue; }',
    'app.js': 'document.title = "Local";',
    'module.mjs': 'export const x = 1;',
    'data.json': '{"a": 1}',
    'notes.txt': 'plain',
    'icon.svg': '<svg xmlns="http://www.w3.org/2000/svg"/>',
    'private.py': 'print("never served")',
    'dir/page.HTML': '<p>upper suffix</p>',
    'dir/sub/deep.css': 'p{}',
    'città.html': '<p>unicode name</p>',
    'a b.txt': 'space name',
    'api.html': '<p>not the api</p>',
}

# ----------------------------------------------------------------------------- scripted backend

def backend_reply(path, method):
    """The bytes the scripted API answers with, chosen by the forwarded path."""
    body = json.dumps({'path': path, 'method': method}).encode()
    if path.startswith('/api/status/'):
        code = path.split('/')[3].split('?')[0]
        return f'HTTP/1.1 {code} Whatever\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n'.encode() + body
    table = {
        '/api/large': b'HTTP/1.1 200 OK\r\nContent-Length: 1048577\r\n\r\n' + b'x' * 1048577,
        '/api/exact': b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 1048576\r\n\r\n' + b'y' * 1048576,
        '/api/partial': b'HTTP/1.0 200 OK\r\nContent-Length: 100\r\n\r\nx',
        '/api/nolength': b'HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\nuntil close',
        '/api/chunked': b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Type: text/plain\r\n\r\n5\r\nhello\r\n6;ext=1\r\n world\r\n0\r\nTrailer: x\r\n\r\n',
        '/api/badchunk': b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\nhello\r\n0\r\n\r\n',
        '/api/shortchunk': b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n10\r\nabc',
        '/api/badstatus': b'HTTZ/1.1 200 OK\r\n\r\n',
        '/api/nostatus': b'',
        '/api/badversion': b'HTTP/2.0 200 OK\r\nContent-Length: 2\r\n\r\nok',
        '/api/badctype': b'HTTP/1.1 200 OK\r\nContent-Type: text/html\x01\r\nContent-Length: 2\r\n\r\nok',
        '/api/twoctype': b'HTTP/1.1 200 OK\r\nContent-Type: a/b\r\nContent-Type: c/d\r\nContent-Length: 2\r\n\r\nok',
        '/api/noctype': b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok',
        '/api/cookie': b'HTTP/1.1 200 OK\r\nSet-Cookie: a=b\r\nLocation: https://x.invalid/\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok',
        '/api/continue': b'HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 201 Created\r\nContent-Length: 2\r\n\r\nok',
        '/api/nocontent': b'HTTP/1.1 204 No Content\r\nContent-Length: 5\r\n\r\n',
        '/api/plus': b'HTTP/1.1 +2_00 OK\r\nContent-Length: +2\r\n\r\nok',
        '/api/neglen': b'HTTP/1.0 200 OK\r\nContent-Length: -1\r\n\r\nall of it',
        '/api/negchunk': b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n-5\r\nhello world\r\n0\r\n\r\n',
        '/api/hexchunk': b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0x5 \r\nhello\r\n0_0\r\n\r\n',
        '/api/bigchunk': b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n' + b'f' * 40 + b'\r\nhi',
        '/api/folded': b'HTTP/1.1 200 OK\r\nContent-Type: text/plain;\r\n charset=x\r\nContent-Length: 2\r\n\r\nok',
    }
    if path.split('?')[0] in table:
        return table[path.split('?')[0]]
    return b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body


class Backend:
    """Accept on a lease's listener, record each request's bytes, answer from the script."""

    def __init__(self, listener):
        self.listener = listener
        self.listener.settimeout(0.1)
        self.requests = []
        self.active = 0
        self.lock = threading.Lock()
        self.stopped = False
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        while not self.stopped:
            try:
                connection, _ = self.listener.accept()
            except (socket.timeout, OSError):
                continue
            with self.lock:
                self.active += 1
            threading.Thread(target=self.answer, args=(connection,), daemon=True).start()

    def settle(self, timeout=4):
        """Wait until every accepted connection was recorded (it may close after the reply)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.lock:
                if self.active == 0:
                    return
            time.sleep(0.005)

    def answer(self, connection):
        connection.settimeout(3)
        data = b''
        try:
            while b'\r\n\r\n' not in data:
                chunk = connection.recv(65536)
                if not chunk:
                    break
                data += chunk
            head, _, rest = data.partition(b'\r\n\r\n')
            match = re.search(rb'\r\nContent-Length: (\d+)', head)
            length = int(match.group(1)) if match else 0
            while len(rest) < length:
                chunk = connection.recv(65536)
                if not chunk:
                    break
                rest += chunk
            self.requests.append(head + b'\r\n\r\n' + rest)
            line = head.split(b'\r\n', 1)[0].decode('latin-1').split(' ')
            reply = backend_reply(line[1] if len(line) > 1 else '', line[0])
            connection.sendall(reply)
        except OSError:
            pass
        finally:
            connection.close()
            with self.lock:
                self.active -= 1


# ----------------------------------------------------------------------------- requests

METHODS = ['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'TRACE', 'get', 'CONNECT', 'G\x01T', 'GÉT']
PATHS = [
    '/', '/index.html', '/style.css', '/app.js', '/module.mjs', '/data.json', '/notes.txt', '/icon.svg', '/private.py',
    '/dir/page.HTML', '/dir/sub/deep.css', '/citt%C3%A0.html', '/città.html', '/a%20b.txt', '/a b.txt', '/api.html',
    '/missing.html', '/../index.html', '/%2e%2e/index.html', '/%252e%252e/index.html', '/%2eenv', '/.env', '/build/app',
    '/.earendel/history/a', '/id_rsa', '/secrets.json', '/folder%2f..%2findex.html', '/%00.html', '/\x00.html',
    '/a%5cb', '/a\\b', '/api/../private.py', '/api/%252e%252e/', '/api/id_rsa', '//index.html', '///style.css',
    '//127.0.0.1:47321/api/items', 'http://127.0.0.1:47321/api/items', '/http://127.0.0.1:47321/api/items', '*',
    '/index.html?x=1', '/index.html#frag', '/index.html#', '/?', '/%', '/%zz', '/%C3', '/%ff.html', '/%e2%82%ac.html',
    '/%7f', '/\x7f', '/\x01', '/a:b', '/nul/%00', '/api/items', '/api/items?limit=2', '/api/items?q=\x01',
    '/api/items?q=\xe9', '/api/items?q=%00', '/api/items#f', '/api/x%2fy', '/api/', '/api', '/api/status/422',
    '/api/status/299', '/api/status/999', '/api/status/101', '/api/large', '/api/exact', '/api/partial',
    '/api/nolength', '/api/chunked', '/api/badchunk', '/api/shortchunk', '/api/badstatus', '/api/nostatus',
    '/api/badversion', '/api/badctype', '/api/twoctype', '/api/noctype', '/api/cookie', '/api/continue',
    '/api/nocontent', '/api/plus', '/api/neglen', '/api/folded', '/api/negchunk', '/api/hexchunk', '/api/bigchunk', '/' + 'a' * 2047, '/' + 'a' * 2048,
    '/api/' + 'b' * 2043, '/' + 'é' * 1500, '/' + 'x/' * 120 + 'y.css',
]
VERSIONS = ['HTTP/1.0', 'HTTP/1.1', None, 'HTTP/2.0', 'HTTP/1.x', 'HTTP/01.1', 'HTTP/1.1.1', 'HTTP/1²', 'HTTX/1.0',
            'HTTP/' + '1' * 11 + '.0', 'HTTP/0.9', 'http/1.0']
HEADER_SETS = [
    [], [('Range', 'bytes=0-5')], [('Range', 'bytes=-3'), ('If-None-Match', '*')],
    [('Origin', '{URL}')], [('Origin', 'https://attacker.invalid')], [('Origin', 'null')],
    [('Sec-Fetch-Site', 'cross-site')], [('Sec-Fetch-Site', 'same-origin')],
    [('Content-Length', '0')], [('Content-Length', '3')], [('Content-Length', 'abc')], [('Content-Length', '²')],
    [('Content-Length', '65537')], [('Content-Length', '65536')], [('Content-Length', '1'), ('Content-Length', '1')],
    [('Content-Length', '1' * 4301)], [('Content-Length', '0' * 4301)], [('Content-Length', '')],
    [('Transfer-Encoding', 'chunked')], [('Content-Type', 'application/json')], [('Content-Type', 'text/html\x01')],
    [('Content-Type', '')], [('Content-Type', 'a' * 257)], [('Content-Type', 'multipart/form-data; boundary="x y"')],
    [('Cookie', 'webui-secret=x'), ('Authorization', 'Bearer fixture')], [('X-Folded', 'a\r\n b')],
    [('Connection', 'keep-alive')], [('Expect', '100-continue')], [('X-Long', 'v' * 70000)],
    [('X-N%d' % i, 'v') for i in range(99)], [('X-N%d' % i, 'v') for i in range(100)],
]
HOSTS = ['{HOST}', None, 'attacker.invalid', '{HOST}\r\nHost: {HOST}', 'localhost:1', '{HOST} ']


def build(method, path, version, host, headers, body=b'', separator='\r\n', extra=b''):
    words = [method, path] + ([version] if version else [])
    text = ' '.join(words) + separator
    if host is not None:
        text += 'Host: ' + host + separator
    for name, value in headers:
        text += name + ': ' + value + separator
    text += separator
    return text.encode('latin-1', 'replace') + body + extra


def fixed_cases():
    cases = []
    for path in PATHS:
        for method in ('GET', 'HEAD', 'POST'):
            cases.append(build(method, path, 'HTTP/1.1', '{HOST}', []))
    for method in METHODS:
        cases.append(build(method, '/', 'HTTP/1.0', '{HOST}', []))
        cases.append(build(method, '/api/items', 'HTTP/1.0', '{HOST}', [('Content-Length', '2')], b'{}'))
    for version in VERSIONS:
        cases.append(build('GET', '/', version, '{HOST}', []))
    for host in HOSTS:
        cases.append(build('GET', '/style.css', 'HTTP/1.1', host, []))
    for headers in HEADER_SETS:
        cases.append(build('GET', '/', 'HTTP/1.1', '{HOST}', headers))
        cases.append(build('POST', '/api/items?x=1', 'HTTP/1.1', '{HOST}', headers, b'abc' if ('Content-Length', '3') in headers else b''))
    cases += [
        b'', b'\r\n', b'   \r\n', b'GET\r\n\r\n', b'GET / HTTP/1.0 extra\r\nHost: {HOST}\r\n\r\n',
        b'GET /' + b'a' * 65537 + b' HTTP/1.0\r\n\r\n', b'GET /\r\nHost: {HOST}\r\n\r\n', b'POST /\r\n\r\n',
        b'GET / HTTP/1.1\nHost: {HOST}\n\n', b'GET / HTTP/1.1\rHost: {HOST}\r\r\n\r\n',
        b'GET / HTTP/1.1\r\n Host: {HOST}\r\nHost: {HOST}\r\n\r\n', b'GET / HTTP/1.1\r\nHost:{HOST}\r\n\r\n',
        b'GET / HTTP/1.1\r\nHost: {HOST}\r\nFrom x\r\n\r\n', b'GET / HTTP/1.1\r\nFrom x\r\nHost: {HOST}\r\n\r\n',
        b'GET / HTTP/1.1\r\nHost: {HOST}\r\nbad line\r\nOrigin: null\r\n\r\n', b'GET / HTTP/1.1\r\n:x\r\nHost: {HOST}\r\n\r\n',
        b'GET\x85/\x85HTTP/1.0\r\nHost: {HOST}\r\n\r\n', b'GET\xa0/style.css\x0bHTTP/1.0\r\nHost: {HOST}\r\n\r\n',
        b'GET /\x1c HTTP/1.0\r\nHost: {HOST}\r\n\r\n', b'GET /api/items HTTP/1.0\r\nHost: {HOST}\r\nOrigin: {URL}\r\n\r\n',
        b'PUT /api/items HTTP/1.1\r\nHost: {HOST}\r\nContent-Type: application/json\r\nContent-Length: 7\r\n\r\n{"a":1}',
        b'DELETE /api/items/7 HTTP/1.1\r\nHost: {HOST}\r\n\r\n', b'OPTIONS /api/items HTTP/1.1\r\nHost: {HOST}\r\n\r\n',
        b'HEAD /api/items HTTP/1.1\r\nHost: {HOST}\r\n\r\n', b'HEAD /api/chunked HTTP/1.1\r\nHost: {HOST}\r\n\r\n',
        b'GET /citt\xc3\xa0.html HTTP/1.0\r\nHost: {HOST}\r\n\r\n', b'GET /\xe2\x82\xac HTTP/1.0\r\nHost: {HOST}\r\n\r\n',
        b'POST /api/items HTTP/1.0\r\nHost: {HOST}\r\nContent-Length: 10\r\n\r\nshort',
        b'GET / HTTP/1.0\r\nHost: {HOST}', b'GET / HTT',
        b'PATCH /api/items HTTP/1.1\r\nHost: {HOST}\r\nContent-Length: 65536\r\n\r\n' + b'z' * 65536,
    ]
    return cases


def random_case(rng):
    method = rng.choice(METHODS[:8] + ['GET'] * 6)
    path = rng.choice(PATHS)
    if rng.random() < 0.3:
        path += '?' + ''.join(rng.choice('ab=&%2f\xe9\x01') for _ in range(rng.randint(0, 6)))
    if rng.random() < 0.2:
        path = path.replace('/', rng.choice(['/', '%2f', '%2F', '//', '/./']), 1)
    version = rng.choice(VERSIONS[:2] * 5 + VERSIONS)
    host = rng.choice(HOSTS[:1] * 6 + HOSTS)
    headers = list(rng.choice(HEADER_SETS[:9] * 2 + HEADER_SETS))
    if rng.random() < 0.3:
        headers.append(('Range', rng.choice(['bytes=0-0', 'bytes=1-', 'bytes=0-1,3-4', 'items=1'])))
    body = b''
    lengths = [v for n, v in headers if n == 'Content-Length']
    if lengths and lengths[0].isdecimal() and len(lengths) == 1 and len(lengths[0]) < 5 and int(lengths[0]) <= 64:
        body = bytes(rng.randrange(256) for _ in range(int(lengths[0])))
    separator = rng.choice(['\r\n'] * 8 + ['\n'])
    return build(method, path, version, host, headers, body, separator)


# ----------------------------------------------------------------------------- exchange

def exchange(port, raw, url):
    host = '127.0.0.1:%d' % port
    raw = raw.replace(b'{HOST}', host.encode()).replace(b'{URL}', url.encode())
    sock = socket.create_connection(('127.0.0.1', port), timeout=6)
    data, ending = b'', 'eof'
    try:
        if raw:
            sock.sendall(raw)
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    except socket.timeout:
        ending = 'timeout'
    except ConnectionResetError:
        ending = 'reset'
    except OSError as error:
        ending = 'os:' + type(error).__name__
    finally:
        sock.close()
    return data, ending


def normalize(data, ports, version_neutral):
    for port in ports:
        data = data.replace(b':%d' % port, b':PORT')
    data = re.sub(rb'\r\nDate: [^\r]*\r\n', b'\r\nDate: DATE\r\n', data)
    if version_neutral:
        data = re.sub(rb'\r\nServer: [^\r]*\r\n', b'\r\nServer: SERVER\r\n', data)
        data = re.sub(rb'^(HTTP/1\.0 \d{3}) [^\r]*\r\n', rb'\1 REASON\r\n', data)
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', type=int, default=3000, help='random cases on top of the fixed ones')
    parser.add_argument('--seed', type=int, default=20261025)
    parser.add_argument('--version-neutral', action='store_true')
    parser.add_argument('--show', type=int, default=8)
    args = parser.parse_args()
    rust_preview._Helper._instance = _PreviewHelper()
    with tempfile.TemporaryDirectory(prefix='earendel-preview-diff-') as temp:
        python_ws = developer_workspace.Workspace(Path(temp) / 'python')
        rust_ws = RustPreviewWorkspace(Path(temp) / 'rust')
        for ws in (python_ws, rust_ws):
            for path, text in FILES.items():
                ws.write_file(path, text)
        python_lease, rust_lease = python_ws._lease_loopback_listener(), rust_ws._lease_loopback_listener()
        backends = [Backend(python_lease.listener), Backend(rust_lease.listener)]
        python_preview = developer_preview.FrontendPreview(python_ws, api=python_lease)
        rust_preview_ = RustFrontendPreview(rust_ws, api=rust_lease)
        receipts = [python_preview.start(), rust_preview_.start()]
        assert receipts[0]['source_fingerprint'] == receipts[1]['source_fingerprint'], receipts
        ports = [int(r['url'].rsplit(':', 1)[1].strip('/')) for r in receipts]
        urls = [r['url'].rstrip('/') for r in receipts]
        all_ports = ports + [python_lease._endpoint[1], rust_lease._endpoint[1]]
        rng = random.Random(args.seed)
        cases = fixed_cases() + [random_case(rng) for _ in range(args.cases)]
        differences, flaky, started = [], 0, time.monotonic()
        for index, raw in enumerate(cases):
            for attempt in range(3):
                for backend in backends:
                    backend.requests.clear()
                results = [None, None]

                def run(side):
                    results[side] = exchange(ports[side], raw, urls[side])
                threads = [threading.Thread(target=run, args=(side,)) for side in (0, 1)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                time.sleep(0.02)
                for backend in backends:
                    backend.settle()
                seen = [normalize(b'|'.join(b.requests), all_ports, False) for b in backends]
                answer = [(normalize(r[0], all_ports, args.version_neutral), r[1]) for r in results]
                if answer[0] == answer[1] and seen[0] == seen[1]:
                    flaky += attempt > 0
                    break
                if 'reset' not in (results[0][1], results[1][1]):
                    break
            else:
                attempt = 3
            if answer[0] != answer[1] or seen[0] != seen[1]:
                differences.append((index, raw[:200], answer, seen))
        python_preview.stop()
        rust_preview_.stop()
        for backend in backends:
            backend.stopped = True
        python_ws._release_loopback_leases()
        rust_ws._release_loopback_leases()
    print(f'{len(cases)} requests ({len(fixed_cases())} fixed, {args.cases} random, seed {args.seed}): '
          f'{len(differences)} differences, {flaky} needed a retry after a reset, {time.monotonic() - started:.0f} s, '
          f'Python {sys.version.split()[0]}')
    for index, raw, answer, seen in differences[:args.show]:
        print(f'--- case {index}: {raw!r}')
        print(f'  python: {answer[0][1]} {answer[0][0][:400]!r}')
        print(f'  rust:   {answer[1][1]} {answer[1][0][:400]!r}')
        if seen[0] != seen[1]:
            print(f'  backend python: {seen[0][:300]!r}\n  backend rust:   {seen[1][:300]!r}')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
