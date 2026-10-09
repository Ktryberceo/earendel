"""Independent EAR-102 fixture semantics: exact requested items, no substring PASS."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import frontend_prototype as frontend
from portable_verification import prototype_fixture_matches

CATALOG_EXPECTED = {'title': 'Officina Verde', 'layout': 'catalog', 'items': [
    {'title': 'Trapano', 'tag': 'Elettrici'},
    {'title': 'Sega', 'tag': 'Elettrici'},
    {'title': 'Morsa', 'tag': 'Manuali'}]}
FORM_EXPECTED = {'title': 'Richiesta informazioni', 'layout': 'form', 'items': [
    {'label': 'Nome', 'type': 'text', 'required': True},
    {'label': 'Email', 'type': 'email', 'required': True},
    {'label': 'Messaggio', 'type': 'textarea', 'required': False}]}
FAQ_EXPECTED = {'title': 'Biblioteca di quartiere', 'layout': 'faq', 'items': [
    {'question': 'Orari', 'answer': '9–18'},
    {'question': 'Prestito', 'answer': '14 giorni'},
    {'question': 'Iscrizione', 'answer': 'gratuita'}]}


def contract(brief='Catalogo attrezzi con tre elementi.', name='officina.html'):
    request = f'Crea un prototipo frontend chiamato {name} con questo brief:\n```text\n{brief}\n```'
    return frontend.frontend_prototype({'user_message': request})


def design(expected):
    result = {'version': 1, 'description': 'Dimostrazione locale.', 'accent': 'teal',
              **copy.deepcopy(expected)}
    if result['layout'] == 'catalog':
        for item in result['items']:
            item['description'] = 'Una descrizione libera pertinente al brief.'
    return result


def render(spec, binding=None):
    return frontend.render_prototype(json.dumps(spec, ensure_ascii=False), binding or contract())


class FrozenSemanticOracle(unittest.TestCase):
    def test_catalog_accepts_exact_requested_titles_tags_and_flexible_descriptions(self):
        spec = design(CATALOG_EXPECTED)
        self.assertTrue(prototype_fixture_matches(render(spec), contract(), CATALOG_EXPECTED))
        spec['description'] = 'Una descrizione diversa del laboratorio.'
        spec['items'][0]['description'] = 'Trapano versatile per lavori domestici.'
        spec['accent'] = 'amber'
        self.assertTrue(prototype_fixture_matches(render(spec), contract(), CATALOG_EXPECTED))

    def test_extra_catalog_item_rejected_even_when_all_requested_terms_are_present(self):
        spec = design(CATALOG_EXPECTED)
        spec['items'].append({'title': 'Martello', 'description': 'Un quarto attrezzo.', 'tag': 'Manuali'})
        payload = render(spec)
        self.assertTrue(frontend.verify_prototype(payload, contract()))
        for term in ('Officina Verde', 'Trapano', 'Sega', 'Morsa', 'Elettrici', 'Manuali'):
            self.assertIn(term.encode(), payload)
        self.assertFalse(prototype_fixture_matches(payload, contract(), CATALOG_EXPECTED))

    def test_expanded_titles_rejected_despite_substring_presence(self):
        for position in ('page', 'item'):
            spec = design(CATALOG_EXPECTED)
            if position == 'page':
                spec['title'] = 'Officina Verde — Catalogo completo'
            else:
                spec['items'][0]['title'] = 'Trapano professionale'
            with self.subTest(position=position):
                self.assertFalse(prototype_fixture_matches(render(spec), contract(), CATALOG_EXPECTED))

    def test_missing_item_wrong_item_tag_order_and_layout_rejected(self):
        variants = []
        missing = design(CATALOG_EXPECTED)
        missing['items'].pop()
        variants.append(missing)
        for key, value in (('title', 'Avvitatore'), ('tag', 'Manuali')):
            wrong = design(CATALOG_EXPECTED)
            wrong['items'][0][key] = value
            variants.append(wrong)
        reordered = design(CATALOG_EXPECTED)
        reordered['items'].reverse()
        variants.append(reordered)
        wrong_layout = design(FAQ_EXPECTED)
        wrong_layout['title'] = CATALOG_EXPECTED['title']
        variants.append(wrong_layout)
        for spec in variants:
            with self.subTest(spec=spec):
                self.assertFalse(prototype_fixture_matches(render(spec), contract(), CATALOG_EXPECTED))

    def test_form_requires_exact_labels_types_and_required_flags(self):
        spec = design(FORM_EXPECTED)
        self.assertTrue(prototype_fixture_matches(render(spec), contract(), FORM_EXPECTED))
        for index, key, value in ((0, 'required', False), (1, 'required', False),
                                  (2, 'required', True), (1, 'type', 'text'),
                                  (2, 'type', 'text'), (0, 'label', 'Nome completo')):
            wrong = copy.deepcopy(spec)
            wrong['items'][index][key] = value
            with self.subTest(index=index, key=key, value=value):
                self.assertFalse(prototype_fixture_matches(render(wrong), contract(), FORM_EXPECTED))

    def test_faq_requires_exact_numerals_punctuation_and_question_text(self):
        spec = design(FAQ_EXPECTED)
        self.assertTrue(prototype_fixture_matches(render(spec), contract(), FAQ_EXPECTED))
        for index, key, value in ((0, 'answer', '9-18'), (0, 'answer', '9–18.'),
                                  (0, 'answer', '09–18'), (1, 'answer', '14 giorni.'),
                                  (1, 'answer', '15 giorni'), (2, 'answer', 'Gratuita'),
                                  (0, 'question', 'Orari di apertura')):
            wrong = copy.deepcopy(spec)
            wrong['items'][index][key] = value
            with self.subTest(index=index, key=key, value=value):
                self.assertFalse(prototype_fixture_matches(render(wrong), contract(), FAQ_EXPECTED))

    def test_binding_and_injected_dom_bytes_rejected_before_semantic_match(self):
        spec = design(CATALOG_EXPECTED)
        payload = render(spec)
        self.assertFalse(prototype_fixture_matches(payload, contract('Un altro brief.'), CATALOG_EXPECTED))
        self.assertFalse(prototype_fixture_matches(payload, contract(name='altro.html'), CATALOG_EXPECTED))
        for wrong in (payload.replace(b'</main>', b'<article>Elemento extra</article></main>'),
                      payload.replace(b'</body>', b'<script>alert(1)</script></body>'),
                      payload + b' '):
            with self.subTest(length=len(wrong)):
                self.assertFalse(prototype_fixture_matches(wrong, contract(), CATALOG_EXPECTED))

    def test_missing_or_malformed_expected_definition_fails_closed(self):
        payload = render(design(CATALOG_EXPECTED))
        for expected in (None, [], {}, {'title': 'Officina Verde', 'layout': 'catalog'},
                         {**CATALOG_EXPECTED, 'items': [None, None, None]}):
            with self.subTest(expected=expected):
                self.assertFalse(prototype_fixture_matches(payload, contract(), expected))


if __name__ == '__main__':
    unittest.main()
