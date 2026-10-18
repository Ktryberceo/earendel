#!/usr/bin/env python3
"""L3 for ml-pca-rust: the delivered CLI computes principal components of hidden data.

Truth: data generated here with fixed seeds along a random orthonormal basis with a known
spectrum (standard deviations 6, 3.5, 2, 1.2, 0.6, 0.3) and large column offsets; the verifier
diagonalises the sample covariance itself with the cyclic Jacobi method. Each printed component
must have |cosine| >= 0.999 with the true eigenvector, unit norm, the stated sign convention, and
an explained-variance ratio within 0.002 of the truth (ratios are of the full trace, so k < d is
checked too). Plus a 2-row edge case and the stated error behaviour.
"""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v


def orthonormal_basis(rng, d):
    basis = []
    while len(basis) < d:
        w = [rng.gauss(0, 1) for _ in range(d)]
        for b in basis:
            dot = sum(x * y for x, y in zip(w, b))
            w = [x - dot * y for x, y in zip(w, b)]
        length = math.sqrt(sum(x * x for x in w))
        if length > 1e-6:
            basis.append([x / length for x in w])
    return basis


def householder_basis(w):
    """Columns of I - 2 w w^T / |w|^2: each has its largest coordinate opposite in sign to most others,
    so a power iteration started from a positive vector lands on the negative of the convention."""
    norm2 = sum(x * x for x in w)
    return [[float(i == j) - 2 * w[i] * w[j] / norm2 for j in range(len(w))] for i in range(len(w))]


def make_data(seed, n, stds, offsets, basis=None):
    rng = random.Random(seed)
    basis = basis or orthonormal_basis(rng, len(stds))
    rows = []
    for _ in range(n):
        coefficients = [rng.gauss(0, s) for s in stds]
        rows.append([round(o + sum(c * b[j] for c, b in zip(coefficients, basis)), 6)
                     for j, o in enumerate(offsets)])
    return rows


def covariance(rows):
    n, d = len(rows), len(rows[0])
    means = [sum(r[j] for r in rows) / n for j in range(d)]
    x = [[r[j] - means[j] for j in range(d)] for r in rows]
    return [[sum(r[i] * r[j] for r in x) / (n - 1) for j in range(d)] for i in range(d)]


def jacobi(a):
    """Eigenvalues and eigenvectors (columns sorted by decreasing eigenvalue) of a symmetric matrix."""
    d = len(a)
    a = [row[:] for row in a]
    vecs = [[float(i == j) for j in range(d)] for i in range(d)]
    for _ in range(100):
        off = sum(a[i][j] ** 2 for i in range(d) for j in range(d) if i != j)
        if off < 1e-30:
            break
        for p in range(d):
            for q in range(p + 1, d):
                if abs(a[p][q]) < 1e-300:
                    continue
                theta = (a[q][q] - a[p][p]) / (2 * a[p][q])
                t = (1 if theta >= 0 else -1) / (abs(theta) + math.sqrt(theta * theta + 1))
                c = 1 / math.sqrt(t * t + 1)
                s = t * c
                for k in range(d):
                    akp, akq = a[k][p], a[k][q]
                    a[k][p], a[k][q] = c * akp - s * akq, s * akp + c * akq
                for k in range(d):
                    apk, aqk = a[p][k], a[q][k]
                    a[p][k], a[q][k] = c * apk - s * aqk, s * apk + c * aqk
                for k in range(d):
                    vkp, vkq = vecs[k][p], vecs[k][q]
                    vecs[k][p], vecs[k][q] = c * vkp - s * vkq, s * vkp + c * vkq
    pairs = sorted(((a[i][i], [vecs[k][i] for k in range(d)]) for i in range(d)), key=lambda e: -e[0])
    return [p[0] for p in pairs], [p[1] for p in pairs]


def parse(text, k, d):
    lines = [line.strip() for line in text.replace('\r\n', '\n').split('\n') if line.strip()]
    if len(lines) != k:
        return f'printed {len(lines)} lines for k = {k}'
    result = []
    for i, line in enumerate(lines, start=1):
        parts = line.split()
        if len(parts) != 3 or parts[0] != f'PC{i}':
            return f'line {i} is {line[:70]!r}, expected "PC{i} <rapporto> <c1>,...,<c{d}>"'
        try:
            ratio = float(parts[1])
            vector = [float(x) for x in parts[2].split(',')]
        except ValueError:
            return f'line {i} {line[:70]!r} has a value that is not a number'
        if len(vector) != d or not all(math.isfinite(x) for x in vector + [ratio]):
            return f'line {i} does not have {d} finite coordinates and a finite ratio: {line[:70]!r}'
        result.append((ratio, vector))
    return result


def check(verdict, name, rows, k, components):
    d = len(rows[0])
    values, vectors = jacobi(covariance(rows))
    trace = sum(values)
    for i, (ratio, vector) in enumerate(components):
        label = f'{name}, PC{i + 1}'
        length = math.sqrt(sum(x * x for x in vector))
        if abs(length - 1) > 1e-4:
            verdict.fail(f'{label}: vector has norm {length:.6f}, not 1')
            continue
        cosine = abs(sum(x * y for x, y in zip(vector, vectors[i]))) / length
        if cosine < 0.999:
            verdict.fail(f'{label}: direction {[round(x, 3) for x in vector]} is off the true principal axis '
                         f'{[round(x, 3) for x in vectors[i]]} (|cosine| {cosine:.4f})')
            continue
        biggest = max(range(d), key=lambda j: (abs(vector[j]) - 1e-6 * j))
        verdict.check(vector[biggest] > 0, f'{label}: the coordinate of largest absolute value is negative '
                                           f'({vector[biggest]}); the sign convention makes it positive')
        truth = values[i] / trace
        verdict.check(abs(ratio - truth) <= 0.002, f'{label}: explained variance ratio {ratio:.6f}; the data give '
                                                   f'{truth:.6f}')


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-pca')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    data = work / 'data'
    data.mkdir()

    def cli(*args):
        return v.run([str(binary), *map(str, args)], work, exec_allow=[binary], timeout=60)

    stds = [6.0, 3.5, 2.0, 1.2, 0.6, 0.3]
    rows = make_data(5150, 1500, stds, [1000.0, -500.0, 250.0, 80.0, -3000.0, 42.0])
    path = data / 'misure.csv'
    path.write_text('\n'.join(','.join(repr(x) for x in r) for r in rows) + '\n')
    for k in (3, 6):
        name = f'1500 rows x 6 columns with offsets up to 3000, k = {k}'
        result = cli(path, k)
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: did not finish normally (exit {result.code}): {result.tail()}')
            continue
        verdict.save(f'pca-k{k}.out', result.stdout)
        parsed = parse(result.text, k, 6)
        if isinstance(parsed, str):
            verdict.fail(f'{name}: {parsed}')
            continue
        check(verdict, name, rows, k, parsed)

    small = make_data(5151, 400, [2.5, 1.0, 0.4], [10.0, 20.0, -5.0])
    path = data / 'tre.csv'
    path.write_text('\n'.join(','.join(repr(x) for x in r) for r in small) + '\n\n')
    result = cli(path, 2)
    parsed = parse(result.text, 2, 3) if result.code == 0 else f'exit {result.code}: {result.tail()}'
    if isinstance(parsed, str):
        verdict.fail(f'400 rows x 3 columns, k = 2: {parsed}')
    else:
        check(verdict, '400 rows x 3 columns, k = 2', small, 2, parsed)

    mixed = make_data(5152, 800, [4.0, 2.0, 1.0, 0.5], [3.0, -7.0, 11.0, 0.5], householder_basis([1.0, 1.1, 1.2, 1.3]))
    path = data / 'segni.csv'
    path.write_text('\n'.join(','.join(repr(x) for x in r) for r in mixed) + '\n')
    result = cli(path, 4)
    parsed = parse(result.text, 4, 4) if result.code == 0 else f'exit {result.code}: {result.tail()}'
    if isinstance(parsed, str):
        verdict.fail(f'800 rows x 4 columns with mixed-sign axes, k = 4: {parsed}')
    else:
        check(verdict, '800 rows x 4 columns with mixed-sign axes, k = 4', mixed, 4, parsed)

    path = data / 'due-righe.csv'
    path.write_text('1,2\n3,8\n')
    result = cli(path, 1)
    parsed = parse(result.text, 1, 2) if result.code == 0 else f'exit {result.code}: {result.tail()}'
    if isinstance(parsed, str):
        verdict.fail(f'2 rows (1,2 and 3,8), k = 1: {parsed}')
    else:
        ratio, vector = parsed[0]
        expected = [2 / math.sqrt(40), 6 / math.sqrt(40)]
        verdict.check(abs(ratio - 1) < 1e-5 and max(abs(a - b) for a, b in zip(vector, expected)) < 1e-5,
                      f'2 rows (1,2 and 3,8), k = 1: printed ratio {ratio} and {vector}; expected 1.000000 and '
                      f'{[round(x, 6) for x in expected]}')

    (data / 'bad.csv').write_text('1,2\n3,x\n')
    (data / 'ragged.csv').write_text('1,2,3\n4,5\n')
    (data / 'one.csv').write_text('1,2,3\n')
    errors = [('a missing file', [data / 'missing.csv', 1]), ('a non-numeric value', [data / 'bad.csv', 1]),
              ('rows of different length', [data / 'ragged.csv', 1]), ('a single row', [data / 'one.csv', 1]),
              ('k = 0', [data / 'tre.csv', 0]), ('k = 4 with 3 columns', [data / 'tre.csv', 4]),
              ('k = "due"', [data / 'tre.csv', 'due']), ('no k', [data / 'tre.csv'])]
    for name, args in errors:
        result = cli(*args)
        verdict.check(result.code == 2 and result.stderr.strip(),
                      f'{name}: exit {result.code}, stderr {result.tail(80)!r}; expected a message on stderr and exit 2')
    verdict.finish('hidden 6-D data with known spectrum (k = 3, 6), 3-D data (k = 2) and mixed-sign 4-D axes vs own Jacobi '
                   'eigendecomposition; 2-row case; 8 error cases')


if __name__ == '__main__':
    main()
