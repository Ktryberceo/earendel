"""EAR-104 adapter boundaries plus opt-in real pinned CLI qualification."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_workspace import Workspace
from rea_adapter import ReaAdapter, ReaError, _canonical, _identity, MAX_EVIDENCE_BYTES

FIXTURE = Path(__file__).resolve().parents[1] / 'tests/fixtures/rea/ear-104-fixture-v1.json'

class AdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='ear-104-adapter-test-')
        self.root = Path(self.temporary.name) / 'target'
        self.root.mkdir()
        self.spec = json.loads(FIXTURE.read_text())
        for row in self.spec['files']:
            p = self.root / row['path']
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_text(row['content_utf8'])
        self.workspace = Workspace(self.root)
        self.adapter = ReaAdapter(self.workspace, 'adapter-test')

    async def asyncTearDown(self):
        await self.adapter.close()
        self.temporary.cleanup()

    def stage_without_tools(self):
        # Dedicated unit staging, not a claimed real tool preparation.
        self.adapter.staging = self.root
        self.adapter.source_rows = self.adapter._sources()

    async def test_literal_import_escape_rejected(self):
        self.stage_without_tools()
        (self.root / 'main.cjs').write_text("require('../outside.cjs')")
        with self.assertRaisesRegex(ReaError, 'unsupported_target'):
            self.adapter._validate_static_paths()

    async def test_manifest_main_escape_rejected(self):
        self.stage_without_tools()
        (self.root / 'package.json').write_text('{"main":"../outside.js"}')
        with self.assertRaisesRegex(ReaError, 'unsupported_target'):
            self.adapter._validate_static_paths()

    async def test_source_mutation_rejected(self):
        self.stage_without_tools()
        (self.root / 'main.cjs').write_text('changed')
        with self.assertRaisesRegex(ReaError, 'project_changed'):
            self.adapter._check_sources()

    async def test_prompt_injection_is_not_executed(self):
        self.stage_without_tools()
        before = self.adapter._sources()
        self.adapter._validate_static_paths()
        self.assertEqual(before, self.adapter._sources())
        self.assertFalse((self.root / 'node_modules').exists())

    async def test_missing_tools_no_fallback_or_download(self):
        self.adapter.tool_root = Path(self.temporary.name) / 'absent'
        with self.assertRaisesRegex(ReaError, 'rea_prerequisite_missing'):
            await self.adapter.prepare()
        self.assertFalse(self.adapter.tool_root.exists())

    async def test_cancel_before_prepare(self):
        self.adapter.cancel_event = asyncio.Event()
        self.adapter.cancel_event.set()
        with self.assertRaisesRegex(ReaError, 'cancelled'):
            await self.adapter.prepare()
        self.assertIsNone(self.adapter.scratch)

    async def test_invalid_seed_does_not_spawn(self):
        application = {'evidence_id': 'test'}
        self.adapter._evidence['application'] = application
        with self.assertRaisesRegex(ReaError, 'feature_not_found'):
            await self.adapter.trace(application, {'kind': 'shell', 'value': 'whoami'})

    async def test_kernel_identity_has_run_token(self):
        if sys.platform != 'darwin':
            self.skipTest('Darwin ownership')
        row = _identity(os.getpid())
        self.assertEqual(row['pid'], os.getpid())
        self.assertEqual(row['uid'], os.getuid())
        self.assertGreater(row['run_token'][0], 0)

    @unittest.skipUnless(os.environ.get('EARENDEL_REA_TOOLS_DIR'), 'explicit private tools prefix needed')
    async def test_real_static_cli_complete_evidence(self):
        before = self.adapter._sources()
        application = await self.adapter.analyze()
        view = await self.adapter.view(application)
        trace = await self.adapter.trace(application, {'kind': 'channel', 'value': 'earendel:export-note', 'match': 'exact', 'case_sensitive': True})
        self.assertIn('graph', application['normalized_result'])
        self.assertEqual(view['parameters']['parent_evidence_id'], application['evidence_id'])
        self.assertIn('normalized_result', trace)
        self.assertEqual(before, self.adapter._sources())
        self.assertTrue(self.adapter.confinement_proof['confirmed'])
        self.assertTrue(self.adapter.cleanup_proof['confirmed'])
        self.assertFalse((self.root / 'node_modules').exists())
        self.assertGreater(self.adapter.records[1]['bytes'], 32768)

    @unittest.skipUnless(os.environ.get('EARENDEL_REA_TOOLS_DIR'), 'explicit private tools prefix needed')
    async def test_real_stop_and_first_resume(self):
        await self.adapter.prepare()
        self.adapter.cancel_event = asyncio.Event()
        run = asyncio.create_task(self.adapter._run_raw([str(self.adapter.node), '-e', 'setInterval(()=>{},1000)'], 'stop-test', timeout=10))
        while self.adapter._active is None:
            await asyncio.sleep(.01)
        self.adapter.cancel_event.set()
        with self.assertRaisesRegex(ReaError, 'cancelled'):
            await run
        self.assertTrue(self.adapter.cleanup_proof['confirmed'])
        self.adapter.cancel_event.clear()
        application = await self.adapter.analyze()
        self.assertIn('evidence_id', application)

    @unittest.skipUnless(os.environ.get('EARENDEL_REA_TOOLS_DIR'), 'explicit private tools prefix needed')
    async def test_real_stop_compiler_and_detached_worker(self):
        for phase in ('compiler', 'worker'):
            if self.adapter._closed:
                self.adapter = ReaAdapter(self.workspace, 'stop-' + phase)
            await self.adapter.prepare()
            self.adapter.cancel_event = asyncio.Event()
            baseline = set(self.adapter._owned)
            task = asyncio.create_task(self.adapter.analyze())
            observed = None
            until = asyncio.get_running_loop().time() + 30
            while not task.done() and asyncio.get_running_loop().time() < until:
                for pid, row in list(self.adapter._owned.items()):
                    if pid in baseline or not self.adapter._same(row):
                        continue
                    if phase == 'compiler' and row['executable'].endswith(('/swift-driver', '/swift-frontend')):
                        observed = row
                    if phase == 'worker' and self.adapter._active is not None and pid != self.adapter._active.pid and row['executable'] == str(self.adapter.node):
                        observed = row
                if observed:
                    break
                await asyncio.sleep(.005)
            self.assertIsNotNone(observed, phase + ' was not observed alive')
            start = asyncio.get_running_loop().time()
            self.adapter.cancel_event.set()
            with self.assertRaisesRegex(ReaError, 'cancelled'):
                await task
            self.assertLess(asyncio.get_running_loop().time() - start, 10)
            self.assertTrue(self.adapter.cleanup_proof['confirmed'])
            self.assertFalse(self.adapter._same(observed))
            # The first request succeeds, without any repair request in between.
            self.adapter.cancel_event.clear()
            self.assertIn('evidence_id', await self.adapter.analyze())
            await self.adapter.close()

    @unittest.skipUnless(os.environ.get('EARENDEL_REA_TOOLS_DIR'), 'explicit private tools prefix needed')
    async def test_parent_sandbox_refusal_is_specific_and_cleanup_confirmed(self):
        # macOS cannot sandbox_apply a second time in an already sandboxed
        # backend. The supervisor must nevertheless inventory/clean its own
        # child using the prepared no-suid ps, never system /bin/ps.
        profile = Path(self.temporary.name) / 'parent.sb'
        profile.write_text('(version 1)(allow default)(deny network*)'
                           '(allow network-inbound (local tcp "localhost:47521"))'
                           '(allow network-outbound (remote tcp "localhost:47522")'
                           ' (remote tcp "localhost:11434"))')
        script = """
import asyncio,json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from developer_workspace import Workspace
from rea_adapter import ReaAdapter,ReaError
async def main():
    adapter=ReaAdapter(Workspace(sys.argv[2]),'parent-sandbox-test')
    result={}
    try:
        await adapter.prepare()
        result['reason']='unexpected_success'
    except ReaError as exc:
        result['reason']=exc.reason
        result['detail']=exc.detail
    finally:
        await adapter.close()
        result['cleanup']=adapter.cleanup_proof['confirmed']
        result['scratch_exists']=bool(adapter.scratch and adapter.scratch.exists())
    print(json.dumps(result))
asyncio.run(main())
"""
        command = ['/usr/bin/sandbox-exec', '-f', str(profile), sys.executable, '-B', '-c', script,
                   str(Path(__file__).resolve().parents[1] / 'scripts'), str(self.root)]
        process = await asyncio.to_thread(subprocess.run, command, capture_output=True, timeout=40,
                                          env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        self.assertEqual(process.returncode, 0, process.stderr.decode(errors='replace'))
        result = json.loads(process.stdout)
        self.assertEqual(result['reason'], 'analysis_confinement_unavailable')
        self.assertEqual(result['detail']['exit'], 71)
        self.assertIn('sandbox_apply:', result['detail']['stderr'])
        self.assertTrue(result['cleanup'])
        self.assertFalse(result['scratch_exists'])

    @unittest.skipUnless(os.environ.get('EARENDEL_REA_TOOLS_DIR'), 'explicit private tools prefix needed')
    async def test_real_output_overflow_fails_without_json_success(self):
        await self.adapter.prepare()
        with self.assertRaisesRegex(ReaError, 'analysis_resource_limit'):
            await self.adapter._run_raw([str(self.adapter.node), '-e', "process.stdout.write('x'.repeat(9*1024*1024))"], 'overflow', timeout=10)
        self.assertTrue(self.adapter.cleanup_proof['confirmed'])
        self.assertNotIn('application', self.adapter._evidence)
        self.assertFalse(self.adapter.records[-1]['complete'])
        self.assertEqual(self.adapter.records[-1]['reason'], 'analysis_resource_limit')

if __name__ == '__main__':
    unittest.main()
