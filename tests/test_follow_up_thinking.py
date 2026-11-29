"""A follow-up question on a document the model already read thinks as far as it needs.

History: on 2026-10-30 (Heavy, registro-condominio.txt, 74K tokens cached) unbounded thinking put the
first word at 27-78 s on a lookup, and a 128-token cap gave 8 s with the same answers, so the chat
filter capped follow-ups. Founder, 2026-11-29: Earendel no longer decides smaller limits than the
model's; the cap is gone, and the filter removes any cap a caller left in the options.
"""
import asyncio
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
    def test_a_follow_up_on_a_read_document_thinks_without_a_cap(self):
        b = body([{'role': 'user', 'content': 'Chi amministra?'}, {'role': 'assistant', 'content': 'Venturi'},
                  {'role': 'user', 'content': 'E il tetto?'}])
        b['options']['thinking_budget_tokens'] = 128
        b['options']['reasoning_budget_message'] = 'Ora rispondo.'
        budget.apply_chat_thinking(b)
        self.assertNotIn('thinking_budget_tokens', b['options'])
        self.assertNotIn('reasoning_budget_message', b['options'])
        self.assertFalse(hasattr(budget, 'cap_follow_up_thinking'), 'the follow-up cap is gone')

    def test_the_filter_sends_no_thinking_cap(self):
        b = body([{'role': 'user', 'content': 'Chi amministra?'}, {'role': 'assistant', 'content': 'Venturi'},
                  {'role': 'user', 'content': 'E il tetto?'}])
        out = asyncio.run(budget.Filter().inlet(b, __metadata__={}))
        self.assertNotIn('thinking_budget_tokens', out.get('options') or {})


if __name__ == '__main__':
    unittest.main()
