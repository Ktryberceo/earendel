"""Every chat turn that thinks has a ceiling, measured on Heavy.

Live final7 (2026-10-30): "oggi che data abbiamo?" thought 6,024 tokens and expired at 120 s, and a web
answer reasoned 2,209 tokens (40 s) before its first word: the engine's default reasoning budget is
12,288 tokens. context_budget.cap_chat_thinking now sets CHAT_THINKING on every request that thinks;
the tighter cap of a follow-up on a read document (128) stays.

The composer's Ragionamento menu (2026-11-01) chooses the ceiling per chat: the host copies the level
into the body (completion.rs, THINKING_KEY) and the filter turns it into the engine's thinking budget,
or into no thinking at all.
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

    def test_each_level_sends_its_own_ceiling_to_the_engine(self):
        sent = {}
        for level in budget.THINKING_LEVELS:
            b = body([{'role': 'user', 'content': 'oggi che data abbiamo?'}])
            b[budget.THINKING_KEY] = level
            self.assertTrue(budget.cap_chat_thinking(b))
            self.assertNotIn(budget.THINKING_KEY, b, 'the level never reaches the engine as a field of its own')
            self.assertIs(b['think'], True)
            sent[level] = b['options']['thinking_budget_tokens']
        self.assertEqual(list(sent), ['minimo', 'basso', 'medio', 'alto'])
        self.assertEqual(sorted(sent.values()), list(sent.values()), 'higher level, higher ceiling')
        self.assertEqual(len(set(sent.values())), len(sent))
        self.assertEqual(sent['alto'], budget.CHAT_THINKING, 'the top level is the measured chat ceiling, never above it')
        self.assertEqual(budget.THINKING_DEFAULT, 'alto')

    def test_spento_turns_thinking_off_for_the_turn(self):
        b = body([{'role': 'user', 'content': 'Perché il cielo è blu?'}])
        b[budget.THINKING_KEY] = budget.THINKING_OFF
        self.assertTrue(budget.cap_chat_thinking(b))
        self.assertIs(b['think'], False)
        self.assertIs(b['options']['think'], False)
        self.assertNotIn('thinking_budget_tokens', b['options'])
        self.assertNotIn(budget.THINKING_KEY, b)

    def test_a_level_never_raises_a_tighter_cap_nor_turns_thinking_on(self):
        follow = body([{'role': 'user', 'content': 'Chi amministra?'}, {'role': 'assistant', 'content': 'Venturi'},
                       {'role': 'user', 'content': 'E il tetto?'}], files=[{'type': 'file', 'id': 'r', 'name': 'r.txt'}])
        budget.cap_follow_up_thinking(follow)
        follow[budget.THINKING_KEY] = 'alto'
        budget.cap_chat_thinking(follow)
        self.assertEqual(follow['options']['thinking_budget_tokens'], budget.FOLLOW_UP_THINKING)
        follow = body([{'role': 'user', 'content': 'Chi amministra?'}, {'role': 'assistant', 'content': 'Venturi'},
                       {'role': 'user', 'content': 'E il tetto?'}], files=[{'type': 'file', 'id': 'r', 'name': 'r.txt'}])
        budget.cap_follow_up_thinking(follow)
        follow[budget.THINKING_KEY] = 'minimo'
        budget.cap_chat_thinking(follow)
        self.assertEqual(follow['options']['thinking_budget_tokens'], min(budget.FOLLOW_UP_THINKING, budget.THINKING_LEVELS['minimo']))
        lookup = body([{'role': 'user', 'content': 'Ciao'}], think=False)
        lookup[budget.THINKING_KEY] = 'alto'
        budget.cap_chat_thinking(lookup)
        self.assertIs(lookup['think'], False)
        self.assertNotIn('thinking_budget_tokens', lookup['options'])

    def test_an_unknown_level_keeps_the_default(self):
        for value in ('ultra', 9000, None, {'tokens': 99999}):
            b = body([{'role': 'user', 'content': 'oggi che data abbiamo?'}])
            b[budget.THINKING_KEY] = value
            budget.cap_chat_thinking(b)
            self.assertEqual(b['options']['thinking_budget_tokens'], budget.CHAT_THINKING, value)
            self.assertNotIn(budget.THINKING_KEY, b)

    def test_the_filter_applies_the_chosen_level(self):
        b = body([{'role': 'user', 'content': "Perché il cielo è blu? Spiegamelo bene."}])
        b[budget.THINKING_KEY] = 'basso'
        out = asyncio.run(budget.Filter().inlet(b, __metadata__={}))
        self.assertNotIn(budget.THINKING_KEY, out)
        if out.get('think') is True:
            self.assertEqual(out['options'].get('thinking_budget_tokens'), budget.THINKING_LEVELS['basso'])
        b = body([{'role': 'user', 'content': "Perché il cielo è blu? Spiegamelo bene."}])
        b[budget.THINKING_KEY] = 'spento'
        out = asyncio.run(budget.Filter().inlet(b, __metadata__={}))
        self.assertIs(out['think'], False)

    def test_the_filter_applies_it(self):
        b = body([{'role': 'user', 'content': "Perché il cielo è blu? Spiegamelo bene."}])
        out = asyncio.run(budget.Filter().inlet(b, __metadata__={}))
        if out.get('think') is True:
            self.assertEqual(out['options'].get('thinking_budget_tokens'), budget.CHAT_THINKING)


if __name__ == '__main__':
    unittest.main()
