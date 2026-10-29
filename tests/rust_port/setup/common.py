"""Shared helpers for the earendel-setup differentials (tests/rust_port/setup/*_diff.py).

Every differential runs the unchanged script under the interpreter the app ships (CPython
3.12.14, `-B`, PYTHONDONTWRITEBYTECODE=1) and the `earendel-setup` subcommand that replaces it,
with the same arguments, environment and local fakes, and compares what a caller can observe.
HOME must be a scratch folder; nothing reaches the real Open WebUI (47322), Ollama (11434),
Docker or the internet: every URL points at a loopback fake started here, and `docker`,
`sysctl` and `vm_stat` resolve to fake executables in a scratch `bin` folder first on PATH.

    HOME=<scratch>/home EARENDEL_SETUP=<target>/debug/earendel-setup \
        <app python3.12> -B tests/rust_port/setup/<area>_diff.py
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPTS = ROOT / 'scripts'
HOME = Path(os.environ['HOME'])
assert 'scratchpad' in str(HOME) or '/tmp' in str(HOME), 'run with HOME=<scratch>/home'
assert sys.version_info[:2] == (3, 12), 'run with the app interpreter (CPython 3.12.14)'
PYTHON = sys.executable
SETUP = os.environ['EARENDEL_SETUP']
SCRATCH = HOME.parent / 'diff-work'
BIN = SCRATCH / 'bin'


def fresh(path):
    """An empty folder under the differential's own scratch area (never outside it)."""
    path = Path(path)
    assert str(path).startswith(str(SCRATCH)), path
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def base_env(**extra):
    env = {
        'HOME': str(HOME),
        'PATH': f'{BIN}:/usr/bin:/bin:/usr/sbin:/sbin',
        'PYTHONDONTWRITEBYTECODE': '1',
        'LANG': 'en_US.UTF-8',
        'TMPDIR': str(SCRATCH / 'tmp'),
        'CHAT_URL': 'http://127.0.0.1:9',
        'OLLAMA_URL': 'http://127.0.0.1:9',
    }
    (SCRATCH / 'tmp').mkdir(parents=True, exist_ok=True)
    env.update({k: str(v) for k, v in extra.items() if v is not None})
    return env


def run(argv, env, stdin=None, cwd=None, timeout=120):
    done = subprocess.run(argv, input=stdin, env=env, cwd=cwd or SCRATCH, capture_output=True, timeout=timeout)
    return done.returncode, done.stdout, done.stderr


def python(script, args, env, **kw):
    return run([PYTHON, '-B', str(script), *args], env, **kw)


def rust(subcommand, args, env, **kw):
    return run([SETUP, subcommand, *args], env, **kw)


def tail(stderr):
    """What a caller can compare of stderr: plain lines, or a traceback's final exception text
    (the frames above it are interpreter detail; Rust prints `Traceback` and that text)."""
    text = stderr.decode('utf-8', 'backslashreplace')
    marker = 'Traceback (most recent call last):\n'
    if marker not in text:
        return text
    before, _, last = text.rpartition(marker)
    lines = last.split('\n')
    i = 0
    while i < len(lines) and (lines[i].startswith(' ') or lines[i] == ''):
        i += 1
    return before.split(marker)[0] + 'Traceback\n' + '\n'.join(lines[i:]).rstrip('\n')


def fake_tools():
    """docker/sysctl/vm_stat fakes: each logs its argv and stdin, answers from $FAKE_DIR files."""
    BIN.mkdir(parents=True, exist_ok=True)
    docker = BIN / 'docker'
    docker.write_text('''#!/bin/bash
dir="${FAKE_DIR:?}"
n=$(ls "$dir"/docker-call-* 2>/dev/null | wc -l | tr -d ' ')
n=$((n + 1))
{ printf '%s\\n' "$@"; printf -- '--stdin--\\n'; if [ "${1:-}" = exec ]; then cat; fi; } > "$dir/docker-call-$n"
if [ -f "$dir/docker-out-$n" ]; then cat "$dir/docker-out-$n"; elif [ -f "$dir/docker-out" ]; then cat "$dir/docker-out"; fi
if [ -f "$dir/docker-err-$n" ]; then cat "$dir/docker-err-$n" >&2; fi
rc=0
if [ -f "$dir/docker-rc-$n" ]; then rc=$(cat "$dir/docker-rc-$n"); elif [ -f "$dir/docker-rc" ]; then rc=$(cat "$dir/docker-rc"); fi
exit "$rc"
''')
    docker.chmod(0o755)
    sysctl = BIN / 'sysctl'
    sysctl.write_text('#!/bin/bash\ncat "${FAKE_DIR:?}/memsize" 2>/dev/null || echo 68719476736\n')
    sysctl.chmod(0o755)
    vm = BIN / 'vm_stat'
    vm.write_text('#!/bin/bash\ncat "${FAKE_DIR:?}/vm_stat" 2>/dev/null || printf "Mach Virtual Memory Statistics: (page size of 16384 bytes)\\nPages free: 3000000.\\nPages inactive: 1000.\\nPages speculative: 1000.\\n"\n')
    vm.chmod(0o755)


def docker_calls(fake_dir):
    calls = []
    for p in sorted(Path(fake_dir).glob('docker-call-*'), key=lambda p: int(p.name.rsplit('-', 1)[1])):
        calls.append(p.read_bytes())
    return calls


class Report:
    def __init__(self, name):
        self.name, self.cases, self.diffs = name, 0, []

    def check(self, label, python_side, rust_side):
        self.cases += 1
        if python_side != rust_side:
            self.diffs.append((label, python_side, rust_side))

    def done(self):
        for label, p, r in self.diffs[:int(os.environ.get('DIFF_LIMIT', '20'))]:
            print(f'DIFF {self.name} {label}\n  python: {p!r}\n  rust:   {r!r}'[:4000])
        print(f'{self.name}: {self.cases} cases, {len(self.diffs)} differences')
        return 1 if self.diffs else 0


def mask_json_lines(text, keys):
    out = []
    for line in text.splitlines():
        prefix, _, body = line.partition(' ')
        try:
            value = json.loads(body)
        except ValueError:
            out.append(line)
            continue
        if isinstance(value, dict):
            for k in keys:
                if k in value:
                    value[k] = '<masked>'
        out.append(prefix + ' ' + json.dumps(value, ensure_ascii=False))
    return '\n'.join(out)
