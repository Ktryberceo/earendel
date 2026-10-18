#!/usr/bin/env python3
"""L3 for sw-rate-limit-node: starts `node server.js` jailed (loopback only) three times with different
CAPACITY/REFILL_MS, sends real HTTP requests with the time in X-Now-Ms, and compares every status,
JSON body and Retry-After header with the verifier's own integer model of the stated algorithm:
the request's example, refills on exact boundaries, remainders that must carry over, time going
backwards, full buckets that must not bank time, 400s that must not count, 404, and /stats."""
import http.client
import json
import random
import signal
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v


class Bucket:
    """The request's five steps, in integers."""

    def __init__(self, capacity, refill):
        self.capacity, self.refill, self.clients = capacity, refill, {}
        self.allowed = self.rejected = 0

    def hit(self, client, requested):
        state = self.clients.setdefault(client, {'tokens': self.capacity, 'ref': requested, 'allowed': 0, 'rejected': 0})
        now = max(requested, state['ref'])
        n = (now - state['ref']) // self.refill
        state['tokens'] = min(self.capacity, state['tokens'] + n)
        state['ref'] += n * self.refill
        if state['tokens'] == self.capacity:
            state['ref'] = now
        if state['tokens'] >= 1:
            state['tokens'] -= 1
            state['allowed'] += 1
            self.allowed += 1
            return 200, {'allowed': True, 'remaining': state['tokens']}, None
        state['rejected'] += 1
        self.rejected += 1
        seconds = -(-(state['ref'] + self.refill - now) // 1000)
        return 429, {'allowed': False, 'retry_after': seconds}, str(seconds)

    def stats(self):
        return {'allowed': self.allowed, 'rejected': self.rejected,
                'clients': {k: {'allowed': s['allowed'], 'rejected': s['rejected'], 'tokens': s['tokens']}
                            for k, s in self.clients.items()}}


def call(port, path, headers):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        connection.request('GET', path, headers=headers)
        response = connection.getresponse()
        body = response.read()
        return response.status, {k.lower(): val for k, val in response.getheaders()}, body
    finally:
        connection.close()


def start(src, work, node, env):
    port = v.free_port()
    log = open(work / f'server-{port}.log', 'wb')
    process = v.popen([node, 'server.js'], work, cwd=src, exec_allow=[node], loopback=True,
                      env={'PORT': str(port), **{k: str(val) for k, val in env.items()}}, stdout=log, stderr=log)
    deadline = time.time() + 10
    while time.time() < deadline and process.poll() is None:
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.5).close()
            return process, port
        except OSError:
            time.sleep(0.1)
    process.kill()
    return None, (work / f'server-{port}.log').read_text(errors='replace')[-300:]


def timeline(rng, clients, count, refill):
    """(client, now) pairs: bursts, pauses, exact refill boundaries and a few steps back in time."""
    clock = {c: rng.randint(0, 5000) for c in clients}
    steps = []
    for _ in range(count):
        client = rng.choice(clients)
        roll = rng.random()
        if roll < 0.45:
            clock[client] += rng.randint(0, 60)
        elif roll < 0.7:
            clock[client] += rng.randint(1, 3) * refill + rng.choice([-1, 0, 0, 1])
        elif roll < 0.92:
            clock[client] += rng.randint(refill // 3, refill * 7)
        else:
            steps.append((client, max(0, clock[client] - rng.randint(1, refill * 2))))
            continue
        steps.append((client, clock[client]))
    return steps


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-rate-limit')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.js', '.mjs', '.cjs', '.json'))
    if not (src / 'server.js').is_file():
        verdict.fail('there is no server.js in the project')
        verdict.finish('nothing to run')
    node = v.node()
    rng = random.Random(4242)
    example = [('a', t) for t in (0, 10, 20, 1500, 2100)]
    runs = [
        ('the request example (CAPACITY=2, REFILL_MS=1000)', {'CAPACITY': 2, 'REFILL_MS': 1000}, example, True),
        ('CAPACITY=5, REFILL_MS=1500, 4 clients', {'CAPACITY': 5, 'REFILL_MS': 1500},
         timeline(rng, ['alpha', 'beta', 'gamma', 'client-4'], 320, 1500), True),
        ('CAPACITY=1, REFILL_MS=250', {'CAPACITY': 1, 'REFILL_MS': 250}, timeline(rng, ['solo'], 60, 250), False),
    ]
    sent = 0
    for name, env, steps, probe_errors in runs:
        process, port = start(src, work, node, env)
        if process is None:
            verdict.fail(f'{name}: `node server.js` did not accept connections within 10 s: {port}')
            continue
        model = Bucket(env['CAPACITY'], env['REFILL_MS'])
        mismatches, history = 0, {}
        try:
            for index, (client, now) in enumerate(steps):
                if probe_errors and index in (3, 50, 120):
                    for headers, label in (({'X-Client-Id': client}, 'no X-Now-Ms'),
                                           ({'X-Client-Id': client, 'X-Now-Ms': '12a'}, 'X-Now-Ms: 12a'),
                                           ({'X-Client-Id': client, 'X-Now-Ms': '-5'}, 'X-Now-Ms: -5'),
                                           ({'X-Now-Ms': str(now)}, 'no X-Client-Id'),
                                           ({'X-Client-Id': '', 'X-Now-Ms': str(now)}, 'empty X-Client-Id')):
                        status, got_headers, body = call(port, '/request', headers)
                        try:
                            error = json.loads(body).get('error')
                        except (ValueError, AttributeError):
                            error = None
                        verdict.check(status == 400 and isinstance(error, str),
                                      f'{name}: GET /request with {label} returned {status} {body[:60]!r}, expected 400 with a JSON error')
                status, got_headers, body = call(port, '/request', {'X-Client-Id': client, 'X-Now-Ms': str(now)})
                sent += 1
                earlier = history.setdefault(client, [])[:]
                history[client].append(now)
                want_status, want_body, want_retry = model.hit(client, now)
                try:
                    got_body = json.loads(body)
                except ValueError:
                    got_body = body[:80]
                problems = []
                if status != want_status or got_body != want_body:
                    problems.append(f'returned {status} {got_body}, expected {want_status} {want_body}')
                if want_retry is not None and got_headers.get('retry-after') != want_retry:
                    problems.append(f'Retry-After {got_headers.get("retry-after")!r}, expected {want_retry!r}')
                if not got_headers.get('content-type', '').startswith('application/json'):
                    problems.append(f'Content-Type {got_headers.get("content-type")!r}')
                if problems:
                    mismatches += 1
                    recent = ', '.join(str(t) for t in earlier[-4:])
                    verdict.fail(f'{name}: client {client} at X-Now-Ms {now} (its previous times: {recent or "none"}) '
                                 + '; '.join(problems))
                    if mismatches >= 3:
                        verdict.fail(f'{name}: stopped after 3 wrong answers; the bucket state has diverged')
                        break
            if mismatches < 3:
                status, _, body = call(port, '/stats', {})
                try:
                    got = json.loads(body)
                except ValueError:
                    got = body[:80]
                verdict.check(status == 200 and got == model.stats(),
                              f'{name}: GET /stats returned {status} {str(got)[:200]}, expected {str(model.stats())[:200]}')
                status, got_headers, body = call(port, '/elsewhere', {})
                verdict.check(status == 404, f'{name}: GET /elsewhere returned {status}, expected 404')
        except (OSError, http.client.HTTPException) as error:
            verdict.fail(f'{name}: the service stopped answering: {error}')
        finally:
            process.send_signal(signal.SIGKILL)
            process.wait(timeout=10)
    verdict.finish(f'{sent} rate-limited requests over 3 configurations compared with the stated token bucket, '
                   'plus 400s, 404 and /stats')


if __name__ == '__main__':
    main()
