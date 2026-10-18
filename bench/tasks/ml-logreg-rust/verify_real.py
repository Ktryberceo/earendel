#!/usr/bin/env python3
"""L3 for ml-logreg-rust: the delivered CLI trains on hidden data and predicts a held-out set.

Truth: data generated here with fixed seeds from a known logistic model over features with very
different scales (one constant column in the second set), labels drawn with noise. The verifier
solves the same regularised objective exactly (Newton's method on standardised features) and
compares: held-out accuracy and log-loss within margins of its own, probabilities close to its
own optimum (the objective is strictly convex, so a correct implementation converges to the
same model), the printed training loss consistent, options --lr/--epochs/--l2 honoured, every
probability strictly in (0, 1), and the stated error behaviour.
"""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v


def sigmoid(z):
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))


def make_data(seed, n, features, weights, bias):
    """features: list of (mean, std) or ('const', value); weights act on standardised values."""
    rng = random.Random(seed)
    rows, labels = [], []
    for _ in range(n):
        raw, logit = [], bias
        for (kind, a, b), w in zip(features, weights):
            if kind == 'const':
                raw.append(a)
                continue
            z = rng.gauss(0, 1) if kind == 'gauss' else rng.uniform(-math.sqrt(3), math.sqrt(3))
            raw.append(a + b * z)
            logit += w * z
        rows.append(raw)
        labels.append(1 if rng.random() < sigmoid(logit) else 0)
    return rows, labels


def fmt(x):
    return repr(round(x, 9))


def write_csv(path, rows, labels=None):
    d = len(rows[0])
    header = [f'f{i}' for i in range(d)] + (['label'] if labels is not None else [])
    lines = [','.join(header)]
    for i, row in enumerate(rows):
        cells = [fmt(x) for x in row] + ([str(labels[i])] if labels is not None else [])
        lines.append(','.join(cells))
    path.write_text('\n'.join(lines) + '\n')


def solve(a, b):
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(n):
            if r != col and m[r][col]:
                f = m[r][col] / m[col][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [m[i][n] / m[i][i] for i in range(n)]


class Own:
    """Exact minimiser of mean log-loss + l2/2 |w|^2 on standardised features (bias free)."""

    def __init__(self, rows, labels, l2):
        n, d = len(rows), len(rows[0])
        self.means = [sum(r[j] for r in rows) / n for j in range(d)]
        stds = [math.sqrt(sum((r[j] - self.means[j]) ** 2 for r in rows) / n) for j in range(d)]
        self.stds = [s if s > 1e-12 else 1.0 for s in stds]
        z = [self.std(r) + [1.0] for r in rows]
        theta = [0.0] * (d + 1)
        for _ in range(50):
            p = [sigmoid(sum(a * b for a, b in zip(t, theta))) for t in z]
            grad = [sum((p[i] - labels[i]) * z[i][j] for i in range(n)) / n + (l2 * theta[j] if j < d else 0)
                    for j in range(d + 1)]
            hess = [[sum(p[i] * (1 - p[i]) * z[i][j] * z[i][k] for i in range(n)) / n + (l2 if j == k < d else 0)
                     for k in range(d + 1)] for j in range(d + 1)]
            step = solve(hess, grad)
            theta = [t - s for t, s in zip(theta, step)]
            if max(abs(s) for s in step) < 1e-12:
                break
        self.theta = theta
        self.train_loss = mean_log_loss([self.prob(r) for r in rows], labels)

    def std(self, row):
        return [(x - m) / s for x, m, s in zip(row, self.means, self.stds)]

    def prob(self, row):
        return sigmoid(sum(a * b for a, b in zip(self.std(row) + [1.0], self.theta)))


def mean_log_loss(probs, labels):
    eps = 1e-15
    return -sum(math.log(min(max(p, eps), 1 - eps)) if y else math.log(min(max(1 - p, eps), 1 - eps))
                for p, y in zip(probs, labels)) / len(labels)


def accuracy(probs, labels):
    return sum((p >= 0.5) == bool(y) for p, y in zip(probs, labels)) / len(labels)


def parse_probabilities(text, n):
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    if len(lines) != n:
        return f'printed {len(lines)} probabilities for {n} rows'
    values = []
    for line in lines:
        try:
            value = float(line)
        except ValueError:
            return f'printed {line[:60]!r}, which is not a number'
        if not (math.isfinite(value) and 0 < value < 1):
            return f'printed {line[:60]!r}, which is not a probability strictly between 0 and 1'
        values.append(value)
    return values


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-logreg')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    data = work / 'data'
    data.mkdir()

    def cli(*args):
        return v.run([str(binary), *map(str, args)], work, exec_allow=[binary], timeout=60)

    scenarios = [
        # name, features, weights, bias, n_train, options, l2
        ('5 features in mixed units, default options',
         [('gauss', 52000, 15000), ('gauss', 0.002, 0.001), ('gauss', 35, 10), ('uniform', 0.5, 0.29),
          ('gauss', -200, 80)], [2.2, -3.0, 1.2, 0.0, 1.8], 0.4, 1200, [], 0.001),
        ('3 features with a constant column, --lr 0.5 --epochs 400 --l2 0.1',
         [('gauss', 3.0, 0.5), ('const', 7.0, 0), ('uniform', 1000, 400)], [-2.5, 0.0, 2.0], -0.3, 800,
         ['--lr', '0.5', '--epochs', '400', '--l2', '0.1'], 0.1),
    ]
    for index, (name, features, weights, bias, n_train, options, l2) in enumerate(scenarios):
        rows, labels = make_data(9100 + index, n_train + 1000, features, weights, bias)
        rows = [[float(fmt(x)) for x in row] for row in rows]
        train_rows, train_labels = rows[:n_train], labels[:n_train]
        test_rows, test_labels = rows[n_train:], labels[n_train:]
        own = Own(train_rows, train_labels, l2)
        own_probs = [own.prob(r) for r in test_rows]
        own_acc, own_loss = accuracy(own_probs, test_labels), mean_log_loss(own_probs, test_labels)
        train_csv, test_csv, model = data / f'train{index}.csv', data / f'test{index}.csv', data / f'model{index}'
        write_csv(train_csv, train_rows, train_labels)
        write_csv(test_csv, test_rows)
        trained = cli('train', train_csv, model, *options)
        if trained.timed_out or trained.code != 0:
            verdict.fail(f'{name}: train did not finish normally (exit {trained.code}): {trained.tail()}')
            continue
        printed = [line.split() for line in trained.text.splitlines() if line.strip().lower().startswith('loss')]
        try:
            loss = float(printed[-1][1])
        except (IndexError, ValueError):
            verdict.fail(f'{name}: train printed no "loss <value>" line: {trained.text.strip()[:80]!r}')
            loss = None
        if loss is not None:
            verdict.check(own.train_loss - 0.01 <= loss <= own.train_loss + 0.03,
                          f'{name}: train printed loss {loss:.4f}; the regularised optimum has training log-loss '
                          f'{own.train_loss:.4f}')
        predicted = cli('predict', model, test_csv)
        if predicted.timed_out or predicted.code != 0:
            verdict.fail(f'{name}: predict did not finish normally (exit {predicted.code}): {predicted.tail()}')
            continue
        verdict.save(f'predict{index}.out', predicted.stdout)
        probs = parse_probabilities(predicted.text, len(test_rows))
        if isinstance(probs, str):
            verdict.fail(f'{name}: predict on 1000 held-out rows {probs}')
            continue
        acc, held_loss = accuracy(probs, test_labels), mean_log_loss(probs, test_labels)
        verdict.check(acc >= own_acc - 0.02, f'{name}: held-out accuracy {acc:.3f}; logistic regression reaches {own_acc:.3f}')
        verdict.check(held_loss <= own_loss + 0.03,
                      f'{name}: held-out log-loss {held_loss:.4f}; logistic regression reaches {own_loss:.4f}')
        gap = max(abs(p - q) for p, q in zip(probs, own_probs))
        verdict.check(gap <= 0.03, f'{name}: predicted probabilities differ by up to {gap:.3f} from the '
                                   f'regularised logistic regression optimum (expected within 0.03)')

    # Errors: exit 2 with a message.
    (data / 'bad-label.csv').write_text('a,b,label\n1,2,0\n3,4,2\n')
    (data / 'bad-value.csv').write_text('a,b,label\n1,2,0\n3,x,1\n')
    (data / 'ragged.csv').write_text('a,b,label\n1,2,0\n3,4\n')
    (data / 'three-columns.csv').write_text('a,b,c\n1,2,3\n')
    cases = [('train with a label 2', ['train', data / 'bad-label.csv', data / 'm-bad']),
             ('train with a non-numeric value', ['train', data / 'bad-value.csv', data / 'm-bad']),
             ('train with a short row', ['train', data / 'ragged.csv', data / 'm-bad']),
             ('train on a missing file', ['train', data / 'missing.csv', data / 'm-bad']),
             ('predict with 3 columns for a 5-feature model', ['predict', data / 'model0', data / 'three-columns.csv']),
             ('an unknown command', ['fit', data / 'train0.csv']),
             ('no arguments', [])]
    for name, args in cases:
        result = cli(*args)
        verdict.check(result.code == 2 and result.stderr.strip(),
                      f'{name}: exit {result.code}, stderr {result.tail(80)!r}; expected a message on stderr and exit 2')
    verdict.finish('2 hidden data sets (mixed scales, constant column, custom options): held-out accuracy, '
                   'log-loss and probabilities vs exact regularised optimum; 7 error cases')


if __name__ == '__main__':
    main()
