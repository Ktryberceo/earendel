"""Actual compiler feedback and owned transport cancellation; no model inference."""
import asyncio
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_jobs import DeveloperJob, generate_plan, validate_plan, apply_plan_changes, PLAN_SCHEMA, INSTRUCTION
from developer_intent import developer_request
from developer_workspace import Workspace


def contract():
    return developer_request({'user_message': 'Costruiscimi un progetto Rust compilabile e giocabile su macOS.'})


class JobTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_failed_build_requires_correction_then_verified_executable(self):
        plans = [
            {'files': [{'path': 'main.rs', 'content': 'fn main() { invalid_symbol(); }'}],
             'checks': [], 'finish': True, 'summary': 'Already finished!'},
            {'files': [{'path': 'main.rs', 'content': 'fn main() { println!("fixture"); }\n#[test] fn arithmetic() { assert_eq!(2+2,4); }'}],
             'checks': [], 'finish': True, 'summary': 'finished'},
        ]
        contexts = []
        async def generator(model, messages, timeout):
            contexts.append(json.loads(messages[1]['content']))
            return plans.pop(0), {'fixture': True}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            admission = await workspace.admission()
            self.assertTrue(admission['ok'], admission)
            job = DeveloperJob(workspace, contract(), 'fixture-model', generator=generator)
            result = await job.run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 2)
            self.assertTrue(any(not item['ok'] for item in contexts[1]['last_feedback']))
            self.assertIn('invalid_symbol', contexts[1]['source']['main.rs'])
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                names = archive.namelist()
                self.assertIn('main.rs', names)
                binary = 'build/Progetto.app/Contents/MacOS/Progetto'
                self.assertIn(binary, names)
                self.assertEqual((archive.getinfo(binary).external_attr >> 16) & 0o777, 0o755)
                self.assertIn(archive.read(binary)[:4], (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf'))
            self.assertFalse(result['launch_observed'])
            self.assertFalse(result['desktop_saved'])

    async def test_stop_closes_only_owned_generation_socket(self):
        connected, closed = asyncio.Event(), asyncio.Event()
        received = []
        async def handler(reader, writer):
            head = await reader.readuntil(b'\r\n\r\n')
            length = int(next(line.split(b':', 1)[1] for line in head.split(b'\r\n') if line.lower().startswith(b'content-length:')))
            received.append(json.loads(await reader.readexactly(length)))
            connected.set()
            await reader.read()
            closed.set()
            writer.close()
            await writer.wait_closed()
        server = await asyncio.start_server(handler, '127.0.0.1', 0)
        try:
            task = asyncio.create_task(generate_plan('selected-fixture', [], port=server.sockets[0].getsockname()[1]))
            await asyncio.wait_for(connected.wait(), 3)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(closed.wait(), 3)
            self.assertEqual(received[0]['model'], 'selected-fixture')
            self.assertTrue(received[0]['stream'])
        finally:
            server.close()
            await server.wait_closed()

    async def test_zero_tests_never_produces_successful_artifact(self):
        async def generator(*args, **kwargs):
            return {'files': [{'path': 'main.rs', 'content': 'fn main() {}'}], 'checks': [],
                    'finish': True, 'summary': 'Tests passed'}, {}
        with tempfile.TemporaryDirectory() as directory:
            result = await DeveloperJob(Workspace(Path(directory) / 'project'), contract(),
                                        'fixture', generator=generator).run()
            self.assertFalse(result['ok'])
            self.assertNotIn('payload', result)
            self.assertTrue(any(item.get('reason') == 'no_tests_executed' for item in result['history']))

    def test_model_cannot_grant_shell_or_add_arbitrary_flags(self):
        with self.assertRaises(ValueError):
            validate_plan({'files': [], 'checks': [{'profile': 'shell', 'path': 'touch /tmp/bad'}],
                           'finish': True, 'summary': 'done'})
        with self.assertRaises(ValueError):
            validate_plan({'files': [], 'checks': [], 'finish': True, 'summary': 'done', 'permission': 'all'})

    async def test_support_is_identified_complete_api_immutable_and_has_no_application_tests(self):
        contexts = []
        async def generator(model, messages, timeout):
            contexts.append(json.loads(messages[1]['content']))
            if len(contexts) == 1:
                files = [{'path': 'earendel_macos.rs', 'content': 'replacement'}]
            else:
                files = [{'path': 'main.rs', 'content': 'mod earendel_macos; fn main() {}'}]
            return {'files': files, 'checks': [], 'finish': True, 'summary': 'done'}, {}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            job = DeveloperJob(workspace, contract(), 'fixture', generator=generator)
            result = await job.run()
            self.assertFalse(result['ok'])
            self.assertNotIn('earendel_macos.rs', contexts[0]['source'])
            self.assertIn('fn render', contexts[0]['host_support']['api'])
            self.assertEqual(contexts[1]['last_feedback'][0]['reason'], 'host_support_immutable')
            self.assertNotIn('#[cfg(test)]', workspace.read_file('earendel_macos.rs'))
            self.assertTrue(any(item.get('reason') == 'no_tests_executed' for item in result['history']))
            workspace.write_file('earendel_macos.rs', 'tampered')
            with self.assertRaisesRegex(ValueError, 'host_support_changed'):
                job.context()

    async def test_final_phase_deadline_or_stop_never_returns_successful_payload(self):
        async def generator(*args, **kwargs):
            return {'files': [{'path': 'main.rs', 'content': 'fn main() {}\n#[test] fn fixture(){assert!(true);}'}],
                    'checks': [], 'finish': True, 'summary': 'done'}, {}
        for stopped in (False, True):
            with self.subTest(stopped=stopped), tempfile.TemporaryDirectory() as directory:
                job = None
                async def notice(value):
                    if value == 'Progetto: verifico gli artefatti.':
                        if stopped:
                            job.cancel.set()
                        else:
                            job.deadline = 0
                job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator, notify=notice)
                if stopped:
                    with self.assertRaises(asyncio.CancelledError):
                        await job.run()
                else:
                    result = await job.run()
                    self.assertFalse(result['ok'])
                    self.assertEqual(result['reason'], 'developer_deadline')
                    self.assertNotIn('payload', result)

    def test_compiler_feedback_retains_middle_errors_and_deduplicates_identical_output(self):
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture')
            output = 'begin\n' + ('diagnostic\n' * 200) + 'trait-signature-error\n' + ('diagnostic\n' * 200) + 'end'
            job.feedback = [{'profile': 'rust_build', 'stderr': output}, {'profile': 'rust_test', 'stderr': output}]
            data = json.loads(job.context()[1]['content'])['last_feedback']
            self.assertEqual(data[0]['stderr'], output)
            self.assertEqual(data[1]['stderr_same_as_sha256'], data[0]['stderr_sha256'])
            self.assertNotIn('stderr_omitted_bytes', data[0])

    def test_real_compiler_failure_drives_repair_context_without_losing_sources_or_brief(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = 'fn main() { unresolved_function(); }\n'
            workspace.write_file('main.rs', source)
            job = DeveloperJob(workspace, contract(), 'fixture')
            first = json.loads(job.context()[1]['content'])
            self.assertEqual(first['task_phase'], 'implement')
            result = asyncio.run(workspace.run('rust_build', 'main.rs'))
            self.assertFalse(result['ok'])
            job.feedback = [{'profile': 'rust_build', **result}]
            context = json.loads(job.context()[1]['content'])
            self.assertEqual(context['task_phase'], 'repair')
            self.assertIn('FAILED', context['current_task'])
            self.assertEqual(context['source']['main.rs'], source)
            self.assertEqual(context['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
            self.assertEqual(context['request'], job.contract['request'])
            self.assertIn('unresolved_function', context['last_feedback'][0]['stderr'])
            keys = list(context)
            self.assertLess(keys.index('last_feedback'), keys.index('source'))
            self.assertLess(keys.index('host_support'), keys.index('source'))
            job.feedback = [{'profile': 'rust_build', 'ok': True}]
            self.assertEqual(json.loads(job.context()[1]['content'])['task_phase'], 'verify')

    async def test_transport_timeout_preserves_progress_and_has_no_artifact(self):
        async def generator(*args, **kwargs):
            error = TimeoutError('local_model_timeout')
            error.metrics = {'firstcontent_ms': 12, 'outputbytes': 400, 'thinkingbytes': 0}
            raise error
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator)
            result = await job.run()
            self.assertFalse(result['ok'])
            self.assertEqual(result['reason'], 'local_model_timeout')
            self.assertEqual(result['metrics']['outputbytes'], 400)
            self.assertEqual(result['history'][-1]['metrics'], result['metrics'])
            self.assertNotIn('payload', result)

    async def test_total_deadline_stops_generator_without_its_own_timer(self):
        dispatched = []
        async def generator(*args, **kwargs):
            dispatched.append(True)
            await asyncio.Event().wait()
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator)
            job.deadline = __import__('time').monotonic() + 1.1
            result = await job.run()
            self.assertEqual(result['reason'], 'developer_deadline')
            self.assertFalse(result['ok'])
            self.assertNotIn('payload', result)
            self.assertEqual(dispatched, [True])

    def test_authenticated_support_receipt_reopens_without_overwrite_or_context_overflow(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            original = DeveloperJob(workspace, contract(), 'fixture')
            original.prepare_support()
            workspace.write_file('main.rs', 'mod earendel_macos; fn main() {}')
            receipt = {key: original.support[key] for key in ('path', 'source_sha256', 'workspace_sha256')}
            reopened = DeveloperJob(Workspace(workspace.root), contract(), 'fixture', prepared_support=receipt)
            context = json.loads(reopened.context()[1]['content'])
            self.assertNotIn('earendel_macos.rs', context['source'])
            self.assertEqual(context['source']['main.rs'], 'mod earendel_macos; fn main() {}')
            self.assertEqual(context['host_support']['workspace_sha256'], receipt['workspace_sha256'])
            workspace.write_file('earendel_macos.rs', 'tampered')
            with self.assertRaisesRegex(ValueError, 'host_support_changed'):
                DeveloperJob(workspace, contract(), 'fixture', prepared_support=receipt)
            self.assertEqual(workspace.read_file('earendel_macos.rs'), 'tampered')
            with self.assertRaisesRegex(ValueError, 'host_support_receipt_invalid'):
                DeveloperJob(workspace, contract(), 'fixture', prepared_support={**receipt, 'workspace_sha256': '0'*64})
            with self.assertRaisesRegex(ValueError, 'host_support_version_unavailable'):
                DeveloperJob(workspace, contract(), 'fixture', prepared_support={**receipt, 'source_sha256': '0'*64})


class IncrementalPlans(unittest.IsolatedAsyncioTestCase):
    def plan(self, edits=None, files=None):
        return {'files': files or [], 'edits': edits or [], 'checks': [], 'finish': True, 'summary': 'fixture'}

    def edit(self, path, source, old, new):
        return {'path': path, 'before_sha256': hashlib.sha256(source.encode()).hexdigest(), 'old': old, 'new': new}

    def test_legacy_schema_and_optional_exact_edits_retain_provider_contract(self):
        legacy = {'files': [], 'checks': [], 'finish': True, 'summary': 'legacy'}
        self.assertIs(validate_plan(legacy), legacy)
        self.assertNotIn('edits', PLAN_SCHEMA['required'])
        self.assertEqual(PLAN_SCHEMA['properties']['edits']['items']['required'], ['path', 'before_sha256', 'old', 'new'])
        self.assertIn('source_sha256', INSTRUCTION)
        self.assertIn('Never invoke drawing or render from CLI unit tests', INSTRUCTION)
        edit = self.edit('main.rs', 'old', 'old', 'new')
        for edits in ([{**edit, 'old': ''}], [{**edit, 'before_sha256': 'wrong'}], [edit, edit],
                      [{**edit, 'new': 'x'*(128*1024+1)}], [{**edit, 'regex': True}], None):
            with self.subTest(edits=type(edits).__name__):
                with self.assertRaisesRegex(ValueError, 'invalid_plan'):
                    validate_plan({**self.plan(), 'edits': edits})
        with self.assertRaisesRegex(ValueError, 'invalid_plan'):
            validate_plan(self.plan([edit], [{'path': 'MAIN.rs', 'content': 'duplicate case alias'}]))

    def test_literal_replacement_and_stale_hash_reject_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = 'literal .* [x] $1 and original'
            workspace.write_file('main.rs', source)
            edit = self.edit('main.rs', source, '.* [x] $1', 'literal result')
            apply_plan_changes(workspace, self.plan([edit]))
            self.assertEqual(workspace.read_file('main.rs'), 'literal literal result and original')
            with self.assertRaisesRegex(ValueError, 'edit_version_mismatch'):
                apply_plan_changes(workspace, self.plan([edit]))
            self.assertEqual(workspace.read_file('main.rs'), 'literal literal result and original')

    def test_ambiguous_overlapping_matches_and_missing_old_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'aaa')
            for old, reason in (('aa', 'edit_source_ambiguous'), ('absent', 'edit_source_missing')):
                with self.subTest(old=old), self.assertRaisesRegex(ValueError, reason):
                    apply_plan_changes(workspace, self.plan([self.edit('main.rs', 'aaa', old, 'new')]))
                self.assertEqual(workspace.read_file('main.rs'), 'aaa')

    def test_invalid_second_edit_changes_no_files_including_new_full_file(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('first.rs', 'first')
            workspace.write_file('second.rs', 'second')
            plan = self.plan([self.edit('first.rs', 'first', 'first', 'changed'),
                              self.edit('second.rs', 'stale', 'second', 'changed')],
                             [{'path': 'new.rs', 'content': 'new file'}])
            with self.assertRaisesRegex(ValueError, 'edit_version_mismatch'):
                apply_plan_changes(workspace, plan)
            self.assertEqual(workspace.read_file('first.rs'), 'first')
            self.assertEqual(workspace.read_file('second.rs'), 'second')
            self.assertNotIn('new.rs', [row['path'] for row in workspace.list_files()])

    def test_unsafe_missing_and_sdk_paths_never_admit_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            job = DeveloperJob(workspace, contract(), 'fixture')
            job.prepare_support()
            sdk = workspace.read_file('earendel_macos.rs')
            for path in ('../outside.rs', '/tmp/outside.rs', '.env', 'build/app', 'missing.rs',
                         'earendel_macos.rs', 'EARendel_macos.RS'):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    apply_plan_changes(workspace, self.plan([self.edit(path, sdk, sdk[:30], 'replacement')],
                        [{'path': 'new.rs', 'content': 'must not be written'}]), job.support)
                self.assertEqual(workspace.read_file('earendel_macos.rs'), sdk)
                self.assertNotIn('new.rs', [row['path'] for row in workspace.list_files()])

    def test_existing_case_alias_cannot_overwrite_and_rollback_another_source_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'original')
            with self.assertRaisesRegex(ValueError, 'project_path_alias'):
                apply_plan_changes(workspace, self.plan(files=[{'path': 'MAIN.rs', 'content': 'replacement'}]))
            self.assertEqual(workspace.read_file('main.rs'), 'original')
            self.assertEqual([row['path'] for row in workspace.list_files()], ['main.rs'])

    def test_unicode_equivalent_file_and_parent_paths_are_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('café.rs', 'original')
            workspace.write_file('résumé/first.rs', 'first')
            stored = {row['path']: workspace.read_file(row['path']) for row in workspace.list_files()}
            for path in ('cafe\u0301.rs', 're\u0301sume\u0301/second.rs'):
                with self.subTest(path=path), patch.object(workspace, 'write_file') as write:
                    with self.assertRaisesRegex(ValueError, 'project_path_alias'):
                        apply_plan_changes(workspace, self.plan(files=[{'path': path, 'content': 'replacement'}]))
                    write.assert_not_called()
                self.assertEqual({row['path']: workspace.read_file(row['path']) for row in workspace.list_files()}, stored)
            with self.assertRaisesRegex(ValueError, 'invalid_plan'):
                validate_plan(self.plan(files=[{'path': 'café.rs', 'content': 'a'}, {'path': 'cafe\u0301.rs', 'content': 'b'}]))

    def test_planned_and_existing_file_directory_collisions_fail_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('existing.rs', 'original')
            workspace.write_file('folder/child.rs', 'child')
            for paths in (('a.rs', 'a.rs/child.rs'), ('existing.rs/child.rs',), ('folder',)):
                with self.subTest(paths=paths), patch.object(workspace, 'write_file') as write:
                    with self.assertRaisesRegex(ValueError, 'project_path_conflict'):
                        apply_plan_changes(workspace, self.plan(files=[{'path': path, 'content': 'replacement'} for path in paths]))
                    write.assert_not_called()
                self.assertEqual(workspace.read_file('existing.rs'), 'original')
                self.assertEqual(workspace.read_file('folder/child.rs'), 'child')

    def test_growing_edit_over_file_limit_changes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            source = 'a' + 'z'*(128*1024-1)
            workspace.write_file('main.rs', source)
            with self.assertRaisesRegex(ValueError, 'file_too_large'):
                apply_plan_changes(workspace, self.plan([self.edit('main.rs', source, 'a', 'aa')]))
            self.assertEqual(workspace.read_file('main.rs'), source)

    def test_write_failure_rolls_back_completed_existing_and_new_files(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('first.rs', 'first')
            workspace.write_file('last.rs', 'last')
            original_write = workspace.write_file
            def failure(path, text):
                if path == 'last.rs':
                    raise OSError('fixture_storage_failure')
                return original_write(path, text)
            plan = self.plan([self.edit('last.rs', 'last', 'last', 'changed')],
                [{'path': 'first.rs', 'content': 'changed'}, {'path': 'new.rs', 'content': 'new'}])
            with patch.object(workspace, 'write_file', side_effect=failure):
                with self.assertRaisesRegex(OSError, 'fixture_storage_failure'):
                    apply_plan_changes(workspace, plan)
            self.assertEqual(workspace.read_file('first.rs'), 'first')
            self.assertEqual(workspace.read_file('last.rs'), 'last')
            self.assertNotIn('new.rs', [row['path'] for row in workspace.list_files()])

    async def test_rejected_edit_has_no_build_and_retains_real_failure_feedback(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('main.rs', 'fn main() {}')
            async def generator(*args, **kwargs):
                return self.plan([self.edit('main.rs', 'stale source', 'fn main()', 'fn fixed()')]), {}
            job = DeveloperJob(workspace, contract(), 'fixture', generator=generator)
            with patch('developer_jobs.MAX_ROUNDS', 2), patch.object(workspace, 'run', AsyncMock()) as run:
                result = await job.run()
            run.assert_not_awaited()
            self.assertFalse(result['ok'])
            self.assertNotIn('payload', result)
            self.assertEqual(workspace.read_file('main.rs'), 'fn main() {}')
            self.assertTrue(any(row.get('reason') == 'edit_version_mismatch' for row in result['history']))

    async def test_actual_compiler_failure_is_repaired_by_small_edit_and_reverified_every_round(self):
        contexts = []
        source = ('fn value()->i32 { undefined_symbol() }\n'
                  'fn main(){println!("{}",value());}\n'
                  '#[test] fn actual_logic(){assert_eq!(value(),3);}')
        async def generator(model, messages, timeout):
            data = json.loads(messages[1]['content'])
            contexts.append(data)
            if len(contexts) == 1:
                return {'files': [{'path': 'main.rs', 'content': source}], 'checks': [], 'finish': False, 'summary': 'needs verification'}, {}
            edit = {'path': 'main.rs', 'before_sha256': data['source_sha256']['main.rs'], 'old': 'undefined_symbol()', 'new': '3'}
            return self.plan([edit]), {}
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            result = await DeveloperJob(workspace, contract(), 'fixture', generator=generator).run()
            self.assertTrue(result['ok'], result)
            self.assertEqual(len(contexts), 2)
            self.assertEqual(contexts[1]['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
            self.assertEqual(workspace.read_file('main.rs'), source.replace('undefined_symbol()', '3'))
            for step, ok in ((1, False), (2, True)):
                checks = [row for row in result['history'] if row.get('step') == step and row['phase'] == 'check']
                self.assertEqual({row['profile'] for row in checks}, {'rust_build', 'rust_test'})
                self.assertTrue(all(row['ok'] == ok for row in checks))
            with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                self.assertIn('build/Progetto.app/Contents/MacOS/Progetto', archive.namelist())

    async def test_clamped_generation_timeout_reserves_cleanup_and_preserves_partial_metrics(self):
        observed = []
        async def generator(*args, **kwargs):
            observed.append(kwargs['timeout'])
            error = TimeoutError('local_model_timeout')
            error.metrics = {'outputbytes': 123, 'firstcontent_ms': 10}
            raise error
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator)
            job.deadline = __import__('time').monotonic() + 5
            result = await job.run()
        self.assertGreater(observed[0], 3)
        self.assertLessEqual(observed[0], 4)
        self.assertEqual(result['reason'], 'developer_deadline')
        self.assertEqual(result['metrics']['outputbytes'], 123)
        self.assertNotIn('payload', result)

    async def test_real_partial_stream_clamped_by_job_retains_metrics_without_deadline_race(self):
        from test_developer_transport import server_for, record, MODEL
        payload = b'HTTP/1.1 200 OK\r\n\r\n' + record('{"files":')
        async with server_for(payload, stall=True) as (port, _, closed, _):
            async def generator(model, messages, timeout):
                return await generate_plan(model, messages, timeout=timeout, port=port)
            with tempfile.TemporaryDirectory() as directory:
                job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), MODEL, generator=generator)
                job.deadline = __import__('time').monotonic() + 1.2
                result = await job.run()
            await asyncio.wait_for(closed.wait(), 2)
        self.assertEqual(result['reason'], 'developer_deadline')
        self.assertEqual(result['metrics']['outputbytes'], len('{"files":'))
        self.assertIsNotNone(result['metrics']['firstcontent_ms'])
        self.assertNotIn('payload', result)

    async def test_less_than_cleanup_reserve_never_dispatches_another_generation(self):
        generator = AsyncMock()
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator)
            job.deadline = __import__('time').monotonic() + 0.5
            result = await job.run()
        generator.assert_not_awaited()
        self.assertEqual(result['reason'], 'developer_deadline')
        self.assertNotIn('payload', result)


if __name__ == '__main__':
    unittest.main()
