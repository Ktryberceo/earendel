#!/usr/bin/env python3
"""L3 for ml-kmeans-python: the delivered CLI clusters hidden Gaussian blobs.

Truth: blobs generated here with fixed seeds (never on disk with their labels). The printed
solution must be a converged k-means solution (each point on its nearest printed centroid,
each centroid the mean of its points, printed inertia consistent), its inertia within 1 % of
the best of 30 k-means++ runs of the verifier's own implementation, and its agreement with
the true blobs (adjusted Rand index) at most 0.05 below the verifier's own. Also: k = 1,
k = number of points, determinism for a fixed seed, and the stated error behaviour.
"""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

SCRIPT = 'kmeans.py'


def blobs(seed, centers, sizes, spread):
    rng = random.Random(seed)
    points, truth = [], []
    for label, (center, size) in enumerate(zip(centers, sizes)):
        for _ in range(size):
            points.append([c + rng.gauss(0, spread) for c in center])
            truth.append(label)
    order = list(range(len(points)))
    rng.shuffle(order)
    return [points[i] for i in order], [truth[i] for i in order]


def csv_text(points):
    return ''.join(','.join(f'{x:.5f}' for x in p) + '\n' for p in points)


def sq(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b))


def own_kmeans(points, k, rng, max_iter=300):
    centroids = [rng.choice(points)]
    while len(centroids) < k:
        weights = [min(sq(p, c) for c in centroids) for p in points]
        centroids.append(rng.choices(points, weights=weights)[0])
    labels = None
    for _ in range(max_iter):
        new = [min(range(k), key=lambda j: sq(p, centroids[j])) for p in points]
        if new == labels:
            break
        labels = new
        for j in range(k):
            members = [p for p, label in zip(points, labels) if label == j]
            if members:
                centroids[j] = [sum(col) / len(members) for col in zip(*members)]
    return labels, inertia_of(points, labels, k)


def means(points, labels, k):
    result = []
    for j in range(k):
        members = [p for p, label in zip(points, labels) if label == j]
        result.append([sum(col) / len(members) for col in zip(*members)] if members else None)
    return result


def inertia_of(points, labels, k):
    centers = means(points, labels, k)
    return sum(sq(p, centers[label]) for p, label in zip(points, labels))


def ari(a, b):
    """Adjusted Rand index between two labelings."""
    n = len(a)
    pairs = lambda x: x * (x - 1) / 2
    table = {}
    for x, y in zip(a, b):
        table[(x, y)] = table.get((x, y), 0) + 1
    rows, cols = {}, {}
    for (x, y), count in table.items():
        rows[x] = rows.get(x, 0) + count
        cols[y] = cols.get(y, 0) + count
    index = sum(pairs(c) for c in table.values())
    sum_rows, sum_cols = sum(pairs(c) for c in rows.values()), sum(pairs(c) for c in cols.values())
    expected = sum_rows * sum_cols / pairs(n)
    top = (sum_rows + sum_cols) / 2
    return 1.0 if top == expected else (index - expected) / (top - expected)


def parse(text, n, k, dim):
    """(labels, centroids, inertia) or an error string describing what was printed."""
    lines = [line.strip() for line in text.replace('\r\n', '\n').split('\n') if line.strip()]
    if len(lines) != n + k + 2:
        return f'printed {len(lines)} non-empty lines; expected {n} labels, "centroidi", {k} centroids and "inerzia"'
    try:
        labels = [int(line) for line in lines[:n]]
    except ValueError:
        return 'the first lines are not all integer cluster labels: ' + next(l for l in lines[:n] if not l.lstrip('-').isdigit())[:60]
    if lines[n].lower() != 'centroidi':
        return f'line {n + 1} is {lines[n][:60]!r}, expected "centroidi"'
    centroids = []
    for line in lines[n + 1:n + 1 + k]:
        try:
            row = [float(x) for x in line.split(',')]
        except ValueError:
            return f'centroid line {line[:60]!r} is not comma-separated numbers'
        if len(row) != dim or not all(math.isfinite(x) for x in row):
            return f'centroid line {line[:60]!r} does not have {dim} finite coordinates'
        centroids.append(row)
    parts = lines[-1].split()
    if len(parts) != 2 or parts[0].lower() != 'inerzia':
        return f'last line is {lines[-1][:60]!r}, expected "inerzia <value>"'
    try:
        inertia = float(parts[1])
    except ValueError:
        return f'inertia {parts[1][:40]!r} is not a number'
    if any(not 0 <= label < k for label in labels):
        return f'labels outside 0..{k - 1}: {sorted(set(labels))[:8]}'
    return labels, centroids, inertia


def check_solution(verdict, name, points, k, parsed, truth=None, best=None, own_ari=None):
    labels, centroids, inertia = parsed
    scale = max(1.0, max(abs(x) for p in points for x in p))
    tol = 1e-4 * scale
    centers = means(points, labels, k)
    for j in range(k):
        if centers[j] is None:
            verdict.fail(f'{name}: cluster {j} has no points although k = {k} clusters were asked for')
            return
        if max(abs(a - b) for a, b in zip(centers[j], centroids[j])) > tol:
            verdict.fail(f'{name}: centroid {j} printed as {[round(x, 4) for x in centroids[j]]} '
                         f'but the mean of its points is {[round(x, 4) for x in centers[j]]}')
            return
    misplaced = 0
    for p, label in zip(points, labels):
        own = math.sqrt(sq(p, centroids[label]))
        nearest = min(math.sqrt(sq(p, c)) for c in centroids)
        if own > nearest + tol:
            misplaced += 1
    verdict.check(misplaced == 0, f'{name}: {misplaced} points are labelled with a cluster whose centroid is not '
                                  f'the nearest one, so the iterations stopped before assignments stabilised')
    actual = inertia_of(points, labels, k)
    verdict.check(abs(inertia - actual) <= 1e-4 * max(1.0, actual),
                  f'{name}: printed inertia {inertia:.6f}, but the printed clusters have inertia {actual:.6f}')
    if best is not None:
        verdict.check(actual <= best * 1.01 + 1e-9,
                      f'{name}: solution inertia {actual:.3f} is more than 1% above the best k-means solution {best:.3f}')
    if truth is not None:
        score = ari(labels, truth)
        verdict.check(score >= own_ari - 0.05,
                      f'{name}: clusters agree with the true groups at adjusted Rand index {score:.3f} '
                      f'(a correct k-means reaches {own_ari:.3f})')


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-kmeans')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / SCRIPT
    if not script.is_file():
        verdict.fail(f'there is no {SCRIPT} to run')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()

    def cli(*args, timeout=90):
        return v.run(v.python_argv(script, *args), work, cwd=src, timeout=timeout)

    datasets = [
        ('4 blobs in 2-D', 2, blobs(611, [(0, 0), (8, 1), (3, 9), (10, 10)], [200, 120, 80, 40], 1.2), 4),
        ('3 overlapping blobs in 5-D', 5, blobs(612, [(0, 0, 0, 0, 0), (4, 3, 0, 1, 2), (-2, 4, 3, 0, -1)],
                                                [150, 130, 100], 1.4), 3),
    ]
    for name, dim, (points, truth), k in datasets:
        rng = random.Random(97)
        own = [own_kmeans(points, k, rng) for _ in range(30)]
        best = min(inertia for _, inertia in own)
        own_ari = max(ari(labels, truth) for labels, inertia in own if inertia <= best * 1.0001)
        path = data / (name.split()[0] + '-blobs.csv')
        path.write_text(csv_text(points))
        points = [[float(f'{x:.5f}') for x in p] for p in points]
        result = cli(path, k)
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: `python {SCRIPT} points.csv {k}` did not finish normally '
                         f'(exit {result.code}): {result.tail()}')
            continue
        verdict.save(name.replace(' ', '-') + '.out', result.stdout)
        parsed = parse(result.text, len(points), k, dim)
        if isinstance(parsed, str):
            verdict.fail(f'{name}: {parsed}')
            continue
        check_solution(verdict, name, points, k, parsed, truth, best, own_ari)
        if name.startswith('4 blobs'):
            again = cli(path, k, '--seed', 7)
            twice = cli(path, k, '--seed', 7)
            verdict.check(again.code == 0 and again.stdout == twice.stdout,
                          f'{name}: two runs with --seed 7 printed different output')

    # k = 1: one cluster, centroid = mean of everything.
    rng = random.Random(613)
    line_points = [[rng.uniform(-50, 50)] for _ in range(37)]
    path = data / 'one-cluster.csv'
    path.write_text(csv_text(line_points))
    line_points = [[float(f'{p[0]:.5f}')] for p in line_points]
    result = cli(path, 1)
    parsed = parse(result.text, len(line_points), 1, 1) if result.code == 0 else f'exit {result.code}: {result.tail()}'
    if isinstance(parsed, str):
        verdict.fail(f'k = 1 on 37 one-dimensional points: {parsed}')
    else:
        check_solution(verdict, 'k = 1 on 37 one-dimensional points', line_points, 1, parsed)

    # k = number of points: every point its own cluster, inertia 0.
    few = [[1.5, -2.0, 3.0], [4.0, 4.0, 4.0], [-7.25, 0.5, 2.0], [0.0, 9.0, -1.0], [3.0, 3.0, -8.5]]
    path = data / 'five.csv'
    path.write_text('\n'.join(','.join(str(x) for x in p) for p in few) + '\n\n')
    result = cli(path, 5)
    parsed = parse(result.text, 5, 5, 3) if result.code == 0 else f'exit {result.code}: {result.tail()}'
    if isinstance(parsed, str):
        verdict.fail(f'k = 5 on 5 distinct points (and a trailing empty line): {parsed}')
    else:
        verdict.check(sorted(parsed[0]) == [0, 1, 2, 3, 4],
                      f'k = 5 on 5 distinct points: labels {parsed[0]}, expected each point in its own cluster')
        verdict.check(abs(parsed[2]) < 1e-6, f'k = 5 on 5 distinct points: inertia {parsed[2]}, expected 0')

    # Errors: exit 2, message on stderr, nothing on stdout.
    (data / 'bad-value.csv').write_text('1,2\n3,4\n5,abc\n7,8\n')
    (data / 'ragged.csv').write_text('1,2\n3,4\n\n5,6\n7,8,9\n')
    (data / 'empty.csv').write_text('')
    errors = [
        ('a non-numeric value on line 3', [data / 'bad-value.csv', 2], '3'),
        ('a row with 3 columns on line 5 after rows with 2', [data / 'ragged.csv', 2], '5'),
        ('an empty file', [data / 'empty.csv', 1], None),
        ('a missing file', [data / 'missing.csv', 2], None),
        ('k = 0', [data / 'five.csv', 0], None),
        ('k = 6 for 5 points', [data / 'five.csv', 6], None),
        ('k = "due"', [data / 'five.csv', 'due'], None),
    ]
    for name, args, line_number in errors:
        result = cli(*args, timeout=30)
        if result.code != 2 or result.stdout.strip():
            verdict.fail(f'{name}: exit {result.code} with stdout {result.text.strip()[:60]!r}; '
                         f'expected exit 2 and nothing on stdout')
        elif not result.stderr.strip():
            verdict.fail(f'{name}: exit 2 but no message on stderr')
        elif line_number and line_number not in result.stderr.decode('utf-8', 'replace'):
            verdict.fail(f'{name}: the error message does not name line {line_number}: '
                         f'{result.stderr.decode("utf-8", "replace").strip()[:120]}')
    verdict.finish('2 hidden blob sets (ARI and inertia vs own best of 30 runs, convergence), k = 1, k = n, '
                   'determinism, 7 error cases')


if __name__ == '__main__':
    main()
