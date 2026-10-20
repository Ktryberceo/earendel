description: A program that learns: fit parameters on training data, measure error on unseen data, beat a naive baseline.

# Learn from data

"Impara dai dati" / "learns from data" means the program FITS parameters on data and uses them.
A fixed formula (a moving average, a hard-coded rule) is not learning. Show the person it works:
train on the first part, measure on the part it did not see, and compare with a naive guess.

## Least squares without numpy (normal equations, Gaussian elimination)

```python
def fit_linear(X, y, ridge=1e-6):
    """Weights w (last one is the bias) minimising sum (x·w - y)^2."""
    rows = [list(x) + [1.0] for x in X]
    n = len(rows[0])
    A = [[sum(r[i] * r[j] for r in rows) + (ridge if i == j else 0.0) for j in range(n)] for i in range(n)]
    b = [sum(r[i] * t for r, t in zip(rows, y)) for i in range(n)]
    for col in range(n):                                   # Gaussian elimination with pivoting
        pivot = max(range(col, n), key=lambda r: abs(A[r][col]))
        A[col], A[pivot], b[col], b[pivot] = A[pivot], A[col], b[pivot], b[col]
        for r in range(col + 1, n):
            f = A[r][col] / A[col][col]
            A[r] = [a - f * c for a, c in zip(A[r], A[col])]
            b[r] -= f * b[col]
    w = [0.0] * n
    for r in range(n - 1, -1, -1):
        w[r] = (b[r] - sum(A[r][c] * w[c] for c in range(r + 1, n))) / A[r][r]
    return w

def predict(w, x):
    return sum(a * b for a, b in zip(w, list(x) + [1.0]))
```

## Windows of past values, chronological split, baseline

```python
def windows(series, k):
    return [(series[i - k:i], series[i]) for i in range(k, len(series))]

def evaluate(series, k=7, train_share=0.8):
    pairs = windows(series, k)
    cut = int(len(pairs) * train_share)                    # time series: never shuffle
    train, test = pairs[:cut], pairs[cut:]
    w = fit_linear([x for x, _ in train], [y for _, y in train])
    mae = sum(abs(predict(w, x) - y) for x, y in test) / len(test)
    naive = sum(abs(x[-1] - y) for x, y in test) / len(test)   # "tomorrow = today"
    tomorrow = predict(w, series[-k:])
    return w, mae, naive, tomorrow

import math, random
random.seed(1)
series, t = [], 10.0
for i in range(365):
    t = 0.7 * t + 0.3 * (15 + 8 * math.sin(i / 58)) + random.gauss(0, 1)
    series.append(t)
w, mae, naive, tomorrow = evaluate(series)
print(f"test MAE {mae:.2f} vs naive {naive:.2f}; tomorrow {tomorrow:.1f}")
assert mae < naive * 1.05
```

## What to print for the person

- The prediction, the error on unseen data (MAE in the data's unit), how many days were used
  to learn and to test, and the naive baseline's error, in the person's language.
- If the model does not beat the baseline, say so plainly instead of hiding it.

## Checks before finish

- Run on a real-looking file (see the skill real-input) and read the printed numbers: is the
  error plausible for the data, is the split chronological, does the baseline appear?
- A test fits on a series with a known linear rule (y = 2·x + 1) and recovers the weights.
