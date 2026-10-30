"""A follow-up question on a document the model already read starts answering after a short thought.

Measured on the real engine (2026-10-30, Heavy, registro-condominio.txt, 74K tokens cached): unbounded
thinking put the first word at 27-78 s on a lookup and never answered a count within 3000 tokens; a
128-token budget gave the first word at 8 s with the same answers. The cap applies only with an
attached file and an earlier answer in the chat, and only when the request thinks at all.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as budget  # noqa: E402

FILES = [{'type': 'file', 'id': 'registro', 'name': 'registro-condominio.txt'}]


def body(messages, think=True, files=FILES):
    return {'model': 'qwen3.6:35b-coding', 'messages': messages, 'files': files, 'think': think, 'options': {'think': think}}


class FollowUpThinkingTests(unittest.TestCase):
    def test_a_follow_up_on_a_read_document_thinks_briefly(self):
        b = body([{'role': 'user', 'content': 'Chi amministra?'}, {'role': 'assistant', 'content': 'Venturi'},
                  {'role': 'user', 'content': 'E il tetto?'}])
        budget.cap_follow_up_thinking(b)
        self.assertEqual(b['options']['thinking_budget_tokens'], budget.FOLLOW_UP_THINKING)
        self.assertTrue(b['options']['reasoning_budget_message'])

    def test_the_first_question_on_a_document_thinks_freely(self):
        b = body([{'role': 'user', 'content': 'Chi amministra?'}])
        budget.cap_follow_up_thinking(b)
        self.assertNotIn('thinking_budget_tokens', b['options'])

    def test_a_chat_without_files_and_a_request_without_thinking_are_untouched(self):
        follow_up = [{'role': 'user', 'content': 'Ciao'}, {'role': 'assistant', 'content': 'Ciao'},
                     {'role': 'user', 'content': 'Spiegami la relatività.'}]
        for b in (body(follow_up, files=[]), body(follow_up, think=False)):
            budget.cap_follow_up_thinking(b)
            self.assertNotIn('thinking_budget_tokens', b['options'])


if __name__ == '__main__':
    unittest.main()
