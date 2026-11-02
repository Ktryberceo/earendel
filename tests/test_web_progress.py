"""Live test final26: a web answer showed nothing for 95-109 s (docs/measurements/2026-11-final26-web-timing.md).
The chat filter's stream hook sees each tool call the model makes, just before Open WebUI runs it,
and shows a fixed Italian status line at once: «Cerco in rete…», «Leggo 2 pagine…». No query, no
address, no page text in the line. When the answer starts, the last line is closed (done)."""
import asyncio
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import context_budget as cb  # noqa: E402

QUESTION = 'Che tempo farà domani a Lisbona? Guarda in rete.'


def call(name, arguments):
    return {'index': 0, 'id': f'call-{name}', 'type': 'function', 'function': {'name': name, 'arguments': arguments}}


def chunk(*calls, content=None):
    delta = {}
    if calls:
        delta['tool_calls'] = list(calls)
    if content is not None:
        delta['content'] = content
    return {'choices': [{'delta': delta}]}


def body(*earlier_rounds):
    messages = [{'role': 'user', 'content': 'domanda di prima'},
                {'role': 'assistant', 'content': '', 'tool_calls': [call('fetch_url', '{"url": "https://vecchia.example"}')]},
                {'role': 'tool', 'content': 'vecchia pagina'}, {'role': 'assistant', 'content': 'risposta di prima'},
                {'role': 'user', 'content': QUESTION}]
    for names in earlier_rounds:
        messages.append({'role': 'assistant', 'content': '', 'tool_calls': [call(n, '{}') for n in names]})
        messages.extend({'role': 'tool', 'content': 'risultato'} for _ in names)
    return {'messages': messages}


class WebProgress(unittest.TestCase):
    def run_stream(self, events, request, metadata=None):
        shown = []

        async def emit(event):
            shown.append(event)

        metadata = {} if metadata is None else metadata
        results = [asyncio.run(cb.Filter().stream(e, __body__=request, __metadata__=metadata, __event_emitter__=emit))
                   for e in events]
        return shown, results

    def statuses(self, shown):
        return [(e['data']['description'], e['data']['done']) for e in shown if e.get('type') == 'status']

    def test_a_search_shows_a_fixed_line_at_once(self):
        shown, results = self.run_stream([chunk(call('search_web', '{"query": "meteo Lisbona domani"}'))], body())
        self.assertEqual(self.statuses(shown), [('Cerco in rete…', False)])
        self.assertEqual(results[0]['choices'][0]['delta']['tool_calls'][0]['function']['name'], 'search_web')

    def test_each_search_and_each_page_is_counted_in_this_turn_only(self):
        shown, _ = self.run_stream([chunk(call('search_web', '{"query": "x"}'))], body(['search_web']))
        self.assertEqual(self.statuses(shown), [('Cerco in rete: 2 ricerche…', False)])
        shown, _ = self.run_stream([chunk(call('fetch_url', '{"url": "https://meteo.example/lisbona"}'))],
                                   body(['search_web']))
        self.assertEqual(self.statuses(shown), [('Leggo 1 pagina…', False)])
        shown, _ = self.run_stream([chunk(call('fetch_url', '{"url": "https://a.example"}'), call('fetch_url', '{"url": "https://b.example"}'))],
                                   body(['search_web', 'fetch_url']))
        self.assertEqual(self.statuses(shown), [('Leggo 2 pagine…', False), ('Leggo 3 pagine…', False)])

    def test_the_line_never_shows_the_query_the_address_or_the_page(self):
        shown, _ = self.run_stream([chunk(call('search_web', '{"query": "meteo Lisbona domani"}'),
                                          call('fetch_url', '{"url": "https://meteo.example/lisbona"}'))], body())
        for text, _ in self.statuses(shown):
            for secret in ('Lisbona', 'meteo', 'example', 'http'):
                self.assertNotIn(secret, text)

    def test_the_answer_closes_the_last_line(self):
        metadata = {}
        shown, _ = self.run_stream([chunk(call('fetch_url', '{"url": "https://a.example"}'))], body(['search_web']), metadata)
        more, _ = self.run_stream([chunk(content='Domani a Lisbona '), chunk(content='sole.')],
                                  body(['search_web'], ['fetch_url']), metadata)
        self.assertEqual(self.statuses(shown + more), [('Leggo 1 pagina…', False), ('Ho letto 1 pagina.', True)])

    def test_a_search_only_answer_closes_with_its_own_line(self):
        metadata = {}
        shown, _ = self.run_stream([chunk(call('search_web', '{"query": "x"}'))], body(), metadata)
        more, _ = self.run_stream([chunk(content='Ecco.')], body(['search_web']), metadata)
        self.assertEqual(self.statuses(more), [('Ho cercato in rete.', True)])

    def test_plain_answers_and_other_tools_show_nothing(self):
        shown, results = self.run_stream([chunk(content='Ciao.')], {'messages': [{'role': 'user', 'content': 'Ciao'}]})
        self.assertEqual(shown, [])
        self.assertEqual(results[0], chunk(content='Ciao.'))
        shown, _ = self.run_stream([chunk(call('search_sessions', '{"query": "x"}'))], body())
        self.assertEqual(shown, [])
        event = chunk(call('search_web', '{"query": "x"}'))
        self.assertEqual(asyncio.run(cb.Filter().stream(event, __body__=body())), event, 'no emitter: unchanged')

    def test_a_streamed_call_counts_once_although_its_arguments_arrive_in_pieces(self):
        first = call('search_web', '{"query": ')
        rest = {'index': 0, 'function': {'arguments': '"x"}'}}
        shown, _ = self.run_stream([chunk(first), chunk(rest)], body())
        self.assertEqual(self.statuses(shown), [('Cerco in rete…', False)])


if __name__ == '__main__':
    unittest.main()
