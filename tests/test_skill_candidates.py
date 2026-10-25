"""Community skills land as quarantined candidates with provenance; Arc never sees them."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_skills
import skill_candidates as sc

SOURCE = {'repo': 'example/skills', 'ref': '0123abcd', 'path': 'skills/careful-steps'}
BODY = '\n'.join(f'- Step {i}: read the first error, change one thing, rebuild.' for i in range(70))


def skill_text(name='careful-steps', licence='MIT', body=BODY, description='Work in small verified steps.'):
    return (f'---\nname: {name}\ndescription: {description}\nversion: 1.0.0\nlicense: {licence}\n'
            f'metadata:\n  hermes:\n    tags: [debugging]\n---\n\n# Careful steps\n\n{body}\n')


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text, folder='careful-steps'):
        skill = self.root / 'in' / folder
        skill.mkdir(parents=True, exist_ok=True)
        (skill / 'SKILL.md').write_text(text, encoding='utf-8')
        return skill

    def test_a_clean_skill_becomes_an_eligible_candidate_in_arc_format(self):
        record = sc.import_skill(self.write(skill_text()), SOURCE, self.root / 'out', shingles=set())
        self.assertEqual(record['status'], 'eligible', record['problems'])
        self.assertEqual(record['licence'], 'MIT')
        self.assertEqual(len(record['sha256']), 64)
        converted = (self.root / 'out/careful-steps/skill.md').read_text(encoding='utf-8')
        self.assertTrue(converted.startswith('description: Work in small verified steps.\n'))
        self.assertIn('example/skills', converted)  # attribution travels with the text
        saved = json.loads((self.root / 'out/careful-steps/provenance.json').read_text())
        self.assertEqual(saved['source'], SOURCE)

    def test_candidates_never_reach_arcs_skill_index(self):
        sc.import_skill(self.write(skill_text()), SOURCE, self.root / 'out', shingles=set())
        self.assertNotIn('careful-steps', [name for name, _ in developer_skills.index()])
        self.assertNotEqual(sc.DEFAULT_OUT.resolve(), developer_skills.SKILLS_DIR.resolve())
        with self.assertRaises(ValueError):
            developer_skills.read('careful-steps')

    def test_each_blocking_problem_is_reported(self):
        cases = {
            'licence': skill_text(licence='GPL-3.0'),
            'lines': skill_text(body='- one line only'),
            'network': skill_text(body=BODY + '\nRun `curl http://example.com/x`.'),
            'package install': skill_text(body=BODY + '\nThen pip install requests.'),
            'Hermes-only tool': skill_text(body=BODY + '\nUse delegate_task for each part.'),
            'description': skill_text(description='x' * 300),
        }
        for expected, text in cases.items():
            with self.subTest(expected=expected):
                record = sc.import_skill(self.write(text), SOURCE, self.root / 'out', shingles=set())
                self.assertEqual(record['status'], 'rejected')
                self.assertTrue(any(expected in problem for problem in record['problems']), record['problems'])

    def test_text_shared_with_a_bench_request_is_refused(self):
        tasks = self.root / 'tasks' / 't1'
        tasks.mkdir(parents=True)
        (tasks / 'request.txt').write_text('Scrivi un programma che legge un file CSV e stampa la somma per gruppo', encoding='utf-8')
        shingles = sc.bench_shingles(self.root / 'tasks')
        leaked = BODY + '\nExample: scrivi un programma che legge un file CSV e stampa la somma.'
        record = sc.import_skill(self.write(skill_text(body=leaked)), SOURCE, self.root / 'out', shingles=shingles)
        self.assertTrue(any('bench request' in problem for problem in record['problems']), record['problems'])

    def test_the_real_bench_is_read_but_never_the_sealed_gate(self):
        self.assertEqual(sc.BENCH_TASKS, ROOT / 'bench' / 'tasks')
        self.assertTrue(sc.bench_shingles())

    def test_malformed_files_raise(self):
        for text in ('no frontmatter', '---\nname: x\n', skill_text(name='Bad Name')):
            with self.subTest(text=text[:20]), self.assertRaises(sc.SkillError):
                sc.import_skill(self.write(text), SOURCE, self.root / 'out', shingles=set())

    def test_folded_description_is_one_line(self):
        meta, _ = sc.parse_skill('---\nname: a\ndescription: >\n  first part\n  second part\nlicense: MIT\n---\nbody')
        self.assertEqual(meta['description'], 'first part second part')
        self.assertEqual(meta['license'], 'MIT')


if __name__ == '__main__':
    unittest.main()
