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

F03 = "Continua a modificare il frontend Node del progetto chiamato progetto-054f3550e264. Conserva la rubrica funzionante, normalizeName, validazione, GET/POST reali, blocco doppio invio, valori dopo errore, retry e layout accessibile; non modificare server.mjs. Completa quanto manca: mostra Caricamento in corso durante GET iniziale e distingui errore da lista vuota. Aggiungi un filtro accessibile per nome o email, senza perdere i contatti quando si cancella il filtro; dopo un nuovo contatto aggiorna anche la lista filtrata. Ripara app.test.mjs mantenendo tutti gli assert e aggiungendo verifiche reali per caricamento e filtro: il retry attuale fallisce perché render usa document.createElement mentre il fake DOM del test non lo fornisce; nell'app il retry reale funziona. Prepara un ambiente DOM coerente nel test oppure rendi il rendering correttamente iniettabile, senza saltare test o sopprimere errori. Non installare dipendenze. Lavora in piccoli incrementi completi di uno o due file con finish:false finché manca una parte; mantieni il risultato completo richiesto e concludi con tutti i controlli effettivi riusciti e un archivio verificato."

FIRST_RECOVERY = "Continua a modificare il frontend Node del progetto chiamato progetto-054f3550e264. Conserva la rubrica italiana responsive e tutti i requisiti precedenti: validazione accessibile, GET/POST reali, blocco doppio invio, valori dopo errore e retry, caricamento distinto da lista vuota, filtro nome/email e aggiornamento della lista filtrata; non modificare server.mjs e non installare dipendenze. Ripara il problema concreto dei test: createContactForm accetta già createElement, ma makeDom in app.test.mjs non lo restituisce. Il renderer usa li.append e textContent. Fornisci un fake DOM coerente attraverso quella dipendenza, preservando tutti gli assert esistenti e aggiungendo controlli reali su contenuto delle righe, email nel filtro, reset/focus e pulsante durante invio. Fai una prima modifica piccola e completa al test, esegui davvero i controlli, poi correggi i difetti residui dell'app per il risultato completo. Preferisci edits con SHA osservato e una stringa before univoca, evitando di riscrivere tutti i file. Usa finish:false finché manca una parte e concludi soltanto dopo controlli riusciti e archivio verificato."

FOUNDER_REQUEST = ('Costruiscimi un piccolo software anti contraffazione di un file in Rust e mettilo sul desktop. '
                   'Realizza anche attackers e defenders e un playground grafico in cui testarlo. io metto un file '
                   "nell interfaccia e da una parte ci sono degli attackers che cercando di modificarlo e dall altro "
                   'dei defenders che non permettoo la modifica')


class DeveloperIntentTests(unittest.TestCase):
    def test_source_verification_is_explicit_global_current_and_conflict_free(self):
        positive = [
            'Verifica il backend Node del progetto chiamato readonly. Conserva invariati tutti i sorgenti.',
            'Verify the Node backend project named readonly. Keep all existing source files byte-for-byte.',
            'Modifica il backend Node del progetto chiamato readonly e migra la copia SQLite con migration.sql esistente. Conserva byte per byte tutti i sorgenti.',
            'Modify the Node backend project named readonly and migrate the SQLite copy using existing SQL. Preserve all sources unchanged.',
        ]
        for request in positive:
            with self.subTest(request=request):
                self.assertTrue(developer.source_verification_requested(request))
                self.assertTrue(self.request(request)['source_readonly'])
        for request in [
            positive[0] + ' Aggiungi un nuovo test.',
            positive[0] + ' Il risultato deve includere nuovi test.',
            positive[1] + ' Add a new feature.',
            positive[1] + ' The result needs an additional source file.',
            positive[0] + ' Ripara i test falliti.',
            positive[1] + ' Modify source files to fix the defect.',
            positive[0].replace('tutti i sorgenti', 'server.mjs'),
            positive[0].replace('tutti i sorgenti', 'solo tutti i sorgenti del backend'),
            positive[0] + ' Tranne app.mjs che puoi modificare.',
            positive[0].replace('invariati', ''),
            positive[2].replace('esistente', 'da creare'),
            positive[1].replace('Verify', 'Do not verify'),
            positive[0].replace('Conserva', 'Non conserva'),
            '> ' + positive[0], '"' + positive[0] + '"',
            'Spiegami questo: ' + positive[0],
            'Crea un backend Node. Conserva invariati tutti i sorgenti.',
        ]:
            with self.subTest(request=request):
                self.assertFalse(developer.source_verification_requested(request))

    def test_source_verification_does_not_inherit_history_or_assistant_authority(self):
        prior = 'Verifica il backend Node del progetto chiamato readonly. Conserva invariati tutti i sorgenti.'
        for current in ('ok vai', 'Modifica il progetto aggiungendo una pausa',
                        'Aggiungi un test al progetto'):
            with self.subTest(current=current):
                selected = self.request(current, messages=[{'role': 'user', 'content': prior}])
                self.assertIsNotNone(selected)
                self.assertFalse(selected['source_readonly'])
        self.assertIsNone(self.request('ok vai', messages=[{'role': 'assistant', 'content': prior}]))
        for current in ('Come si verifica il backend Node del progetto?',
                        'Parliamo di come verifica il backend Node del progetto.',
                        'Discuss how to check the Node backend project.',
                        'Non verificare il backend Node del progetto.',
                        'Do not check the Node backend project.',
                        '> ' + prior, '"' + prior + '"'):
            with self.subTest(current=current):
                self.assertIsNone(self.request(current))
        # Current explicit verification replaces a previous implementation brief.
        selected = self.request(prior, messages=[{'role': 'user', 'content': 'Crea un backend Node con nuovi test.'}])
        self.assertTrue(selected['source_readonly'])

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
            self.assertEqual(result['limit_s'], 3600)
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

    def test_observed_f03_secondary_constraint_preserves_original_contract_and_actual_route(self):
        self._assert_original_request_and_actual_route(
            F03, '6418c7993cf23a18026aae896fb7fee4e4c61c2c892cf7a41a9a4f2e3fc1d290')

    def test_observed_first_recovery_conjoined_constraint_preserves_original_hash_and_route(self):
        self._assert_original_request_and_actual_route(
            FIRST_RECOVERY, '126ccc3dc25665f01d8d1b38897a9f476c81649a68d981728870ee8e5eda774e', needs_launch=True)

    def _assert_original_request_and_actual_route(self, request, expected_sha256, *, needs_launch=False):
        import importlib.util
        import file_contract
        import reasoning
        self.assertEqual(hashlib.sha256(request.encode()).hexdigest(), expected_sha256)
        body = {'user_message': request}
        result = developer.developer_request(body)
        self.assertEqual(result['request'], request)
        self.assertEqual(result['request_sha256'], hashlib.sha256(request.encode()).hexdigest())
        self.assertEqual(result['project_slug'], 'progetto-054f3550e264')
        self.assertEqual(result['runtime'], 'node')
        self.assertNotIn('skill_error', result)
        self.assertFalse(result['needs_build'])
        self.assertEqual(result['needs_launch'], needs_launch)
        self.assertFalse(result['export_desktop'])
        self.assertIsNone(file_contract.requested_file(body))
        self.assertEqual(reasoning.choose(request).kind, 'developer')
        turn = {}
        self.assertEqual(reasoning.attach_decision(turn, body, 100).kind, 'developer')
        self.assertEqual(turn['developer_contract'], result)
        self.assertIsNone(turn['file_contract'])
        self.assertEqual(turn['limit_s'], 3600)
        self.assertFalse(turn['think'])
        prepared = {'user_message': request, 'tool_ids': ['write_file']}
        self.assertEqual(reasoning.apply_request(prepared).kind, 'developer')
        self.assertEqual(prepared['tool_ids'], [])
        spec = importlib.util.spec_from_file_location('intent_regression_pins', ROOT / 'scripts/pin-chat-models.py')
        pins = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pins)
        for installed in (pins.budget_source(), pins.file_tool_source()):
            namespace = {}
            exec(compile(installed, 'installed-f03-routing', 'exec'), namespace)
            self.assertEqual(namespace['developer_request'](body), result)
            self.assertIsNone(namespace['requested_file'](body))

    def test_secondary_literal_source_constraints_select_without_implied_lifecycle_authority(self):
        for constraint in ('non modificare server.mjs.', 'non modificare il file src/app.mjs.',
                           'do not modify server.mjs.', "don't modify the file src/app.mjs.",
                           'non modificare build.rs.'):
            text = 'Modifica il frontend Node del progetto chiamato rubrica. ' + constraint
            with self.subTest(constraint=constraint):
                result = self.request(text)
                self.assertEqual(result['request'], text)
                self.assertEqual(result['request_sha256'], hashlib.sha256(text.encode()).hexdigest())
                self.assertEqual(result['runtime'], 'node')
                self.assertFalse(result['needs_build'])
                self.assertFalse(result['needs_launch'])
                self.assertFalse(result['export_desktop'])

    def test_conjoined_secondary_source_constraint_accepts_only_clauses_and_retains_limits(self):
        for constraint in ('non modificare server.mjs e non installare dipendenze.',
                           'non modificare il file src/app.mjs e conserva i test.',
                           'do not modify server.mjs and preserve the existing tests.',
                           "don't modify the file src/app.mjs and keep the existing tests."):
            text = 'Modifica il frontend Node del progetto chiamato rubrica; ' + constraint
            with self.subTest(constraint=constraint):
                result = self.request(text)
                self.assertEqual(result['request'], text)
                self.assertEqual(result['request_sha256'], hashlib.sha256(text.encode()).hexdigest())
                self.assertEqual(result['runtime'], 'node')
                self.assertEqual(result['limit_s'], 3600)
                self.assertFalse(result['needs_build'])
                self.assertFalse(result['needs_launch'])
                self.assertFalse(result['export_desktop'])
                self.assertNotIn('skill_error', result)

    def test_conjoined_constraint_preserves_negative_boundaries_and_user_only_authority(self):
        positive = 'Modifica il frontend Node; '
        for constraint in ('non modificare server.mjs e il progetto.',
                           'non modificare server.mjs e non il progetto.',
                           'non modificare ../server.mjs e non installare dipendenze.',
                           'non modificare /tmp/server.mjs e non installare dipendenze.',
                           'non modificare server.mjs e poi modifica server.mjs.',
                           'non modificare server.mjs e non creare il progetto.',
                           'non modificare server.mjs e non compilare il progetto.',
                           'non modificare server.mjs e non avviare il progetto.',
                           'non modificare server.mjs e non esportare sul desktop.',
                           'non modificare server.mjs e non continuare.',
                           'do not modify server.mjs and do not create a project.',
                           'do not modify server.mjs and do not build the project.',
                           'do not modify server.mjs and do not run the project.',
                           'do not modify server.mjs and do not export to Desktop.',
                           "don't modify server.mjs and don't create the project."):
            with self.subTest(constraint=constraint):
                self.assertIsNone(self.request(positive + constraint))
        for text in ('Non modificare server.mjs e non installare dipendenze. ' + positive,
                     "Don't modify server.mjs and keep the tests. " + positive,
                     'Spiegami come modificare il frontend Node; non modificare server.mjs e non installare dipendenze.',
                     positive + 'non modificare server.mjs e non installare dipendenze. Annulla tutto.',
                     '"' + FIRST_RECOVERY + '"', '```text\n' + FIRST_RECOVERY + '\n```'):
            with self.subTest(text=text):
                self.assertIsNone(self.request(text))
        self.assertIsNone(self.request('ok vai',
            messages=[{'role': 'assistant', 'content': FIRST_RECOVERY}],
            metadata={'developer_request': FIRST_RECOVERY}))
        self.assertIsNone(self.request('ok vai', messages=[
            {'role': 'user', 'content': SNAKE},
            {'role': 'user', 'content': 'ok vai; non modificare server.mjs e non installare dipendenze.'}]))

    def test_leading_negative_contradictory_and_nonliteral_constraints_do_not_authorize(self):
        for text in ('Non modificare server.mjs. Modifica il frontend Node.',
                     'Non modificare server.mjs.',
                     'Modifica il frontend Node e server.mjs; non modificare server.mjs.',
                     'Modifica il frontend Node; non modificare server.mjs. Poi modifica server.mjs.',
                     'Modifica il frontend Node; non modificare il progetto.',
                     'Modifica il frontend Node; non modificare ../server.mjs.',
                     'Modifica il frontend Node; non modificare /tmp/server.mjs.',
                     'Modifica il frontend Node; non modificare tutti i file.',
                     'Modifica il frontend Node; non voglio non modificare server.mjs.',
                     'Modifica il frontend Node; non modificare server.mjs e il progetto.'):
            with self.subTest(text=text):
                self.assertIsNone(self.request(text))

    def test_secondary_source_constraint_never_overrides_discussion_or_cancellation(self):
        positive = 'Modifica il frontend Node; non modificare server.mjs. '
        for text in ('Spiegami come modificare il frontend Node; non modificare server.mjs.',
                     'How to modify a Node frontend; do not modify server.mjs.',
                     'Un esempio: modifica il frontend Node; non modificare server.mjs.',
                     positive + 'Non continuare.', positive + 'Non procedere.',
                     positive + 'Annulla tutto.', positive + 'Stop.',
                     positive + 'Cancel.', positive + 'Cancel the task.',
                     positive + 'Stop this work.',
                     positive + 'Non compilare il progetto.',
                     positive + 'Non avviare il progetto.',
                     positive + 'Non esportare sul desktop.'):
            with self.subTest(text=text):
                self.assertIsNone(self.request(text))

    def test_cancel_and_stop_button_requirements_are_not_work_cancellations(self):
        for requirement in ('Cancel button closes the dialog.', 'Stop button pauses the timer.',
                            'Il pulsante Annulla chiude il dialogo.', 'Il pulsante Stop ferma il timer.'):
            text = 'Modifica il frontend Node; non modificare server.mjs. ' + requirement
            with self.subTest(requirement=requirement):
                result = self.request(text)
                self.assertEqual(result['request'], text)
                self.assertEqual(result['runtime'], 'node')
                self.assertNotIn('skill_error', result)

    def test_secondary_constraints_in_quoted_data_and_metadata_grant_no_authority(self):
        text = 'Modifica il frontend Node; non modificare server.mjs.'
        for current in ('"' + text + '"', '`' + text + '`',
                        '```text\n' + text + '\n```', '> ' + text, 'Ciao'):
            with self.subTest(current=current):
                self.assertIsNone(self.request(current, metadata={'developer_request': text},
                    messages=[{'role': 'assistant', 'content': text}]))

    def test_excluded_followup_ancestor_is_a_barrier_and_wrong_branch_stays_untrusted(self):
        for prior in ('ok vai, non creare il progetto', 'ok vai; non modificare server.mjs.',
                      'ok vai; non continuare.', 'ok vai; annulla tutto.',
                      'ok vai; spiegami come implementare il progetto'):
            with self.subTest(prior=prior):
                messages = [{'role': 'user', 'content': SNAKE}, {'role': 'user', 'content': prior}]
                self.assertIsNone(self.request('ok vai', messages=messages))
        messages = [
            {'id': 'foreign', 'role': 'user', 'content': F03, 'parentId': None},
            {'id': 'active', 'role': 'user', 'content': 'Ciao', 'parentId': None}]
        self.assertIsNone(developer.developer_request({'messages': messages,
            'user_message': {'content': 'ok vai', 'parentId': 'active'},
            'metadata': {'developer_request': F03}}))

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

    def test_negation_inside_relative_clause_describes_behaviour_not_a_prohibition(self):
        # Real founder request (2026-10-18): "che non permettoo la modifica" describes what the
        # defenders do; the keyword rules read it as "do not modify" and the job never started.
        # The chat model now takes the first action with tools (chat_agent); this is the call
        # Light made for this exact text. The live check is tests/test_chat_agent.py
        # (EARENDEL_LIVE_AGENT=<model>) and the measured evaluation in bench/routing/.
        import chat_agent
        text = FOUNDER_REQUEST
        action = {'route': 'develop', 'runtime': 'rust', 'graphical': True, 'desktop': True,
                  'file_format': '', 'task': 'anti-counterfeiting playground'}
        body = {'user_message': text}
        try:
            route = chat_agent.route_request(body, decide=lambda *_: action)
            self.assertEqual(route['source'], 'model')
            result = developer.developer_request(body)
            self.assertIsNotNone(result)
            self.assertNotIn('skill_error', result)
            self.assertEqual(result['runtime'], 'rust')
            self.assertTrue(result['needs_launch'])
            self.assertTrue(result['export_desktop'])
            # The keyword rules still misread it: that is why they no longer decide.
            self.assertIsNone(developer.developer_request({'user_message': text}, use_routes=False))
        finally:
            developer.clear_routes()
        # Without a model decision the keyword rules still exclude prohibitions.
        for text in ('Non creare il progetto Rust, parliamone prima',
                     'Ho un progetto Rust ma non modificare niente, spiegami solo il codice'):
            with self.subTest(text=text):
                self.assertIsNone(self.request(text))

    def test_the_hosts_chat_route_for_this_message_is_never_turned_into_a_job_by_the_filter(self):
        """Final25, register 183: in the B&B project's chat, "Esegui tu nel terminale del progetto…" was
        routed to the chat by the host (route in the body, for this very text), yet the filter inherited
        the earlier project request as a continuation and refused it (DEVELOPER_HOST_REQUIRED)."""
        prior = SNAKE
        current = 'Esegui tu nel terminale del progetto: mv sample.csv prenotazioni_esempio.csv e rm -r build'
        messages = [{'role': 'user', 'content': prior}, {'role': 'assistant', 'content': 'Fatto.'}]
        route = {'route': 'chat', 'source': 'model', 'text_sha256': hashlib.sha256(current.encode()).hexdigest()}
        self.assertIsNone(self.request(current, messages=messages, earendel_route=route))
        # Without the host's decision (the WebUI reached directly), the continuation still counts.
        self.assertIsNotNone(self.request(current, messages=messages))
        # A host route for another text is not this message's decision.
        other = {**route, 'text_sha256': hashlib.sha256(b'altro').hexdigest()}
        self.assertIsNotNone(self.request(current, messages=messages, earendel_route=other))

    def test_the_model_decides_whether_a_routed_rust_program_has_a_window(self):
        # 0.2.8 native chat (2026-10-23): "me li mostri a gruppi" in a duplicate-file finder matched
        # the keyword rule, the job demanded a window observation 30 times and ran out of turns.
        import chat_agent
        text = ('Vorrei un programma in Rust che, data una cartella, trovi i file con lo stesso contenuto, '
                'me li mostri a gruppi con la dimensione e mi dica quanto spazio libererei. Eseguilo tu.')
        for graphical in (False, True):
            action = {'route': 'develop', 'runtime': 'rust', 'graphical': graphical, 'desktop': False,
                      'file_format': '', 'task': ''}
            body = {'user_message': text}
            try:
                chat_agent.route_request(body, decide=lambda *_: action)
                with self.subTest(graphical=graphical):
                    self.assertEqual(developer.developer_request(body)['needs_launch'], graphical)
            finally:
                developer.clear_routes()

    def test_visible_rust_software_is_graphical_without_launch_keywords(self):
        # First real user request that failed: no "avvia/esegui", infinitive "mettere".
        text = ('allora mi servirebbe un piccolo software in rust che puoi mettere sul desktop che '
                'costruisca un piccola rete neurale per calcolare in tempo reale quanti colori ci sono '
                'sullo schermo e lo mostri in un contatore semplice RGB')
        result = self.request(text)
        self.assertEqual(result['runtime'], 'rust')
        self.assertNotIn('skill_error', result)
        self.assertTrue(result['needs_build'])
        self.assertTrue(result['needs_launch'])
        self.assertTrue(result['export_desktop'])
        for text in ('Crea una app Rust con una finestra che mostra un orologio',
                     'Build a Rust app that shows a counter in a window'):
            with self.subTest(text=text):
                self.assertTrue(self.request(text)['needs_launch'])
        for text in ('Crea un progetto Rust', 'Crea un programma Rust da riga di comando che mostra la versione'):
            with self.subTest(text=text):
                self.assertFalse(self.request(text)['needs_launch'])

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
