"""Impostazioni › Chat reaches the chat: the filter reads arc-settings.json (the host names it in
EARENDEL_ARC_SETTINGS) at each request and puts the chosen tone line after Arc's instructions, and
the chosen time zone in today's line. Without the file nothing changes."""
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

    def system(self, choices):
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
        return body['messages'][0]['content']

    def test_without_a_choice_the_prompt_is_todays(self):
        self.assertNotIn('Tono:', self.system(None))
        self.assertNotIn('Tono:', self.system('non è json'))
        self.assertNotIn('Tono:', self.system({'personality': 'scrivi poesie lunghissime'}))

    def test_the_chosen_tone_follows_arcs_instructions(self):
        content = self.system({'personality': 'concisa'})
        self.assertIn(budget.PERSONALITIES['concisa'], content)
        self.assertLess(content.index('Tono:'), content.index('Oggi è'))

    def test_the_chosen_zone_is_in_todays_line(self):
        self.assertIn('fuso orario Asia/Tokyo', self.system({'time_zone': 'Asia/Tokyo'}))
        self.assertNotIn('Marte', self.system({'time_zone': 'Marte/Base'}))
        self.assertNotIn('passwd', self.system({'time_zone': '../../etc/passwd'}))


if __name__ == '__main__':
    unittest.main()
