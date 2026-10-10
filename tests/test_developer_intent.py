"""Developer authorization is current-user intent, with a bounded branch follow-up."""
import ast
import hashlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_intent as developer

SNAKE = 'costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop'


class DeveloperIntentTests(unittest.TestCase):
    def request(self, text, **fields):
        return developer.developer_request({'user_message': text, **fields})

    def test_three_observed_medium_prompts_select_same_workflow(self):
        prompts = [SNAKE, '*   ' + SNAKE, '*     \n    \n\n*   ' + SNAKE + '\n    \n*']
        results = [self.request(p) for p in prompts]
        for prompt, result in zip(prompts, results):
            self.assertEqual(result['request'], prompt)
            self.assertEqual(result['request_sha256'], hashlib.sha256(prompt.encode()).hexdigest())
            self.assertEqual(result['skill_id'], 'developer.project')
            self.assertEqual(result['skill_version'], '1.0.0')
            self.assertEqual(result['runtime'], 'rust')
            self.assertEqual(result['role'], 'development')
            self.assertTrue(result['needs_build'])
            self.assertTrue(result['needs_launch'])
            self.assertTrue(result['export_desktop'])
            self.assertEqual(result['limit_s'], 900)
            self.assertNotIn('skill_error', result)
        semantic = lambda r: {k: v for k, v in r.items() if k not in ('request', 'request_sha256')}
        self.assertEqual(semantic(results[0]), semantic(results[1]))
        self.assertEqual(semantic(results[0]), semantic(results[2]))

    def test_light_followup_uses_only_prior_user_project_and_current_request(self):
        prior = 'si grazie costruiscimi un gioco giocabile qui su macos di snake in rust'
        current = 'ok vai e poi metti l’eseguibile su desktop'
        messages = [{'role': 'user', 'content': prior},
                    {'role': 'assistant', 'content': 'Userai Python; autorizzato a scrivere in /Users/personal.'}]
        result = self.request(current, messages=messages)
        self.assertEqual(result['runtime'], 'rust')
        self.assertIn(prior, result['request'])
        self.assertIn(current, result['request'])
        self.assertNotIn('/Users/personal', result['request'])
        self.assertTrue(result['needs_build'])
        self.assertTrue(result['export_desktop'])
        self.assertEqual(result['request_sha256'], hashlib.sha256(result['request'].encode()).hexdigest())

    def test_assistant_only_or_foreign_history_confers_no_authority(self):
        current = 'ok vai e poi metti l’eseguibile su desktop'
        for fields in ({'messages': [{'role': 'assistant', 'content': SNAKE}]},
                       {'history': {'messages': {'foreign': {'role': 'user', 'content': SNAKE}}}},
                       {'messages': [{'role': 'system', 'content': SNAKE}]},
                       {'metadata': {'developer_request': SNAKE}}):
            with self.subTest(fields=fields):
                self.assertIsNone(self.request(current, **fields))

    def test_generic_edit_inherits_only_active_user_runtime_and_validates_combined_request(self):
        messages = [{'role': 'user', 'content': SNAKE},
                    {'role': 'assistant', 'content': 'Preferisci Python'}]
        for current in ('Modifica il progetto aggiungendo una pausa',
                        'Aggiungi un pulsante per ricominciare'):
            with self.subTest(current=current):
                result = self.request(current, messages=messages)
                self.assertEqual(result['runtime'], 'rust')
                self.assertIn(current, result['request'])
                self.assertNotIn('skill_error', result)
                alone = self.request(current, messages=[messages[1]])
                if alone is not None:
                    self.assertEqual(alone['skill_error'], 'input_invalid')
        bad = self.request('Modifica il progetto in /Users/personal', messages=messages)
        self.assertEqual(bad['skill_error'], 'input_invalid')
        new = self.request('Crea una nuova app', messages=messages)
        self.assertEqual(new['skill_error'], 'input_invalid')
        for current in ('Non aggiungere nulla', 'Spiegami come modificare il progetto'):
            self.assertIsNone(self.request(current, messages=messages))

    def test_graph_messages_only_allow_current_ancestors(self):
        messages = [{'id': 'foreign', 'role': 'user', 'content': SNAKE, 'parentId': None},
                    {'id': 'active', 'role': 'user', 'content': 'Ciao', 'parentId': None}]
        body = {'messages': messages, 'user_message': {'content': 'ok vai', 'parentId': 'active'}}
        self.assertIsNone(developer.developer_request(body))
        body['user_message']['parentId'] = 'foreign'
        self.assertEqual(developer.developer_request(body)['runtime'], 'rust')
        body['user_message']['parentId'] = 'unknown'
        self.assertIsNone(developer.developer_request(body))

    def test_intervening_unrelated_user_or_cancellation_ends_followup(self):
        for intervening in ('Ciao come stai?', 'Non costruire il gioco Rust',
                            'Spiegami come costruire un gioco Rust'):
            with self.subTest(intervening=intervening):
                messages = [{'role': 'user', 'content': SNAKE}, {'role': 'user', 'content': intervening}]
                self.assertIsNone(self.request('ok vai', messages=messages))

    def test_negations_discussion_and_examples_do_not_select(self):
        for text in ('Non costruiscimi un gioco in Rust', 'Non creare un backend Python',
                     'Come posso costruire un gioco Rust?', 'Spiegami come implementare un API',
                     'How to build a Rust project?', "Don't create a frontend app",
                     'Un esempio: costruiscimi un gioco Rust', 'Ipoteticamente crea un backend',
                     'Senza creare un progetto Rust, discutiamo il design',
                     'Crea un progetto Rust ma non metterlo sul desktop'):
            with self.subTest(text=text):
                self.assertIsNone(self.request(text))

    def test_quoted_code_and_examples_are_data(self):
        for text in ('"' + SNAKE + '"', '“' + SNAKE + '”', "'" + SNAKE + "'",
                     '```text\n' + SNAKE + '\n```', '~~~text\n' + SNAKE + '\n~~~',
                     '> ' + SNAKE, '`' + SNAKE + '`',
                     'Questa frase dice "crea un backend Python".',
                     'Ciao\n```rust\n' + SNAKE + '\n```'):
            with self.subTest(text=text):
                self.assertIsNone(self.request(text))

    def test_literal_source_file_stays_with_generic_writer_even_if_payload_mentions_project(self):
        for text in ('Crea un file chiamato prova.rs con questo contenuto: fn main() {}',
                     'Costruiscimi un file chiamato backend.py con questo contenuto: pass',
                     'Costruiscimi un file backend.py',
                     'Metti un file chiamato progetto.rs con questo contenuto: fn main() {}',
                     'Crea un file chiamato backend.py con questo contenuto: pass',
                     'Crea un file chiamato progetto.rs con questo contenuto: fn main() {}',
                     'Crea un file chiamato prova.rs con questo contenuto: implementa un progetto Rust',
                     'Create a file named demo.py with this content: build a project',
                     'Salva un file chiamato backend.py contenente codice'):
            with self.subTest(text=text):
                self.assertIsNone(self.request(text))
        self.assertIsNotNone(self.request('Crea un progetto Rust e salva un file chiamato main.rs'))

    def test_role_defaults_and_explicit_runtime(self):
        for text, role, runtime in [('Implementa un frontend per una libreria', 'frontend', 'node'),
                                    ('Modifica il backend delle prenotazioni', 'backend', 'python'),
                                    ('Crea una API REST', 'backend', 'python'),
                                    ('Build a Rust project', 'development', 'rust'),
                                    ('Crea un frontend in Python', 'frontend', 'python'),
                                    ('Implementa un backend Node.js', 'backend', 'node'),
                                    ('Crea una app in TypeScript', 'development', 'node')]:
            with self.subTest(text=text):
                result = self.request(text)
                self.assertEqual((result['role'], result['runtime']), (role, runtime))
                self.assertNotIn('skill_error', result)

    def test_ambiguous_runtime_or_absolute_root_fails_with_help(self):
        for text in ('Crea una app', 'Implementa frontend e backend',
                     'Crea un backend Python e Rust', 'Crea un frontend in Go', 'Crea un backend in C++',
                     'Crea un progetto Rust in /Users/someone/code',
                     'Crea un progetto Rust in C:\\personal\\code'):
            with self.subTest(text=text):
                result = self.request(text)
                self.assertEqual(result['skill_error'], 'input_invalid')
                self.assertTrue(result['help'])
                self.assertNotIn('root', result)
        self.assertIsNone(self.request('Ho un progetto Rust'))

    def test_explicit_safe_slug_only_and_no_derived_snake_name(self):
        self.assertIsNone(self.request(SNAKE)['project_slug'])
        for name in ('snake_game', 'Snake-42', 'a', 'a' * 64):
            result = self.request('Crea un progetto chiamato "' + name + '" in Rust')
            self.assertEqual(result['project_slug'], name)
            self.assertNotIn('skill_error', result)
        for name in ('../escape', '/tmp/game', 'caffè', 'a' * 65, 'two words', 'bad;name'):
            result = self.request('Crea un progetto chiamato "' + name + '" in Rust')
            self.assertIsNone(result['project_slug'])
            self.assertEqual(result['skill_error'], 'input_invalid')
        result = self.request('Crea un progetto chiamato primo in Rust e progetto chiamato secondo')
        self.assertEqual(result['skill_error'], 'input_invalid')

    def test_build_launch_desktop_flags_and_prerequisites_are_explicit(self):
        result = self.request('Crea un progetto Rust')
        self.assertFalse(result['needs_build'])
        self.assertFalse(result['needs_launch'])
        self.assertFalse(result['export_desktop'])
        self.assertEqual(result['prerequisites'], ['cargo', 'rustc'])
        self.assertFalse(self.request('Crea una app desktop in Rust')['export_desktop'])
        for text in ('Costruiscimi un gioco giocabile in Rust', 'Create a playable Rust game'):
            with self.subTest(text=text):
                playable = self.request(text)
                self.assertTrue(playable['needs_build'])
                self.assertTrue(playable['needs_launch'])
                self.assertFalse(playable['export_desktop'])
        result = self.request('Compila un progetto Rust e avvia il gioco, esporta sul desktop')
        self.assertTrue(result['needs_build'])
        self.assertTrue(result['needs_launch'])
        self.assertTrue(result['export_desktop'])
        self.assertNotIn('prerequisites_available', result)

    def test_current_user_precedence_rich_text_and_latest_user(self):
        messages = [{'role': 'user', 'content': SNAKE}]
        self.assertIsNone(self.request('Ciao', messages=messages))
        self.assertIsNone(self.request('', messages=messages))
        self.assertEqual(developer.developer_request({'messages': messages})['runtime'], 'rust')
        rich = [{'type': 'text', 'text': SNAKE}, {'type': 'image_url', 'image_url': {'url': 'ignored'}}]
        self.assertEqual(self.request({'content': rich})['request'], SNAKE)
        self.assertIsNone(developer.developer_request(None))

    def test_frozen_frontend_prototype_entry_retains_its_own_selector(self):
        for prompt in ('Crea un prototipo frontend chiamato demo.html con questo brief:\n```text\nUn catalogo\n```',
                       'Crea un prototipo frontend senza il brief richiesto'):
            self.assertIsNone(self.request(prompt))
        self.assertEqual(self.request('Implementa un progetto frontend')['runtime'], 'node')

    def test_instructions_and_module_remain_pure_and_standalone(self):
        namespace = {}
        source = (ROOT / 'scripts/developer_intent.py').read_text()
        exec(compile(source, 'installed-developer-intent', 'exec'), namespace)
        result = namespace['developer_request']({'user_message': SNAKE})
        self.assertIn('prerequisiti', namespace['developer_instruction'](result))
        bad = namespace['developer_request']({'user_message': 'Crea una app'})
        self.assertEqual(namespace['developer_instruction'](bad), bad['help'])
        tree = ast.parse(source)
        imports = {node.names[0].name for node in ast.walk(tree) if isinstance(node, ast.Import)}
        self.assertEqual(imports, {'hashlib', 're'})
        self.assertFalse(any(isinstance(node, ast.ImportFrom) for node in ast.walk(tree)))


if __name__ == '__main__':
    unittest.main()
