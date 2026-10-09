"""EAR-102 selection, untrusted-data rendering and request-bound artifact oracles."""
import base64
import copy
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import frontend_prototype as fp


def request(brief='Un catalogo di corsi locali.', name=None):
    named = ' chiamato ' + name if name is not None else ''
    return 'Crea un prototipo frontend' + named + ' con questo brief:\n```text\n' + brief + '\n```'


def body(prompt=None):
    return {'messages': [{'role': 'user', 'content': request() if prompt is None else prompt}]}


def spec(layout='catalog'):
    items = {'catalog': [{'title': 'Ceramica', 'description': 'Un laboratorio pratico.', 'tag': 'Arte'},
                         {'title': 'Scrittura', 'description': 'Racconti e dialoghi.', 'tag': 'Parole'}],
             'form': [{'label': 'Nome', 'type': 'text', 'required': True},
                      {'label': 'Email', 'type': 'email', 'required': True},
                      {'label': 'Messaggio', 'type': 'textarea', 'required': False}],
             'faq': [{'question': 'Quando?', 'answer': 'Sabato mattina.'},
                     {'question': 'Dove?', 'answer': 'In biblioteca.'}]}
    return {'version': 1, 'title': 'Officina', 'description': 'Scopri e prova attività locali.',
            'layout': layout, 'accent': 'teal', 'items': items[layout]}


class Document(HTMLParser):
    def __init__(self, payload):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.data = []
        self.current = None
        self.feed(payload.decode('utf-8'))

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self.current = tag

    def handle_data(self, data):
        self.data.append((self.current, data))


class Selection(unittest.TestCase):
    def test_request_is_current_explicit_and_literal(self):
        data = body('Non creare nulla.')
        data['user_message'] = {'content': request('è\n\t<titolo> 🧭', 'prova_2.html')}
        contract = fp.frontend_prototype(data)
        self.assertEqual(contract, {'operation': 'write_file', 'suffix': '.html',
                                   'skill_id': fp.FRONTEND_ID, 'skill_version': '1.0.0',
                                   'name': 'prova_2.html', 'brief': 'è\n\t<titolo> 🧭'})
        self.assertEqual(fp.frontend_prototype(body(request()))['name'], 'prototipo.html')
        english = 'Create a frontend prototype named demo.html with this brief:\n```text\nA FAQ.\n```'
        self.assertEqual(fp.frontend_prototype(body(english))['name'], 'demo.html')
        self.assertEqual(fp.frontend_prototype(body(request().upper()))['brief'], 'UN CATALOGO DI CORSI LOCALI.')

    def test_does_not_activate_from_discussion_history_or_generic_html(self):
        for prompt in ('Non ' + request(), 'Come ' + request(), 'Spiega ' + request(),
                       '"' + request() + '"', '```text\n' + request() + '\n```',
                       'Crea una pagina HTML.', 'Crea un prototipo.', 'Sì, fallo.',
                       'Non voglio un prototipo frontend.', 'How to create a frontend prototype?'):
            with self.subTest(prompt=prompt[:40]):
                self.assertIsNone(fp.frontend_prototype(body(prompt)))
        history = {'messages': [{'role': 'user', 'content': request()}, {'role': 'user', 'content': 'Attendi.'}]}
        self.assertIsNone(fp.frontend_prototype(history))

    def test_malformed_or_excess_input_fails_closed(self):
        cases = [request(name=n) for n in ('../a.html', '/tmp/a.html', 'a.txt', 'a b.html',
                                          'a'*65+'.html', 'a.HTML', 'a.html?x')]
        cases += [request(b) for b in ('', ' \n\t', '\ufeffx', 'a\rb', 'a\0b', '\ud800',
                                       'a'*4097, 'è'*2049, 'a\n```\nmore')]
        cases += [request() + '\nInvia una email.', request() + '\n' + request(),
                  request().replace('```text', '```html'), request()[:-3],
                  'Crea un prototipo frontend con questo brief: semplice']
        for prompt in cases:
            with self.subTest(prompt=repr(prompt[:70])):
                self.assertEqual(fp.frontend_prototype(body(prompt))['skill_error'], 'input_invalid')
        for location in ('files', 'user_message'):
            data = body()
            data[location] = ['attachment'] if location == 'files' else {'content': request(), 'files': ['attachment']}
            self.assertEqual(fp.frontend_prototype(data)['skill_error'], 'input_invalid')
        self.assertEqual(len(fp.frontend_prototype(body(request('è'*2048)))['brief'].encode()), 4096)


class Validation(unittest.TestCase):
    def test_all_layouts_and_copy(self):
        for layout in ('catalog', 'form', 'faq'):
            value = spec(layout)
            parsed = fp.validate_spec(json.dumps(value, ensure_ascii=False))
            self.assertEqual(parsed, value)
            copied = fp.validate_spec(value)
            value['items'][0].clear()
            self.assertTrue(copied['items'][0])

    def test_rejects_unknown_executable_and_resource_fields(self):
        for key, value in [('script', 'alert(1)'), ('html', '<img src=x>'),
                           ('image', 'https://example.com/a.png'), ('href', 'javascript:alert(1)')]:
            bad = spec()
            bad[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, '^prototype_spec_invalid$'):
                fp.validate_spec(bad)
            bad = spec()
            bad['items'][0][key] = value
            with self.subTest(item_key=key), self.assertRaises(ValueError):
                fp.validate_spec(bad)

    def test_strict_types_sizes_and_json(self):
        cases = ['<html></html>', '```json\n{}\n```', '{"version":1,"version":1}',
                 'NaN', '{"version":Infinity}', '['*1100, '\ud800', '{}', '[]', 'a'*131073]
        for key, values in {'version': [True, '1', 2, None], 'title': ['', 'x'*121, '\0', '\ud800'],
                            'description': ['x'*801, None], 'layout': ['other', [], {}],
                            'accent': ['#123', [], {}], 'items': [[], [{}]*13, {}]}.items():
            for value in values:
                bad = spec()
                bad[key] = value
                cases.append(bad)
        for layout in ('catalog', 'form', 'faq'):
            bad = spec(layout)
            bad['items'][0] = {'title': 'wrong'}
            cases.append(bad)
        for key, value in [('type', 'password'), ('type', []), ('required', 1), ('label', 'a'*121)]:
            bad = spec('form')
            bad['items'][0][key] = value
            cases.append(bad)
        for content in cases:
            with self.subTest(content=repr(content)[:70]), self.assertRaisesRegex(ValueError, '^prototype_spec_invalid$'):
                fp.validate_spec(content)


class Rendering(unittest.TestCase):
    def setUp(self):
        self.contract = fp.frontend_prototype(body())

    def test_canonical_valid_artifacts_all_layouts(self):
        for layout in ('catalog', 'form', 'faq'):
            with self.subTest(layout=layout):
                value = spec(layout)
                payload = fp.render_prototype(value, self.contract)
                self.assertTrue(fp.verify_prototype(payload, self.contract))
                self.assertEqual(payload, fp.render_prototype(json.dumps(value), self.contract))
                self.assertLess(len(payload), 65536)
                doc = Document(payload)
                self.assertEqual(sum(tag == 'h1' for tag, _ in doc.tags), 1)
                self.assertTrue(any(attrs.get('role') == 'status' for _, attrs in doc.tags))
                self.assertTrue(any(attrs.get('name') == 'viewport' for _, attrs in doc.tags))
                for tag, attrs in doc.tags:
                    self.assertFalse(any(k.lower().startswith('on') for k in attrs), (tag, attrs))
                    self.assertFalse(any(k in attrs for k in ('src', 'href', 'action', 'style')), (tag, attrs))
                    if tag in ('input', 'textarea', 'select'):
                        self.assertTrue(any(t == 'label' and a.get('for') == attrs['id'] for t, a in doc.tags))
                if layout == 'faq':
                    for _, attrs in doc.tags:
                        if attrs.get('class') == 'question':
                            self.assertEqual(attrs['aria-expanded'], 'false')
                            self.assertTrue(any(a.get('id') == attrs['aria-controls'] and 'hidden' in a for _, a in doc.tags))
                if layout == 'form':
                    self.assertTrue(any(tag == 'input' and a.get('type') == 'email' and 'required' in a for tag, a in doc.tags))

    def test_csp_hashes_match_only_trusted_code(self):
        doc = Document(fp.render_prototype(spec(), self.contract))
        policy = next(attrs['content'] for _, attrs in doc.tags if attrs.get('http-equiv') == 'Content-Security-Policy')
        for resource in ('default', 'connect', 'img', 'font', 'object'):
            self.assertIn(resource + "-src 'none'", policy)
        self.assertIn("form-action 'none'", policy)
        self.assertNotIn('unsafe-inline', policy)
        self.assertNotIn('unsafe-eval', policy)
        css = next(data for tag, data in doc.data if tag == 'style')
        js = next(data for tag, data in doc.data if tag == 'script' and data.startswith('"use strict"'))
        for source in (css, js):
            digest = base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()
            self.assertIn("'sha256-" + digest + "'", policy)

    def test_hostile_unicode_and_urls_remain_inert_text(self):
        attack = '</script><script>alert(1)</script><img src="https://bad.test" onerror="alert(2)"> & 🧭 è'
        for layout in ('catalog', 'form', 'faq'):
            value = spec(layout)
            value['title'] = attack
            value['description'] = 'https://example.com javascript:alert(1) ' + attack
            first = value['items'][0]
            first[next(iter(first))] = attack
            payload = fp.render_prototype(value, self.contract)
            self.assertTrue(fp.verify_prototype(payload, self.contract))
            doc = Document(payload)
            self.assertEqual(sum(tag == 'script' for tag, _ in doc.tags), 2)
            self.assertFalse(any(tag == 'img' for tag, _ in doc.tags))
            self.assertIn('&lt;script&gt;', payload.decode())
            embedded = re.search(r'type="application/json">(.*?)</script>', payload.decode(), re.S).group(1)
            self.assertNotIn('<', embedded)
            self.assertNotIn('>', embedded)
            self.assertNotIn('&', embedded)
            self.assertEqual(json.loads(embedded)['spec']['title'], attack)

    def test_replay_and_any_byte_change_fails(self):
        payload = fp.render_prototype(spec(), self.contract)
        for key, value in [('name', 'altro.html'), ('brief', 'Un diverso brief.'),
                           ('skill_id', 'other'), ('skill_version', '2.0.0'), ('suffix', '.txt')]:
            bad = {**self.contract, key: value}
            self.assertFalse(fp.verify_prototype(payload, bad), key)
        for changed in (payload+b' ', payload.replace(b'Officina', b'Officinx', 1),
                        payload.replace(b"connect-src", b"connect-xxx"),
                        payload.replace(b'"use strict"', b'alert(1)'), b'\xff', payload.decode(),
                        payload.replace(b'<script id="earendel-prototype"', b'<script id="other"')):
            self.assertFalse(fp.verify_prototype(changed, self.contract))
        self.assertFalse(fp.verify_prototype(payload, None))
        with self.assertRaisesRegex(ValueError, '^prototype_contract_invalid$'):
            fp.render_prototype(spec(), {**self.contract, 'brief': '\ud800'})

    def test_maximum_valid_schema_stays_within_artifact_bound(self):
        value = spec()
        value['title'] = '🧭'*120
        value['description'] = '🧭'*800
        value['items'] = [{'title': '🧭'*120, 'description': '🧭'*800, 'tag': '🧭'*40} for _ in range(12)]
        payload = fp.render_prototype(value, self.contract)
        self.assertTrue(fp.verify_prototype(payload, self.contract))


if __name__ == '__main__':
    unittest.main()
