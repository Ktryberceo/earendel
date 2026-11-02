"""Earendel's language reaches Arc (docs/i18n.md): with the app in English the filter adds one line
after Arc's instructions, so a message that does not show its language is answered in English. In
Italian, or without the file the app writes, the prompt is today's."""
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


if __name__ == '__main__':
    unittest.main()
