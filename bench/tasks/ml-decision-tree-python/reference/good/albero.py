# Reference solution for ml-decision-tree-python (proves verify_real.py passes correct code).
"""CART decision tree classifier (Gini), standard library only."""
import argparse
import csv
import json
import sys
from collections import Counter


class UserError(Exception):
    pass


def read_csv(path, labelled):
    try:
        with open(path, newline='', encoding='utf-8') as handle:
            rows = [row for row in csv.reader(handle) if any(cell.strip() for cell in row)]
    except OSError as error:
        raise UserError(f'cannot read {path}: {error.strerror}')
    if not rows:
        raise UserError(f'{path} is empty')
    header = [h.strip() for h in rows[0]]
    if labelled and (len(header) < 2 or header[-1] != 'classe'):
        raise UserError('the last column must be called classe')
    width = len(header) - (1 if labelled else 0)
    xs, ys = [], []
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != len(header):
            raise UserError(f'{path} line {number}: {len(row)} columns, expected {len(header)}')
        try:
            xs.append([float(cell) for cell in row[:width]])
        except ValueError:
            raise UserError(f'{path} line {number}: non-numeric value')
        if labelled:
            ys.append(row[-1].strip())
    if not xs:
        raise UserError(f'{path} has no data rows')
    return header[:width], xs, ys


def gini(counts, n):
    return 1.0 - sum((c / n) ** 2 for c in counts.values()) if n else 0.0


def majority(labels):
    counts = Counter(labels)
    return min(counts, key=lambda c: (-counts[c], c))


def best_split(xs, ys, min_leaf):
    n = len(ys)
    best = None
    for f in range(len(xs[0])):
        order = sorted(range(n), key=lambda i: xs[i][f])
        left, right = Counter(), Counter(ys)
        for position in range(n - 1):
            i = order[position]
            left[ys[i]] += 1
            right[ys[i]] -= 1
            a, b = xs[i][f], xs[order[position + 1]][f]
            n_left = position + 1
            if a == b or n_left < min_leaf or n - n_left < min_leaf:
                continue
            score = n_left / n * gini(left, n_left) + (n - n_left) / n * gini(right, n - n_left)
            if best is None or score < best[0] - 1e-12:
                best = (score, f, (a + b) / 2)
    return best


def build(xs, ys, depth, max_depth, min_leaf):
    counts = Counter(ys)
    leaf = {'leaf': majority(ys), 'n': len(ys)}
    if depth >= max_depth or len(counts) == 1:
        return leaf
    split = best_split(xs, ys, min_leaf)
    if split is None or split[0] >= gini(counts, len(ys)) - 1e-12:
        return leaf
    _, f, t = split
    left = [i for i in range(len(ys)) if xs[i][f] <= t]
    right = [i for i in range(len(ys)) if xs[i][f] > t]
    return {'feature': f, 'threshold': t,
            'left': build([xs[i] for i in left], [ys[i] for i in left], depth + 1, max_depth, min_leaf),
            'right': build([xs[i] for i in right], [ys[i] for i in right], depth + 1, max_depth, min_leaf)}


def render(node, names, depth=0):
    pad = '  ' * depth
    if 'leaf' in node:
        return [f'{pad}-> {node["leaf"]} [{node["n"]}]']
    return ([f'{pad}{names[node["feature"]]} <= {node["threshold"]:.6f}']
            + render(node['left'], names, depth + 1) + render(node['right'], names, depth + 1))


def predict_one(node, x):
    while 'leaf' not in node:
        node = node['left'] if x[node['feature']] <= node['threshold'] else node['right']
    return node['leaf']


def main(argv):
    parser = argparse.ArgumentParser(prog='albero.py')
    commands = parser.add_subparsers(dest='command', required=True)
    train = commands.add_parser('train')
    train.add_argument('data')
    train.add_argument('model')
    train.add_argument('--max-depth', type=int, default=5)
    train.add_argument('--min-leaf', type=int, default=1)
    predict = commands.add_parser('predict')
    predict.add_argument('model')
    predict.add_argument('data')
    args = parser.parse_args(argv)
    try:
        if args.command == 'train':
            if args.max_depth < 0 or args.min_leaf < 1:
                raise UserError('--max-depth must be >= 0 and --min-leaf >= 1')
            names, xs, ys = read_csv(args.data, labelled=True)
            tree = build(xs, ys, 0, args.max_depth, args.min_leaf)
            try:
                with open(args.model, 'w', encoding='utf-8') as handle:
                    json.dump({'features': names, 'tree': tree}, handle)
            except OSError as error:
                raise UserError(f'cannot write {args.model}: {error.strerror}')
            print('\n'.join(render(tree, names)))
        else:
            try:
                with open(args.model, encoding='utf-8') as handle:
                    model = json.load(handle)
                names, tree = model['features'], model['tree']
            except (OSError, ValueError, KeyError, TypeError):
                raise UserError(f'{args.model} is not a model file')
            header, xs, _ = read_csv(args.data, labelled=False)
            if len(header) != len(names):
                raise UserError(f'{args.data} has {len(header)} columns, the model expects {len(names)}')
            print('\n'.join(predict_one(tree, x) for x in xs))
    except UserError as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
