description: Grouping records by similarity from scratch (k-means): scaling features, several restarts, choosing the number of groups, describing each group in plain words.

# Clustering from scratch (k-means)

- Scale every feature before measuring distances (z-score on the data, or min-max), otherwise
  the feature with the largest numbers decides alone.
- One run of k-means stops at the nearest local optimum, which is often a poor split. Run it
  from several starting points (10 or more, k-means++ seeding, different seeds) and keep the run
  with the lowest within-cluster sum of squared distances. Report that sum.
- When the person does not give the number of groups, try k = 2..8 and pick it from the elbow of
  the sum of squares (or the best silhouette), and say which k and why.
- Describe each group by how its averages differ from the overall average, in the person's
  words ("spend twice the average, last purchase 9 days ago"), not by its index.
- Seed your own generator (`random.Random(seed)`), never the global one, so runs repeat.

## Verified Python example (prints: k 3 sizes [40, 40, 40] sse 12.23)

```python
import random


def scale(rows):
    """z-score per column, so no feature dominates the distances."""
    cols = list(zip(*rows))
    means = [sum(c) / len(c) for c in cols]
    stds = [(sum((v - m) ** 2 for v in c) / len(c)) ** 0.5 or 1.0 for c, m in zip(cols, means)]
    return [[(v - m) / s for v, m, s in zip(r, means, stds)] for r in rows]


def dist2(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b))


def kmeans_once(points, k, rng, iterations=100):
    centers = [rng.choice(points)]
    while len(centers) < k:                      # k-means++: far points are likelier seeds
        weights = [min(dist2(p, c) for c in centers) for p in points]
        centers.append(rng.choices(points, weights=weights)[0])
    for _ in range(iterations):
        labels = [min(range(k), key=lambda j: dist2(p, centers[j])) for p in points]
        moved = False
        for j in range(k):
            members = [p for p, l in zip(points, labels) if l == j]
            if members:
                new = [sum(v) / len(members) for v in zip(*members)]
                moved |= new != centers[j]
                centers[j] = new
        if not moved:
            break
    sse = sum(dist2(p, centers[l]) for p, l in zip(points, labels))
    return sse, labels, centers


def kmeans(points, k, restarts=10, seed=7):
    """Best of several runs: one run often stops at a poor local optimum."""
    rng = random.Random(seed)
    return min((kmeans_once(points, k, rng) for _ in range(restarts)), key=lambda run: run[0])


def choose_k(points, ks=range(2, 9)):
    """Elbow: the k after which adding a group stops cutting the error by much."""
    errors = {k: kmeans(points, k)[0] for k in ks}
    drops = {k: errors[k - 1] - errors[k] for k in ks if k - 1 in errors}
    return max(k for k in drops if drops[k] >= 0.15 * max(drops.values())), errors


if __name__ == '__main__':
    rng = random.Random(1)
    blobs = [(10, 1), (50, 8), (90, 2)]
    rows = [[rng.gauss(a, 3), rng.gauss(b, 1)] for a, b in blobs for _ in range(40)]
    points = scale(rows)
    k, errors = choose_k(points)
    sse, labels, _ = kmeans(points, k)
    sizes = sorted(labels.count(j) for j in range(k))
    print('k', k, 'sizes', sizes, 'sse', round(sse, 2))
```
