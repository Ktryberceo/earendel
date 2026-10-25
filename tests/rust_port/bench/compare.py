"""Bench parity without the GPU: the same bench task through bench/run.py's Python job runner and
through the Rust runner (run_rust.py), both against a scripted fake Ollama, compared.

    python3 -B tests/rust_port/bench/compare.py --tasks hw-cobs-rust,ml-kmeans-python --scratch <dir>

Each side runs in its own process with its own fake server (fake_ollama.py) on a free port and
the same project path, through bench/run.py's `run_task` (same evidence layout, verifier and
classification). The Python side is the committed Python job: its model entry points
(`developer_tools.chat_turn`, `thinking_supported`) keep their code but get the fake's port, the
way tests/rust_port/recorder/record.py swaps their code without editing them. In both processes a
guard refuses any connection to 127.0.0.1:11434 (the real engine); the Rust runner gets the fake
endpoint through OLLAMA_URL.

Compared: every /api/chat request (head and body, byte for byte), every workspace call (name,
first argument, result), job.json, history.json and transcript.json without timing fields, the
project's files, and the verifier verdict. The only normalisation: timing fields (TIMING) and
durations printed by compilers and test runners inside tool output (DURATIONS), which differ
between any two runs of the same host.
"""
import argparse
import asyncio
import hashlib
import inspect
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import types
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))

REAL_PORT = 11434
TODAY = '2026-10-25'
TIMING = {'elapsed_ms', 'firstcontent_ms', 'lastcontent_ms', 'seconds', 'minutes', 'elapsed_s', 'duration_s',
          'started', 'deadline', 'where'}
DURATIONS = [re.compile(rb'\b\d+(?:\.\d+)?\s?(?:s|ms|secs?)\b'), re.compile(rb'finished in \d+\.\d+s')]
DEFAULT_TASKS = 'hw-sensor-frames-python,ml-kmeans-python,sw-kv-http-node,hw-can-dbc-decode-node,hw-cobs-rust,sys-hexdump-rust'


# -- guards -----------------------------------------------------------------------------------

def guard_real_engine():
    """No code in this process may reach 127.0.0.1:11434."""
    original_open = asyncio.open_connection
    original_create = socket.create_connection

    async def open_connection(host=None, port=None, *args, **kwargs):
        if port == REAL_PORT:
            raise ConnectionRefusedError('compare.py: the real Ollama port is off limits')
        return await original_open(host, port, *args, **kwargs)

    def create_connection(address, *args, **kwargs):
        if address[1] == REAL_PORT:
            raise ConnectionRefusedError('compare.py: the real Ollama port is off limits')
        return original_create(address, *args, **kwargs)

    asyncio.open_connection = open_connection
    socket.create_connection = create_connection


def force_port(module, name, port, position):
    """Keep the function object (defaults captured it) but call its code with the fake's port."""
    function = getattr(module, name)
    original = types.FunctionType(function.__code__, function.__globals__, f'_fake_{name}', function.__defaults__,
                                  function.__closure__)
    original.__kwdefaults__ = function.__kwdefaults__

    async def redirected(*args, **kwargs):
        args = list(args)
        if len(args) > position:
            args[position] = port
        else:
            kwargs['port'] = port
        return await original(*args, **kwargs)

    module.__dict__[f'_EARENDEL_FAKE_{name}'] = redirected
    source = f'async def {name}(*args, **kwargs):\n    return await _EARENDEL_FAKE_{name}(*args, **kwargs)\n'
    namespace = {}
    exec(compile(source, f'<fake port {name}>', 'exec'), function.__globals__, namespace)
    function.__code__ = namespace[name].__code__
    function.__defaults__ = None
    function.__kwdefaults__ = None


# -- workspace trace (Python side) -------------------------------------------------------------

TRACED = ('list_files', 'read_file', 'write_file', 'rollback_file', 'prerequisites', 'commands', 'check_identity',
          'run', 'run_command', 'run_shell', 'observe_app', 'remove_output', 'write_output', 'remove_stray_outputs',
          'install_package', 'package_app', 'export_zip', 'read_memory', 'write_memory', 'admission')
NO_RESULT = {'write_file', 'rollback_file', 'write_output', 'remove_output', 'package_app', 'write_memory'}


def plain(value):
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
    if isinstance(value, Path):
        return str(value)
    return value


def trace_python_workspace(log_path):
    import developer_workspace

    base = developer_workspace.Workspace

    def note(call, key, result=None, raised=None):
        entry = {'call': call, 'key': plain(key)}
        if raised is not None:
            entry['raised'] = [type(raised).__name__, str(raised)]
        else:
            entry['result'] = None if call in NO_RESULT else plain(result)
        with open(log_path, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + '\n')

    class TracedWorkspace(base):
        def __init__(self, root):
            try:
                super().__init__(root)
            except Exception as error:
                note('__init__', str(root), raised=error)
                raise
            note('__init__', str(root))

    def wrap(name):
        method = getattr(base, name)
        if inspect.iscoroutinefunction(method):
            async def traced(self, *args, **kwargs):
                if getattr(self, '_trace_depth', 0):   # a call the workspace makes on itself
                    return await method(self, *args, **kwargs)
                key = args[0] if args else None
                self._trace_depth = 1
                try:
                    result = await method(self, *args, **kwargs)
                except Exception as error:
                    note(name, key, raised=error)
                    raise
                finally:
                    self._trace_depth = 0
                note(name, key, result)
                return result
        else:
            def traced(self, *args, **kwargs):
                if getattr(self, '_trace_depth', 0):
                    return method(self, *args, **kwargs)
                key = args[0] if args else None
                self._trace_depth = 1
                try:
                    result = method(self, *args, **kwargs)
                except Exception as error:
                    note(name, key, raised=error)
                    raise
                finally:
                    self._trace_depth = 0
                note(name, key, result)
                return result
        return traced

    for name in TRACED:
        setattr(TracedWorkspace, name, wrap(name))
    TracedWorkspace.__name__ = TracedWorkspace.__qualname__ = 'Workspace'
    developer_workspace.Workspace = TracedWorkspace


# -- one side -----------------------------------------------------------------------------------

def side(args):
    import fake_ollama
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    task_dir = ROOT / 'bench' / 'tasks' / args.task
    server = fake_ollama.serve(task_dir, work / f'{args.side}-ollama.jsonl', args.model, args.port)
    port = server.server_address[1]
    os.environ['OLLAMA_URL'] = f'http://127.0.0.1:{port}'
    guard_real_engine()
    import resident_model
    support = work / 'support'
    support.mkdir(exist_ok=True)
    resident_model.support_dir = lambda: support
    import run_rust
    bench = run_rust.load_bench()
    assert bench.ollama_url() == f'http://127.0.0.1:{port}'
    trace = work / f'{args.side}-workspace.jsonl'
    if args.side == 'python':
        import developer_tools
        force_port(developer_tools, 'chat_turn', port, 4)
        force_port(developer_tools, 'thinking_supported', port, 1)
        trace_python_workspace(trace)
        job_runner = bench.run_job
    else:
        job_runner = run_rust.make_job_runner(bench, Path(args.binary), {'trace': str(trace)})
    task = next(t for t in bench.load_tasks(args.task))
    line = bench.run_task(task, model=args.model, loop='tool', git='compare', digest='fake', offline=True,
                          out_root=work / 'run', results=work / f'{args.side}-results.jsonl', job_runner=job_runner,
                          engine_offset=lambda: None, engine_errors=lambda offset: [], today=TODAY)
    server.shutdown()
    print(json.dumps({'side': args.side, 'outcome': line['outcome'], 'notes': line['notes'][:300]}))


# -- comparison ---------------------------------------------------------------------------------

def mask(value):
    """Timing fields out, durations inside printed tool output masked."""
    if isinstance(value, list):
        return [mask(v) for v in value]
    if isinstance(value, dict):
        return {k: ('<timing>' if k in TIMING else mask(v)) for k, v in value.items()}
    if isinstance(value, str):
        data = value.encode('utf-8', 'surrogateescape')
        for pattern in DURATIONS:
            data = pattern.sub(b'<duration>', data)
        return data.decode('utf-8', 'surrogateescape')
    return value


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
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_difference(x, y, f'{path}[{i}]')
            if d:
                return d
        return (path + ' len', len(a), len(b)) if len(a) != len(b) else None
    if a == b:
        return None
    if isinstance(a, str):
        i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return f'{path} @{i}', a[max(0, i - 120):i + 200], b[max(0, i - 120):i + 200]
    return path, a, b


def lines(path):
    return [json.loads(line) for line in open(path, encoding='utf-8')] if path.is_file() else []


def zip_view(entry):
    """export_zip bytes: member names and contents (archive timestamps differ between runs)."""
    result = entry.get('result')
    if isinstance(result, dict) and set(result) == {'bytes'}:
        archive = zipfile.ZipFile(io.BytesIO(bytes.fromhex(result['bytes'])))
        entry = {**entry, 'result': {name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist()}}
    return entry


def rust_trace_view(entry):
    """The Rust trace's pyobj tags in the Python trace's form."""
    import run_rust
    return {**entry, **{k: plain(run_rust.decode(entry[k])) for k in ('key', 'result') if k in entry}}


def project_files(root):
    out = {}
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root)
        if path.is_file() and not path.is_symlink() and relative.parts[0] not in ('.earendel-tmp', 'build', 'target'):
            out[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def compare_task(task, work):
    report = {}
    sides = {s: work / s for s in ('python', 'rust')}
    chats = {}
    for name in sides:
        rows = [r for r in lines(work / f'{name}-ollama.jsonl') if r['path'] == '/api/chat']
        chats[name] = [mask({'head': r['head'], 'body': r['body']}) for r in rows]
    report['chat requests'] = (len(chats['python']), first_difference(chats['python'], chats['rust']))
    traces = {'python': [zip_view(e) for e in lines(work / 'python-workspace.jsonl')],
              'rust': [zip_view(rust_trace_view(e)) for e in lines(work / 'rust-workspace.jsonl')]}
    report['workspace calls'] = (len(traces['python']), first_difference(mask(traces['python']), mask(traces['rust'])))
    evidence = {}
    for name, base in sides.items():
        found = sorted(base.glob(f'{TODAY}/*'))
        evidence[name] = found[0] if found else None
    for name in ('job.json', 'history.json', 'transcript.json'):
        a, b = (json.loads((evidence[s] / name).read_text()) if evidence[s] and (evidence[s] / name).is_file()
                else None for s in ('python', 'rust'))
        report[name] = (a is not None, first_difference(mask(a), mask(b)))
    runs = {s: json.loads((evidence[s] / 'run.json').read_text()) for s in sides}
    verdicts = {s: (runs[s]['outcome'], (runs[s]['verifier'] or {}).get('verdict'), (runs[s]['verifier'] or {}).get('summary'),
                    runs[s]['job'], runs[s]['notes'], runs[s]['rounds'], runs[s]['review_model'])
                for s in sides}
    report['verdict'] = (verdicts['python'][:2], first_difference(list(verdicts['python']), list(verdicts['rust'])))
    report['project files'] = (len(project_files(evidence['python'] / 'project')),
                               first_difference(project_files(evidence['python'] / 'project'),
                                                project_files(evidence['rust'] / 'project')))
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tasks', default=DEFAULT_TASKS)
    parser.add_argument('--model', default='qwen3.8:27b')
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--binary', default=str(ROOT / 'host' / 'target' / 'release' / 'earendel-job-runner'))
    parser.add_argument('--side', choices=['python', 'rust'])
    parser.add_argument('--task')
    parser.add_argument('--work')
    parser.add_argument('--port', type=int, default=0, help='the fake\'s port (one per task, the same for both sides)')
    parser.add_argument('--compare-only', action='store_true')
    args = parser.parse_args()
    if args.side:
        return side(args)
    scratch = Path(args.scratch)
    total = 0
    for task in args.tasks.split(','):
        work = scratch / task
        if not args.compare_only:
            if work.exists():
                shutil.rmtree(work)   # this script's own scratch output only
            with socket.socket() as probe:   # a free port, the same Host header on both sides
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            for name in ('python', 'rust'):
                done = subprocess.run([sys.executable, '-B', __file__, '--side', name, '--task', task, '--work', str(work),
                                       '--port', str(port),
                                       '--model', args.model, '--binary', args.binary, '--scratch', args.scratch])
                if done.returncode != 0:
                    raise SystemExit(f'{task}: {name} side failed')
                (work / 'run').rename(work / name)
        report = compare_task(task, work)
        differences = sum(1 for _, d in report.values() if d)
        total += differences
        print(f'{task}: {differences} differences')
        for key, (size, d) in report.items():
            print(f'  {key}: {size}' + (f'\n    DIFF {d[0]}\n      python: {str(d[1])[:500]}\n      rust:   {str(d[2])[:500]}'
                                        if d else ' identical'))
    print(f'total: {total} differences')
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
