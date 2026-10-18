# Deliberately broken: stopping rule compares the label list with itself (aliasing), so Lloyd stops after one assignment.
"""k-means with k-means++ initialisation and restarts, standard library only."""
import argparse
import random
import sys

RESTARTS = 10


class InputError(Exception):
    pass


def read_points(path):
    try:
        with open(path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
    except OSError as error:
        raise InputError(f'cannot read {path}: {error.strerror}')
    points, width = [], None
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = [float(value) for value in line.split(',')]
        except ValueError:
            raise InputError(f'line {number}: non-numeric value')
        if width is None:
            width = len(row)
        elif len(row) != width:
            raise InputError(f'line {number}: {len(row)} columns, expected {width}')
        points.append(row)
    if not points:
        raise InputError(f'{path} contains no points')
    return points


def sq_dist(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b))


def kmeans_pp(points, k, rng):
    centroids = [list(rng.choice(points))]
    nearest = [sq_dist(p, centroids[0]) for p in points]
    while len(centroids) < k:
        total = sum(nearest)
        if total <= 0:
            choice = rng.randrange(len(points))
        else:
            target, acc, choice = rng.random() * total, 0.0, len(points) - 1
            for index, weight in enumerate(nearest):
                acc += weight
                if acc >= target and weight > 0:
                    choice = index
                    break
        centroids.append(list(points[choice]))
        nearest = [min(d, sq_dist(p, centroids[-1])) for d, p in zip(nearest, points)]
    return centroids


def assign(points, centroids, labels):
    for i, p in enumerate(points):
        best, best_d = 0, None
        for j, c in enumerate(centroids):
            d = sq_dist(p, c)
            if best_d is None or d < best_d:
                best, best_d = j, d
        labels[i] = best
    return labels


def update(points, labels, centroids):
    k, dim = len(centroids), len(points[0])
    sums = [[0.0] * dim for _ in range(k)]
    counts = [0] * k
    for p, label in zip(points, labels):
        counts[label] += 1
        for i, value in enumerate(p):
            sums[label][i] += value
    new = []
    for j in range(k):
        new.append([s / counts[j] for s in sums[j]] if counts[j] else None)
    for j in range(k):
        if new[j] is None:
            far = max(range(len(points)),
                      key=lambda i: sq_dist(points[i], new[labels[i]] or centroids[labels[i]]))
            new[j] = list(points[far])
    return new


def lloyd(points, k, rng, max_iter):
    centroids = kmeans_pp(points, k, rng)
    labels = [-1] * len(points)
    for _ in range(max_iter):
        previous = labels
        labels = assign(points, centroids, labels)
        if labels == previous:
            break
        centroids = update(points, labels, centroids)
    inertia = sum(sq_dist(p, centroids[label]) for p, label in zip(points, labels))
    return labels, centroids, inertia


def kmeans(points, k, seed, max_iter):
    rng = random.Random(seed)
    best = None
    for _ in range(RESTARTS):
        result = lloyd(points, k, rng, max_iter)
        if best is None or result[2] < best[2]:
            best = result
    return best


def main(argv=None):
    parser = argparse.ArgumentParser(description='k-means clustering of a CSV file')
    parser.add_argument('file')
    parser.add_argument('k')
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--max-iter', type=int, default=300)
    args = parser.parse_args(argv)
    try:
        points = read_points(args.file)
        try:
            k = int(args.k)
        except ValueError:
            raise InputError(f'k must be an integer, got {args.k!r}')
        if not 1 <= k <= len(points):
            raise InputError(f'k must be between 1 and {len(points)}, got {k}')
        if args.max_iter < 1:
            raise InputError('--max-iter must be at least 1')
    except InputError as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    labels, centroids, inertia = kmeans(points, k, args.seed, args.max_iter)
    out = [str(label) for label in labels]
    out.append('centroidi')
    out += [','.join(f'{value:.6f}' for value in c) for c in centroids]
    out.append(f'inerzia {inertia:.6f}')
    sys.stdout.write('\n'.join(out) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
