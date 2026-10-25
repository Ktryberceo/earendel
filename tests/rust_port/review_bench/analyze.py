"""Review benchmark parity verdict from run_rust_review.py's verdicts.json (both hosts in one folder).

    python3 tests/rust_port/review_bench/analyze.py <output> [--disputed] [--min-repeats 2]

The yardstick is the Python reviewer's own repeat variance (LEARNINGS 2026-10-18: the same source
reviewed twice by identical code at temperature 0 can flip). Per item, every verdict of every
repeat (accept, reject, error) is pooled:

- D_pp: share of disagreeing pairs among Python-vs-Python repeat pairs of the same item;
- D_rr: the same for Rust-vs-Rust;
- D_rp: share of disagreeing pairs among Python-vs-Rust pairs of the same item;
- p: permutation test of T = D_rp - D_pp, host labels shuffled within each item (10,000 shuffles,
  fixed seed). Same reviewer => labels exchangeable => T near 0. The yardstick is Python's own
  variance only: a Rust reviewer noisier than Python's must not offset its cross-host disagreement.

Pass rule (all must hold):
1. no consistent flip: no item where every Python verdict is V and every Rust verdict is W != V;
2. p >= 0.05 (the cross-host disagreement is not larger than Python's own repeat disagreement);
3. score: mean Rust `correct` over complete repeats >= mean Python `correct` - max(1, range of the
   Python repeats' `correct`), and mean Rust false accepts <= mean Python false accepts +
   max(1, range of the Python repeats' false accepts).

`--disputed` prints the labels.json project path of every item whose verdicts are not all equal
(they get further repeats before the verdict, see docs/rust-migration/bench/review-plan.md).
"""
import argparse
from itertools import combinations
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[3]
SHUFFLES = 10_000


def split(row):
    runs = row['runs']
    order = sorted(runs, key=lambda k: int(k.rsplit('-r', 1)[1]))
    return ([runs[k]['got'] for k in order if k.startswith('python-')],
            [runs[k]['got'] for k in order if k.startswith('rust-')])


def rates(groups):
    counts = {'pp': [0, 0], 'rr': [0, 0], 'rp': [0, 0]}
    for python, rust in groups:
        for key, pairs in (('pp', combinations(python, 2)), ('rr', combinations(rust, 2)),
                           ('rp', ((a, b) for a in python for b in rust))):
            for a, b in pairs:
                counts[key][0] += a != b
                counts[key][1] += 1
    return {key: (bad / total if total else 0.0) for key, (bad, total) in counts.items()}, counts


def statistic(groups):
    r, _ = rates(groups)
    return r['rp'] - r['pp']


def permutation_p(groups, seed=20261025):
    observed = statistic(groups)
    rng, extreme = random.Random(seed), 0
    for _ in range(SHUFFLES):
        shuffled = []
        for python, rust in groups:
            pool = python + rust
            rng.shuffle(pool)
            shuffled.append((pool[:len(python)], pool[len(python):]))
        extreme += statistic(shuffled) >= observed - 1e-12
    return (1 + extreme) / (1 + SHUFFLES)


def scores(verdicts, host):
    """correct and false accepts per complete repeat, scored as review_evaluation scores."""
    out = {}
    names = {k for row in verdicts.values() for k in row['runs'] if k.startswith(host + '-')}
    for name in sorted(names):
        if not all(name in row['runs'] for row in verdicts.values()):
            continue
        scored = {item: row for item, row in verdicts.items() if row['expected'] != 'borderline'}
        out[name] = {'correct': sum(row['runs'][name]['got'] == row['expected'] for row in scored.values()),
                     'false_accept': sum(row['expected'] == 'reject' and row['runs'][name]['got'] == 'accept'
                                         for row in scored.values()),
                     'scored': len(scored)}
    return out


def analyze(verdicts):
    groups = {item: split(row) for item, row in verdicts.items()}
    complete = [g for g in groups.values() if g[0] and g[1]]
    r, counts = rates(complete)
    flips = [item for item, (python, rust) in groups.items()
             if python and rust and len(set(python)) == 1 and len(set(rust)) == 1 and python[0] != rust[0]]
    p = permutation_p(complete) if complete else None
    py, rs = scores(verdicts, 'python'), scores(verdicts, 'rust')

    def mean(rows, key):
        return sum(v[key] for v in rows.values()) / len(rows) if rows else None

    def spread(rows, key):
        return max(1, max(v[key] for v in rows.values()) - min(v[key] for v in rows.values())) if rows else None

    score_ok = bool(py and rs) and (mean(rs, 'correct') >= mean(py, 'correct') - spread(py, 'correct')
                                    and mean(rs, 'false_accept') <= mean(py, 'false_accept') + spread(py, 'false_accept'))
    disputed = sorted(item for item, (python, rust) in groups.items() if len(set(python + rust)) > 1)
    return {'items': len(groups), 'items_with_both_hosts': len(complete),
            'D_pp': round(r['pp'], 4), 'D_rr': round(r['rr'], 4), 'D_rp': round(r['rp'], 4),
            'pairs': {k: v[1] for k, v in counts.items()}, 'p': p, 'consistent_flips': flips, 'disputed': disputed,
            'python_repeats': py, 'rust_repeats': rs, 'score_ok': score_ok,
            'pass': bool(complete) and not flips and p is not None and p >= 0.05 and score_ok}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--disputed', action='store_true')
    args = parser.parse_args()
    verdicts = json.loads((args.output / 'verdicts.json').read_text())
    result = analyze(verdicts)
    if args.disputed:
        labels = json.loads((ROOT / 'tests/review-benchmark/labels.json').read_text())['items']
        projects = {item['project'].split('/')[-2]: item['project'] for item in labels}
        print('\n'.join(projects[item] for item in result['disputed']))
        return 0
    print(json.dumps(result, indent=1))
    return 0 if result['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
