"""Review 2026-11-29: when the host did not run a chat command because the model wrote it in a loop,
the notice to the person was an instruction to the model to say it, so its wording was not guaranteed.
The host now writes the sentence itself, in the app's language, under `earendel_lead` in the request
(chat_agent.rs LEAD_KEY); the chat filter keeps it from the inlet and puts it before the answer's first
words in stream(), once."""
import asyncio
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import context_budget as cb  # noqa: E402

LEAD = "I did not run the command: while writing it the model repeated the same piece endlessly; send the message again, perhaps with the data in an attached file."


def chunk(content=None, reasoning=None, finish=None):
    delta = {}
    if content is not None:
        delta['content'] = content
    if reasoning is not None:
        delta['reasoning_content'] = reasoning
    choice = {'delta': delta}
    if finish:
        choice['finish_reason'] = finish
    return {'choices': [choice]}


def run(events, metadata):
    body = {'messages': [{'role': 'user', 'content': 'Explain what the script does'}]}
    return [asyncio.run(cb.Filter().stream(e, __body__=body, __metadata__=metadata, __event_emitter__=None)) for e in events]


def text(events):
    return ''.join(c['delta'].get('content', '') for e in events for c in e['choices'])


class HostLead(unittest.TestCase):
    def test_the_inlet_keeps_the_hosts_sentence_out_of_the_request(self):
        body = {cb.LEAD_KEY: f'  {LEAD}  ', 'messages': [{'role': 'user', 'content': 'Explain what the script does'}]}
        metadata = {}
        cb.take_lead(body, metadata)
        self.assertNotIn(cb.LEAD_KEY, body, 'the model never sees it as part of the request')
        self.assertEqual(metadata[cb.LEAD_KEY], LEAD)
        # A turn without it carries none, even if an earlier turn's metadata had one.
        stale = {cb.LEAD_KEY: LEAD}
        cb.take_lead({'messages': []}, stale)
        self.assertNotIn(cb.LEAD_KEY, stale)

    def test_the_sentence_comes_before_the_answers_first_words_once(self):
        metadata = {cb.LEAD_KEY: LEAD}
        events = run([chunk(reasoning='thinking'), chunk(content=''), chunk(content='The script'), chunk(content=' sums numbers.'), chunk(finish='stop')], metadata)
        self.assertEqual(text(events), LEAD + '\n\nThe script sums numbers.')
        self.assertEqual(events[0]['choices'][0]['delta'], {'reasoning_content': 'thinking'}, 'reasoning is left alone')
        self.assertNotIn(cb.LEAD_KEY, metadata)

    def test_an_answer_with_no_words_still_shows_the_sentence(self):
        events = run([chunk(reasoning='…'), chunk(finish='stop')], {cb.LEAD_KEY: LEAD})
        self.assertEqual(text(events), LEAD)

    def test_without_the_hosts_sentence_nothing_changes(self):
        events = run([chunk(content='Hello'), chunk(finish='stop')], {})
        self.assertEqual(text(events), 'Hello')

    def test_the_inlet_takes_it(self):
        body = {cb.LEAD_KEY: LEAD, 'model': 'qwen3.5:9b', 'options': {}, 'messages': [{'role': 'user', 'content': 'Explain what the script does'}]}
        metadata = {'chat_id': 'c1', 'message_id': 'm1'}
        out = asyncio.run(cb.Filter().inlet(body, __metadata__=metadata))
        self.assertNotIn(cb.LEAD_KEY, out)
        self.assertEqual(metadata[cb.LEAD_KEY], LEAD)


if __name__ == '__main__':
    unittest.main()
