#!/usr/bin/env python3
"""Arc Bench report: pass rate and frontier per domain x model x loop, false PASS count.

    python3 bench/report.py [--results bench/results.jsonl] [--all-runs]

Only lines written by bench/run.py (field `runner`) count: older lines were recorded by hand
before the runner existed and mostly lack a real-world verifier. By default each
(task, model, loop) counts once, with its latest non-error run; `--all-runs` counts every run.
Errors (harness, engine, verifier) are reported but never count as fail or pass.
An audit line (`"runner": "audit"`) with `"supersedes": <line number or list>` replaces lines whose
cause was misattributed (results stay append-only; the superseded line is kept, not counted).

Frontier: the highest difficulty level whose pass rate is >= 70 % (ROADMAP north-star).
False PASS: lines with outcome `false_pass` (a PASS later found broken), plus runs where the
job's own host checks and review accepted work that the hidden verifier rejected.
False accept: a delivery labelled "Progetto verificato" (`labelled_verified`, written by bench/run.py
from developer_checker.labelled_verified) that the hidden verifier rejected. false_accept_rate =
false accepts / runs labelled verified, per model and overall, over the same runs as the pass rate;
null when no run was labelled. Lines older than the field are unknown and never part of the rate.
Since 2026-11-25 (founder decision: the host does not judge, it shows facts) the app labels nothing
verified: `labelled_verified` is always false in new lines, so the false-accept rate describes only
the runs recorded before that date. The pass rate, from the hidden verifiers, is unchanged.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / 'bench' / 'results.jsonl'
TASKS = ROOT / 'bench' / 'tasks'
FRONTIER_RATE = 0.70
DOMAINS = ('software', 'ml', 'systems', 'hardware')


def read_lines(path):
    rows = []
    for number, text in enumerate(Path(path).read_text().splitlines(), 1):
        if text.strip():
            row = json.loads(text)
            row['_line'] = number
            rows.append(row)
    return rows


def read_tasks(tasks_dir=TASKS):
    return {json.loads(p.read_text())['id']: json.loads(p.read_text()) for p in sorted(Path(tasks_dir).glob('*/task.json'))}


def superseded(rows):
    """Line numbers replaced by audits; a later audit can replace an earlier one, whose own
    replacements then no longer apply (newest first)."""
    gone = set()
    for row in reversed(rows):
        if row['_line'] in gone or not row.get('runner'):
            continue
        targets = row.get('supersedes')
        gone.update(t for t in (targets if isinstance(targets, list) else [targets]) if isinstance(t, int))
    return gone


def scored(rows, all_runs=False):
    """Runner lines that count: latest non-error per (task, model, loop) unless all_runs."""
    gone = superseded(rows)
    runs = [row for row in rows if row.get('runner') and row['_line'] not in gone
            and row.get('outcome') in ('pass', 'fail', 'false_pass')]
    if all_runs:
        return runs
    latest = {}
    for row in runs:                       # file order is chronological (append-only)
        latest[(row['task'], row['model'], row['loop'])] = row
    return list(latest.values())


def frontier(by_level):
    """Highest level with pass rate >= 70 %; None when no level qualifies."""
    good = [level for level, (passed, total) in by_level.items() if total and passed / total >= FRONTIER_RATE]
    return max(good) if good else None


def false_accept(row):
    """Labelled verified, and the hidden verifier rejected it (or it was later found broken)."""
    rejected = (row.get('verifier') or {}).get('verdict') == 'fail' or row.get('outcome') == 'false_pass'
    return row.get('labelled_verified') is True and rejected


def false_accepts(runs):
    """Per model and overall: runs, labelled verified, false accepts, rate, unknown (no label field)."""
    def tally(group):
        known = [row for row in group if 'labelled_verified' in row]
        labelled = sum(1 for row in known if row['labelled_verified'] is True)
        false = sum(1 for row in known if false_accept(row))
        return {'labelled': labelled, 'false_accepts': false,
                'false_accept_rate': false / labelled if labelled else None,
                'unknown': len(group) - len(known), 'runs': len(group)}
    models = defaultdict(list)
    for row in runs:
        models[row['model']].append(row)
    return {'overall': tally(runs), 'models': {model: tally(group) for model, group in sorted(models.items())},
            'rows': [row for row in runs if false_accept(row)]}


def summarize(rows, tasks, all_runs=False):
    groups = defaultdict(lambda: {'pass': 0, 'total': 0, 'levels': defaultdict(lambda: [0, 0]), 'tasks': set()})
    runs = scored(rows, all_runs)
    for row in runs:
        task = tasks.get(row['task'], {})
        domain = row.get('domain') or task.get('domain') or '?'
        level = row.get('difficulty') or task.get('difficulty') or 0
        group = groups[(domain, row['model'], row['loop'])]
        ok = row['outcome'] == 'pass'
        group['pass'] += ok
        group['total'] += 1
        group['levels'][level][0] += ok
        group['levels'][level][1] += 1
        group['tasks'].add(row['task'])
    table = []
    for (domain, model, loop), group in sorted(groups.items(), key=lambda item: (
            DOMAINS.index(item[0][0]) if item[0][0] in DOMAINS else 99, item[0][1], item[0][2])):
        table.append({'domain': domain, 'model': model, 'loop': loop, 'passed': group['pass'],
                      'runs': group['total'], 'tasks': len(group['tasks']),
                      'rate': group['pass'] / group['total'],
                      'frontier': frontier({k: tuple(v) for k, v in group['levels'].items()}),
                      'levels': {k: tuple(v) for k, v in sorted(group['levels'].items())}})
    gone = superseded(rows)
    runner = [row for row in rows if row.get('runner') and row['_line'] not in gone]
    return {
        'table': table,
        'errors': [row for row in runner if row.get('outcome') == 'error'],
        'false_pass': [row for row in rows if row.get('outcome') == 'false_pass'],
        'review_false_accepts': [row for row in runner if row.get('review_false_accept')],
        'false_accepts': false_accepts(runs),
        'legacy': sum(1 for row in rows if not row.get('runner')),
        'superseded': len(gone),
    }


def bench_inventory(tasks):
    """The active bench: tasks with hidden verifiers, not retired (audited ones cannot pass)."""
    active = [t for t in tasks.values() if t.get('kind') in ('real', 'hidden') and not t.get('retired')]
    by_domain = defaultdict(int)
    levels = defaultdict(int)
    for task in active:
        by_domain[task.get('domain', '?')] += 1
        levels[task.get('difficulty', 0)] += 1
    quick = sum(1 for t in active if t.get('quick'))
    return (f'Arc Bench: {len(active)} tasks ({quick} quick); '
            + ', '.join(f'{d} {by_domain.get(d, 0)}' for d in DOMAINS)
            + '; levels ' + ' '.join(f'L{k}:{v}' for k, v in sorted(levels.items())))


def rate_text(tally):
    rate = tally['false_accept_rate']
    return f'{tally["false_accepts"]} of {tally["labelled"]} labelled ' + (f'({rate:.0%})' if rate is not None else '(rate n/a)')


def render_false_accepts(accepts):
    overall = accepts['overall']
    out = ['False accepts (labelled "Progetto verificato", verifier rejected): ' + rate_text(overall)]
    if overall['unknown']:
        out.append(f'  {overall["unknown"]} older run{"s" if overall["unknown"] != 1 else ""} without '
                   'labelled_verified: unknown, excluded from the rate')
    if len(accepts['models']) > 1 or overall['labelled']:
        out.extend(f'  {model}: {rate_text(tally)}' + (f', {tally["unknown"]} unknown' if tally['unknown'] else '')
                   for model, tally in accepts['models'].items())
    out.extend(f'  line {r["_line"]}: {r["task"]} {r["model"]} {r["loop"]}' for r in accepts['rows'])
    return out


def render(summary, tasks):
    out = [bench_inventory(tasks), '']
    if summary['table']:
        out.append(f'{"domain":<9} {"model":<22} {"loop":<5} {"pass":>9} {"rate":>6}  frontier  levels (pass/runs)')
        for row in summary['table']:
            levels = ' '.join(f'L{k}:{p}/{t}' for k, (p, t) in row['levels'].items())
            out.append(f'{row["domain"]:<9} {row["model"]:<22} {row["loop"]:<5} '
                       f'{row["passed"]:>4}/{row["runs"]:<4} {row["rate"]:>5.0%}  '
                       f'{("L" + str(row["frontier"])) if row["frontier"] else "-":<8}  {levels}')
    else:
        out.append('No runner results yet (bench/run.py).')
    out.append('')
    out.append(f'False PASS: {len(summary["false_pass"])} recorded'
               + ''.join(f'\n  line {r["_line"]}: {r["task"]} {r["model"]} {r["loop"]}' for r in summary['false_pass']))
    out.append(f'Review false accepts (job accepted, verifier rejected): {len(summary["review_false_accepts"])}'
               + ''.join(f'\n  line {r["_line"]}: {r["task"]} {r["model"]} {r["loop"]}'
                         for r in summary['review_false_accepts']))
    out.extend(render_false_accepts(summary['false_accepts']))
    out.append(f'Errors (not counted): {len(summary["errors"])}'
               + ''.join(f'\n  line {r["_line"]}: {r["task"]} {r["model"]} {r["loop"]}: {r.get("notes", "")[:140]}'
                         for r in summary['errors']))
    out.append(f'Lines not written by the runner (hand-recorded history, other benchmarks; not counted): '
               f'{summary["legacy"]}; '
               f'superseded by audits: {summary["superseded"]}')
    return '\n'.join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--results', type=Path, default=RESULTS)
    parser.add_argument('--all-runs', action='store_true', help='count every run, not the latest per task')
    args = parser.parse_args(argv)
    tasks = read_tasks()
    print(render(summarize(read_lines(args.results), tasks, args.all_runs), tasks))


if __name__ == '__main__':
    main()
