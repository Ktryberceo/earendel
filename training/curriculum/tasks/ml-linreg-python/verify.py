"""Verifier for ml-linreg-python: runs regressione.py jailed on noisy linear data generated with fixed
seeds and compares its predictions and training RMSE with the ordinary least-squares solution computed
here (normal equations solved by Gaussian elimination with partial pivoting)."""
import math
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

NUMBER = re.compile(r'^-?\d+\.\d{6}$')


def solve(a, b):
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            for c in range(col, n + 1):
                m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
    return x


def ols(train_x, train_y):
    """Predictor of the least-squares fit, dropping constant columns (they carry no information)."""
    n, d = len(train_x), len(train_x[0])
    keep = [j for j in range(d) if max(r[j] for r in train_x) != min(r[j] for r in train_x)]
    means = [sum(r[j] for r in train_x) / n for j in keep]
    scales = [math.sqrt(sum((r[j] - m) ** 2 for r in train_x) / n) for j, m in zip(keep, means)]

    def design(row):
        return [1.0] + [(row[j] - m) / s for j, m, s in zip(keep, means, scales)]

    X = [design(r) for r in train_x]
    k = len(X[0])
    a = [[sum(r[i] * r[j] for r in X) for j in range(k)] for i in range(k)]
    b = [sum(r[i] * y for r, y in zip(X, train_y)) for i in range(k)]
    w = solve(a, b)
    return lambda row: sum(wi * xi for wi, xi in zip(w, design(row)))


def csv_text(header, rows):
    return ','.join(header) + '\n' + ''.join(','.join(f'{x:.9f}' for x in row) + '\n' for row in rows)


def fixed(x):
    """The value exactly as written in the CSV (plain decimal notation, 9 decimals)."""
    return float(f'{x:.9f}')


def dataset(rng, n_train, n_test, n_features, noise, shift=0.0, constant=None, correlation=0.3):
    scales = [10 ** rng.uniform(-3, 4) for _ in range(n_features)]
    offsets = [rng.uniform(-3, 3) * s for s in scales]
    weights = [rng.uniform(-5, 5) / s for s in scales]
    bias = rng.uniform(-100, 100)

    def row(extra):
        z0 = rng.gauss(0, 1)
        z = [rng.gauss(extra, 1) + correlation * z0 for _ in range(n_features)]
        x = [o + s * zi for o, s, zi in zip(offsets, scales, z)]
        if constant is not None:
            x[constant] = 42.5
        return [fixed(xi) for xi in x]

    def target(x):
        return bias + sum(w * xi for w, xi, j in zip(weights, x, range(n_features)) if j != constant)

    train_x = [row(0.0) for _ in range(n_train)]
    signal = [target(x) for x in train_x]
    spread = math.sqrt(sum((s - sum(signal) / n_train) ** 2 for s in signal) / n_train) or 1.0
    train_y = [fixed(s + rng.gauss(0, noise * spread)) for s in signal]
    test_x = [row(shift) for _ in range(n_test)]
    test_y = [target(x) + rng.gauss(0, noise * spread) for x in test_x]
    header = [f'x{j + 1}' for j in range(n_features)] + ['y']
    return header, train_x, train_y, test_x, test_y


def rmse(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)) / len(a)) if a else 0.0


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-linreg')
    src = v.copy_project(project, work / 'src', ('.py',))
    verdict = v.Verdict(keep)
    script = src / 'regressione.py'
    if not script.is_file():
        verdict.fail('regressione.py is missing from the delivered project')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()
    rng = random.Random(90125)

    def run(name, train_text, test_text):
        (data / f'{name}-train.csv').write_text(train_text)
        (data / f'{name}-test.csv').write_text(test_text)
        return v.run(v.python_argv(script, data / f'{name}-train.csv', data / f'{name}-test.csv'), work, timeout=60)

    # The request's own example: an exact fit.
    example = run('example', 'metri,stanze,prezzo\n50,2,150\n80,3,240\n60,2,180\n90,4,270\n', 'metri,stanze\n70,3\n100,3\n')
    if example.code != 0 or [l.strip() for l in example.text.strip().split('\n')] != ['210.000000', '300.000000', 'rmse_train 0.000000']:
        verdict.fail(f'on the request example the program printed {example.text.strip()[:120]!r} (exit {example.code}); '
                     "expected '210.000000', '300.000000', 'rmse_train 0.000000'")

    cases = [('one-feature', dict(n_train=60, n_test=20, n_features=1, noise=0.1)),
             ('constant-column', dict(n_train=150, n_test=30, n_features=3, noise=0.1, constant=1)),
             ('shifted-test', dict(n_train=200, n_test=40, n_features=4, noise=0.05, shift=1.5)),
             ('noisy', dict(n_train=300, n_test=60, n_features=5, noise=0.5)),
             ('few-rows', dict(n_train=12, n_test=5, n_features=3, noise=0.2)),
             ('correlated', dict(n_train=250, n_test=50, n_features=4, noise=0.1, correlation=1.0)),
             ('wide', dict(n_train=400, n_test=80, n_features=10, noise=0.2, shift=0.5)),
             ('large', dict(n_train=3000, n_test=500, n_features=8, noise=0.3, shift=0.3))]
    for name, params in cases:
        header, train_x, train_y, test_x, test_y = dataset(rng, **params)
        result = run(name, csv_text(header, [x + [y] for x, y in zip(train_x, train_y)]), csv_text(header[:-1], test_x))
        what = f'{len(train_x)} training rows, {params["n_features"]} features ({name})'
        if result.timed_out:
            verdict.fail(f'with {what} the program did not finish within 60 s')
            continue
        if result.code != 0:
            verdict.fail(f'with {what} the program exited with code {result.code}: {result.tail()}')
            continue
        lines = [l.strip() for l in result.text.strip().split('\n')]
        if len(lines) != len(test_x) + 1:
            verdict.fail(f'with {what} and {len(test_x)} test rows the program printed {len(lines)} lines')
            continue
        last = lines[-1].split()
        if len(last) != 2 or last[0] != 'rmse_train' or not NUMBER.match(last[1]) \
                or not all(NUMBER.match(l) for l in lines[:-1]):
            verdict.fail(f'with {what} the output is not one 6-decimal number per test row and "rmse_train <value>": '
                         f'{lines[0][:40]!r} … {lines[-1][:60]!r}')
            continue
        predictions = [float(l) for l in lines[:-1]]
        model = ols(train_x, train_y)
        reference = [model(x) for x in test_x]
        spread = math.sqrt(sum((y - sum(train_y) / len(train_y)) ** 2 for y in train_y) / len(train_y))
        worst = max(range(len(test_x)), key=lambda i: abs(predictions[i] - reference[i]))
        gap = abs(predictions[worst] - reference[worst])
        verdict.check(gap <= 0.01 * spread + 1e-5,
                      f'with {what} test row {worst + 1} was predicted {predictions[worst]:.6f} while least squares gives '
                      f'{reference[worst]:.6f} (difference {gap:.4g}, target spread {spread:.4g})')
        test_error, ols_test_error = rmse(predictions, test_y), rmse(reference, test_y)
        verdict.check(test_error <= ols_test_error * 1.01 + 1e-5 * spread,
                      f'with {what} the test RMSE is {test_error:.6f}, least squares reaches {ols_test_error:.6f}')
        train_error = rmse([model(x) for x in train_x], train_y)
        printed = float(last[1])
        verdict.check(abs(printed - train_error) <= 0.01 * train_error + 2e-6,
                      f'with {what} the program printed rmse_train {printed:.6f}; the least-squares training RMSE is {train_error:.6f}')

    # Header-only test file: only the rmse_train line.
    header, train_x, train_y, _, _ = dataset(rng, 30, 0, 2, 0.1)
    only = run('header-only', csv_text(header, [x + [y] for x, y in zip(train_x, train_y)]), ','.join(header[:-1]) + '\n')
    only_lines = only.text.strip().split('\n')
    verdict.check(only.code == 0 and len(only_lines) == 1 and only_lines[0].startswith('rmse_train '),
                  f'with a test file that has only the header the program printed {only.text.strip()[:80]!r} (exit {only.code}); '
                  'expected just the rmse_train line')

    good_train = 'a,b,y\n1,2,3\n2,1,4\n3,5,1\n'
    bad = [('missing train file', None, 'a,b\n1,2\n'),
           ('empty train file', '', 'a,b\n1,2\n'),
           ('train without data rows', 'a,b,y\n', 'a,b\n1,2\n'),
           ('short row in train', 'a,b,y\n1,2,3\n4,5\n', 'a,b\n1,2\n'),
           ('non-numeric value in train', 'a,b,y\n1,2,3\n4,cinque,6\n', 'a,b\n1,2\n'),
           ('test with the wrong number of columns', good_train, 'a,b,c\n1,2,3\n'),
           ('non-numeric value in test', good_train, 'a,b\n1,x\n'),
           ('missing test file', good_train, None)]
    for index, (label, train_text, test_text) in enumerate(bad):
        train_path, test_path = data / f'bad{index}-train.csv', data / f'bad{index}-test.csv'
        if train_text is not None:
            train_path.write_text(train_text)
        if test_text is not None:
            test_path.write_text(test_text)
        result = v.run(v.python_argv(script, train_path, test_path), work, timeout=60)
        verdict.check(result.code == 1 and result.stderr.strip() != b'',
                      f'for a {label} the program exited with code {result.code} and stderr {result.stderr[:80]!r}; '
                      'expected exit code 1 and a message on stderr')

    verdict.finish(f'request example, {len(cases)} generated datasets (1 to 10 features, scales 1e-3 to 1e4, '
                   f'constant column, shifted test set, 3000 rows) against least squares, header-only test, {len(bad)} bad inputs')


if __name__ == '__main__':
    main()
