"""EAR-102 literal category provenance, separate from model semantic evaluation."""
import copy
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import frontend_prototype as frontend


DESIGN = {'version': 1, 'title': 'Officina', 'description': 'Catalogo locale di attrezzi.',
          'layout': 'catalog', 'accent': 'teal', 'items': [
              {'title': 'Trapano', 'description': 'Foratura.', 'tag': 'Model-A'},
              {'title': 'Sega', 'description': 'Taglio.', 'tag': 'Model-B'},
              {'title': 'Morsa', 'description': 'Serraggio.', 'tag': 'Model-C'}]}


def render(brief, design=None):
    contract = frontend.frontend_prototype({'user_message':
        'Crea un prototipo frontend con questo brief:\n```text\n' + brief + '\n```'})
    payload = frontend.render_prototype(json.dumps(DESIGN if design is None else design, ensure_ascii=False), contract)
    embedded = re.search(r'<script id="earendel-prototype" type="application/json">(.*?)</script>',
                         payload.decode('utf-8'), re.S).group(1)
    return json.loads(embedded)['spec'], payload, contract


class CategoryBinding(unittest.TestCase):
    def test_exact_item_groups_bind_literal_source_categories(self):
        value, payload, contract = render('Trapano e Sega nella categoria Elettrici, Morsa nella categoria Manuali.')
        self.assertEqual([item['tag'] for item in value['items']], ['Elettrici', 'Elettrici', 'Manuali'])
        self.assertEqual([item['title'] for item in value['items']], ['Trapano', 'Sega', 'Morsa'])
        self.assertTrue(frontend.verify_prototype(payload, contract))
        self.assertEqual(payload, frontend.render_prototype(value, contract))
        self.assertEqual([item['tag'] for item in DESIGN['items']], ['Model-A', 'Model-B', 'Model-C'])

    def test_model_spelling_expansions_and_different_names_are_not_repaired(self):
        for title in ('Trapano professionale', 'trapano', 'Trápano', 'Trapanò', 'Trapano2', 'Avvitatore'):
            design = copy.deepcopy(DESIGN)
            design['items'][0]['title'] = title
            value, payload, contract = render('Trapano nella categoria Elettrici.', design)
            with self.subTest(model_title=title):
                self.assertEqual(value['items'][0]['tag'], 'Model-A')
                self.assertEqual(value['items'][0]['title'], title)
                self.assertTrue(frontend.verify_prototype(payload, contract))

    def test_source_extended_names_do_not_bind_different_short_item(self):
        for source_title in ('Trapano professionale', 'Trapano 2', 'Super Trapano', 'Trapano-kit'):
            value, _, _ = render(source_title + ' nella categoria Elettrici.')
            with self.subTest(source_title=source_title):
                self.assertEqual(value['items'][0]['tag'], 'Model-A')

    def test_conflicting_declarations_keep_model_category(self):
        value, payload, contract = render(
            'Trapano nella categoria Elettrici, Trapano nella categoria Manuali, Morsa nella categoria Precisione.')
        self.assertEqual([item['tag'] for item in value['items']], ['Model-A', 'Model-B', 'Precisione'])
        self.assertTrue(frontend.verify_prototype(payload, contract))
        # Repeated identical declarations are consistent, not a conflict.
        value, _, _ = render('Trapano nella categoria Elettrici, Trapano nella categoria Elettrici.')
        self.assertEqual(value['items'][0]['tag'], 'Elettrici')

    def test_negated_clauses_are_not_category_assignments(self):
        for brief in ('Non mettere Trapano nella categoria Elettrici.',
                      'Trapano non nella categoria Elettrici.',
                      'Do not put Trapano in the category Elettrici.',
                      'Trapano not in the category Elettrici.'):
            value, _, _ = render(brief)
            with self.subTest(brief=brief):
                self.assertEqual(value['items'][0]['tag'], 'Model-A')
        value, _, _ = render('Non mettere Trapano nella categoria Elettrici, Trapano nella categoria Manuali.')
        self.assertEqual(value['items'][0]['tag'], 'Manuali')

    def test_quoted_categories_preserve_case_accents_and_symbols(self):
        value, payload, contract = render(
            'Trapano nella categoria "Utensili & manualità", Sega nella categoria “TAGLIO”, Morsa nella categoria "Precisione".')
        self.assertEqual([item['tag'] for item in value['items']], ['Utensili & manualità', 'TAGLIO', 'Precisione'])
        self.assertIn('Utensili &amp; manualità', payload.decode('utf-8'))
        self.assertTrue(frontend.verify_prototype(payload, contract))
        value, _, _ = render('Trapano in the category "Power tools".')
        self.assertEqual(value['items'][0]['tag'], 'Power tools')

    def test_invalid_category_length_is_not_bound(self):
        value, _, _ = render('Trapano nella categoria ' + 'X' * 41 + '.')
        self.assertEqual(value['items'][0]['tag'], 'Model-A')
        value, _, _ = render('Trapano nella categoria "' + 'X' * 40 + '".')
        self.assertEqual(value['items'][0]['tag'], 'X' * 40)

    def test_non_catalog_layouts_remain_model_data(self):
        designs = [
            {'version': 1, 'title': 'Modulo', 'description': 'Prova locale.', 'layout': 'form',
             'accent': 'indigo', 'items': [{'label': 'Trapano', 'type': 'text', 'required': False}]},
            {'version': 1, 'title': 'FAQ', 'description': 'Domande locali.', 'layout': 'faq',
             'accent': 'rose', 'items': [{'question': 'Trapano', 'answer': 'Risposta originale.'}]},
        ]
        for design in designs:
            value, payload, contract = render('Trapano nella categoria Elettrici.', design)
            with self.subTest(layout=design['layout']):
                self.assertEqual(value, design)
                self.assertTrue(frontend.verify_prototype(payload, contract))

    def test_tampered_bound_category_and_other_request_fail_canonical_verification(self):
        _, payload, contract = render('Trapano nella categoria Elettrici, Morsa nella categoria Manuali.')
        self.assertTrue(frontend.verify_prototype(payload, contract))
        self.assertFalse(frontend.verify_prototype(payload.replace(b'Elettrici', b'Manuali'), contract))
        other = {**contract, 'brief': 'Trapano nella categoria Manuali.'}
        self.assertFalse(frontend.verify_prototype(payload, other))


if __name__ == '__main__':
    unittest.main()
