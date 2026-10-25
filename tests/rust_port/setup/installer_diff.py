"""Differential: installer_io.py vs `earendel-setup installer-io`.

1. Resumable downloads against a fake HTTP server: full and resumed transfers (206 with the
   right and a wrong Content-Range), a server that ignores Range, 416 for a complete partial,
   other HTTP errors, truncated bodies, chunked and close-delimited bodies, redirects, validators
   (ETag/Last-Modified → If-Range), damaged transfer metadata, an existing destination.
   Compared: EARENDEL_SETUP lines (the measured MB/s rate masked), stderr, exit status, the
   requests (method, path, headers), and the destination, partial and metadata files.
2. DMG plists: `mount_point(data)` on plistlib.dumps of random structures (XML and binary), on
   hdiutil-shaped dicts, and on truncated, bit-flipped and spliced bytes. Compared: stdout and
   exit status always; stderr exactly unless CPython's error is an expat ExpatError (its wording
   is expat's; both sides fail).
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import datetime
import json
import os
from pathlib import Path
import plistlib
import random
import re
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SCRIPTS, SCRATCH, Report, base_env, fresh, python, rust, tail  # noqa: E402

PAYLOAD = bytes(range(256)) * 2400  # 614,400 bytes


class Fake(BaseHTTPRequestHandler):
    scenario = {}
    log = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        Fake.log.append((self.command, self.path, [f'{k}: {v}' for k, v in self.headers.items()]))
        s = Fake.scenario
        if self.path == '/redirect':
            self.send_response(302)
            self.send_header('Location', '/file.dmg')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if self.path == '/redirect-loop':
            self.send_response(302)
            self.send_header('Location', '/redirect-loop')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        payload = s.get('payload', PAYLOAD)
        rng = self.headers.get('Range')
        offset = int(rng[6:-1]) if rng and s.get('honour_range', True) else 0
        status = s.get('status')
        if status == 416 or (rng and offset >= len(payload) and s.get('honour_range', True)):
            self.send_response(416)
            self.send_header('Content-Range', s.get('range_416', f'bytes */{len(payload)}'))
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if status and status >= 400:
            body = b'{"detail": "nope"}'
            self.send_response(status)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = payload[offset:]
        self.send_response(206 if offset else 200)
        for k, v in s.get('headers', {}).items():
            self.send_header(k, v)
        if offset:
            self.send_header('Content-Range', s.get('content_range', f'bytes {offset}-{len(payload) - 1}/{len(payload)}'))
        mode = s.get('framing', 'length')
        if mode == 'length':
            self.send_header('Content-Length', s.get('length', str(len(body))))
            self.end_headers()
            self.wfile.write(body[:s.get('send', len(body))])
            self.close_connection = True
        elif mode == 'chunked':
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            for i in range(0, len(body), 100000):
                piece = body[i:i + 100000]
                self.wfile.write(b'%x\r\n%s\r\n' % (len(piece), piece))
            self.wfile.write(b'0\r\n\r\n')
        else:
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

    protocol_version = 'HTTP/1.1'


def download_scenarios():
    s = {}
    s['full'] = {}
    s['resume'] = {'partial': 200000}
    s['resume-etag'] = {'partial': 100, 'meta': '{"validator": "\\"abc\\""}', 'headers': {'ETag': '"abc"'}}
    s['resume-last-modified'] = {'partial': 5, 'meta': '{"validator": "Mon, 01 Jan 2024 00:00:00 GMT"}',
                                 'headers': {'Last-Modified': 'Mon, 01 Jan 2024 00:00:00 GMT'}}
    s['resume-ignored'] = {'partial': 300000, 'honour_range': False}
    s['resume-wrong-range'] = {'partial': 1000, 'content_range': 'bytes 0-10/20'}
    s['complete-partial-416'] = {'partial': len(PAYLOAD)}
    s['416-other-range'] = {'partial': 10, 'status': 416, 'range_416': 'bytes */999'}
    s['not-found'] = {'status': 404}
    s['server-error'] = {'status': 500}
    s['truncated'] = {'send': 300000}
    s['no-length'] = {'framing': 'close'}
    s['chunked'] = {'framing': 'chunked'}
    s['bad-length'] = {'length': 'abc'}
    s['zero-length'] = {'payload': b''}
    s['redirect'] = {'path': '/redirect', 'headers': {'ETag': 'W/"r"'}}
    s['redirect-loop'] = {'path': '/redirect-loop'}
    s['meta-corrupt'] = {'partial': 50, 'meta': '{not json'}
    s['meta-list'] = {'partial': 50, 'meta': '[1, 2]'}
    s['meta-null-validator'] = {'partial': 50, 'meta': '{"validator": null}'}
    s['existing'] = {'existing': True}
    s['no-suffix'] = {'dest': 'Installer'}
    s['double-suffix'] = {'dest': 'pkg.tar.gz'}
    s['nested-dest'] = {'dest': 'a/b/c/Docker.dmg'}
    s['stage-env'] = {'env': {'EARENDEL_STAGE': 'ollama'}}
    s['closed-port'] = {'url': 'http://127.0.0.1:9/x'}
    # ftp:// and file:// have urllib handlers the Rust client does not implement (not used by setup).
    s['bad-scheme'] = {'url': 'gopher://127.0.0.1/x'}
    return s


RATE = re.compile(r'(?:·|\\u00b7) [0-9.]+ MB/s')


def files_state(folder):
    out = {}
    for p in sorted(folder.rglob('*')):
        if p.is_file():
            data = p.read_bytes()
            out[str(p.relative_to(folder))] = data if len(data) < 200 else (len(data), hash(data))
    return out


def downloads(report):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}'
    try:
        for name, sc in download_scenarios().items():
            results = []
            for side in ('python', 'rust'):
                Fake.scenario, Fake.log = sc, []
                folder = fresh(SCRATCH / 'installer' / side)
                dest = folder / sc.get('dest', 'Docker.dmg')
                if 'partial' in sc:
                    dest.with_suffix(dest.suffix + '.partial').write_bytes(sc.get('payload', PAYLOAD)[:sc['partial']])
                if 'meta' in sc:
                    dest.with_suffix(dest.suffix + '.transfer.json').write_text(sc['meta'])
                if sc.get('existing'):
                    dest.write_bytes(b'already')
                env = base_env(**sc.get('env', {}))
                target = sc.get('url', url + sc.get('path', '/file.dmg'))
                if side == 'python':
                    code, out, err = python(SCRIPTS / 'installer_io.py', ['download', target, str(dest)], env)
                else:
                    code, out, err = rust('installer-io', ['download', target, str(dest)], env)
                results.append((code, RATE.sub('· R MB/s', out.decode()), tail(err), list(Fake.log), files_state(folder)))
            p, r = results
            for i, part in enumerate(('exit', 'stdout', 'stderr', 'requests', 'files')):
                report.check(f'{name}/{part}', p[i], r[i])
    finally:
        server.shutdown()
        server.server_close()


# ----------------------------------------------------------------------------- plists

def random_value(rng, depth=0):
    kinds = ['str', 'int', 'bool', 'float', 'bytes', 'date']
    if depth < 3:
        kinds += ['list', 'dict', 'dict']
    k = rng.choice(kinds)
    if k == 'str':
        return rng.choice(['', '/Volumes/Docker', '/private/tmp/Earendel-mount-x', 'mount-point', 'é ü ✓', 'a&b<c>', 'x' * rng.randint(0, 40), '\t sp '])
    if k == 'int':
        return rng.choice([0, 1, -1, 2 ** 31, -(2 ** 40), 2 ** 63 - 1, -(2 ** 63), rng.randint(-1000, 1000)])
    if k == 'bool':
        return rng.random() < 0.5
    if k == 'float':
        return rng.choice([0.0, 1.5, -2.25, 1e300, 3.14159, float('inf')])
    if k == 'bytes':
        return bytes(rng.randrange(256) for _ in range(rng.randint(0, 12)))
    if k == 'date':
        return datetime.datetime(rng.randint(1990, 2030), rng.randint(1, 12), rng.randint(1, 28), rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59))
    if k == 'list':
        return [random_value(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    return {rng.choice(['mount-point', 'dev-entry', 'system-entities', 'content-hint', 'k', '']): random_value(rng, depth + 1)
            for _ in range(rng.randint(0, 4))}


def hdiutil_like(rng):
    entities = []
    for _ in range(rng.randint(0, 4)):
        e = {'dev-entry': f'/dev/disk{rng.randint(2, 9)}s{rng.randint(1, 3)}', 'content-hint': rng.choice(['GUID_partition_scheme', 'Apple_HFS'])}
        if rng.random() < 0.5:
            e['mount-point'] = rng.choice(['/Volumes/Test With Spaces', '/private/tmp/Earendel-mount-abc', '/Volumes/Ollama ✓'])
        if rng.random() < 0.2:
            e['mount-point'] = random_value(rng, 2)
        entities.append(e)
    top = {'system-entities': entities}
    if rng.random() < 0.1:
        top = {'system-entities': random_value(rng, 1)}
    if rng.random() < 0.05:
        top = random_value(rng, 1)
    return top


PLIST_HARNESS = '''import sys
sys.path.insert(0, sys.argv[1])
import plistlib
from pyexpat import ExpatError
from installer_io import mount_point
out = []
data = open(sys.argv[2], 'rb').read()
cases = data.split(b'\\x00CASE\\x00')
import json
for case in cases:
    try:
        out.append({'ok': str(mount_point(case))})
    except Exception as e:
        out.append({'err': f'Installer: {e}', 'expat': isinstance(e, ExpatError)})
sys.stdout.write(json.dumps(out))
'''


def plists(report):
    rng = random.Random(20261025)
    cases = []
    for i in range(1500):
        value = hdiutil_like(rng) if i % 2 else random_value(rng)
        if not isinstance(value, dict) and rng.random() < 0.5:
            value = {'system-entities': [value]}
        for fmt in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            try:
                data = plistlib.dumps(value, fmt=fmt)
            except (TypeError, OverflowError, ValueError):
                continue
            cases.append(data)
            roll = rng.random()
            if roll < 0.25:
                cases.append(data[:rng.randrange(len(data) + 1)])
            elif roll < 0.5:
                b = bytearray(data)
                for _ in range(rng.randint(1, 3)):
                    b[rng.randrange(len(b))] = rng.randrange(256)
                cases.append(bytes(b))
            elif roll < 0.6:
                cut = rng.randrange(len(data) + 1)
                cases.append(data[:cut] + bytes(rng.randrange(256) for _ in range(rng.randint(1, 8))) + data[cut:])
    cases += [b'', b'bplist00', b'<plist', b'<?xml version="1.0"?><plist><dict><key>system-entities</key><array/></dict></plist>',
              b'<plist><dict><key>a</key></dict></plist>', b'<plist><array><key>a</key></array></plist>',
              b'<plist><dict><key>system-entities</key><array><dict><key>mount-point</key><string>/V</string></dict></array></dict></plist>',
              b'<!DOCTYPE plist [<!ENTITY x "y">]><plist><string>&x;</string></plist>',
              b'<plist><integer>0x1F</integer></plist>', b'<plist><real>nan</real></plist>', b'<plist><date>2020-02-30T00:00:00Z</date></plist>',
              b'<plist><data>QUJD</data></plist>', b'<plist><data>QUJ</data></plist>', b'<plist><string>a<b/>c</string></plist>']
    corpus = SCRATCH / 'installer' / 'plists.bin'
    corpus.parent.mkdir(parents=True, exist_ok=True)
    cases = [c for c in cases if b'\x00CASE\x00' not in c]
    corpus.write_bytes(b'\x00CASE\x00'.join(cases))
    harness = SCRATCH / 'installer' / 'plist_harness.py'
    harness.write_text(PLIST_HARNESS)
    code, out, err = python(harness, [str(SCRIPTS), str(corpus)], base_env())
    assert code == 0, err
    expected = json.loads(out)
    expat = 0
    for i, (case, want) in enumerate(zip(cases, expected)):
        rcode, rout, rerr = rust('installer-io', ['mount-point'], base_env(), stdin=case)
        if 'ok' in want:
            report.check(f'plist{i}', (0, want['ok'] + '\n'), (rcode, rout.decode('utf-8', 'surrogateescape')))
        elif want['expat']:
            expat += 1
            report.check(f'plist{i}/expat', (1, b''), (rcode, rout))
        else:
            report.check(f'plist{i}', (1, b'', want['err'] + '\n'), (rcode, rout, rerr.decode('utf-8', 'backslashreplace')))
    print(f'plists: {len(cases)} inputs, {expat} with an expat error on the CPython side (status compared, not wording)')


def https(report):
    """HTTPS through a local self-signed certificate (trusted via SSL_CERT_FILE on both sides,
    as CPython's ssl honours it); with an unrelated trust file both refuse the server."""
    import ssl
    import subprocess
    folder = fresh(SCRATCH / 'installer' / 'tls')
    subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', str(folder / 'key.pem'),
                    '-out', str(folder / 'cert.pem'), '-days', '2', '-subj', '/CN=localhost',
                    '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1'], check=True, capture_output=True)
    other = folder / 'other.pem'
    subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', str(folder / 'other-key.pem'),
                    '-out', str(other), '-days', '2', '-subj', '/CN=other'], check=True, capture_output=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Fake)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / 'cert.pem', folder / 'key.pem')
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        for name, host, trust in (('localhost', 'localhost', 'cert.pem'), ('ip', '127.0.0.1', 'cert.pem'), ('untrusted', 'localhost', 'other.pem')):
            results = []
            for side in ('python', 'rust'):
                Fake.scenario, Fake.log = {}, []
                out = fresh(SCRATCH / 'installer' / 'tls-out' / side)
                dest = out / 'Docker.dmg'
                env = base_env(SSL_CERT_FILE=folder / trust)
                url = f'https://{host}:{server.server_port}/file.dmg'
                if side == 'python':
                    code, stdout, err = python(SCRIPTS / 'installer_io.py', ['download', url, str(dest)], env)
                else:
                    code, stdout, err = rust('installer-io', ['download', url, str(dest)], env)
                text = err.decode()
                # Certificate errors: the reason's wording is OpenSSL's vs rustls's; the kind is compared.
                if 'CERTIFICATE_VERIFY_FAILED' in text:
                    text = 'Installer: <urlopen error [SSL: CERTIFICATE_VERIFY_FAILED] …>'
                results.append((code, RATE.sub('· R MB/s', stdout.decode()), text, files_state(out)))
            report.check(f'https/{name}', results[0], results[1])
            report.check(f'https/{name}/expected', results[1][0], 1 if name == 'untrusted' else 0)
    finally:
        server.shutdown()
        server.server_close()


def main():
    d = Report('installer-download')
    downloads(d)
    https(d)
    p = Report('dmg-plists')
    plists(p)
    sys.exit(d.done() | p.done())


if __name__ == '__main__':
    main()
