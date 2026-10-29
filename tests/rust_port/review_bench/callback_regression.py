"""Regression: Rust chat_turn callbacks fired mid-stream through specs/ollama_tools.py, on the review path.

    HOME=<scratch>/home EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \\
      <earendel>/output/dist-0.2.23/Earendel.app/Contents/Resources/python/bin/python3 -B \\
      tests/rust_port/review_bench/callback_regression.py --scratch <dir> [--items 3] [--delay 0.3]

2026-10-25: the fake proof hung 4.5 h. ollama.rs's bridge entry runs in a big-stack thread; the
bridge request id did not reach it, so a callback from Rust chat_turn (the shim's `_cancelled`
probe, polled while an answer is pending) went out without an id and Python dropped it (fixed in
510aac53). Here the fake waits `--delay` seconds before every streamed frame, so Rust is
mid-stream when it polls the cancel probe and calls the progress observer
(`developer_tools._STREAM_PROGRESS`, set as a job sets it). For each item, `run_review_v2` runs
with Python's reviewer, then (shim installed) with Rust's, both with the cancel probe and the
observer active. Fails on a hang (each review under a time limit, stacks dumped), a different
result, different requests, or different observer calls; and when the Rust side made no
mid-stream callback at all (the test would prove nothing).
"""
import argparse
import asyncio
import faulthandler
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / 'bench'))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import fake_review_ollama  # noqa: E402
from compare import TIMING  # noqa: E402

MODEL = 'qwen3.6:35b-coding'
LIMIT_S = 300


def strip(value):
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k not in TIMING}
    if isinstance(value, list):
        return [strip(v) for v in value]
    return value


async def review(evaluation, v2, tools, item, port, chat, calls):
    contract, source, support, checks = evaluation.load_item(item)
    token = tools._STREAM_PROGRESS.set(lambda progress: calls.append(dict(progress)))
    try:
        generate = v2.ollama_generate(MODEL, port=port, chat=chat)
        try:
            return await asyncio.wait_for(
                v2.run_review_v2(generate, contract['request'], contract['runtime'], contract['role'], source, support,
                                 checks, thinking=True), LIMIT_S)
        except (ValueError, TimeoutError) as error:
            if isinstance(error, TimeoutError) and not str(error):
                # The stuck bridge worker would keep asyncio.run from returning: exit hard.
                print(f'FAIL: {item["project"]}: no answer in {LIMIT_S} s (hang)', flush=True)
                faulthandler.dump_traceback(all_threads=True)
                os._exit(1)
            return {'raised': [type(error).__name__, str(error)]}
    finally:
        tools._STREAM_PROGRESS.reset(token)


def run(items, server, log):
    import developer_review_v2 as v2
    import developer_tools as tools
    import review_evaluation as evaluation
    server.script.reset()
    server.log_path = str(log)
    log.write_text('')
    rows = []
    for item in items:
        calls = []
        result = asyncio.run(review(evaluation, v2, tools, item, server.server_address[1], tools.chat_turn, calls))
        rows.append({'result': strip(result), 'observer': calls})
    return rows, [json.loads(line) for line in log.read_text().splitlines()]


def main():
    global LIMIT_S
    parser = argparse.ArgumentParser()
    parser.add_argument('--items', type=int, default=3)
    parser.add_argument('--delay', type=float, default=0.3)
    parser.add_argument('--scratch', type=Path, required=True)
    parser.add_argument('--limit', type=float, default=LIMIT_S, help='seconds per review before it counts as a hang')
    args = parser.parse_args()
    LIMIT_S = args.limit
    args.scratch.mkdir(parents=True, exist_ok=True)
    print(f'python {sys.version.split()[0]} ({sys.executable})', flush=True)
    labels = json.loads((ROOT / 'tests/review-benchmark/labels.json').read_text())['items'][:args.items]
    server = fake_review_ollama.serve(args.scratch / 'unused.jsonl')
    server.frame_delay = args.delay
    python_rows, python_requests = run(labels, server, args.scratch / 'python.jsonl')

    import bridge
    import shim
    shim.rebind(shim.install(['developer_review_v2', 'ollama_tools']))
    probes = []
    original = bridge.cancel_event

    def cancel_event():
        event = original()
        if event is not None:
            def probe():
                probes.append(1)
                return event.is_set()
            return type('Probe', (), {'is_set': staticmethod(probe)})()
        return event

    bridge.cancel_event = cancel_event
    rust_rows, rust_requests = run(labels, server, args.scratch / 'rust.jsonl')
    server.shutdown()

    differences = []
    if python_requests != rust_requests:
        differences.append(('requests', len(python_requests), len(rust_requests)))
    for item, p, r in zip(labels, python_rows, rust_rows):
        if p != r:
            differences.append((item['project'], repr(p)[:400], repr(r)[:400]))
    calls = {name: n for name, n in shim.CALLS.items() if n}
    observed = sum(len(row['observer']) for row in rust_rows)
    print(json.dumps({'items': len(labels), 'requests': len(rust_requests), 'frame_delay_s': args.delay,
                      'rust_calls': calls, 'cancel_probe_polls': len(probes), 'observer_calls': observed,
                      'differences': len(differences)}), flush=True)
    for difference in differences[:10]:
        print('DIFF', repr(difference)[:1200])
    if not probes or not observed or not calls.get('ollama.chat_turn'):
        print('FAIL: the Rust chat_turn made no mid-stream callback; nothing was tested')
        return 1
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
