"""Review benchmark parity without the GPU: run_rust_review.py on the Python and on the Rust
reviewer, every benchmark item, against one scripted fake Ollama (fake_review_ollama.py), compared.

    HOME=<scratch>/home EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \\
      <earendel>/output/dist-0.2.23/Earendel.app/Contents/Resources/python/bin/python3 -B \\
      tests/rust_port/review_bench/compare_review.py --scratch <dir> [--repeats 3] [--reviewers v2,v2-nothink]

For each reviewer, each host runs `--repeats` repeats of all 22 items in its own process (the
harness exactly as the GPU run uses it, only the endpoint differs), the fake's answer counts
reset before each host, so both hosts see the same answer for the same request. Compared:

- every request the fake received, in order: method, path, raw head and raw body, byte for byte;
- every item row review_evaluation wrote (verdict, summary, reasons, dropped, requirements,
  defects, searches, judge, metrics), with timing fields removed (TIMING of bench/compare.py);
- every summary.json (without seconds_total) and verdicts.json (without seconds).

Exit 1 on any difference. The fake never listens on 11434 and both harness processes refuse it.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'bench'))
import fake_review_ollama  # noqa: E402
from compare import TIMING  # noqa: E402

MODEL = 'qwen3.6:35b-coding'


def strip(value):
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k not in TIMING and k != 'seconds_total'}
    if isinstance(value, list):
        return [strip(v) for v in value]
    return value


def run_host(server, host, reviewer, repeats, out, log, allow_dirty):
    server.script.reset()
    server.log_path = str(log)
    log.write_text('')
    for repeat in range(1, repeats + 1):
        # No `--marker`: a fake run must not look like an inference run to other sessions (their
        # bench/run.py would refuse to start a task).
        command = [sys.executable, '-B', str(HERE / 'run_rust_review.py'), '--host', host, '--model', MODEL, '--reviewer', reviewer, '--output', str(out),
                   '--repeat', str(repeat), '--ollama-url', f'http://127.0.0.1:{server.server_address[1]}']
        if allow_dirty:
            command.append('--allow-dirty')
        # A repeat takes seconds on the fake; past the watchdog the harness dumps its stacks and exits.
        env = {**os.environ, 'REVIEW_BENCH_WATCHDOG_S': '900'}
        env.pop('EARENDEL_BRIDGE_ALLOW_OLLAMA', None)
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, env=env)
        (out.parent / f'{host}-r{repeat}.log').write_text(done.stdout + done.stderr)
        if done.returncode != 0:
            raise SystemExit(f'{host} {reviewer} repeat {repeat} failed (exit {done.returncode}):\n{done.stderr[-3000:]}')


def compare(python_out, rust_out, python_log, rust_log, repeats):
    differences = []
    python_requests = [json.loads(line) for line in python_log.read_text().splitlines()]
    rust_requests = [json.loads(line) for line in rust_log.read_text().splitlines()]
    if len(python_requests) != len(rust_requests):
        differences.append(('request count', len(python_requests), len(rust_requests)))
    for n, (p, r) in enumerate(zip(python_requests, rust_requests)):
        if p != r:
            differences.append(('request', n, {k: p[k][:300] for k in p if p[k] != r.get(k)},
                                {k: r[k][:300] for k in r if r[k] != p.get(k)}))
    for repeat in range(1, repeats + 1):
        p_dir, r_dir = python_out / f'python-r{repeat}', rust_out / f'rust-r{repeat}'
        names = sorted(path.name for path in p_dir.glob('*.json'))
        if names != sorted(path.name for path in r_dir.glob('*.json')):
            differences.append(('files', repeat, names))
        for name in names:
            p, r = strip(json.loads((p_dir / name).read_text())), strip(json.loads((r_dir / name).read_text()))
            if p != r:
                keys = sorted(k for k in set(p) | set(r) if p.get(k) != r.get(k))
                differences.append(('row', repeat, name, keys, repr({k: p.get(k) for k in keys})[:600],
                                    repr({k: r.get(k) for k in keys})[:600]))
    p, r = json.loads((python_out / 'verdicts.json').read_text()), json.loads((rust_out / 'verdicts.json').read_text())
    renamed = {item: {**row, 'runs': {k.replace('rust-', 'python-'): v for k, v in row['runs'].items()}}
               for item, row in strip(r).items()}
    if strip(p) != renamed:
        differences.append(('verdicts.json',))
    return differences, python_requests


def coverage(out, requests, repeats):
    """What the fake drove the reviewer through (Python side; the Rust side is identical when 0 differences)."""
    got, steps, errors, fallbacks, retries, judged = {}, {}, {}, 0, 0, 0
    for repeat in range(1, repeats + 1):
        for path in (out / f'python-r{repeat}').glob('*.json'):
            if path.name == 'summary.json':
                continue
            row = json.loads(path.read_text())
            got[row['got']] = got.get(row['got'], 0) + 1
            if row['got'] == 'error':
                errors[row['error']] = errors.get(row['error'], 0) + 1
                continue
            metrics = row.get('metrics') or {}
            fallbacks += sum(1 for m in metrics.values() if isinstance(m, dict) and 'thinking_fallback' in m)
            retries += 'trace_retry' in metrics
            judged += bool(row.get('judge'))
    for request in requests:
        keys = tuple(sorted(json.loads(request['body']).get('format', {}).get('properties', {})))
        steps[keys[0] if keys else '-'] = steps.get(keys[0] if keys else '-', 0) + 1
    return {'verdicts': got, 'errors': errors, 'requests_by_schema_key': steps, 'thinking_fallbacks': fallbacks,
            'trace_retries': retries, 'judged_reviews': judged}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', type=Path, required=True)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--reviewers', default='v2,v2-nothink')
    parser.add_argument('--allow-dirty', action='store_true')
    args = parser.parse_args()
    if not os.environ.get('EARENDEL_CORE_BRIDGE'):
        raise SystemExit('set EARENDEL_CORE_BRIDGE to a built earendel-core-bridge (cargo build --release -p earendel-core-bridge)')
    print(f'python {sys.version.split()[0]} ({sys.executable})', flush=True)
    server = fake_review_ollama.serve(args.scratch / 'unused.jsonl')
    total = []
    for reviewer in args.reviewers.split(','):
        base = args.scratch / reviewer
        base.mkdir(parents=True, exist_ok=True)
        outs = {}
        for host in ('python', 'rust'):
            outs[host] = base / host / 'out'
            outs[host].mkdir(parents=True, exist_ok=True)
            run_host(server, host, reviewer, args.repeats, outs[host], base / host / 'requests.jsonl', args.allow_dirty)
        differences, requests = compare(outs['python'], outs['rust'], base / 'python' / 'requests.jsonl',
                                        base / 'rust' / 'requests.jsonl', args.repeats)
        items = len(json.loads((outs['python'] / 'verdicts.json').read_text()))
        print(json.dumps({'reviewer': reviewer, 'items': items, 'repeats': args.repeats, 'reviews_per_host': items * args.repeats,
                          'requests_per_host': len(requests), **coverage(outs['python'], requests, args.repeats),
                          'differences': len(differences)}), flush=True)
        for item in differences[:20]:
            print('DIFF', repr(item)[:2000], flush=True)
        total += differences
    server.shutdown()
    print(f'{len(total)} differences', flush=True)
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
