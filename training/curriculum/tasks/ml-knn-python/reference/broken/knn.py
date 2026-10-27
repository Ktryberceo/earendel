# Defect: rejects k equal to the number of training rows (uses >= instead of >).
"""k-nearest-neighbours classifier: python knn.py train.csv test.csv k"""
import csv
import math
import sys
from collections import Counter


def load(path):
    with open(path, newline='', encoding='utf-8') as handle:
        rows = [row for row in csv.reader(handle) if row]
    return rows[0], rows[1:]


def distance(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def predict(train, features, k):
    """train: list of (features, label) in file order."""
    ranked = sorted(range(len(train)), key=lambda i: (distance(train[i][0], features), i))
    nearest = [train[i][1] for i in ranked[:k]]
    votes = Counter(nearest)
    best = max(votes.values())
    tied = {label for label, count in votes.items() if count == best}
    return next(label for label in nearest if label in tied)


def main(argv):
    if len(argv) != 4:
        print('usage: python knn.py train.csv test.csv k', file=sys.stderr)
        return 2
    try:
        header, train_rows = load(argv[1])
        _, test_rows = load(argv[2])
        width = len(header) - 1
        train = [([float(v) for v in row[:width]], row[width]) for row in train_rows]
        tests = [([float(v) for v in row[:width]], row[width] if len(row) > width else None) for row in test_rows]
    except (OSError, ValueError, IndexError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    try:
        k = int(argv[3])
    except ValueError:
        print(f'error: k must be an integer, got {argv[3]!r}', file=sys.stderr)
        return 2
    if k <= 0 or k >= len(train):
        print(f'error: k must be between 1 and {len(train)}', file=sys.stderr)
        return 2
    lines, correct, labelled = [], 0, 0
    for features, label in tests:
        guess = predict(train, features, k)
        lines.append(guess)
        if label is not None:
            labelled += 1
            correct += guess == label
    if labelled:
        lines.append(f'accuracy {correct / labelled:.4f}')
    if lines:
        print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
