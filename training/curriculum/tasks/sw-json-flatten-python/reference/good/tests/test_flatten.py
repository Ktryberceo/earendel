import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flatten import leaves  # noqa: E402


class FlattenTest(unittest.TestCase):
    def test_nested_lists(self):
        self.assertEqual(leaves({'a': [[1, 2], {'b': 'x'}]}),
                         [('a[0][0]', '1'), ('a[0][1]', '2'), ('a[1].b', '"x"')])

    def test_top_level_list_and_scalar(self):
        self.assertEqual(leaves([True, None]), [('[0]', 'true'), ('[1]', 'null')])
        self.assertEqual(leaves(42), [('', '42')])

    def test_keys_needing_brackets(self):
        self.assertEqual(leaves({'a': {'x.y': 1, '': 2, 'q"': 3, 'ok key': 4}}),
                         [('a.ok key', '4'), ('a[""]', '2'), ('a["q\\""]', '3'), ('a["x.y"]', '1')])

    def test_empty_containers(self):
        self.assertEqual(leaves({'a': {}, 'b': []}), [('a', '{}'), ('b', '[]')])
        self.assertEqual(leaves({}), [('', '{}')])

    def test_sorting_is_textual(self):
        paths = [p for p, _ in leaves({'a': list(range(11))})]
        self.assertEqual(paths[:3], ['a[0]', 'a[10]', 'a[1]'])

    def test_unicode_kept(self):
        self.assertEqual(leaves({'città': 'perché'}), [('città', '"perché"')])


if __name__ == '__main__':
    unittest.main()
