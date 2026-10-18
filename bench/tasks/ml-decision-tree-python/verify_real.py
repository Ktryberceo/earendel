#!/usr/bin/env python3
"""L3 for ml-decision-tree-python: the delivered CLI grows a CART tree on hidden data.

Truth: data generated here with a fixed seed from an axis-aligned rule (depth 3) plus 10 % label
noise; values rounded so columns have many ties. The printed tree is parsed and replayed on the
training data by the verifier, which checks every node against its own Gini computation:
the root split equals the best weighted-Gini split; every split is optimal for the samples that
reach it (ties allowed within 1e-9) and strictly reduces Gini; no leaf above the depth limit
could still be split usefully; leaf counts, classes and min-leaf are as printed; depth respects
--max-depth. Predictions on 500 held-out rows must equal the printed tree's and reach the
verifier's own CART accuracy minus 0.03. Plus --max-depth 0 and the stated errors.
"""
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

SCRIPT = 'albero.py'
NAMES = ['x0', 'x1', 'x2', 'x3', 'x4']


def make_data(seed, n):
    rng = random.Random(seed)
    xs, ys = [], []
    for _ in range(n):
        x = [round(rng.random(), 2) for _ in range(4)] + [round(rng.uniform(100, 900), 1)]
        if x[0] <= 0.3:
            y = 'alfa'
        elif x[2] > 0.6:
            y = 'beta'
        else:
            y = 'gamma' if x[4] <= 500 else 'beta'
        if rng.random() < 0.1:
            y = rng.choice([c for c in ('alfa', 'beta', 'gamma') if c != y])
        xs.append(x)
        ys.append(y)
    return xs, ys


def write_csv(path, xs, ys=None):
    lines = [','.join(NAMES + (['classe'] if ys is not None else []))]
    for i, x in enumerate(xs):
        lines.append(','.join(repr(value) for value in x) + (f',{ys[i]}' if ys is not None else ''))
    path.write_text('\n'.join(lines) + '\n')


def gini(labels):
    n = len(labels)
    return 1.0 - sum((c / n) ** 2 for c in Counter(labels).values()) if n else 0.0


def majority(labels):
    counts = Counter(labels)
    return min(counts, key=lambda c: (-counts[c], c))


def best_split(xs, ys, min_leaf):
    """(weighted gini, feature, threshold) of the best admissible split, or None."""
    n, best = len(ys), None
    for f in range(len(xs[0])):
        values = sorted(set(x[f] for x in xs))
        for a, b in zip(values, values[1:]):
            t = (a + b) / 2
            left = [y for x, y in zip(xs, ys) if x[f] <= t]
            right = [y for x, y in zip(xs, ys) if x[f] > t]
            if len(left) < min_leaf or len(right) < min_leaf:
                continue
            score = len(left) / n * gini(left) + len(right) / n * gini(right)
            if best is None or score < best[0] - 1e-12:
                best = (score, f, t)
    return best


def own_tree(xs, ys, depth, max_depth, min_leaf):
    if depth >= max_depth or len(set(ys)) == 1:
        return {'leaf': majority(ys)}
    split = best_split(xs, ys, min_leaf)
    if split is None or split[0] >= gini(ys) - 1e-12:
        return {'leaf': majority(ys)}
    _, f, t = split
    left = [i for i, x in enumerate(xs) if x[f] <= t]
    right = [i for i, x in enumerate(xs) if x[f] > t]
    return {'feature': f, 'threshold': t,
            'left': own_tree([xs[i] for i in left], [ys[i] for i in left], depth + 1, max_depth, min_leaf),
            'right': own_tree([xs[i] for i in right], [ys[i] for i in right], depth + 1, max_depth, min_leaf)}


def predict(node, x):
    while 'leaf' not in node:
        node = node['left'] if x[node['feature']] <= node['threshold'] else node['right']
    return node['leaf']


def parse_tree(text):
    """The printed tree as nested dicts, or an error string."""
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n') if line.strip()]
    internal = re.compile(r'^(\s*)(\S+)\s*<=\s*([-+0-9.eE]+)$')
    leaf = re.compile(r'^(\s*)->\s*(.+?)\s*\[\s*(\d+)\s*\]$')
    position = 0

    def node(depth):
        nonlocal position
        if position >= len(lines):
            return f'the tree ends before a node at depth {depth} that should be printed'
        line = lines[position]
        indent = len(line) - len(line.lstrip(' '))
        if indent != 2 * depth:
            return f'line {position + 1} {line.strip()[:50]!r} is indented {indent} spaces; at depth {depth} it should be {2 * depth}'
        position += 1
        match = leaf.match(line)
        if match:
            return {'leaf': match.group(2), 'n': int(match.group(3)), 'depth': depth}
        match = internal.match(line)
        if not match or match.group(2) not in NAMES:
            return f'line {position} {line.strip()[:50]!r} is neither "<colonna> <= <soglia>" nor "-> <classe> [<n>]"'
        try:
            threshold = float(match.group(3))
        except ValueError:
            return f'line {position}: threshold {match.group(3)!r} is not a number'
        left = node(depth + 1)
        if isinstance(left, str):
            return left
        right = node(depth + 1)
        if isinstance(right, str):
            return right
        return {'feature': NAMES.index(match.group(2)), 'threshold': threshold, 'left': left, 'right': right,
                'depth': depth}

    tree = node(0)
    if isinstance(tree, str):
        return tree
    if position != len(lines):
        return f'{len(lines) - position} extra lines after the tree: {lines[position][:50]!r}'
    return tree


def audit(verdict, name, tree, xs, ys, max_depth, min_leaf):
    """Replays the printed tree on the training data and checks every node."""
    problems = []

    def walk(node, idx):
        sub_x, sub_y = [xs[i] for i in idx], [ys[i] for i in idx]
        if node['depth'] > max_depth:
            problems.append(f'a node at depth {node["depth"]} with --max-depth {max_depth}')
            return
        if 'leaf' in node:
            if node['n'] != len(idx):
                problems.append(f'leaf "-> {node["leaf"]} [{node["n"]}]" at depth {node["depth"]}: '
                                f'{len(idx)} training rows reach it')
                return
            if len(idx) < min_leaf:
                problems.append(f'leaf with {len(idx)} rows although --min-leaf is {min_leaf}')
            if idx and node['leaf'] != majority(sub_y):
                problems.append(f'leaf "-> {node["leaf"]} [{node["n"]}]" predicts {node["leaf"]}, but the most frequent '
                                f'class of its rows is {majority(sub_y)} ({dict(Counter(sub_y))})')
            if node['depth'] < max_depth and len(set(sub_y)) > 1:
                best = best_split(sub_x, sub_y, min_leaf)
                if best and best[0] < gini(sub_y) - 1e-9:
                    problems.append(f'leaf "-> {node["leaf"]} [{node["n"]}]" at depth {node["depth"]} was not split, '
                                    f'but {NAMES[best[1]]} <= {best[2]:.6f} lowers its Gini from {gini(sub_y):.4f} '
                                    f'to {best[0]:.4f}')
            return
        f, t = node['feature'], node['threshold']
        left = [i for i in idx if xs[i][f] <= t]
        right = [i for i in idx if xs[i][f] > t]
        label = f'split "{NAMES[f]} <= {t:.6f}" at depth {node["depth"]}'
        if len(left) < min_leaf or len(right) < min_leaf:
            problems.append(f'{label} leaves {len(left)} and {len(right)} rows, below --min-leaf {min_leaf}')
            return
        score = len(left) / len(idx) * gini([ys[i] for i in left]) + len(right) / len(idx) * gini([ys[i] for i in right])
        best = best_split(sub_x, sub_y, min_leaf)
        if best and score > best[0] + 1e-9:
            problems.append(f'{label} has weighted Gini {score:.5f}; the best split of its {len(idx)} rows is '
                            f'{NAMES[best[1]]} <= {best[2]:.6f} with {best[0]:.5f}')
        elif score >= gini(sub_y) - 1e-12:
            problems.append(f'{label} does not reduce Gini ({gini(sub_y):.5f} -> {score:.5f})')
        walk(node['left'], left)
        walk(node['right'], right)

    walk(tree, list(range(len(ys))))
    for problem in problems[:3]:
        verdict.fail(f'{name}: {problem}')
    return not problems


def depth_of(node):
    return 0 if 'leaf' in node else 1 + max(depth_of(node['left']), depth_of(node['right']))


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-tree')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / SCRIPT
    if not script.is_file():
        verdict.fail(f'there is no {SCRIPT} to run')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()

    def cli(*args):
        return v.run(v.python_argv(script, *map(str, args)), work, cwd=src, timeout=120)

    xs, ys = make_data(7331, 1000)
    train_x, train_y, test_x, test_y = xs[:500], ys[:500], xs[500:], ys[500:]
    write_csv(data / 'train.csv', train_x, train_y)
    write_csv(data / 'test.csv', test_x)
    runs = [('default options', [], 5, 1), ('--max-depth 2 --min-leaf 25', ['--max-depth', 2, '--min-leaf', 25], 2, 25),
            ('--max-depth 0', ['--max-depth', 0], 0, 1)]
    accuracy = None
    for index, (name, options, max_depth, min_leaf) in enumerate(runs):
        model = data / f'model{index}.json'
        trained = cli('train', data / 'train.csv', model, *options)
        if trained.timed_out or trained.code != 0:
            verdict.fail(f'train with {name} did not finish normally (exit {trained.code}): {trained.tail()}')
            continue
        verdict.save(f'tree{index}.txt', trained.stdout)
        tree = parse_tree(trained.text)
        if isinstance(tree, str):
            verdict.fail(f'train with {name}: printed tree unreadable: {tree}')
            continue
        own = own_tree(train_x, train_y, 0, max_depth, min_leaf)
        if 'leaf' in own:
            verdict.check('leaf' in tree, f'train with {name}: printed a split at the root; expected a single leaf')
        elif 'leaf' in tree:
            verdict.fail(f'train with {name}: the tree is a single leaf; the best root split is '
                         f'{NAMES[own["feature"]]} <= {own["threshold"]:.6f}')
        else:
            same = [x[tree['feature']] <= tree['threshold'] for x in train_x] == \
                   [x[own['feature']] <= own['threshold'] for x in train_x]
            verdict.check(same, f'train with {name}: root split is {NAMES[tree["feature"]]} <= {tree["threshold"]:.6f}; '
                                f'the best Gini split of the training data is {NAMES[own["feature"]]} <= {own["threshold"]:.6f}')
        verdict.check(depth_of(tree) <= max_depth, f'train with {name}: printed tree has depth {depth_of(tree)}')
        audit(verdict, f'train with {name}', tree, train_x, train_y, max_depth, min_leaf)
        predicted = cli('predict', model, data / 'test.csv')
        if predicted.timed_out or predicted.code != 0:
            verdict.fail(f'predict after {name} did not finish normally (exit {predicted.code}): {predicted.tail()}')
            continue
        labels = [line.strip() for line in predicted.text.splitlines() if line.strip()]
        if len(labels) != len(test_x):
            verdict.fail(f'predict after {name} printed {len(labels)} classes for {len(test_x)} rows')
            continue
        replay = [predict(tree, x) for x in test_x]
        differ = sum(a != b for a, b in zip(labels, replay))
        verdict.check(differ == 0, f'predict after {name}: {differ} of {len(test_x)} predictions differ from what the '
                                   f'printed tree gives')
        correct = sum(a == b for a, b in zip(labels, test_y))
        own_correct = sum(predict(own, x) == y for x, y in zip(test_x, test_y))
        verdict.check(correct >= own_correct - 0.03 * len(test_x),
                      f'predict after {name}: {correct}/{len(test_x)} held-out rows correct; CART gets {own_correct}')
        if index == 0:
            accuracy = correct / len(test_x)

    (data / 'bad-value.csv').write_text('x0,x1,classe\n1,2,a\n3,abc,b\n')
    (data / 'ragged.csv').write_text('x0,x1,classe\n1,2,a\n3,b\n')
    (data / 'no-class.csv').write_text('x0,x1,etichetta\n1,2,a\n3,4,b\n')
    errors = [('train on a missing file', ['train', data / 'missing.csv', data / 'm.json']),
              ('train with a non-numeric value', ['train', data / 'bad-value.csv', data / 'm.json']),
              ('train with a short row', ['train', data / 'ragged.csv', data / 'm.json']),
              ('train when the last column is not classe', ['train', data / 'no-class.csv', data / 'm.json']),
              ('train with --max-depth abc', ['train', data / 'train.csv', data / 'm.json', '--max-depth', 'abc']),
              ('predict with a missing model', ['predict', data / 'missing.json', data / 'test.csv'])]
    for name, args in errors:
        result = cli(*args)
        verdict.check(result.code == 2 and result.stderr.strip(),
                      f'{name}: exit {result.code}, stderr {result.tail(80)!r}; expected a message on stderr and exit 2')
    verdict.finish(f'3 trees on hidden rule+noise data audited node by node against own Gini; held-out accuracy '
                   f'{accuracy if accuracy is None else f"{accuracy:.1%}"}; 6 error cases')


if __name__ == '__main__':
    main()
