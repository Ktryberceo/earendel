"""The chat's reasoning choice reaches the engine with no cap of Earendel's (founder, 2026-11-29).

History: from 2026-10-30 every chat turn that thought was capped at 1,536 tokens (final7: a date
question thought 6,024 tokens and expired at 120 s), and the composer's levels were caps of 128, 384,
768 and 1,536 tokens. The founder decided that every model works with the maximum it supports: the
filter now only turns thinking off, on, or to a model's named effort, and a turn that reasons is not
cut while its reasoning streams (reasoning.rs `extend`).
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


ASK = [{'role': 'user', 'content': 'oggi che data abbiamo?'}]


class ChatThinking(unittest.TestCase):
    def test_no_turn_gets_a_thinking_cap(self):
        for level in (None, 'auto', 'minimo', 'basso', 'medio', 'alto', 'massimo', 'acceso', 'effort:high', 'ultra', 9000):
            b = body(ASK)
            b['options']['thinking_budget_tokens'] = 1536
            if level is not None:
                b[budget.THINKING_KEY] = level
            budget.apply_chat_thinking(b)
            self.assertNotIn('thinking_budget_tokens', b['options'], level)
            self.assertNotIn('reasoning_budget_message', b['options'], level)
            self.assertNotIn(budget.THINKING_KEY, b, 'the level never reaches the engine as a field of its own')
        for gone in ('CHAT_THINKING', 'THINKING_LEVELS', 'LONGEST_THINKING', 'FOLLOW_UP_THINKING'):
            self.assertFalse(hasattr(budget, gone), gone)

    def test_spento_turns_thinking_off_and_acceso_on(self):
        b = body(ASK)
        b[budget.THINKING_KEY] = budget.THINKING_OFF
        self.assertTrue(budget.apply_chat_thinking(b))
        self.assertEqual((b['think'], b['options']['think']), (False, False))
        b = body(ASK, think=False)
        b[budget.THINKING_KEY] = budget.THINKING_ON
        self.assertTrue(budget.apply_chat_thinking(b))
        self.assertEqual((b['think'], b['options']['think']), (True, True), "the person's On wins")

    def test_automatico_leaves_the_hosts_choice(self):
        # The host's adaptive choice arrives as an old level name: reason as it decided, no cap.
        for think in (True, False):
            b = body(ASK, think=think)
            b[budget.THINKING_KEY] = 'basso'
            budget.apply_chat_thinking(b)
            self.assertIs(b['think'], think)

    def test_a_named_effort_goes_as_think(self):
        b = body(ASK)
        b[budget.THINKING_KEY] = 'effort:high'
        self.assertTrue(budget.apply_chat_thinking(b))
        self.assertEqual((b['think'], b['options']['think']), ('high', 'high'))
        for bad in ('effort:', 'effort:Hi gh', 'effort:' + 'x' * 40):
            b = body(ASK)
            b[budget.THINKING_KEY] = bad
            budget.apply_chat_thinking(b)
            self.assertIs(b['think'], True, bad)

    def test_the_filter_applies_the_choice(self):
        b = body([{'role': 'user', 'content': "Perché il cielo è blu? Spiegamelo bene."}])
        b[budget.THINKING_KEY] = 'spento'
        out = asyncio.run(budget.Filter().inlet(b, __metadata__={}))
        self.assertIs(out['think'], False)
        self.assertNotIn(budget.THINKING_KEY, out)

    def test_the_turn_id_reaches_the_engine_in_the_options(self):
        b = body([{'role': 'user', 'content': 'Ciao'}])
        out = asyncio.run(budget.Filter().inlet(b, __metadata__={'message_id': 'm-1'}, __message_id__='m-1'))
        self.assertEqual(out['options'].get('earendel_turn'), 'm-1')
        title = body([{'role': 'user', 'content': 'Ciao'}])
        out = asyncio.run(budget.Filter().inlet(title, __metadata__={'message_id': 'm-1', 'task': 'title_generation'}, __message_id__='m-1'))
        self.assertNotIn('earendel_turn', out['options'], "a task's call never replaces the answer's record")
        # Founder, 2026-11-29: the engine lists the answers it works on by this id, and the host never
        # cuts one of them; a request that came with no options still carries it.
        bare = {'model': 'qwen3.6:35b-coding', 'messages': [{'role': 'user', 'content': 'Ciao'}]}
        out = asyncio.run(budget.Filter().inlet(bare, __metadata__={'message_id': 'm-2'}, __message_id__='m-2'))
        self.assertEqual(out['options'].get('earendel_turn'), 'm-2')

    def test_cloud_answer_carries_its_own_message_id(self):
        bare = {'model': 'cloud/chatgpt/gpt-6.2-sol', 'messages': [{'role': 'user', 'content': 'Ciao'}]}
        out = asyncio.run(budget.Filter().inlet(bare, __metadata__={'message_id': 'cloud-answer'}))
        self.assertEqual(out['options']['earendel_turn'], 'cloud-answer')


if __name__ == '__main__':
    unittest.main()
