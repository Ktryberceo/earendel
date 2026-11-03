"""Every chat request the filter passes on keeps a user question the Qwen 3.6 template accepts.

Live final28l (2026-11-03, intermittent): a follow-up on a ~120 KB .txt failed with «No user query
found in messages.». Qwen 3.6's chat template (the Heavy GGUF's tokenizer.chat_template, lines 67-80)
walks the messages from the end and needs one with role "user" whose rendered text is not a
`<tool_response>…</tool_response>`; with none it raises. `user_query_index` below is that rule, checked
against the real template with jinja2 on 2026-11-03. The filter's own output keeps such a message in
every shape tried here; the engine now logs the shape of a refused request
(facade.rs message_shapes) so the next live case can be read.
"""
import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import context_budget as cb  # noqa: E402


def rendered(content):
    """The template's render_content for a user message: a string, or the text of its parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ''.join(p.get('text', '') for p in content if isinstance(p, dict) and 'text' in p and 'image' not in p and 'image_url' not in p)
    return ''


def user_query_index(messages):
    """The index the template takes as the person's last question, None where it would raise."""
    for index in range(len(messages) - 1, -1, -1):
        m = messages[index]
        if m.get('role') != 'user':
            continue
        text = rendered(m.get('content')).strip()
        if not (text.startswith('<tool_response>') and text.endswith('</tool_response>')):
            return index
    return None


DOC = 'Cronaca del faro. ' * 7000
TABLE = 'data;voce;importo\n' + ''.join(f'2024-{m:02d}-15;acqua;{m}0,50\n' for m in range(1, 13))


def lookup_of(records):
    async def lookup(file_id, user=None):
        return records.get(file_id)
    return lookup


def turn(name, follow, image=False):
    item = {'type': 'file', 'id': 'f', 'name': name}
    first = {'role': 'user', 'content': f'Nel documento allegato {name}: di cosa parla?', 'files': [dict(item)]}
    messages = [first]
    if follow is not None:
        messages += [{'role': 'assistant', 'content': 'Del faro.'}, {'role': 'user', 'content': follow}]
    if image:
        messages[-1]['content'] = [{'type': 'text', 'text': messages[-1]['content']},
                                   {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AAAA'}}]
    return {'model': 'qwen3.6:35b-coding', 'stream': True, 'think': True, 'options': {}, 'files': [dict(item)],
            'metadata': {'chat_id': 'c1', 'message_id': 'm2'}, 'messages': messages}


class TheTemplateFindsTheQuestion(unittest.TestCase):
    def inlet(self, body, records):
        original = cb.file_record
        cb.file_record = lookup_of(records)
        try:
            return asyncio.run(cb.Filter().inlet(body, __user__={'id': 'u', 'role': 'admin'}, __metadata__=body['metadata']))
        finally:
            cb.file_record = original

    def test_the_rule_itself(self):
        self.assertIsNone(user_query_index([{'role': 'system', 'content': 'Arc.'}]), 'no user message: the template raises')
        self.assertIsNone(user_query_index([{'role': 'user', 'content': '<tool_response>x</tool_response>'}]))
        self.assertEqual(user_query_index([{'role': 'user', 'content': 'Ciao'}, {'role': 'tool', 'content': 'x'}]), 0)

    def test_first_turns_and_follow_ups_keep_the_question(self):
        doc = {'f': {'status': 'completed', 'content': DOC, 'name': 'cronaca.txt', 'original': None}}
        table = {'f': {'status': 'completed', 'content': '', 'name': 'spese.csv', 'original': TABLE}}
        cases = [
            ('document, first', turn('cronaca.txt', None), doc),
            ('document, follow-up naming the file', turn('cronaca.txt', 'Nel documento allegato cronaca.txt: quando fu acceso?'), doc),
            ('document, follow-up not naming it', turn('cronaca.txt', 'Quando fu acceso il faro? Chi era il medico? Rispondi in due righe.'), doc),
            ('document still indexing, follow-up', turn('cronaca.txt', 'E il medico?'), {'f': {**doc['f'], 'status': 'pending'}}),
            ('table, first', turn('spese.csv', None), table),
            ('table, follow-up', turn('spese.csv', 'E nel 2024 quanto in totale?'), table),
            ('image, follow-up', turn('cronaca.txt', 'Cosa vedi qui?', image=True), doc),
        ]
        for label, body, records in cases:
            with self.subTest(label):
                out = self.inlet(body, records)
                index = user_query_index(out['messages'])
                self.assertIsNotNone(index, f'{label}: {[m["role"] for m in out["messages"]]}')
                self.assertEqual(out['messages'][index]['role'], 'user')
                self.assertTrue(rendered(out['messages'][index]['content']).strip(), label)


if __name__ == '__main__':
    unittest.main()
