# DEFECT: test features are standardized with the test set's own mean and std instead of the training ones.
"""Regressione lineare multipla con discesa del gradiente a batch su feature standardizzate.

Uso: python regressione.py train.csv test.csv
"""
import csv
import math
import sys


class DataError(Exception):
    pass


def read_csv(path, columns=None):
    """(header, rows of floats). `columns`: required number of columns, or None to take the header's."""
    try:
        with open(path, newline='', encoding='utf-8') as handle:
            lines = [row for row in csv.reader(handle) if any(cell.strip() for cell in row)]
    except OSError as error:
        raise DataError(f'impossibile leggere {path}: {error.strerror}')
    if not lines:
        raise DataError(f'{path} è vuoto')
    header = lines[0]
    if columns is not None and len(header) != columns:
        raise DataError(f'{path}: l\'intestazione ha {len(header)} colonne, attese {columns}')
    rows = []
    for number, row in enumerate(lines[1:], start=2):
        if len(row) != len(header):
            raise DataError(f'{path}, riga {number}: {len(row)} colonne invece di {len(header)}')
        try:
            values = [float(cell) for cell in row]
        except ValueError:
            raise DataError(f'{path}, riga {number}: valore non numerico')
        if not all(math.isfinite(x) for x in values):
            raise DataError(f'{path}, riga {number}: valore non finito')
        rows.append(values)
    return header, rows


def standardizer(rows):
    """Mean and standard deviation of each column (std 0 marks a constant column)."""
    n = len(rows)
    means = [sum(col) / n for col in zip(*rows)]
    stds = [math.sqrt(sum((x - m) ** 2 for x in col) / n) for col, m in zip(zip(*rows), means)]
    return means, stds


def standardize(row, means, stds):
    return [(x - m) / s if s > 0 else 0.0 for x, m, s in zip(row, means, stds)]


def gradient_descent(features, targets, tolerance=1e-12, max_iterations=200000):
    """Weights [w0, w1..wn] minimising the mean squared error by full-batch gradient descent.

    The gradient of MSE/2 is G·w - b with G = XᵀX/n and b = Xᵀy/n (X with a leading 1 column):
    both are computed once, so every iteration is the exact batch gradient at O(d²) cost.
    """
    n = len(features)
    X = [[1.0] + row for row in features]
    d = len(X[0])
    G = [[sum(r[i] * r[j] for r in X) / n for j in range(d)] for i in range(d)]
    b = [sum(r[i] * y for r, y in zip(X, targets)) / n for i in range(d)]
    rate = 1.0 / sum(G[i][i] for i in range(d))  # trace ≥ largest eigenvalue: always stable
    w = [0.0] * d
    scale = max(1.0, max(abs(x) for x in b))
    for _ in range(max_iterations):
        grad = [sum(G[i][j] * w[j] for j in range(d)) - b[i] for i in range(d)]
        if max(abs(g) for g in grad) < tolerance * scale:
            break
        w = [wi - rate * gi for wi, gi in zip(w, grad)]
    return w


def predict(w, row):
    return w[0] + sum(wi * x for wi, x in zip(w[1:], row))


def run(train_path, test_path):
    header, train = read_csv(train_path)
    if len(header) < 2:
        raise DataError(f'{train_path}: servono almeno una feature e il valore da prevedere')
    if not train:
        raise DataError(f'{train_path}: nessuna riga di dati')
    _, test = read_csv(test_path, columns=len(header) - 1)
    features = [row[:-1] for row in train]
    targets = [row[-1] for row in train]
    means, stds = standardizer(features)
    z_train = [standardize(row, means, stds) for row in features]
    w = gradient_descent(z_train, targets)
    test_means, test_stds = standardizer(test) if test else (means, stds)
    out = [f'{predict(w, standardize(row, test_means, test_stds)):.6f}' for row in test]
    rmse = math.sqrt(sum((predict(w, z) - y) ** 2 for z, y in zip(z_train, targets)) / len(targets))
    out.append(f'rmse_train {rmse:.6f}')
    return out


def main(argv):
    if len(argv) != 3:
        print('uso: python regressione.py train.csv test.csv', file=sys.stderr)
        return 1
    try:
        lines = run(argv[1], argv[2])
    except DataError as error:
        print(f'errore: {error}', file=sys.stderr)
        return 1
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
