import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import portable_verification as v
import runtime_diagnostics as d
import write_file_tool as writer
import task_loop as loop


class FakeBackend:
    def __init__(self):
        self.occupied = False; self.available_now = True; self.calls = []; self.stops = 0
        self.released = False; self.unsafe = False; self.waiting = asyncio.Event()
    def busy(self): return self.occupied or self.unsafe
    async def available(self, auth): return self.available_now
    async def open(self, auth, run): pass
    async def execute(self, case, runner):
        self.calls.append(case['id'])
        if case['id'] == 'stop-failure':
            self.unsafe = True
            raise v.CaseResult('failed', 'stop_unacknowledged')
        if case['id'] == 'timeout': await asyncio.sleep(2)
        if case['id'] == 'error': raise OSError('SECRET /Users/private')
        if case['id'] == 'unavailable': raise v.CaseResult('skipped', 'model_unavailable')
        if case['id'] == 'waiting':
            self.waiting.set()
            while not runner.stop_reason: await asyncio.sleep(.001)
        return {'matched':True}
    async def stop(self): self.stops += 1; return True
    async def release_resources(self): return True
    async def close(self): self.released = True; return True


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.memory = patch.object(v, 'memory_admission', return_value={'allowed':True})
        self.memory.start(); self.addCleanup(self.memory.stop)
    def runner(self, names, budget=3):
        return v.Runner(FakeBackend(), self.root, {'version':'fixture.1','budget_seconds':budget,
            'cases':[{'id':n,'timeout':.03} for n in names]})
    async def test_busy_memory_and_unknown_tasks_refuse_without_run(self):
        r = self.runner(['ok']); r.backend.occupied = True
        self.assertEqual((await r.start({}, 'window'))[0], 409); self.assertIsNone(r.report)
        r.backend.occupied = False; r.backend.available_now = False
        self.assertEqual((await r.start({}, 'window'))[0], 409)
        r.backend.available_now = True
        with patch.object(v, 'memory_admission', return_value={'allowed':False}):
            self.assertEqual((await r.start({}, 'window'))[0], 409)
        self.assertFalse(list(self.root.iterdir()))
    async def test_timeout_error_skip_and_recovery(self):
        r = self.runner(['timeout','error','unavailable','ok'])
        self.assertEqual((await r.start({}, 'window'))[0], 202)
        await r.task
        self.assertEqual([c['outcome'] for c in r.report['cases']], ['timed_out','failed','skipped','passed'])
        self.assertEqual(r.backend.stops, 2); self.assertTrue(r.backend.released); self.assertFalse(r.busy)
        self.assertNotIn('SECRET', (self.root/r.report['run_id']/'report.json').read_text())
        self.assertEqual(sum(g['n'] for g in r.report['timing_groups']), 4)
    async def test_stop_partial_export_then_new_success(self):
        r = self.runner(['waiting','ok']); r.suite['cases'][0]['timeout'] = 2
        await r.start({}, 'window'); await r.backend.waiting.wait()
        run = r.report['run_id']; store = d.Store(self.root/'diagnostics')
        store.emit({'event':'request','validation_run_id':run,'request_id':'a'*32})
        store.emit({'event':'request','validation_run_id':'b'*32,'request_id':'c'*32})
        target = self.root/'partial.zip'; v.export_run(run, target, self.root, store)
        with zipfile.ZipFile(target) as z:
            self.assertEqual(json.loads(z.read('diagnostics/summary.json'))['request_count'], 1)
            self.assertEqual(json.loads(z.read('report.json'))['state'], 'running')
        await r.stop(); await r.task
        self.assertEqual(r.backend.calls, ['waiting'])
        self.assertTrue(all(c['outcome'] == 'cancelled' for c in r.report['cases']))
        r.suite['cases'] = [{'id':'ok','timeout':1}]
        self.assertEqual((await r.start({}, 'window'))[0], 202); await r.task
        self.assertEqual(r.report['cases'][0]['outcome'], 'passed')
    async def test_user_activity_during_admission_prevents_start(self):
        r = self.runner(['ok'])
        async def admission(auth):
            await r.stop('user_activity'); return True
        r.backend.available = admission
        self.assertEqual((await r.start({}, 'window'))[0],409)
        self.assertEqual(r.backend.calls, [])
    async def test_budget_no_sends_and_concurrent_start(self):
        r = self.runner(['ok'], budget=0)
        first, second = await asyncio.gather(r.start({}, 'a'), r.start({}, 'b'))
        self.assertEqual(sorted([first[0],second[0]]), [202,409]); await r.task
        self.assertEqual(r.backend.calls, [])
        self.assertEqual(r.report['cases'][0]['outcome'], 'timed_out')
    async def test_unacknowledged_stop_never_dispatches_recovery(self):
        r = self.runner(['stop-failure','recovery'])
        await r.start({}, 'window'); await r.task
        self.assertEqual(r.backend.calls, ['stop-failure'])
        self.assertEqual(r.report['cases'][0]['outcome'], 'failed')
        self.assertEqual(r.report['cases'][1]['outcome'], 'unobservable')
        self.assertEqual(r.report['state'], 'error')
        self.assertTrue(r.status()['cleanup_pending'])
        self.assertEqual((await r.start({}, 'window'))[0],409)
    async def test_timeout_preserves_outcome_when_stop_is_unconfirmed(self):
        r = self.runner(['timeout','recovery'])
        async def failed_stop():
            r.backend.unsafe = True
            return False
        r.backend.stop = failed_stop
        await r.start({}, 'window'); await r.task
        self.assertEqual(r.backend.calls, ['timeout'])
        self.assertEqual([c['outcome'] for c in r.report['cases']], ['timed_out','unobservable'])
    async def test_unsafe_backend_never_adjusts_model_lease(self):
        b = v.Backend(loop); b.unsafe = True
        self.assertFalse(await b.release_resources())
    async def test_stop_waits_for_observable_task_and_serializes_requests(self):
        turn = {'window_id':'owned','message_id':'message','cancelled':False}
        reads = []; concurrency = [0,0]
        async def fetch(*args):
            reads.append(1)
            return {} if len(reads)==1 else {'output':[{'type':'message'}]}
        async def stop_window(window):
            concurrency[0] += 1; concurrency[1] = max(concurrency)
            self.assertGreaterEqual(len(reads),2)
            await asyncio.sleep(.01)
            turn['cancelled'] = True; concurrency[0] -= 1
            return {'stopped':True}
        backend_loop = SimpleNamespace(ACTIVE={'message':turn}, turn_busy=lambda t:not t['cancelled'],
                                      fetch_message=fetch, stop_window=stop_window)
        b=v.Backend(backend_loop); b.window='owned'; b.chat_id='synthetic'
        async def request(*args): return {'task_ids':[]}
        b.request=request
        self.assertEqual(await asyncio.gather(b.stop(),b.stop()),[True,True])
        self.assertEqual(concurrency[1],1); self.assertFalse(b.unsafe)
    async def test_resource_release_failure_stops_dispatch(self):
        r = self.runner(['ok','next'])
        async def failed(): return False
        r.backend.release_resources = failed
        await r.start({}, 'window'); await r.task
        self.assertEqual(r.backend.calls, ['ok'])
        self.assertEqual(r.report['state'], 'error')
        self.assertEqual([c['outcome'] for c in r.report['cases']], ['failed','unobservable'])
    async def test_export_failure_preserves_existing_destination(self):
        r = self.runner(['ok']); await r.start({}, 'w'); await r.task
        target = self.root/'old.zip'; target.write_bytes(b'old')
        store = d.Store(self.root/'d')
        with patch.object(store, 'export', side_effect=OSError('secret')):
            with self.assertRaises(OSError): v.export_run(r.report['run_id'], target, self.root, store)
        self.assertEqual(target.read_bytes(), b'old')


class VerificationTests(unittest.TestCase):
    def test_pdf_structure_text_escaping_and_corruption(self):
        pdf = writer.pdf_bytes('200 ml\ntre minuti\nVERIFICA-307 (ok) \\ fine')
        self.assertIn('VERIFICA-307 (ok) \\ fine', v.pdf_text(pdf))
        for bad in (pdf.replace(b'startxref', b'wrongxref'), pdf.replace(b'/Length ',b'/Length 9'),
                    pdf.replace(b'/Count 1', b'/Count 2'), pdf.replace(b'/Root 1', b'/Root 9'), b'%PDF-1.4\n200 ml tre minuti VERIFICA-307\n%%EOF'):
            with self.assertRaises(ValueError): v.pdf_text(bad)
    def test_report_export_allowlist(self):
        secret = '/Users/private secret@example.com password'
        raw = {'run_id':'a'*32,'state':'finished','prompt':secret,'configuration':{'prompt':secret},
               'cases':[{'id':'pdf','outcome':'passed','reason':secret,'content':secret,
                         'evidence':{'path':secret,'model':secret,'sha256':secret,'bytes':12}}]}
        report = v.clean_report(raw)
        self.assertNotIn(secret, json.dumps(report))
        self.assertEqual(report['cases'][0]['evidence'], {'bytes':12})
    def test_timing_one_sample_is_not_dispersion(self):
        self.assertIsNone(v.timing([])['median_ms']); self.assertIsNone(v.timing([20])['stdev_ms'])
        self.assertEqual(v.timing([10,20,30])['stdev_ms'], 10)
    def test_versioned_fixture_does_not_include_heavy_or_remote(self):
        self.assertEqual(v.SUITE['budget_seconds'],600)
        self.assertEqual(len(v.SUITE['cases']),15)
        self.assertTrue(all(c['timeout'] > 0 for c in v.SUITE['cases']))
        self.assertTrue(v.red_png().startswith(b'\x89PNG'))
    def test_portable_revision_covers_runner_and_suite(self):
        self.assertEqual(len(loop.MODULE_REVISION),64)


if __name__ == '__main__': unittest.main()
