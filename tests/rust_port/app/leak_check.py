"""S4 memory check: many developer jobs in one `earendel-host` process, no GPU, no model.

    python3 -B tests/rust_port/app/leak_check.py --host <earendel-host> --scratch <dir> --csv <out.csv>
        [--jobs 50] [--idle-every 10] [--idle-seconds 60] [--python <3.12.14 interpreter>]

The host runs as the app runs it (task module on a free port, never 47321/47322/11434), HOME,
projects, sandboxes and TMPDIR in <scratch>, in front of the task-module differential's fake
Open WebUI and a fake Ollama that scripts a whole successful job: brief, acceptance spec (one
example, run by the host), actor turns (write main.py, python_check, run it, finish) and the
review v2 steps. Each job is a new chat with a new request ("... la tabellina del N"), sent
through /api/chat/completions with login and window, as the native app sends it.

After every job (and after each idle period) one CSV row: RSS and footprint of the host, open
descriptors, threads, live child processes, entries under TMPDIR, and the job's outcome. The
slope of RSS over the jobs after the warm-up is printed at the end.
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / 'task_loop'))
from fakes import FakeOllama, FakeWebUI  # noqa: E402
from http_diff import AUTH, PY312, WINDOW, chat_body, free_port, get, post, request, seed  # noqa: E402

LIVE = (47321, 47322, 11434)


def program(n):
    return f'for i in range(1, 11):\n    print(f"{n} x {{i}} = {{{n} * i}}")\n'


def table(n):
    return ''.join(f'{n} x {i} = {n * i}\n' for i in range(1, 11))


class JobOllama(FakeOllama):
    """FakeOllama plus a scripted developer job. The actor's turn is the number of assistant
    messages already in the request, so every job starts from turn 1 with no shared state."""

    def __init__(self):
        self.chats = 0
        super().__init__()

    def handle(self, conn, head, body):
        path = head.split(b' ', 2)[1].split(b'?', 1)[0] if b' ' in head else b''
        if path == b'/api/show':
            data = json.dumps({'capabilities': ['completion', 'tools', 'thinking']}).encode()
            return conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '
                                + str(len(data)).encode() + b'\r\nConnection: close\r\n\r\n' + data)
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
        steps = [[{'function': {'name': 'write_file', 'arguments': {'path': 'main.py', 'content': program(n)}}}],
                 [{'function': {'name': 'run_check', 'arguments': {'profile': 'python_check', 'path': 'main.py'}}}],
                 [{'function': {'name': 'run_command', 'arguments': {'command': 'python3 main.py', 'stdin': ''}}}]]
        if turn <= len(steps):
            return steps[turn - 1]
        return [{'function': {'name': 'finish', 'arguments': {'summary': f'Wrote main.py, it prints the table of {n}.'}}}]


class StoreWebUI(FakeWebUI):
    """FakeWebUI plus file storage: the job's archive upload (POST /api/v1/files/) and its read-back."""

    def __init__(self):
        self.uploads = 0
        super().__init__()

    def handle(self, conn, head, body):
        target = head.split(b' ', 2)[1] if b' ' in head else b''
        if head.startswith(b'POST ') and target.split(b'?', 1)[0] == b'/api/v1/files/':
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


def ps_field(pid, field):
    out = subprocess.run(['ps', '-o', f'{field}=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    return out


def footprint_kib(pid):
    """Physical footprint (what Activity Monitor shows as Memory), in KiB; '' when unavailable."""
    out = subprocess.run(['footprint', '-p', str(pid)], capture_output=True, text=True).stdout
    match = re.search(r'phys_footprint:\s*([\d.]+)\s*([KMG]B)', out) or re.search(r'Footprint:\s*([\d.]+)\s*([KMG]B)', out)
    if not match:
        return ''
    return round(float(match.group(1)) * {'KB': 1, 'MB': 1024, 'GB': 1024 * 1024}[match.group(2)])


def descendants(pid):
    out = subprocess.run(['ps', '-axo', 'pid=,ppid='], capture_output=True, text=True).stdout.split()
    children = {}
    for child, parent in zip(out[::2], out[1::2]):
        children.setdefault(int(parent), []).append(int(child))
    found, todo = [], [pid]
    while todo:
        for child in children.get(todo.pop(), []):
            found.append(child)
            todo.append(child)
    return found


def sample(proc, tmp):
    pid = proc.pid
    lsof = subprocess.run(['lsof', '-n', '-P', '-p', str(pid)], capture_output=True, text=True).stdout.splitlines()[1:]
    fds = sum(1 for line in lsof if re.match(r'\d+[urw ]', line.split()[3]) if len(line.split()) > 3)
    threads = len(subprocess.run(['ps', '-M', '-p', str(pid)], capture_output=True, text=True).stdout.splitlines()) - 1
    return {'rss_kib': int(ps_field(pid, 'rss') or 0), 'footprint_kib': footprint_kib(pid), 'fds': fds,
            'threads': threads, 'children': len(descendants(pid)),
            'tmp_entries': sum(1 for _ in tmp.rglob('*')) if tmp.exists() else 0}


def wait_idle(port, limit):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        answer = request(port, get('/earendel/task-loop'))
        try:
            if not json.loads(answer.split(b'\r\n\r\n', 1)[1]).get('turns'):
                return True
        except (ValueError, IndexError):
            pass
        time.sleep(0.25)
    return False


def outcome(fake, home, cid):
    """(job receipt state, final chat text) of the job of chat `cid`."""
    state = ''
    for path in (home / 'projects').glob('*/.earendel-jobs/*.json'):
        if not path.name.endswith('-evidence.json'):
            receipt = json.loads(path.read_text())
            if receipt.get('chat_id') == cid:
                state = receipt.get('state', '')
    chat = fake.chats.get(cid) or {}
    messages = (chat.get('history') or {}).get('messages') or {}
    text = ' '.join(str(m.get('content') or '') for m in messages.values() if m.get('role') == 'assistant')
    return state, text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', required=True, help="earendel-host binary, or 'python' for task_loop.py")
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--csv', required=True)
    parser.add_argument('--jobs', type=int, default=50)
    parser.add_argument('--idle-every', type=int, default=10)
    parser.add_argument('--idle-seconds', type=int, default=60)
    parser.add_argument('--python', default=PY312)
    parser.add_argument('--job-limit', type=int, default=300)
    args = parser.parse_args()
    scratch = Path(args.scratch).resolve()
    home, tmp = scratch / 'home', scratch / 'tmp'
    for sub in ('projects', 'diag', 'sandboxes', 'models'):
        (home / sub).mkdir(parents=True, exist_ok=True)
    tmp.mkdir(parents=True, exist_ok=True)
    webui, ollama, port = StoreWebUI(), JobOllama(), free_port()
    assert port not in LIVE and ollama.port not in LIVE and webui.port not in LIVE
    python = Path(args.python)
    env = {
        'PATH': f'{python.parent}:/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': str(home), 'TMPDIR': str(tmp) + '/',
        'PYTHONDONTWRITEBYTECODE': '1',
        'EARENDEL_CHAT_UPSTREAM': f'http://127.0.0.1:{webui.port}', 'OLLAMA_URL': f'http://127.0.0.1:{ollama.port}',
        'OLLAMA_MODELS': str(home / 'models'), 'EARENDEL_TEST_DIAGNOSTICS_OLLAMA': f'http://127.0.0.1:{ollama.port}',
        'EARENDEL_TEST_TASK_LOOP_PORT': str(port), 'EARENDEL_DIAGNOSTICS_DIR': str(home / 'diag'),
        'EARENDEL_PROJECTS_DIR': str(home / 'projects'),
        'EARENDEL_NATIVE_PROJECT_ACCESS': str(home / 'native-project-access'),
        'EARENDEL_CHAT_SANDBOX_DIR': str(home / 'sandboxes'), 'EARENDEL_SCRIPTS_DIR': os.environ.get('LEAK_SCRIPTS_DIR') or str(ROOT / 'scripts'),
        'EARENDEL_RESIDENT_ASSUME_OPEN': '1', 'EARENDEL_TEST_ISOLATION': '1', 'EARENDEL_AGENT_OFF': '1',
        # As mac-setup.sh's RUSTLAUNCH sets them.
        'EARENDEL_PYTHON': str(python), 'EARENDEL_PYTHON_VERSION': '3.12.14',
    }
    log = open(scratch / 'host.log', 'ab')
    argv = [str(python), '-B', str(HERE.parent / 'task_loop/run_python.py')] if args.host == 'python' else [args.host]
    proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=str(home),
                            start_new_session=True)
    rows, started = [], time.monotonic()
    out = open(args.csv, 'w', newline='')
    fields = ['row', 'kind', 'job', 'seconds', 'job_seconds', 'ok', 'rss_kib', 'footprint_kib', 'fds', 'threads',
              'children', 'tmp_entries', 'ollama_chats']
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()

    def record(kind, job, job_seconds='', ok=''):
        row = {'row': len(rows), 'kind': kind, 'job': job, 'seconds': round(time.monotonic() - started, 1),
               'job_seconds': job_seconds, 'ok': ok, 'ollama_chats': ollama.chats, **sample(proc, tmp)}
        rows.append(row)
        writer.writerow(row)
        out.flush()
        print(' '.join(f'{k}={row[k]}' for k in fields), flush=True)

    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if request(port, get('/earendel/task-loop'), timeout=3):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise SystemExit(f'host did not answer; see {scratch / "host.log"}')
        time.sleep(2)
        record('start', 0)
        for job in range(1, args.jobs + 1):
            n = job + 2
            mid, cid = f'm-leak-{job}', f'c-leak-{job}'
            seed(webui, cid, mid, [])
            text = f'costruiscimi un programma python che stampa la tabellina del {n}'
            t0 = time.monotonic()
            request(port, post('/api/chat/completions', chat_body(mid, cid, text),
                               AUTH + f'x-earendel-window: {WINDOW}\r\n'.encode()), timeout=60)
            time.sleep(0.5)
            idle = wait_idle(port, args.job_limit)
            state, final = outcome(webui, home, cid)
            ok = state if idle else f'busy:{state}'
            (scratch / 'answers').mkdir(exist_ok=True)
            (scratch / 'answers' / f'{job:03d}.txt').write_text(final)
            record('job', job, round(time.monotonic() - t0, 1), ok)
            if args.idle_every and job % args.idle_every == 0 and job < args.jobs:
                time.sleep(args.idle_seconds)
                record('idle', job)
        time.sleep(args.idle_seconds)
        record('idle', args.jobs)
    finally:
        with open(scratch / 'webui-requests.log', 'w') as handle:
            for head, body in webui.take_log():
                handle.write(head.split(b'\r\n', 1)[0].decode('latin-1') + f'  ({len(body)} bytes) '
                             + body[:300].decode('utf-8', 'replace').replace('\n', ' ') + '\n')
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        webui.close()
        ollama.close()
        out.close()
        log.close()
    jobs = [r for r in rows if r['kind'] == 'job']
    warm = jobs[min(10, len(jobs) // 5):]
    if len(warm) >= 2:
        xs = [r['job'] for r in warm]
        for key in ('rss_kib', 'fds', 'threads', 'children', 'tmp_entries'):
            ys = [r[key] for r in warm]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
            print(f'slope {key} over jobs {xs[0]}..{xs[-1]}: {slope:+.2f} per job (first {ys[0]}, last {ys[-1]})')
    print(f'{sum(r["ok"] == "verified_build" for r in jobs)}/{len(jobs)} jobs verified_build')
    return 0


if __name__ == '__main__':
    sys.exit(main())
