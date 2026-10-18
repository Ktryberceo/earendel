"""Extended scheduling, real HTTP control parsing, privacy and idle interruption."""
import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import uuid
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import portable_verification as v
import task_loop as loop
import runtime_diagnostics as d
from test_portable_verification import FakeBackend


class ExtendedTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_profile_body_and_invalid_profile(self):
        for body,expected in (({'profile':'extended'},'extended'), ({},'quick'), ([], 'invalid')):
            reader=asyncio.StreamReader(); payload=json.dumps(body).encode()
            reader.feed_data((f'POST /earendel/verification/start HTTP/1.1\r\nAuthorization: Bearer fixture\r\nX-Earendel-Window: {uuid.uuid4()}\r\nContent-Length: {len(payload)}\r\n\r\n').encode()+payload); reader.feed_eof()
            class Writer:
                def __init__(self): self.data=b''
                def write(self,b): self.data+=b
                async def drain(self): pass
                def close(self): pass
                async def wait_closed(self): pass
            writer=Writer(); runner=AsyncMock(); runner.start.return_value=(202,{'state':'running'})
            with patch.object(loop,'exchange',AsyncMock(return_value=(200,{},b'{}'))), patch.object(loop,'verification_runner',return_value=runner):
                await loop.handle(reader,writer)
            self.assertIn(b'HTTP/1.1 202',writer.data)
            self.assertEqual(runner.start.call_args.args[2],expected)
        r=v.Runner(FakeBackend())
        self.assertEqual((await r.start({},'w',[]))[0],400)

    async def test_repetitions_partial_export_and_quick_after_extended(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(v,'memory_admission',return_value={'allowed':True}):
            r=v.Runner(FakeBackend(),tmp)
            code,_=await r.start({},'w','extended'); self.assertEqual(code,202)
            target=Path(tmp)/'partial.zip'; v.export_run(r.report['run_id'],target,tmp,d.Store(Path(tmp)/'diag'))
            with zipfile.ZipFile(target) as z:
                report=json.loads(z.read('report.json'))
                self.assertEqual(len(report['cases']),48)
                self.assertEqual(report['counts'],{'unobservable':48})
            await r.task
            self.assertEqual(len(r.backend.calls),48)
            self.assertEqual({g['n'] for g in r.report['timing_groups'] if g['case_id'] != 'idle-residency'},{3})
            self.assertEqual({g['n'] for g in r.report['timing_groups'] if g['case_id'] == 'idle-residency'},{1})
            self.assertEqual((await r.start({},'w','quick'))[0],202); await r.task
            self.assertEqual(len(r.report['cases']),15)

    async def test_stop_and_user_activity_during_idle_and_recovery(self):
        for reason in ('stop','user_activity'):
            with tempfile.TemporaryDirectory() as tmp, patch.object(v,'memory_admission',return_value={'allowed':True}), patch.object(d,'sample',return_value={'model_resident':False}), patch.object(d.STORE,'emit'):
                b=v.Backend(loop); b.available=AsyncMock(return_value=True); b.open=AsyncMock(); b.stop=AsyncMock(return_value=True); b.close=AsyncMock(return_value=True); b.release_resources=AsyncMock(return_value=True)
                suite={'version':'fixture','budget_seconds':3,'cases':[{'id':'idle','idle':True,'idle_seconds':2,'sample_interval_seconds':1,'timeout':3},{'id':'never','timeout':1}]}
                r=v.Runner(b,tmp,suite); await r.start({},'w')
                while not r.report.get('active_resource_samples'): await asyncio.sleep(.01)
                await r.stop(reason); await asyncio.wait_for(r.task,1)
                self.assertEqual([c['outcome'] for c in r.report['cases']],['cancelled','cancelled'])
                self.assertEqual(r.report['cleanup'],'released')
                r.backend=FakeBackend(); r.suite={'version':'fixture','budget_seconds':3,'cases':[{'id':'ok','timeout':1}]}
                await r.start({},'w'); await r.task; self.assertEqual(r.report['cases'][0]['outcome'],'passed')

    async def test_idle_timeout_retains_samples_and_recovers(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(v,'memory_admission',return_value={'allowed':True}), patch.object(d,'sample',return_value={'model_resident':False}), patch.object(d.STORE,'emit'):
            b=v.Backend(loop); b.available=AsyncMock(return_value=True); b.open=AsyncMock(); b.stop=AsyncMock(return_value=True); b.close=AsyncMock(return_value=True); b.release_resources=AsyncMock(return_value=True)
            r=v.Runner(b,tmp,{'version':'fixture','budget_seconds':3,'cases':[{'id':'idle','idle':True,'idle_seconds':2,'timeout':.1}]})
            await r.start({},'w'); await r.task
            self.assertEqual(r.report['cases'][0]['outcome'],'timed_out')
            self.assertEqual(len(r.report['cases'][0]['resource_samples']),1)
            self.assertFalse(r.busy)

    def test_schedule_fits_budget_and_keeps_dependencies_ordered(self):
        suite=v.SUITES['extended']; plan=v.plan(suite)
        self.assertEqual(plan['repetitions'],3); self.assertLess(plan['timeout_sum_seconds'],3600)
        self.assertEqual(plan['idle_seconds'],[30,90,180])
        self.assertEqual(len({c['id'] for c in suite['cases']}),48)
        for rep in range(1,4):
            cases=[c['case_id'] for c in suite['cases'] if c['repetition']==rep]
            self.assertEqual(cases[cases.index('context-setup')+1],'context-followup')
            self.assertEqual(cases[cases.index('cancel')+1],'recovery')
            self.assertEqual(cases[-2:],['idle-residency','idle-recovery'])

    def test_groups_do_not_pool_models_outcomes_or_operations(self):
        rows=[dict(id='x',case_id=c,model=m,outcome=o,repetition=i,elapsed_ms=t) for c,m,o,i,t in (
            ('short','light','passed',1,10),('short','light','passed',2,30),('short','medium','passed',1,500),
            ('short','light','failed',3,90),('pdf','light','passed',1,1000))]
        groups=v.grouped_timings(rows); self.assertEqual(len(groups),4)
        self.assertEqual(groups[0]['median_ms'],20); self.assertEqual(groups[0]['n'],2)
        self.assertIsNone(groups[1]['stdev_ms'])

    def test_extended_export_sanitizes_samples_and_comparison(self):
        raw={'suite':v.SUITES['extended']['version'],'run_id':'a'*32,'comparison':{'hostname':'SECRET','model_digests':{'SECRET':'SECRET'},'architecture':'arm64'},
             'cases':[{'id':'pdf-r2','outcome':'passed','resource_samples':[{'prompt':'SECRET','rss_peak_bytes':12}]}], 'active_resource_samples':[{'path':'SECRET','model_resident':False}]}
        report=v.clean_report(raw)
        self.assertNotIn('SECRET',json.dumps(report)); self.assertEqual(report['cases'][0]['repetition'],2)
        self.assertEqual(report['cases'][0]['resource_samples'],[{'rss_peak_bytes':12}])
