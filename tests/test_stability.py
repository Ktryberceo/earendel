import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import context_budget as budget


class ContextTests(unittest.TestCase):
    def test_prose_and_corrections_in_middle_survive(self):
        filler = 'Una frase di riempimento. ' * 700
        facts = ['La bevanda della sera è la tisana.', 'La sala scelta era quella azzurra.',
                 'Cambio idea: scegliamo quella verde.', 'Evita il corsivo.',
                 'Per il prossimo invito usa la seconda scelta, non la prima.']
        messages = [{'role': 'user', 'content': filler + fact + ' ' + filler} for fact in facts]
        messages += [{'role': 'user', 'content': 'Quale sala e quale bevanda?'}]
        saved = copy.deepcopy(messages)
        fitted, _ = budget.fit_messages(messages)
        self.assertEqual(messages, saved)
        for fact, message in zip(facts, fitted):
            self.assertIn(fact, message['content'])
        self.assertEqual(fitted[-1], messages[-1])

    def test_code_tool_pairs_images_never_rewritten(self):
        messages = [
            {'role': 'user', 'content': '```python\n' + 'print("hello")\n' * 350 + '```'},
            {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'abc', 'function': {'name':'x','arguments':'{}'}}]},
            {'role': 'tool', 'tool_call_id':'abc', 'content':'output\n' * 400},
            {'role': 'user', 'content':[{'type':'text','text':'Leggi questa foto'}, {'type':'image_url','image_url':{'url':'data:image/png;base64,abc'}}]},
        ]
        fitted, _ = budget.fit_messages(messages)
        self.assertEqual(messages, fitted)

    def test_unique_oversized_request_is_explicit_error(self):
        # Sized against the chat budget (4000 lines for the old 27648-token one; 256K since 2026-10-29).
        lines = 4000 * budget.PROMPT_BUDGET // 27648
        messages = [{'role':'user','content': ''.join(f'Riga {i}: dato distinto.\n' for i in range(lines))}]
        original = copy.deepcopy(messages)
        with self.assertRaisesRegex(ValueError, 'conservata'):
            budget.fit_messages(messages)
        self.assertEqual(messages, original)

    def test_literal_payloads_are_preserved_across_turns(self):
        for literal in ('`' + 'PING ' * 1700 + '`', json.dumps({'sequence': 'AB ' * 3000})):
            messages = [{'role': 'user', 'content': literal},
                        {'role': 'assistant', 'content': 'Looked at it.'},
                        {'role': 'user', 'content': literal}]
            for limit in (27648, 5000):
                with self.subTest(limit=limit, prefix=literal[:12]):
                    if limit == 5000:
                        with self.assertRaises(ValueError):
                            budget.fit_messages(messages, budget=limit)
                    else:
                        self.assertEqual((messages, "ok"), budget.fit_messages(messages, budget=limit))

    def test_assistant_code_and_serialized_data_are_never_shortened(self):
        for literal in (json.dumps({'name': 'AB ' * 3000}), '`' + 'DATA ' * 1700 + '`',
                        '```js\n' + 'return data;\n' * 1700 + '```', 'pass\n' * 1700, 'AB ' * 3000):
            messages = [{'role': 'assistant', 'content': literal}, {'role': 'user', 'content': 'Repeat it.'}]
            self.assertEqual((messages, "ok"), budget.fit_messages(messages, budget=27648))
            with self.assertRaises(ValueError):
                budget.fit_messages(messages, budget=5000)

    def test_chat_filter_passes_literal_json_to_the_served_light_model(self):
        literal = json.dumps({'sequence': 'AB ' * 3000})
        body = {'model': 'qwen3.5:9b', 'messages': [
            {'role': 'user', 'content': literal},
            {'role': 'assistant', 'content': 'I have the data.'},
            {'role': 'user', 'content': 'How many entries are in that sequence?'}]}
        with tempfile.TemporaryDirectory() as isolated:
            from unittest.mock import patch
            with patch.dict(os.environ, {'HOME': isolated}):
                output = asyncio.run(budget.Filter().inlet(body, __metadata__={}))
        users = [m['content'] for m in output['messages'] if m.get('role') == 'user']
        self.assertEqual(users[0], literal)

    def test_only_a_single_validating_local_backend_admits_uncertain_chat_sizes(self):
        from unittest.mock import patch
        name = "qwen3.5:9b"
        tag = {"model": name, "urls": [0], "earendel_prompt_preflight": True}
        record = {"id": name, "owned_by": "ollama", "ollama": tag}
        history = [{"role": "user", "content": "".join(f"Observation {i}. " for i in range(2600))},
                   {"role": "assistant", "content": "Ready."},
                   {"role": "user", "content": "Correction. Use violet and quote the attached record."}]
        attachment = {"type": "text", "context": "full", "content": "Record CR-85-OU, 17 violet panels."}
        def run(server_record, requested=name):
            body = {"model": requested, "files": [dict(attachment)], "messages": copy.deepcopy(history),
                    "earendel_prompt_preflight": True}
            return asyncio.run(budget.Filter().inlet(body, __model__=server_record, __metadata__={}))
        with tempfile.TemporaryDirectory() as isolated, patch.dict(os.environ, {"HOME": isolated}):
            got = run(record)
            self.assertEqual(got["files"][0], attachment)
            user = [m["content"] for m in got["messages"] if m["role"] == "user"]
            self.assertEqual(user[0], history[0]["content"])
            self.assertIn(history[-1]["content"], user[-1])
            for unavailable in (None, {}, {**record, "direct": True}, {**record, "connection_type": "external"},
                                {**record, "owned_by": "openai"}, {**record, "id": "other"},
                                {**record, "ollama": {**tag, "urls": [0, 1]}},
                                {**record, "ollama": {**tag, "earendel_prompt_preflight": False}},
                                {**record, "ollama": {**tag, "model": "other"}}):
                with self.subTest(unavailable=unavailable), self.assertRaises(ValueError):
                    run(unavailable)

    def test_schemas_are_budgeted(self):
        with self.assertRaises(ValueError):
            budget.fit_messages([{'role':'user','content':'Ciao'}], extra_tokens=budget.PROMPT_BUDGET)

    def test_unicode_and_system_are_budgeted(self):
        with self.assertRaises(ValueError):
            budget.fit_messages([{'role':'system','content':'界' * (12000 * budget.PROMPT_BUDGET // 27648)}, {'role':'user','content':'ciao'}])


if __name__ == '__main__': unittest.main()
