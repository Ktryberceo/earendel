"""Every chat turn that thinks has a ceiling, measured on Heavy.

Live final7 (2026-10-30): "oggi che data abbiamo?" thought 6,024 tokens and expired at 120 s, and a web
answer reasoned 2,209 tokens (40 s) before its first word: the engine's default reasoning budget is
12,288 tokens. context_budget.cap_chat_thinking now sets CHAT_THINKING on every request that thinks;
the tighter cap of a follow-up on a read document (128) stays.
"""
import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as budget  # noqa: E402


def body(messages, think=True, files=None):
    return {'model': 'qwen3.6:35b-coding', 'messages': messages, 'files': files or [], 'think': think, 'options': {'think': think}}


class ChatThinking(unittest.TestCase):
    def test_a_turn_that_thinks_gets_the_chat_ceiling(self):
        b = body([{'role': 'user', 'content': 'oggi che data abbiamo?'}])
        self.assertTrue(budget.cap_chat_thinking(b))
        self.assertEqual(b['options']['thinking_budget_tokens'], budget.CHAT_THINKING)
        self.assertEqual(b['options']['reasoning_budget_message'], budget.CHAT_CLOSE)

    def test_the_ceiling_is_a_measured_number_well_under_the_engine_default(self):
        self.assertIsInstance(budget.CHAT_THINKING, int)
        self.assertTrue(256 <= budget.CHAT_THINKING <= 4096, budget.CHAT_THINKING)

    def test_a_tighter_follow_up_cap_stays_and_no_thinking_means_no_cap(self):
        follow = body([{'role': 'user', 'content': 'Chi amministra?'}, {'role': 'assistant', 'content': 'Venturi'},
                       {'role': 'user', 'content': 'E il tetto?'}], files=[{'type': 'file', 'id': 'r', 'name': 'r.txt'}])
        budget.cap_follow_up_thinking(follow)
        self.assertFalse(budget.cap_chat_thinking(follow))
        self.assertEqual(follow['options']['thinking_budget_tokens'], budget.FOLLOW_UP_THINKING)
        plain = body([{'role': 'user', 'content': 'Ciao'}], think=False)
        self.assertFalse(budget.cap_chat_thinking(plain))
        self.assertNotIn('thinking_budget_tokens', plain['options'])

    def test_the_filter_applies_it(self):
        b = body([{'role': 'user', 'content': "Perché il cielo è blu? Spiegamelo bene."}])
        out = asyncio.run(budget.Filter().inlet(b, __metadata__={}))
        if out.get('think') is True:
            self.assertEqual(out['options'].get('thinking_budget_tokens'), budget.CHAT_THINKING)


if __name__ == '__main__':
    unittest.main()
