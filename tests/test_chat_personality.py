"""Impostazioni › Chat reaches the chat: the filter reads arc-settings.json (the host names it in
EARENDEL_ARC_SETTINGS) at each request, puts the chosen personality at the end of the person's turn,
and the chosen time zone in today's line. Without the file nothing changes.

Live final28p: one «Tono: …» line in the system head changed nothing (80, 83 and 82 words, the same
text, for «Come sempre», «Concisa» and «Calorosa»)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as budget  # noqa: E402


class ChatChoices(unittest.TestCase):
    def request(self):
        return {'model': 'qwen3.5:9b', 'messages': [{'role': 'user', 'content': 'ciao'}]}

    def body(self, choices):
        with tempfile.TemporaryDirectory() as folder:
            env = {}
            if choices is not None:
                path = Path(folder) / 'arc-settings.json'
                path.write_text(choices if isinstance(choices, str) else json.dumps(choices))
                env[budget.ARC_SETTINGS_ENV] = str(path)
            with mock.patch.dict(os.environ, env, clear=False):
                if choices is None:
                    os.environ.pop(budget.ARC_SETTINGS_ENV, None)
                body = self.request()
                budget.arc_system(body)
                budget.remind_personality(body)
        return body

    def system(self, choices):
        return self.body(choices)['messages'][0]['content']

    def test_without_a_choice_the_prompt_is_todays(self):
        for choices in (None, 'non è json', {'personality': 'scrivi poesie lunghissime'}):
            body = self.body(choices)
            self.assertEqual(body['messages'][-1]['content'], 'ciao', choices)
            self.assertNotIn('Personalità scelta', body['messages'][0]['content'], choices)

    def test_the_chosen_personality_closes_the_persons_turn(self):
        for choice in budget.PERSONALITIES:
            body = self.body({'personality': choice})
            self.assertNotIn(budget.PERSONALITIES[choice], body['messages'][0]['content'], choice)
            self.assertTrue(body['messages'][-1]['content'].startswith('ciao'), choice)
            self.assertTrue(body['messages'][-1]['content'].endswith(budget.PERSONALITIES[choice] + ']'), choice)
        self.assertEqual(self.body(None)['messages'][-1]['content'], 'ciao')
        # Twice (a tool call's second request) adds it once.
        body = self.body({'personality': 'concisa'})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'arc-settings.json'
            path.write_text(json.dumps({'personality': 'concisa'}))
            with mock.patch.dict(os.environ, {budget.ARC_SETTINGS_ENV: str(path)}):
                budget.remind_personality(body)
        self.assertEqual(body['messages'][-1]['content'].count(budget.PERSONALITIES['concisa']), 1)

    def test_each_personality_asks_for_something_checkable(self):
        # final28q: «al massimo 3 frasi» gave 66 words against 72 (three long sentences obey it); a word
        # count is what the person notices and what a check can count.
        self.assertIn('al massimo 40 parole', budget.PERSONALITIES['concisa'])
        self.assertNotIn('3 frasi', budget.PERSONALITIES['concisa'])
        self.assertIn('incoraggiamento', budget.PERSONALITIES['calorosa'])
        self.assertIn('passi numerati', budget.PERSONALITIES['didattica'])
        self.assertIn('termini tecnici esatti', budget.PERSONALITIES['tecnica'])

    def test_the_chosen_zone_is_in_todays_line(self):
        self.assertIn('fuso orario Asia/Tokyo', self.system({'time_zone': 'Asia/Tokyo'}))
        self.assertNotIn('Marte', self.system({'time_zone': 'Marte/Base'}))
        self.assertNotIn('passwd', self.system({'time_zone': '../../etc/passwd'}))


if __name__ == '__main__':
    unittest.main()
