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
