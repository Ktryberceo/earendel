"""Earendel's language reaches Arc (docs/i18n.md): with the app in English the filter adds one line
after Arc's instructions, so a message that does not show its language is answered in English. In
Italian, or without the file the app writes, the prompt is today's."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as budget  # noqa: E402


class AnswerLanguage(unittest.TestCase):
    def system(self, language):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / 'arc-settings.json'
            settings.write_text('{}')
            if language is not None:
                (Path(folder) / 'language').write_text(language + '\n')
            with mock.patch.dict(os.environ, {budget.ARC_SETTINGS_ENV: str(settings)}):
                body = {'model': 'qwen3.5:9b', 'messages': [{'role': 'user', 'content': 'ok'}]}
                budget.arc_system(body)
        return body['messages'][0]['content']

    def test_english_adds_one_line_after_arcs_instructions(self):
        system = self.system('en')
        self.assertTrue(system.startswith(budget.ARC_SYSTEM))
        self.assertIn(budget.LANGUAGE_LINES['en'], system)
        self.assertLess(len(budget.LANGUAGE_LINES['en']), 100, 'one short line (AGENTS.md §6)')

    def test_italian_or_no_file_leave_the_prompt_as_it_was(self):
        self.assertNotIn(budget.LANGUAGE_LINES['en'], self.system('it'))
        self.assertNotIn(budget.LANGUAGE_LINES['en'], self.system(None))
        self.assertNotIn(budget.LANGUAGE_LINES['en'], self.system('xx'))


class MessageLanguage(unittest.TestCase):
    """Live test 2026-11-29 (A2): «Calculate how many minutes there are in two and a half weeks.» was answered
    «Ci sono 25.200 minuti…» by the Light model. Arc's instructions, today's date and the Memoria block are
    Italian, and a small model followed them over «answer in the message's language». The last words of the
    person's turn now name the message's language (the lever that worked for the personality, final28p);
    a message that shows none keeps the app's language line in the system head."""

    def turn(self, text, language='en'):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / 'arc-settings.json'
            settings.write_text('{}')
            (Path(folder) / 'language').write_text(language + '\n')
            env = {k: v for k, v in os.environ.items() if k != 'EARENDEL_LANGUAGE'}
            env[budget.ARC_SETTINGS_ENV] = str(settings)
            with mock.patch.dict(os.environ, env, clear=True):
                body = {'model': 'qwen3.5:9b', 'messages': [{'role': 'user', 'content': text}]}
                budget.remind_language(body)
                head = budget.language_line()
        return body['messages'][-1]['content'], head

    def test_an_english_message_ends_with_answer_in_english_in_either_app_language(self):
        for app in ('en', 'it'):
            said, _ = self.turn('Calculate how many minutes there are in two and a half weeks.', app)
            self.assertTrue(said.endswith('[Earendel: answer in English.]'), said)

    def test_an_italian_message_ends_with_rispondi_in_italiano(self):
        said, _ = self.turn('Quanti minuti ci sono in due settimane e mezza?', 'en')
        self.assertTrue(said.endswith('[Earendel: rispondi in italiano.]'), said)

    def test_a_message_that_shows_no_language_is_left_to_the_app_language(self):
        said, head = self.turn('25 * 7 ?', 'en')
        self.assertEqual(said, '25 * 7 ?')
        self.assertEqual(head, 'If the language of the request is not clear, answer in English.')
        said, _ = self.turn('Quelle est la capitale du Canada ?', 'en')
        self.assertNotIn('[Earendel:', said, 'a third language is never forced into the app language')

    def test_words_shared_with_other_languages_do_not_decide(self):
        self.assertNotEqual(budget.message_language('Cosa mangio a pranzo in ufficio?'), 'en')
        self.assertEqual(budget.message_language('Cosa mangio a pranzo in ufficio oggi? Dammi tre idee, perché sono stanco.'), 'it')
        self.assertIsNone(budget.message_language('Dime la capital de Australia y la de Canadá'))
        self.assertIsNone(budget.message_language('Donne-moi la recette de la tarte, non pas un résumé'))

    def test_the_filter_adds_it_to_the_turn_and_a_table_reminder_stays_last(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / 'arc-settings.json'
            settings.write_text('{}')
            (Path(folder) / 'language').write_text('it\n')
            env = {k: v for k, v in os.environ.items() if k != 'EARENDEL_LANGUAGE'}
            env[budget.ARC_SETTINGS_ENV] = str(settings)
            with mock.patch.dict(os.environ, env, clear=True):
                body = {'model': 'qwen3.5:9b', 'messages': [{'role': 'user', 'content': 'What is the capital of Australia, and why?'}]}
                out = asyncio.run(budget.Filter().inlet(body))
                self.assertTrue(out['messages'][-1]['content'].endswith('[Earendel: answer in English.]'), out['messages'][-1])
                table = {'messages': [{'role': 'user', 'content': 'What is the total of the invoices in this table?'}]}
                budget.remind_language(table)
                budget.remind_last_user(table, budget.TABLE_REMINDER)
                self.assertIn('[Earendel: answer in English.]', table['messages'][-1]['content'])
                self.assertTrue(table['messages'][-1]['content'].endswith(budget.TABLE_REMINDER))

    def test_the_reminder_does_not_change_how_the_turn_is_routed(self):
        text = 'Calculate how many minutes there are in two and a half weeks.'
        said, _ = self.turn(text)
        self.assertEqual(budget.choose(said).kind, budget.choose(text).kind)


if __name__ == '__main__':
    unittest.main()


ITALIAN_WORDS = {'il', 'lo', 'la', 'le', 'gli', 'non', 'di', 'per', 'che', 'una', 'uno', 'del', 'della', 'nel', 'con',
                 'sono', 'ho', 'questo', 'questa', 'puoi', 'oggi', 'sei', 'fuso', 'orario', 'prossimi', 'giorni', 'chiama'}


def italian_words(text):
    import re
    return sorted({w for w in re.findall(r"[a-zàèéìòù]+", text.lower()) if w in ITALIAN_WORDS} |
                  {c for c in text if c in 'àèéìòù'})


def rust_prompt(name):
    """A `pub const NAME: &str = concat!(…);` of chat_context.rs, as pin-chat-models writes it."""
    import re
    src = (ROOT / 'host' / 'crates' / 'host' / 'src' / 'chat_context.rs').read_text()
    body = src[src.index(f'pub const {name}: &str = concat!('):]
    body = body[:body.index(');')]
    return ''.join(re.findall(r'"((?:[^"\\]|\\.)*)"', body)).replace("\\'", "'")


class EnglishHead(unittest.TestCase):
    """Live test 2026-11-29: in the English app Arc's instructions, the date line, the Memoria block and the
    personality reached the model in Italian. In English every part of the system head is English; in
    Italian it is today's."""

    def head(self, language, model='qwen3.5:9b', record=None):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / 'arc-settings.json'
            settings.write_text('{"personality": "concisa"}')
            (Path(folder) / 'language').write_text(language + '\n')
            memory = Path(folder) / 'memory'
            memory.mkdir()
            import hashlib
            import json
            (memory / (hashlib.sha256(b'u1').hexdigest()[:24] + '.json')).write_text(json.dumps({
                'cloud': True,
                'prompt': 'Cosa la persona ha chiesto di ricordare di sé (Memoria, scritto da lei).\n- Mi chiamo Ada',
                'prompt_en': 'What the person asked to remember about themselves (Memory, written by them).\n- Mi chiamo Ada'}))
            env = {k: v for k, v in os.environ.items() if k != 'EARENDEL_LANGUAGE'}
            env.update({budget.ARC_SETTINGS_ENV: str(settings), 'EARENDEL_PERSONAL_MEMORY': str(memory)})
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(budget, 'ARC_SYSTEM', rust_prompt('ARC_SYSTEM')), \
                    mock.patch.object(budget, 'ARC_SYSTEM_EN', rust_prompt('ARC_SYSTEM_EN')):
                body = {'model': model, 'messages': [{'role': 'user', 'content': 'ok'}]}
                budget.arc_system(body, user='u1', model_record=record)
                budget.remind_personality(body)
        return body['messages'][0]['content'], body['messages'][-1]['content']

    def test_every_part_of_the_english_head_is_english(self):
        system, turn = self.head('en')
        self.assertTrue(system.startswith('You are Arc on this Mac.'), system)
        self.assertIn('Today is ', system)
        self.assertIn('What the person asked to remember', system)
        self.assertEqual(italian_words(system.replace('Mi chiamo Ada', '')), [], system)
        self.assertIn('Personality the person chose: concise.', turn)

    def test_a_cloud_model_is_named_in_english(self):
        system, _ = self.head('en', 'cloud/chatgpt/gpt-5', {'name': 'GPT-5 · OpenAI'})
        self.assertTrue(system.startswith('You are Arc, using GPT-5 by OpenAI (ChatGPT plan) in this chat.'), system[:120])

    def test_the_italian_head_is_as_it_was(self):
        system, turn = self.head('it')
        self.assertTrue(system.startswith('Sei Arc su questo Mac.'), system)
        self.assertIn('Oggi è ', system)
        self.assertIn('Cosa la persona ha chiesto di ricordare', system)
        self.assertIn('Personalità scelta dalla persona: concisa.', turn)


class ConnectorNotes(unittest.TestCase):
    """The host writes each connector sentence in both languages (connectors.rs `how`, `how_en`); the English
    app reads the English one, a state file from an older host still works."""

    def notes(self, language, row):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / 'arc-settings.json'
            settings.write_text('{}')
            (Path(folder) / 'language').write_text(language + '\n')
            state = Path(folder) / 'connectors.json'
            import json
            state.write_text(json.dumps({'connectors': [row]}))
            env = {k: v for k, v in os.environ.items() if k != 'EARENDEL_LANGUAGE'}
            env[budget.ARC_SETTINGS_ENV] = str(settings)
            with mock.patch.dict(os.environ, env, clear=True):
                return budget.connector_notes('open my github issues', str(state))

    def test_the_english_app_reads_the_english_sentence(self):
        row = {'words': ['github'], 'how': 'Il connettore GitHub è acceso ma non collegato.', 'how_en': 'The GitHub connector is on but not connected.'}
        self.assertEqual(self.notes('en', row), ['The GitHub connector is on but not connected.'])
        self.assertEqual(self.notes('it', row), ['Il connettore GitHub è acceso ma non collegato.'])
        del row['how_en']
        self.assertEqual(self.notes('en', row), ['Il connettore GitHub è acceso ma non collegato.'])
