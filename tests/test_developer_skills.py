"""Arc's consultable skills: the index covers every file, read() accepts only exact names."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_skills as skills

FILES = sorted((ROOT / 'scripts' / 'developer-skills').glob('*.md'))


class SkillIndexTests(unittest.TestCase):
    def test_index_lists_every_file(self):
        self.assertTrue(FILES)
        self.assertEqual([name for name, _ in skills.index()], [path.stem for path in FILES])

    def test_every_file_starts_with_a_description(self):
        for path in FILES:
            with self.subTest(skill=path.stem):
                first = path.read_text(encoding='utf-8').split('\n', 1)[0]
                self.assertTrue(first.startswith('description: '), first)
                self.assertGreater(len(first[len('description: '):].strip()), 20)
        for name, description in skills.index():
            self.assertNotIn('\n', description)
            self.assertFalse(description.startswith('description'), name)

    def test_files_stay_short_enough_to_read_in_one_call(self):
        for path in FILES:
            with self.subTest(skill=path.stem):
                lines = path.read_text(encoding='utf-8').count('\n') + 1
                self.assertLessEqual(lines, 151)
                self.assertGreaterEqual(lines, 60)


class SkillReadTests(unittest.TestCase):
    def test_read_returns_the_file_text(self):
        for path in FILES:
            self.assertEqual(skills.read(path.stem), path.read_text(encoding='utf-8'))

    def test_read_rejects_unknown_names_and_path_tricks(self):
        tricks = ['no-such-skill', '', '../AGENTS', '../../AGENTS.md', 'debugging/../debugging',
                  '/etc/passwd', 'debugging.md', 'DEBUGGING', ' debugging', 'debugging\x00',
                  '..', '.', '~', 'developer-skills/debugging', None, 3, ['debugging']]
        for name in tricks:
            with self.subTest(name=name), self.assertRaises(ValueError):
                skills.read(name)

    def test_unknown_name_error_lists_the_available_skills(self):
        with self.assertRaises(ValueError) as ctx:
            skills.read('nope')
        self.assertIn('debugging', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
