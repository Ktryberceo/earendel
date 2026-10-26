"""Profile bench runs from their evidence, to find failure clusters per model.

    python3 bench/tools/run_profile.py <evidence-dir> [<evidence-dir> ...] [--json]

For each run folder (output/bench/<date>/<task>-<model>-tool[-N]/): outcome, job reason,
minutes, actor turns, tool calls by name, every host refusal (`ok: false` tool results) by
reason, finish attempts and what refused them, build/test checks that failed, and the
verifier's summary. Then totals over all runs given, so clusters show up by count.
Reads only; it never runs anything.
"""
import argparse
import collections
import json
from pathlib import Path


def load(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def profile(run_dir):
    run = load(run_dir / 'run.json', {})
    messages = load(run_dir / 'transcript.json', []) or []
    calls, refusals, finish_refusals, failed_checks = collections.Counter(), collections.Counter(), [], collections.Counter()
    pending = []
    turns = 0
    for message in messages:
        if message.get('role') == 'assistant':
            turns += 1
            pending = [c.get('function', {}) for c in message.get('tool_calls') or []]
            for call in pending:
                calls[call.get('name')] += 1
            if not pending:
                refusals['(no tool call)'] += 1
            continue
        if message.get('role') != 'tool':
            continue
        name = message.get('tool_name') or (pending.pop(0).get('name') if pending else '?')
        if pending and pending[0].get('name') == name:
            pending.pop(0)
        body = load_text(message.get('content'))
        if not isinstance(body, dict):
            continue
        if body.get('ok') is False:
            reason = (body.get('reason') or body.get('error')
                      or (f'stage {body["stage"]}' if body.get('stage') else None)
                      or (f'{body["profile"]} failed' if body.get('profile') else None)
                      or ('timed out' if body.get('timed_out') else None)
                      or (f'exit {body["exit_code"]}' if body.get('exit_code') is not None else 'unspecified'))
            refusals[f'{name}:{reason}'] += 1
            if name == 'finish':
                finish_refusals.append(str(reason))
            if name == 'run_check' and body.get('profile'):
                failed_checks[body['profile']] += 1
    verifier = run.get('verifier') or {}
    return {
        'run': run_dir.name, 'task': run.get('task'), 'model': run.get('model'), 'git': run.get('git'),
        'outcome': run.get('outcome'), 'job_ok': (run.get('job') or {}).get('ok'),
        'job_reason': (run.get('job') or {}).get('reason'), 'minutes': run.get('minutes'),
        'review_false_accept': run.get('review_false_accept', False), 'turns': turns,
        'calls': dict(calls.most_common()), 'refusals': dict(refusals.most_common()),
        'finish_attempts': calls.get('finish', 0), 'finish_refusals': finish_refusals,
        'failed_checks': dict(failed_checks), 'verifier': verifier.get('verdict'),
        'verifier_summary': (verifier.get('summary') or '')[:240],
    }


def load_text(text):
    try:
        return json.loads(text) if isinstance(text, str) else text
    except ValueError:
        return None


def runs(paths):
    for path in paths:
        if (path / 'run.json').is_file():
            yield path
        else:
            yield from sorted(p.parent for p in path.glob('**/run.json'))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('paths', nargs='+', type=Path)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    rows = [profile(path) for path in runs(args.paths)]
    if args.json:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
        return
    totals = collections.Counter()
    endings = collections.Counter()
    for row in rows:
        endings[(row['outcome'], row['job_reason'] or ('accepted' if row['job_ok'] else '?'),
                 f'verifier {row["verifier"]}')] += 1
        totals.update(row['refusals'])
        print(f'{row["task"]:<28} {row["outcome"]:<5} job={row["job_reason"] or ("ok" if row["job_ok"] else "?"):<18} '
              f'{row["minutes"] or 0:5.1f} min {row["turns"]:3d} turns  finish {row["finish_attempts"]}'
              f' refused {len(row["finish_refusals"])}  verifier {row["verifier"]}: {row["verifier_summary"][:90]}')
        top = ', '.join(f'{k} {v}' for k, v in list(row['refusals'].items())[:5])
        if top:
            print(f'{"":<28} refusals: {top}')
    print('\nEndings:')
    for key, count in endings.most_common():
        print(f'  {count:3d}  {" / ".join(key)}')
    print('Host refusals over all runs:')
    for key, count in totals.most_common(20):
        print(f'  {count:4d}  {key}')


if __name__ == '__main__':
    main()
