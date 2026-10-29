"""The status line a turn shows inside its pending answer (S4, 2026-10-28: it replaced the floating
box over the sidebar; these are the facts tests/test_progress.cjs and test_project_mode.cjs proved
for that box)."""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import reasoning  # noqa: E402
import task_loop  # noqa: E402

BASE = {'phase': 'generation', 'round': 2, 'round_limit': 12, 'output_bytes': 0, 'thinking_bytes': 0,
        'checks_started': 0, 'checks_completed': 0, 'checks_passed': 0, 'checks_failed': 0,
        'phase_elapsed_ms': 3000, 'last_event_age_ms': 3000, 'last_fragment_age_ms': None}


def job(progress, elapsed=65000, **extra):
    return {'kind': 'developer', 'elapsed_ms': elapsed, 'notice': 'Progetto: correggo e verifico.',
            'developer_progress': progress, **extra}


class StatusLine(unittest.TestCase):
    line = staticmethod(reasoning.status_line)

    def test_job_progress_is_truthful_and_a_silent_wait_says_so(self):
        line = self.line(job(BASE))
        self.assertTrue(line.startswith('Progetto: genero le modifiche · tentativo 2 di 12 · Tempo trascorso 1:05'))
        self.assertIn('Fase 0:03 · Attendo i primi dati dal modello', line)
        self.assertNotRegex(line, 'correggo e verifico|verifiche totali concluse|%|Dati ricevuti')
        line = self.line(job({**BASE, 'phase_elapsed_ms': 45000, 'last_event_age_ms': 45000}, 107000))
        self.assertRegex(line, r'1:47.*Fase 0:45.*Attendo i primi dati')
        line = self.line(job({**BASE, 'output_bytes': 64, 'thinking_bytes': 192, 'last_fragment_age_ms': 21000,
                              'private_source': 'SECRET', 'thinking': 'SECRET'}))
        self.assertRegex(line, r'Dati ricevuti 256 B.*Ultimo dato dal modello 21 s fa')
        self.assertNotRegex(line, 'SECRET|%|bloccato|completato')
        line = self.line(job({**BASE, 'output_bytes': 1834, 'thinking_bytes': 0}))
        self.assertIn('Dati ricevuti 1.834 B', line)

    def test_the_tool_loop_counter_shows_its_real_limit_past_round_12(self):
        # The tool loop allows 80 turns (developer_tools.MAX_TURNS); a cap of 12 hid "di 80" and dropped
        # the counter after round 12 (design session, 2026-10-29).
        self.assertIn('tentativo 13 di 80', self.line(job({**BASE, 'round': 13, 'round_limit': 80})))
        self.assertIn('tentativo 80 di 80', self.line(job({**BASE, 'round': 80, 'round_limit': 80})))
        self.assertNotIn('tentativo', self.line(job({**BASE, 'round': 81, 'round_limit': 80})))

    def test_check_outcomes_appear_only_when_consistent(self):
        line = self.line(job({**BASE, 'phase': 'check', 'checks_started': 3, 'checks_completed': 2,
                              'checks_passed': 1, 'checks_failed': 1}))
        self.assertRegex(line, r'build e test · tentativo 2 di 12 · verifiche totali concluse 2/3 \(1 riuscite, 1 fallite\)')
        self.assertNotIn('Attendo i primi dati', line)

    def test_invalid_metadata_invents_no_count_check_or_phase(self):
        line = self.line(job({**BASE, 'round': True, 'phase_elapsed_ms': float('inf'), 'output_bytes': -1,
                              'thinking_bytes': 'SECRET', 'last_fragment_age_ms': '<img src=x>',
                              'checks_started': 1, 'checks_completed': 2, 'checks_passed': 2, 'checks_failed': 0}))
        self.assertNotRegex(line, 'tentativo|verifiche|SECRET|img|inf|Dati ricevuti')
        self.assertTrue(self.line(job({**BASE, 'phase': '__proto__'})).startswith('Progetto: correggo e verifico.'))

    def test_terminal_outcomes_show_their_notice_and_an_answer_shows_nothing(self):
        line = self.line({**job(BASE), 'outcome': 'annullata', 'phase': 'annullata', 'notice': 'Richiesta annullata.'})
        self.assertTrue(line.startswith('Richiesta annullata.'))
        self.assertNotRegex(line, 'Attendo|Dati ricevuti')
        for outcome in ('fallita', 'scaduta'):
            self.assertTrue(self.line({**job(BASE), 'outcome': outcome, 'phase': outcome,
                                       'notice': 'Esito terminale.'}).startswith('Esito terminale.'))
        self.assertEqual(self.line({**job(BASE), 'outcome': 'risposta', 'phase': 'risposta', 'notice': ''}), '')
        self.assertEqual(self.line({'label': 'Rispondo.', 'elapsed_ms': 9000}), 'Rispondo. · Tempo trascorso 0:09')

    def test_the_route_and_who_chose_it_are_named(self):
        line = self.line({'kind': 'tool', 'phase': 'attesa', 'label': "File: il modello scrive il contenuto dell'allegato.",
                          'elapsed_ms': 45000, 'route': 'file', 'route_source': 'model'})
        self.assertEqual(line, "File: il modello scrive il contenuto dell'allegato. · Tempo trascorso 0:45 · "
                               'Percorso: file (scelto dal modello)')
        line = self.line({'kind': 'routing', 'phase': 'instradamento', 'label': 'Arc legge la richiesta e sceglie cosa fare.',
                          'elapsed_ms': 2000, 'route': 'bogus', 'route_source': 'x'})
        self.assertEqual(line, 'Arc legge la richiesta e sceglie cosa fare. · Tempo trascorso 0:02')


class StatusEvents(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.posted = []
        self.saved = dict(task_loop.ACTIVE), dict(task_loop.ROUTING), dict(task_loop.STATUS_SHOWN)
        task_loop.ACTIVE.clear(); task_loop.ROUTING.clear(); task_loop.STATUS_SHOWN.clear()

        async def fake(method, path, headers, body, timeout=3):
            self.posted.append((path, body))
            return 200, {}, b'{}'
        self.patch = patch.object(task_loop, 'exchange', fake)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        for target, saved in zip((task_loop.ACTIVE, task_loop.ROUTING, task_loop.STATUS_SHOWN), self.saved):
            target.clear(); target.update(saved)

    async def test_a_waiting_answer_shows_its_line_once_per_change_and_loses_it_when_text_arrives(self):
        import json
        auth = {'authorization': 'Bearer t'}
        task_loop.ROUTING['m1'] = {'kind': 'routing', 'phase': 'instradamento', 'started_at': 100.0,
                                   'limit_s': 30, 'chat_id': 'c1', 'auth': auth}
        task_loop.ROUTING[object()] = {'kind': 'routing', 'phase': 'instradamento', 'started_at': 100.0}
        await task_loop.status_tick(102.0)
        await task_loop.status_tick(102.4)
        self.assertEqual(len(self.posted), 1)
        path, body = self.posted[0]
        self.assertEqual(path, '/api/v1/chats/c1/messages/m1/event')
        self.assertEqual(json.loads(body), {'type': 'status', 'data': {
            'description': 'Arc legge la richiesta e sceglie cosa fare. · Tempo trascorso 0:02', 'done': False}})
        task_loop.ROUTING.pop('m1')
        task_loop.ACTIVE['m1'] = {'chat_id': 'c1', 'auth': auth, 'started_at': 100.0, 'phase': 'attesa',
                                  'kind': 'chat', 'notice': '', 'route': 'chat', 'route_source': 'model'}
        await task_loop.status_tick(141.0)
        self.assertEqual(json.loads(self.posted[-1][1])['data']['description'],
                         'In attesa della risposta. · Tempo trascorso 0:41 · Percorso: chat (scelto dal modello)')
        task_loop.ACTIVE['m1']['shown_chars'] = 12
        await task_loop.status_tick(142.0)
        self.assertEqual(json.loads(self.posted[-1][1])['data'], {'description': '', 'done': True, 'hidden': True})
        count = len(self.posted)
        await task_loop.status_tick(143.0)
        self.assertEqual(len(self.posted), count)

    async def test_a_project_live_view_and_a_finished_turn_take_the_line_away(self):
        import json
        auth = {'authorization': 'Bearer t'}
        task_loop.ACTIVE['m2'] = {'chat_id': 'c2', 'auth': auth, 'started_at': 0.0, 'phase': 'inoltro', 'notice': ''}
        task_loop.ACTIVE['m3'] = {'chat_id': 'c3', 'auth': auth, 'started_at': 0.0, 'phase': 'inoltro', 'notice': ''}
        await task_loop.status_tick(1.0)
        self.assertEqual(len(self.posted), 2)
        task_loop.ACTIVE['m2']['developer_live'] = object()
        task_loop.ACTIVE.pop('m3')
        await task_loop.status_tick(2.0)
        hidden = {path for path, body in self.posted[2:] if json.loads(body)['data'].get('hidden')}
        self.assertEqual(hidden, {'/api/v1/chats/c2/messages/m2/event', '/api/v1/chats/c3/messages/m3/event'})


if __name__ == '__main__':
    unittest.main()
