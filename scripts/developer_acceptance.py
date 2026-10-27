"""Acceptance by execution, before the static review (false accepts, Medium baseline 2026-10-19).

Four delivered programs passed the host checks and reviewer v2 and failed their hidden verifier.
None was ever run the way its user would run it: the only executed evidence was tests the model
wrote itself. This step runs the delivered program, independently of the model that wrote it.

1. spec (one structured call on the reviewer's model, reading only the request, never the code):
   is this a command-line program; how a person runs it; every example the request states with
   its exact output; and a small independent Python oracle written from the request alone, with
   cases that exercise the stated rules (boundaries, limits, empty and larger inputs).
2. examples: the host runs the program on each stated example and compares stdout and exit code.
   A mismatch with the request's own example is always a failure.
3. oracle: it runs jailed (no network, writes only in its own folder). It counts only if it
   reproduces every stated example exactly; otherwise it is discarded. The host then runs the
   program on the oracle's cases and reports disagreements. An oracle is a second reading, not
   proof: its disagreements block a finish at most once per source; if the source is unchanged
   on the next finish they go to the reviewer as information instead.

Nothing here is task-specific; a request that is not a command-line program skips the step, and
a failed spec call never blocks a job.
"""
import hashlib
import json
import re
from pathlib import Path
import shutil
import tempfile

MAX_EXAMPLES = 12
MAX_CASES = 30
MAX_INPUT_CHARS = 64 * 1024
MAX_ORACLE_CHARS = 24 * 1024
SPEC_LIMIT_S = 600


def _text(limit):
    return {'type': 'string', 'maxLength': limit}


_ARGS = {'type': 'array', 'maxItems': 40, 'items': _text(4000)}
SPEC_SCHEMA = {'type': 'object', 'additionalProperties': False,
               'required': ['applicable', 'command', 'examples', 'oracle'], 'properties': {
    'applicable': {'type': 'boolean'},
    'command': {'type': 'array', 'maxItems': 4, 'items': _text(200)},
    'examples': {'type': 'array', 'maxItems': MAX_EXAMPLES, 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['args', 'stdin', 'stdout', 'exit_code'],
        'properties': {'args': _ARGS, 'stdin': _text(MAX_INPUT_CHARS), 'stdout': _text(MAX_INPUT_CHARS),
                       'exit_code': {'type': 'integer', 'minimum': 0, 'maximum': 255}}}},
    'oracle': _text(MAX_ORACLE_CHARS)}}

SPEC_INSTRUCTION = '''<role>
You prepare acceptance checks for a program another developer wrote from the user's request.
You see only the request, never the code, so your checks are an independent reading of it.
</role>

<task>
1. applicable: true only if the request describes a command-line program that takes arguments
   and standard input and writes standard output and an exit code. A window app, a network
   service or a library is not applicable: then leave the other fields empty.
2. command: how the user runs it, as a list: ["{program}"] for a compiled program, or the
   interpreter and the script file the request names (for example ["python3", "<file>.py"] or
   ["node", "<file>.js"]).
3. examples: every example in the request that states the exact arguments and input and the exact
   output, copied literally (exit code 0 unless the request says otherwise). Never invent one;
   leave the list empty when the request shows no complete example. When the input is one file
   named on the command line, keep its name in args and put its content in stdin. Leave out an
   example whose input is a folder, several files or binary data: text on stdin cannot hold it.
4. oracle: a small Python 3 module, standard library only, that implements what the request
   specifies, written from the request alone. It defines expected(args, stdin) returning
   (stdout, exit_code), with stdout exactly as the program must print it ("" when the request
   says nothing is printed, as for errors), and cases() returning 10 to 30 (args, stdin) pairs
   that exercise the stated rules: every limit and boundary the request names, values just inside
   and just outside them, empty input, and a few larger varied inputs from random.Random with a
   fixed seed. Keep it simple and literal: a second reading of the request, not a clever program.
</task>

<output>Return only the JSON object required by the schema.</output>'''

# Trusted runner executed in the oracle's jail: it imports the untrusted oracle module and
# records its answers as data. A crash of the oracle is recorded, never trusted.
# run_command starts python with -I, so the oracle is loaded by path, not from sys.path.
RUNNER = '''import importlib.util, json, sys
sys.setrecursionlimit(10000)
out = {"examples": [], "cases": [], "error": None}
try:
    spec = importlib.util.spec_from_file_location("oracle", "oracle.py")
    oracle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oracle)
    pending = json.load(open("examples.json"))
    def answer(args, stdin):
        stdout, code = oracle.expected([str(a) for a in args], str(stdin))
        return {"stdout": str(stdout), "exit_code": int(code)}
    for item in pending:
        try:
            out["examples"].append(answer(item["args"], item["stdin"]))
        except Exception as error:
            out["examples"].append({"error": type(error).__name__})
    for args, stdin in list(oracle.cases())[:%d]:
        try:
            out["cases"].append({"args": [str(a) for a in args], "stdin": str(stdin), **answer(args, stdin)})
        except Exception as error:
            out["cases"].append({"args": [str(a) for a in args], "stdin": str(stdin), "error": type(error).__name__})
except Exception as error:
    out["error"] = type(error).__name__ + ": " + str(error)[:300]
open("build/oracle.json", "w").write(json.dumps(out))
''' % MAX_CASES


def normalize(text):
    """Lines without trailing whitespace, no trailing blank lines (what a person would compare)."""
    return '\n'.join(line.rstrip() for line in str(text).replace('\r\n', '\n').split('\n')).rstrip('\n')


INTERPRETERS = ('python3', 'python', 'node')


def program_argv(spec, args):
    """The person's command line in the workspace: {program} is the built executable, and so is a lone
    usage name such as "app" or "wordfreq" (2026-10-25: the spec copied it from the request's usage line)."""
    command, args = list(spec['command']), list(args)
    # Words of the examples: the spec model also writes example values into the command (S2 parity, both
    # hosts: `build/app regione regione importo`, `build/app 3 3 --trace`), so they are never fixed words.
    example_words = {str(word) for example in spec.get('examples') or [] for word in example.get('args') or []}
    # Anything but an interpreter is the compiled program: "app", "./app", or the brief's "cargo run --"
    # (there is no Cargo here; Claude inside Earendel, runs 1 and 1b). Only the program name and a
    # build tool's own words go: a fixed flag or subcommand after them stays (Rust session, 4cfa1a86),
    # unless it is a source file or a word of an example.
    if command and command[0] not in INTERPRETERS:
        fixed = [word for word in _program_words(command) if word not in example_words
                 and not word.lower().endswith(SOURCE_SUFFIXES)]
        command = ['{program}', *fixed]
    elif len(command) > 1 and args and Path(args[0]).name == Path(command[-1]).name:
        args = args[1:]  # `python3 kmeans.py` plus an example that starts with kmeans.py itself
    return [('build/app' if part == '{program}' else part) for part in command] + args


def _program_words(command):
    """The words of a usage line after the program itself: `cargo run [flags] [--] X`, `npm run NAME -- X`,
    `npm start -- X` and `go run PKG X` keep X; any other first word is the program's name."""
    head, rest = command[0], list(command[1:])
    if head in ('cargo', 'npm', 'yarn', 'pnpm', 'go') and rest[:1] in (['run'], ['start']):
        if '--' in rest:
            return rest[rest.index('--') + 1:]
        if head == 'cargo':
            return [word for word in rest[1:] if not word.startswith('-')]
        if head == 'go':
            return rest[2:]  # go run <package> words...
        return []  # npm/yarn/pnpm run NAME: the script name is not an argument
    return rest


async def run_oracle(spec, timeout=60):
    """(example answers, cases) from the oracle, run in its own sandbox folder; None if it fails."""
    from developer_workspace import Workspace
    root = Path(tempfile.mkdtemp(prefix='earendel-oracle-'))
    try:
        workspace = Workspace(root / 'oracle')
        workspace.write_file('oracle.py', spec['oracle'])
        workspace.write_file('runner.py', RUNNER)
        workspace.write_file('examples.json', json.dumps([{'args': e['args'], 'stdin': e['stdin']}
                                                          for e in spec['examples']]))
        result = await workspace.run_command(['python3', 'runner.py'], timeout=timeout)
        report = workspace.root / 'build' / 'oracle.json'
        if not result.get('ok') or not report.is_file() or report.is_symlink():
            return None
        value = json.loads(report.read_text(encoding='utf-8'))
        return None if value.get('error') else value
    except (OSError, ValueError):
        return None
    finally:
        shutil.rmtree(root, ignore_errors=True)


# An example whose command names a data file the project does not have ("kmeans.py input.csv 2") means that
# file holds the example's data: the host writes it under build/ and passes that path. The data stays on
# standard input too, for programs that read it there. 2026-10-25: without the file, 14 finishes of a
# correct k-means program were refused ("file not found", exit 2) and the job ran out of turns.
INPUT_DIR = 'build/acceptance-in'


SOURCE_SUFFIXES = ('.py', '.js', '.mjs', '.cjs', '.ts', '.rs')


def input_file_args(args):
    """Data files the example names. One the actor made for its own tests (a points.csv with other data)
    must not stand in for the example's data; source files are never data."""
    return [arg for arg in args if not arg.startswith('-') and re.fullmatch(r'[\w.-]+\.[A-Za-z0-9]{1,5}', arg)
            and not arg.lower().endswith(SOURCE_SUFFIXES)]


async def run_program(workspace, spec, args, stdin, cancel_event=None, timeout=30):
    args = [str(arg) for arg in args]
    root = getattr(workspace, 'root', None)
    names = input_file_args(args) if stdin and root else []
    if names and hasattr(workspace, 'write_output'):
        workspace.write_output(f'{INPUT_DIR}/{names[0]}', str(stdin).encode('utf-8'))
        args = [f'{INPUT_DIR}/{arg}' if arg == names[0] else arg for arg in args]
    argv = program_argv(spec, args)
    try:
        result = await workspace.run_command(argv, cancel_event=cancel_event, timeout=timeout,
                                             stdin=str(stdin).encode('utf-8'))
        return {**result, 'argv': argv}
    finally:
        if names and hasattr(workspace, 'remove_output'):
            workspace.remove_output(INPUT_DIR)


def _shown(args, stdin):
    line = ' '.join(args) if args else '(no arguments)'
    data = stdin if len(stdin) <= 120 else stdin[:117] + '...'
    return f'`{line}`' + (f' with input {data!r}' if stdin else '')


def _evidence(result):
    """What the host really ran and what the program said on stderr (session C, Medium ml-kmeans 2026-10-26:
    "printed '' with exit code 2" alone led to path-guessing code; the cause was on stderr)."""
    shown = f'; the host ran `{" ".join(result["argv"])}`' if result.get('argv') else ''
    stderr = normalize(result.get('stderr', ''))
    if stderr:
        shown += f'; stderr ends: {stderr[-400:]!r}'
    if result.get('timed_out'):
        shown += '; it timed out'
    return shown


def _cut(text, limit=200):
    text = normalize(text)
    return text if len(text) <= limit else text[:limit] + f'... ({len(text)} characters)'


async def check(workspace, spec, cancel_event=None):
    """Run the program on the request's examples and on the oracle's cases.

    Returns {'examples': [failures], 'disagreements': [...], 'oracle': 'used'|'unvalidated'|'rejected'|'absent',
    'ran': n}, plus 'unvalidated': [...] when no stated example validated the oracle. Each failure states the command, what the program printed and what was expected.
    """
    report = {'examples': [], 'disagreements': [], 'oracle': 'absent', 'ran': 0}
    for example in spec['examples']:
        # An example the host cannot run as written (a placeholder such as <cartella>, a command it does not
        # allow) says nothing about the program: information, never a block (2026-10-25 bench: 42 refusals).
        if any(re.fullmatch(r'<[^<>]+>', str(arg)) for arg in example['args']):
            report.setdefault('unvalidated', []).append(f'{_shown(example["args"], example["stdin"])} is not literal')
            continue
        result = await run_program(workspace, spec, example['args'], example['stdin'], cancel_event)
        report['ran'] += 1
        if result.get('reason') and result.get('exit_code') is None:
            report.setdefault('unvalidated', []).append(
                f'{_shown(example["args"], example["stdin"])} could not run: {result["reason"]}')
            continue
        if normalize(result.get('stdout', '')) != normalize(example['stdout']) or result.get('exit_code') != example['exit_code']:
            report['examples'].append(
                f'the request\'s example {_shown(example["args"], example["stdin"])} printed '
                f'{_cut(result.get("stdout", ""))!r} with exit code {result.get("exit_code")}; the request says '
                f'{_cut(example["stdout"])!r} with exit code {example["exit_code"]}' + _evidence(result))
    if not spec['oracle'].strip():
        return report
    answers = await run_oracle(spec)
    if answers is None:
        report['oracle'] = 'failed'
        return report
    # The oracle earns trust only by reproducing every example the request states.
    for example, answer in zip(spec['examples'], answers['examples']):
        if (answer.get('error') or normalize(answer['stdout']) != normalize(example['stdout'])
                or answer['exit_code'] != example['exit_code']):
            report['oracle'] = 'rejected'
            # Recorded so a rejection can be judged later (S2 analysis: 9 rejections, no reason kept).
            report['oracle_reason'] = (f'on {_shown(example["args"], example["stdin"])} it answered '
                                       f'{_cut(answer.get("stdout", ""))!r} exit {answer.get("exit_code")}'
                                       + (f' ({str(answer["error"])[:120]})' if answer.get('error') else ''))
            return report
    # With no stated example nothing has validated it (M1.11: all 10 recorded chat specs had none, and
    # their oracles blocked 8 times out of 8 on correct readings of a file the oracle could not
    # describe). Its disagreements are then information, never a block.
    report['oracle'] = 'used' if spec['examples'] else 'unvalidated'
    found = report['disagreements'] if spec['examples'] else report.setdefault('unvalidated', [])
    for case in answers['cases']:
        if case.get('error') or len(case['stdin']) > MAX_INPUT_CHARS:
            continue
        result = await run_program(workspace, spec, case['args'], case['stdin'], cancel_event)
        if result.get('exit_code') is None and not result.get('timed_out'):
            continue   # the host could not run it: says nothing about the program (runs 1 and 1b)
        report['ran'] += 1
        if normalize(result.get('stdout', '')) != normalize(case['stdout']) or result.get('exit_code') != case['exit_code']:
            found.append(
                f'{_shown(case["args"], case["stdin"])} printed {_cut(result.get("stdout", ""))!r} with exit code '
                f'{result.get("exit_code")}; an independent reading of the request expects '
                f'{_cut(case["stdout"])!r} with exit code {case["exit_code"]}' + _evidence(result))
            if len(found) >= 3:
                break
    return report


def validate_spec(value):
    if not value.get('applicable'):
        return None
    command = value.get('command') or []
    if not command or not all(isinstance(part, str) and part for part in command):
        return None
    return value


def spec_messages(request, runtime):
    return [{'role': 'system', 'content': SPEC_INSTRUCTION},
            {'role': 'user', 'content': f'<request>\n{request}\n</request>\n<runtime>{runtime}</runtime>'}]


def source_fingerprint(source):
    digest = hashlib.sha256()
    for path, text in sorted(source.items()):
        digest.update(path.encode() + b'\0' + text.encode() + b'\0')
    return digest.hexdigest()
