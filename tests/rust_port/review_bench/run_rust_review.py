"""Review benchmark on the Rust reviewer: tests/review_evaluation.py with review v2 in Rust.

    python3 tests/rust_port/review_bench/run_rust_review.py --marker review_evaluation.py \\
        --host rust --model qwen3.6:35b-coding --reviewer v2 --output <dir> [--repeat K] [--only <project>...]

tests/review_evaluation.py's `main` runs unchanged: the same labelled items (tests/review-benchmark/
labels.json), the same `load_item` (request, frozen source, host support, executed checks), the
same `review_one` and the same scoring and summary. Only the reviewer it imported changes:

- `--host rust`: `run_review_v2` and `ollama_generate` (developer_review_v2) and the transport
  under them (`developer_tools.chat_turn`) are the Rust functions, through the shim
  (tests/rust_port/specs/developer_review_v2.py, specs/ollama_tools.py): Rust runs the review
  steps, the bounded generation with its thinking fallback, and the streamed /api/chat turn;
- `--host python`: the committed Python functions, untouched (the yardstick for the repeat variance).

Both hosts get the endpoint from `--ollama-url` (else OLLAMA_URL, else http://127.0.0.1:11434):
`ollama_generate(model)` becomes `ollama_generate(model, port=<port>)`, and on the Rust host also
`chat=<Rust chat_turn>` (Python's default argument captured the Python transport). Nothing else
differs; with the default endpoint the Python side is review_evaluation.py exactly.

Repeat K writes `<output>/<host>-r<K>/<item>.json` and `summary.json` (review_evaluation's layout;
existing item files are kept, so an interrupted repeat resumes), then `<output>/verdicts.json`
(per item: expected, the verdict and seconds of every host and repeat, the frozen input's
fingerprint) and, for runs on the real engine, one line per finished repeat in
docs/rust-migration/bench/review-results.jsonl.

Refusals, as bench/run.py's: another inference run active (real engine only), uncommitted code
in scripts/, tests/review_evaluation.py, tests/review-benchmark/, tests/rust_port/ or host/
(`--allow-dirty` records `<sha>-dirty`). `--marker review_evaluation.py` only puts that text in
this process's command line, so other sessions' runs (bench/run.py ACTIVE_PATTERN, parity.sh)
see this as an inference run and wait; it is refused on a fake endpoint, where it would only make
them refuse or wait for nothing.
"""
import argparse
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PORT_DIR = HERE.parent
sys.path.insert(0, str(PORT_DIR))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
RESULTS = ROOT / 'docs' / 'rust-migration' / 'bench' / 'review-results.jsonl'
HOST = ROOT / 'host'
REAL_PORT = 11434
COMMITTED = ('scripts', 'tests/review_evaluation.py', 'tests/review-benchmark', 'tests/developer_evaluation.py',
             'tests/rust_port', 'host')


def endpoint_port(url):
    rest = url.rstrip('/').removeprefix('http://')
    host, _, port = rest.rpartition(':')
    if host not in ('127.0.0.1', 'localhost') or not port.isdigit():
        raise SystemExit(f'--ollama-url must be http://127.0.0.1:<port>, got {url}')
    return int(port)


def guard_real_engine(host):
    """A run on a fake endpoint must never reach 127.0.0.1:11434 from this process.

    On the Rust host only `socket.create_connection` is guarded: replacing `asyncio.open_connection`
    makes specs/ollama_tools.py route every Rust chat_turn through its test relay (it takes the
    replacement for a test's in-memory transport), which put Python asyncio between Rust and the
    server and deadlocked intermittently (2026-10-25, 4.5 h hang). The Rust transport is guarded by
    the bridge itself: it sends 11434 to port 1 unless EARENDEL_BRIDGE_ALLOW_OLLAMA=1."""
    original_open, original_create = asyncio.open_connection, socket.create_connection

    async def open_connection(host=None, port=None, *args, **kwargs):
        if port == REAL_PORT:
            raise ConnectionRefusedError('run_rust_review.py: the real Ollama port is off limits on a fake run')
        return await original_open(host, port, *args, **kwargs)

    def create_connection(address, *args, **kwargs):
        if address[1] == REAL_PORT:
            raise ConnectionRefusedError('run_rust_review.py: the real Ollama port is off limits on a fake run')
        return original_create(address, *args, **kwargs)

    socket.create_connection = create_connection
    if host == 'python':
        asyncio.open_connection = open_connection
    elif os.environ.get('EARENDEL_BRIDGE_ALLOW_OLLAMA') == '1':
        raise SystemExit('EARENDEL_BRIDGE_ALLOW_OLLAMA=1 on a fake run would let the Rust transport reach 11434')


def watchdog():
    """REVIEW_BENCH_WATCHDOG_S (set by compare_review.py): past it, dump every thread's stack and exit,
    so a hang reports where it is instead of waiting for hours."""
    seconds = float(os.environ.get('REVIEW_BENCH_WATCHDOG_S') or 0)
    if seconds > 0:
        import faulthandler
        faulthandler.dump_traceback_later(seconds, exit=True)


def git_state(root=ROOT):
    sha = subprocess.run(['git', 'rev-parse', '--short=8', 'HEAD'], cwd=root, capture_output=True, text=True).stdout.strip()
    status = subprocess.run(['git', 'status', '--porcelain', '--', *COMMITTED], cwd=root,
                            capture_output=True, text=True).stdout
    return sha, [line for line in status.splitlines() if line.strip()]


def other_runs():
    """bench/run.py's own check (its ACTIVE_PATTERN, loaded unchanged), plus the main session's Heavy
    bridge (`bench/tools/earendel_bridge.py serve`), which is an inference run bench/run.py does not list."""
    spec = importlib.util.spec_from_file_location('bench_run', ROOT / 'bench' / 'run.py')
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    ps = subprocess.run(['ps', '-axo', 'pid=,command='], capture_output=True, text=True).stdout
    found = bench.other_runs(ps)
    own = {os.getpid(), os.getppid()}
    for line in ps.splitlines():
        pid, _, command = line.strip().partition(' ')
        if pid.isdigit() and int(pid) not in own and 'earendel_bridge.py' in command and 'grep' not in command:
            found.append(line.strip())
    return found


def build_bridge():
    done = subprocess.run(['cargo', 'build', '--release', '-p', 'earendel-core-bridge'], cwd=HOST)
    if done.returncode != 0:
        raise SystemExit('cargo build of earendel-core-bridge failed')


def install(evaluation, host, port):
    """Point review_evaluation's reviewer at `host` and its generation at `port`."""
    import developer_review_v2 as v2
    import developer_tools
    python_generate = v2.ollama_generate
    if host == 'rust':
        import bridge
        import shim
        shim.rebind(shim.install(['developer_review_v2', 'ollama_tools']))
        # No cancellation probe for Rust chat_turn: ollama.rs's bridge entry runs in
        # `pyobj::with_big_stack`'s own thread, where the bridge binary's request id (CURRENT) is
        # unset, so a `_cancelled` callback goes out without an id and Python's reader drops it:
        # the call then waits forever (2026-10-25: hung whenever the probe was polled while the
        # answer was pending). The benchmark never cancels a review; Rust's own timeouts still apply.
        bridge.cancel_event = lambda: None
        rust_generate, rust_chat = v2.ollama_generate, developer_tools.chat_turn
        assert evaluation.run_review_v2 is v2.run_review_v2 and hasattr(rust_chat, '__wrapped_python__')
        evaluation.ollama_generate = lambda model: rust_generate(model, port=port, chat=rust_chat)
    elif port != REAL_PORT:
        evaluation.ollama_generate = lambda model: python_generate(model, port=port)
    else:
        evaluation.ollama_generate = python_generate


def item_name(item):
    return item['project'].split('/')[-2]


def input_fingerprints(evaluation, labels):
    """The frozen input of every item (request, runtime, role, source, host support) as the
    reviewer's own fingerprint, plus the executed checks' hash: both hosts must review the same.
    Computed by the Python functions, before `install`."""
    import developer_review_v2 as v2
    import hashlib
    out = {}
    for item in labels:
        contract, source, support, checks = evaluation.load_item(item)
        out[item_name(item)] = {
            'source': v2.fingerprint(contract['request'], contract['runtime'], contract['role'], source, support),
            'checks': hashlib.sha256(json.dumps(checks, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}
    return out


def collect(output, labels, fingerprints):
    """verdicts.json: per item, every host/repeat verdict found under <output>."""
    verdicts = {item_name(item): {'expected': item['expected'], 'input': fingerprints.get(item_name(item)), 'runs': {}}
                for item in labels}
    for folder in sorted(p for p in output.iterdir() if p.is_dir() and '-r' in p.name):
        for item, row in verdicts.items():
            path = folder / f'{item}.json'
            if path.is_file():
                result = json.loads(path.read_text())
                row['runs'][folder.name] = {'got': result['got'], 'seconds': result['seconds']}
    return verdicts


def run_evaluation(evaluation, argv):
    """review_evaluation.main() as its own command line would run it."""
    saved, sys.argv = sys.argv, argv
    try:
        asyncio.run(evaluation.main())
    finally:
        sys.argv = saved


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', required=True, choices=('rust', 'python'))
    parser.add_argument('--model', required=True)
    parser.add_argument('--reviewer', default='v2', choices=('v2', 'v2-nothink'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--only', nargs='*', help='Project paths (labels.json "project") to include.')
    parser.add_argument('--ollama-url', default=os.environ.get('OLLAMA_URL', f'http://127.0.0.1:{REAL_PORT}'))
    parser.add_argument('--results', type=Path, help=f'results file (default on the real engine: {RESULTS})')
    parser.add_argument('--allow-dirty', action='store_true')
    parser.add_argument('--marker', default='')
    args = parser.parse_args(argv)
    port = endpoint_port(args.ollama_url)
    real = port == REAL_PORT
    if args.marker and not real:
        raise SystemExit('--marker is for runs on the real engine: on a fake endpoint it would make other '
                         "sessions' bench/run.py refuse to start")
    sha, dirty = git_state()
    if dirty and not args.allow_dirty:
        raise SystemExit('uncommitted changes (a benchmark must run committed code):\n  ' + '\n  '.join(dirty)
                         + '\ncommit them or pass --allow-dirty')
    git = sha + ('-dirty' if dirty else '')
    if real:
        if busy := other_runs():
            raise SystemExit('another inference run is active:\n  ' + '\n  '.join(busy))
        # The bridge sends its default port nowhere unless told this is a deliberate engine run.
        os.environ['EARENDEL_BRIDGE_ALLOW_OLLAMA'] = '1'
    else:
        guard_real_engine(args.host)
    watchdog()
    if args.host == 'rust' and not os.environ.get('EARENDEL_CORE_BRIDGE'):
        build_bridge()
    import review_evaluation as evaluation
    labels = json.loads((ROOT / 'tests/review-benchmark/labels.json').read_text())['items']
    fingerprints = input_fingerprints(evaluation, labels)
    install(evaluation, args.host, port)
    run_dir = args.output / f'{args.host}-r{args.repeat}'
    forwarded = ['review_evaluation.py', '--model', args.model, '--reviewer', args.reviewer, '--output', str(run_dir)]
    if args.only:
        forwarded += ['--only', *args.only]
    started = time.time()
    run_evaluation(evaluation, forwarded)
    if args.host == 'rust':
        import shim
        calls = {name: count for name, count in shim.CALLS.items() if count}
        print(json.dumps({'rust_calls': calls}), flush=True)
        if calls.get('developer_review_v2.run_review_v2') and not calls.get('ollama.chat_turn'):
            raise SystemExit('the Rust reviewer ran without the Rust transport')
    args.output.mkdir(parents=True, exist_ok=True)
    complete = all((run_dir / f'{item_name(item)}.json').is_file() for item in labels)
    if complete and args.only:
        # review_evaluation's summary of the whole repeat: every item file exists, so no review runs.
        run_evaluation(evaluation, forwarded[:forwarded.index('--only')])
    verdicts = collect(args.output, labels, fingerprints)
    (args.output / 'verdicts.json').write_text(json.dumps(verdicts, ensure_ascii=False, indent=1))
    summary = json.loads((run_dir / 'summary.json').read_text())
    results = args.results or (RESULTS if real else None)
    recorded = results is not None and results.is_file() and any(
        json.loads(line).get('evidence') == str(run_dir) for line in results.read_text().splitlines() if line.strip())
    if results is not None and complete and not recorded:
        line = {'date': time.strftime('%Y-%m-%d'), 'git': git, 'host': args.host, 'repeat': args.repeat,
                'endpoint': args.ollama_url, 'python': sys.version.split()[0], 'started': started,
                **{key: summary[key] for key in ('model', 'reviewer', 'items', 'correct', 'scored', 'false_reject',
                                                  'false_accept', 'errors', 'borderline', 'seconds_total')},
                'verdicts': {item: row['runs'].get(run_dir.name, {}).get('got') for item, row in verdicts.items()},
                'evidence': str(run_dir)}
        results.parent.mkdir(parents=True, exist_ok=True)
        with results.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
