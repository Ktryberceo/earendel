"""Arc's instructions and today's date travel in the chat request itself.

Live on 2026-10-30 (final5, relazione-impianto.txt, 16K tokens): Open WebUI sends the call after a tool
result with bypass_system_prompt, so the model's own system prompt (Arc's instructions) was missing from
it. The engine saw two different prompts in every turn with a tool: the document was read again after
the first search (25 s) and every follow-up restored the other cache (19.7 s to the first word).
The slot files showed the two prompts diverging at token 2003, where "Sei Arc" stood in one and the
RAG template in the other. The filter now puts the instructions and a date line first in the system
message, so both calls start with the same tokens. The date changes once a day; the exact time comes
from Open WebUI's time tool, so no line changes during the day.
"""
import importlib.util
import sys
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as budget  # noqa: E402

ROME = ZoneInfo('Europe/Rome')


def pins():
    spec = importlib.util.spec_from_file_location('arc_pins', ROOT / 'scripts/pin-chat-models.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TodayLine(unittest.TestCase):
    def test_the_line_names_the_day_the_date_and_the_zone(self):
        now = datetime(2026, 10, 30, 10, 17, tzinfo=ROME)
        line = budget.today_line(now, 'Europe/Rome')
        self.assertIn('venerdì 30 ottobre 2026', line)
        self.assertIn('Europe/Rome', line)
        self.assertNotIn('10:17', line)  # the time would change the prefix every minute

    def test_the_line_is_the_same_all_day(self):
        morning = budget.today_line(datetime(2026, 10, 30, 0, 1, tzinfo=ROME), 'Europe/Rome')
        evening = budget.today_line(datetime(2026, 10, 30, 23, 59, tzinfo=ROME), 'Europe/Rome')
        self.assertEqual(morning, evening)
        self.assertNotEqual(morning, budget.today_line(datetime(2026, 10, 31, 0, 1, tzinfo=ROME), 'Europe/Rome'))



class CloudIdentity(unittest.TestCase):
    """Live final27: with Grok chosen for the chat, «Ciao» got «Ciao. Sono Arc, non Grok.», because the
    instructions said Arc runs on this Mac. With a cloud model the first line says which one."""
    NOW = datetime(2026, 10, 30, 10, 17, tzinfo=ROME)

    def head(self, model, record=None):
        original = budget.ARC_SYSTEM
        budget.ARC_SYSTEM = pins().FILE_SYSTEM
        try:
            body = {'model': model, 'messages': [{'role': 'user', 'content': 'Ciao'}]}
            budget.arc_system(body, self.NOW, 'Europe/Rome', model_record=record)
            return body['messages'][0]['content']
        finally:
            budget.ARC_SYSTEM = original

    def test_a_cloud_model_is_named_with_its_provider(self):
        head = self.head('cloud/xai/grok-4.7', {'id': 'cloud/xai/grok-4.7', 'name': 'Grok 4.7 · xAI · esce dal Mac'})
        self.assertTrue(head.startswith('Sei Arc, che in questa chat usa Grok 4.7 di xAI. Rispondi nella lingua del messaggio.'), head)
        self.assertNotIn('Sei Arc su questo Mac', head)

    def test_the_chatgpt_plan_names_openai(self):
        head = self.head('cloud/chatgpt/gpt-6.1-terra', {'name': 'GPT-6.1 Terra · con il tuo piano ChatGPT · esce dal Mac'})
        self.assertTrue(head.startswith('Sei Arc, che in questa chat usa GPT-6.1 Terra di OpenAI (piano ChatGPT).'), head)

    def test_without_the_record_the_id_still_names_the_model(self):
        self.assertTrue(self.head('cloud/anthropic/claude-haiku-5-5').startswith('Sei Arc, che in questa chat usa claude-haiku-5-5 di Anthropic.'))

    def test_a_model_on_the_mac_keeps_the_mac(self):
        self.assertTrue(self.head('qwen3.6:35b-coding').startswith('Sei Arc su questo Mac.'))

class SystemPrefix(unittest.TestCase):
    NOW = datetime(2026, 10, 30, 10, 17, tzinfo=ROME)

    def put(self, messages):
        body = {'messages': messages}
        budget.arc_system(body, self.NOW, 'Europe/Rome')
        return body['messages']

    def test_a_chat_without_a_system_message_gets_one_first(self):
        messages = self.put([{'role': 'user', 'content': 'Che giorno è?'}])
        self.assertEqual(messages[0]['role'], 'system')
        self.assertTrue(messages[0]['content'].startswith(budget.ARC_SYSTEM))
        self.assertIn('30 ottobre 2026', messages[0]['content'])
        self.assertEqual(messages[1], {'role': 'user', 'content': 'Che giorno è?'})

    def test_the_person_s_own_system_prompt_stays_after_it(self):
        messages = self.put([{'role': 'system', 'content': 'Dammi del lei.'}, {'role': 'user', 'content': 'Ciao'}])
        self.assertEqual(len(messages), 2)
        self.assertTrue(messages[0]['content'].endswith('\n\nDammi del lei.'))

    def test_applying_it_twice_changes_nothing(self):
        once = self.put([{'role': 'user', 'content': 'Ciao'}])
        twice = self.put([dict(m) for m in once])
        self.assertEqual(once, twice)

    def test_the_tool_follow_up_starts_with_the_same_system_as_the_first_call(self):
        # Open WebUI appends the document's RAG context to this system message, then reuses the
        # same messages for the call after the tool; nothing in front of the document may differ.
        first = self.put([{'role': 'user', 'content': 'Quante volte compare manutenzione?'}])
        first[0]['content'] += '\n### Task:\nRespond to the user query using the provided context <context>…</context>'
        follow_up = [*first, {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': 'search_document'}}]},
                     {'role': 'tool', 'content': '{"occurrences": 15}'}]
        self.assertEqual(follow_up[0], first[0])
        self.assertTrue(follow_up[0]['content'].startswith(budget.ARC_SYSTEM))


class Installed(unittest.TestCase):
    def test_the_installed_filter_carries_arc_s_instructions(self):
        p = pins()
        source = p.budget_source()
        namespace = {}
        exec(compile(source, 'budget', 'exec'), namespace)
        self.assertEqual(namespace['ARC_SYSTEM'], p.FILE_SYSTEM)

    def test_the_models_no_longer_carry_a_system_prompt_that_tool_follow_ups_lose(self):
        p = pins()
        body = p.model_body('qwen3.6:35b-coding', True, True)
        self.assertNotIn('system', body['params'])
        self.assertTrue(body['meta']['builtinTools']['time'])  # the exact time, on request


if __name__ == '__main__':
    unittest.main()
