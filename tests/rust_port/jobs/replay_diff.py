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


def plain(value):
    """JSON form of a recorded value (bytes as hex, objects by type name)."""
    if isinstance(value, (bytes, bytearray)):
        return {'bytes': bytes(value).hex()}
    if isinstance(value, tuple):
        return {'tuple': [plain(v) for v in value]}
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): ('<timing>' if k in TIMING else plain(v)) for k, v in value.items()}
    if isinstance(value, set):
        return {'set': sorted(plain(v) for v in value)}
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, asyncio.Event):
        return {'event': value.is_set()}
    return {'object': type(value).__name__}


# Process runs depend on the machine's load (a busy Mac answers process_unavailable): the Rust side
# gets the Python side's recorded results for these, after checking it asked for the same run.
REPLAYED = ('run', 'run_command', 'run_shell', 'observe_app', 'remove_stray_outputs', 'stage_migration')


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
        examples = [{'args': extra.choice([['input.csv'], ['<cartella>', '--top', '2'], [], ['data.csv', '2'], ['x.py']]),
                     'stdin': extra.choice(['a\nb\n', '', 'Data;Importo\n1;2\n']), 'stdout': extra.choice(['2', 'ok', '']),
                     'exit_code': 0} for _ in range(extra.choice([0, 1, 1, 2]))]
        command = extra.choice([['python3', main], ['node', main], ['app'], ['{program}'], [main]])
        script['acceptance'] = extra.choice([{'applicable': True, 'command': command, 'examples': examples, 'oracle': ''},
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
    return script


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
        return dict(reply), {'eval_count': 1}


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
    if not script['shell']:
        cls = type('NoShell', (cls,), {'shell': False})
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
        outs[side] = scratch / f'{side}-{start}-{stop}.jsonl'
        if args.compare_only:
            continue
        command = [args.python, '-B', __file__, '--side', side, '--seeds', args.seeds, '--out', str(outs[side]),
                   '--root', str(root)]
        if side == 'rust':
            command += ['--replay', str(outs['python'])]
        subprocess.run(command, check=True)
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
    print(f'{len(py_rows)} scripts ({chats} chat requests, {calls} workspace calls) under Python '
          f'{sys.version.split()[0]}: {differences} with differences')
    return 1 if differences or len(py_rows) != len(rs_rows) else 0


if __name__ == '__main__':
    sys.exit(main())
