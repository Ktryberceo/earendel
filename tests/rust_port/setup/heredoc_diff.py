"""Differential: the python3 programs inside scripts/mac-setup.sh vs `earendel-setup mac-setup …`.

The Python side runs each program's text as it stands in mac-setup.sh (extracted here, never
edited): `stack_ready` (:93), the revision hash (:112), the revision check (:114), PYLAUNCH
(:131), PYRESIDENT (:168) and PYMONITOR (:355). PYMONITOR and `retire-monitors` read a fake `ps`
that lists only dummy processes this differential started (never the real resident monitor).
Compared: exit status, stdout, stderr (traceback tail); for the launchers, what the started
dummy observed (argv, interpreter, EARENDEL_CHAT_UPSTREAM, its own session, stdin, open
descriptors), the pid file and the log; for PYMONITOR, which dummies received SIGTERM.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BIN, PYTHON, ROOT, SCRIPTS, SCRATCH, SETUP, Report, base_env, fresh, run, tail  # noqa: E402

WORK = SCRATCH / 'heredoc'
TEXT = (ROOT / 'scripts' / 'mac-setup.sh').read_text()


def inline(after, start="python3 -c '", end="'"):
    """The `python3 -c '…'` program that follows `after` in mac-setup.sh."""
    i = TEXT.index(after)
    j = TEXT.index(start, i) + len(start)
    k = TEXT.index(end, j)
    return TEXT[j:k]


def heredoc(tag):
    m = re.search(rf"<<'{tag}'\n(.*?)\n{tag}\n", TEXT, re.S)
    return m.group(1)


STACK_READY = inline('stack_ready() {')
REVISION = inline('expected="$(python3 -c', start="python3 -c '")
REVISION_MATCH = inline('if printf \'%s\' "$live" | python3 -c', start="python3 -c '")
PYLAUNCH, PYRESIDENT, PYMONITOR = heredoc('PYLAUNCH'), heredoc('PYRESIDENT'), heredoc('PYMONITOR')

STATUS_INPUTS = ['{"upstream": true}', '{"upstream": false}', '{"upstream": 1}', '{"upstream": "true"}', '{}', '[]', '"x"', '',
                 'not json', '{"upstream": true} extra', '  {"upstream": true}\n', '{"upstream": true, "revision": "abc"}',
                 '{"revision": "abc"}', '{"revision": "ABC"}', '{"revision": null}', '{"revision": ["abc"]}', '[1]', '7', 'null',
                 '﻿{"upstream": true}', '{"upstream": true, "upstream": false}', '[' * 100000, '\xff']

DUMMY = '''import json, os, sys
info = {"argv": sys.argv[1:], "exe": sys.executable, "upstream": os.environ.get("EARENDEL_CHAT_UPSTREAM"),
        "own_session": os.getsid(0) == os.getpid(), "stdin": os.path.realpath("/dev/fd/0") if os.path.exists("/dev/fd/0") else None,
        "stdin_null": os.stat("/dev/null").st_rdev == os.fstat(0).st_rdev,
        "fds": sorted(int(f) for f in os.listdir("/dev/fd") if int(f) > 2 and not os.path.isdir(f"/dev/fd/{f}"))}
print("dummy says hello", flush=True)
with open(os.environ["DUMMY_OUT"], "w") as out:
    json.dump(info, out)
'''


def statuses(report):
    for i, text in enumerate(STATUS_INPUTS):
        data = text.encode('utf-8', 'surrogateescape') if text != '\xff' else b'\xff'
        p = run([PYTHON, '-c', STACK_READY], base_env(), stdin=data)
        r = run([SETUP, 'mac-setup', 'stack-ready'], base_env(), stdin=data)
        report.check(f'stack-ready {i}', (p[0], p[1]), (r[0], r[1]))
        for expected in ('abc', 'ABC', ''):
            p = run([PYTHON, '-c', REVISION_MATCH, expected], base_env(), stdin=data)
            r = run([SETUP, 'mac-setup', 'revision-matches', expected], base_env(), stdin=data)
            report.check(f'revision-matches {i} {expected!r}', (p[0], p[1]), (r[0], r[1]))
    p = run([PYTHON, '-c', REVISION_MATCH], base_env(), stdin=b'{"revision": "x"}')
    r = run([SETUP, 'mac-setup', 'revision-matches'], base_env(), stdin=b'{"revision": "x"}')
    report.check('revision-matches no expected', (p[0], p[1], tail(p[2])), (r[0], r[1], tail(r[2])))


def revisions(report):
    repo_script = SCRIPTS / 'task_loop.py'
    copy = fresh(WORK / 'scripts-copy')
    shutil.copytree(SCRIPTS, copy, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    missing = fresh(WORK / 'scripts-missing')
    shutil.copytree(SCRIPTS, missing, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    (missing / 'verification-fixtures' / 'extended-v1.json').unlink()
    changed = fresh(WORK / 'scripts-changed')
    shutil.copytree(SCRIPTS, changed, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    (changed / 'chat_context.py').write_bytes((changed / 'chat_context.py').read_bytes() + b'\n')
    for label, script in (('repo', repo_script), ('copy', copy / 'task_loop.py'), ('missing', missing / 'task_loop.py'),
                          ('changed', changed / 'task_loop.py'), ('nonexistent-script', WORK / 'nowhere' / 'task_loop.py')):
        p = run([PYTHON, '-c', REVISION, str(script)], base_env())
        r = run([SETUP, 'mac-setup', 'revision', str(script)], base_env())
        report.check(f'revision {label}', (p[0], p[1], tail(p[2])), (r[0], r[1], tail(r[2])))


def launchers(report):
    BIN.mkdir(parents=True, exist_ok=True)
    py3 = BIN / 'python3'
    if py3.exists() or py3.is_symlink():
        py3.unlink()
    py3.symlink_to(PYTHON)
    for name, program, rust_args in (('PYLAUNCH', PYLAUNCH, 'launch-task-loop'), ('PYRESIDENT', PYRESIDENT, 'spawn-resident')):
        results = []
        for side in ('python', 'rust'):
            folder = fresh(WORK / name / side)
            script = folder / 'dummy.py'
            script.write_text(DUMMY)
            support = folder / 'support'
            support.mkdir()
            target = support if name == 'PYLAUNCH' else support / 'resident-model.log'
            out = folder / 'observed.json'
            env = base_env(DUMMY_OUT=out, EARENDEL_CHAT_UPSTREAM='http://example.invalid' if side else None)
            if name == 'PYLAUNCH':
                (support / 'task-loop.log').write_text('earlier line\n')
            if side == 'python':
                # As mac-setup.sh runs it: `python3` found on PATH (so sys.executable is that path).
                code, stdout, err = run([str(py3), '-', str(script), str(target)], env, stdin=program.encode())
            else:
                code, stdout, err = run([SETUP, 'mac-setup', rust_args, str(script), str(target)], env)
            deadline = time.monotonic() + 10
            while not out.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(0.1)
            observed = json.loads(out.read_text()) if out.exists() else None
            if observed:
                observed['argv'] = [a.replace(str(folder), '<side>') for a in observed['argv']]
            files = {}
            for p in sorted(support.iterdir()):
                text = p.read_text()
                files[p.name] = 'pid' if p.name == 'task-loop.pid' and re.fullmatch(r'\d+\n', text) else text
            results.append((code, stdout, tail(err), observed, files))
        report.check(name, results[0], results[1])


def monitors(report):
    bin_dir = BIN
    dummies = fresh(WORK / 'monitors')
    holder = dummies / 'resident_model.py'
    holder.write_text('import time\nwhile True: time.sleep(1)\n')
    for side in ('python', 'rust'):
        procs = []
        # Two real monitors-to-be (python …/resident_model.py hold), one look-alike that is not
        # python, one with another argument.
        for argv in ([PYTHON, str(holder), 'hold'], [PYTHON, str(holder), 'hold'], ['/bin/sleep', '30'], [PYTHON, str(holder), 'watch']):
            procs.append(subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        lines = [f'{procs[0].pid} {PYTHON} {holder} hold', f'  {procs[1].pid} {PYTHON.upper()} {holder} hold   ',
                 f'{procs[2].pid} /bin/sleep 30 /resident_model.py hold', f'{procs[3].pid} {PYTHON} {holder} watch',
                 '99999990 /usr/bin/python3 /gone/resident_model.py hold', 'garbage line']
        ps = bin_dir / 'ps'
        ps.write_text('#!/bin/bash\ncat <<\'EOF\'\n' + '\n'.join(lines) + '\nEOF\n')
        ps.chmod(0o755)
        if side == 'python':
            code, out, err = run([PYTHON, '-B', '-'], base_env(), stdin=PYMONITOR.encode())
        else:
            code, out, err = run([SETUP, 'mac-setup', 'retire-monitors'], base_env())
        time.sleep(0.3)
        killed = [p.poll() is not None for p in procs]
        for p in procs:
            if p.poll() is None:
                p.terminate()
            p.wait()
        ps.unlink()
        if side == 'python':
            python_result = (code, out, tail(err), killed)
        else:
            report.check('PYMONITOR', python_result, (code, out, tail(err), killed))
    bad = bin_dir / 'ps'
    bad.write_text('#!/bin/bash\necho "abc /x/python /y/resident_model.py hold"\n')
    bad.chmod(0o755)
    p = run([PYTHON, '-B', '-'], base_env(), stdin=PYMONITOR.encode())
    r = run([SETUP, 'mac-setup', 'retire-monitors'], base_env())
    bad.unlink()
    report.check('PYMONITOR bad pid', (p[0], p[1], tail(p[2])), (r[0], r[1], tail(r[2])))


def main():
    report = Report('mac-setup-heredocs')
    statuses(report)
    revisions(report)
    launchers(report)
    monitors(report)
    sys.exit(report.done())


if __name__ == '__main__':
    main()
