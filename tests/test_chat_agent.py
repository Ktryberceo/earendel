"""The chat's first action belongs to the model: a tool call or text. Keywords only log."""
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import chat_agent as agent
import context_budget as budget
import developer_intent as developer
import file_contract as files
import reasoning
from test_developer_intent import FOUNDER_REQUEST


def call(name, **arguments):
    return [{'message': {'role': 'assistant', 'content': '',
                         'tool_calls': [{'function': {'name': name, 'arguments': arguments}}]}},
            {'message': {'content': ''}, 'done': True}]


def project(runtime='rust', graphical=False, desktop=False, task='software'):
    return call('start_project', task=task, runtime=runtime, graphical=graphical, save_to_desktop=desktop)


def text(reply):
    return [{'message': {'content': reply[i:i + 8]}} for i in range(0, len(reply), 8)] + [
        {'message': {'content': ''}, 'done': True}]


class ChatAgentTests(unittest.TestCase):
    def tearDown(self):
        developer.clear_routes()

    def route(self, prompt, chunks, project_mode=False, body=None, history=None):
        body = body or {'user_message': prompt, 'model': 'qwen3.8:27b'}
        sent, read = [], []

        def stream(payload, timeout):
            sent.append(payload)
            if isinstance(chunks, Exception):
                raise chunks
            for chunk in chunks:
                read.append(chunk)
                yield chunk
        decide = lambda messages, project: agent.first_action(messages, model=agent.chat_model(body),
                                                               project_mode=project, stream=stream)
        route = agent.route_request(body, project_mode=project_mode, history=history, decide=decide)
        return body, route, sent, read

    def test_the_chosen_model_gets_tools_and_a_generic_prompt(self):
        body, route, sent, _ = self.route(FOUNDER_REQUEST, project('rust', True, True))
        payload = sent[0]
        self.assertEqual(payload['model'], 'qwen3.8:27b')
        self.assertIs(payload['think'], False)
        self.assertEqual([t['function']['name'] for t in payload['tools']], ['start_project', 'create_file', 'run_command', 'reply'])
        self.assertEqual(payload['messages'][-1], {'role': 'user', 'content': FOUNDER_REQUEST})
        prompt = (agent.SYSTEM + json.dumps(payload['tools'], ensure_ascii=False)).lower()
        for word in ('defender', 'attacker', 'contraffazione', 'permett', 'playground', 'kohonen', 'snake'):
            self.assertNotIn(word, prompt)
        for name in ('requests.json', 'heldout-h1.json', 'commands-c1.json', 'tuning.json'):
            for item in json.loads((ROOT / 'bench/routing' / name).read_text())['requests']:
                for phrase in item['text'].lower().split('. '):
                    if len(phrase) > 24:
                        self.assertNotIn(phrase, prompt)
        self.assertEqual(route['model'], 'qwen3.8:27b')
        self.assertEqual(agent.chat_model({'model': 'unknown'}), agent.DEFAULT_MODEL)
        self.assertEqual(agent.agent_model({'model': 'qwen3.6:35b-coding'}), 'qwen3.5:9b')
        self.assertEqual(agent.agent_model({'model': 'qwen3.8:27b'}), 'qwen3.8:27b')
        self.assertEqual(agent.agent_model({'model': 'qwen3.5:9b'}), 'qwen3.5:9b')

    def test_start_project_selects_the_developer_job_even_against_keywords(self):
        body, route, _, _ = self.route(FOUNDER_REQUEST, project('rust', True, True))
        self.assertEqual((route['route'], route['source'], route['keyword']), ('develop', 'model', 'file'))
        contract = developer.developer_request(body)
        self.assertEqual((contract['runtime'], contract['needs_launch'], contract['export_desktop']), ('rust', True, True))
        self.assertIsNone(files.requested_file(body))
        turn = {}
        self.assertEqual(reasoning.attach_decision(turn, body, 0).kind, 'developer')
        self.assertEqual((turn['route'], turn['route_source']), ('develop', 'model'))

    def test_text_is_an_answer_and_reading_stops_early(self):
        prompt = "Vorrei creare un'app Rust per il meteo, che ne pensi come idea?"
        self.assertIsNotNone(developer.developer_request({'user_message': prompt}, use_routes=False))
        reply = 'È una buona idea. ' * 40
        body, route, _, read = self.route(prompt, text(reply))
        self.assertEqual((route['route'], route['keyword']), ('chat', 'develop'))
        self.assertLess(len(read), len(reply) // 8)
        self.assertIsNone(developer.developer_request(body))
        self.assertIsNone(files.requested_file(body))
        self.assertNotEqual(reasoning.attach_decision({}, body, 0).kind, 'developer')

    def test_run_command_routes_to_the_chat_sandbox_and_sees_the_attachments(self):
        body = {'user_message': {'id': 'u1', 'content': 'Converti in mp4', 'files': [
                    {'type': 'file', 'id': 'f1', 'name': 'Vacanze 2026.MOV'}]}, 'model': 'qwen3.8:27b'}
        body, route, sent, _ = self.route('Converti in mp4', call('run_command',
                                          command='ffmpeg -i in/Vacanze_2026.MOV out/vacanze.mp4'), body=body)
        self.assertEqual((route['route'], route['command']), ('command', 'ffmpeg -i in/Vacanze_2026.MOV out/vacanze.mp4'))
        self.assertIn('in/Vacanze_2026.MOV', sent[0]['messages'][-1]['content'])
        self.assertIsNone(developer.developer_request(body))
        self.assertIsNone(files.requested_file(body))
        _, route, _, _ = self.route('Converti', call('run_command', command='  '))
        self.assertEqual(route['source'], 'unavailable')   # an empty command is no action

    def test_reply_tool_and_cut_off_calls(self):
        body, route, _, _ = self.route('Come stai?', call('reply', kind='question'))
        self.assertEqual((route['route'], route['reply']), ('chat', 'question'))
        self.assertIsNone(developer.developer_request(body))
        _, route, _, _ = self.route('Fammi un gestionale', [{'message': {'content': ''}, 'done': True, 'done_reason': 'length'}])
        self.assertEqual((route['source'], route['unavailable_reason']), ('unavailable', 'truncated'))
        self.assertTrue(agent.think_for('qwen3.5:9b'))
        self.assertFalse(agent.think_for('qwen3.8:27b'))
        self.assertFalse(agent.think_for('qwen3.6:35b-coding'))

    def test_reasoning_that_fills_the_cap_is_retried_once_without_it(self):
        # 0.2.14 native round, 2026-10-24: Light reasoned through its whole output cap on a request
        # with an attached CSV and the turn fell to chat; without reasoning it chose in 3-4 s.
        cut = [{'message': {'thinking': 'x'}}, {'message': {'content': ''}, 'done': True, 'done_reason': 'length'}]
        sent = []

        def stream(payload, timeout):
            sent.append(payload['think'])
            yield from (cut if payload['think'] else project('node'))
        action = agent.first_action([{'role': 'user', 'content': 'Mi scrivi un programma in Node?'}],
                                    model='qwen3.5:9b', stream=stream)
        self.assertEqual((action['route'], action['runtime'], sent), ('develop', 'node', [True, False]))
        sent.clear()
        with self.assertRaises(agent.AgentUnavailable):
            agent.first_action([{'role': 'user', 'content': 'x'}], model='qwen3.8:27b',
                               stream=lambda payload, timeout: (sent.append(payload['think']) or iter(cut)))
        self.assertEqual(sent, [False])

    def test_the_attachment_note_names_the_files_without_choosing_a_tool(self):
        # The note said "per run_command"; with it Light rewrote requested programs inside run_command
        # (attachments-a1 7/8 -> 8/8 without it, commands-c1 30/30 either way, 2026-10-24).
        import chat_commands
        note = chat_commands.attachment_note({'files': [{'type': 'file', 'id': 'a', 'name': 'invitati.csv'}]})
        self.assertIn('in/invitati.csv', note)
        self.assertNotIn('run_command', note)

    def test_create_file_takes_the_file_path_with_the_model_format(self):
        body, route, _, _ = self.route('Mi prepari il verbale della riunione da scaricare?', call('create_file', format='.PDF'))
        self.assertEqual(files.requested_file(body), {'operation': 'write_file', 'suffix': '.pdf'})
        self.assertIsNone(developer.developer_request(body))
        turn = {}
        reasoning.attach_decision(turn, body, 0)
        self.assertEqual(reasoning.progress_of(turn, 1)['label'], reasoning.FILE_PHASE_LABEL['inoltro'])
        body, _, _, _ = self.route('Una nota con la lista della spesa', call('create_file', format='exe'))
        self.assertEqual(files.requested_file(body)['suffix'], '.txt')

    def test_a_project_without_a_named_language_gets_python_or_rust_for_a_window(self):
        # S4, 2026-10-28: a person does not say "in Python" for a small converter; refusing the
        # request showed the input help instead of building it. A window needs Rust (macOS kit).
        body, _, _, _ = self.route('Fammi un programma per le ricette', project('unknown'))
        contract = developer.developer_request(body)
        self.assertNotIn('skill_error', contract)
        self.assertEqual((contract['runtime'], contract['prerequisites']), ('python', ['python3']))
        self.assertFalse(contract['needs_launch'])
        body, _, _, _ = self.route('Fammi un programma con una finestra per le ricette', project('unknown', True))
        contract = developer.developer_request(body)
        self.assertNotIn('skill_error', contract)
        self.assertEqual((contract['runtime'], contract['prerequisites']), ('rust', ['cargo', 'rustc']))
        self.assertTrue(contract['needs_launch'] and contract['needs_build'])
        for prompt in ('Fammi un convertitore in Python e in Rust', 'Fammi un convertitore in Go',
                       'Fammi un convertitore nella cartella /Users/giuseppe/Documenti'):
            with self.subTest(prompt=prompt):
                body, _, _, _ = self.route(prompt, project('unknown'))
                self.assertEqual(developer.developer_request(body)['skill_error'], 'input_invalid')

    def test_a_continuation_without_a_language_keeps_its_keyword_ancestor_runtime(self):
        first = 'Crea un progetto chiamato orto in Rust'
        follow = {'messages': [{'role': 'user', 'content': first},
                               {'role': 'assistant', 'content': 'Progetto pronto.'},
                               {'role': 'user', 'content': 'procedi'}]}
        self.route('procedi', project('unknown'), body=follow)
        contract = developer.developer_request(follow)
        self.assertEqual((contract['runtime'], contract['project_slug']), ('rust', 'orto'))
        self.assertIn(first, contract['request'])

    def test_no_action_in_time_continues_as_chat_and_says_so(self):
        for error in (urllib.error.URLError('timed out'), TimeoutError('timed out'), ValueError('bad json')):
            with self.subTest(error=type(error).__name__):
                body, route, _, _ = self.route(FOUNDER_REQUEST, error)
                self.assertEqual((route['route'], route['source']), ('chat', 'unavailable'))
                self.assertIn(route['unavailable_reason'], ('timeout', 'unreachable', 'invalid_response'))
                self.assertIsNone(developer.developer_request(body))
        for chunks in ([{'error': 'model not found'}], [{'message': {'content': ''}, 'done': True}],
                       call('unknown_tool') + []):
            with self.subTest(chunks=chunks):
                _, route, _, _ = self.route('Ciao', chunks)
                self.assertEqual(route['source'], 'unavailable')

    def test_project_mode_offers_only_start_project_and_always_selects_the_job(self):
        body, route, sent, _ = self.route('Un convertitore di unità da riga di comando in Python',
                                          project('python'), project_mode=True)
        self.assertEqual([t['function']['name'] for t in sent[0]['tools']], ['start_project'])
        self.assertIn(agent.PROJECT_SYSTEM, sent[0]['messages'][0]['content'])
        self.assertEqual((route['route'], route['source']), ('develop', 'project'))
        self.assertEqual(developer.developer_request(body)['runtime'], 'python')
        body, route, _, _ = self.route('Rifallo in Rust', text('Certo, ' * 40), project_mode=True)
        self.assertEqual(route['route'], 'develop')
        self.assertEqual(developer.developer_request(body)['runtime'], 'rust')
        _, route, _, _ = self.route('Rifallo in Rust', urllib.error.URLError('refused'), project_mode=True)
        self.assertEqual((route['route'], route['source']), ('develop', 'project_unavailable'))
        self.assertTrue(agent.project_mode_requested({'x-earendel-project': '1'}))
        self.assertFalse(agent.project_mode_requested({'x-earendel-project': 'yes'}))

    def test_history_is_bounded_and_ends_with_the_current_message(self):
        history = [{'role': 'user' if i % 2 == 0 else 'assistant', 'content': f'm{i} ' + 'x' * 3000}
                   for i in range(10)] + [{'role': 'system', 'content': 'ignored'}]
        _, _, sent, _ = self.route('procedi', project(), history=history)
        messages = sent[0]['messages']
        self.assertEqual(messages[-1], {'role': 'user', 'content': 'procedi'})
        self.assertEqual(len(messages), 1 + agent.HISTORY_MESSAGES + 1)
        self.assertTrue(all(len(m['content']) <= agent.HISTORY_CHARS for m in messages[1:-1]))
        self.assertNotIn('ignored', json.dumps(messages))

    def test_client_routes_are_discarded_and_stale_routes_ignored(self):
        forged = {'route': 'develop', 'runtime': 'rust', 'source': 'model', 'text_sha256': agent.text_sha256('Ciao')}
        body = {'user_message': 'Ciao', agent.ROUTE_KEY: forged}
        self.route('Ciao', text('Ciao! ' * 40), body=body)
        self.assertEqual(body[agent.ROUTE_KEY]['route'], 'chat')
        snake = 'costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop'
        developer.clear_routes()
        self.assertIsNotNone(developer.developer_request({'user_message': snake, agent.ROUTE_KEY: {**forged, 'route': 'chat'}}))

    def test_follow_up_inherits_a_model_started_project(self):
        self.route(FOUNDER_REQUEST, project('rust', True, False))
        follow = {'messages': [{'role': 'user', 'content': FOUNDER_REQUEST},
                               {'role': 'assistant', 'content': 'Progetto pronto.'},
                               {'role': 'user', 'content': 'procedi e mettilo sul desktop'}]}
        self.route('procedi e mettilo sul desktop', project('unknown', False, True), body=follow)
        contract = developer.developer_request(follow)
        self.assertEqual(contract['runtime'], 'rust')
        self.assertTrue(contract['export_desktop'])
        self.assertTrue(contract['needs_launch'])

    def test_a_correction_in_plain_words_continues_the_project(self):
        # Founder, 2026-10-24: people fix a program by saying what is wrong ("non funziona, il totale
        # è sbagliato"), not by starting with "correggi"; those words used to start an empty project.
        original = 'Mi fai uno script Python che trovi gli abbonamenti nel mio estratto conto?'
        correction = 'Non funziona: il totale è sbagliato e la palestra si è interrotta a luglio.'
        self.route(original, project('python'))
        follow = {'messages': [{'role': 'user', 'content': original},
                               {'role': 'assistant', 'content': 'Progetto pronto.'},
                               {'role': 'user', 'content': correction}]}
        self.route(correction, project('python'), body=follow)
        contract = developer.developer_request(follow)
        self.assertIn(original, contract['request'])
        self.assertIn(correction, contract['request'])
        self.assertTrue(contract.get('continues'))
        # A new program in the same chat is a new project.
        fresh = 'Ora fammi un nuovo script Python che conti le parole di un testo.'
        follow['messages'][-1] = {'role': 'user', 'content': fresh}
        self.route(fresh, project('python'), body=follow)
        self.assertFalse(developer.developer_request(follow).get('continues'))
        # Another language is another program: no continuation.
        other = 'Adesso fammi un gioco in Rust con una finestra.'
        follow['messages'][-1] = {'role': 'user', 'content': other}
        self.route(other, project('rust', True), body=follow)
        contract = developer.developer_request(follow)
        self.assertNotIn(original, contract['request'])
        self.assertFalse(contract.get('continues'))

    def test_the_model_is_told_the_chat_already_has_a_project(self):
        # 0.2.13 native round, 2026-10-24: a correction of a delivered script with its CSV attached
        # was read by Light as "I have not created the script yet"; it wrote the whole script into
        # run_command, ran out of tokens and the turn fell to chat.
        original = 'Mi fai uno script Python che legga i rifornimenti e calcoli i km/l?'
        correction = 'Funziona, ma i mesi sono in inglese: li voglio in italiano.'
        _, _, sent, _ = self.route(original, project('python'))
        self.assertNotIn('consegnato', sent[0]['messages'][-1]['content'])
        follow = {'model': 'qwen3.8:27b',
                  'messages': [{'role': 'user', 'content': original},
                               {'role': 'assistant', 'content': 'Progetto verificato.'},
                               {'role': 'user', 'content': correction}]}
        _, _, sent, _ = self.route(correction, project('python'), body=follow)
        last = sent[0]['messages'][-1]['content']
        self.assertTrue(last.startswith(correction))
        self.assertIn('python', last)
        self.assertIn('consegnato', last)
        # After a chat answer the chat has no open project to point to.
        chat = 'Grazie, come si calcola il consumo medio a mano?'
        follow['messages'] += [{'role': 'assistant', 'content': 'Fatto.'}, {'role': 'user', 'content': chat}]
        self.route(chat, text('Si divide ' * 30), body=follow)
        later = {'model': 'qwen3.8:27b', 'messages': follow['messages'] + [
            {'role': 'assistant', 'content': 'Si divide.'}, {'role': 'user', 'content': 'E per i mesi?'}]}
        _, _, sent, _ = self.route('E per i mesi?', text('Si divide ' * 30), body=later)
        self.assertNotIn('consegnato', sent[0]['messages'][-1]['content'])

    def test_the_native_app_note_comes_from_the_saved_history(self):
        # The native app sends only the current message; earlier turns come as history.
        original = 'Mi scrivi un programma in Node che conti i confermati per tavolo?'
        self.route(original, project('node'))
        native = {'model': 'qwen3.8:27b', 'messages': [],
                  'user_message': {'id': 'u2', 'role': 'user', 'content': 'I conti tornano, ma voglio i numeri.', 'parentId': 'a1'}}
        history = [{'role': 'user', 'content': original}, {'role': 'assistant', 'content': 'Progetto verificato.'}]
        _, _, sent, _ = self.route('', project('node'), body=native, history=history)
        self.assertIn('consegnato', sent[0]['messages'][-1]['content'])

    def test_a_folder_the_program_will_read_is_not_where_the_project_goes(self):
        # 0.2.17 native round, 2026-10-24: "Io lo userei su cartelle come questa: /private/tmp/…" was
        # refused with the generic project help; the path rule is for where the project is made.
        use = ('Mi scrivi in Rust un programma che conti le righe di codice di una cartella? '
               'Io lo userei su cartelle come questa: /Users/someone/code/progetti')
        body, _, _, _ = self.route(use, project('rust'))
        contract = developer.developer_request(body)
        self.assertNotIn('skill_error', contract)
        self.assertNotIn('/Users/someone', contract['request'])
        self.assertIn('cartella della persona', contract['request'])
        for place in ('Crea un progetto Rust in /Users/someone/code',
                      'Fammi uno script Python nella cartella /tmp/lavoro che rinomini le foto'):
            with self.subTest(place=place):
                developer.clear_routes()
                body, _, _, _ = self.route(place, project('rust' if 'Rust' in place else 'python'))
                self.assertEqual(developer.developer_request(body)['skill_error'], 'input_invalid')

    def test_project_routes_survive_a_restart_of_the_app(self):
        # A person tries the program and writes the correction after reopening Earendel; the
        # routes lived only in memory, so the correction started an empty project.
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'routes.json'
        agent.load_routes(path)
        self.addCleanup(setattr, agent, 'ROUTES_FILE', None)
        original = 'Mi scrivi un programma in Node che conti i confermati per tavolo?'
        self.route(original, project('node', task='Contare i confermati per tavolo'))
        self.route('Come stai?', text('Bene, grazie! ' * 20))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('confermati', path.read_text())   # hashes and decisions, never the words
        developer.clear_routes()                            # the app quits
        self.assertIsNone(developer.route_of({}, original))
        agent.load_routes(path)                             # and starts again
        self.assertEqual(developer.route_of({}, original)['runtime'], 'node')
        self.assertIsNone(developer.route_of({}, 'Come stai?'))
        follow = {'messages': [{'role': 'user', 'content': original}, {'role': 'assistant', 'content': 'Fatto.'},
                               {'role': 'user', 'content': 'I conti tornano, ma voglio i numeri.'}]}
        self.route('', project('node'), body=follow)
        self.assertTrue(developer.developer_request(follow).get('continues'))

    def test_open_webui_filter_follows_the_route_in_the_body(self):
        prompt = "Vorrei creare un'app Rust per il meteo, che ne pensi come idea?"
        body, _, _, _ = self.route(prompt, text('Bella idea. ' * 30))
        body['messages'] = [{'role': 'user', 'content': prompt}]
        self.assertIs(asyncio.run(budget.Filter().inlet(body, __metadata__={})), body)
        developer.clear_routes()  # a direct Open WebUI call without a route keeps the guard
        with self.assertRaises(ValueError):
            asyncio.run(budget.Filter().inlet({'messages': [{'role': 'user', 'content': prompt}]}, __metadata__={}))

    def test_filter_source_carries_the_route_reader(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('agent_pins', ROOT / 'scripts/pin-chat-models.py')
        pins = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pins)
        source = pins.budget_source()
        self.assertIn('def route_of(', source)
        compile(source, 'budget', 'exec')

    def test_task_module_asks_the_model_only_for_authenticated_requests(self):
        from unittest.mock import patch
        import task_loop
        raw = json.dumps({'user_message': 'Ciao', 'model': 'qwen3.5:9b',
                          agent.ROUTE_KEY: {'route': 'develop'}}).encode()
        seen = []
        def fake(body, project, history):
            seen.append(project)
            body[agent.ROUTE_KEY] = {'route': 'chat'}
            return {'route': 'chat', 'source': 'model', 'keyword': 'chat'}
        with patch.object(task_loop.chat_agent, 'route_request', fake):
            anonymous = json.loads(asyncio.run(task_loop.route_entry(raw, {})))
            self.assertEqual(seen, [])
            self.assertNotIn(agent.ROUTE_KEY, anonymous)  # a forged route is still discarded
            signed = json.loads(asyncio.run(task_loop.route_entry(
                raw, {'authorization': 'Bearer t', 'x-earendel-project': '1'})))
            self.assertEqual(seen, [True])
            self.assertEqual(signed[agent.ROUTE_KEY], {'route': 'chat'})
            self.assertEqual(task_loop.ROUTING, {})

    @unittest.skipUnless(os.environ.get('EARENDEL_LIVE_AGENT'), 'live model check (EARENDEL_LIVE_AGENT=<model>)')
    def test_live_model_starts_the_project_for_the_founder_request(self):
        body = {'user_message': FOUNDER_REQUEST, 'model': os.environ['EARENDEL_LIVE_AGENT']}
        route = agent.route_request(body)
        self.assertEqual((route['route'], route['source']), ('develop', 'model'), route)
        contract = developer.developer_request(body)
        self.assertEqual((contract['runtime'], contract['needs_launch'], contract['export_desktop']), ('rust', True, True))


if __name__ == '__main__':
    unittest.main()
