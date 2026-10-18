"""Model-based request routing: the route decides, keywords only when no model answers."""
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as budget
import developer_intent as developer
import file_contract as files
import reasoning
import request_router as router
from test_developer_intent import FOUNDER_REQUEST


def answer(route='chat', runtime='none', graphical=False, desktop=False, forbids=False, file_format=''):
    return {'message': {'content': json.dumps({
        'forbids_action': forbids, 'route': route, 'runtime': runtime, 'graphical': graphical,
        'desktop': desktop, 'file_format': file_format})}}


class RequestRouterTests(unittest.TestCase):
    def tearDown(self):
        developer.clear_routes()

    def route(self, text, reply, **kwargs):
        body = {'user_message': text}
        sent = []

        def post(payload, timeout):
            sent.append(payload)
            if isinstance(reply, Exception):
                raise reply
            return reply
        route = router.route_request(body, classify_fn=lambda t, p: router.classify(t, p, post=post), **kwargs)
        return body, route, sent

    def test_prompt_is_generic_and_asks_for_the_whole_form_without_thinking(self):
        body, route, sent = self.route(FOUNDER_REQUEST, answer('develop', 'rust', True, True))
        payload = sent[0]
        self.assertEqual(payload['model'], router.ROUTER_MODEL)
        self.assertIs(payload['think'], False)
        self.assertEqual(payload['options']['temperature'], 0)
        self.assertEqual(payload['format'], router.SCHEMA)
        self.assertEqual(payload['messages'][1]['content'], FOUNDER_REQUEST)
        # No request text from the failing case or the evaluation set in the prompt.
        evaluation = json.loads((ROOT / 'bench/routing/requests.json').read_text())
        for item in evaluation['requests']:
            for phrase in item['text'].lower().split('. '):
                if len(phrase) > 24:
                    self.assertNotIn(phrase, router.SYSTEM.lower())
        for word in ('defender', 'attacker', 'contraffazione', 'permett', 'playground'):
            self.assertNotIn(word, router.SYSTEM.lower())
        self.assertLess(len(router.SYSTEM), 1800)

    def test_model_route_overrules_keywords_both_ways(self):
        body, route, _ = self.route(FOUNDER_REQUEST, answer('develop', 'rust', True, True))
        self.assertEqual(route['source'], 'model')
        contract = developer.developer_request(body)
        self.assertEqual((contract['runtime'], contract['needs_launch'], contract['export_desktop']), ('rust', True, True))
        self.assertIsNone(files.requested_file(body))
        turn = {}
        self.assertEqual(reasoning.attach_decision(turn, body, 0).kind, 'developer')
        self.assertEqual((turn['route'], turn['route_source']), ('develop', 'model'))
        # A request the keyword rules call development, routed to chat by the model.
        text = "Vorrei creare un'app Rust per il meteo, che ne pensi come idea?"
        self.assertIsNotNone(developer.developer_request({'user_message': text}, use_routes=False))
        body, route, _ = self.route(text, answer('chat', 'rust'))
        self.assertIsNone(developer.developer_request(body))
        self.assertIsNone(files.requested_file(body))
        self.assertNotEqual(reasoning.attach_decision({}, body, 0).kind, 'developer')

    def test_forbidding_arc_to_act_is_chat_even_if_the_form_says_develop(self):
        body, route, _ = self.route('Non modificare niente, spiegami il codice del progetto Rust',
                                    answer('develop', 'rust', forbids=True))
        self.assertEqual(route['route'], 'chat')
        self.assertIsNone(developer.developer_request(body))

    def test_file_route_uses_the_model_format_and_never_starts_a_project(self):
        body, route, _ = self.route('Mi prepari il verbale della riunione di oggi da scaricare?',
                                    answer('file', file_format='PDF'))
        self.assertEqual(files.requested_file(body), {'operation': 'write_file', 'suffix': '.pdf'})
        self.assertIsNone(developer.developer_request(body))
        turn = {}
        reasoning.attach_decision(turn, body, 0)
        self.assertEqual(reasoning.progress_of(turn, 1)['label'], reasoning.FILE_PHASE_LABEL['inoltro'])
        body, _, _ = self.route('Crea una nota con la lista della spesa', answer('file', file_format='exe'))
        self.assertEqual(files.requested_file(body)['suffix'], '.txt')

    def test_unavailable_model_falls_back_to_keywords_and_says_so(self):
        for error in (urllib.error.URLError('timed out'), TimeoutError('timed out'), ValueError('bad json')):
            with self.subTest(error=type(error).__name__):
                body, route, _ = self.route(FOUNDER_REQUEST.replace(' che non permettoo la modifica', ''), error)
                self.assertTrue(route['source'].endswith('fallback'))
                self.assertIn(route['fallback_reason'], ('timeout', 'unreachable', 'invalid_response'))
                self.assertEqual(route['route'], 'develop')
                self.assertEqual(developer.developer_request(body)['runtime'], 'rust')
        for reply in ({'error': 'model not found'}, {'message': {'content': '{"route": "maybe"}'}},
                      {'message': {'content': 'not json'}}):
            with self.subTest(reply=reply):
                _, route, _ = self.route('Ciao, come stai?', reply)
                self.assertEqual((route['source'], route['route']), ('fallback', 'chat'))

    def test_project_mode_always_selects_the_developer_job(self):
        body, route, _ = self.route('Un convertitore di unità da riga di comando in Python', answer('chat', 'python'),
                                    project_mode=True)
        self.assertEqual((route['route'], route['source']), ('develop', 'project'))
        self.assertEqual(developer.developer_request(body)['runtime'], 'python')
        # Without a model the fields come from keywords, but the job is still selected.
        body, route, _ = self.route('Spiegami come funziona e poi rifallo in Rust', urllib.error.URLError('refused'),
                                    project_mode=True)
        self.assertEqual((route['route'], route['source']), ('develop', 'project_fallback'))
        self.assertEqual(developer.developer_request(body)['runtime'], 'rust')
        # No runtime anywhere: the job asks for it instead of guessing.
        body, _, _ = self.route('Fammi un programma per le ricette', answer('chat'), project_mode=True)
        self.assertEqual(developer.developer_request(body)['skill_error'], 'input_invalid')
        self.assertTrue(router.project_mode_requested({'x-earendel-project': '1'}))
        self.assertFalse(router.project_mode_requested({'x-earendel-project': 'yes'}))
        self.assertFalse(router.project_mode_requested({}))

    def test_single_model_macs_route_with_the_conversation_model(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {'OLLAMA_MAX_LOADED_MODELS': '1'}):
            self.assertEqual(router.router_model('qwen3.8:27b'), 'qwen3.8:27b')
            self.assertEqual(router.router_model('other'), router.ROUTER_MODEL)
        with patch.dict(os.environ, {'OLLAMA_MAX_LOADED_MODELS': '2'}):
            self.assertEqual(router.router_model('qwen3.8:27b'), router.ROUTER_MODEL)

    def test_client_routes_are_discarded_and_stale_routes_ignored(self):
        forged = {'route': 'develop', 'runtime': 'rust', 'source': 'model',
                  'text_sha256': router.text_sha256('Ciao')}
        body = {'user_message': 'Ciao', router.ROUTE_KEY: forged}
        router.route_request(body, classify_fn=lambda *_: {**forged, 'route': 'chat', 'forbids_action': False,
                                                            'graphical': False, 'desktop': False, 'file_format': ''})
        self.assertEqual(body[router.ROUTE_KEY]['route'], 'chat')
        # A route for another text never applies to this one.
        stale = {'user_message': SNAKE_OTHER, router.ROUTE_KEY: {**forged, 'route': 'chat'}}
        developer.clear_routes()
        self.assertIsNotNone(developer.developer_request(stale))

    def test_follow_up_inherits_a_model_routed_ancestor(self):
        self.route(FOUNDER_REQUEST, answer('develop', 'rust', True, False))
        follow = {'messages': [{'role': 'user', 'content': FOUNDER_REQUEST},
                               {'role': 'assistant', 'content': 'Progetto pronto.'},
                               {'role': 'user', 'content': 'procedi e mettilo sul desktop'}]}
        router.route_request(follow, classify_fn=lambda *_: {'route': 'chat', 'forbids_action': False, 'runtime': None,
                                                              'graphical': False, 'desktop': True, 'file_format': ''})
        contract = developer.developer_request(follow)
        self.assertEqual(contract['runtime'], 'rust')
        self.assertTrue(contract['export_desktop'])
        self.assertTrue(contract['needs_launch'])

    def test_open_webui_filter_follows_the_route_in_the_body(self):
        text = "Vorrei creare un'app Rust per il meteo, che ne pensi come idea?"
        body, _, _ = self.route(text, answer('chat'))
        body['messages'] = [{'role': 'user', 'content': text}]
        result = asyncio.run(budget.Filter().inlet(body, __metadata__={}))
        self.assertIs(result, body)
        # Without a route (a direct Open WebUI call, another process) the keyword guard applies.
        developer.clear_routes()
        with self.assertRaises(ValueError):
            asyncio.run(budget.Filter().inlet({'messages': [{'role': 'user', 'content': text}]}, __metadata__={}))

    def test_filter_source_carries_the_route_reader(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('router_pins', ROOT / 'scripts/pin-chat-models.py')
        pins = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pins)
        source = pins.budget_source()
        self.assertIn('def route_of(', source)
        compile(source, 'budget', 'exec')

    @unittest.skipUnless(os.environ.get('EARENDEL_LIVE_ROUTER') == '1', 'live Arc Light check (EARENDEL_LIVE_ROUTER=1)')
    def test_live_light_routes_the_founder_request_to_the_developer_job(self):
        body = {'user_message': FOUNDER_REQUEST}
        route = router.route_request(body)
        self.assertEqual(route['source'], 'model', route)
        contract = developer.developer_request(body)
        self.assertEqual((contract['runtime'], contract['needs_launch'], contract['export_desktop']), ('rust', True, True))


SNAKE_OTHER = 'costruiscimi un gioco giocabile di snake in rust e mettimi l eseguibile sul desktop'

if __name__ == '__main__':
    unittest.main()
