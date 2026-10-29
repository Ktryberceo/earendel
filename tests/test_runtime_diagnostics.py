import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import runtime_diagnostics as d
import task_loop as loop


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = 200000.0
        self.store = d.Store(self.root / 'store', max_bytes=4096, clock=lambda: self.now)

    def test_privacy_ingestion_and_export(self):
        secret = '/Users/private/Documents/password-secret alice@example.com Bearer credential'
        self.store.emit({'event':'request', 'request_id':'a'*32, 'model':secret, 'prompt':secret,
                         'response':secret, 'path':secret, 'error':secret, 'tool':secret, 'account':secret})
        self.store.emit({'event':'terminal', 'request_id':'a'*32, 'outcome':'cancelled'})
        self.store.emit({'event':'request', 'request_id':'b'*32})
        archive = self.store.export(self.root / 'report.zip')
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(set(z.namelist()), {'events.json','events.csv','requests.json','summary.json','LEGGIMI.txt'})
            for name in z.namelist():
                self.assertNotIn(secret.encode(), z.read(name))
            self.assertEqual(json.loads(z.read('summary.json'))['outcomes'], {'cancelled':1,'partial':1})
        self.assertNotIn(secret, (self.store.directory/'events.jsonl').read_text())
        self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.store.directory.stat().st_mode & 0o777, 0o700)

    def test_job_progress_schema_bounds_and_export_privacy(self):
        unsafe = {'phase':'generation','round':2,'round_limit':12,'output_bytes':64,
                  'thinking_bytes':24,'last_fragment_age_ms':None,'prompt':'PRIVATE',
                  'source':'PRIVATE','rounds':9999,'checks_started':True,'checks_failed':-1,
                  'checks_completed':float('inf'),'phase_elapsed_ms':float('nan')}
        safe = d.clean_job_progress(unsafe)
        self.assertEqual(safe, {'phase':'generation','round':2,'round_limit':12,
                              'output_bytes':64,'thinking_bytes':24,'last_fragment_age_ms':None})
        self.assertEqual(d.clean_job_progress({'phase':'PRIVATE','round':2}),{})
        self.store.emit({'event':'step','job_phase':safe.pop('phase'), **safe, 'prompt':'PRIVATE',
                         'round':9999, 'checks_failed':-1, 'checks_started':True})
        with zipfile.ZipFile(self.store.export(self.root/'progress.zip')) as archive:
            events = json.loads(archive.read('events.json'))
            self.assertNotIn('PRIVATE',json.dumps(events))
            self.assertEqual(events[0]['job_phase'],'generation')
            self.assertNotIn('round',events[0]); self.assertNotIn('checks_started',events[0])

    def test_job_progress_keeps_the_tool_loops_round_and_limit(self):
        # developer_tools.MAX_TURNS is 80: a bound of 12 dropped round_limit always and round after 12.
        safe = d.clean_job_progress({'phase': 'generation', 'round': 13, 'round_limit': 80})
        self.assertEqual((safe.get('round'), safe.get('round_limit')), (13, 80))
        self.assertNotIn('round', d.clean_job_progress({'phase': 'generation', 'round': 10 ** 9}))

    def test_age_size_and_idle_rotation(self):
        self.store.emit({'event':'request','request_id':'a'*32})
        self.now += d.AGE + 1
        self.store.prune()
        self.assertEqual(self.store.read()[0], [])
        for i in range(150):
            self.now += .1
            self.store.emit({'event':'step','step':i})
        self.assertLessEqual((self.store.directory/'events.jsonl').stat().st_size,4096)
        self.assertEqual(self.store.read()[0][-1]['step'],149)
        self.assertNotEqual(self.store.read()[0][0]['step'],0)

    def test_corrupt_oversized_and_export_resanitizes(self):
        self.store.emit({'event':'runtime'})
        with (self.store.directory/'events.jsonl').open('a') as f:
            f.write('not JSON\n')
            f.write(json.dumps({'event':'request','timestamp':self.now,'prompt':'PRIVATE','request_id':'a'*32})+'\n')
        with zipfile.ZipFile(self.store.export(self.root/'report.zip')) as z:
            self.assertNotIn(b'PRIVATE', z.read('events.json'))
            self.assertEqual(json.loads(z.read('summary.json'))['invalid_records'],2)
        (self.store.directory/'events.jsonl').write_text('x'*20000+'\n')
        self.store.prune()
        self.assertLessEqual((self.store.directory/'events.jsonl').stat().st_size,4096)

    def test_failure_isolated_and_destination_preserved(self):
        blocked = self.root/'blocked'; blocked.write_text('existing')
        store = d.Store(blocked)
        self.assertFalse(store.emit({'event':'request'}))
        self.assertEqual(store.errors,1)
        with self.assertRaises(OSError): store.export(self.root/'no.zip')
        self.assertFalse((self.root/'no.zip').exists())
        self.store.emit({'event':'runtime'})
        with self.assertRaises(OSError): self.store.export(blocked/'report.zip')
        with patch.object(d.zipfile.ZipFile, 'writestr', side_effect=OSError('disk full')):
            with self.assertRaises(OSError): self.store.export(blocked)
        self.assertEqual(blocked.read_text(),'existing')
        self.assertEqual(list(self.root.glob('.earendel-diagnostics-*')),[])
        link = self.root/'link.zip'; link.symlink_to(blocked)
        with self.assertRaises(OSError): self.store.export(link)
        path = self.store.directory/'events.jsonl'; path.unlink(); path.symlink_to(blocked)
        self.assertFalse(self.store.emit({'event':'runtime'}))
        self.assertEqual(blocked.read_text(),'existing')

    def test_empty_and_validation_filter(self):
        with zipfile.ZipFile(self.store.export(self.root/'empty.zip')) as z:
            self.assertEqual(json.loads(z.read('summary.json'))['request_count'],0)
        self.store.emit({'event':'request','request_id':'a'*32,'validation_run_id':'b'*32})
        self.store.emit({'event':'request','request_id':'c'*32})
        with zipfile.ZipFile(self.store.export(self.root/'run.zip','b'*32)) as z:
            self.assertEqual(len(json.loads(z.read('events.json'))),1)

    def test_trace_timing_tools_terminal_once(self):
        trace=d.Trace({'model':'qwen3.5:9b'}, self.store)
        message={'output':[{'type':'function_call','call_id':'private','name':'write_file'},
                           {'type':'function_call_output','call_id':'private','status':'failed','output':'secret'}]}
        trace.observe('strumento',message,'private prose')
        trace.observe('strumento',message,'private prose')
        trace.finish('cancelled'); trace.finish('succeeded')
        events,_=self.store.read()
        self.assertEqual(sum(e['event']=='first_content' for e in events),1)
        self.assertEqual(sum(e['event']=='terminal' for e in events),1)
        self.assertEqual([e['tool_outcome'] for e in events if e['event']=='tool'],['started','failed'])
        self.assertEqual(len({e['request_id'] for e in events}),1)
        self.assertNotIn('private',json.dumps(events))
        self.assertGreaterEqual(events[-1]['elapsed_ms'],events[0]['elapsed_ms'])

    def test_service_not_residency_or_response(self):
        class Response:
            def __init__(self,p): self.p=p
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,*args): return json.dumps(self.p).encode()
        values=[{'version':'1.0'}, {'models':[{'name':'qwen3.5:9b'}]}, {'models':[]}]
        with patch.object(d.urllib.request,'urlopen',side_effect=[Response(v) for v in values]):
            sample=d.sample('qwen3.5:9b')
        self.assertTrue(sample['service_available']); self.assertTrue(sample['model_downloaded'])
        self.assertFalse(sample['model_resident']); self.assertNotIn('response_verified',sample)
        with patch.object(d.urllib.request,'urlopen',side_effect=OSError()):
            sample=d.sample('qwen3.5:9b')
        self.assertFalse(sample['service_available']); self.assertIsNone(sample['model_resident'])


class IsolationTests(unittest.TestCase):
    """2026-10-27: tests wrote fake events into the founder's real diagnostics. Under test
    isolation the store refuses the account's real support folder, whatever HOME says."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.account = Path(self.tmp.name) / 'account'
        self.real = self.account / 'Library/Application Support/Earendel/RuntimeDiagnostics'
        # The guard asks the password database, never HOME; here it answers with a stand-in.
        patcher = patch.object(d, 'account_home', return_value=self.account)
        patcher.start(); self.addCleanup(patcher.stop)

    def test_isolation_is_on_in_unittest_and_lifted_only_explicitly(self):
        self.assertTrue(d.test_isolation())
        with patch.dict(os.environ, {'EARENDEL_BRIDGE_ALLOW_HOME': '1'}):
            self.assertFalse(d.test_isolation())

    def test_store_refuses_the_real_folder_in_every_spelling(self):
        link = Path(self.tmp.name) / 'link'
        self.account.mkdir(parents=True); link.symlink_to(self.account)
        spellings = [self.real, Path(str(self.real).upper()), self.real / 'sub' / '..',
                     link / 'Library/Application Support/Earendel/RuntimeDiagnostics',
                     self.account / 'Library/Application Support/Earendel']
        for directory in spellings:
            store = d.Store(directory)
            self.assertFalse(store.emit({'event': 'runtime'}), directory)
            self.assertEqual(store.errors, 1)
            self.assertFalse(store.prune())
            with self.assertRaises(OSError): store.export(Path(self.tmp.name) / 'x.zip')
        self.assertFalse((self.account / 'Library').exists())

    def test_default_store_follows_home_but_never_the_account_folder(self):
        with patch.dict(os.environ, {'HOME': str(self.account)}):
            store = d.Store()
        self.assertFalse(store.emit({'event': 'runtime'}))
        self.assertFalse((self.account / 'Library').exists())
        scratch = d.Store(Path(self.tmp.name) / 'scratch')
        self.assertTrue(scratch.emit({'event': 'runtime'}))

    def test_check_script_isolates_home_and_turns_the_guard_on(self):
        script = (Path(__file__).resolve().parents[1] / 'scripts/check.sh').read_text()
        first_run = script.index('\nrun ')
        for line in ('export EARENDEL_TEST_ISOLATION=1', 'export HOME='):
            self.assertIn(line, script)
            self.assertLess(script.index(line), first_run, line)


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store=d.Store(Path(self.tmp.name))
        self.patch=patch.object(d,'STORE',self.store); self.patch.start(); self.addCleanup(self.patch.stop)
        loop.ACTIVE.clear()

    async def test_error_then_success_and_cancel_then_success(self):
        async def failed(): raise TimeoutError()
        raw=json.dumps({'id':'private-message','chat_id':'private-chat','model':'qwen3.5:9b'}).encode()
        with self.assertRaises(TimeoutError): await loop.single_forward(raw,failed)
        async def ok(): return 200,{},b'{}'
        await loop.single_forward(raw,ok)
        _,turn=loop.begin_turn('cancel','private-chat')
        turn['diagnostics']=d.Trace(store=self.store)
        loop.cancel_turns('chat','private-chat')
        await loop.single_forward(raw,ok)
        events,_=self.store.read()
        self.assertEqual([e['outcome'] for e in events if e['event']=='terminal'],['timed_out','unobservable','cancelled','unobservable'])
        self.assertNotIn('private',json.dumps(events))

    async def test_duplicate_and_partial_export_during_request(self):
        entered,release=asyncio.Event(),asyncio.Event()
        async def sender():
            entered.set(); await release.wait(); return 200,{},b'{}'
        raw=b'{"id":"same","chat_id":"private"}'
        a=asyncio.create_task(loop.single_forward(raw,sender))
        await entered.wait()
        b=asyncio.create_task(loop.single_forward(raw,sender)); await asyncio.sleep(0)
        with zipfile.ZipFile(self.store.export(Path(self.tmp.name)/'partial.zip')) as z:
            outcomes=json.loads(z.read('summary.json'))['outcomes']
            self.assertEqual(outcomes,{'partial':1,'replayed':1})
        release.set(); await asyncio.gather(a,b)
        self.assertEqual(sum(e['event']=='forward' for e in self.store.read()[0]),1)

if __name__=='__main__': unittest.main()
