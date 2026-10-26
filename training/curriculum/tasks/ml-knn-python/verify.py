"""Verifier for ml-knn-python: runs knn.py jailed on generated datasets and compares every
prediction and the accuracy line with the verifier's own exact-arithmetic k-NN."""
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

ACCURACY = re.compile(r'^accuracy (\d+\.\d{4})$')


def truth(train, tests, k, scale):
    """Exact k-NN on integers (values multiplied by `scale`): no floating-point tie noise."""
    out = []
    for features, _ in tests:
        dists = [(sum((round(a * scale) - round(b * scale)) ** 2 for a, b in zip(row, features)), i)
                 for i, (row, _) in enumerate(train)]
        dists.sort()
        nearest = [train[i][1] for _, i in dists[:k]]
        votes = Counter(nearest)
        top = max(votes.values())
        out.append(next(label for label in nearest if votes[label] == top))
    return out


def fmt(value, decimals):
    return str(int(value)) if decimals == 0 else f'{value:.{decimals}f}'


def write_csv(path, names, rows, decimals, with_label=True):
    lines = [','.join(names if with_label else names[:-1])]
    for features, label in rows:
        cells = [fmt(x, decimals) for x in features] + ([label] if with_label else [])
        lines.append(','.join(cells))
    path.write_text('\n'.join(lines) + '\n')


def dataset(rng, n_train, n_test, n_features, low, high, decimals, labels):
    def point():
        if decimals == 0:
            return [rng.randint(low, high) for _ in range(n_features)]
        return [round(rng.uniform(low, high), decimals) for _ in range(n_features)]
    centers = {label: point() for label in labels}

    def sample():
        label = rng.choice(labels)
        if rng.random() < 0.6:
            c = centers[label]
            spread = (high - low) / 6
            if decimals == 0:
                f = [min(high, max(low, x + rng.randint(-int(spread), int(spread)))) for x in c]
            else:
                f = [round(min(high, max(low, x + rng.uniform(-spread, spread))), decimals) for x in c]
            return f, label
        return point(), label
    return [sample() for _ in range(n_train)], [sample() for _ in range(n_test)]


def no_float_ties(train, tests, k, scale):
    """Decimal data: keep only test rows whose k+1 nearest distances are all distinct."""
    kept = []
    for features, label in tests:
        d = sorted(sum((round(a * scale) - round(b * scale)) ** 2 for a, b in zip(row, features)) for row, _ in train)
        if len(set(d[:k + 1])) == len(d[:k + 1]):
            kept.append((features, label))
    return kept


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-knn')
    src = v.copy_project(project, work / 'src', ('.py',))
    verdict = v.Verdict(keep)
    script = src / 'knn.py'
    if not script.is_file():
        verdict.fail('there is no knn.py in the project')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()
    counter = [0]

    def run(train_path, test_path, k):
        return v.run(v.python_argv(script, train_path, test_path, k), work, timeout=60, cwd=data)

    def case(name, train, tests, k, decimals=0, labelled=True, n_features=None):
        counter[0] += 1
        nf = n_features or len(train[0][0])
        names = [f'f{i}' for i in range(nf)] + ['label']
        tr, te = data / f'{counter[0]}-train.csv', data / f'{counter[0]}-test.csv'
        write_csv(tr, names, train, decimals)
        write_csv(te, names, tests, decimals, labelled)
        expected = truth(train, tests, k, 10 ** decimals)
        result = run(tr.name, te.name, k)
        if result.timed_out:
            verdict.fail(f'{name}: no answer within 60 s ({len(train)} training rows, {len(tests)} test rows)')
            return
        if result.code != 0:
            verdict.fail(f'{name}: exited with code {result.code}: {result.tail()}')
            return
        lines = [line.strip() for line in result.text.strip().splitlines() if line.strip()]
        accuracy = None
        if labelled and tests:
            if not lines or not ACCURACY.match(lines[-1]):
                verdict.fail(f'{name}: last line {lines[-1] if lines else "(nothing)"!r} is not "accuracy <x>" with 4 decimals')
                return
            accuracy = float(ACCURACY.match(lines[-1]).group(1))
            lines = lines[:-1]
        elif lines and lines[-1].startswith('accuracy'):
            verdict.fail(f'{name}: printed an accuracy line for a test file without labels')
            return
        if len(lines) != len(expected):
            verdict.fail(f'{name}: printed {len(lines)} predictions for {len(expected)} test rows (k={k})')
            return
        for index, (got, want) in enumerate(zip(lines, expected)):
            if got != want:
                verdict.fail(f'{name}: test row {index + 1} predicted {got!r}, expected {want!r} (k={k}, {len(train)} training rows)')
                return
        if accuracy is not None:
            true_acc = sum(p == t[1] for p, t in zip(expected, tests)) / len(tests)
            verdict.check(abs(accuracy - true_acc) <= 0.00005 + 1e-9,
                          f'{name}: printed accuracy {accuracy:.4f}, expected {true_acc:.4f}')

    def error_case(name, train_path, test_path, k):
        result = run(train_path, test_path, k)
        verdict.check(result.code == 2, f'{name}: exit code {result.code}, expected 2')
        verdict.check(result.stdout.strip() == b'', f'{name}: printed {result.text.strip()[:80]!r} on stdout instead of nothing')
        verdict.check(result.stderr.strip() != b'', f'{name}: no message on stderr')

    # 1. The request's own example.
    example_train = [([0, 0], 'red'), ([1, 0], 'red'), ([5, 5], 'blue'), ([6, 5], 'blue')]
    example_test = [([0, 1], 'red'), ([5, 4], 'red')]
    case('the example in the request', example_train, example_test, 3)

    # 2. Hand-made tie rules.
    case('equal distances (row order decides)', [([1], 'b'), ([-1], 'a'), ([5], 'a')], [([0], 'b')], 1)
    case('vote tie (nearest neighbour decides)',
         [([3], 'a'), ([1], 'b'), ([2], 'a'), ([4], 'b'), ([9], 'c')], [([0], 'b'), ([10], 'c')], 4)
    case('k equal to the number of training rows', example_train, example_test, 4)

    # 3. Tie-heavy integer grids, labelled and unlabelled.
    rng = random.Random(20261026)
    for seed in range(8):
        train, tests = dataset(rng, 60, 40, 2, 0, 4, 0, ['cat', 'dog', 'owl', 'fox'][:2 + seed % 3])
        k = [1, 2, 3, 4, 6, 10, 60, 5][seed]
        case(f'small integer grid #{seed + 1}', train, tests, k, labelled=seed % 3 != 2)

    # 4. Decimal and negative features, labels that look like numbers.
    for seed in range(3):
        train, tests = dataset(rng, 300, 150, 3, -50, 50, 2, ['0', '1', '2'])
        k = [5, 8, 15][seed]
        tests = no_float_ties(train, tests, k, 100)
        case(f'decimal features #{seed + 1}', train, tests, k, decimals=2)

    # 5. Beyond a toy: thousands of rows.
    train, tests = dataset(rng, 2000, 400, 4, 0, 20, 0, ['alpha', 'beta', 'gamma', 'delta', 'epsilon'])
    case('2000 training rows, 400 test rows', train, tests, 7)

    # 6. Empty test file (header only).
    names = 'x,y,label\n'
    (data / 'empty.csv').write_text(names)
    write_csv(data / 'ex-train.csv', ['x', 'y', 'label'], example_train, 0)
    result = run('ex-train.csv', 'empty.csv', 1)
    verdict.check(result.code == 0 and result.stdout.strip() == b'',
                  f'test file with only the header: exit {result.code}, printed {result.text.strip()[:80]!r}; expected nothing, exit 0')

    # 7. Bad k and unreadable files.
    error_case('k = 0', 'ex-train.csv', 'empty.csv', 0)
    error_case('k = -2', 'ex-train.csv', 'empty.csv', -2)
    error_case('k larger than the 4 training rows (5)', 'ex-train.csv', 'empty.csv', 5)
    error_case('k = "three"', 'ex-train.csv', 'empty.csv', 'three')
    error_case('k = 2.5', 'ex-train.csv', 'empty.csv', '2.5')
    error_case('missing test file', 'ex-train.csv', 'nope.csv', 1)

    verdict.finish(f'{counter[0]} classification runs (example, tie rules, integer grids, decimals, '
                   f'2000x400) plus header-only and 6 error cases, compared with an exact k-NN')


if __name__ == '__main__':
    main()
