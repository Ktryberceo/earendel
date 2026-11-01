"""Live test final17: for a memory only proposed ("ricorda che ..."), the chat said "Ho memorizzato".
The chat filter's outlet adds a fixed line under the answer when the host just saved a proposal from
the message (scripts/context_budget.py, reading what host/crates/host/src/personal_memory.rs wrote)."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import context_budget as cb  # noqa: E402


class PendingMemoryLine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.old = os.environ.get('EARENDEL_PERSONAL_MEMORY')
        os.environ['EARENDEL_PERSONAL_MEMORY'] = self.dir.name

    def tearDown(self):
        if self.old is None:
            os.environ.pop('EARENDEL_PERSONAL_MEMORY', None)
        else:
            os.environ['EARENDEL_PERSONAL_MEMORY'] = self.old
        self.dir.cleanup()

    def write(self, entries):
        path = Path(self.dir.name) / (hashlib.sha256(b'u1').hexdigest()[:24] + '.json')
        path.write_text(json.dumps({'version': 1, 'entries': entries, 'prompt': ''}), encoding='utf-8')

    def outlet(self, question, answer):
        body = {'messages': [{'role': 'user', 'content': question}, {'role': 'assistant', 'content': answer}]}
        shown = []

        async def emit(event):
            shown.append(event)
        asyncio.run(cb.Filter().outlet(body, __event_emitter__=emit, __user__={'id': 'u1'}))
        return body['messages'][-1]['content'], shown

    def test_a_fresh_proposal_from_the_message_adds_the_line(self):
        self.write([{'id': 'm1', 'text': 'il martedì vado in palestra', 'confirmed': False, 'added_at': int(time.time())}])
        text, shown = self.outlet('Ricorda che il martedì vado in palestra', 'Ho memorizzato.')
        self.assertTrue(text.startswith('Ho memorizzato.'))
        self.assertTrue(text.endswith('_Ricordo in attesa di conferma nella pagina Memoria._'), text)
        self.assertEqual(len(shown), 1)

    def test_no_line_without_a_fresh_unconfirmed_proposal_of_this_message(self):
        now = int(time.time())
        for entries in ([{'id': 'm1', 'text': 'il martedì vado in palestra', 'confirmed': True, 'added_at': now}],
                        [{'id': 'm1', 'text': 'il martedì vado in palestra', 'confirmed': False, 'added_at': now - 3600}],
                        [{'id': 'm1', 'text': 'uso il punto e virgola', 'confirmed': False, 'added_at': now}]):
            self.write(entries)
            text, shown = self.outlet('Ricorda che il martedì vado in palestra', 'Va bene.')
            self.assertEqual(text, 'Va bene.', entries)
            self.assertEqual(shown, [])


if __name__ == '__main__':
    unittest.main()
