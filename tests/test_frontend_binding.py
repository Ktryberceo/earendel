"""Explicit user titles and maximum valid JSON remain source-authoritative."""
import html
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import frontend_prototype as frontend


def contract(brief):
    prompt = 'Crea un prototipo frontend chiamato demo.html con questo brief:\n```text\n' + brief + '\n```'
    return frontend.frontend_prototype({'user_message': prompt})


def spec(title='Titolo del modello'):
    return {'version': 1, 'title': title, 'description': 'Una demo locale.',
            'layout': 'catalog', 'accent': 'teal', 'items': [
                {'title': 'Prodotto', 'description': 'Descrizione.', 'tag': 'Categoria'}]}


def embedded(payload):
    match = re.search(rb'<script id="earendel-prototype" type="application/json">(.*?)</script>', payload, re.S)
    return json.loads(match.group(1))['spec']


class SourceTitleBinding(unittest.TestCase):
    def assert_title(self, brief, title, model_title='Titolo del modello'):
        binding = contract(brief)
        payload = frontend.render_prototype(json.dumps(spec(model_title), ensure_ascii=False), binding)
        self.assertEqual(embedded(payload)['title'], title)
        self.assertIn(('<title>' + html.escape(title, quote=True) + '</title>').encode(), payload)
        self.assertIn(('<h1>' + html.escape(title, quote=True) + '</h1>').encode(), payload)
        self.assertTrue(frontend.verify_prototype(payload, binding))
        return payload, binding

    def test_explicit_accented_title_overrides_model_typography_error(self):
        self.assert_title('Crea un catalogo intitolato Caffè & tè. Due prodotti Èspresso e Tè verde.',
                          'Caffè & tè', model_title='Caffé&tè')

    def test_title_line_preserves_exact_title(self):
        self.assert_title('Titolo: Caffè & tè\nUn catalogo filtrabile di bevande.', 'Caffè & tè')

    def test_quoted_title_preserves_internal_dot_and_con_word(self):
        self.assert_title('Crea un catalogo intitolato "app.test con dati". Tre elementi.',
                          'app.test con dati')
        self.assert_title('Crea un catalogo intitolato “app.test con dati”. Tre elementi.',
                          'app.test con dati')

    def test_unquoted_title_preserves_interior_dot(self):
        self.assert_title('Crea un catalogo intitolato app.test. Tre elementi.', 'app.test')
        self.assert_title('Crea un catalogo intitolato app.test con tre elementi.', 'app.test')

    def test_multiple_or_conflicting_declarations_do_not_guess_title(self):
        for brief in ('Titolo: Primo\nTitolo: Secondo\nUn catalogo.',
                      'Crea un catalogo intitolato "Primo" e una FAQ intitolata "Secondo".',
                      'Crea un catalogo intitolato Primo. Una FAQ intitolata Secondo.',
                      'Titolo: Primo\nCrea un catalogo intitolato "Secondo".',
                      'Crea un catalogo intitolato "Primo". Una FAQ intitolata Secondo.'):
            with self.subTest(brief=brief):
                self.assert_title(brief, 'Titolo del modello')

    def test_unspecified_title_keeps_model_title(self):
        self.assert_title('Un catalogo filtrabile di prodotti.', 'Titolo proposto', 'Titolo proposto')

    def test_hostile_quoted_title_is_data_and_canonical_verification_still_passes(self):
        title = '</title><script>alert(1)</script>&'
        payload, _ = self.assert_title('Crea un catalogo intitolato "' + title + '". Un prodotto.', title)
        self.assertNotIn(b'<script>alert(1)</script>', payload)
        self.assertIn(b'&lt;/title&gt;&lt;script&gt;', payload)
        self.assertIn(b'\\u003c/title\\u003e', payload)

    def test_changed_brief_cannot_reuse_original_canonical_artifact(self):
        payload, _ = self.assert_title('Titolo: Caffè & tè\nCatalogo di due bevande.', 'Caffè & tè')
        changed = contract('Titolo: Caffè & tè\nCatalogo di tre bevande.')
        self.assertFalse(frontend.verify_prototype(payload, changed))


class MaximumUnicodeDesign(unittest.TestCase):
    def test_maximum_astral_json_escaped_by_provider_and_artifact_are_accepted(self):
        astral = '\U0001f9f0'
        design = {'version': 1, 'title': astral * 120, 'description': astral * 800,
                  'layout': 'catalog', 'accent': 'indigo', 'items': [
                      {'title': astral * 120, 'description': astral * 800, 'tag': astral * 40}
                      for _ in range(12)]}
        source = json.dumps(design, ensure_ascii=True)
        self.assertGreater(len(source.encode()), 131072)
        self.assertLessEqual(len(source.encode()), 196608)
        self.assertEqual(frontend.validate_spec(source), design)
        binding = contract('Un catalogo di dodici elementi, titolo libero.')
        payload = frontend.render_prototype(source, binding)
        self.assertGreater(len(payload), 65536)
        self.assertLessEqual(len(payload), 262144)
        self.assertEqual(embedded(payload), design)
        self.assertTrue(frontend.verify_prototype(payload, binding))


if __name__ == '__main__':
    unittest.main()
