"""Claude-in-Earendel matrix: per quick task, the Claude actor next to Heavy and Medium.

    /opt/homebrew/bin/python3 -B bench/tools/claude_matrix.py --commits <sha,sha> [--results bench/results.jsonl]

Takes, per task and column, the latest runner line whose commit is in --commits (an `invalid`
Claude line only when no valid one exists), and prints the Markdown table of
docs/research/claude-in-earendel/matrix.md with totals.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'bench'))
import run as bench   # noqa: E402

COLUMNS = (('Claude in Earendel', lambda r: r.get('actor') == 'claude'),
           ('Heavy', lambda r: not r.get('actor') and r.get('model') == 'qwen3.6:35b-coding'),
           ('Medium', lambda r: not r.get('actor') and r.get('model') == 'qwen3.8:27b-q4_K_M'))


def pick(rows, task, match, commits):
    found = [r for r in rows if r.get('task') == task and r.get('runner') and match(r)
             and str(r.get('git', '')).split('-')[0] in commits]
    valid = [r for r in found if r.get('outcome') != 'invalid']
    return (valid or found or [None])[-1]


def cell(row):
    if row is None:
        return 'not run'
    verdict = (row.get('verifier') or {}).get('verdict')
    text = row['outcome'].upper()
    if row['outcome'] == 'fail' and verdict == 'pass':
        text += ' (verifier PASS)'
    return f'{text}, {row.get("rounds")} t, {row.get("minutes")} min, `{row.get("git")}`'


def matrix(rows, tasks, commits):
    lines = ['| Task | ' + ' | '.join(name for name, _ in COLUMNS) + ' |', '|---|' + '---|' * len(COLUMNS)]
    totals = {name: [0, 0] for name, _ in COLUMNS}
    for task in tasks:
        picked = [pick(rows, task, match, commits) for _, match in COLUMNS]
        for (name, _), row in zip(COLUMNS, picked):
            if row and row['outcome'] in ('pass', 'fail'):
                totals[name][1] += 1
                totals[name][0] += row['outcome'] == 'pass'
        lines.append(f'| `{task}` | ' + ' | '.join(cell(row) for row in picked) + ' |')
    lines.append('| **Total PASS** | ' + ' | '.join(f'**{p}/{n}**' for p, n in totals.values()) + ' |')
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--commits', required=True)
    parser.add_argument('--results', default=str(bench.RESULTS))
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in Path(args.results).read_text().splitlines() if line.strip()]
    tasks = [task['id'] for task in bench.load_tasks('quick')]
    print(matrix(rows, tasks, {c.strip()[:8] for c in args.commits.split(',')}))


if __name__ == '__main__':
    main()
