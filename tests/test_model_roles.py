"""Hardware-aware role choice (scripts/model_roles.py, Hermes Agent P3 adapted)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import model_roles  # noqa: E402

GIB = 1024 ** 3


class Roles(unittest.TestCase):
    def test_64_gb_keeps_todays_measured_models(self):
        got = model_roles.recommend(64 * GIB)
        self.assertEqual(got['gpu_budget_gib'], 48.0)
        self.assertEqual(got['roles'], {'light': 'qwen3.5:9b', 'medium': 'qwen3.8:27b',
                                        'heavy': 'qwen3.6:35b-coding'})

    def test_128_gb_never_picks_a_model_earendel_cannot_ship(self):
        got = model_roles.recommend(128 * GIB)
        self.assertEqual(got['gpu_budget_gib'], 96.0)
        self.assertEqual(got['roles']['heavy'], 'qwen3.6:35b-coding')
        flash = [r for r in got['rejected'] if 'Flash-Next' in r['tag']]
        self.assertEqual(len(flash), 1)
        self.assertIn('licence', flash[0]['why'])

    def test_unmeasured_candidates_are_never_chosen(self):
        got = model_roles.recommend(128 * GIB)
        why = {r['tag']: r['why'] for r in got['rejected']}
        self.assertIn('not measured', why['gpt-oss:120b'])
        self.assertIn('not measured', why['flint:40b-a2b-q4_1'])

    def test_explicit_wired_limit_wins_over_the_default_share(self):
        self.assertEqual(model_roles.recommend(64 * GIB, wired_limit_mb=56 * 1024)['gpu_budget_gib'], 56.0)

    def test_a_small_mac_keeps_light_only(self):
        got = model_roles.recommend(36 * GIB)
        self.assertEqual(got['roles'], {'light': 'qwen3.5:9b', 'medium': None, 'heavy': None})
        self.assertTrue(all('free beside Light' in r['why'] for r in got['rejected']
                            if r['tag'] in ('qwen3.8:27b', 'qwen3.6:35b-coding')))

    def test_a_ranked_candidate_must_still_clear_the_speed_floor(self):
        slow = dict(model_roles.CATALOG[5], rank=-1, tok_s={64: 5})
        catalog = model_roles.CATALOG[:5] + [slow] + model_roles.CATALOG[6:]
        original, model_roles.CATALOG = model_roles.CATALOG, catalog
        try:
            got = model_roles.recommend(64 * GIB)
        finally:
            model_roles.CATALOG = original
        self.assertEqual(got['roles']['medium'], 'qwen3.8:27b')
        self.assertIn({'role': 'medium', 'tag': slow['tag'], 'why': 'slower than 8 tok/s or unmeasured here'},
                      got['rejected'])


if __name__ == '__main__':
    unittest.main()
