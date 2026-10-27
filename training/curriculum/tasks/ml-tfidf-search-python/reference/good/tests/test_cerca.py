import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cerca  # noqa: E402


class Tokenize(unittest.TestCase):
    def test_accents_digits_and_separators(self):
        self.assertEqual(cerca.tokenize("L'unità_2 è OK!"), ['l', 'unità', '2', 'è', 'ok'])

    def test_empty(self):
        self.assertEqual(cerca.tokenize(' ,;- '), [])


class Score(unittest.TestCase):
    DOCS = {'a.txt': 'il gatto dorme sul divano', 'b.txt': 'il cane abbaia al gatto',
            'c.txt': 'il treno parte alle otto'}

    def test_example(self):
        result = [(round(s, 4), n) for s, n in cerca.rank(self.DOCS, 'gatto che dorme')]
        self.assertEqual(result, [(0.6278, 'a.txt'), (0.1944, 'b.txt')])

    def test_identical_document_scores_one(self):
        score, name = cerca.rank({'x.txt': 'mela pera', 'y.txt': 'uva'}, 'mela pera')[0]
        self.assertEqual(name, 'x.txt')
        self.assertTrue(math.isclose(score, 1.0))

    def test_tie_by_name_and_no_match(self):
        docs = {'b.txt': 'sole', 'a.txt': 'sole', 'c.txt': 'luna'}
        self.assertEqual([n for _, n in cerca.rank(docs, 'sole')], ['a.txt', 'b.txt'])
        self.assertEqual(cerca.rank(docs, 'pioggia'), [])


if __name__ == '__main__':
    unittest.main()
