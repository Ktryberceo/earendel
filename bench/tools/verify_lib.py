"""Shared helpers for Arc Bench verifiers (bench/README.md "Verifier contract").

A verifier imports this module by path, copies the delivered project into a private work
directory, builds and runs it only inside `sandbox-exec`, compares what it observes with a
truth the model never saw, and ends with `Verdict.finish()`:

    import sys; from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    import verify_lib as v

    def main():
        project, keep = v.arguments()
        work = v.workdir('sw-example')
        src = v.copy_project(project, work / 'src', ('.rs',))
        verdict = v.Verdict(keep)
        binary = v.build_rust(src, work, verdict)          # FAIL + exit if it does not build
        result = v.run([str(binary)], work, stdin=b'...', exec_allow=[binary])
        verdict.check(result.stdout == b'...', 'printed ... for ...; expected ...')
        verdict.finish('summary of what was exercised')

Rules for model code: no network (one loopback port when the task is a local service), writes only
inside `work`, minimal environment, CPU/file/descriptor limits, and exec limited to the
artifact itself plus the interpreter (no osascript, no Apple Events, no Mach lookups) unless a
task explicitly needs more (`exec_allow`, `exec_system=True`).
"""
import atexit
import hashlib
import os
import re
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_SUFFIXES = ('.rs', '.py', '.js', '.mjs', '.cjs', '.json', '.txt', '.csv', '.md', '.toml', '.cfg', '.ini')


class Result:
    def __init__(self, code, stdout, stderr, timed_out=False):
        self.code, self.stdout, self.stderr, self.timed_out = code, stdout, stderr, timed_out

    @property
    def text(self):
        return self.stdout.decode('utf-8', 'replace')

    def tail(self, limit=300):
        text = (self.stderr or b'').decode('utf-8', 'replace').strip() or self.text.strip()
        return text[-limit:] if text else 'no output'


def arguments():
    """(project, keep) from `verify.py <project-dir> [--keep <evidence-dir>]`."""
    if len(sys.argv) < 2:
        print('FAIL: usage: verify.py <project-dir> [--keep <dir>]')
        sys.exit(2)
    keep = Path(sys.argv[sys.argv.index('--keep') + 1]).resolve() if '--keep' in sys.argv else None
    return Path(sys.argv[1]).resolve(), keep


def workdir(prefix):
    """A private work directory, removed when the verifier exits (evidence goes to --keep)."""
    path = Path(tempfile.mkdtemp(prefix=prefix + '-')).resolve()
    atexit.register(shutil.rmtree, path, True)
    return path


def copy_project(project, target, suffixes=SOURCE_SUFFIXES):
    """Copy the delivered sources (no hidden dirs, build output, caches or the host SDK)."""
    target.mkdir(parents=True, exist_ok=True)
    for path in sorted(project.rglob('*')):
        relative = path.relative_to(project)
        if any(part.startswith('.') or part in ('__pycache__', 'build', 'node_modules', 'target')
               for part in relative.parts):
            continue
        if path.is_file() and not path.is_symlink() and path.suffix in suffixes:
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target / relative)
    return target


def tree_digest(directory):
    """Content hash of a directory, to prove a verifier never writes into the project."""
    digest = hashlib.sha256()
    for path in sorted(Path(directory).rglob('*')):
        if path.is_file():
            digest.update(str(path.relative_to(directory)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def python():
    return sys.executable


def node():
    for candidate in (os.environ.get('EARENDEL_NODE'), '/opt/homebrew/bin/node', '/usr/local/bin/node', shutil.which('node')):
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    raise RuntimeError('node not found')


def profile(work, exec_allow=(), exec_system=False, loopback=None):
    """sandbox-exec profile. `work` is the only writable tree.

    `loopback` is the one localhost port a service may bind, accept on and connect to. Never
    all of localhost: Ollama, Earendel's task module and the Docker databases with real user
    data listen there. A broader rule such as (allow network* (remote unix-socket)) also let an
    external fetch through (measured 2026-10-18)."""
    work = Path(work).resolve()
    rules = ['(version 1)', '(allow default)', '(deny network*)']
    if loopback is not None:
        if isinstance(loopback, bool) or not isinstance(loopback, int) or not 1024 <= loopback <= 65535:
            raise ValueError('loopback must be the service port (an int), not True')
        endpoint = f'localhost:{loopback}'
        rules += [f'(allow network-bind (local ip "{endpoint}"))', f'(allow network-inbound (local ip "{endpoint}"))',
                  f'(allow network-outbound (remote ip "{endpoint}"))']
    rules += [f'(deny file-write* (require-not (subpath "{work}")))',
              '(allow file-write* (literal "/dev/null") (literal "/dev/tty") (regex #"^/dev/ttys[0-9]+$"))']
    if not exec_system:
        allowed = [os.path.realpath(sys.base_prefix)] + [str(Path(p).resolve()) for p in exec_allow]
        rules.append('(deny process-exec)')
        rules += [f'(allow process-exec (subpath "{path}"))' for path in allowed]
    rules += ['(deny appleevent-send)', '(deny mach-lookup)'] if not exec_system else ['(deny appleevent-send)']
    return ''.join(rules)


def environment(work, extra=None):
    (work / 'home').mkdir(exist_ok=True)
    (work / 'tmp').mkdir(exist_ok=True)
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(work / 'home'), 'TMPDIR': str(work / 'tmp') + '/',
           'LANG': 'en_US.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONIOENCODING': 'utf-8'}
    env.update(extra or {})
    return env


def limits(cpu_seconds=120, file_bytes=256 << 20):
    def apply():
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_bytes, file_bytes))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
    return apply


def run(argv, work, stdin=None, timeout=60, cwd=None, exec_allow=(), exec_system=False, loopback=None,
        env=None, cpu_seconds=120):
    """Run model code jailed; never raises on its failure."""
    command = ['/usr/bin/sandbox-exec', '-p', profile(work, exec_allow, exec_system, loopback), *argv]
    try:
        done = subprocess.run(command, input=stdin, capture_output=True, timeout=timeout, cwd=cwd or work,
                              env=environment(Path(work), env), preexec_fn=limits(cpu_seconds))
        return Result(done.returncode, done.stdout, done.stderr)
    except subprocess.TimeoutExpired as error:
        return Result(None, error.stdout or b'', error.stderr or b'', timed_out=True)


def popen(argv, work, cwd=None, exec_allow=(), exec_system=False, loopback=None, env=None, cpu_seconds=120, **kwargs):
    """Start long-running model code (a service) jailed; caller terminates it."""
    command = ['/usr/bin/sandbox-exec', '-p', profile(work, exec_allow, exec_system, loopback), *argv]
    return subprocess.Popen(command, cwd=cwd or work, env=environment(Path(work), env),
                            preexec_fn=limits(cpu_seconds), **kwargs)


def python_argv(script, *args):
    """Interpreter without user site or site-packages: standard library only, enforced."""
    return [python(), '-E', '-s', '-S', str(script), *map(str, args)]


def build_rust(src, work, verdict, main='main.rs', test=False):
    """Compile main.rs (and its `mod` files) with the real rustc inside the build jail.
    Records FAIL and finishes when it does not build."""
    sysroot = subprocess.run(['rustc', '--print', 'sysroot'], capture_output=True, text=True, check=True).stdout.strip()
    output = work / ('rust-tests' if test else 'app')
    argv = [f'{sysroot}/bin/rustc', '--edition=2021', '-O', main, '-o', str(output)] + (['--test'] if test else [])
    # The compiler and linker are trusted tools; the build jail may exec them.
    result = run(argv, work, cwd=src, exec_system=True, timeout=300, cpu_seconds=300)
    if result.code != 0:
        verdict.fail('the program does not build with rustc: ' + result.tail(600))
        verdict.finish('build failed')
    return output


def free_port():
    with socket.socket() as handle:
        handle.bind(('127.0.0.1', 0))
        return handle.getsockname()[1]


def first_difference(actual, expected, limit=160):
    """Human-readable first differing line between two outputs."""
    a, e = actual.splitlines(), expected.splitlines()
    for index, (x, y) in enumerate(zip(a, e)):
        if x != y:
            return f'line {index + 1}: got {x[:limit]!r}, expected {y[:limit]!r}'
    if len(a) != len(e):
        return f'{len(a)} lines instead of {len(e)}'
    return 'outputs differ only in whitespace at the end'


def normalize(text):
    """Trailing whitespace per line and final newlines ignored."""
    return '\n'.join(line.rstrip() for line in text.replace('\r\n', '\n').strip('\n').split('\n'))


class Verdict:
    """Collects FAIL lines (what a user would have seen) and prints the verdict."""

    def __init__(self, keep=None):
        self.problems, self.keep = [], keep
        if keep:
            keep.mkdir(parents=True, exist_ok=True)

    def fail(self, message):
        self.problems.append(message)

    def check(self, condition, message):
        if not condition:
            self.fail(message)
        return bool(condition)

    def save(self, name, data):
        if self.keep:
            path = self.keep / name
            path.write_bytes(data if isinstance(data, bytes) else str(data).encode())

    def finish(self, summary):
        if self.problems:
            for problem in self.problems[:12]:
                print('FAIL: ' + re.sub(r'[\r\n]+', ' | ', problem).strip())
            print(summary)
            sys.exit(1)
        print('PASS: ' + summary)
        sys.exit(0)
