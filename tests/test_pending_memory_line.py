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
        self.assertTrue(text.startswith("L'ho proposto: confermalo nella pagina Memoria."), text)
        self.assertNotIn('memorizzato', text)
        self.assertTrue(text.endswith('_Ricordo in attesa di conferma nella pagina Memoria._'), text)
        self.assertEqual(len(shown), 1)

    def test_a_sentence_that_claims_the_memory_was_kept_is_replaced(self):
        """Final22: the model wrote "Ho aggiunto alla memoria" above the fixed line."""
        self.write([{'id': 'm1', 'text': 'uso il punto e virgola', 'confirmed': False, 'added_at': int(time.time())}])
        answer = "Perfetto! Ho aggiunto alla memoria che usi il punto e virgola. Lo terrò presente nei CSV."
        text, _ = self.outlet('Ricorda che uso il punto e virgola', answer)
        self.assertTrue(text.startswith("Perfetto! L'ho proposto: confermalo nella pagina Memoria."), text)
        self.assertIn('Lo terrò presente nei CSV.', text)
        self.assertNotIn('Ho aggiunto', text)
        for claim in ('Me lo ricorderò.', "I've saved that to memory.", "È stato salvato in memoria."):
            self.assertEqual(cb.without_saved_claims(claim), "L'ho proposto: confermalo nella pagina Memoria.", claim)
        self.assertEqual(cb.without_saved_claims('Va bene, alla prossima.'), 'Va bene, alla prossima.')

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


class ConnectorNotes(unittest.TestCase):
    """Final22: GitHub not connected, a question about a repository went to the web search and nobody
    said a connector existed. The outlet adds the host's sentence for a connector the question names."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'connectors-chat.json'
        self.path.write_text(json.dumps({'connectors': [
            {'id': 'github', 'title': 'GitHub', 'state': 'off', 'words': ['github'],
             'how': 'GitHub ha un connettore in Earendel, ora spento: accendilo in Impostazioni › Connessioni › Connettori.'},
            {'id': 'atlassian', 'title': 'Jira e Confluence', 'state': 'needs_auth', 'words': ['atlassian', 'jira', 'confluence'],
             'how': 'Il connettore Jira e Confluence è acceso ma non collegato.'}]}), encoding='utf-8')
        self.old = os.environ.get('EARENDEL_CONNECTORS_STATE')
        os.environ['EARENDEL_CONNECTORS_STATE'] = str(self.path)

    def tearDown(self):
        if self.old is None:
            os.environ.pop('EARENDEL_CONNECTORS_STATE', None)
        else:
            os.environ['EARENDEL_CONNECTORS_STATE'] = self.old
        self.dir.cleanup()

    def outlet(self, question, answer):
        body = {'messages': [{'role': 'user', 'content': question}, {'role': 'assistant', 'content': answer}]}
        asyncio.run(cb.Filter().outlet(body, __event_emitter__=None, __user__={'id': 'u1'}))
        return body['messages'][-1]['content']

    def test_a_question_naming_a_service_whose_connector_is_off_says_how_to_turn_it_on(self):
        text = self.outlet('Quali pull request sono aperte sul mio repo GitHub earendel?', 'Ho cercato sul web: non trovo il repository.')
        self.assertTrue(text.startswith('Ho cercato sul web'), text)
        self.assertTrue(text.endswith('_GitHub ha un connettore in Earendel, ora spento: accendilo in Impostazioni › Connessioni › Connettori._'), text)
        self.assertIn('acceso ma non collegato', self.outlet('Apri il ticket Jira 42', 'Non posso.'))

    def test_no_note_when_no_service_is_named_or_the_answer_already_says_it(self):
        self.assertEqual(self.outlet('Che tempo fa a Roma?', 'Sole.'), 'Sole.')
        self.assertEqual(self.outlet('github', 'x'), 'x\n\n_GitHub ha un connettore in Earendel, ora spento: accendilo in Impostazioni › Connessioni › Connettori._')
        said = 'GitHub ha un connettore in Earendel, ora spento: accendilo in Impostazioni › Connessioni › Connettori.'
        self.assertEqual(self.outlet('repo su GitHub?', said), said)
        os.environ['EARENDEL_CONNECTORS_STATE'] = str(Path(self.dir.name) / 'missing.json')
        self.assertEqual(self.outlet('repo su GitHub?', 'x'), 'x')
