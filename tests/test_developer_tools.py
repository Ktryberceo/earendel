"""Opt-in tool-loop actor: scripted model turns, in-memory files, explicit check fixtures."""
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_tools as tools
from developer_tools import ToolLoopJob, chat_turn, TOOL_PROFILES, TOOL_INSTRUCTION
from developer_workspace import Workspace

_GUARDS = []


def setUpModule():
    """No test in this module reaches the live Ollama (Rust session, 2026-10-26): connections to port 11434
    are refused at once, and waiting for an engine to come back answers 'not back' immediately."""
    import urllib.request
    from unittest import mock
    real_open, real_urlopen = asyncio.open_connection, urllib.request.urlopen

    async def open_connection(host=None, port=None, *args, **kwargs):
        if port == 11434:
            raise ConnectionRefusedError('tests never reach the live Ollama')
        return await real_open(host, port, *args, **kwargs)

    def urlopen(url, *args, **kwargs):
        if ':11434' in str(getattr(url, 'full_url', url)):
            raise ConnectionRefusedError('tests never reach the live Ollama')
        return real_urlopen(url, *args, **kwargs)

    async def engine_not_back(self, limit):
        return False
    for patcher in (mock.patch('asyncio.open_connection', open_connection),
                    mock.patch('urllib.request.urlopen', urlopen),
                    mock.patch('developer_jobs.DeveloperJob.wait_for_engine', engine_not_back)):
        patcher.start()
        _GUARDS.append(patcher)


def tearDownModule():
    while _GUARDS:
        _GUARDS.pop().stop()


PASSING = {'ok': True, 'exit_code': 0, 'stdout': 'running 1 test\ntest t ... ok\n\ntest result: ok. 1 passed; 0 failed; 0 ignored', 'stderr': ''}


def contract(**extra):
    return {'request': 'Implement a local counter with coherent ordered event history.',
            'runtime': 'rust', 'role': 'development', 'needs_launch': False, 'limit_s': 3600, **extra}


def call(name, **arguments):
    return {'function': {'name': name, 'arguments': arguments}}


def turn(*calls, content='', done_reason='stop'):
    return {'content': content, 'tool_calls': list(calls), 'done_reason': done_reason}


def verdict(finish=True, summary='Traced two ordered sequences; state matches the request.'):
    return {'files': [], 'checks': [], 'finish': finish, 'summary': summary}


class MemoryWorkspace:
    """No compiler runs; check results are explicit fixtures keyed by profile."""
    root = Path('/owned-fixture/project')

    def __init__(self):
        self.files, self.runs, self.exports, self.packages = {}, [], 0, 0
        self.results = {}
        self._lock, self._running = threading.RLock(), False

    def list_files(self):
        return [{'path': p, 'bytes': len(self.files[p].encode()),
                 'sha256': hashlib.sha256(self.files[p].encode()).hexdigest()} for p in sorted(self.files)]

    def _parts(self, path):
        return Workspace._parts(None, path)

    def read_file(self, path):
        return self.files[path]

    def write_file(self, path, text):
        self.files[path] = text

    def rollback_file(self, path):
        self.files.pop(path, None)

    def prerequisites(self):
        return {'tools': {}, 'scope': 'unit fixture'}

    async def run(self, profile, path, **kwargs):
        self.runs.append((profile, path, self.files.get('main.rs')))
        result = self.results.get(profile, PASSING)
        return result(self) if callable(result) else dict(result)

    def export_zip(self):
        self.exports += 1
        return json.dumps(self.files, sort_keys=True).encode()

    def package_app(self):
        self.packages += 1


class Scripted:
    """Returns scripted turns and records the exact messages each turn received."""

    def __init__(self, turns):
        self.turns, self.seen, self.options, self.tools = list(turns), [], [], []

    async def __call__(self, model, messages, tools_, timeout, **options):
        self.seen.append(json.loads(json.dumps(messages)))
        self.tools.append(tools_)
        self.options.append(options)
        reply = self.turns.pop(0) if self.turns else turn()  # out of script: a turn without calls
        return (reply(messages) if callable(reply) else reply), {'eval_count': 1}


def tool_results(messages):
    return [json.loads(m['content']) for m in messages if m['role'] == 'tool']


class NoLiveOllama(unittest.IsolatedAsyncioTestCase):
    # Rust session, 2026-10-26: a refused-turn test reached DeveloperJob.wait_for_engine, which polled the live
    # Ollama on 127.0.0.1:11434 (3 s with it up, ~546 s with the port refused). No test here may reach it.
    async def test_no_test_in_this_module_can_reach_the_live_engine(self):
        with self.assertRaises(ConnectionRefusedError):
            await asyncio.open_connection('127.0.0.1', 11434)
        import urllib.request
        with self.assertRaises(OSError):
            urllib.request.urlopen('http://127.0.0.1:11434/api/version', timeout=1)

    async def test_a_refused_engine_stops_the_job_in_seconds(self):
        import time

        async def chat(model, messages, tools_, timeout, **options):
            raise ValueError('local_model_failed')
        started = time.monotonic()
        job = ToolLoopJob(MemoryWorkspace(), contract(), 'm', chat=chat)
        job.wait_for_engine = lambda limit: asyncio.sleep(0, result=True)
        result = await job.run()
        self.assertEqual(result['reason'], 'local_model_failed')
        self.assertLess(time.monotonic() - started, 10)


class ToolLoopTests(unittest.IsolatedAsyncioTestCase):
    async def run_job(self, turns, workspace=None, reviews=(verdict(),), model='fixture-model', **extra):
        workspace = workspace or MemoryWorkspace()
        reviewer_calls = []
        review_queue = list(reviews)

        async def reviewer(model, messages, timeout):
            reviewer_calls.append(messages)
            return review_queue.pop(0), {}
        chat = Scripted(turns)
        job = ToolLoopJob(workspace, contract(**extra), model, chat=chat, reviewer=reviewer)
        result = await job.run()
        return job, result, workspace, chat, reviewer_calls

    async def test_write_check_finish_reaches_review_and_export(self):
        source = 'fn main() {}\n#[cfg(test)] mod tests { #[test] fn t() {} }'
        job, result, workspace, chat, reviews = await self.run_job([
            turn(call('write_file', path='main.rs', content=source)),
            turn(call('run_check', profile='rust_build', path='main.rs')),
            turn(call('finish', summary='Counter with ordered history and tests.')),
        ])
        self.assertTrue(result['ok'])
        self.assertEqual(workspace.files['main.rs'], source)
        self.assertEqual(workspace.exports, 1)
        self.assertEqual(len(reviews), 1)
        # The actor's own check, then the host's mandatory build and test at finish.
        self.assertEqual([r[0] for r in workspace.runs], ['rust_build', 'rust_build', 'rust_test'])
        self.assertEqual((result['turns'], result['finish_attempts']), (3, 1))
        # Each turn saw the real result of the previous one.
        self.assertTrue(tool_results(chat.seen[1])[0]['changed'])
        self.assertTrue(tool_results(chat.seen[2])[-1]['ok'])

    async def test_host_support_is_immutable_through_tools(self):
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='earendel_macos.rs', content='// replaced')),
            turn(call('apply_edit', path='earendel_macos.rs', old='pub', new='fn')),
        ] + [turn()] * 3, needs_launch=True)
        support = workspace.files['earendel_macos.rs']
        self.assertNotIn('// replaced', support)
        results = tool_results(chat.seen[2])
        self.assertEqual([r['reason'] for r in results], ['host_support_immutable'] * 2)
        self.assertIn('<host_support path="earendel_macos.rs" read_only="true">', chat.seen[0][1]['content'])
        self.assertEqual(result['reason'], 'no_tool_calls')

    async def test_run_check_accepts_only_existing_profiles(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn main() {}'
        turns = [turn(call('run_check', profile=profile)) for profile in
                 ('launch_cli', 'cargo_build', 'sqlite_migrate', 'launch_gui')] + [turn()] * 3
        job, result, workspace, chat, _ = await self.run_job(turns, workspace)
        self.assertEqual(workspace.runs, [])
        rejected = [tool_results(seen)[-1] for seen in chat.seen[1:5]]
        self.assertTrue(all(r['reason'] == 'unsupported_profile' for r in rejected))
        self.assertEqual(rejected[0]['allowed'], list(TOOL_PROFILES))
        self.assertNotIn('sqlite_migrate', TOOL_PROFILES)

    async def test_invalid_calls_are_reported_without_effect(self):
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('run_shell', command='rm -rf /')),
            turn(call('write_file', path='main.rs', content='x', mode='0755')),
            turn(call('write_file', path='/etc/passwd', content='x')),
            turn(call('write_file', path='../escape.rs', content='x')),
            turn(call('read_file', path=7)),
        ] + [turn()] * 3)
        self.assertEqual(workspace.files, {})
        reasons = [tool_results(seen)[-1]['reason'] for seen in chat.seen[1:6]]
        self.assertEqual(reasons[:2], ['unknown_tool', 'arguments_mismatch'])
        self.assertTrue(all(reason for reason in reasons[2:4]))
        self.assertEqual(reasons[4], 'arguments_must_be_strings')

    async def test_apply_edit_uses_current_hash_and_reports_missing_literal(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn main() { let value = 1; }'
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('apply_edit', path='main.rs', old='value = 1', new='value = 2')),
            turn(call('apply_edit', path='main.rs', old='value = 1', new='value = 3')),
        ] + [turn()] * 3, workspace)
        self.assertEqual(workspace.files['main.rs'], 'fn main() { let value = 2; }')
        second = tool_results(chat.seen[2])[-1]
        self.assertEqual((second['reason'], second['detail']['literal_occurrences']), ('edit_source_missing', 0))

    async def test_failed_mandatory_check_returns_to_actor_without_review(self):
        workspace = MemoryWorkspace()
        failing = {'ok': False, 'exit_code': 101, 'stdout': 'test t ... FAILED', 'stderr': 'assertion failed'}
        workspace.results['rust_test'] = lambda ws: dict(failing if 'bug' in ws.files['main.rs'] else PASSING)
        job, result, workspace, chat, reviews = await self.run_job([
            turn(call('write_file', path='main.rs', content='fn main() { bug(); }')),
            turn(call('finish', summary='done')),
            turn(call('apply_edit', path='main.rs', old='bug();', new='')),
            turn(call('finish', summary='fixed the failing test')),
        ], workspace)
        report = tool_results(chat.seen[2])[-1]
        self.assertEqual((report['stage'], report['checks'][-1]['ok']), ('mandatory_checks', False))
        self.assertEqual(report['checks'][-1]['stderr'], 'assertion failed')
        self.assertTrue(result['ok'])
        self.assertEqual((len(reviews), result['finish_attempts']), (1, 2))

    async def test_review_concern_is_returned_and_unchanged_source_cannot_pass(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn main() {}'
        concern = verdict(False, 'history is reconstructed from position, not stored')
        job, result, workspace, chat, reviews = await self.run_job([
            turn(call('finish', summary='complete')),
            turn(call('finish', summary='The concern is mistaken: history is a stored Vec.')),
            turn(call('finish', summary='Still mistaken, please accept.')),
            turn(call('apply_edit', path='main.rs', old='fn main() {}', new='fn main() { let history = vec![1]; }')),
            turn(call('finish', summary='History is now stored.')),
        ], workspace, reviews=(concern, concern, verdict()))
        first, second, third = (tool_results(chat.seen[i])[-1] for i in (1, 2, 3))
        self.assertEqual(first['concern'], concern['summary'])
        self.assertEqual(second['stage'], 'static_review')
        # One bounded reconsideration was spent; the third unchanged finish is refused without a review.
        self.assertEqual(third['reason'], 'review_no_progress')
        self.assertEqual(len(reviews), 3)
        self.assertIn('reconsideration', json.dumps(reviews[1]))
        self.assertTrue(result['ok'])

    async def test_truncated_turn_runs_no_tools(self):
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.rs', content='partial'), done_reason='length'),
        ] + [turn()] * 3)
        self.assertEqual(workspace.files, {})
        self.assertIn('output limit', chat.seen[1][-1]['content'])

    async def test_calls_beyond_the_per_turn_limit_are_not_executed(self):
        writes = [call('write_file', path=f'f{i}.rs', content='x') for i in range(tools.MAX_CALLS_PER_TURN + 2)]
        job, result, workspace, chat, _ = await self.run_job([turn(*writes)] + [turn()] * 3)
        self.assertEqual(len(workspace.files), tools.MAX_CALLS_PER_TURN)
        self.assertEqual(tool_results(chat.seen[1])[-1]['reason'], 'not_executed')

    async def test_zero_tests_executed_counts_as_failure(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn main() {}'
        workspace.results['rust_test'] = {'ok': True, 'exit_code': 0, 'stdout': 'running 0 tests\n\ntest result: ok. 0 passed; 0 failed', 'stderr': ''}
        job, result, workspace, chat, reviews = await self.run_job(
            [turn(call('finish', summary='done'))] + [turn()] * 3, workspace)
        report = tool_results(chat.seen[1])[-1]
        self.assertEqual(report['checks'][-1]['reason'], 'no_tests_executed')
        self.assertEqual(reviews, [])

    async def test_context_elision_is_sticky_and_keeps_the_prefix(self):
        big = 'x' * (tools.TOOL_CONTEXT_BYTES // 10)
        turns = [turn(call('write_file', path=f'f{i}.rs', content=big)) for i in range(16)] + [turn()] * 3
        job, result, workspace, chat, _ = await self.run_job(turns)
        sizes = [len(json.dumps(seen, ensure_ascii=False).encode()) for seen in chat.seen]
        self.assertTrue(all(size <= tools.TOOL_CONTEXT_BYTES for size in sizes))
        self.assertTrue(all(seen[:2] == chat.seen[0][:2] for seen in chat.seen))
        # Once shortened, an exchange stays shortened: the next view extends the previous one.
        elided_turn = next(i for i, seen in enumerate(chat.seen) if 'bytes elided' in json.dumps(seen))
        self.assertLess(elided_turn + 1, len(chat.seen))
        before, after = chat.seen[elided_turn], chat.seen[elided_turn + 1]
        self.assertEqual(after[:len(before)], before)
        # The full transcript keeps every byte the model wrote.
        self.assertEqual(sum(json.dumps(m).count(big) for m in job.messages), 16)

    async def test_actor_reasons_with_the_model_sampling(self):
        # Regression (2026-10-20): the actor ran without thinking at temperature 0, which the Qwen
        # cards warn causes repetition; 13 of 15 unfinished bench runs were exact repeat loops.
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Empty program.'))])
        self.assertTrue(chat.options)
        for options in chat.options:
            self.assertIs(options['think'], True)
            self.assertIs(options['model_sampling'], True)
            self.assertGreaterEqual(options['num_ctx'], 65536)

    async def test_heavy_uses_its_measured_context_and_the_others_keep_the_default(self):
        # 2026-10-29: Heavy runs at 262144 on this Mac (KV cache on the GPU, no swap growth); Light and
        # Medium keep ACTOR_NUM_CTX until measured. The view grows with the model's context.
        big = 'x' * (tools.TOOL_CONTEXT_BYTES // 10)
        writes = [turn(call('write_file', path=f'f{i}.rs', content=big)) for i in range(16)] + [turn()] * 3
        for model, context in (('qwen3.6:35b-coding', 262144), ('qwen3.8:27b', tools.ACTOR_NUM_CTX)):
            with self.subTest(model=model):
                job, result, workspace, chat, _ = await self.run_job(list(writes), model=model)
                self.assertEqual({options['num_ctx'] for options in chat.options}, {context})
                sizes = [len(json.dumps(seen, ensure_ascii=False).encode()) for seen in chat.seen]
                elided = any('bytes elided' in json.dumps(seen) for seen in chat.seen)
                if context > tools.ACTOR_NUM_CTX:
                    self.assertGreater(max(sizes), tools.TOOL_CONTEXT_BYTES)  # 16 writes of a tenth fit
                    self.assertFalse(elided)
                else:
                    self.assertTrue(all(size <= tools.TOOL_CONTEXT_BYTES for size in sizes))
                    self.assertTrue(elided)

    def test_a_view_larger_than_the_measured_one_gets_time_to_be_read(self):
        # Heavy read 107,565 tokens at 197 tokens/s (server.log 2026-10-29); the limits were set with 144 KiB views.
        base = 144 * 1024
        self.assertEqual(tools.turn_limit_for(40, base), tools.turn_limit_for(40))
        self.assertEqual(tools.turn_limit_for(40, 4 * base), tools.turn_limit_for(40) + 984)
        self.assertEqual(tools.turn_limit_for(None, 4 * base), tools.ACTOR_TURN_LIMIT_S + 984)
        self.assertEqual(tools.view_bytes_for('qwen3.6:35b-coding'),
                         tools.TOOL_CONTEXT_BYTES * tools.num_ctx_for('qwen3.6:35b-coding') // tools.ACTOR_NUM_CTX)
        self.assertEqual(tools.view_bytes_for('qwen3.5:9b'), tools.TOOL_CONTEXT_BYTES)

    async def test_repeated_call_on_unchanged_source_is_not_run(self):
        # Regression (2026-10-20): runs repeated one rust_test or one failing edit for 70 turns.
        source = 'fn main() {}\n'
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.rs', content=source)),
            turn(call('run_check', profile='rust_build', path='main.rs')),
            turn(call('run_check', profile='rust_build', path='main.rs')),
            turn(call('write_file', path='main.rs', content=source)),
            turn(call('apply_edit', path='main.rs', old='main', new='main')),
            turn(call('finish', summary='Empty program.'))])
        results = [tool_results(seen)[-1] for seen in chat.seen[2:6]]
        self.assertTrue(results[0]['ok'])
        self.assertEqual(results[1]['reason'], 'repeated_call')
        self.assertEqual([r['reason'] for r in results[2:]], ['repeated_call', 'no_change'])

    async def test_edit_back_to_an_earlier_source_is_named(self):
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('apply_edit', path='main.rs', old='{}', new='{ }')),
            turn(call('apply_edit', path='main.rs', old='{ }', new='{}')),
            turn(call('finish', summary='Empty program.'))])
        self.assertIn('turn 1', tool_results(chat.seen[3])[-1]['note'])

    async def test_three_failing_checks_ask_for_reflection_and_plan_is_kept(self):
        workspace = MemoryWorkspace()
        workspace.results['rust_test'] = {'ok': False, 'exit_code': 101, 'stdout': 'running 1 test\ntest t ... FAILED\n\n'
                                          'test result: FAILED. 0 passed; 1 failed', 'stderr': ''}
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('update_plan', steps=[{'step': 'write main.rs', 'status': 'doing'}])),
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('run_check', profile='rust_test', path='main.rs')),
            turn(call('apply_edit', path='main.rs', old='{}', new='{ }')),
            turn(call('run_check', profile='rust_test', path='main.rs')),
            turn(call('apply_edit', path='main.rs', old='{ }', new='{  }')),
            turn(call('run_check', profile='rust_test', path='main.rs')),
            turn(call('finish', summary='Empty program.'))], workspace=workspace)
        self.assertEqual(job.plan, [{'step': 'write main.rs', 'status': 'doing'}])
        self.assertNotIn('reflect', tool_results(chat.seen[5])[-1])
        self.assertIn('reflect', tool_results(chat.seen[7])[-1])

    async def test_reasoning_cut_by_the_cap_is_followed_by_an_act_now_turn(self):
        job, result, workspace, chat, _ = await self.run_job([
            turn(done_reason='length'),
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Empty program.'))])
        self.assertEqual([o['think'] for o in chat.options[:3]], [True, False, True])
        self.assertIn('Act now', json.dumps(chat.seen[1]))

    async def test_a_missing_host_prerequisite_stops_the_job_at_once(self):
        workspace = MemoryWorkspace()
        workspace.results['rust_test'] = {'ok': False, 'exit_code': None, 'stdout': '', 'stderr': '',
                                          'reason': 'missing_rustc'}
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Empty program.')),
            turn(call('finish', summary='Again.'))], workspace=workspace)
        self.assertEqual((result['ok'], result['reason'], result['finish_attempts']), (False, 'host_prerequisite', 1))
        # Missing tests are the model's work, never the Mac's (2026-10-20 regression).
        self.assertFalse(tools._host_problem('missing_tests'))
        self.assertTrue(tools._host_problem('missing_node'))

    def test_frame_timeline_reports_what_the_window_showed(self):
        frames = [{'t': 0.0, 'items': [{'text': 'Colors: 0'}]},
                  {'t': 1.0, 'items': [{'text': 'Colors: 100'}] + [{'rect': [0, 0, 10, 10], 'color': [1, 0, 0]}] * 3},
                  {'t': 2.0, 'items': [{'text': 'Colors: 100'}] + [{'rect': [0, 0, 10, 10], 'color': [1, 0, 0]}] * 3}]
        rows = tools._frame_timeline(frames)
        self.assertEqual([r['texts'] for r in rows], [['Colors: 0'], ['Colors: 100']])
        self.assertEqual((rows[1]['swatches'], rows[1]['distinct_swatch_colors']), (3, 1))

    async def test_observe_app_is_only_for_window_apps(self):
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('observe_app', seconds='4')),
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Empty program.'))])
        self.assertEqual(tool_results(chat.seen[1])[-1]['reason'], 'not_a_window_app')

    async def test_a_window_app_must_be_observed_on_the_final_code(self):
        class Observable(MemoryWorkspace):
            def package_app(self):
                return None

            async def observe_app(self, seconds, keys='', cancel_event=None, screen='', screen_after=''):
                return {'ok': True, 'frames': [{'t': 0.5, 'items': [{'text': 'Count: 2'}]}]}
        workspace = Observable()
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Window app.')),
            turn(call('observe_app', seconds='3')),
            turn(call('finish', summary='Window app, observed.'))], workspace=workspace, needs_launch=True)
        self.assertEqual(tool_results(chat.seen[2])[-1]['stage'], 'observe_required')
        self.assertEqual(tool_results(chat.seen[3])[-1]['timeline'][0]['texts'], ['Count: 2'])
        self.assertTrue(result['ok'], result.get('reason'))

    async def test_an_unexpected_exception_ends_the_job_visibly(self):
        # Regression (2026-10-20): a KeyError escaped the job and the chat stayed "in corso".
        def broken(messages):
            raise KeyError('surprise')
        job, result, workspace, chat, _ = await self.run_job([broken])
        self.assertEqual((result['ok'], result['reason']), (False, 'internal_error'))
        self.assertEqual(result['history'][-2]['type'], 'KeyError')

    def test_turn_limit_follows_the_measured_speed(self):
        self.assertEqual(tools.turn_limit_for(None), tools.ACTOR_TURN_LIMIT_S)
        self.assertLess(tools.turn_limit_for(40), 700)            # fast model: about 10 minutes at most
        self.assertEqual(tools.turn_limit_for(8), tools.ACTOR_TURN_LIMIT_S)
        self.assertEqual(tools.turn_limit_for(1000), tools.ACTOR_TURN_FLOOR_S)

    async def test_a_turn_past_its_reasoning_budget_is_followed_by_an_act_now_turn(self):
        def runaway(messages):
            raise ValueError('thinking_budget')
        job, result, workspace, chat, _ = await self.run_job([
            runaway, turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Empty program.'))])
        self.assertTrue(result['ok'], result.get('reason'))
        self.assertIs(chat.options[1]['think'], False)
        self.assertGreater(chat.options[0]['think_budget'], 8000)
        self.assertTrue(any(r.get('reason') == 'thinking_budget' for r in job.history))

    async def test_a_turn_past_its_limit_is_followed_by_an_act_now_turn(self):
        def slow(messages):
            raise TimeoutError('local_model_timeout')
        job, result, workspace, chat, _ = await self.run_job([
            slow, turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Empty program.'))])
        self.assertTrue(result['ok'], result.get('reason'))
        self.assertIs(chat.options[1]['think'], False)

    async def test_a_history_placeholder_is_never_written_as_content(self):
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.rs', content='[10264 bytes elided]')),
            turn(call('write_file', path='main.rs', content='fn main() {}\n')),
            turn(call('finish', summary='Empty program.'))])
        self.assertEqual(tool_results(chat.seen[1])[-1]['reason'], 'placeholder_content')
        self.assertEqual(workspace.files['main.rs'], 'fn main() {}\n')

    async def test_host_notes_ride_on_the_last_tool_result(self):
        # M1.15: a [host] note sent as a user message made Qwen's renderer drop every earlier reasoning
        # block and re-read the whole prompt; inside the tool result it does neither.
        turns = [turn(call('write_file', path='main.rs', content=f'fn main() {{ /* {i} */ }}\n')) for i in range(12)]
        chat = Scripted(turns + [turn(call('finish', summary='Empty program.'))])
        job = ToolLoopJob(MemoryWorkspace(), contract(), 'fixture-model', chat=chat, max_turns=13,
                          reviewer=lambda *a, **k: asyncio.sleep(0, (verdict(), {})))
        await job.run()
        notes = [m for seen in chat.seen for m in seen[2:] if 'turns are left' in str(m.get('content'))]
        self.assertTrue(notes)
        self.assertTrue(all(m['role'] == 'tool' for m in notes))

    async def test_the_last_turns_remind_the_actor_to_finish(self):
        turns = [turn(call('write_file', path='main.rs', content=f'fn main() {{ /* {i} */ }}\n')) for i in range(12)]
        workspace = MemoryWorkspace()
        chat = Scripted(turns + [turn(call('finish', summary='Empty program.'))])
        job = ToolLoopJob(workspace, contract(), 'fixture-model', chat=chat, max_turns=13,
                          reviewer=lambda *a, **k: asyncio.sleep(0, (verdict(), {})))
        await job.run()
        notes = [m['content'] for seen in chat.seen for m in seen if 'turns are left' in str(m['content'])]
        self.assertTrue(any('10 turns are left' in n for n in notes))
        self.assertTrue(any('3 turns are left' in n for n in notes))

    async def test_a_source_that_passes_is_delivered_at_the_turn_limit(self):
        # M1.11: two programs that were correct by hand (badge hours, error alarm) were discarded at
        # the turn limit because the last finish was never called; SWE-agent submits on its limit.
        source = 'fn main() {}\n#[cfg(test)] mod tests { #[test] fn t() {} }'
        turns = [turn(call('write_file', path='main.rs', content=source))] + [
            turn(call('read_file', path='main.rs')) for _ in range(5)]
        workspace = MemoryWorkspace()
        reviews = []

        async def reviewer(model, messages, timeout):
            reviews.append(messages)
            return verdict(), {}
        job = ToolLoopJob(workspace, contract(), 'fixture-model', chat=Scripted(turns), max_turns=6, reviewer=reviewer)
        result = await job.run()
        self.assertTrue(result['ok'])
        self.assertEqual((workspace.exports, len(reviews)), (1, 1))
        self.assertTrue(any(r.get('phase') == 'limit_finish' and r['ok'] for r in job.history))
        # Nothing written: the limit still ends the job as before.
        job = ToolLoopJob(MemoryWorkspace(), contract(), 'fixture-model', max_turns=2, reviewer=reviewer,
                          chat=Scripted([turn(call('list_files')), turn(call('list_files'))]))
        self.assertEqual((await job.run())['reason'], 'turn_limit')

    async def test_a_model_call_cut_by_an_engine_restart_is_retried_once(self):
        # 0.2.10 native chat (2026-10-23): Ollama restarted for an update during the review; the
        # truncated stream failed a job whose program was already right on the person's file.
        job = ToolLoopJob(MemoryWorkspace(), contract(), 'fixture-model', chat=Scripted([]))
        waited, calls = [], []

        async def engine_back(limit):
            waited.append(limit)
            return True
        job.wait_for_engine = engine_back

        async def flaky(model, messages, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise ValueError('local_model_truncated')
            return 'ok'
        self.assertEqual(await job.generation(flaky, []), 'ok')
        self.assertEqual((len(calls), len(waited)), (2, 1))

        async def broken(model, messages, timeout):
            raise ValueError('local_model_truncated')
        with self.assertRaisesRegex(ValueError, 'local_model_truncated'):
            await job.generation(broken, [])                       # only once per call
        self.assertTrue(any(r.get('phase') == 'engine_retry' for r in job.history))

    async def test_a_command_line_script_is_verified_by_running_it_not_by_its_own_tests(self):
        # Claude Code comparison (2026-10-23): on a clustering script Arc spent 80 turns and 80k tokens
        # fighting unit tests it wrote itself and ran out of turns; Claude Code wrote none and finished in
        # 9. Self-written tests are no proof (AGENTS.md §4); the host runs the program on real input.
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.py', content='print("ok")\n')),
            turn(call('finish', summary='Script.'))],
            runtime='python', request='Leggo un CSV esportato e voglio i totali per mese.')
        self.assertTrue(result['ok'], result.get('reason'))
        self.assertNotIn('python_test', [r[0] for r in workspace.runs])
        opening = json.dumps(chat.seen[0])
        self.assertIn('do not write unit tests', opening)
        self.assertNotIn('implement the request with tests', opening)
        # Servers, Rust and window apps keep their tests.
        for extra in ({'runtime': 'python', 'role': 'backend'}, {'runtime': 'rust'},
                      {'runtime': 'node', 'needs_launch': True}):
            with self.subTest(**extra):
                job = ToolLoopJob(MemoryWorkspace(), contract(**extra), 'm', chat=Scripted([]))
                self.assertTrue(any(c['profile'].endswith('_test') for c in job.mandatory_checks()))

    async def test_a_model_that_refuses_every_turn_stops_the_job_quickly(self):
        # 2026-10-24 night: Ollama answered 400 to every turn and the loop burned 80 turns in seconds.
        def refused(messages):
            raise ValueError('local_model_failed')
        job, result, workspace, chat, _ = await self.run_job([refused] * 10)
        self.assertEqual((result['ok'], result['reason']), (False, 'local_model_failed'))
        self.assertEqual(sum(1 for r in job.history if r.get('phase') == 'turn'), 3)

    async def test_a_follow_up_is_told_to_reproduce_the_problem_before_changing(self):
        # Founder, 2026-10-24: people repair programs over follow-ups; Arc must start from the program it
        # already wrote and from what the person reports, not rewrite it.
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.py', content='print(1)\n')), turn(call('finish', summary='Ok.'))],
            runtime='python', continues=True,
            request='Mi fai uno script per gli abbonamenti?\n\nRichiesta successiva dell’utente:\nIl totale è sbagliato.')
        opening = json.dumps(chat.seen[0])
        self.assertIn('<follow_up>', opening)
        self.assertIn('reproduce', opening)
        job, result, workspace, chat, _ = await self.run_job([turn(call('finish', summary='Ok.'))], runtime='python')
        self.assertNotIn('<follow_up>', json.dumps(chat.seen[0]))

    async def test_the_static_review_blocks_at_most_twice_per_job(self):
        # Repair runs 2026-10-24: a program right by hand was rejected 6 and 5 times by the static review,
        # each time for a different reading; the jobs died at the deadline and the person got nothing.
        turns = []
        for i in range(4):
            turns += [turn(call('write_file', path='main.rs', content=f'fn main() {{ /* {i} */ }}\n')),
                      turn(call('finish', summary='Done.'))]
        reviews = [verdict(False, f'Concern {i}.') for i in range(4)]
        job, result, workspace, chat, review_calls = await self.run_job(turns, reviews=reviews)
        self.assertTrue(result['ok'], result.get('reason'))
        self.assertEqual(len(review_calls), 3)
        self.assertIn('Concern 2.', result['review_concerns'])
        self.assertTrue(any(r.get('phase') == 'review_overridden' for r in job.history))

    async def test_a_review_model_that_breaks_down_does_not_throw_the_program_away(self):
        # Claude inside Earendel, run 1 (2026-10-25): a program that built, passed its tests and acceptance
        # (and later the hidden verifier) was lost because the review model aborted in Ollama ("token
        # repeat limit reached"). It is now delivered with that fact written as a concern.
        workspace = MemoryWorkspace()
        calls = []

        async def reviewer(model, messages, timeout):
            calls.append(1)
            error = ValueError('local_model_failed')
            error.metrics = {'upstream_error': 'prediction aborted, token repeat limit reached'}
            raise error
        chat = Scripted([turn(call('write_file', path='main.rs', content='fn main() {}\n')),
                         turn(call('finish', summary='Done.'))] + [turn()] * 3)
        job = ToolLoopJob(workspace, contract(), 'fixture-model', chat=chat, reviewer=reviewer)
        job.wait_for_engine = lambda limit: asyncio.sleep(0, result=True)
        result = await job.run()
        self.assertTrue(result['ok'], result.get('reason'))
        self.assertIn('revisione', result['review_concerns'])
        self.assertTrue(any(r.get('phase') == 'review_unavailable' for r in job.history))

    def test_the_call_limit_the_host_enforces_is_the_one_it_states(self):
        # Claude inside Earendel, run 1: the prompt said "a few" calls, the host refused the fifth.
        from developer_tools import TOOL_INSTRUCTION, MAX_CALLS_PER_TURN
        self.assertIn(f'at most {MAX_CALLS_PER_TURN} tool calls per turn, and none after finish', TOOL_INSTRUCTION)

    async def test_python_data_projects_start_with_the_data_helper(self):
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.py', content='print(1)\n')),
            turn(call('finish', summary='Script.'))],
            runtime='python', request='Leggo un CSV esportato dalla banca e voglio i totali per mese.')
        self.assertIn('leggi_dati.py', workspace.files)
        self.assertIn('<helpers>leggi_dati.py', json.dumps(chat.seen[0]))
        self.assertIn('parse_duration', json.dumps(chat.seen[0]))
        self.assertIn('two_parts=\\"hours\\" for hours worked', json.dumps(chat.seen[0]))  # 7:30 of work is not 7 min
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.py', content='print(1)\n')),
            turn(call('finish', summary='Script.'))],
            runtime='python', request='Una rete neurale che impara XOR.')
        self.assertNotIn('leggi_dati.py', workspace.files)

    async def test_node_data_projects_start_with_the_javascript_data_helper(self):
        # 2026-10-23: a Node program matched a payer header literally and crashed on a real export.
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.js', content='console.log(1)\n')),
            turn(call('finish', summary='Script.'))],
            runtime='node', request='Ho un CSV delle spese condivise: chi ha pagato, importo. Dimmi chi deve a chi.')
        self.assertIn('leggi_dati.js', workspace.files)
        self.assertNotIn('leggi_dati.py', workspace.files)
        opening = json.dumps(chat.seen[0])
        self.assertIn('<helpers>leggi_dati.js', opening)
        self.assertIn("require('./leggi_dati')", opening)
        self.assertIn('parseDuration', opening)
        self.assertNotIn('from leggi_dati import', opening)
        job, result, workspace, chat, _ = await self.run_job([
            turn(call('write_file', path='main.js', content='console.log(1)\n')),
            turn(call('finish', summary='Script.'))],
            runtime='node', request='Un server HTTP che risponde pong.')
        self.assertNotIn('leggi_dati.js', workspace.files)

    def test_failed_edit_shows_the_closest_real_lines(self):
        text = 'fn main() {\n    let total = count(&lines);\n    println!("{}", total);\n}\n'
        found = tools._closest_fragment(text, '    let total = count(lines);')
        self.assertIn('let total = count(&lines);', found)
        self.assertEqual(tools._closest_fragment(text, 'completely unrelated words here'), '')

    def test_instruction_is_generic(self):
        text = TOOL_INSTRUCTION.lower()
        for word in ('neural', 'screen', 'color', 'rgb', 'snake', 'u03'):
            self.assertNotIn(word, text)

    async def test_unsupported_contracts_are_refused(self):
        for extra in ({'needs_migration': True}, {'source_readonly': True}):
            with self.assertRaises(ValueError):
                ToolLoopJob(MemoryWorkspace(), contract(**extra), 'm', chat=Scripted([]))


class ChatTransportTests(unittest.IsolatedAsyncioTestCase):
    async def serve(self, lines):
        async def handle(reader, writer):
            await reader.readuntil(b'\r\n\r\n')
            body = b''.join(json.dumps(line).encode() + b'\n' for line in lines)
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\n'
                         + f'Content-Length: {len(body)}\r\n\r\n'.encode() + body)
            await writer.drain()
            writer.close()
        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        return server.sockets[0].getsockname()[1]

    async def test_stream_accumulates_tool_calls_and_metrics(self):
        port = await self.serve([
            {'model': 'm', 'done': False, 'message': {'role': 'assistant', 'content': 'ok '}},
            {'model': 'm', 'done': False, 'message': {'role': 'assistant', 'content': '',
                'tool_calls': [{'function': {'name': 'list_files', 'arguments': {}}}]}},
            {'model': 'm', 'done': True, 'done_reason': 'stop', 'eval_count': 9,
             'message': {'role': 'assistant', 'content': ''}}])
        reply, metrics = await chat_turn('m', [], [], timeout=5, port=port)
        self.assertEqual(reply['content'], 'ok ')
        self.assertEqual(reply['tool_calls'][0]['function']['name'], 'list_files')
        self.assertEqual((reply['done_reason'], metrics['eval_count']), ('stop', 9))

    async def test_reasoning_is_asked_only_of_models_that_reason(self):
        # Qwen3-Coder-Next (2026-10-24) does not reason; Ollama refuses think=true for such models.
        async def capabilities(listed):
            async def handle(reader, writer):
                await reader.readuntil(b'\r\n\r\n')
                body = json.dumps({'capabilities': listed}).encode()
                # As the real Ollama sends it (2026-10-24: a Content-Length fake hid a chunked-body bug).
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n'
                             + f'{len(body):x}\r\n'.encode() + body + b'\r\n0\r\n\r\n')
                await writer.drain()
                writer.close()
            server = await asyncio.start_server(handle, '127.0.0.1', 0)
            self.addAsyncCleanup(server.wait_closed)
            self.addCleanup(server.close)
            return server.sockets[0].getsockname()[1]
        tools._THINKS.clear()
        self.assertFalse(await tools.thinking_supported('coder', port=await capabilities(['completion', 'tools'])))
        self.assertTrue(await tools.thinking_supported('heavy', port=await capabilities(['tools', 'thinking'])))
        self.assertTrue(await tools.thinking_supported('unknown', port=1))     # unreachable: as before

    async def test_every_call_of_a_job_uses_the_actors_context_size(self):
        # 0.2.11 engine run (2026-10-24): brief, acceptance and review asked for 32k, the actor for 64k,
        # and each switch reloaded the model (5-17 s) and lost its cached prompt.
        seen = []

        async def handle(reader, writer):
            head = await reader.readuntil(b'\r\n\r\n')
            length = int(next(l for l in head.split(b'\r\n') if l.lower().startswith(b'content-length')).split(b':')[1])
            seen.append(json.loads(await reader.readexactly(length)))
            body = json.dumps({'model': 'm', 'done': True, 'done_reason': 'stop',
                               'message': {'role': 'assistant', 'content': '{}'}}).encode() + b'\n'
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\n'
                         + f'Content-Length: {len(body)}\r\n\r\n'.encode() + body)
            await writer.drain()
            writer.close()
        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        await chat_turn('m', [], [], timeout=5, port=server.sockets[0].getsockname()[1])
        self.assertEqual(seen[0]['options']['num_ctx'], tools.ACTOR_NUM_CTX)
        # A person tries the program for a while before replying: the model and its prompt cache stay
        # loaded (M1.15: Ollama's 5-minute default meant a cold start on every follow-up).
        self.assertEqual(seen[0]['keep_alive'], '30m')

    async def test_reasoning_past_its_budget_is_stopped(self):
        # M1.15: 1.6 % of turns reasoned past 8 KB and took 24 % of all generation time.
        port = await self.serve([{'model': 'm', 'done': False, 'message': {'role': 'assistant', 'content': '',
                                                                          'thinking': 'x' * 400}}] * 5
                                + [{'model': 'm', 'done': True, 'done_reason': 'stop',
                                    'message': {'role': 'assistant', 'content': ''}}])
        with self.assertRaisesRegex(ValueError, 'thinking_budget'):
            await chat_turn('m', [], [], timeout=5, port=port, think=True, think_budget=1000)
        reply, _ = await chat_turn('m', [], [], timeout=5, port=port, think=True)   # no budget: as before
        self.assertEqual(len(reply['thinking']), 2000)

    async def test_stream_error_and_incomplete_stream_fail(self):
        port = await self.serve([{'error': 'runner crashed'}])
        with self.assertRaisesRegex(ValueError, 'local_model_failed') as caught:
            await chat_turn('m', [], [], timeout=5, port=port)
        # 0.2.15 native round: a review call failed twice mid-stream and the job kept only
        # "local_model_failed"; Ollama's own words go with the metrics into the job history.
        self.assertEqual(caught.exception.metrics['upstream_error'], 'runner crashed')
        port = await self.serve([{'model': 'm', 'done': False, 'message': {'content': 'x'}}])
        with self.assertRaisesRegex(ValueError, 'local_model_incomplete'):
            await chat_turn('m', [], [], timeout=5, port=port)


@unittest.skipUnless(shutil.which('rustc') and shutil.which('sandbox-exec'), 'needs rustc and sandbox-exec')
class SandboxIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_checks_run_through_the_workspace_sandbox(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            broken = 'fn main() { let x: u8 = "no"; }\n'
            fixed = 'fn main() {}\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn adds() { assert_eq!(1 + 1, 2); }\n}\n'
            chat = Scripted([
                turn(call('write_file', path='main.rs', content=broken)),
                turn(call('run_check', profile='rust_build', path='main.rs')),
                turn(call('write_file', path='main.rs', content=fixed)),
                turn(call('run_check', profile='rust_test', path='main.rs')),
            ] + [turn()] * 3)
            job = ToolLoopJob(workspace, contract(), 'm', chat=chat, reviewer=None)
            await job.run()
            build, test = tool_results(chat.seen[2])[-1], tool_results(chat.seen[4])[-1]
            self.assertFalse(build['ok'])
            self.assertEqual(build['compiler_errors'][0]['code'], 'E0308')
            self.assertNotIn(str(workspace.root), json.dumps(build))
            self.assertTrue(test['ok'])
            self.assertIn('test result: ok. 1 passed', test['stdout'])

    async def test_run_command_and_install_stub_through_the_tool_loop(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            if not workspace._tools['ffprobe']:
                self.skipTest('ffprobe required')
            chat = Scripted([
                turn(call('run_command', command='ffprobe -version')),
                turn(call('run_command', command='ffprobe -i /etc/hosts')),
                turn(call('run_command', command='bash -c id')),
                turn(call('run_command', command='ffprobe "unterminated')),
                turn({'function': {'name': 'install_package', 'arguments': {'name': 'numpy', 'ecosystem': 'pip'}}}),
            ] + [turn()] * 3)
            job = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=None)
            await job.run()
            opening = chat.seen[0][1]['content']
            self.assertIn('<commands>installed: ', opening)
            self.assertIn('ffprobe', opening.split('<commands>')[1].split('</commands>')[0])
            version, outside, shell, quoting = (tool_results(chat.seen[i])[-1] for i in (1, 2, 3, 4))
            self.assertTrue(version['ok'])
            self.assertIn('ffprobe version', version['stdout'])
            self.assertEqual(outside['reason'], 'command_path_outside_project')
            self.assertEqual(shell['reason'], 'command_not_allowed')
            # A line shlex cannot split goes to the shell, which reports the syntax error itself.
            self.assertFalse(quoting['ok'])
            self.assertIn('unmatched', quoting['stderr'])
            stub = tool_results(chat.seen[5])[-1]
            self.assertEqual((stub['ok'], stub['reason']), (False, 'package_mirror_unavailable'))
            self.assertIn('command', [row['phase'] for row in job.history])

    async def test_shell_commands_through_the_tool_loop(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('data.txt', 'alpha\nbeta\ngamma\n')
            chat = Scripted([
                turn(call('run_command', command='cat data.txt | grep a | wc -l')),
                turn(call('run_command', command='mkdir -p build/x && ls data.txt > build/x/list.txt && cat build/x/list.txt')),
                turn(call('run_command', command='pbcopy < data.txt')),
                turn(call('run_command', command="sed -i '' s/beta/BETA/ data.txt")),
                turn(call('run_command', command='python3 -c "print(1+1)"')),
            ] + [turn()] * 3)
            job = ToolLoopJob(workspace, contract(runtime='python'), 'm', chat=chat, reviewer=None)
            await job.run()
            piped, made, clipboard, edit, plain = (tool_results(chat.seen[i])[-1] for i in range(1, 6))
            self.assertEqual((piped['ok'], piped['stdout'].strip()), (True, '3'), piped)
            self.assertEqual(made['stdout'].strip(), 'data.txt', made)
            self.assertEqual(clipboard['reason'], 'command_not_allowed')
            self.assertIn('grep', clipboard['commands'])
            self.assertFalse(edit['ok'])
            self.assertIn('write_file', edit['host_note'])
            self.assertEqual(workspace.read_file('data.txt'), 'alpha\nbeta\ngamma\n')
            self.assertEqual(plain['stdout'].strip(), '2', plain)
            description = next(t for t in chat.tools[0] if t['function']['name'] == 'run_command')['function']
            self.assertIn('POSIX shell (zsh in sh mode', description['description'])  # what really runs (run 1b)
            self.assertNotIn('no shell', chat.seen[0][0]['content'])
            self.assertEqual([row['program'] for row in job.history if row.get('phase') == 'command'][:3],
                             ['sh', 'sh', 'sh'])
            # S4, 2026-10-28: each run keeps what was typed and the head of what it printed, so the
            # delivery can quote a real run (never an invented output).
            rows = [row for row in job.history if row.get('phase') == 'command']
            self.assertEqual((rows[0]['command'], rows[0]['with_stdin'], rows[0]['stdout_head'].strip()),
                             ('cat data.txt | grep a | wc -l', False, '3'))
            self.assertEqual((rows[-1]['command'], rows[-1]['stdout_head']), ('python3 -c "print(1+1)"', '2\n'))
            self.assertNotIn(directory, ''.join(row['stdout_head'] for row in rows))

    async def test_without_shell_the_job_is_unchanged(self):
        # bench/run.py --no-shell: the job exactly as before, for the with/without measurement.
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory) / 'project')
            workspace.write_file('data.txt', 'alpha\n')
            chat = Scripted([turn(call('run_command', command='cat data.txt | wc -l'))] + [turn()] * 3)
            job = type('NoShell', (ToolLoopJob,), {'shell': False})(
                workspace, contract(runtime='python'), 'm', chat=chat, reviewer=None)
            await job.run()
            self.assertEqual(tool_results(chat.seen[1])[-1]['reason'], 'command_not_allowed')
            self.assertEqual(job.command_argv('ls build'), ['ls', 'build'])
            with self.assertRaises(ValueError):
                job.command_argv('python3 "unterminated')
            description = next(t for t in chat.tools[0] if t['function']['name'] == 'run_command')['function']
            self.assertIn('no shell', description['description'])
            self.assertIn('no shell', chat.seen[0][0]['content'])

    def test_shell_wording_is_generic_and_short(self):
        description = next(t for t in tools.TOOLS if t['function']['name'] == 'run_command')['function']['description']
        self.assertLess(len(description), 600)
        for word in ('csv', 'kohonen', 'invitati', 'guest'):
            self.assertNotIn(word, description.lower())


if __name__ == '__main__':
    unittest.main()
