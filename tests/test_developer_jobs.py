"""Actual compiler feedback and owned transport cancellation; no model inference."""
import asyncio
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_jobs import DeveloperJob, generate_plan, validate_plan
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
        async def generator(*args, **kwargs):
            await asyncio.Event().wait()
        with tempfile.TemporaryDirectory() as directory:
            job = DeveloperJob(Workspace(Path(directory) / 'project'), contract(), 'fixture', generator=generator)
            job.deadline = __import__('time').monotonic() + 0.05
            result = await job.run()
            self.assertEqual(result['reason'], 'developer_deadline')
            self.assertFalse(result['ok'])
            self.assertNotIn('payload', result)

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


if __name__ == '__main__':
    unittest.main()
