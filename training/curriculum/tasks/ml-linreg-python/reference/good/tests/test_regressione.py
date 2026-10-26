import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import regressione as r  # noqa: E402


def fit(rows, targets):
    means, stds = r.standardizer(rows)
    w = r.gradient_descent([r.standardize(x, means, stds) for x in rows], targets)
    return lambda x: r.predict(w, r.standardize(x, means, stds))


class RegressioneTest(unittest.TestCase):
    def test_exact_line(self):
        model = fit([[x] for x in range(10)], [2 * x + 1 for x in range(10)])
        self.assertAlmostEqual(model([20]), 41, places=6)

    def test_features_on_very_different_scales(self):
        rng = random.Random(1)
        rows = [[rng.uniform(0, 5000), rng.uniform(0, 0.01)] for _ in range(200)]
        targets = [3 + 0.002 * a - 400 * b for a, b in rows]
        model = fit(rows, targets)
        self.assertAlmostEqual(model([2500, 0.005]), 3 + 5 - 2, places=6)

    def test_constant_column(self):
        rows = [[x, 7.0] for x in range(8)]
        model = fit(rows, [5 - x for x in range(8)])
        self.assertAlmostEqual(model([10, 7.0]), -5, places=6)

    def test_bad_row_is_rejected(self):
        path = Path(__file__).with_name('_bad.csv')
        path.write_text('a,y\n1,2\n3\n')
        try:
            with self.assertRaises(r.DataError):
                r.read_csv(str(path))
        finally:
            path.unlink()


if __name__ == '__main__':
    unittest.main()
