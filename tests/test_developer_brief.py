"""Spec first (M1.8): brief before code, original kept, questions only when they change the result."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_brief as brief_mod
import developer_intent
import developer_review_v2 as review_v2
import developer_runtime as runtime
from test_developer_tools import MemoryWorkspace, Scripted, call, contract, turn, verdict
from developer_tools import ToolLoopJob

BRIEF = {'goal': 'Uno strumento che conta i colori.', 'requirements': ['Legge lo schermo due volte al secondo.',
         'Mostra il conteggio in una finestra.'], 'interfaces': ['finestra'], 'constraints': ['offline'],
         'acceptance': ['Su quattro colori mostra 4.'], 'open_questions': [
             {'question': 'Che tema?', 'changes_result': False, 'default': 'tema scuro'}]}
BLOCKING = {**BRIEF, 'open_questions': [{'question': 'Per macOS o per Windows?', 'changes_result': True, 'default': ''}]}


class BriefModule(unittest.TestCase):
    def test_validation_keeps_complete_briefs_and_rejects_empty_ones(self):
        self.assertEqual(brief_mod.validate(BRIEF)['requirements'], BRIEF['requirements'])
        for bad in (None, [], {**BRIEF, 'goal': ''}, {**BRIEF, 'requirements': []}, {**BRIEF, 'acceptance': 'x'}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                brief_mod.validate(bad)
        cleaned = brief_mod.validate({**BRIEF, 'open_questions': [{'question': ' Q? ', 'changes_result': 'yes'}, 'x']})
        self.assertEqual(cleaned['open_questions'], [{'question': 'Q?', 'changes_result': False, 'default': ''}])

    def test_chat_texts_show_the_understanding_and_ask_only_blocking_questions(self):
        text = brief_mod.understood(BRIEF)
        self.assertTrue(text.startswith('Ecco cosa preparo: Uno strumento che conta i colori.'))
        self.assertIn('1. Legge lo schermo', text)
        self.assertIn('tema scuro', text)
        self.assertEqual(brief_mod.blocking_questions(BRIEF), [])
        asked = brief_mod.questions_text(BLOCKING)
        self.assertIn('Prima di scrivere il codice mi serve sapere:', asked)
        self.assertIn('1. Per macOS o per Windows?', asked)

    def test_prompt_is_generic(self):
        prompt = brief_mod.BRIEF_INSTRUCTION.lower()
        for word in ('kohonen', 'snake', 'mlp', 'defender', 'contraffazione', 'hexdump', 'modbus', 'ffmpeg'):
            self.assertNotIn(word, prompt)
        for path in (ROOT / 'bench/tasks').glob('*/request.txt'):
            for phrase in path.read_text().lower().split('. '):
                if len(phrase) > 30:
                    self.assertNotIn(phrase, prompt)

    def test_make_brief_asks_for_structured_output_and_rejects_non_json(self):
        seen = {}

        async def chat(model, messages, tools, timeout, format_schema=None, num_predict=None):
            if not seen:  # the brief itself; a second call checks it against the request
                seen.update(model=model, messages=messages, format=format_schema, tokens=num_predict)
            return {'content': json.dumps(BRIEF)}, {'eval_count': 1}
        value, _ = asyncio.run(brief_mod.make_brief('m', 'Conta i colori', 'rust', chat=chat))
        self.assertEqual(value['goal'], BRIEF['goal'])
        self.assertEqual(seen['format'], brief_mod.BRIEF_SCHEMA)
        self.assertIn('<request>\nConta i colori\n</request>', seen['messages'][1]['content'])

        async def junk(*args, **kwargs):
            return {'content': 'not json'}, {}
        with self.assertRaises(ValueError):
            asyncio.run(brief_mod.make_brief('m', 'x', 'rust', chat=junk))


class ToolLoopWithBrief(unittest.IsolatedAsyncioTestCase):
    async def job(self, brief, turns, **extra):
        notes = []

        async def notify(text):
            notes.append(text)

        async def briefer(model, request, runtime_name, timeout):
            if isinstance(brief, Exception):
                raise brief
            return brief, {'eval_count': 1}

        async def reviewer(model, messages, timeout):
            return verdict(), {}
        cls = type('BriefJob', (ToolLoopJob,), {'brief_first': True})
        chat = Scripted(turns)
        job = cls(MemoryWorkspace(), contract(**extra), 'm', chat=chat, reviewer=reviewer, notify=notify, briefer=briefer)
        result = await job.run()
        return job, result, chat, notes

    async def test_brief_goes_after_the_original_request_and_the_chat_shows_it(self):
        source = 'fn main() {}\n#[cfg(test)] mod tests { #[test] fn t() {} }'
        job, result, chat, notes = await self.job(BRIEF, [turn(call('write_file', path='main.rs', content=source)),
                                                          turn(call('finish', summary='done'))])
        opening = chat.seen[0][1]['content']
        self.assertLess(opening.index('<request>'), opening.index('<brief'))
        self.assertIn('Legge lo schermo due volte al secondo.', opening)
        self.assertIn('request is authoritative', opening)
        self.assertTrue(any(n.startswith('Ecco cosa preparo:') for n in notes))
        self.assertEqual(job.history[0]['phase'], 'brief')
        self.assertTrue(result['ok'])

    async def test_a_question_that_changes_the_result_stops_before_any_code(self):
        job, result, chat, _ = await self.job(BLOCKING, [])
        self.assertEqual(result['reason'], 'needs_clarification')
        self.assertEqual(result['brief']['open_questions'][0]['question'], 'Per macOS o per Windows?')
        self.assertEqual(chat.seen, [])                      # no coding turn happened
        job, result, chat, _ = await self.job(BLOCKING, [turn(call('finish', summary='x'))] + [turn()] * 3,
                                              clarified=True)
        self.assertNotEqual(result.get('reason'), 'needs_clarification')

    async def test_a_failed_brief_never_blocks_the_job(self):
        job, result, chat, _ = await self.job(ValueError('invalid_brief'), [turn()] * 3)
        self.assertEqual(job.history[0], {'phase': 'brief', 'ok': False, 'reason': 'invalid_brief'})
        self.assertNotIn('<brief', chat.seen[0][1]['content'])

    def test_the_apps_job_class_turns_the_brief_on(self):
        with patch.object(runtime.developer_settings, 'engine', return_value='tools'), \
             patch.object(runtime.heavy_model, 'inventory', return_value={}):
            chosen = runtime.developer_job_class({'runtime': 'python'})
        self.assertTrue(chosen.brief_first)
        self.assertFalse(ToolLoopJob.brief_first)


class ReviewerWithBrief(unittest.TestCase):
    def test_requirements_come_from_the_request_and_the_brief_only_helps_reading_the_code(self):
        # 0.2.20 native round, 2026-10-25: the brief of a guest-list correction invented "any other value
        # is 'non risposto'"; extraction copied it from the brief (replayed: with the brief 1/1, without
        # 0/1) and the review twice rejected a program that kept "no" apart, until Arc broke it.
        messages = review_v2.extract_messages('Conta i colori', 'rust')
        self.assertNotIn('<brief', messages[1]['content'])
        context = review_v2.render_context('Conta i colori', 'rust', 'development', {'main.rs': 'fn main(){}'}, None, [], BRIEF)
        self.assertLess(context.index('<request>'), context.index('<brief'))


class Clarification(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        developer_intent.clear_routes()

    async def test_task_module_routes_an_answer_by_receipt_without_asking_the_model(self):
        import task_loop
        receipt = {'state': 'needs_clarification', 'chat_id': 'chat-1', 'request': 'Originale in Python',
                   'runtime': 'python', 'graphical': False, 'desktop': True}
        raw = json.dumps({'chat_id': 'chat-1', 'model': 'qwen3.5:9b',
                          'user_message': {'id': 'u2', 'parentId': 'assistant-1', 'content': 'Per macOS.'}}).encode()

        async def pending(loop, body, headers):
            return receipt
        with patch.object(task_loop.developer_runtime, 'pending_clarification', pending), \
             patch.object(task_loop.chat_agent, 'route_request', side_effect=AssertionError('model asked')):
            body = json.loads(await task_loop.route_entry(raw, {'authorization': 'Bearer t'}))
        route = body['earendel_route']
        self.assertEqual((route['route'], route['source'], route['clarifies']), ('develop', 'clarification', 'Originale in Python'))
        self.assertTrue(developer_intent.developer_request(body)['clarified'])

    def test_the_answer_continues_from_the_original_request(self):
        answer = 'Per macOS.'
        route = {'route': 'develop', 'runtime': 'rust', 'graphical': True, 'desktop': True, 'source': 'clarification',
                 'clarifies': 'Costruisci un contatore di colori in Rust.', 'parent_id': 'assistant-1',
                 'text_sha256': hashlib.sha256(answer.encode()).hexdigest()}
        user = {'id': 'u2', 'content': answer, 'parentId': 'assistant-1'}
        result = developer_intent.developer_request({'user_message': user, 'earendel_route': route})
        self.assertTrue(result['request'].startswith('Costruisci un contatore di colori in Rust.'))
        self.assertTrue(result['request'].endswith('Per macOS.'))
        self.assertTrue(result['clarified'])
        self.assertEqual((result['runtime'], result['needs_launch'], result['export_desktop']), ('rust', True, True))

    def test_a_clarification_never_leaves_its_own_body(self):
        answer = 'Sì'
        route = {'route': 'develop', 'runtime': 'python', 'source': 'clarification', 'clarifies': 'Richiesta privata',
                 'parent_id': 'assistant-1', 'text_sha256': hashlib.sha256(answer.encode()).hexdigest()}
        developer_intent.remember_route(answer, route)   # even if something cached it
        for body in ({'user_message': answer},                                   # another body, same words
                     {'user_message': {'content': answer, 'parentId': 'assistant-9'}, 'earendel_route': route},
                     {'user_message': {'content': answer, 'parentId': 'assistant-1'},
                      'earendel_route': {**route, 'source': 'model'}}):          # not a host clarification
            with self.subTest(body=body):
                contract = developer_intent.developer_request(body)
                self.assertTrue(contract is None or 'Richiesta privata' not in contract['request'])

    async def test_only_a_host_receipt_in_the_same_chat_marks_an_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = Path(tmp) / hashlib.sha256(b'user-1').hexdigest()[:24] / '.earendel-jobs'
            records.mkdir(parents=True)
            receipt = {'state': 'needs_clarification', 'chat_id': 'chat-1', 'request': 'Originale', 'runtime': 'python'}
            (records / (hashlib.sha256(b'assistant-1').hexdigest() + '.json')).write_text(json.dumps(receipt))

            async def exchange(method, path, headers, body, timeout=None):
                return 200, {}, json.dumps({'id': 'user-1'}).encode()
            loop = SimpleNamespace(auth_from=lambda h: {'authorization': 'x'} if h else {}, exchange=exchange)
            body = {'chat_id': 'chat-1', 'user_message': {'id': 'u2', 'parentId': 'assistant-1', 'content': 'Sì'}}
            with patch.dict(os.environ, {'EARENDEL_PROJECTS_DIR': tmp}):
                found = await runtime.pending_clarification(loop, body, {'authorization': 'x'})
                self.assertEqual(found['request'], 'Originale')
                for changed in ({**body, 'chat_id': 'other'},
                                {**body, 'user_message': {**body['user_message'], 'parentId': 'assistant-2'}}):
                    self.assertIsNone(await runtime.pending_clarification(loop, changed, {'authorization': 'x'}))
                self.assertIsNone(await runtime.pending_clarification(loop, body, {}))
                (records / (hashlib.sha256(b'assistant-1').hexdigest() + '.json')).write_text(
                    json.dumps({**receipt, 'state': 'verified_build'}))
                self.assertIsNone(await runtime.pending_clarification(loop, body, {'authorization': 'x'}))

    async def test_run_owned_publishes_the_questions_and_keeps_the_original(self):
        declared = []

        class Job:
            def __init__(self, *args, **kwargs):
                self.deadline, self.cancel, self.support, self.progress_observer = 10 ** 12, asyncio.Event(), None, None

            async def run(self):
                return {'ok': False, 'reason': 'needs_clarification', 'brief': BLOCKING, 'history': []}

        async def exchange(*args, **kwargs):
            return 200, {}, b'{}'

        async def declare_message(chat_id, message_id, auth, text, **kwargs):
            declared.append(text)
            return True
        workspace = SimpleNamespace(admission=lambda: asyncio.sleep(0, {'ok': True, 'prerequisites': {'tools': {'python': '/x'}}}))
        loop = SimpleNamespace(exchange=exchange, declare_message=declare_message, remember=lambda turn: None)
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / 'job.json'
            turn_state = {'developer_contract': {'request': 'Originale', 'runtime': 'python', 'needs_launch': False,
                                                 'export_desktop': True}, 'developer_job_class': Job,
                          'chat_id': 'chat-1', 'message_id': 'assistant-1', 'auth': {}, 'deadline': 10 ** 12,
                          'started_at': 0, 'stopped_event': asyncio.Event()}
            await runtime.run_owned(loop, {'model': 'm'}, turn_state, workspace, record, {'request_sha256': 'x'})
            saved = json.loads(record.read_text())
        self.assertEqual(saved['state'], 'needs_clarification')
        self.assertEqual((saved['request'], saved['runtime'], saved['desktop']), ('Originale', 'python', True))
        self.assertIn('Prima di scrivere il codice mi serve sapere:', declared[-1])
        self.assertEqual(turn_state['outcome'], 'risposta')



class RequestLanguageTests(unittest.TestCase):
    def test_the_brief_works_in_english_and_speaks_to_the_person_in_their_language(self):
        # 2026-10-25 bench, Italian requests, same code: English brief 2 passes of 3 comparable pairs, Italian 0;
        # an Italian brief also invented a rule ("any other value is non risposto") the English one did not.
        import developer_brief
        text = 'Mi fai uno script Python che prende una cartella di foto e le rinomina con la data?'
        self.assertEqual(developer_brief.request_language(text), 'Italian')
        content = developer_brief.brief_messages(text, 'python')[1]['content']
        self.assertIn('The person writes in Italian', content)
        self.assertIn('in English', content)
        self.assertIn('the summary and the open questions (question and default) in Italian', content)
        self.assertIsNone(developer_brief.request_language('ok'))

    def test_the_bench_can_ask_for_a_brief_in_the_persons_language(self):
        import developer_brief
        text = 'Mi fai uno script Python che prende una cartella di foto e le rinomina con la data?'
        with patch.dict(os.environ, {'EARENDEL_BRIEF_LANGUAGE': 'Italian'}):
            self.assertIn('write every field of the brief in Italian',
                          developer_brief.brief_messages(text, 'python')[1]['content'])

    def test_the_chat_shows_the_summary_in_the_persons_language(self):
        import developer_brief
        brief = developer_brief.validate({'goal': 'Rename photos by date.', 'summary': 'Rinomino le foto con la data.',
                                          'requirements': ['Read EXIF dates.'], 'interfaces': [], 'constraints': [],
                                          'acceptance': [], 'open_questions': []})
        shown = developer_brief.understood(brief)
        self.assertIn('Rinomino le foto con la data.', shown)
        self.assertNotIn('Read EXIF dates.', shown)
        without = developer_brief.validate({'goal': 'G', 'requirements': ['R'], 'interfaces': [], 'constraints': [],
                                            'acceptance': [], 'open_questions': []})
        self.assertIn('1. R', developer_brief.understood(without))   # older briefs keep the list


class QuestionsAreAboutWhatNotHow(unittest.TestCase):
    def test_technical_choices_are_never_asked(self):
        # 0.2.10 native chat (2026-10-23): a times-tables window app stopped to ask "how to draw
        # the window without GUI crates?", which the person cannot answer and the host kit solves.
        import developer_brief
        self.assertIn('never\n  about how to build it', developer_brief.BRIEF_INSTRUCTION)


if __name__ == '__main__':
    unittest.main()


class TargetTests(unittest.TestCase):
    def test_a_target_no_code_can_guarantee_is_said_with_its_measure(self):
        # Live test 2026-10-30: "vincere nel 99%" against a person was briefed as a plain goal.
        raw = {'goal': 'un gioco che impara le mosse', 'summary': 'Un gioco da terminale.',
               'requirements': ['vincere nel 99% delle partite'], 'interfaces': [], 'constraints': [], 'acceptance': [],
               'open_questions': [],
               'targets': [{'asked': 'vincere nel 99%', 'feasible': False,
                            'why': 'contro mosse casuali nessun programma supera circa un terzo di vittorie.',
                            'measure': "oltre l'80% contro chi ripete una sequenza, circa il 33% contro mosse casuali."},
                           {'asked': 'rispondere in meno di un secondo', 'feasible': True, 'why': '', 'measure': ''}]}
        brief = brief_mod.validate(raw)
        line = brief_mod.understood(brief)
        self.assertIn('Obiettivo «vincere nel 99%»: non si può garantire.', line)
        self.assertIn("Lo verifico così: oltre l'80%", line)
        self.assertNotIn('meno di un secondo', line)
        self.assertIn('"targets"', brief_mod.render_for_model(brief))
        self.assertIn('targets', brief_mod.BRIEF_SCHEMA['required'])
