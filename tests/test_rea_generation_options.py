"""REA-only neutral presence policy: real dispatch/serializer, synthetic I/O only."""
import asyncio
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_jobs as transport
import developer_runtime as runtime
import rea_job
from test_developer_admission import HEADERS, Writer, fixture_loop
from test_rea_job import FakeAdapter, atomic_response, atomic_review_name
import test_rea_job as job_fixtures
import test_rea_runtime as runtime_fixtures


def digest(value):
    return hashlib.sha256(rea_job._json(value).encode()).hexdigest()


# These tests exercise the plan context's overflow, compaction and fallbacks with fixtures sized
# for the 27648-byte budget of the old 32768 window, so they run at that budget. The production
# budget of the 262144 window (256K for every service, 2026-10-29) is pinned and exercised in
# test_context_budget_256k.py.
MECHANICS_BUDGET = 27648
import developer_jobs as _budget_jobs  # noqa: E402
import rea_job as _budget_rea  # noqa: E402
_BUDGET_PATCHES = [patch.object(_budget_jobs, 'CONTEXT_BYTES', MECHANICS_BUDGET), patch.object(_budget_rea, 'CONTEXT_BYTES', MECHANICS_BUDGET)]


def setUpModule():
    for budget_patch in _BUDGET_PATCHES:
        budget_patch.start()


def tearDownModule():
    for budget_patch in reversed(_BUDGET_PATCHES):
        budget_patch.stop()


class MemoryTransport:
    """Capture actual HTTP bytes without binding a port or contacting a model."""
    def __init__(self, *, blocked_at=None, invalid_json=False, thinking_text='', onwrite=None, response_factory=None):
        self.blocked_at, self.invalid_json = blocked_at, invalid_json
        self.thinking_text, self.onwrite = thinking_text, onwrite
        self.response_factory = response_factory
        self.requests, self.writers = [], []
        self.blocked = asyncio.Event()

    async def connect(self, host, port, **kwargs):
        assert host == '127.0.0.1'
        reader = asyncio.StreamReader()
        owner = self

        class Sink:
            closed = False

            def write(self, raw):
                head, body = raw.split(b'\r\n\r\n', 1)
                length = next(line.split(b':', 1)[1] for line in head.split(b'\r\n')
                              if line.lower().startswith(b'content-length:'))
                assert len(body) == int(length)
                request = json.loads(body)
                owner.requests.append((body, request))
                if owner.onwrite:
                    owner.onwrite(request, len(owner.requests))
                thought = (json.dumps({'model': request['model'], 'done': False,
                    'message': {'content': '', 'thinking': owner.thinking_text}}, ensure_ascii=False).encode() + b'\n'
                    if request['think'] is True and owner.thinking_text else b'')
                if len(owner.requests) == owner.blocked_at:
                    if thought:
                        reader.feed_data(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
                            + f'{len(thought):x}\r\n'.encode() + thought + b'\r\n')
                    owner.blocked.set()
                    return
                schema = request['format']
                if owner.response_factory:
                    value = owner.response_factory(request, len(owner.requests))
                elif set(rea_job.contract_api.REVIEW_FIELDS) <= set(schema.get('properties', {})):
                    source = job_fixtures.model_data(request['messages'][-1]['content'])['evidence_view']['sources'][0]
                    value = job_fixtures.source_reviews(source['citation_id'], job_fixtures.joined_source(source))
                    value.update(claims=[], limitations=[])
                elif 'candidate_id' in schema.get('properties', {}):
                    value = {'candidate_id': 's1', 'found': True}
                elif set(schema.get('properties', {})) & set(rea_job.contract_api.REVIEW_FIELDS):
                    name = atomic_review_name(request['messages'])
                    value = {name: atomic_response(request['messages'])}
                else:
                    value = {'fixture': True}
                content = '{' if owner.invalid_json else json.dumps(value, ensure_ascii=False)
                line = json.dumps({'model': request['model'], 'done': True,
                    'message': {'content': content}, 'eval_count': 1}).encode() + b'\n'
                payload = thought + line
                reader.feed_data(b'HTTP/1.1 200 OK\r\nContent-Length: '
                    + str(len(payload)).encode() + b'\r\n\r\n' + payload)
                reader.feed_eof()

            async def drain(self):
                pass

            def close(self):
                self.closed = True

            async def wait_closed(self):
                pass

        sink = Sink()
        self.writers.append(sink)
        return reader, sink


class GenerationOptionsTests(unittest.IsolatedAsyncioTestCase):
    async def capture(self, *, presence=None, profile='structured', invalid_json=False):
        memory = MemoryTransport(invalid_json=invalid_json)
        with patch.object(transport.asyncio, 'open_connection', memory.connect):
            if profile == 'structured':
                value = await transport.generate_structured('unit-model', [], {'type': 'object'},
                    lambda value: value, presence_penalty=presence)
            else:
                try:
                    await transport.generate_plan('unit-model', [], response_profile=profile)
                except ValueError:
                    pass  # Response intentionally is not a DeveloperPlan; HTTP payload is the assertion.
                value = None
        self.assertTrue(all(writer.closed for writer in memory.writers))
        return memory.requests[0], value

    async def test_neutral_override_changes_exactly_one_serialized_option(self):
        (default_bytes, default), value = await self.capture()
        (neutral_bytes, neutral), neutral_value = await self.capture(presence=0)
        expected = copy.deepcopy(default)
        expected['options']['presence_penalty'] = 0
        self.assertEqual(neutral, expected)
        self.assertEqual(value[0], neutral_value[0])
        self.assertEqual(default['options'], {'temperature': 0, 'num_ctx': 262144})
        self.assertIs(default['think'], False)
        self.assertNotEqual(default_bytes, neutral_bytes)
        self.assertEqual(default_bytes, json.dumps(default, ensure_ascii=False).encode())
        for profile in ('implement', 'review'):
            (_, ordinary), _ = await self.capture(profile=profile)
            self.assertEqual(ordinary['options'], default['options'])
            self.assertIs(ordinary['think'], False)

    async def test_invalid_options_and_nonstructured_profile_fail_before_socket(self):
        for value in (True, False, 1, 1.5, -1, float('nan'), float('inf'), '0', {}, []):
            with self.subTest(value=repr(value)), patch.object(transport.asyncio, 'open_connection') as connect:
                with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                    await transport.generate_structured('unit-model', [], {}, lambda x: x,
                                                        presence_penalty=value)
                connect.assert_not_called()
        with patch.object(transport.asyncio, 'open_connection') as connect:
            with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                await transport.generate_plan('unit-model', [], structured_presence_penalty=0)
            connect.assert_not_called()

    async def test_constructor_disallows_unverified_custom_generator_override(self):
        workspace, request, receipt, custom = job_fixtures.JobTests().fixture()
        for value in (True, False, 1, float('nan'), '0'):
            with self.subTest(value=repr(value)), self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                rea_job.ReaJob(workspace, request, 'unit-model', presence_penalty=value)
        with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
            rea_job.ReaJob(workspace, request, 'unit-model', generator=custom, presence_penalty=0)
        job = rea_job.ReaJob(workspace, request, 'unit-model', generator=custom)
        self.assertEqual(job.generation_options, {})

    async def run_job(self, presence=None, *, blocked_at=None, invalid_json=False):
        workspace, request, receipt, _ = job_fixtures.JobTests().fixture()
        memory = MemoryTransport(blocked_at=blocked_at, invalid_json=invalid_json)
        job = rea_job.ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                            adapter_factory=FakeAdapter, presence_penalty=presence)
        return job, memory

    async def test_nine_default_generator_calls_bind_override_before_await_and_export(self):
        for presence in (None, 0):
            with self.subTest(presence=presence):
                job, memory = await self.run_job(presence)
                with patch.object(rea_job, 'model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                        patch.object(transport.asyncio, 'open_connection', memory.connect):
                    result = await job.run()
                self.assertTrue(result['ok'])
                self.assertEqual(len(memory.requests), 9)
                starts = [row for row in job.history if row['phase'] == 'model_request_started']
                self.assertEqual(len(starts), 9)
                for (_, request), metric, start in zip(memory.requests, job.model_metrics, starts):
                    if presence is None:
                        self.assertNotIn('presence_penalty', request['options'])
                        self.assertNotIn('generation_options', metric)
                        self.assertNotIn('generation_options_sha256', start)
                    else:
                        self.assertEqual(request['options'], {'temperature': 0, 'num_ctx': 262144,
                                                             'presence_penalty': 0})
                        self.assertEqual(metric['generation_options'], {'presence_penalty': 0})
                        self.assertEqual(start['generation_options'], metric['generation_options'])
                        self.assertEqual(start['generation_options_sha256'], digest({'presence_penalty': 0}))
                        identity = {key: value for key, value in start.items()
                                    if key not in ('phase', 'call_identity_sha256')}
                        self.assertEqual(start['call_identity_sha256'], digest(identity))
                with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                    metadata = json.loads(archive.read('manifest.json'))['metadata']
                self.assertEqual(metadata['model_metrics'], job.model_metrics)
                self.assertTrue(job.cleanup_ok)

    async def test_later_cancel_retains_pending_option_identity_and_first_resume_succeeds(self):
        job, memory = await self.run_job(0, blocked_at=2)
        with patch.object(rea_job, 'model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                patch.object(transport.asyncio, 'open_connection', memory.connect):
            task = asyncio.create_task(job.run())
            await asyncio.wait_for(memory.blocked.wait(), 2)
            job.cancel.set()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        starts = [row for row in job.history if row['phase'] == 'model_request_started']
        self.assertEqual(len(starts), 2)
        self.assertEqual(len(job.model_metrics), 1)
        self.assertEqual(starts[-1]['generation_options_sha256'], digest({'presence_penalty': 0}))
        self.assertTrue(job.cleanup_ok)
        self.assertTrue(all(writer.closed for writer in memory.writers))
        resumed, second = await self.run_job(0)
        with patch.object(rea_job, 'model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                patch.object(transport.asyncio, 'open_connection', second.connect):
            result = await resumed.run()
        self.assertTrue(result['ok'])
        self.assertEqual(len(second.requests), 9)

    async def test_invalid_json_is_not_repaired_with_neutral_option(self):
        reasons = []
        for presence in (None, 0):
            with self.subTest(presence=presence):
                memory = MemoryTransport(invalid_json=True)
                with patch.object(transport.asyncio, 'open_connection', memory.connect):
                    with self.assertRaises(ValueError) as caught:
                        await transport.generate_structured('unit-model', [], {'type': 'object'},
                                                            lambda x: x, presence_penalty=presence)
                reasons.append(str(caught.exception))
                self.assertTrue(all(writer.closed for writer in memory.writers))
        self.assertEqual(reasons[0], reasons[1])

    async def test_authenticated_real_dispatch_activates_only_host_REA_branch(self):
        with tempfile.TemporaryDirectory(prefix='earendel-rea-options-test-') as directory:
            fixture = runtime_fixtures.ReaRuntimeTests().fixture(directory)
            # This existing presence-policy regression keeps its original nine
            # requests by selecting host Medium; Light aggregation is tested below.
            fixture.loop.verification.CHAT_MODELS = ['host-light', 'fixture']
            memory, constructed = MemoryTransport(), []
            real_class = rea_job.ReaJob
            def adapter_fixture_only(*args, **kwargs):
                kwargs['adapter_factory'] = FakeAdapter
                job = real_class(*args, **kwargs)
                constructed.append(job)
                return job
            async def upload(loop, turn, result):
                return {'id': 'fixture-file', 'type': 'file', 'name': result['name'],
                        'size': len(result['payload']), 'content_type': 'application/zip'}
            async def finish(loop, turn, *args, **kwargs):
                turn.update(developer_lifecycle_finished=True, stop_ok=True)
                turn['stopped_event'].set()
                return True
            with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(fixture.base)}), \
                    patch('developer_sessions.sessions', return_value=fixture.controller), \
                    patch.object(rea_job, 'ReaJob', side_effect=adapter_fixture_only), \
                    patch.object(rea_job, 'model_identity', return_value={'id': 'fixture', 'digest': 'a' * 64}), \
                    patch.object(transport.asyncio, 'open_connection', memory.connect), \
                    patch.object(runtime, 'upload', side_effect=upload), \
                    patch.object(runtime, 'event', new=AsyncMock()), \
                    patch.object(runtime, 'finish_lifecycle', side_effect=finish):
                self.assertTrue(await runtime.dispatch(fixture.loop, fixture.output, fixture.body,
                                                       HEADERS, SimpleNamespace(skill=None)))
                await fixture.loop.ACTIVE['reply']['task']
                await asyncio.sleep(0)
            self.assertEqual(len(constructed), 1)
            self.assertEqual(constructed[0].generation_options, {'presence_penalty': 0})
            self.assertEqual(constructed[0].explanation_mode, 'named-review-wrapper-v1')
            self.assertEqual(len(memory.requests), 9)
            self.assertTrue(all(row['options'].get('presence_penalty') == 0 for _, row in memory.requests))
        for text in ('Ciao', 'Esporta la risposta in TXT', 'Esporta la risposta in PDF'):
            loop = fixture_loop()
            loop.verification = SimpleNamespace(CHAT_MODELS=['fixture'])
            loop.trace_finish = lambda *args: None
            body = {'id': 'ordinary', 'model': 'fixture', 'user_message': text, 'presence_penalty': 0}
            with patch.object(rea_job, 'run_owned', new=AsyncMock()) as analysis:
                self.assertFalse(await runtime.dispatch(loop, Writer(), body, HEADERS, SimpleNamespace(skill=None)))
                analysis.assert_not_called()


if __name__ == '__main__':
    unittest.main()


# Captured on unchanged BUILD34 before adding thinking to production. These are
# complete serializer-body and pending-identity goldens, not semantic answers.
# The nine default request bodies; num_ctx 262144 since 2026-10-29 (256K for every service). With
# 32768 back in place of 262144 they hash to the previous pins, so nothing else changed.
DEFAULT9_BODY_SHA256_34 = (
    'd987e36b6342c33b95fce03b9dc9599e4e58396685a57c4fb8a447470b9c9422',
    '36f3b7c17ed4d264cf89fbe4e6839229f921c954c7f2445e3b57c121cdb92027',
    '8e6183468d108191d6b88b7ddd376ac5db4d93f27482725e8592f720877f9387',
    '0a4a85c122b260f054a6781c118ae1437b26188a4fc4a8b248047dd99def2608',
    '93ea7bbcbe9c40d154913cfdb4cfc4e831191fe7244b6bf8b0b728e1baf3a635',
    '3ebc5b712a8a13b0079304da0a389860ac437626de6910036d5662544cab4e54',
    'd6c4ee3ef1244a45ec0d7d7e9313d53b50279ee1a198a2453ad5ca126ff7ddec',
    '6159fbda11551ae2e0bd18643ed6413f7690794531acaa9ce06a54c1da3dcbd7',
    '19fff6bd4a409276bf3beff6db30d96ff735643e2da55b5d427552a30f9fb8b2',
)
DEFAULT9_STARTED_SHA256_34 = '30917b50c02a319cb822a292faafc0a6beb65262cd08f70781451bc153f07f02'


class ThinkingControlTests(unittest.IsolatedAsyncioTestCase):
    def make_job(self, *, thinking=None, memory=None):
        workspace, request, receipt, _ = job_fixtures.JobTests().fixture()
        job = rea_job.ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
            adapter_factory=FakeAdapter, presence_penalty=0, thinking=thinking)
        return job, memory or MemoryTransport()

    async def execute(self, job, memory):
        with patch.object(rea_job, 'model_identity', return_value={'id': job.model, 'digest': 'a' * 64}), \
                patch.object(transport.asyncio, 'open_connection', memory.connect):
            return await job.run()

    async def test_default_nine_wire_and_pending_identities_are_exact34(self):
        job, memory = self.make_job()
        self.assertTrue((await self.execute(job, memory))['ok'])
        self.assertEqual(tuple(hashlib.sha256(raw).hexdigest() for raw, _ in memory.requests),
                         DEFAULT9_BODY_SHA256_34)
        starts = [row for row in job.history if row['phase'] == 'model_request_started']
        self.assertEqual(digest(starts), DEFAULT9_STARTED_SHA256_34)
        self.assertTrue(all('request_controls' not in row for row in starts + job.model_metrics))

    async def test_legacy_null_and_ordinary_defaults_preserve_wire(self):
        for legacy in (False, True):
            memory = MemoryTransport()
            with patch.object(transport.asyncio, 'open_connection', memory.connect):
                await transport.generate_plan('unit-model', [], model_default_thinking=legacy,
                    response_profile='structured', response_schema={}, response_validator=lambda x: x)
            raw, request = memory.requests[0]
            self.assertIs(request['think'], None if legacy else False)
            self.assertEqual(raw, json.dumps({'model': 'unit-model', 'messages': [], 'format': {},
                'stream': True, 'think': None if legacy else False,
                'options': {'temperature': 0, 'num_ctx': 262144}}, ensure_ascii=False).encode())
        for profile in ('implement', 'review'):
            (_, request), _ = await GenerationOptionsTests().capture(profile=profile)
            self.assertIs(request['think'], False)
            self.assertNotIn('presence_penalty', request['options'])

    async def test_exact_boolean_structured_and_default_generator_guards(self):
        for bad in (False, 0, 1, 'true', 'low', {}, [], float('nan')):
            with self.subTest(value=repr(bad)), patch.object(transport.asyncio, 'open_connection') as connect:
                with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                    await transport.generate_structured('unit-model', [], {}, lambda x: x, thinking=bad)
                connect.assert_not_called()
                with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                    self.make_job(thinking=bad)
        for profile in ('implement', 'review'):
            with patch.object(transport.asyncio, 'open_connection') as connect:
                with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                    await transport.generate_plan('unit-model', [], response_profile=profile,
                                                  structured_thinking=True)
                connect.assert_not_called()
        workspace, request, receipt, custom = job_fixtures.JobTests().fixture()
        with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
            rea_job.ReaJob(workspace, request, 'unit-model', generator=custom, thinking=True)
        self.assertEqual(rea_job.ReaJob(workspace, request, 'unit-model', generator=custom).request_controls, {})

    async def test_all_nine_controls_precede_await_and_only_think_differs(self):
        baseline, baseio = self.make_job()
        await self.execute(baseline, baseio)
        enabled, memory = self.make_job(thinking=True)
        def before_write(request, count):
            starts = [row for row in enabled.history if row['phase'] == 'model_request_started']
            self.assertEqual(len(starts), count)
            self.assertEqual(len(enabled.model_metrics), count - 1)
            self.assertEqual(starts[-1]['request_controls'], {'think': True})
            self.assertEqual(starts[-1]['request_controls_sha256'], digest({'think': True}))
            identity = {key: value for key, value in starts[-1].items()
                        if key not in ('phase', 'call_identity_sha256')}
            self.assertEqual(starts[-1]['call_identity_sha256'], digest(identity))
        memory.onwrite = before_write
        result = await self.execute(enabled, memory)
        self.assertTrue(result['ok'])
        self.assertEqual(len(memory.requests), 9)
        for (oldraw, old), (newraw, new) in zip(baseio.requests, memory.requests):
            expected = copy.deepcopy(old)
            expected['think'] = True
            self.assertEqual(new, expected)
            self.assertEqual(newraw, oldraw.replace(b'"think": false', b'"think": true', 1))
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            metadata = json.loads(archive.read('manifest.json'))['metadata']
        self.assertEqual(metadata['model_metrics'], enabled.model_metrics)
        self.assertTrue(all(row['request_controls'] == {'think': True} for row in enabled.model_metrics))

    async def test_thinking_content_separation_caps_and_invalid_json_unchanged(self):
        thought = 'synthetic 🪐\r\n{"claim":"inert"}'
        memory = MemoryTransport(thinking_text=thought)
        with patch.object(transport.asyncio, 'open_connection', memory.connect):
            value, metrics = await transport.generate_structured('unit-model', [], {}, lambda x: x, thinking=True)
        self.assertEqual(value, {'fixture': True})
        self.assertEqual(metrics['thinkingbytes'], len(thought.encode()))
        self.assertEqual(metrics['thinking_sha256'], hashlib.sha256(thought.encode()).hexdigest())
        for size in (transport.MAX_PLAN_BYTES, transport.MAX_PLAN_BYTES + 1):
            memory = MemoryTransport(thinking_text='x' * size)
            with patch.object(transport.asyncio, 'open_connection', memory.connect):
                if size == transport.MAX_PLAN_BYTES:
                    value, metrics = await transport.generate_structured('unit-model', [], {}, lambda x: x, thinking=True)
                    self.assertEqual(metrics['thinkingbytes'], size)
                    self.assertEqual(value, {'fixture': True})
                else:
                    with self.assertRaisesRegex(ValueError, '^model_output_too_large$'):
                        await transport.generate_structured('unit-model', [], {}, lambda x: x, thinking=True)
            self.assertTrue(all(writer.closed for writer in memory.writers))
        errors = []
        for enabled in (None, True):
            memory = MemoryTransport(thinking_text=thought, invalid_json=True)
            with patch.object(transport.asyncio, 'open_connection', memory.connect):
                with self.assertRaises(ValueError) as caught:
                    await transport.generate_structured('unit-model', [], {}, lambda x: x, thinking=enabled)
            errors.append(str(caught.exception))
        self.assertEqual(errors[0], errors[1])

    async def test_thinking_only_timeout_and_cancel_keep_hash_snapshot_close_socket(self):
        thought = 'synthetic thinking 🪐'
        for mode in ('timeout', 'cancel'):
            memory = MemoryTransport(blocked_at=1, thinking_text=thought)
            with patch.object(transport.asyncio, 'open_connection', memory.connect):
                task = asyncio.create_task(transport.generate_structured('unit-model', [], {}, lambda x: x,
                    thinking=True, timeout=.02 if mode == 'timeout' else 60))
                await asyncio.wait_for(memory.blocked.wait(), 1)
                await asyncio.sleep(0)
                if mode == 'cancel':
                    task.cancel()
                with self.assertRaises(TimeoutError if mode == 'timeout' else asyncio.CancelledError) as caught:
                    await task
                self.assertEqual(caught.exception.metrics['thinkingbytes'], len(thought.encode()))
                self.assertEqual(caught.exception.metrics['thinking_sha256'], hashlib.sha256(thought.encode()).hexdigest())
                self.assertEqual(caught.exception.metrics['outputbytes'], 0)
            self.assertTrue(all(writer.closed for writer in memory.writers))

    async def test_later_thinking_cancel_pending_control_and_first_resume(self):
        memory = MemoryTransport(blocked_at=2, thinking_text='synthetic thinking')
        job, memory = self.make_job(thinking=True, memory=memory)
        with patch.object(rea_job, 'model_identity', return_value={'id': job.model, 'digest': 'a' * 64}), \
                patch.object(transport.asyncio, 'open_connection', memory.connect):
            task = asyncio.create_task(job.run())
            await asyncio.wait_for(memory.blocked.wait(), 1)
            job.cancel.set()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        starts = [row for row in job.history if row['phase'] == 'model_request_started']
        self.assertEqual(len(starts), 2)
        self.assertEqual(len(job.model_metrics), 1)
        self.assertEqual(starts[-1]['request_controls_sha256'], digest({'think': True}))
        self.assertTrue(job.cleanup_ok)
        self.assertTrue(all(writer.closed for writer in memory.writers))
        resumed, resumeio = self.make_job(thinking=True)
        self.assertTrue((await self.execute(resumed, resumeio))['ok'])
        self.assertEqual(len(resumeio.requests), 9)

    async def test_thinking_timeout_retains_started_and_rejected_control_identity(self):
        memory = MemoryTransport(blocked_at=1, thinking_text='synthetic pending thought')
        job, memory = self.make_job(thinking=True, memory=memory)
        job.deadline = rea_job.time.monotonic() + .03
        with patch.object(transport.asyncio, 'open_connection', memory.connect):
            with self.assertRaisesRegex(TimeoutError, '^local_model_timeout$'):
                await job.generate('fixture', {}, {}, lambda x: x)
        self.assertEqual(len(memory.requests), 1)
        self.assertEqual(job.model_metrics, [])
        self.assertEqual([row['phase'] for row in job.history], ['model_request_started', 'model_rejected'])
        start, rejected = job.history
        self.assertEqual(start['request_controls'], {'think': True})
        self.assertEqual(start['call_identity_sha256'], rejected['call_identity_sha256'])
        self.assertEqual(rejected['request_controls_sha256'], digest({'think': True}))
        self.assertGreater(rejected['metrics']['thinkingbytes'], 0)
        self.assertEqual(rejected['metrics']['outputbytes'], 0)
        self.assertTrue(all(writer.closed for writer in memory.writers))

    async def test_elapsed_deadline_never_admits_thinking_request(self):
        job, memory = self.make_job(thinking=True)
        job.deadline = rea_job.time.monotonic() - 1
        with patch.object(transport.asyncio, 'open_connection', memory.connect):
            with self.assertRaises(TimeoutError):
                await job.generate('fixture', {}, {}, lambda x: x)
        self.assertEqual(memory.requests, [])
        self.assertEqual(job.model_call_count, 0)
        self.assertEqual(job.history, [])

    async def test_authenticated_host_light_only_medium_exact_body_cannot_override(self):
        for model, expected in (('host-light', True), ('host-medium', False), ('host-other', False)):
            with self.subTest(model=model), tempfile.TemporaryDirectory(prefix='earendel-thinking-route-') as directory:
                fixture = runtime_fixtures.ReaRuntimeTests().fixture(directory)
                fixture.loop.verification.CHAT_MODELS = ['host-light', 'host-medium', 'host-other']
                fixture.body.update(model=model, thinking=True)
                memory, constructed = MemoryTransport(), []
                real_class = rea_job.ReaJob
                def adapter_only(*args, **kwargs):
                    kwargs['adapter_factory'] = FakeAdapter
                    job = real_class(*args, **kwargs)
                    constructed.append(job)
                    return job
                async def upload(loop, turn, result):
                    return {'id': 'fixture-file', 'type': 'file', 'name': result['name'],
                            'size': len(result['payload']), 'content_type': 'application/zip'}
                async def finish(loop, turn, *args, **kwargs):
                    turn.update(developer_lifecycle_finished=True, stop_ok=True)
                    turn['stopped_event'].set()
                    return True
                with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(fixture.base)}), \
                        patch('developer_sessions.sessions', return_value=fixture.controller), \
                        patch.object(rea_job, 'ReaJob', side_effect=adapter_only), \
                        patch.object(rea_job, 'model_identity', return_value={'id': model, 'digest': 'a' * 64}), \
                        patch.object(transport.asyncio, 'open_connection', memory.connect), \
                        patch.object(runtime, 'upload', side_effect=upload), \
                        patch.object(runtime, 'event', new=AsyncMock()), \
                        patch.object(runtime, 'finish_lifecycle', side_effect=finish):
                    self.assertTrue(await runtime.dispatch(fixture.loop, fixture.output, fixture.body,
                                                           HEADERS, SimpleNamespace(skill=None)))
                    await fixture.loop.ACTIVE['reply']['task']
                    await asyncio.sleep(0)
                self.assertEqual(len(constructed), 1)
                self.assertEqual(constructed[0].request_controls, {})
                # Explicit37 host-policy migration: Light keeps the joint format
                # with both requests non-thinking; other slots stay atomic9.
                self.assertEqual(constructed[0].explanation_mode,
                                 AGGREGATE_MODE if expected else 'named-review-wrapper-v1')
                self.assertEqual(len(memory.requests), 2 if expected else 9)
                self.assertEqual([request['think'] for _, request in memory.requests],
                                 [False, False] if expected else [False] * 9)
                if not expected:
                    actual = constructed[0]
                    default = real_class(actual.workspace, actual.contract, model,
                        import_receipt=actual.import_receipt, adapter_factory=FakeAdapter, presence_penalty=0)
                    defaultio = MemoryTransport()
                    self.assertTrue((await self.execute(default, defaultio))['ok'])
                    self.assertEqual([raw for raw, _ in memory.requests], [raw for raw, _ in defaultio.requests])
                    self.assertEqual([row for row in actual.history if row['phase'] == 'model_request_started'],
                                     [row for row in default.history if row['phase'] == 'model_request_started'])
        for text in ('Ciao', 'Esporta la risposta in TXT', 'Esporta la risposta in PDF'):
            loop = fixture_loop()
            loop.verification = SimpleNamespace(CHAT_MODELS=['host-light', 'host-medium'])
            loop.trace_finish = lambda *args: None
            body = {'id': 'ordinary', 'model': 'host-light', 'user_message': text, 'thinking': True}
            with patch.object(rea_job, 'run_owned', new=AsyncMock()) as analysis:
                self.assertFalse(await runtime.dispatch(loop, Writer(), body, HEADERS, SimpleNamespace(skill=None)))
                analysis.assert_not_called()


AGGREGATE_MODE = 'aggregate-eight-reviews-v1'


class AggregateReviewTests(unittest.IsolatedAsyncioTestCase):
    def make_job(self, *, notify=None, memory=None):
        workspace, request, receipt, _ = job_fixtures.JobTests().fixture()
        job = rea_job.ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
            adapter_factory=FakeAdapter, presence_penalty=0, thinking=True,
            explanation_mode=AGGREGATE_MODE, notify=notify)
        return job, memory or MemoryTransport()

    async def execute(self, job, memory):
        with patch.object(rea_job, 'model_identity', return_value={'id': job.model, 'digest': 'a' * 64}), \
                patch.object(transport.asyncio, 'open_connection', memory.connect):
            return await job.run()

    def raw_response(self, request):
        source = job_fixtures.model_data(request['messages'][-1]['content'])['evidence_view']['sources'][0]
        value = job_fixtures.source_reviews(source['citation_id'], job_fixtures.joined_source(source))
        value.update(claims=[], limitations=[])
        return value

    async def test_closed_mode_type_thinking_and_custom_generator_guards_precede_IO(self):
        workspace, request, receipt, custom = job_fixtures.JobTests().fixture()
        class ModeAlias(str):
            pass
        for mode in (None, False, 1, {}, [], 'aggregate', 'named-review-wrapper-v2', ModeAlias(AGGREGATE_MODE)):
            with self.subTest(mode=repr(mode)), patch.object(rea_job, 'skill_instructions') as read:
                with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                    rea_job.ReaJob(workspace, request, 'unit-model', explanation_mode=mode)
                read.assert_not_called()
        for options in ({'thinking': None}, {'thinking': True, 'generator': custom}):
            with patch.object(rea_job, 'skill_instructions') as read:
                with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                    rea_job.ReaJob(workspace, request, 'unit-model', explanation_mode=AGGREGATE_MODE, **options)
                read.assert_not_called()
        self.assertEqual(rea_job.ReaJob(workspace, request, 'unit-model', thinking=True).explanation_mode,
                         'named-review-wrapper-v1')

    async def test_two_actual_HTTP_calls_exact_branches_controls_beforeawait_and_full_provenance(self):
        notices = []
        async def notify(text):
            notices.append(text)
        job, memory = self.make_job(notify=notify)
        original_controls = job.request_controls
        def before_write(request, index):
            self.assertIs(job.request_controls, original_controls)
            self.assertEqual(job.request_controls, {'think': True})
            starts = [r for r in job.history if r['phase'] == 'model_request_started']
            self.assertEqual(len(starts), index)
            self.assertEqual(len(job.model_metrics), index - 1)
            row = starts[-1]
            self.assertEqual(row['request_controls'], {'think': index == 2})
            self.assertEqual(row['request_controls_sha256'], digest({'think': index == 2}))
            self.assertEqual(row['explanation_mode'], AGGREGATE_MODE)
            self.assertEqual(row['explanation_mode_sha256'], digest(AGGREGATE_MODE))
            self.assertEqual(row['call_identity_sha256'], digest({k:v for k,v in row.items()
                if k not in ('phase', 'call_identity_sha256')}))
            self.assertEqual(job.model_explanation_reviews, {})
        memory.onwrite = before_write
        result = await self.execute(job, memory)
        self.assertTrue(result['ok'])
        self.assertEqual(len(memory.requests), 2)
        self.assertEqual([r['think'] for _, r in memory.requests], [False, True])
        self.assertTrue(all(r['options'] == {'temperature': 0, 'num_ctx': 262144, 'presence_penalty': 0}
                            for _, r in memory.requests))
        aggregate = memory.requests[1][1]
        self.assertEqual(list(aggregate['format']['properties']), [*rea_job.EXPLANATION_REVIEW_ORDER, 'claims', 'limitations'])
        self.assertEqual(aggregate['format']['required'], list(aggregate['format']['properties']))
        context = job_fixtures.model_data(aggregate['messages'][-1]['content'])
        for name in rea_job.EXPLANATION_REVIEW_ORDER:
            self.assertIn(name + ': ' + rea_job.EXPLANATION_REVIEW_CRITERIA[name], aggregate['messages'][0]['content'])
            self.assertIn(name + ': ' + rea_job.EXPLANATION_REVIEW_CRITERIA[name], aggregate['messages'][1]['content'])
        self.assertEqual(len(context['evidence_view']['sources']), 1)
        self.assertEqual(aggregate['messages'][1]['content'].count('### Domanda e seed selezionato\n'), 1)
        self.assertTrue(any('otto relazioni' in text for text in notices))
        self.assertFalse(any('/8' in text for text in notices))
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            metadata = json.loads(archive.read('manifest.json'))['metadata']
        self.assertEqual(metadata['model_explanation_response_shape']['format'], AGGREGATE_MODE)
        self.assertEqual(metadata['model_explanation_aggregate_response'], self.raw_response(aggregate))
        self.assertIs(metadata['model_explanation_aggregate_received'], True)
        self.assertEqual(metadata['model_explanation_responses'], {})
        self.assertEqual(set(metadata['model_explanation_reviews']), set(rea_job.contract_api.REVIEW_FIELDS))
        self.assertEqual(metadata['model_call_contract']['completed'], 2)
        self.assertEqual(len(metadata['model_call_contract']['completed_reviews']), 8)
        self.assertIs(metadata['model_call_contract']['independent_reviews'], False)
        self.assertEqual(len(metadata['model_source_ranges']), 8)
        self.assertEqual(len(job.model_metrics), 2)
        self.assertTrue(job.cleanup_ok)

    async def test_global_invalid_aggregate_is_atomic_and_preserves_parsed_data_and_raw3(self):
        mutators = {
            'missing': lambda value: value.pop('feature_path_review'),
            'extra': lambda value: value.update(extra={}),
            'range': lambda value: value['feature_path_review']['primary_source'].update(end_line=9999),
            'boolean-range': lambda value: value['feature_path_review']['primary_source'].update(start_line=True),
            'claims': lambda value: value['claims'].append({'type': 'unknown'}),
            'oversize': lambda value: value['feature_path_review']['claim'].update(text='🪐' * 4097),
        }
        for label, mutate in mutators.items():
            with self.subTest(case=label):
                captured = []
                def response(request, index):
                    if index == 1:
                        return {'candidate_id': 's1', 'found': True}
                    value = self.raw_response(request)
                    mutate(value)
                    captured.append(copy.deepcopy(value))
                    return value
                job, memory = self.make_job(memory=MemoryTransport(response_factory=response))
                with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                    await self.execute(job, memory)
                self.assertEqual(len(memory.requests), 2)
                self.assertEqual(job.model_explanation_aggregate_response, captured[0])
                self.assertTrue(job.model_explanation_aggregate_received)
                self.assertEqual(job.model_explanation_reviews, {})
                self.assertEqual(job.model_explanation_responses, {})
                self.assertEqual(job.model_source_ranges, {})
                self.assertEqual(len(job.model_metrics), 1)
                self.assertEqual(len(job.private_raw_evidence), 3)
                self.assertTrue(job.cleanup_ok)

    async def test_unicode_quotes_are_preserved_without_repair_or_schema_relaxation(self):
        text = ('  <tag> "quoted" \\ literal\r\n' + '🪐' * 4096)[:4094] + '  '
        def response(request, index):
            if index == 1:
                return {'candidate_id': 's1', 'found': True}
            value = self.raw_response(request)
            for name in rea_job.EXPLANATION_REVIEW_ORDER:
                value[name]['claim']['text'] = text
            return value
        job, memory = self.make_job(memory=MemoryTransport(response_factory=response))
        result = await self.execute(job, memory)
        self.assertTrue(all(row['text'] == text for row in result['claims']['claims']))
        self.assertEqual(len(text), 4096)
        self.assertTrue(all(job.model_explanation_aggregate_response[name]['claim']['text'] == text
                            for name in rea_job.EXPLANATION_REVIEW_ORDER))
        for branch in memory.requests[1][1]['format']['properties'].values():
            if branch.get('type') == 'object':
                self.assertEqual(branch['properties']['claim']['properties']['text']['maxLength'], 4096)
                self.assertEqual(branch['properties']['supporting_sources']['maxItems'], 3)

    async def test_foundfalse_remains_one_non_thinking_call_and_honest_partial_report(self):
        memory = MemoryTransport(response_factory=lambda request, index: {'candidate_id': '', 'found': False})
        job, memory = self.make_job(memory=memory)
        result = await self.execute(job, memory)
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'feature_not_found')
        self.assertEqual(len(memory.requests), 1)
        self.assertIs(memory.requests[0][1]['think'], False)
        self.assertEqual(job.model_explanation_reviews, {})
        self.assertFalse(job.model_explanation_aggregate_received)
        self.assertIsNone(job.model_explanation_aggregate_response)
        self.assertTrue(job.cleanup_ok)

    async def test_aggregate_overflow_is_rejected_before_second_provider_without_truncation(self):
        job, memory = self.make_job()
        original = rea_job.aggregate_explanation_user_content
        with patch.object(rea_job, 'aggregate_explanation_user_content', side_effect=lambda value: original(value) + '🪐' * 7000):
            with self.assertRaisesRegex(ValueError, '^context_too_large$'):
                await self.execute(job, memory)
        self.assertEqual(len(memory.requests), 1)
        self.assertEqual(job.model_call_count, 1)
        self.assertEqual(len(job.private_raw_evidence), 3)
        self.assertIsNone(job.model_explanation_aggregate_response)
        self.assertTrue(job.cleanup_ok)

    async def test_cancel_after_selection_has_no_fake_prefix_and_first_resume_two_calls(self):
        job, memory = self.make_job(memory=MemoryTransport(blocked_at=2, thinking_text='synthetic pending'))
        with patch.object(rea_job, 'model_identity', return_value={'id': job.model, 'digest': 'a' * 64}), \
                patch.object(transport.asyncio, 'open_connection', memory.connect):
            task = asyncio.create_task(job.run())
            await asyncio.wait_for(memory.blocked.wait(), 1)
            job.cancel.set()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(job.model_explanation_reviews, {})
        self.assertEqual(job.model_explanation_responses, {})
        self.assertEqual(len(job.model_metrics), 1)
        self.assertEqual(len(job.private_raw_evidence), 3)
        self.assertTrue(job.cleanup_ok)
        starts = [r for r in job.history if r['phase'] == 'model_request_started']
        self.assertEqual([r['request_controls']['think'] for r in starts], [False, True])
        self.assertIsNone(job.model_explanation_aggregate_response)
        self.assertTrue(all(w.closed for w in memory.writers))
        resumed, again = self.make_job()
        self.assertTrue((await self.execute(resumed, again))['ok'])
        self.assertEqual(len(again.requests), 2)

    async def test_timeout_uses_shared_residual_deadline_and_pending_controls(self):
        async def notify(text):
            if 'otto relazioni' in text:
                job.deadline = rea_job.time.monotonic() + .10
        job, memory = self.make_job(notify=notify, memory=MemoryTransport(blocked_at=2, thinking_text='synthetic pending'))
        self.assertAlmostEqual(job.deadline - job.started, 900, places=6)
        async with asyncio.timeout(1):
            with self.assertRaisesRegex(TimeoutError, '^local_model_timeout$'):
                await self.execute(job, memory)
        rejected = next(r for r in job.history if r['phase'] == 'model_rejected')
        self.assertLess(rejected['metrics']['elapsed_ms'], 1000)
        self.assertGreater(rejected['metrics']['thinkingbytes'], 0)
        self.assertEqual(rejected['metrics']['outputbytes'], 0)
        self.assertEqual(rejected['request_controls'], {'think': True})
        self.assertEqual(rejected['explanation_mode'], AGGREGATE_MODE)
        self.assertEqual(job.model_explanation_reviews, {})
        self.assertEqual(len(job.private_raw_evidence), 3)
        self.assertTrue(job.cleanup_ok)

    async def test_authenticated_mode_policy_and_invalid_global_response_private_audit(self):
        for model, invalid in (('host-light', False), ('host-medium', False), ('host-light', True)):
            with self.subTest(model=model, invalid=invalid), tempfile.TemporaryDirectory(prefix='earendel-aggregate-route-') as directory:
                fixture = runtime_fixtures.ReaRuntimeTests().fixture(directory)
                fixture.loop.verification.CHAT_MODELS = ['host-light', 'host-medium']
                fixture.body.update(model=model, thinking=False,
                                    explanation_mode='untrusted-body-cannot-select-mode')
                constructed = []
                real_class = rea_job.ReaJob
                def adapter_only(*args, **kwargs):
                    kwargs['adapter_factory'] = FakeAdapter
                    job = real_class(*args, **kwargs)
                    constructed.append(job)
                    return job
                captured = []
                def response(request, index):
                    if index == 1:
                        return {'candidate_id': 's1', 'found': True}
                    if model == 'host-medium':
                        return {atomic_review_name(request['messages']): atomic_response(request['messages'])}
                    value = self.raw_response(request)
                    if invalid:
                        value.pop('feature_path_review')
                    captured.append(copy.deepcopy(value))
                    return value
                memory = MemoryTransport(response_factory=response)
                async def upload(loop, turn, result):
                    return {'id': 'fixture-file', 'type': 'file', 'name': result['name'],
                            'size': len(result['payload']), 'content_type': 'application/zip'}
                async def finish(loop, turn, *args, **kwargs):
                    turn.update(developer_lifecycle_finished=True, stop_ok=True)
                    turn['stopped_event'].set()
                    return True
                with patch.dict(runtime.os.environ, {'EARENDEL_PROJECTS_DIR': str(fixture.base)}), \
                        patch('developer_sessions.sessions', return_value=fixture.controller), \
                        patch.object(rea_job, 'ReaJob', side_effect=adapter_only), \
                        patch.object(rea_job, 'model_identity', return_value={'id': model, 'digest': 'a' * 64}), \
                        patch.object(transport.asyncio, 'open_connection', memory.connect), \
                        patch.object(runtime, 'upload', side_effect=upload) as uploaded, \
                        patch.object(runtime, 'event', new=AsyncMock()), \
                        patch.object(runtime, 'finish_lifecycle', side_effect=finish):
                    self.assertTrue(await runtime.dispatch(fixture.loop, fixture.output, fixture.body,
                                                           HEADERS, SimpleNamespace(skill=None)))
                    await fixture.loop.ACTIVE['reply']['task']
                    await asyncio.sleep(0)
                actual = constructed[0]
                self.assertEqual(actual.explanation_mode,
                                 AGGREGATE_MODE if model == 'host-light' else 'named-review-wrapper-v1')
                self.assertEqual(len(memory.requests), 2 if model == 'host-light' else 9)
                self.assertEqual([r['think'] for _, r in memory.requests],
                                 [False, False] if model == 'host-light' else [False] * 9)
                self.assertTrue(actual.cleanup_ok)
                if invalid:
                    uploaded.assert_not_awaited()
                    paths = list(fixture.base.rglob('*-evidence.json'))
                    self.assertEqual(len(paths), 1)
                    saved = json.loads(paths[0].read_bytes())
                    self.assertEqual(saved['model_explanation_aggregate_response'], captured[0])
                    self.assertTrue(saved['model_explanation_aggregate_received'])
                    self.assertEqual(saved['model_explanation_response_shape']['format'], AGGREGATE_MODE)
                    self.assertEqual(saved['model_explanation_reviews'], {})
                    self.assertEqual(saved['model_explanation_responses'], {})
                    self.assertEqual(saved['model_source_ranges'], {})
                    self.assertEqual(len(saved['raw_evidence']), 3)
                    self.assertEqual(saved['model_semantic_operations'], actual.model_semantic_operations)
                    self.assertEqual(saved['model_call_contract']['completed_reviews'], [])
                    self.assertEqual(saved['model_call_contract']['completed'], 1)
                if model == 'host-medium':
                    baseline = real_class(actual.workspace, actual.contract, model,
                        import_receipt=actual.import_receipt, adapter_factory=FakeAdapter, presence_penalty=0)
                    baseio = MemoryTransport()
                    self.assertTrue((await self.execute(baseline, baseio))['ok'])
                    self.assertEqual([b for b, _ in memory.requests], [b for b, _ in baseio.requests])
                    self.assertEqual([r for r in actual.history if r['phase'] == 'model_request_started'],
                                     [r for r in baseline.history if r['phase'] == 'model_request_started'])


class AggregateNonThinkingTests(unittest.IsolatedAsyncioTestCase):
    execute = AggregateReviewTests.execute
    raw_response = AggregateReviewTests.raw_response

    def make_job(self, *, thinking=False, memory=None, notify=None):
        workspace, request, receipt, _ = job_fixtures.JobTests().fixture()
        job = rea_job.ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
            adapter_factory=FakeAdapter, presence_penalty=0, thinking=thinking,
            explanation_mode=AGGREGATE_MODE, notify=notify)
        return job, memory or MemoryTransport()

    async def test_explicit_false_closed_guards_before_IO_true_and_named_compatibility(self):
        workspace, request, receipt, custom = job_fixtures.JobTests().fixture()
        with patch.object(rea_job, 'skill_instructions') as read:
            for value in (None, 0, 1, 'False', {}, []):
                with self.subTest(value=repr(value)), self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                    rea_job.ReaJob(workspace, request, 'unit-model', thinking=value,
                                   explanation_mode=AGGREGATE_MODE)
            for options in ({'thinking': False}, {'thinking': False, 'generator': custom,
                                                'explanation_mode': AGGREGATE_MODE}):
                with self.assertRaisesRegex(ValueError, '^invalid_generation_settings$'):
                    rea_job.ReaJob(workspace, request, 'unit-model', **options)
            read.assert_not_called()
        for value in (False, True):
            job, _ = self.make_job(thinking=value)
            self.assertIs(job.thinking, value)
            self.assertEqual(job.explanation_mode, AGGREGATE_MODE)
        named = rea_job.ReaJob(workspace, request, 'unit-model', thinking=True)
        self.assertEqual(named.explanation_mode, 'named-review-wrapper-v1')
        self.assertEqual(named.request_controls, {'think': True})

    async def test_two_HTTP_requests_only_control_delta_from_true_and_full_metadata(self):
        jobs, memories, results = [], [], []
        for enabled in (True, False):
            job, memory = self.make_job(thinking=enabled)
            original_controls = job.request_controls
            def before_write(request, index):
                self.assertIs(job.request_controls, original_controls)
                self.assertEqual(job.request_controls, {'think': True} if enabled else {})
                row = [r for r in job.history if r['phase'] == 'model_request_started'][-1]
                controls = {'think': enabled if index == 2 else False}
                self.assertEqual(row['request_controls'], controls)
                self.assertEqual(row['request_controls_sha256'], digest(controls))
                self.assertEqual(row['explanation_mode'], AGGREGATE_MODE)
                self.assertEqual(row['explanation_mode_sha256'], digest(AGGREGATE_MODE))
                self.assertEqual(row['call_identity_sha256'], digest({k:v for k,v in row.items()
                    if k not in ('phase', 'call_identity_sha256')}))
                self.assertEqual(len(job.model_metrics), index - 1)
                self.assertEqual(job.model_explanation_reviews, {})
            memory.onwrite = before_write
            result = await self.execute(job, memory)
            self.assertTrue(result['ok'])
            self.assertEqual([r['think'] for _, r in memory.requests], [False, enabled])
            self.assertEqual(len(job.model_metrics), 2)
            self.assertEqual(job.model_explanation_responses, {})
            self.assertEqual(len(job.model_explanation_reviews), 8)
            self.assertEqual(len(job.private_raw_evidence), 3)
            self.assertTrue(job.cleanup_ok)
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as z:
                metadata = json.loads(z.read('manifest.json'))['metadata']
            self.assertIs(metadata['model_call_contract']['explanation_thinking'], enabled)
            self.assertIs(metadata['model_call_contract']['selection_thinking'], False)
            self.assertIs(metadata['model_call_contract']['independent_reviews'], False)
            self.assertEqual(metadata['model_explanation_aggregate_response'], self.raw_response(memory.requests[1][1]))
            jobs.append(job); memories.append(memory); results.append(result)
        self.assertEqual(memories[0].requests[0][0], memories[1].requests[0][0])
        true_request = copy.deepcopy(memories[0].requests[1][1])
        true_request['think'] = False
        self.assertEqual(true_request, memories[1].requests[1][1])
        starts = [[r for r in job.history if r['phase'] == 'model_request_started'] for job in jobs]
        self.assertEqual(starts[0][0], starts[1][0])
        omit = {'request_controls', 'request_controls_sha256', 'call_identity_sha256'}
        self.assertEqual({k:v for k,v in starts[0][1].items() if k not in omit},
                         {k:v for k,v in starts[1][1].items() if k not in omit})
        self.assertEqual(results[0]['claims'], results[1]['claims'])

    async def test_false_invalid_complete_response_preserved_atomically_without_report(self):
        for case in ('missing', 'extra', 'range'):
            captured = []
            def response(request, index):
                if index == 1:
                    return {'candidate_id': 's1', 'found': True}
                value = self.raw_response(request)
                if case == 'missing': value.pop('feature_path_review')
                elif case == 'extra': value['unexpected'] = {}
                else: value['feature_path_review']['primary_source']['end_line'] = 99999
                captured.append(copy.deepcopy(value))
                return value
            job, memory = self.make_job(memory=MemoryTransport(response_factory=response))
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                await self.execute(job, memory)
            self.assertEqual([r['think'] for _, r in memory.requests], [False, False])
            self.assertEqual(job.model_explanation_aggregate_response, captured[0])
            self.assertTrue(job.model_explanation_aggregate_received)
            self.assertEqual(job.model_explanation_reviews, {})
            self.assertEqual(job.model_source_ranges, {})
            self.assertEqual(len(job.model_metrics), 1)
            self.assertEqual(len(job.private_raw_evidence), 3)
            self.assertTrue(job.cleanup_ok)

    async def test_false_cancel_after_selection_pending_identity_then_first_resume(self):
        job, memory = self.make_job(memory=MemoryTransport(blocked_at=2))
        with patch.object(rea_job, 'model_identity', return_value={'id': job.model, 'digest': 'a' * 64}), \
                patch.object(transport.asyncio, 'open_connection', memory.connect):
            task = asyncio.create_task(job.run())
            await asyncio.wait_for(memory.blocked.wait(), 1)
            row = [r for r in job.history if r['phase'] == 'model_request_started'][-1]
            self.assertEqual(row['request_controls'], {'think': False})
            self.assertEqual(row['request_controls_sha256'], digest({'think': False}))
            job.cancel.set(); task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(len(job.model_metrics), 1)
        self.assertEqual(job.model_explanation_reviews, {})
        self.assertIsNone(job.model_explanation_aggregate_response)
        self.assertEqual(len(job.private_raw_evidence), 3)
        self.assertTrue(job.cleanup_ok)
        self.assertTrue(all(w.closed for w in memory.writers))
        first, again = self.make_job()
        self.assertTrue((await self.execute(first, again))['ok'])
        self.assertEqual([r['think'] for _, r in again.requests], [False, False])

    async def test_false_shared_residual_timeout_and_foundfalse_and_overflow(self):
        async def notify(text):
            if 'otto relazioni' in text: job.deadline = rea_job.time.monotonic() + .05
        job, memory = self.make_job(notify=notify, memory=MemoryTransport(blocked_at=2))
        self.assertAlmostEqual(job.deadline - job.started, 900, places=6)
        async with asyncio.timeout(1):
            with self.assertRaisesRegex(TimeoutError, '^local_model_timeout$'):
                await self.execute(job, memory)
        rejected = next(r for r in job.history if r['phase'] == 'model_rejected')
        self.assertEqual(rejected['request_controls'], {'think': False})
        self.assertLess(rejected['metrics']['elapsed_ms'], 1000)
        self.assertEqual(rejected['metrics']['thinkingbytes'], 0)
        self.assertEqual(job.model_explanation_reviews, {})
        self.assertEqual(len(job.private_raw_evidence), 3)
        self.assertTrue(job.cleanup_ok)
        job, memory = self.make_job(memory=MemoryTransport(response_factory=lambda request, index:
            {'candidate_id': '', 'found': False}))
        result = await self.execute(job, memory)
        self.assertEqual(result['reason'], 'feature_not_found')
        self.assertEqual(len(memory.requests), 1)
        self.assertIs(memory.requests[0][1]['think'], False)
        self.assertIsNone(job.model_explanation_aggregate_response)
        self.assertTrue(job.cleanup_ok)
        job, memory = self.make_job()
        original = rea_job.aggregate_explanation_user_content
        with patch.object(rea_job, 'aggregate_explanation_user_content', side_effect=lambda value: original(value) + '🪐' * 7000):
            with self.assertRaisesRegex(ValueError, '^context_too_large$'):
                await self.execute(job, memory)
        self.assertEqual(len(memory.requests), 1)
        self.assertEqual(job.model_call_count, 1)
        self.assertTrue(job.cleanup_ok)
