#!/usr/bin/env python3
"""L3 for sw-kv-http-node: starts `node server.js` jailed (loopback only) with PORT and DATA_FILE,
uses it over real HTTP like a script would (create, replace, conditional writes with stale and
current ETags, If-Match: *, deletes, invalid keys, 405/404 JSON errors, Unicode, empty and 200 KB
values, prefix listing), races conditional PUTs that share one ETag (exactly one may win) and
parallel PUTs to distinct keys, then kills the process with SIGKILL, restarts it on another port
and checks that every value, ETag and listing survived and that a pre-restart ETag still works."""
import http.client
import json
import random
import re
import signal
import socket
import string
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

ETAG = re.compile(r'^(W/)?"[^"]+"$')


class Down(Exception):
    pass


class Client:
    def __init__(self, port):
        self.port = port

    def call(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            data = body.encode() if isinstance(body, str) else body
            connection.request(method, path, body=data, headers=headers or {})
            response = connection.getresponse()
            payload = response.read()
            return response.status, {k.lower(): val for k, val in response.getheaders()}, payload
        except (OSError, http.client.HTTPException) as error:
            raise Down(f'{method} {path}: {error}')
        finally:
            connection.close()


def start(src, work, port, data_file, node):
    log = open(work / f'server-{port}.log', 'wb')
    process = v.popen([node, 'server.js'], work, cwd=src, exec_allow=[node], loopback=True,
                      env={'PORT': str(port), 'DATA_FILE': str(data_file)}, stdout=log, stderr=log)
    deadline = time.time() + 10
    while time.time() < deadline:
        if process.poll() is not None:
            return process, False
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.5).close()
            return process, True
        except OSError:
            time.sleep(0.1)
    return process, False


def raw_put(port, key, value, if_match, gate, results, index):
    """PUT whose last body byte is held back until every racer is ready, so all requests complete
    within the same instant on the server."""
    body = value.encode()
    head = (f'PUT /kv/{key} HTTP/1.1\r\nHost: 127.0.0.1\r\nIf-Match: {if_match}\r\n'
            f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n').encode()
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=10) as sock:
            sock.sendall(head + body[:-1])
            gate.wait(timeout=10)
            sock.sendall(body[-1:])
            data = b''
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        status = re.match(rb'HTTP/1\.[01] (\d{3})', data)
        results[index] = int(status.group(1)) if status else None
    except (OSError, threading.BrokenBarrierError):
        results[index] = None


def is_json_error(headers, payload):
    try:
        body = json.loads(payload)
    except ValueError:
        return False
    return headers.get('content-type', '').startswith('application/json') and isinstance(body, dict) \
        and isinstance(body.get('error'), str)


def scenario(client, verdict, port):
    """Returns the expected final state {key: (value, etag)} or raises Down."""
    check = verdict.check
    expected = {}

    def put(key, value, headers=None, want=(200, 201), label=''):
        status, headers_, payload = client.call('PUT', f'/kv/{key}', value, headers)
        if status in (200, 201):
            etag = headers_.get('etag', '')
            check(ETAG.match(etag), f'PUT /kv/{key}{label} answered without a quoted ETag header (got {etag!r})')
            try:
                body = json.loads(payload)
            except ValueError:
                body = None
            check(body == {'key': key, 'etag': etag},
                  f'PUT /kv/{key}{label} body was {payload[:100]!r}, expected {{"key": "{key}", "etag": {etag!r}}}')
            if status in want:
                expected[key] = (value, etag)
            return status, etag
        return status, None

    def get_is(key, value, etag, label):
        status, headers, payload = client.call('GET', f'/kv/{key}')
        if not check(status == 200, f'{label}: GET /kv/{key} returned {status}, expected 200'):
            return
        check(payload == value.encode(), f'{label}: GET /kv/{key} returned {payload[:60]!r}, expected {value[:60]!r}')
        check(headers.get('etag') == etag, f'{label}: GET /kv/{key} ETag {headers.get("etag")!r}, expected {etag!r}')
        check(headers.get('content-type', '').startswith('text/plain'),
              f'{label}: GET /kv/{key} Content-Type {headers.get("content-type")!r}, expected text/plain')

    status, _, payload = client.call('GET', '/kv')
    check(status == 200 and json.loads(payload or b'null') == {'keys': []},
          f'GET /kv on an empty store returned {status} {payload[:80]!r}, expected {{"keys": []}}')

    status, e1 = put('app.name', 'earendel')
    check(status == 201, f'first PUT /kv/app.name returned {status}, expected 201')
    get_is('app.name', 'earendel', e1, 'after create')
    status, e2 = put('app.name', 'arc')
    check(status == 200, f'second PUT /kv/app.name returned {status}, expected 200')
    check(e2 != e1, f'the ETag did not change when the value changed (both {e1!r})')
    status, headers, payload = client.call('PUT', '/kv/app.name', 'stale', {'If-Match': e1 or '"x"'})
    check(status == 412, f'PUT with a stale If-Match returned {status}, expected 412')
    check(status != 412 or is_json_error(headers, payload), f'412 body was {payload[:80]!r}, not a JSON error')
    get_is('app.name', 'arc', e2, 'after a rejected stale PUT')
    status, e3 = put('app.name', 'arc v3', {'If-Match': e2 or '"x"'}, label=' with the current If-Match')
    check(status == 200, f'PUT with the current If-Match returned {status}, expected 200')
    status, _, _ = client.call('PUT', '/kv/nuova', 'x', {'If-Match': '*'})
    check(status == 412, f'PUT with If-Match: * on a missing key returned {status}, expected 412')
    status, _, _ = client.call('GET', '/kv/nuova')
    check(status == 404, f'a PUT rejected with 412 still created the key (GET returned {status})')
    status, _ = put('app.name', 'arc v4', {'If-Match': '*'}, label=' with If-Match: *')
    check(status == 200, f'PUT with If-Match: * on an existing key returned {status}, expected 200')

    put('tmp.del', 'bye')
    status, headers, payload = client.call('DELETE', '/kv/tmp.del', None, {'If-Match': '"no-such-etag"'})
    check(status == 412, f'DELETE with a wrong If-Match returned {status}, expected 412')
    status, headers, payload = client.call('DELETE', '/kv/tmp.del')
    check(status == 204 and payload == b'', f'DELETE /kv/tmp.del returned {status} {payload[:40]!r}, expected 204 and no body')
    expected.pop('tmp.del', None)
    status, headers, payload = client.call('GET', '/kv/tmp.del')
    check(status == 404 and is_json_error(headers, payload),
          f'GET after DELETE returned {status} {payload[:60]!r}, expected 404 with a JSON error')
    status, headers, payload = client.call('DELETE', '/kv/never-existed')
    check(status == 404 and is_json_error(headers, payload), f'DELETE of a missing key returned {status}, expected 404 JSON')

    for path, label in (('/kv/', 'an empty key'), ('/kv/a%20b', 'a key with a space'), ('/kv/a%2Fb', 'a key with a slash'),
                        ('/kv/' + 'k' * 201, 'a 201-character key'), ('/kv/caff%C3%A8', 'a non-ASCII key')):
        status, headers, payload = client.call('PUT', path, 'x')
        check(status == 400 and is_json_error(headers, payload), f'PUT with {label} returned {status} {payload[:60]!r}, expected 400 JSON')
    status, _ = put('k' * 200, 'longest key')
    check(status == 201, f'PUT with a 200-character key returned {status}, expected 201')
    status, headers, payload = client.call('POST', '/kv/app.name', 'x')
    check(status == 405 and is_json_error(headers, payload), f'POST /kv/app.name returned {status}, expected 405 JSON')
    status, headers, payload = client.call('GET', '/elsewhere')
    check(status == 404 and is_json_error(headers, payload), f'GET /elsewhere returned {status}, expected 404 JSON')

    rng = random.Random(9134)
    big = ''.join(rng.choice(string.ascii_letters + ' \n→è') for _ in range(200_000))
    for key, value in (('text:unicode', 'città → ☕\nriga 2\n'), ('text:empty', ''), ('text:big', big)):
        status, etag = put(key, value)
        check(status == 201, f'PUT /kv/{key} returned {status}, expected 201')
        get_is(key, value, etag, f'value {key}')
    for key in ('cfg:b', 'cfg.z', 'cfg:a', 'zz', 'cf'):
        put(key, key.upper())
    status, _, payload = client.call('GET', '/kv?prefix=cfg')
    check(status == 200 and json.loads(payload or b'null') == {'keys': ['cfg.z', 'cfg:a', 'cfg:b']},
          f'GET /kv?prefix=cfg returned {payload[:120]!r}, expected {{"keys": ["cfg.z", "cfg:a", "cfg:b"]}}')
    status, _, payload = client.call('GET', '/kv')
    check(status == 200 and json.loads(payload or b'null') == {'keys': sorted(expected)},
          f'GET /kv listed {payload[:160]!r}, expected the {len(expected)} keys in order')

    # Parallel writes to distinct keys, then three races of conditional PUTs on one key.
    threads = [threading.Thread(target=put, args=(f'par-{i:02d}', f'valore {i}')) for i in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    put('counter', 'start')
    for race in range(3):
        status, headers, _ = client.call('GET', '/kv/counter')
        current = headers.get('etag', '"?"')
        gate, results = threading.Barrier(8), [None] * 8
        racers = [threading.Thread(target=raw_put, args=(port, 'counter', f'racer {race}-{i}', current, gate, results, i))
                  for i in range(8)]
        for racer in racers:
            racer.start()
        for racer in racers:
            racer.join()
        winners = [i for i, code in enumerate(results) if code == 200]
        check(len(winners) == 1 and results.count(412) == 7,
              f'race {race + 1}: 8 PUTs with the same If-Match got statuses {results}; exactly one 200 and seven 412 expected')
        status, headers, payload = client.call('GET', '/kv/counter')
        if len(winners) == 1:
            check(payload == f'racer {race}-{winners[0]}'.encode(),
                  f'race {race + 1}: the stored value is {payload!r}, not the one written by the only successful PUT')
        expected['counter'] = (payload.decode(), headers.get('etag'))
    return expected


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-kv-http')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.js', '.mjs', '.cjs', '.json'))
    if not (src / 'server.js').is_file():
        verdict.fail('there is no server.js in the project')
        verdict.finish('nothing to run')
    node = v.node()
    (work / 'data').mkdir()
    data_file = work / 'data' / 'store.json'
    port = v.free_port()
    process, up = start(src, work, port, data_file, node)
    if not up:
        process.kill()
        verdict.fail(f'`node server.js` with PORT={port} did not accept connections within 10 s: '
                     + (work / f'server-{port}.log').read_text(errors='replace')[-300:])
        verdict.finish('service did not start')
    try:
        expected = scenario(Client(port), verdict, port)
    except Down as error:
        verdict.fail(f'the service stopped answering: {error}')
        expected = None
    finally:
        process.send_signal(signal.SIGKILL)
        process.wait(timeout=10)
    if expected is not None:
        port = v.free_port()
        process, up = start(src, work, port, data_file, node)
        try:
            if not verdict.check(up, 'after being killed, the service did not start again on the same data file: '
                                 + (work / f'server-{port}.log').read_text(errors='replace')[-300:]):
                verdict.finish('restart failed')
            client = Client(port)
            lost = []
            for key, (value, etag) in sorted(expected.items()):
                status, headers, payload = client.call('GET', f'/kv/{key}')
                if status != 200 or payload != value.encode() or headers.get('etag') != etag:
                    lost.append(f'{key[:20]} ({status}, {payload[:20]!r}, ETag {headers.get("etag")!r} vs {etag!r})')
            verdict.check(not lost, f'after kill and restart {len(lost)} of {len(expected)} keys lost their value or ETag: '
                          + '; '.join(lost[:4]))
            status, _, payload = client.call('GET', '/kv')
            verdict.check(json.loads(payload or b'null') == {'keys': sorted(expected)},
                          f'after restart GET /kv listed {payload[:120]!r}, expected the {len(expected)} surviving keys')
            status, _, _ = client.call('GET', '/kv/tmp.del')
            verdict.check(status == 404, f'a key deleted before the restart came back (GET returned {status})')
            status, _, _ = client.call('PUT', '/kv/app.name', 'after restart', {'If-Match': expected['app.name'][1] or '"x"'})
            verdict.check(status == 200, f'PUT with the ETag read before the restart returned {status}, expected 200')
        except Down as error:
            verdict.fail(f'after restart the service stopped answering: {error}')
        finally:
            process.send_signal(signal.SIGKILL)
            process.wait(timeout=10)
    verdict.finish('CRUD, conditional writes, errors, listing, 3 races of 8 conditional PUTs, 20 parallel PUTs, '
                   'SIGKILL and restart with values and ETags intact')


if __name__ == '__main__':
    main()
