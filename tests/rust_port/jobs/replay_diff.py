"""Replay differential: Python's and Rust's ToolLoopJob driven by the same generated scripts.

    EARENDEL_CORE_BRIDGE=... python3 -B tests/rust_port/jobs/replay_diff.py --seeds 0:300

Each seed generates a scripted model (the `Scripted` pattern of tests/test_developer_tools.py):
random tool calls with valid and invalid arguments, repeats, A->B->A edit toggles, apply_edit
misses, early finishes, reasoning-only and truncated turns, engine errors, reviewer verdicts,
sometimes the person's attached file, a follow-up, the v2 reviewer. The job runs on a real
developer_workspace.Workspace in a scratch folder (same path for both sides, recreated empty).
One process runs every seed with the Python job, another with the Rust job (tests/rust_port/jobs/
proxy.py); each records every chat request (messages, tools, options), every workspace call with
its arguments and result, every reviewer request, the final result, history and transcript. The
records are compared byte for byte (json.dumps, key order kept), apart from timing fields.
"""
import argparse
import asyncio
from collections import Counter
import inspect
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))

TIMING = {'elapsed_ms', 'where', 'firstcontent_ms', 'lastcontent_ms'}
# phase_seconds (main fa8607c4): its values are wall-clock seconds; the keys and their presence are compared.
TIMING_DICTS = {'phase_seconds'}


def plain(value):
    """JSON form of a recorded value (bytes as hex, objects by type name)."""
    if isinstance(value, (bytes, bytearray)):
        return {'bytes': bytes(value).hex()}
    if isinstance(value, tuple):
        return {'tuple': [plain(v) for v in value]}
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): ('<timing>' if k in TIMING else
                         {kk: '<timing>' for kk in v} if k in TIMING_DICTS and isinstance(v, dict) else plain(v))
                for k, v in value.items()}
    if isinstance(value, set):
        return {'set': sorted(plain(v) for v in value)}
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, asyncio.Event):
        return {'event': value.is_set()}
    return {'object': type(value).__name__}


# Process runs depend on the machine's load (a busy Mac answers process_unavailable): the Rust side
# gets the Python side's recorded results for these, after checking it asked for the same run.
# export_zip too: with a real rustc the Python side's rust_build leaves build/app in the workspace and
# its zip carries it, while the Rust side, whose runs are replayed, never built one.
REPLAYED = ('run', 'run_command', 'run_shell', 'observe_app', 'remove_stray_outputs', 'stage_migration', 'export_zip')


class Replayed:
    def __init__(self, result):
        self.result = result


def revive(value):
    if isinstance(value, list):
        return [revive(v) for v in value]
    if isinstance(value, dict):
        if set(value) == {'bytes'}:
            return bytes.fromhex(value['bytes'])
        if set(value) == {'tuple'}:
            return tuple(revive(v) for v in value['tuple'])
        return {k: revive(v) for k, v in value.items()}
    return value


class Recorder:
    """The workspace, with every public call recorded (and process runs replayed)."""

    def __init__(self, workspace, log, replay=None):
        object.__setattr__(self, '_ws', workspace)
        object.__setattr__(self, '_log', log)
        object.__setattr__(self, '_replay', replay)

    def __getattr__(self, name):
        value = getattr(self._ws, name)
        if name.startswith('_') or not callable(value):
            return value
        log = self._log
        replay = self._replay
        if replay is not None and name in REPLAYED:
            original = value

            def take(args, kwargs):
                recorded = next((r for r in replay if r['call'] == name), None)
                if recorded is None:
                    return None
                replay.remove(recorded)
                return Replayed(revive(recorded.get('result')))

            if inspect.iscoroutinefunction(original):
                async def value(*args, **kwargs):
                    hit = take(args, kwargs)
                    return hit.result if hit is not None else await original(*args, **kwargs)
            else:
                def value(*args, **kwargs):
                    hit = take(args, kwargs)
                    return hit.result if hit is not None else original(*args, **kwargs)

        def entry(args, kwargs):
            return {'call': name, 'args': plain(list(args)), 'kwargs': plain(dict(kwargs))}

        if inspect.iscoroutinefunction(value):
            async def wrapped(*args, **kwargs):
                row = entry(args, kwargs)
                log.append(row)
                try:
                    result = await value(*args, **kwargs)
                except BaseException as error:
                    row['raised'] = [type(error).__name__, str(error)]
                    raise
                row['result'] = plain(result)
                return result
        else:
            def wrapped(*args, **kwargs):
                row = entry(args, kwargs)
                log.append(row)
                try:
                    result = value(*args, **kwargs)
                except BaseException as error:
                    row['raised'] = [type(error).__name__, str(error)]
                    raise
                row['result'] = plain(result)
                return result
        return wrapped


# -- script generation ----------------------------------------------------------------------

PROGRAMS = ['print("ok")\n', 'import sys\nprint(len(sys.argv))\n',
            'import sys\nfor line in open(sys.argv[1]):\n    print(line.strip().upper())\n',
            'def total(xs):\n    return sum(xs)\n\nprint(total([1, 2, 3]))\n', 'print(1/0)\n', 'syntax error(\n',
            'import csv, sys\nrows = list(csv.reader(open(sys.argv[1])))\nprint(len(rows))\n']
RUST = ['fn main() {}\n#[cfg(test)] mod tests { #[test] fn t() { assert_eq!(1, 1); } }\n',
        'fn main() { println!("hi"); }\n', 'fn main() { let x: u8 = "no"; }\n']
NAMES = ['main.py', 'util.py', 'tests/test_main.py', 'notes.txt', 'build/x.py', '../escape.py', '.env', 'Main.py']
CSV = 'Data;Importo\n01/02/2024;12,50\n03/02/2024;7,00\n'


def call(tool, **arguments):
    return {"function": {"name": tool, "arguments": arguments}}


def turn(*calls, content='', done_reason='stop', thinking=''):
    return {'content': content, 'tool_calls': list(calls), 'done_reason': done_reason, 'thinking': thinking}


def generate(seed):
    rng = random.Random(seed)
    runtime = rng.choice(['python'] * 6 + ['node', 'rust'])
    data = runtime != 'rust' and rng.random() < 0.3
    request = rng.choice(['Fammi uno script che legge il CSV esportato e somma gli importi per mese.',
                          'Write a small program that prints the total of a list of numbers.',
                          'Un programma che conta le righe di un file di log.',
                          'Implement a counter with ordered history and tests.'])
    contract = {'request': request, 'runtime': runtime, 'role': rng.choice(['development'] * 4 + ['backend']),
                'needs_launch': False, 'limit_s': 3600}
    if rng.random() < 0.15:
        contract['continues'] = True
        contract['request'] = request + '\n\nRichiesta successiva dell’utente:\nIl totale è sbagliato.'
    files = {}
    turns = []
    main = {'python': 'main.py', 'node': 'main.js', 'rust': 'main.rs'}[runtime]
    sources = RUST if runtime == 'rust' else PROGRAMS if runtime == 'python' else ['console.log(1)\n', 'console.log(process.argv.length)\n']
    for _ in range(rng.randint(3, 14)):
        r = rng.random()
        if r < 0.07:
            turns.append({'raise': rng.choice(['ValueError:local_model_failed', 'ValueError:thinking_budget',
                                               'TimeoutError:local_model_timeout', 'ValueError:model_output_too_large',
                                               'ValueError:local_model_truncated'])})
            continue
        if r < 0.12:
            turns.append(turn(content=rng.choice(['', 'Thinking about it.', 'x' * 3000]),
                              done_reason=rng.choice(['stop', 'length'])))
            continue
        calls = []
        for _ in range(rng.choice([1, 1, 1, 2, 3, 5])):
            k = rng.random()
            path = main if rng.random() < 0.7 else rng.choice(NAMES)
            if k < 0.25:
                content = rng.choice(sources)
                files[path] = content
                calls.append(call('write_file', path=path, content=content))
            elif k < 0.40 and files:
                path = rng.choice(sorted(files))
                text = files[path]
                if rng.random() < 0.6 and len(text) > 4:
                    a = rng.randrange(0, len(text) - 3)
                    old = text[a:a + rng.randint(2, 6)]
                else:
                    old = rng.choice(['missing literal', 'print', 'fn main'])
                new = rng.choice(['print', '# changed', old, 'fn main'])
                calls.append(call('apply_edit', path=path, old=old, new=new))
                if old in text and text.count(old) == 1:
                    files[path] = text.replace(old, new)
                    if rng.random() < 0.3:
                        calls.append(call('apply_edit', path=path, old=new, new=old))
            elif k < 0.48:
                calls.append(call('read_file', path=rng.choice([path, 'nope.py'])))
            elif k < 0.53:
                calls.append(call('list_files'))
            elif k < 0.60:
                calls.append(call('run_check', profile=rng.choice(['python_check', 'python_test', 'rust_build',
                                                                   'rust_test', 'node_check', 'cargo_build']),
                                  **({'path': rng.choice(['', main])} if rng.random() < 0.5 else {})))
            elif k < 0.70:
                command = rng.choice([f'python3 {main}', f'python3 {main} build/in/estratto.csv', 'ls',
                                      'cat main.py | wc -l', 'python3 "unterminated', f'node {main}', 'build/app'])
                calls.append(call('run_command', command=command, **({'stdin': 'a\nb\n'} if rng.random() < 0.2 else {})))
            elif k < 0.74:
                calls.append(call('update_plan', steps=rng.choice([[{'step': 'write', 'status': 'doing'}], 'x', [],
                                                                    json.dumps([{'step': 'a', 'status': 'done'}])])))
            elif k < 0.77:
                calls.append(call('read_skill', name=rng.choice(['python-cli', 'nope', '../x'])))
            elif k < 0.79:
                calls.append(call('install_package', name='numpy'))
            elif k < 0.82:
                calls.append({'function': {'name': rng.choice(['run_shell', '', 'finish']), 'arguments': rng.choice(
                    [{}, {'x': 1}, '{"summary": "s"}', '{bad', {'summary': 3}])}})
            elif k < 0.85:
                calls.append(call('observe_app', seconds='3'))
            elif k < 0.88 and turns:
                previous = rng.choice(turns)
                if isinstance(previous, dict) and previous.get('tool_calls'):
                    calls.append(previous['tool_calls'][0])
                else:
                    calls.append(call('list_files'))
            else:
                calls.append(call('finish', summary=rng.choice(['Done.', 'x' * 2001, 'Il programma funziona.']),
                                  **({'memory': 'run: python3 main.py data.csv'} if rng.random() < 0.3 else {})))
        turns.append(turn(*calls, thinking=rng.choice(['', 'I will act.'])))
    reviews = [rng.random() < 0.6 for _ in range(6)]
    script = {'contract': contract, 'turns': turns, 'reviews': reviews, 'data': data,
              'max_turns': rng.choice([4, 8, 12, 15]), 'v2': rng.random() < 0.2, 'shell': rng.random() < 0.85}
    # Acceptance by execution (sync of 2026-10-25): its own random stream, so the scripts above stay as
    # they were. A stated example with a data file, a placeholder, a usage name; repeated finishes reach
    # ACCEPTANCE_BLOCKS_PER_JOB and the override.
    extra = random.Random(seed * 7919 + 1)
    if runtime != 'rust' and extra.random() < 0.3:
        # main b55c24ad: the spec row keeps the examples (stdin and stdout cut to 500 characters, at most ten),
        # example values in the command are not doubled, a script repeated by the example is dropped, and a
        # rejected oracle's reason reaches the acceptance row.
        examples = [{'args': extra.choice([['input.csv'], ['<cartella>', '--top', '2'], [], ['data.csv', '2'], ['x.py'], [main, '2']]),
                     'stdin': extra.choice(['a\nb\n', '', 'Data;Importo\n1;2\n', 'x' * 600]),
                     'stdout': extra.choice(['2', 'ok', '', 'é😀' * 300]),
                     'exit_code': 0} for _ in range(extra.choice([0, 1, 1, 2, 11]))]
        command = extra.choice([['python3', main], ['node', main], ['app'], ['{program}'], [main], ['app', '2', 'main.rs', 'sub']])
        oracle = extra.choice(['', '', 'def expected(args, stdin):\n    return "zz\\n", 0\ndef cases():\n    return []\n'])
        script['acceptance'] = extra.choice([{'applicable': True, 'command': command, 'examples': examples, 'oracle': oracle},
                                             {'applicable': False, 'command': [], 'examples': [], 'oracle': ''},
                                             'raise'])
        script['turns'] = script['turns'] + [turn(call('finish', summary='Done.'))] * extra.choice([2, 5, 6])
        script['max_turns'] = max(script['max_turns'], len(script['turns']))
    # A review model that breaks down (sync of main b91da971): its own random stream again. The reviewer
    # raises on one of its calls; a REVIEW_BREAKDOWNS reason delivers with a concern, any other propagates.
    breakdown = random.Random(seed * 104729 + 7)
    if breakdown.random() < 0.3:
        script['breakdown'] = {
            'at': breakdown.choice([0, 0, 1, 2]),
            'error': breakdown.choice(['local_model_failed', 'local_model_invalid', 'local_model_truncated',
                                       'local_model_incomplete', 'model_output_too_large', 'review_output_limit',
                                       'review_invalid_json', 'review_invalid_answer', 'local_model_unavailable',
                                       'review_source_changed']),
            'metrics': breakdown.choice(['absent', None, {}, {'upstream_error': ''}, {'upstream_error': None},
                                         {'upstream_error': 'prediction aborted, token repeat limit reached'},
                                         {'upstream_error': 'é😀' * 200}, {'other': 1}])}
        if breakdown.random() < 0.5:
            script['turns'] = script['turns'] + [turn(call('finish', summary='Done.'))] * breakdown.choice([1, 3])
            script['max_turns'] = max(script['max_turns'], len(script['turns']))
    environment_gaps(seed, script, runtime, main)
    delegations(seed, script, main)
    return script


# Subagents (developer_subagent, ported 2026-10-29): their own random stream, so every script above stays
# as it was. The job offers delegate; a turn delegates and the following scripted turns are the subagent's:
# reads, checks, an experiment's edits (restored afterwards), a tool outside its kind, too many calls, a
# report as JSON, text or prose, an empty turn, a model error, a forced report that never comes, refusals
# (unknown kind, empty or long task, the delegation limit).
def delegations(seed, script, main):
    rng = random.Random(seed * 15485863 + 11)
    if rng.random() >= 0.3:
        return
    script['delegate'] = True

    def subagent_turn():
        return rng.choice([
            lambda: turn(call('read_file', path=rng.choice([main, 'nope.py']))),
            lambda: turn(call('list_files')),
            lambda: turn(call('run_check', profile=rng.choice(['python_check', 'python_test']), path=main)),
            lambda: turn(call('run_command', command=rng.choice([f'python3 {main}', 'ls']))),
            lambda: turn(call('write_file', path=rng.choice([main, 'probe.py']), content='print("no")\n')),
            lambda: turn(call('apply_edit', path=main, old='print', new='# changed')),
            lambda: turn(*[call('read_file', path=main)] * 5),
            lambda: turn(call('finish', summary='Done.')),
            lambda: turn(content=rng.choice(['', 'Looking.']), thinking=rng.choice(['', 'Think.'])),
            lambda: {'raise': rng.choice(['ValueError:local_model_failed', 'TimeoutError:'])},
        ])()

    def ending():
        return rng.choice([
            lambda: turn(call('report', result=rng.choice(['main.py prints 6.', 'x' * 2500, '']))),
            lambda: turn(call('report', result={'answer': 'ok'})),
            lambda: turn(content=rng.choice(['It prints 6.', '{"result": "6"}'])),
            lambda: turn(),
            lambda: turn(call('report', result='late'), call('read_file', path=main)),
        ])()

    turns = list(script['turns'])
    for _ in range(rng.choice([1, 1, 2, 3, 7])):
        delegate = call('delegate', kind=rng.choice(['explore', 'diagnose', 'experiment', 'experiment', 'nope']),
                        task=rng.choice(['Does main.py run on the sample?', '', 'x' * 2001,
                                         'Try x = 2 and tell me if the check passes.']))
        block = [turn(*[delegate] * rng.choice([1, 1, 1, 2]))]
        block += [subagent_turn() for _ in range(rng.choice([0, 1, 2, 4, 11]))] + [ending()]
        at = rng.randint(0, len(turns))
        turns[at:at] = block
    script['turns'] = turns
    script['max_turns'] = max(script['max_turns'], len(script['turns']))


# Session A's environment gaps (main a3a9201b..613fd807, 61ce2e30, 0de9b5c7, fa8607c4): their own random
# stream, so every script above stays as it was. delete_file, on=current|previous, build/app rebuilt before
# use, try_input_variants on a build/ file, observe_app's window and screen captures, the brief's sanitize
# and check_brief, and the deadline stretched from measured speeds. The workspace runs checks and opens the
# app through a deterministic stand-in (FakeRuns), so a rust_build can succeed on a Mac whose sandbox has no
# rustc; both sides use the same one, and the job is what is compared.
SLOW, FAST = {'eval_count': 80, 'eval_duration': 10 * 10 ** 9}, {'eval_count': 400, 'eval_duration': 10 * 10 ** 9}


def environment_gaps(seed, script, runtime, main):
    rng = random.Random(seed * 15485863 + 3)
    if rng.random() >= 0.45:
        return
    gaps = {'fake_runs': True, 'unavailable': rng.random() < 0.25, 'build_sample': rng.random() < 0.6}
    other = 'helper.rs' if runtime == 'rust' else 'helper.py'
    source = {'rust': 'fn main() { println!("hi"); }\n', 'node': 'console.log(1)\n'}.get(runtime, 'print("ok")\n')
    test_profile = {'rust': 'rust_test', 'node': 'node_test'}.get(runtime, 'python_test')
    build_profile = {'rust': 'rust_build', 'node': 'node_check'}.get(runtime, 'python_check')
    run = {'rust': 'build/app a b', 'node': f'node {main}'}.get(runtime, f'python3 {main}')
    pool = [
        lambda: call('delete_file', path=rng.choice([other, 'sample.csv', 'missing.csv', 'build/app', main, 'build/sample.csv'])),
        lambda: call('run_check', profile=test_profile, path=main, on=rng.choice(['previous', 'previous', 'current', 'later'])),
        lambda: call('run_check', profile=rng.choice([build_profile, 'rust_build']), path=main,
                     on=rng.choice(['previous', 'current'])),
        lambda: call('run_command', command=rng.choice([run, 'build/app', 'ls build', f'cat {main} | wc -l']),
                     **({'on': rng.choice(['previous', 'current', 'x'])} if rng.random() < 0.7 else {}),
                     **({'stdin': 'a,b\n'} if rng.random() < 0.3 else {})),
        lambda: call('try_input_variants', command=rng.choice([run + ' sample.csv', 'build/app sample.csv',
                                                               f'python3 {main} build/sample.csv']),
                     input=rng.choice(['sample.csv', 'build/sample.csv', 'build/none.csv']),
                     how=rng.choice(['file', 'stdin'])),
        lambda: call('apply_edit', path=main, old=rng.choice(['hi', 'ok', '1']), new=rng.choice(['ho', 'okay', '2'])),
        lambda: call('write_file', path=rng.choice([main, other]), content=rng.choice([source, source + '// x\n'])),
        lambda: call('observe_app', seconds=rng.choice(['3', '']), screen=rng.choice(['', 'FF0000,0000FF', '#00ff00']),
                     **({'screen_after': '2:0000FF'} if rng.random() < 0.3 else {})),
        lambda: call('finish', summary=rng.choice(['Done.', 'y' * rng.choice([2000, 2001, 2345])])),
    ]
    turns = [turn(call('write_file', path=main, content=source), call('write_file', path='sample.csv', content=CSV)),
             turn(call('run_check', profile=build_profile, path=main))]
    if rng.random() < 0.2:
        # on=previous before any change in this job: no_previous_source (or, after the main stream's writes, a run).
        turns.insert(0, turn(call('run_check', profile=test_profile, path=main, on='previous'),
                             call('run_command', command=f'cat {main}', on='previous')))
    for _ in range(rng.randint(2, 7)):
        turns.append(turn(*[rng.choice(pool)() for _ in range(rng.choice([1, 2, 3, 4]))]))
    # Measured speeds that cross SLOW_ACTOR_TOKENS_PER_S both ways: one slow turn, two slow, slow then
    # fast, fast then slow, three slow (a second stretch is attempted and refused).
    pattern = rng.choice([[], [SLOW], [SLOW, SLOW], [SLOW, FAST], [FAST, SLOW, SLOW], [SLOW, SLOW, SLOW, SLOW],
                          [{'eval_count': 149, 'eval_duration': 10 * 10 ** 9}, {'eval_count': 150, 'eval_duration': 10 ** 10}]])
    for at, metrics in enumerate(pattern):
        if at < len(turns):
            turns[at] = {**turns[at], '_metrics': metrics}
    script['turns'] = script['turns'] + turns
    script['max_turns'] = max(script['max_turns'], len(script['turns']))
    if rng.random() < 0.4:
        script['contract'] = {**script['contract'], 'needs_launch': True}
        gaps['frames'] = rng.choice(['bordered', 'plain', 'none', 'nosize'])
        gaps['captures'] = rng.choice([0, 1, 2, 4])
    if rng.random() < 0.5:
        gaps['brief'] = brief_script(rng, script['contract']['request'])
    script['gaps'] = gaps


def brief_script(rng, request):
    """What the fake chat_turn answers the brief call and its check (developer_brief.make_brief)."""
    quoted = request.split()[0] if request.split() else 'x'
    long_item = ('The program reads the export and keeps every row. ' * 13)[:rng.choice([599, 600, 650])]
    brief = {'goal': 'Sum the amounts per month.', 'summary': rng.choice(['', 'Sommo gli importi per mese.']),
             'requirements': rng.choice([['Reads the CSV export.', f"Prints the header '{request[:12]}  x'.",
                                          'Run it with cargo run -- data.csv.'],
                                         ['Reads the CSV export.'], ['Use npm install first.', 'Totals per month.']]),
             'interfaces': ['python3 main.py data.csv', 'cargo test'], 'constraints': [long_item, 'Offline.'],
             'acceptance': ['Run pip install pandas then check.', 'It prints 19.50 for February.'],
             'open_questions': [{'question': 'Which separator?', 'changes_result': False,
                                 'default': rng.choice(['";"', 'Use brew to install it.', ''])},
                                {'question': 'Which month format?', 'changes_result': rng.random() < 0.2,
                                 'default': 'YYYY-MM'}]}
    says = request[:40]
    check = rng.choice([
        {'contradictions': []},
        {'contradictions': [{'item': 'R1', 'request_says': says}]},
        {'contradictions': [{'item': 'R1.', 'request_says': says}, {'item': 'D1', 'request_says': says},
                            {'item': 'Z9', 'request_says': says}, {'item': 'A1', 'request_says': 'a paraphrase only'}]},
        {'contradictions': [{'item': f'R{i}', 'request_says': says} for i in range(1, 6)]},
        {'contradictions': [{'item': 'I1', 'request_says': says}, {'item': 'I1', 'request_says': says + ' '}]},
        {'other': 1}, [1, 2], 'not json', 'raise:TimeoutError:local_model_timeout', 'raise:OSError:refused',
        'raise:ValueError:local_model_failed', 'raise:RuntimeError:boom'])
    first = rng.choice([brief, brief, brief, 'not json', 'raise:ValueError:local_model_failed'])
    return {'brief': first, 'check': check, 'quoted': quoted}


class Scripted:
    def __init__(self, turns, record):
        self.turns, self.record = list(turns), record

    async def __call__(self, model, messages, tools_, timeout, **options):
        self.record.append({'model': model, 'messages': json.dumps(messages, ensure_ascii=False),
                            'tools': json.dumps(tools_, ensure_ascii=False), 'timeout': timeout,
                            'options': plain(options)})
        reply = self.turns.pop(0) if self.turns else turn()
        if 'raise' in reply:
            kind, message = reply['raise'].split(':')
            raise {'ValueError': ValueError, 'TimeoutError': TimeoutError}[kind](message)
        reply = dict(reply)
        metrics = reply.pop('_metrics', None)
        return reply, dict(metrics) if metrics is not None else {'eval_count': 1}


class FakeRuns:
    """Deterministic check and app runs for the environment-gap scripts (mixed into Workspace)."""
    observe_frames = 'plain'
    observe_captures = 0

    async def run(self, profile, path='', cancel_event=None, timeout=120):
        source = ''.join(self.read_file(p) for p in sorted(r['path'] for r in self.list_files())
                         if p.endswith(('.rs', '.py', '.js')))
        broken = '"no"' in source or 'syntax error' in source
        warning = 'warning: unused variable: `x`\n --> main.rs:1:15\n\nwarning: 1 warning emitted\n'
        stderr = ('error[E0308]: mismatched types\n --> main.rs:1:25\n' if broken else
                  warning if '// x' in source and profile == 'rust_build' else '')
        stdout = 'running 1 test\ntest t ... ok\n\ntest result: ok. 1 passed\n' if profile.endswith('_test') and not broken else ''
        return {'ok': not broken, 'exit_code': 1 if broken else 0, 'stdout': stdout, 'stderr': stderr,
                'timed_out': False, 'cancelled': False, 'artifacts': []}

    async def observe_app(self, seconds, keys='', cancel_event=None, screen='', screen_after=''):
        swatch = lambda x, color: {'rect': [x, 40, 24, 24], 'color': color}
        inner = lambda x, color: {'rect': [x + 2, 42, 20, 20], 'color': color}
        items = [{'text': 'Colori: 2'}, swatch(10, [0.5, 0.5, 0.5]), swatch(50, [0, 0, 1])]
        if self.observe_frames == 'bordered':
            items = items[:2] + [inner(10, [1, 0, 0])] + items[2:] + [inner(50, [0, 1, 0]), {'rect': [0, 0, 300, 200]}]
        frames = [] if self.observe_frames == 'none' else [
            {'t': 0.5 * i, **({} if self.observe_frames == 'nosize' else {'width': 420.4 + i, 'height': 300.5}),
             'items': items} for i in range(3)]
        captures = [{'t': 0.25 * i, 'width': 256, 'height': 160.0,
                     'colors': [['#ff0000', 31.0], ['#0000ff', 8.5], ['#1e1e1e', 0.000012], ['#ffffff', 1234567.0], ['#000000', 3]]}
                    for i in range(self.observe_captures)]
        return {'ok': bool(frames), 'frames': frames, 'captures': captures, 'exit_code': 0, 'timed_out': False,
                'stderr': '', **({} if frames else {'reason': 'no_frames'})}


def v2_generate(record):
    async def generate(messages, schema, validator, timeout, thinking, step='check'):
        record.append({'step': step, 'messages': json.dumps(messages, ensure_ascii=False), 'thinking': thinking,
                       'timeout': timeout})
        answers = {'extract': {'requirements': [{'requirement': 'prints the total', 'expected': 'the sum'}]},
                   'trace': {'traces': [{'number': 1, 'actual': 'prints it', 'status': 'met', 'quote': 'print'}],
                             'defects': []},
                   'check': {'difference_found': False, 'difference': '', 'quote': ''},
                   'judge': {'verdicts': []}}
        return validator(answers[step]), {'step': step}
    return generate


async def run_one(seed, script, root, side, replay=None):
    import developer_tools
    from developer_workspace import Workspace
    from developer_review_v2 import with_review_v2
    record = {'seed': seed, 'chat': [], 'workspace': [], 'reviewer': [], 'engine': []}
    if root.exists():
        shutil.rmtree(root)
    gaps = script.get('gaps') or {}
    record['gaps'] = bool(gaps)
    if gaps.get('fake_runs'):
        members = {'observe_frames': gaps.get('frames', 'plain'), 'observe_captures': gaps.get('captures', 0)}
        if gaps.get('unavailable'):
            members.update({'delete_file': None, 'read_output': None})
        base = Workspace(root)
        base.__class__ = type('GapWorkspace', (FakeRuns, Workspace), members)
        if gaps.get('build_sample'):
            base.write_output('build/sample.csv', CSV.encode())
        workspace = Recorder(base, record['workspace'], replay)
    else:
        workspace = Recorder(Workspace(root), record['workspace'], replay)
    queue = list(script['reviews'])

    breakdown = script.get('breakdown')
    reviews_seen = []

    async def reviewer(model, messages, timeout):
        record['reviewer'].append({'messages': json.dumps(messages, ensure_ascii=False), 'timeout': timeout})
        reviews_seen.append(1)
        if breakdown and len(reviews_seen) - 1 == breakdown['at']:
            error = ValueError(breakdown['error'])
            if breakdown['metrics'] != 'absent':
                error.metrics = json.loads(json.dumps(breakdown['metrics']))
            raise error
        finish = queue.pop(0) if queue else True
        return {'files': [], 'checks': [], 'finish': finish,
                'summary': 'Traced the request.' if finish else 'The total is not computed.'}, {}

    async def engine(limit):
        record['engine'].append(limit)
        return True

    cls = developer_tools.ToolLoopJob
    if gaps.get('brief'):
        cls = type('Briefing', (cls,), {'brief_first': True})
        answers = [gaps['brief']['brief'], gaps['brief']['check']]
        record['brief_chat'] = []

        async def brief_chat(model, messages, tools_, timeout, **options):
            record['brief_chat'].append({'model': model, 'messages': json.dumps(messages, ensure_ascii=False),
                                         'tools': plain(tools_), 'timeout': timeout, 'options': plain(options)})
            answer = answers.pop(0) if answers else 'not json'
            if isinstance(answer, str) and answer.startswith('raise:'):
                _, kind, message = answer.split(':')
                raise {'ValueError': ValueError, 'TimeoutError': TimeoutError, 'OSError': OSError,
                       'RuntimeError': RuntimeError}[kind](message)
            return {'content': answer if isinstance(answer, str) else json.dumps(answer)}, {'eval_count': 3}
        developer_tools.chat_turn = brief_chat
    if not script['shell']:
        cls = type('NoShell', (cls,), {'shell': False})
    if script.get('delegate'):
        cls = type('Delegating', (cls,), {'delegate': True})
        record['delegate'] = True
    if script['v2']:
        cls = with_review_v2(cls, model=None, thinking=False)
    if 'acceptance' in script:
        spec = script['acceptance']

        async def accept(messages, schema, validator, timeout, thinking, step='check'):
            record['reviewer'].append({'step': step, 'messages': json.dumps(messages, ensure_ascii=False),
                                       'thinking': thinking, 'timeout': timeout})
            if spec == 'raise':
                raise ValueError('local_model_unavailable')
            return validator(json.loads(json.dumps(spec))), {'step': step}
        cls = type('Accepting', (cls,), {'acceptance_first': True, 'acceptance_generate': staticmethod(accept)})
    try:
        job = cls(workspace, script['contract'], 'fixture-model', chat=Scripted(script['turns'], record['chat']),
                  reviewer=reviewer, max_turns=script['max_turns'])
    except ValueError as error:
        record['constructor'] = str(error)
        return record
    job.wait_for_engine = engine
    if script['v2']:
        job.review_v2_generate = v2_generate(record['reviewer'])
    if script['data']:
        job.add_inputs([('estratto.csv', CSV.encode())])
    try:
        result = await job.run()
        record['result'] = plain(result)
    except BaseException as error:  # noqa: BLE001
        record['raised'] = [type(error).__name__, str(error)]
    finally:
        developer_tools.chat_turn = CHAT_TURN
    record['history'] = plain(job.history)
    record['messages'] = json.dumps(job.messages, ensure_ascii=False)
    record['progress'] = sorted(plain(job.progress_snapshot()).keys())
    return record


def refuse_live_ollama():
    """Never the live Ollama: developer_tools.chat_turn and thinking_supported open 127.0.0.1:11434
    directly, so the port is refused at the socket level (AGENT-BRIEF), not per client library."""
    import asyncio
    import socket
    open_connection, create_connection, connect = asyncio.open_connection, socket.create_connection, socket.socket.connect

    def live(host, port):
        if port == 11434 and host in ('127.0.0.1', 'localhost', '::1', None):
            raise ConnectionRefusedError('test isolation: 127.0.0.1:11434 is the live Ollama')

    async def guarded_open(host=None, port=None, *args, **kwargs):
        live(host, port)
        return await open_connection(host, port, *args, **kwargs)

    def guarded_create(address, *args, **kwargs):
        live(*address[:2])
        return create_connection(address, *args, **kwargs)

    def guarded_connect(self, address):
        if isinstance(address, tuple) and len(address) >= 2:
            live(*address[:2])
        return connect(self, address)
    asyncio.open_connection, socket.create_connection, socket.socket.connect = guarded_open, guarded_create, guarded_connect


async def side_main(side, seeds, out, root, replay_file=None):
    refuse_live_ollama()
    if side == 'rust':
        import proxy
        proxy.install()
    import developer_tools

    async def thinks(model, port=11434):
        return True
    developer_tools.thinking_supported = thinks
    global CHAT_TURN
    CHAT_TURN = developer_tools.chat_turn
    with open(out, 'w', encoding='utf-8') as handle:
        replays = {}
        if replay_file:
            for line in open(replay_file, encoding='utf-8'):
                row = json.loads(line)
                replays[row['seed']] = [r for r in row['workspace'] if r['call'] in REPLAYED]
        for seed in seeds:
            record = await run_one(seed, generate(seed), root, side, replays.get(seed) if replay_file else None)
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')
            handle.flush()


def first_difference(a, b, path='$'):
    if type(a) is not type(b):
        return path, a, b
    if isinstance(a, dict):
        if list(a) != list(b):
            return path + ' keys', list(a), list(b)
        for k in a:
            d = first_difference(a[k], b[k], f'{path}.{k}')
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            for i, (x, y) in enumerate(zip(a, b)):
                d = first_difference(x, y, f'{path}[{i}]')
                if d:
                    return d
            return path + ' len', len(a), len(b)
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_difference(x, y, f'{path}[{i}]')
            if d:
                return d
        return None
    if a == b:
        return None
    if isinstance(a, str):
        i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return f'{path} @{i}', a[max(0, i - 150):i + 250], b[max(0, i - 150):i + 250]
    return path, a, b


def TOOLS_SEEN(rows):
    """How often each new path ran (Python's records), so a run shows each was exercised."""
    seen = {}

    def count(key):
        seen[key] = seen.get(key, 0) + 1
    for row in rows:
        for h in row.get('history') or []:
            phase = h.get('phase')
            if phase in ('delete', 'previous_source', 'deadline_stretched'):
                count(phase)
            if phase == 'check' and h.get('origin') in ('rebuild', 'previous'):
                count('check_' + h['origin'])
            if phase == 'brief' and h.get('ok'):
                count('brief_check:' + str((h.get('metrics') or {}).get('check', '-'))[:20])
                if h['brief'].get('dropped'):
                    count('brief_dropped')
        result = row.get('result') or {}
        if 'phase_seconds' in result:
            count('phase_seconds')
        for c in row.get('workspace') or []:
            if c['call'] in ('delete_file', 'read_output'):
                count('ws_' + c['call'])
    return dict(sorted(seen.items()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--side', choices=['python', 'rust'])
    parser.add_argument('--seeds', default='0:300')
    parser.add_argument('--out')
    parser.add_argument('--root')
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--scratch', default=os.environ.get('TL', '/tmp'))
    parser.add_argument('--replay', help='recorded process results to replay (the Python side\'s records)')
    parser.add_argument('--compare-only', action='store_true', help='compare existing records')
    parser.add_argument('--actor-num-ctx', default=None,
                        help='EARENDEL_ACTOR_NUM_CTX for both sides (bench A/B setting; parity only)')
    args = parser.parse_args()
    start, stop = (int(x) for x in args.seeds.split(':'))
    seeds = range(start, stop)
    if args.side:
        asyncio.run(side_main(args.side, seeds, args.out, Path(args.root), args.replay))
        return 0
    scratch = Path(args.scratch) / 'replay'
    scratch.mkdir(parents=True, exist_ok=True)
    root = scratch / 'project'
    outs = {}
    for side in ('python', 'rust'):
        outs[side] = scratch / f'{side}-{start}-{stop}{"-ctx" + args.actor_num_ctx if args.actor_num_ctx else ""}.jsonl'
        if args.compare_only:
            continue
        command = [args.python, '-B', __file__, '--side', side, '--seeds', args.seeds, '--out', str(outs[side]),
                   '--root', str(root)]
        if side == 'rust':
            command += ['--replay', str(outs['python'])]
        env = dict(os.environ)
        if args.actor_num_ctx is not None:
            env['EARENDEL_ACTOR_NUM_CTX'] = args.actor_num_ctx
        subprocess.run(command, check=True, env=env)
    py_rows = [json.loads(line) for line in open(outs['python'], encoding='utf-8')]
    rs_rows = [json.loads(line) for line in open(outs['rust'], encoding='utf-8')]
    differences = 0
    for a, b in zip(py_rows, rs_rows):
        d = first_difference(a, b)
        if d:
            differences += 1
            print(f'seed {a["seed"]}: {d[0]}\n  python: {str(d[1])[:600]}\n  rust:   {str(d[2])[:600]}')
    chats = sum(len(r['chat']) for r in py_rows)
    calls = sum(len(r['workspace']) for r in py_rows)
    gaps = sum(1 for r in py_rows if r.get('gaps'))
    print(f'{gaps} scripts with environment gaps; tools {json.dumps(TOOLS_SEEN(py_rows))}')
    rows = [h for r in py_rows for h in r.get('history') or [] if isinstance(h, dict)]
    print(f"acceptance: {sum(1 for h in rows if h.get('spec_examples'))} spec rows with examples, "
          f"{sum(1 for h in rows if h.get('oracle_reason'))} rows with an oracle_reason")
    delegated = [h for h in rows if h.get('phase') == 'delegate']
    print(f"delegate: {sum(1 for r in py_rows if r.get('delegate'))} scripts offer it, {len(delegated)} subagent runs "
          f"({sum(1 for h in delegated if h.get('ok'))} ok, {sum(1 for h in delegated if h.get('restored'))} restored), "
          f"reasons {json.dumps(dict(sorted(Counter(str(h.get('reason')) for h in delegated).items())))}")
    print(f'{len(py_rows)} scripts ({chats} chat requests, {calls} workspace calls) under Python '
          f'{sys.version.split()[0]}: {differences} with differences')
    return 1 if differences or len(py_rows) != len(rs_rows) else 0


if __name__ == '__main__':
    sys.exit(main())
