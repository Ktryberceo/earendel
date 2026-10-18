"""Measure request routing on the frozen evaluation set.

    python3 bench/routing/evaluate.py [--model qwen3.5:9b] [--repeat 1] [--set requests.json]

Each request goes through request_router.classify exactly as the app sends it (same
prompt, schema, timeout). A request is routed correctly when the route matches and, for
development, the runtime matches too: a wrong runtime starts the wrong job. Graphical
and Desktop flags are scored separately where the expectation is stated. The keyword
fallback is scored on the same set for comparison. Run only when no other model job is
active (AGENTS.md §1).
"""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import request_router  # noqa: E402


def correct(expected, got):
    if got is None or got['route'] != expected['route']:
        return False
    return expected['route'] != 'develop' or got.get('runtime') == expected['runtime']


def flags(expected, got):
    scored = {}
    if got and got['route'] == 'develop' == expected['route']:
        for key in ('graphical', 'desktop'):
            if expected.get(key) is not None:
                scored[key] = got.get(key) == expected[key]
    return scored


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default=request_router.ROUTER_MODEL)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--set', default=str(Path(__file__).with_name('requests.json')))
    parser.add_argument('--output', default=str(Path(__file__).with_name('results')))
    args = parser.parse_args()
    data_bytes = Path(args.set).read_bytes()
    data = json.loads(data_bytes)
    git = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    rows = []
    # Warm the model once so the first request does not carry the load time; the load
    # time itself is measured and reported.
    started = time.monotonic()
    try:
        request_router.classify('Ciao', model=args.model, timeout=120)
        warmup_s = round(time.monotonic() - started, 2)
    except request_router.RouterUnavailable as error:
        warmup_s = None
        print('warmup failed:', error)
    for repeat in range(args.repeat):
        for item in data['requests']:
            started = time.monotonic()
            try:
                got, error = request_router.classify(item['text'], model=args.model, timeout=120), ''
            except request_router.RouterUnavailable as failure:
                got, error = None, str(failure)
            seconds = round(time.monotonic() - started, 2)
            keyword = request_router.fallback({'user_message': item['text']})
            row = {'id': item['id'], 'category': item['category'], 'repeat': repeat, 'expected': item['expected'],
                   'got': got, 'error': error, 'seconds': seconds, 'correct': correct(item['expected'], got),
                   'flags': flags(item['expected'], got), 'keyword': keyword,
                   'keyword_correct': correct(item['expected'], keyword)}
            rows.append(row)
            print(f"{item['id']} {'ok ' if row['correct'] else 'BAD'} {seconds:5.2f}s got={got and got['route']}/"
                  f"{got and got.get('runtime')} keyword={'ok' if row['keyword_correct'] else 'bad'}", flush=True)
    n = len(rows)
    by_category = {}
    for row in rows:
        c = by_category.setdefault(row['category'], [0, 0, 0])
        c[0] += 1
        c[1] += row['correct']
        c[2] += row['keyword_correct']
    flag_rows = [v for row in rows for v in row['flags'].values()]
    times = sorted(row['seconds'] for row in rows)
    summary = {
        'date': datetime.date.today().isoformat(), 'git': git, 'model': args.model,
        'set': Path(args.set).name, 'set_sha256': hashlib.sha256(data_bytes).hexdigest(),
        'prompt_sha256': hashlib.sha256(request_router.SYSTEM.encode()).hexdigest(),
        'requests': len(data['requests']), 'repeats': args.repeat,
        'accuracy': round(sum(r['correct'] for r in rows) / n, 4),
        'keyword_accuracy': round(sum(r['keyword_correct'] for r in rows) / n, 4),
        'flag_accuracy': round(sum(flag_rows) / len(flag_rows), 4) if flag_rows else None,
        'by_category': {k: {'n': v[0], 'model': v[1], 'keyword': v[2]} for k, v in sorted(by_category.items())},
        'seconds_median': times[n // 2], 'seconds_max': times[-1], 'warmup_seconds': warmup_s,
        'failures': [{'id': r['id'], 'expected': r['expected'], 'got': r['got'], 'error': r['error']}
                     for r in rows if not r['correct']],
    }
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    name = f"{summary['date']}-{args.model.replace(':', '_')}-{git}.json"
    (out / name).write_text(json.dumps({'summary': summary, 'rows': rows}, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps({k: v for k, v in summary.items() if k != 'failures'}, indent=1))
    for failure in summary['failures']:
        print('FAIL', json.dumps(failure, ensure_ascii=False))
    print('written', out / name)


if __name__ == '__main__':
    main()
