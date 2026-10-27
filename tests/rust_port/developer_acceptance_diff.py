"""Differential test of developer_acceptance: Python vs Rust.

Constants byte for byte; on the regex corpus normalize, _shown, _cut, spec_messages; program_argv,
validate_spec and source_fingerprint on generated values; program_argv on specs whose examples repeat
the command's words, source files and the interpreter's script (main b55c24ad); check() (with run_program and
run_oracle inside it) driven by scripted fake workspaces: the project's run_command answers
(matching, differing, unrunnable, raising) and an oracle workspace that writes a scripted
build/oracle.json (valid, rejected, erroring, malformed, not UTF-8, a list, a symlink, missing).
Every call to either workspace and the report (with the rejection's oracle_reason) must match. With /usr/bin/sandbox-exec, a few
checks also run end to end on the real Workspace (a real program and a real jailed oracle).

    python3 -B tests/rust_port/developer_acceptance_diff.py [--checks N] [--seed S]

Exit 1 on any difference.
"""
import argparse
import asyncio
import copy
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import bridge  # noqa: E402
import regex_diff  # noqa: E402
import shim  # noqa: E402
import developer_acceptance as acc  # noqa: E402
import developer_workspace  # noqa: E402

REAL_WORKSPACE = developer_workspace.Workspace


def outcome(fn, *args, **kwargs):
    try:
        return ('ok', fn(*args, **kwargs))
    except Exception as error:  # noqa: BLE001
        return ('raise', type(error).__name__, str(error))


def constants_differ():
    rust = bridge.shared().call('developer_acceptance.constants')
    expected = {name: getattr(acc, name) for name in ('MAX_EXAMPLES', 'MAX_CASES', 'MAX_INPUT_CHARS', 'MAX_ORACLE_CHARS',
                                                      'SPEC_LIMIT_S', 'SPEC_INSTRUCTION', 'RUNNER', 'SPEC_SCHEMA')}
    for name in ('INTERPRETERS', 'INPUT_DIR', 'SOURCE_SUFFIXES'):
        value = getattr(acc, name)
        expected[name] = list(value) if isinstance(value, tuple) else value
    out = [key for key, value in expected.items() if rust.get(key) != value]
    if json.dumps(rust.get('SPEC_SCHEMA')) != json.dumps(acc.SPEC_SCHEMA):
        out.append('SPEC_SCHEMA order')
    return out


def pure_cases(texts, rng):
    for i, text in enumerate(texts):
        yield 'normalize', (rng.choice([text, text.replace('\n', '\r\n'), text + ' \n\n', 5]),), {}
        yield '_cut', (text,), {'limit': rng.choice([200, 200, 3, 0])}
        words = text.split()[:rng.randint(0, 4)]
        yield '_shown', (words, rng.choice([text, '', text[:120], text * 3])), {}
        if i % 3 == 0:
            yield 'spec_messages', (text, rng.choice(['rust', 'python', None])), {}
            yield 'source_fingerprint', ({'main.rs': text, 'b/é.py': texts[(i * 13) % len(texts)]},), {}
            command = rng.choice([['{program}'], ['python3', 'app.py'], [], ['{program}', ''], 'ab', None, [1], ['node', '{program}'],
                                  ['app'], ['wordfreq'], ['python3'], ['node'], ['python'], [None],
                                  # main 4cfa1a86: any first word but an interpreter is the compiled program.
                                  ['cargo', 'run', '--'], ['./app'], ['./app', '--fast'], ['{program}', 'x'], [3, 'a'],
                                  # main 1f76b12b: the fixed words of a usage line stay, a build tool's go.
                                  ['cargo', 'run', '--release', '--', 'count', '-n'], ['cargo', 'run', '--release', 'count'],
                                  ['cargo', 'run', 'x', '-q', 'y'], ['cargo', 'run'], ['cargo', 'build', 'x'], ['cargo'],
                                  ['npm', 'run', 'start', '--', 'a', '--', 'b'], ['npm', 'run', 'dev'], ['npm', 'start', '--', 'x'],
                                  ['npm', 'start'], ['yarn', 'run', 'go', 'x'], ['pnpm', 'start', 'x'], ['go', 'run', '.', 'a', 'b'],
                                  ['go', 'run', 'main.go'], ['go', 'build', 'x'], ['npm', 'test', 'x'], ['cargo', 'run', 3],
                                  ['cargo', 'run', '--', 3], ['./app', 'sub', '--flag'], ['Cargo', 'run', 'x'], ['npm', 'run', '--', 'x']])
            yield 'program_argv', ({'command': command or []}, rng.choice([words, (), 'xy'])), {}
            names = rng.sample(DATA_ARGS, rng.randint(0, 4)) + words
            rng.shuffle(names)
            yield 'input_file_args', (names,), {}
            yield 'validate_spec', ({'applicable': rng.choice([True, False, 1, None]), 'command': command,
                                     'examples': [], 'oracle': ''},), {}


# main b55c24ad (S2 parity): example values the spec wrote into the command are not fixed words, nor are
# source files; an interpreter example that repeats the script drops it. Its own random stream.
ARGV_COMMANDS = [['cargo', 'run', '--', 'regione'], ['cargo', 'run', '--', '3'], ['rustc', 'main.rs'], ['tool', 'report'],
                 ['./app', '--fast'], ['app', 'main.rs', 'x'], ['app', 'Lib.RS', 'a.Py', 'b.mjs', 'c.cjs', 'd.ts', 'e.js', 'f.c'],
                 ['python3', 'kmeans.py'], ['python3', 'src/kmeans.py'], ['node', 'a.js', 'b.js'], ['python', '.'],
                 ['node', 'x/'], ['python3'], ['app', '3', 'None', 'True'], ['app', 'é', 'ﬁle.PY'], ['{program}', 'regione'],
                 ['app', 3], ['app', None], ['app', ['x']], ['app', {'a': 1}], ['node', 3], ['go', 'run', '.', 'main.rs', 'x'],
                 ['npm', 'start', '--', 'importo', 'k.ts']]
ARGV_ARGS = [['regione', 'importo'], ['3'], ['3', '--trace'], ['1'], ['encode'], ['kmeans.py', 'points.csv', '2'],
             ['./kmeans.py', 'in.csv'], ['src/kmeans.py/.', 'x'], ['kmeans.py'], ['a.js'], ['b.js', 'c'], ['', 'x'], ['.'],
             ['//', 'x'], ['x/', 'y'], [3, 'None'], [None], [True, 2.5], ['main.rs'], ['é'], ['report'], [], [['x']], [3]]


def argv_example_cases(seed, count=4000):
    rng = random.Random(seed)
    for _ in range(count):
        command = rng.choice(ARGV_COMMANDS)
        examples = [{'args': rng.choice(ARGV_ARGS)} for _ in range(rng.choice([0, 1, 2, 3]))]
        roll = rng.random()
        if roll < 0.03:
            spec = {'command': command}
        elif roll < 0.05:
            spec = {'command': command, 'examples': rng.choice([None, [], 'ab', [None], [{'args': None}], [{'args': 'xy'}],
                                                                 [{}], [{'args': 5}], 7])}
        else:
            spec = {'command': command, 'examples': examples}
        args = rng.choice(ARGV_ARGS + [e['args'] for e in examples] * 4)
        yield 'program_argv', (spec, rng.choice([args, tuple(args), args])), {}


# Arguments around the 2026-10-25 change: data files, sources, options, placeholders, odd names.
DATA_ARGS = ['input.csv', 'points.CSV', 'data.json', 'x.py', 'App.JS', 'm.mjs', 'lib.rs', 'a.TS', '-o', '--seed', 'out',
             '2', '3.5', 'file.toolong', 'a.b.c', '.csv', 'é.txt', 'dir/in.csv', 'in put.csv', '<cartella>', '<a<b>',
             'x.', 'x.c', 'données.tsv', 'ﬁle.csv', 'K.PY', '-input.csv', 'r.Rs', 'z.1234', 'n.12345', 'q.123456']

SCRIPT = {}


def answer_for(rng, expected):
    stdout, code = expected
    roll = rng.random()
    if roll < 0.6:
        return {'stdout': rng.choice([stdout, stdout + '  \n', stdout.replace('\n', '\r\n')]), 'exit_code': code}
    if roll < 0.75:
        return {'stdout': stdout + 'x', 'exit_code': code}
    if roll < 0.85:
        return {'stdout': stdout, 'exit_code': rng.choice([code + 1, 1.0 * code, True if code == 1 else None])}
    if roll < 0.95:
        return {'error': 'ValueError'}
    # main b55c24ad: the rejection reason quotes the answer; odd answers the runner never writes.
    return rng.choice([{'error': 'E' * 130 + 'é'}, {'error': 5}, {'error': ['x'], 'stdout': 'a'},
                       {'stdout': 'x' * 250, 'exit_code': 2.0}, {'stdout': 7, 'exit_code': None},
                       {'stdout': 'a  \r\n\n', 'exit_code': code + 3}])


class OracleWorkspace:
    """Stands in for developer_workspace.Workspace inside run_oracle: writes a scripted report."""

    def __init__(self, root):
        self.root = Path(root).absolute()
        self.root.mkdir(parents=True, exist_ok=True)
        self.root = self.root.resolve()
        (self.root / 'build').mkdir(exist_ok=True)
        SCRIPT['log'].append(('init', Path(root).name))

    def write_file(self, path, text):
        SCRIPT['log'].append(('write', path, text))
        if SCRIPT['rng'].random() < 0.01:
            raise developer_workspace.WorkspaceError('file_too_large')
        (self.root / path).write_text(text)
        return {'ok': True}

    async def run_command(self, argv, cancel_event=None, timeout=120, stdin=None):
        rng = SCRIPT['rng']
        SCRIPT['log'].append(('oracle_run', argv, cancel_event, timeout, stdin))
        report = self.root / 'build' / 'oracle.json'
        examples = SCRIPT['spec']['examples']
        cases = []
        for _ in range(rng.choice([0, 1, 3, 8, 30])):
            args = rng.choice([['encode'], [], ['a', 'b']])
            stdin_text = rng.choice(['', '00', 'x' * rng.choice([10, acc.MAX_INPUT_CHARS + 1])])
            case = {'args': args, 'stdin': stdin_text, **answer_for(rng, (rng.choice(['01', 'zz\n', '']), rng.choice([0, 2])))}
            cases.append(case)
        out = {'examples': [answer_for(rng, (e['stdout'], e['exit_code'])) for e in examples], 'cases': cases, 'error': None}
        roll = rng.random()
        if roll < 0.05:
            out['error'] = 'SyntaxError: bad'
        if roll < 0.1:
            report.write_text(json.dumps(out))
        elif roll < 0.13:
            report.write_text('{bad json')
        elif roll < 0.15:
            report.write_bytes(b'\xff\xfe')
        elif roll < 0.17:
            report.write_text('[1, 2]')
        elif roll < 0.19:
            (self.root / 'elsewhere.json').write_text(json.dumps(out))
            os.symlink(self.root / 'elsewhere.json', report)
        elif roll < 0.21:
            pass
        elif roll < 0.23:
            report.mkdir()
        else:
            report.write_text(json.dumps(out))
        return {'ok': rng.random() < 0.95, 'exit_code': 0, 'stdout': '', 'stderr': ''}


class ProjectWorkspace:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.calls = []

    async def run_command(self, argv, cancel_event=None, timeout=120, stdin=None):
        self.calls.append((argv, cancel_event is SCRIPT.get('event'), timeout, stdin))
        rng = self.rng
        roll = rng.random()
        if roll < 0.01:
            raise OSError('disk')
        if roll < 0.06:
            return {'ok': False, 'exit_code': None, 'stdout': '', 'reason': rng.choice(['missing_built_program', 'timeout'])}
        if roll < 0.12:
            # main 4cfa1a86: an oracle case the host could not run (exit code None, not timed out) is skipped.
            result = rng.choice([{'ok': False, 'exit_code': None, 'stdout': ''},
                                 {'ok': False, 'stdout': '', 'stderr': 'no cargo'},
                                 {'ok': False, 'exit_code': None, 'stdout': 'part', 'timed_out': True},
                                 {'ok': False, 'exit_code': None, 'stdout': '', 'timed_out': rng.choice([0, '', 1, 'yes', None])}])
            return result
        if roll < 0.1:
            return {'ok': False, 'exit_code': 0, 'reason': 'timeout'}
        stdout = rng.choice(['01', '0101', 'zz\n', '', '0311220233\n', 'x' * 300, 'é😀\t\x00'])
        # main 61ce2e30: a failure names the argv run, the stderr tail (400 characters) and a timeout.
        stderr = rng.choice(['', '', '', 'boom\n', 'e' * 400, 'e' * 399 + 'f\n  \n', 'é' * 401, 'é😀' * 300,
                             "it's \"x\"\r\nend  \n", '\n\n', None, 5])
        result = {'ok': True, 'exit_code': rng.choice([0, 0, 0, 2, -9]), 'stdout': stdout, 'stderr': stderr}
        if rng.random() < 0.15:
            result['timed_out'] = rng.choice([True, 1, 'yes', False])
        if rng.random() < 0.05:
            result.pop('stderr')
        if rng.random() < 0.05:
            result.pop('stdout')
        return result


class RootedWorkspace(ProjectWorkspace):
    """A project workspace with a root and the output methods (run_program's data file)."""

    def __init__(self, seed, root):
        super().__init__(seed)
        self.root = root

    def write_output(self, relative, payload):
        self.calls.append(('write_output', relative, payload))
        if self.rng.random() < 0.02:
            raise developer_workspace.WorkspaceError('workspace_busy')

    def remove_output(self, relative):
        self.calls.append(('remove_output', relative))
        if self.rng.random() < 0.02:
            raise developer_workspace.WorkspaceError('workspace_busy')


class WriteOnlyWorkspace(ProjectWorkspace):
    root = Path('/owned-fixture/project')

    def write_output(self, relative, payload):
        self.calls.append(('write_output', relative, payload))


def random_spec(rng, texts):
    examples = []
    for _ in range(rng.choice([0, 0, 1, 2, 3])):
        examples.append({'args': rng.choice([['encode'], [], ['a b', 'c'], ['x' * 10], ['input.csv', '2'], ['<cartella>', '--top', '2'],
                                             ['points.csv'], ['--in', 'data.json', 'x.py'], ['<n>'], ['a<b>'], [3, 'in.csv'],
                                             rng.sample(DATA_ARGS, 3)]),
                         'stdin': rng.choice(['', '00', '1122 0033', rng.choice(texts)[:300]]),
                         'stdout': rng.choice(['01', '0101', '0311220233', '', 'zz']), 'exit_code': rng.choice([0, 0, 2])})
    command = rng.choice([['{program}'], ['python3', 'app.py'], ['node', 'a.js', '{program}'], ['app'], ['kmeans.py'], ['python3'],
                          ['cargo', 'run', '--'], ['./app'], ['cargo', 'run', '--release', '--', 'count'], ['./app', 'sub'],
                          ['npm', 'start', '--', 'x y'], ['python3', 'main py.py', "it's"],
                          # main b55c24ad: example values, source files and the script repeated by an example.
                          ['cargo', 'run', '--', 'encode'], ['app', 'input.csv', '2'], ['rustc', 'main.rs'], ['app', 'x.py', 'sub'],
                          ['python3', 'input.csv'], ['python3', 'x.py'], ['node', 'dir/points.csv']])
    oracle = rng.choice(['', '  \n', 'def expected(a, s):\n    return "", 0\n'])
    return {'applicable': True, 'command': command, 'examples': examples, 'oracle': oracle}


def run_checks(items, texts):
    out = []
    developer_workspace.Workspace = OracleWorkspace
    try:
        for seed, spec in items:
            SCRIPT.clear()
            SCRIPT.update(rng=random.Random(seed + 1), spec=spec, log=[], event=asyncio.Event() if seed % 2 else None)
            kind = seed % 5
            project = (ProjectWorkspace(seed) if kind == 0 else WriteOnlyWorkspace(seed) if kind == 1
                       else RootedWorkspace(seed, None if kind == 2 else Path('/owned-fixture/project')))

            def call():
                return asyncio.run(acc.check(project, copy.deepcopy(spec), SCRIPT['event']))
            result = outcome(call)
            log = [(e[0], e[1], e[2:]) if e[0] != 'oracle_run' else ('oracle_run', e[1], e[2] is SCRIPT['event'], e[3], e[4])
                   for e in SCRIPT['log']]
            out.append((result, project.calls, log))
    finally:
        developer_workspace.Workspace = REAL_WORKSPACE
    return out


# ---------------------------------------------------------------------------------------------
# End to end on the real Workspace

APP = 'import sys\ndata = sys.stdin.read()\nif sys.argv[1:] != ["up"]:\n    sys.exit(2)\nprint(data.upper())\n'
ORACLES = {
    'right': 'def expected(args, stdin):\n    if args != ["up"]:\n        return "", 2\n    return stdin.upper() + "\\n", 0\n'
             'def cases():\n    return [(["up"], "abc"), (["up"], "é"), (["x"], ""), (["up"], "x" * 50)]\n',
    'off_by_one': 'def expected(args, stdin):\n    return stdin.upper() + "!\\n", 0\ndef cases():\n    return [(["up"], "q")]\n',
    'crash': 'raise RuntimeError("no")\n',
    'cases_differ': 'def expected(args, stdin):\n    if args != ["up"]:\n        return "", 2\n    return stdin.upper() + "\\n", 0\n'
                    'def cases():\n    return [(["up"], "a"), (["down"], "b"), (["up"], "c")]\n',
}


def without(value, root):
    """The temporary project folder (random per run) out of a result: since main 61ce2e30 a failure
    quotes the program's stderr, which names the script's path."""
    if isinstance(value, str):
        return value.replace(root, '<project>')
    if isinstance(value, (list, tuple)):
        return type(value)(without(v, root) for v in value)
    if isinstance(value, dict):
        return {k: without(v, root) for k, v in value.items()}
    return value


def real_checks():
    if not Path('/usr/bin/sandbox-exec').exists():
        return []
    out = []
    for name, oracle in ORACLES.items():
        for examples in ([{'args': ['up'], 'stdin': 'hi', 'stdout': 'HI', 'exit_code': 0}], []):
            with tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / 'project'
                project.mkdir()
                (project / 'app.py').write_text(APP)
                workspace = REAL_WORKSPACE(project)
                spec = {'applicable': True, 'command': ['python3', 'app.py'], 'examples': examples, 'oracle': oracle}
                out.append(((name, len(examples)), outcome(lambda: asyncio.run(acc.check(workspace, spec)))))
    # 2026-10-25: an example naming a data file gets its data in that file (and on stdin).
    reads = {'file': 'import sys\nprint(len(open(sys.argv[1]).read().splitlines()))\n',
             'stdin': 'import sys\nprint(len(sys.stdin.read().splitlines()))\n'}
    for name, program in reads.items():
        for args, command in ((['input.csv'], ['python3', 'count.py']), ([], ['python3', 'count.py']),
                              (['<cartella>', '--top', '2'], ['python3', 'count.py']), (['input.csv'], ['app'])):
            with tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / 'project'
                project.mkdir()
                (project / 'count.py').write_text(program)
                workspace = REAL_WORKSPACE(project)
                spec = {'applicable': True, 'command': command, 'oracle': '',
                        'examples': [{'args': args, 'stdin': '0,0\n0,1\n10,10\n', 'stdout': '3', 'exit_code': 0}]}
                result = without(outcome(lambda: asyncio.run(acc.check(workspace, spec))), str(project.resolve()))
                left = sorted(str(p.relative_to(project)) for p in project.rglob('*'))
                out.append(((name, tuple(args), tuple(command)), (result, left)))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--checks', type=int, default=3000)
    parser.add_argument('--corpus-limit', type=int, default=0)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    differences = [('constants', key) for key in constants_differ()]
    texts = regex_diff.corpus(args.corpus_limit)
    pure = list(pure_cases(texts, rng)) + list(argv_example_cases(args.seed + 1))
    items = [(rng.randrange(1 << 30), random_spec(rng, texts)) for _ in range(args.checks)]
    python_pure = [outcome(getattr(acc, name), *copy.deepcopy(a), **copy.deepcopy(k)) for name, a, k in pure]
    python_checks = run_checks(items, texts)
    python_real = real_checks()
    shim.install(['developer_acceptance'])
    rust_pure = [outcome(getattr(acc, name), *copy.deepcopy(a), **copy.deepcopy(k)) for name, a, k in pure]
    rust_checks = run_checks(items, texts)
    rust_real = real_checks()
    for (name, a, k), p, r in zip(pure, python_pure, rust_pure):
        if p != r:
            differences.append((name, repr(a)[:300], k, repr(p)[:300], repr(r)[:300]))
    kinds = {}
    for (seed, spec), p, r in zip(items, python_checks, rust_checks):
        key = p[0][1]['oracle'] if p[0][0] == 'ok' else p[0][1]
        kinds[key] = kinds.get(key, 0) + 1
        if p != r:
            differences.append(('check', seed, repr(p)[:600], repr(r)[:600]))
    for (case, p), (_, r) in zip(python_real, rust_real):
        if p != r:
            differences.append(('real check', case, repr(p)[:600], repr(r)[:600]))
    for item in differences[:20]:
        print('DIFF', repr(item)[:1800])
    names = {}
    for name, *_ in pure:
        names[name] = names.get(name, 0) + 1
    print(f'{len(texts)} corpus texts, {len(pure)} calls {names}')
    evidence = {}
    for p in python_checks:
        if p[0][0] == 'ok':
            for line in p[0][1]['examples'] + p[0][1]['disagreements'] + p[0][1].get('unvalidated', []):
                for mark in ('; the host ran `', '; stderr ends: ', '; it timed out'):
                    if mark in line:
                        evidence[mark] = evidence.get(mark, 0) + 1
    print(f'failure evidence {evidence}')
    print(f'check: {len(items)} scripted runs {kinds}; real Workspace: {[(c, p[1]["oracle"] if p[0] == "ok" else p) for c, p in python_real]}')
    reasons = sum(1 for p in python_checks if p[0][0] == 'ok' and 'oracle_reason' in p[0][1])
    raised = sum(1 for (name, *_), p in zip(pure, python_pure) if name == 'program_argv' and p[0] == 'raise')
    print(f'oracle_reason recorded in {reasons} checks; program_argv raised in {raised} calls')
    print(f'{len(differences)} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
