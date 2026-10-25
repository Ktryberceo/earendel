"""Differential: setup-runner.py (+ setup_diagnostics.py) vs `earendel-setup setup-runner`.

Each case runs a bash setup script through both runners. The Python runner is the unchanged
module with `setup_diagnostics.service_snapshot` replaced by `lambda: {}` (as the unit tests do,
so no real service is asked); the Rust runner gets `EARENDEL_DIAGNOSTIC_SERVICES_OFF=1`.
Compared: stdout protocol lines (heartbeats counted, not compared line by line; elapsed times,
run ids and folders masked), exit status, events.jsonl, summary.json (without run id, start
time, durations and the interpreter field), LEGGIMI.txt, and the exported ZIP (member names,
order, flags, compression, permissions and normalised contents). A final case sends SIGTERM to
each runner while its script waits on a background child: both must exit 130 and leave no child.
"""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PYTHON, SCRIPTS, SCRATCH, SETUP, Report, base_env, fresh  # noqa: E402

WORK = SCRATCH / 'runner'

HARNESS = '''import importlib.util, sys
sys.path.insert(0, sys.argv[1])
import setup_diagnostics
setup_diagnostics.service_snapshot = lambda: {}
spec = importlib.util.spec_from_file_location('setup_runner', sys.argv[1] + '/setup-runner.py')
runner = importlib.util.module_from_spec(spec); spec.loader.exec_module(runner)
sys.argv = ['setup-runner.py', *sys.argv[2:]]
raise SystemExit(runner.main())
'''

LONG = 'ab ' * 23500

SCRIPTS_BASH = {
    'ok': 'printf "EARENDEL_STAGE\\tcheck\\tControllo questo Mac.\\n"\necho "Ciao."\nprintf \'EARENDEL_MODEL {"phase":"downloading","message":"Scarico","detail":"","percent":12.5}\\n\'\nexit 0\n',
    'fail-7': 'printf "EARENDEL_STAGE\\tollama\\tPreparo il motore.\\n"\necho WEBUI_ADMIN_PASSWORD=PRIVATE-TEST\nsleep 1.2\nexit 7\n',
    'failure-line': 'printf "EARENDEL_STAGE\\tdocker\\tServizi.\\n"\nprintf "EARENDEL_FAILURE\\tDocker non è partito.\\n" >&2\nexit 1\n',
    'model-variants': ('printf \'EARENDEL_MODEL {"phase":"x","stage":"chat","password":"p","nested":{"api_key":"k","list":["alice@example.com"]}}\\n\'\n'
                       'printf \'EARENDEL_SETUP {"phase":"downloading"}\\n\'\nprintf \'EARENDEL_MODEL [1,2]\\n\'\nprintf \'EARENDEL_MODEL {oops\\n\'\n'
                       'printf \'EARENDEL_MODEL {"stage":null,"percent":1e400,"n":12345678901234567890}\\n\'\nprintf \'EARENDEL_SETUP\\n\'\nexit 3\n'),
    'carriage-returns': 'printf "a\\rb\\r\\rc\\n"\nprintf "  spaced  \\n\\n\\n"\nprintf "tail-without-newline"\n',
    # The pause lets both runners see the long run before the next write (their 64 KiB flush is
    # then the same; without it, where the line breaks depends on scheduling, on either side).
    'long-line': f'printf "{LONG}"\nsleep 0.4\nprintf "short\\n"\nexit 2\n',
    'malformed-stage': 'printf "EARENDEL_STAGE\\tonly-two\\n"\nsleep 0.3\necho after\nexit 0\n',
    'killed': 'echo before\nkill -9 $$\n',
    'invalid-utf8': 'printf "bad \\xff\\xfe bytes\\n"\nprintf "EARENDEL_MODEL {\\"m\\": \\"\\xc3\\"}\\n"\nexit 4\n',
    'unicode': 'echo "perché ✓ 𝔘 — /Users/someone/Library"\nexit 0\n',
    'empty': 'exit 0\n',
    'redaction': ('echo "Authorization: Bearer abc.def.ghi"\necho \'password="hunter2" token: zzz api-key=AKIA123 cookie=sess\'\n'
                  'echo "https://user:secret@host.example/path user@mail.example.org"\necho "$HOME/Library/x and /Users/bob/y"\n'
                  'echo "x_secret_y : \'quoted value\' passwd=[redacted] Token=\\"[redacted]\\""\nexit 5\n'),
    'stage-with-tabs': 'printf "EARENDEL_STAGE\\tmodels\\tPreparo\\tLight e\\tMedium\\n"\nexit 6\n',
    'many-lines': 'for i in $(seq 1 300); do echo "riga $i"; done\nexit 0\n',
    'missing-script': None,
}


def normalise_stdout(text, side_dir, run_id):
    lines, beats = [], 0
    for line in text.splitlines():
        if line.startswith('EARENDEL_HEARTBEAT '):
            beats += 1
            continue
        line = line.replace(str(side_dir), '<side>').replace(run_id, '<run>') if run_id else line.replace(str(side_dir), '<side>')
        line = re.sub(r'"elapsed_s": [0-9.e+-]+', '"elapsed_s": <t>', line)
        lines.append(line)
    return lines, beats > 0


def run_side(side, name, body, extra_env=None):
    side_dir = fresh(WORK / name / side)
    script = side_dir / 'setup.sh'
    if body is not None:
        script.write_text(body)
    env = base_env(EARENDEL_DIAGNOSTIC_ROOT=side_dir / 'logs', EARENDEL_DIAGNOSTIC_EXPORT_DIR=side_dir / 'export',
                   EARENDEL_APP_VERSION='test-1', EARENDEL_DIAGNOSTIC_SERVICES_OFF='1', **(extra_env or {}))
    harness = WORK / 'harness.py'
    if side == 'python':
        argv = [PYTHON, '-B', str(harness), str(SCRIPTS), str(script)]
    else:
        argv = [SETUP, 'setup-runner', str(script)]
    done = subprocess.run(argv, env=env, capture_output=True, timeout=60)
    logs = list((side_dir / 'logs').iterdir()) if (side_dir / 'logs').exists() else []
    run_id = logs[0].name if logs else ''
    stdout, beat = normalise_stdout(done.stdout.decode('utf-8', 'backslashreplace'), side_dir, run_id)
    files = {}
    if logs:
        folder = logs[0]
        for p in sorted(folder.iterdir()):
            text = p.read_text(errors='backslashreplace')
            if p.name == 'summary.json':
                data = json.loads(text)
                for k in ('run_id', 'started_at', 'elapsed_s'):
                    data.pop(k, None)
                data['machine'] = sorted(k for k in data['machine'] if k != 'python')
                text = json.dumps(data, ensure_ascii=False, indent=2)
            text = re.sub(r'"elapsed_s": [0-9.e+-]+', '"elapsed_s": <t>', text.replace(str(side_dir), '<side>').replace(run_id, '<run>'))
            files[p.name] = (text, oct(p.stat().st_mode & 0o777))
    archives = []
    for zp in sorted((side_dir / 'export').glob('*.zip')) if (side_dir / 'export').exists() else []:
        with zipfile.ZipFile(zp) as z:
            for info in z.infolist():
                content = z.read(info.filename).decode(errors='backslashreplace')
                if info.filename == 'summary.json':
                    data = json.loads(content)
                    for k in ('run_id', 'started_at', 'elapsed_s'):
                        data.pop(k, None)
                    data['machine'] = sorted(k for k in data['machine'] if k != 'python')
                    content = json.dumps(data)
                content = re.sub(r'"elapsed_s": [0-9.e+-]+', '"elapsed_s": <t>', content.replace(str(side_dir), '<side>').replace(run_id, '<run>'))
                archives.append((info.filename, info.compress_type, info.flag_bits, info.create_system, info.create_version,
                                 info.extract_version, info.external_attr, len(info.extra), content))
        archives.append(('mode', oct(zp.stat().st_mode & 0o777), zp.name.replace(run_id, '<run>')))
    return done.returncode, stdout, beat, done.stderr.decode(errors='backslashreplace'), files, archives


def cancel(report):
    """test_cancel_setup_stops_its_child_processes, for both runners."""
    outcomes = []
    for side in ('python', 'rust'):
        side_dir = fresh(WORK / 'cancel' / side)
        pidfile = side_dir / 'pid'
        script = side_dir / 'setup.sh'
        script.write_text(f'sleep 60 &\necho $! > "{pidfile}"\nwait\n')
        env = base_env(EARENDEL_DIAGNOSTIC_ROOT=side_dir / 'logs', EARENDEL_DIAGNOSTIC_EXPORT_DIR=side_dir / 'export',
                       EARENDEL_DIAGNOSTIC_SERVICES_OFF='1')
        argv = [PYTHON, '-B', str(WORK / 'harness.py'), str(SCRIPTS), str(script)] if side == 'python' else [SETUP, 'setup-runner', str(script)]
        runner = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5
        while not pidfile.exists() or not pidfile.read_text().strip():
            if time.monotonic() > deadline:
                break
            time.sleep(0.02)
        child = int(pidfile.read_text())
        runner.send_signal(signal.SIGTERM)
        code = runner.wait(timeout=10)
        out = runner.stdout.read().decode()
        deadline = time.monotonic() + 3
        status = 'alive'
        while time.monotonic() < deadline:
            status = subprocess.run(['ps', '-p', str(child), '-o', 'stat='], capture_output=True, text=True).stdout.strip()
            if not status or status.startswith('Z'):
                break
            time.sleep(0.05)
        exported = any(line.startswith('EARENDEL_DIAGNOSTIC ') for line in out.splitlines())
        outcomes.append((code, not status or status.startswith('Z'), exported))
    report.check('cancel', outcomes[0], outcomes[1])
    report.check('cancel-expected', outcomes[1], (130, True, True))


FRAGMENTS = ['password', 'PassWord', 'passwd', 'secret', 'SECRET_KEY', 'token', 'access_token', 'api_key', 'api-key', 'apikey', 'API-Key',
             'authorization', 'Authorization', 'cookie', 'Cookie', 'xcookie', 'paſſword', 'tOKen', '\u212aey', 'apı_key', 'ſecret',
             '=', ':', ' = ', ': ', '"', "'", '"', ' ', '  ', '\t', '\n', '\u00a0', '\u2003', ',', ';', '}', '{', 'value', 'hunter2',
             '[redacted]', '"[redacted]"', '[REDACTED]', 'Bearer ', 'bearer\t', 'abc.def', 'alice@example.com', 'x@y.co', 'a.b+c@d-e.org',
             'https://', 'http://', 'user:pw@', 'host.example/p', '/Users/', 'bob', '/Users/bob/Library', 'perché', '✓', '-', '_', 'x' * 30,
             '$HOME', 'é', '"', "'q'", '"q"', 'k', 'é=1']


def redaction(report):
    import random
    rng = random.Random(4242)
    home = str(Path(os.environ['HOME']))
    texts = []
    for _ in range(6000):
        parts = [rng.choice(FRAGMENTS) for _ in range(rng.randint(1, 14))]
        text = ''.join(parts).replace('$HOME', home)
        texts.append(text)
    texts += ['', home, home + '/x', 'password=' + 'x' * 300, 'token: "' + 'y' * 200]
    harness = WORK / 'redact_harness.py'
    harness.write_text('import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom setup_diagnostics import redact\n'
                       'print(json.dumps([redact(t) for t in json.load(sys.stdin)], ensure_ascii=False))\n')
    data = json.dumps(texts).encode()
    env = base_env()
    p = subprocess.run([PYTHON, '-B', str(harness), str(SCRIPTS)], input=data, env=env, capture_output=True, timeout=600)
    r = subprocess.run([SETUP, 'redact'], input=data, env=env, capture_output=True, timeout=600)
    assert p.returncode == 0, p.stderr
    expected, got = json.loads(p.stdout), json.loads(r.stdout)
    for i, (a, b) in enumerate(zip(expected, got)):
        report.check(f'redact {texts[i]!r}', a, b)
    report.check('redact count', len(expected), len(got))


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    redaction(Report('unused')) if False else None
    (WORK / 'harness.py').write_text(HARNESS)
    report = Report('setup-runner')
    for name, body in SCRIPTS_BASH.items():
        p = run_side('python', name, body)
        r = run_side('rust', name, body)
        for i, part in enumerate(('exit', 'stdout', 'heartbeat', 'stderr', 'files', 'zip')):
            report.check(f'{name}/{part}', p[i], r[i])
    cancel(report)
    red = Report('redact')
    redaction(red)
    sys.exit(report.done() | red.done())


if __name__ == '__main__':
    main()
