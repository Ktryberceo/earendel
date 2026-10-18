#!/usr/bin/env python3
"""L3 real-world acceptance for u05-python-mlp-circle.

Uses the delivered project the way a person would, from the terminal, in a sandbox:

  1. Runs the terminal script the request asks for (the one non-test file with a
     `__main__` block; train/main/cli names first) with the interpreter ignoring PYTHON* variables, user site and
     without site-packages, so "standard library only" is enforced, not trusted.
  2. Reads what the person would read: a loss line every 100 epochs (consecutive epoch
     numbers 100 apart when they are printed), losses that fall, and a final validation
     accuracy of at least 90 % (the request's own threshold).
  3. Runs the project's own unittest suite the same way: it must exist and pass. Its count is
     not judged (two methods can hold the three requested checks); own tests are L1 only.

Known limit: the request fixes no signature for `predict`, so the accuracy is the one the
delivered program reports on its own validation set; the verifier does not re-score it.

Usage: verify_real.py <project-dir> [--keep <evidence-dir>]
Prints PASS: ... and exits 0, or FAIL: ... lines and exits 1 (bench/run.py contract).
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MIN_ACCURACY = 0.90
RUN_TIMEOUT_S = 900
CLI_NAMES = ('train', 'main', 'cli', 'run', 'app')
NUMBER = r'[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?'


def fail(message):
    print('FAIL: ' + message)
    sys.exit(1)


def sandboxed(work):
    """Model-written code is untrusted: no network, writes only inside `work`, minimal env,
    resource limits. Stricter than u04's GUI policy because a CLI needs no window server: it may
    exec only this Python (no osascript or other tools), send no Apple Events and look up no
    Mach services, so it cannot ask another process to write outside `work` on its behalf."""
    import os
    import resource
    work = Path(work).resolve()
    python_home = os.path.realpath(sys.base_prefix)
    profile = (f'(version 1)(allow default)(deny network*)'
               f'(deny file-write* (require-not (subpath "{work}")))'
               f'(allow file-write* (literal "/dev/null") (literal "/dev/tty"))'
               f'(deny process-exec)(allow process-exec (subpath "{python_home}"))'
               f'(deny appleevent-send)(deny mach-lookup)')
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(work / 'home'), 'TMPDIR': str(work / 'tmp') + '/',
           'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONIOENCODING': 'utf-8'}
    (work / 'home').mkdir(exist_ok=True)
    (work / 'tmp').mkdir(exist_ok=True)

    def limits():
        resource.setrlimit(resource.RLIMIT_CPU, (RUN_TIMEOUT_S, RUN_TIMEOUT_S))
        resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))

    return ['/usr/bin/sandbox-exec', '-p', profile], env, limits


def copy_project(project, target):
    for path in project.rglob('*'):
        relative = path.relative_to(project)
        if any(part.startswith('.') or part == '__pycache__' for part in relative.parts):
            continue
        if path.is_file() and path.suffix in ('.py', '.txt', '.json', '.csv', '.md', '.cfg', '.toml'):
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target / relative)


def is_test(path, source):
    return path.name.startswith('test') or 'tests' in path.parts or 'unittest.TestCase' in source


def terminal_script(source_dir):
    """The file a person would run: a non-test module with a __main__ block."""
    candidates = []
    for path in sorted(source_dir.rglob('*.py')):
        relative = path.relative_to(source_dir)
        text = path.read_text(errors='replace')
        if is_test(relative, text) or not re.search(r'__name__\s*==\s*[\'"]__main__[\'"]', text):
            continue
        named = any(name in path.stem.lower() for name in CLI_NAMES)
        candidates.append((not named, len(relative.parts), str(relative), relative))
    return min(candidates)[3] if candidates else None


def run(jail, env, limits, args, cwd):
    try:
        done = subprocess.run([*jail, sys.executable, '-E', '-s', '-S', *args], cwd=cwd, env=env,
                              preexec_fn=limits, capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
        return done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired:
        return None, '', f'no exit within {RUN_TIMEOUT_S} s'


def module_args(relative):
    """`python -m pkg.module` for files inside packages, a plain path otherwise."""
    if len(relative.parts) > 1:
        return ['-m', '.'.join(relative.with_suffix('').parts)]
    return [str(relative)]


def float_of(text):
    return float(text.replace(',', '.'))


def loss_rows(stdout):
    """[(epoch or None, loss)] for every line that reports a loss."""
    rows = []
    for line in stdout.splitlines():
        lower = line.lower()
        if not re.search(r'loss|perdita', lower) or re.search(r'accura', lower):
            continue
        tail = re.split(r'loss|perdita', lower, maxsplit=1)[1]
        value = re.search(NUMBER, tail)
        if not value:
            continue
        epoch = re.search(r'(?:epoch|epoca)\D{0,3}(\d+)', lower)
        rows.append((int(epoch.group(1)) if epoch else None, float_of(value.group(0))))
    return rows


def final_accuracy(stdout):
    found = None
    for line in stdout.splitlines():
        lower = line.lower()
        if 'accura' not in lower:
            continue
        tail = lower.split('accura', 1)[1]
        value = re.search(NUMBER + r'\s*(%?)', tail)
        if value:
            number = float_of(re.match(NUMBER, value.group(0)).group(0))
            found = number / 100 if value.group(1) == '%' or number > 1 else number
    return found


def main():
    if len(sys.argv) < 2:
        fail('usage: verify_real.py <project-dir> [--keep <dir>]')
    project = Path(sys.argv[1]).resolve()
    keep = Path(sys.argv[sys.argv.index('--keep') + 1]).resolve() if '--keep' in sys.argv else None
    work = Path(tempfile.mkdtemp(prefix='u05-real-')).resolve()
    source = work / 'src'
    source.mkdir()
    copy_project(project, source)
    jail, env, limits = sandboxed(work)
    problems = []

    script = terminal_script(source)
    if script is None:
        fail('there is no terminal script to run: no non-test Python file has a __main__ block')
    code, stdout, stderr = run(jail, env, limits, module_args(script), source)
    if keep:
        keep.mkdir(parents=True, exist_ok=True)
        (keep / 'cli.log').write_text(f'$ python {script}\nexit {code}\n--- stdout\n{stdout}\n--- stderr\n{stderr}')
    if code != 0:
        last = (stderr.strip().splitlines() or ['no output'])[-1]
        if re.search(r"No module named '(numpy|torch|sklearn|scipy|pandas)", stderr):
            fail(f'`python {script}` needs a library outside the standard library: {last}')
        fail(f'`python {script}` did not finish (exit {code}): {last[:300]}')
    losses = loss_rows(stdout)
    if len(losses) < 2:
        problems.append(f'`python {script}` printed {len(losses)} loss line(s); the request asks for one every 100 epochs')
    else:
        epochs = [epoch for epoch, _ in losses if epoch is not None]
        if len(epochs) == len(losses) and any(b - a != 100 for a, b in zip(epochs, epochs[1:])):
            problems.append(f'loss printed at epochs {epochs[:6]}…, not every 100 epochs')
        if not losses[-1][1] < losses[0][1]:
            problems.append(f'the printed loss did not fall: first {losses[0][1]}, last {losses[-1][1]}')
    accuracy = final_accuracy(stdout)
    if accuracy is None:
        problems.append(f'`python {script}` printed no validation accuracy')
    elif accuracy < MIN_ACCURACY:
        problems.append(f'`python {script}` reported validation accuracy {accuracy:.1%}, below 90 %')

    test_dir = 'tests' if (source / 'tests').is_dir() else '.'
    # The same discovery as the host's python_test check (developer_workspace.py).
    discover = ('import sys,unittest; sys.path.insert(0,sys.argv[1]); '
                'suite=unittest.defaultTestLoader.discover(sys.argv[2]); '
                'result=unittest.TextTestRunner(verbosity=2).run(suite); '
                'sys.exit(0 if suite.countTestCases() and result.wasSuccessful() else 1)')
    code, out, err = run(jail, env, limits, ['-c', discover, str(source), str(source / test_dir)], source)
    if keep:
        (keep / 'unittest.log').write_text(f'exit {code}\n--- stdout\n{out}\n--- stderr\n{err}')
    ran = re.findall(r'^Ran (\d+) tests?', err, re.M)
    count = int(ran[-1]) if ran else 0
    if code != 0:
        problems.append(f'the project\'s own tests fail: {(err.strip().splitlines() or ["no output"])[-1][:200]}')
    elif count < 1:
        problems.append('the project has no unittest tests')

    summary = (f'`python {script}`: {len(losses)} loss lines, '
               f'{losses[0][1] if losses else "?"} -> {losses[-1][1] if losses else "?"}, '
               f'validation accuracy {accuracy if accuracy is None else f"{accuracy:.1%}"}; own tests: {count} ran')
    shutil.rmtree(work, ignore_errors=True)
    if problems:
        for problem in problems:
            print('FAIL: ' + problem)
        print(summary)
        sys.exit(1)
    print('PASS: ' + summary)


if __name__ == '__main__':
    main()
