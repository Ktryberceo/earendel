"""Differential: the same scripted MCP sessions against the Python and the Rust server, every line.

    EARENDEL_HOST_BIN=<earendel-host> python3 -B tests/rust_port/mcp/mcp_diff.py --scratch <dir>

Python: `scripts/earendel_mcp.py` unchanged (python_server.py only gives it the fake job);
Rust: `earendel-host mcp`. Both get the same fake job (fake_job.py) through the runner seam, so no
model and no network is involved; 127.0.0.1:11434 is refused in the Python processes.

Each session is a list of steps; after each `send` the driver sends a sync `ping` and takes every
reply line before the sync reply as that step's output, so a step that gets no reply records
nothing and a crash records EOF and the exit status. `poll` repeats `build_status` until a
condition holds and records the last reply only (how many polls a build needs is timing).
Normalised before diffing: build ids (in order of appearance) and the session's projects folder.
Also compared: the folders the session left in `<projects>/mcp`, and the exit status at EOF.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PY = os.environ.get('EARENDEL_PARITY_PYTHON',
                    '/Users/user/Repos/Formray/earendel/output/dist-0.2.23/Earendel.app/'
                    'Contents/Resources/python/bin/python3')
SYNC = '\x00sync'
MAX_REQUEST = 20_000


def rpc(ident, method, params=None, **extra):
    message = {'jsonrpc': '2.0', 'id': ident, 'method': method}
    if params is not None:
        message['params'] = params
    message.update(extra)
    # Raw UTF-8 on the wire, except lone surrogates, which only a JSON escape can carry.
    return re.sub('[\ud800-\udfff]', lambda m: f'\\u{ord(m.group()):04x}', json.dumps(message, ensure_ascii=False))


def call(ident, name, arguments=None, raw_arguments=False):
    params = {'name': name}
    if arguments is not None or raw_arguments:
        params['arguments'] = arguments
    return rpc(ident, 'tools/call', params)


def start(ident, request, language='python', name=None):
    arguments = {'request': request, 'language': language}
    if name is not None:
        arguments['name'] = name
    return call(ident, 'start_build', arguments)


class Proc:
    def __init__(self, argv, env):
        self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        env=env)
        self.lines, self.cond, self.eof = [], threading.Condition(), False
        self.stderr = b''
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()
        self.sync = 0

    def _read(self):
        for line in self.process.stdout:
            with self.cond:
                self.lines.append(line)
                self.cond.notify_all()
        with self.cond:
            self.eof = True
            self.cond.notify_all()

    def _read_err(self):
        self.stderr = self.process.stderr.read()

    def write(self, data):
        try:
            self.process.stdin.write(data)
            self.process.stdin.flush()
            return True
        except (BrokenPipeError, OSError):
            return False

    def exchange(self, data, timeout=30):
        """Send `data` (bytes), then a sync ping; the reply lines before the sync reply."""
        self.sync += 1
        marker = f'{SYNC}{self.sync}'
        sync = (json.dumps({'jsonrpc': '2.0', 'id': marker, 'method': 'ping'}) + '\n').encode()
        if not data.endswith(b'\n'):
            data += b'\n'
        self.write(data)
        self.write(sync)
        deadline = time.monotonic() + timeout
        out = []
        with self.cond:
            while True:
                while self.lines:
                    line = self.lines.pop(0)
                    if json.dumps(marker).encode() in line:
                        return out
                    out.append(line)
                if self.eof:
                    self.process.wait()
                    out.append(f'<EOF exit {self.process.returncode}>'.encode())
                    return out
                if not self.cond.wait(max(0.0, deadline - time.monotonic())):
                    out.append(b'<TIMEOUT>')
                    return out

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            code = self.process.wait(30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            code = 'killed'
        return code


def build_ids(lines):
    ids = []
    for line in lines:
        ids += re.findall(rb'"build_id": "([0-9a-f]{12})"', line)
    return ids


def run_session(name, steps, argv, env, control):
    """Run one session; returns the transcript (list of (step, lines)) and the end state."""
    control.mkdir(parents=True, exist_ok=True)
    proc = Proc(argv, env)
    transcript, ids = [], []
    for index, step in enumerate(steps):
        kind = step[0]
        if kind == 'send':
            data = step[1] if isinstance(step[1], bytes) else step[1].encode('utf-8', 'surrogatepass')
            lines = proc.exchange(data)
            ids += [i.decode() for i in build_ids(lines)]
        elif kind == 'poll':
            _, ref, until = step
            build_id = ids[ref] if isinstance(ref, int) else ref
            deadline, lines = time.monotonic() + 30, []
            while time.monotonic() < deadline:
                lines = proc.exchange(call(9000 + index, 'build_status', {'build_id': build_id}).encode())
                try:
                    report = json.loads(lines[0])['result']['structuredContent']
                except (ValueError, KeyError, IndexError):
                    break
                if until(report):
                    break
                time.sleep(0.02)
            else:
                lines.append(b'<POLL TIMEOUT>')
        elif kind == 'ready':
            deadline = time.monotonic() + 30
            while not (control / f'ready-{step[1]}').exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            lines = []
        elif kind == 'release':
            (control / f'release-{step[1]}').write_text('')
            lines = []
        else:
            raise ValueError(kind)
        transcript.append((index, lines))
    code = proc.close()
    return transcript, ids, code, proc.stderr


def normalise(transcript, ids, projects):
    mapping = {}
    for build_id in ids:
        mapping.setdefault(build_id, f'<id{len(mapping) + 1}>')
    out = []
    for index, lines in transcript:
        for line in lines:
            text = line.decode('utf-8', 'surrogateescape')
            text = text.replace(str(projects), '<projects>')
            for build_id, label in mapping.items():
                text = text.replace(build_id, label)
            out.append(f'{index}: {text.rstrip(chr(10))}')
    return out, mapping


def folders(projects, mapping):
    root = projects / 'mcp'
    if not root.is_dir():
        return []
    names = []
    for path in sorted(root.iterdir()):
        name = path.name
        for build_id, label in mapping.items():
            name = name.replace(build_id, label)
        names.append(name)
    return sorted(names)


def done(report):
    return report.get('state') == 'done'


def has_progress(report):
    return bool(report.get('progress'))


def sessions():
    """name -> (steps, extra env)."""
    big = '[' * 500 + ']' * 500
    s = {}
    s['initialize'] = ([
        ('send', rpc(1, 'initialize', {'protocolVersion': PROTOCOL_CLIENT, 'capabilities': {}})),
        ('send', json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'})),
        ('send', rpc(2, 'tools/list')),
        ('send', rpc(3, 'ping')),
        ('send', rpc('a-string-id', 'ping')),
        ('send', rpc(0, 'ping')),
        ('send', rpc(-1.5, 'ping')),
        ('send', '{"jsonrpc": "2.0", "id": 123456789012345678901234567890, "method": "ping"}'),
        ('send', '{"jsonrpc": "2.0", "id": 1E400, "method": "ping"}'),
        ('send', '{"jsonrpc": "2.0", "id": 1.0, "method": "ping"}'),
        ('send', '{"jsonrpc": "2.0", "id": 1e16, "method": "ping"}'),
        ('send', rpc([1, {'a': None}], 'ping')),
        ('send', rpc({'x': 1}, 'ping')),
        ('send', rpc(True, 'ping')),
        ('send', rpc(False, 'tools/list')),
        ('send', rpc(None, 'ping')),
        ('send', json.dumps({'jsonrpc': '2.0', 'method': 'tools/call',
                             'params': {'name': 'start_build', 'arguments': {'request': 'ok x', 'language': 'python'}}})),
        ('send', json.dumps({'id': 4, 'method': 'initialize'})),
        ('send', rpc(5, 'initialize', [1, 2])),
        ('send', rpc(' é😀', 'ping')),
    ], {})
    s['bad_json'] = ([
        ('send', 'not json'), ('send', '{'), ('send', '[1,2'), ('send', '"str"'), ('send', '42'), ('send', '[]'),
        ('send', 'null'), ('send', '   '), ('send', '\t'), ('send', '\x1c'), ('send', '\x85'), ('send', ' '),
        ('send', '　x'), ('send', 'NaN'), ('send', '{"jsonrpc":"2.0","id":NaN,"method":"ping"}'),
        ('send', '{"id":Infinity,"method":"ping"}'), ('send', '{"id":-Infinity,"method":"nope"}'),
        ('send', '{"id":1,"method":"ping"} trailing'), ('send', '﻿{"id":1,"method":"ping"}'),
        ('send', '{"id":1,"method":"ping","id":2}'), ('send', b'{"id":7,"method":"ping"}\r\n'),
        ('send', b'{"id":8,\r"method":"ping"}\n'), ('send', '{"id": 9, "method": "ping", "params": ' + big + '}'),
        ('send', '{"id":"\\u00e9","method":"\\u0070ing"}'), ('send', '{"id":"\\ud83d\\ude00","method":"ping"}'),
        ('send', "{'id': 1, 'method': 'ping'}"), ('send', '{"id": 01, "method": "ping"}'),
        ('send', '{"id": 1, "method": "ping",}'), ('send', '{"id": "\x01", "method": "ping"}'),
        ('send', b'{"id": 10, "method": "ping"}\n{"id": 11, "method": "ping"}\n\n\n{"id": 12, "method": "x"}'),
    ], {})
    s['unknown_method'] = ([
        ('send', rpc(1, 'resources/list')), ('send', json.dumps({'jsonrpc': '2.0', 'id': 2})),
        ('send', rpc(3, 5)), ('send', rpc(4, None)), ('send', rpc(5, ['a'])), ('send', rpc(6, {'a': 1, 'b': [True]})),
        ('send', rpc(7, 1.0)), ('send', rpc(8, 1e16)), ('send', rpc(9, True)), ('send', rpc(10, 'PING')),
        ('send', rpc(11, 'unicode é😀')), ('send', rpc(12, 'bell\x07\x7f\u0085')), ('send', rpc(13, '')),
        ('send', rpc(14, 'tools/list ')), ('send', rpc(15, 1e-5)), ('send', rpc(16, -0.0)), ('send', rpc(17, 10 ** 30)),
        ('send', '{"id": 18, "method": 1.5e300}'), ('send', '{"id": 19, "method": NaN}'),
    ], {})
    bad = [
        {'request': '', 'language': 'python'}, {'request': '  \n\t', 'language': 'python'},
        {'request': '　 ', 'language': 'python'}, {'request': None, 'language': 'python'},
        {'request': 5, 'language': 'python'}, {'request': ['x'], 'language': 'python'},
        {'request': 'x' * (MAX_REQUEST + 1), 'language': 'python'}, {'request': 'é' * (MAX_REQUEST + 1), 'language': 'python'},
        {'request': 'x', 'language': 'cobol'}, {'request': 'x', 'language': None}, {'request': 'x', 'language': 'Python'},
        {'request': 'x', 'language': ['python']}, {'request': 'x', 'language': 5}, {'request': 'x'}, {'language': 'rust'},
        {}, {'request': '', 'language': 'cobol'},
    ]
    steps = [('send', call(100 + i, 'start_build', a)) for i, a in enumerate(bad)]
    steps += [('send', call(200, 'start_build')), ('send', call(201, 'start_build', None, raw_arguments=True)),
              ('send', call(202, 'start_build', [], raw_arguments=True)), ('send', call(203, 'start_build', '', raw_arguments=True)),
              ('send', call(204, 'start_build', 0, raw_arguments=True)), ('send', rpc(205, 'tools/call')),
              ('send', rpc(206, 'tools/call', None)), ('send', rpc(207, 'tools/call', [])), ('send', rpc(208, 'tools/call', {})),
              ('send', rpc(209, 'tools/call', {'name': 5})), ('send', rpc(210, 'tools/call', {'name': ['start_build']})),
              ('send', rpc(211, 'tools/call', {'name': 'rm_rf', 'arguments': [1]})),
              ('send', rpc(212, 'tools/call', {'name': 'rm_rf', 'arguments': 'x'})),
              ('send', rpc(213, 'tools/call', {'name': 'START_BUILD'})), ('send', rpc(214, 'tools/call', {'name': None}))]
    for i, build_id in enumerate(['nope', 5, None, 1.5, True, 'x' * 100, "it's", 'quote"s', 'both\'"', '\n\t\\',
                                  'é😀', '\u0085­​', 'a\ud800b', '', 'ab' * 30 + "'", 10 ** 30, -0.0, 1e300]):
        steps.append(('send', call(300 + i, 'build_status', {'build_id': build_id})))
    steps.append(('send', call(400, 'build_status')))
    steps.append(('send', call(401, 'build_status', {'build_id': '0123456789ab'})))
    s['bad_arguments'] = (steps, {})
    s['second_start'] = ([
        ('send', start(1, 'hold:A Scrivi un programma', 'python', 'Somma CSV')),
        ('ready', 'A'),
        ('poll', 0, has_progress),
        ('send', start(2, 'due', 'rust')),
        ('send', start(3, '', 'rust')),
        ('send', start(4, 'tre', 'cobol')),
        ('release', 'A'),
        ('poll', 0, done),
        ('send', start(5, 'ok quattro', 'node')),
        ('poll', 1, done),
        ('send', call(6, 'build_status', {'build_id': None})),
    ], {})
    verdicts = [('ok files', 'python', 'Città dei Ñandú'), ('many files', 'rust', None), ('chatty', 'node', ''),
                ('fail', 'python', None), ('noreason', 'python', '!!!'), ('emptyreason', 'python', None),
                ('numreason', 'python', None), ('listreason', 'rust', 'x' * 60), ('truthy', 'python', None),
                ('nondict', 'python', None), ('nullresult', 'python', None),
                ('plain   Ünïcode request — with spaces', 'python', None), ('   leading spaces', 'python', None),
                ('é' * MAX_REQUEST, 'python', None), ('ok', 'python', None)]
    steps = []
    for i, (request, language, name) in enumerate(verdicts):
        steps += [('send', start(500 + i, request, language, name)), ('poll', i, done)]
    s['verdicts'] = (steps, {})
    crashes = ['crash', 'longcrash', 'emptycrash', 'die', 'kill']
    steps = []
    for i, request in enumerate(crashes):
        steps += [('send', start(600 + i, request, 'python')), ('poll', i, done)]
    steps.append(('send', start(650, 'ok after the crashes', 'rust')))
    steps.append(('poll', len(crashes), done))
    s['crashes'] = (steps, {})
    s['model_and_root'] = ([('send', start(1, 'ok model', 'python')), ('poll', 0, done)],
                           {'EARENDEL_MCP_MODEL': 'custom:tag', 'PROJECTS_SUFFIX': '//./sub/'})
    s['default_root'] = ([('send', start(1, 'ok home', 'python', 'Home')), ('poll', 0, done)],
                         {'EARENDEL_MCP_MODEL': '', 'NO_PROJECTS_DIR': '1'})
    ping = rpc(99, 'ping')
    malformed = {
        'malformed_params_list': rpc(1, 'tools/call', [1]),
        'malformed_params_string': rpc(1, 'tools/call', 'start_build'),
        'malformed_arguments_list': call(1, 'start_build', [1], raw_arguments=True),
        'malformed_status_arguments_string': call(1, 'build_status', 'x', raw_arguments=True),
        'malformed_build_id_list': call(1, 'build_status', {'build_id': [1]}),
        'malformed_build_id_dict': call(1, 'build_status', {'build_id': {}}),
        'malformed_name_int': start(1, 'ok', 'python', 5),
        'malformed_name_true': start(1, 'ok', 'python', True),
        'malformed_huge_int': '{"id": 1, "method": "ping", "params": ' + '9' * 5000 + '}',
        'malformed_deep_nesting': '{"id": 1, "method": "ping", "params": ' + '[' * 20000 + ']' * 20000 + '}',
        'malformed_invalid_utf8': b'{"id": 1, "method": "\xff\xfe"}',
        'malformed_lone_surrogate_echo': '{"id": 1, "method": "a\\udc80"}',
        'malformed_lone_surrogate_id': '{"id": "\\ud800", "method": "ping"}',
        'malformed_name_int_tool': rpc(1, 'tools/call', {'name': 7}),
        'malformed_name_true_tool': rpc(1, 'tools/call', {'name': True}),
        'malformed_arguments_null': call(1, 'start_build', None, raw_arguments=True),
        'malformed_request_null': call(1, 'start_build', {'request': None, 'language': 'python'}),
        'malformed_status_missing_id': call(1, 'build_status', {}),
        'malformed_deep_array_top': '[' * 20000 + ']' * 20000,
        'malformed_unknown_tool_surrogate': rpc(1, 'tools/call', {'name': 'a\udc80'}),
        'malformed_bool_id': '{"jsonrpc": "2.0", "id": true, "method": "ping"}',
        'malformed_float_id': '{"jsonrpc": "2.0", "id": 1.0, "method": "ping"}',
    }
    for name, line in malformed.items():
        s[name] = ([('send', rpc(0, 'ping')), ('send', line), ('send', ping)], {})
    return s


PROTOCOL_CLIENT = '2025-06-18'


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--only', default='')
    args = parser.parse_args(argv)
    scratch = Path(args.scratch).resolve()
    binary = os.environ.get('EARENDEL_HOST_BIN') or str(ROOT / 'host' / 'target' / 'release' / 'earendel-host')
    servers = {'python': [PY, '-B', str(HERE / 'python_server.py')], 'rust': [binary, 'mcp']}
    runner = json.dumps([PY, '-B', str(HERE / 'fake_job.py')])
    total_lines, differences, report = 0, 0, []
    for name, (steps, extra) in sessions().items():
        if args.only and name not in args.only.split(','):
            continue
        results = {}
        for server, command in servers.items():
            base = scratch / 'diff' / name / server
            if base.exists():
                shutil.rmtree(base)
            home, projects = base / 'home', base / 'projects'
            home.mkdir(parents=True)
            env = {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'LANG': 'en_US.UTF-8', 'LC_ALL': 'en_US.UTF-8',
                   'PYTHONDONTWRITEBYTECODE': '1', 'EARENDEL_TEST_ISOLATION': '1', 'EARENDEL_MCP_RUNNER': runner,
                   'FAKE_JOB_CONTROL': str(base / 'control'), 'OLLAMA_URL': 'http://127.0.0.1:9'}
            env['EARENDEL_PROJECTS_DIR'] = str(projects) + extra.get('PROJECTS_SUFFIX', '')
            if extra.get('NO_PROJECTS_DIR'):
                del env['EARENDEL_PROJECTS_DIR']
                projects = home / 'Library' / 'Application Support' / 'Earendel' / 'Projects'
            if 'EARENDEL_MCP_MODEL' in extra:
                env['EARENDEL_MCP_MODEL'] = extra['EARENDEL_MCP_MODEL']
            transcript, ids, code, stderr = run_session(name, steps, command, env, base / 'control')
            lines, mapping = normalise(transcript, ids, projects)
            results[server] = (lines, folders(projects / 'sub' if extra.get('PROJECTS_SUFFIX') else projects, mapping),
                               code, stderr)
        (pl, pf, pc, pe), (rl, rf, rc, re_) = results['python'], results['rust']
        diff = [f'  line {i}: python {a!r}\n          rust   {b!r}' for i, (a, b) in enumerate(zip(pl, rl)) if a != b]
        if len(pl) != len(rl):
            diff.append(f'  line count: python {len(pl)}, rust {len(rl)}')
        if pf != rf:
            diff.append(f'  folders: python {pf} rust {rf}')
        if pc != rc:
            diff.append(f'  exit: python {pc} rust {rc}')
        total_lines += len(pl)
        differences += len(diff)
        report.append(f'{name}: {len(pl)} lines, {len(pf)} folders, exit {pc}, {len(diff)} differences')
        for line in diff:
            report.append(line)
        if pe.strip() or re_.strip():
            report.append(f'  stderr python: {pe.decode(errors="replace").strip().splitlines()[-1:]}')
            report.append(f'  stderr rust:   {re_.decode(errors="replace").strip().splitlines()[-1:]}')
        (scratch / 'diff' / name / 'python.txt').write_text('\n'.join(pl) + '\n', errors='surrogateescape')
        (scratch / 'diff' / name / 'rust.txt').write_text('\n'.join(rl) + '\n', errors='surrogateescape')
    print('\n'.join(report))
    print(f'TOTAL: {len(report)} report rows, {total_lines} lines compared, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
