import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import knn  # noqa: E402


class Rules(unittest.TestCase):
    def test_equal_distance_prefers_earlier_training_row(self):
        train = [([1.0], 'b'), ([-1.0], 'a')]
        self.assertEqual(knn.predict(train, [0.0], 1), 'b')

    def test_vote_tie_goes_to_label_of_nearest_neighbour(self):
        train = [([3.0], 'a'), ([1.0], 'b'), ([2.0], 'a'), ([4.0], 'b')]
        self.assertEqual(knn.predict(train, [0.0], 4), 'b')

    def test_majority_wins(self):
        train = [([0.0], 'x'), ([5.0], 'y'), ([6.0], 'y')]
        self.assertEqual(knn.predict(train, [0.0], 3), 'y')

    def test_distance_is_euclidean(self):
        self.assertAlmostEqual(knn.distance([0, 0], [3, 4]), 5.0)


if __name__ == '__main__':
    unittest.main()
