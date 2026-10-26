"""delegate: a subagent with a fresh short context, a restricted tool set and a bounded result.
Scripted model turns (one script serves Arc and its subagent, in call order), in-memory files."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import developer_subagent as subagent
from developer_tools import ToolLoopJob, TOOL_INSTRUCTION
from test_developer_tools import MemoryWorkspace, Scripted, call, contract, turn, tool_results, verdict


def names(tools):
    return sorted(tool['function']['name'] for tool in tools)


class DelegateTests(unittest.IsolatedAsyncioTestCase):
    async def run_job(self, turns, workspace=None, delegate=True, **extra):
        workspace = workspace or MemoryWorkspace()

        async def reviewer(model, messages, timeout):
            return verdict(), {}
        chat = Scripted(turns)
        job = ToolLoopJob(workspace, contract(**extra), 'fixture-model', chat=chat, reviewer=reviewer)
        job.delegate = delegate
        result = await job.run()
        return job, result, workspace, chat

    def delegate_result(self, chat, index):
        return [r for r in tool_results(chat.seen[index]) if 'kind' in r][-1]

    async def test_explore_runs_in_a_fresh_context_with_read_only_tools(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn parse(line: &str) -> u32 { 0 }\nfn main() {}'
        job, result, workspace, chat = await self.run_job([
            turn(call('delegate', task='Where is the input parsed? Name the function.', kind='explore')),
            turn(call('read_file', path='main.rs')),                        # subagent turn 1
            turn(call('report', result='parse() in main.rs line 1 returns 0 for every line.')),
            turn(call('finish', summary='done')),                           # Arc again
        ], workspace)
        # The subagent's context is fresh: its own short instruction and the task, not Arc's transcript.
        first = chat.seen[1]
        self.assertEqual([m['role'] for m in first], ['system', 'user'])
        self.assertNotIn(TOOL_INSTRUCTION[:60], json.dumps(first))
        self.assertIn('Where is the input parsed?', first[1]['content'])
        self.assertIn('main.rs', first[1]['content'])
        self.assertEqual(names(chat.tools[1]), ['list_files', 'read_file', 'read_skill', 'report'])
        # Arc sees only the bounded result.
        report = self.delegate_result(chat, 3)
        self.assertTrue(report['ok'])
        self.assertEqual(report['result'], 'parse() in main.rs line 1 returns 0 for every line.')
        self.assertEqual((report['kind'], report['turns']), ('explore', 2))
        self.assertNotIn('fn parse', json.dumps(chat.seen[3][-1]))
        self.assertIn('delegate', names(chat.tools[0]))
        self.assertTrue(result['ok'])

    async def test_explore_cannot_write_finish_or_delegate(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn main() {}'
        job, result, workspace, chat = await self.run_job([
            turn(call('delegate', task='Look around.')),
            turn(call('write_file', path='main.rs', content='// gone'),
                 call('finish', summary='I am done'),
                 call('delegate', task='nested'),
                 call('run_command', command='ls')),
            turn(call('report', result='Nothing to see.')),
        ] + [turn()] * 3, workspace)
        self.assertEqual(workspace.files['main.rs'], 'fn main() {}')
        refused = tool_results(chat.seen[2])
        self.assertEqual([r['reason'] for r in refused], ['not_allowed_for_subagent'] * 4)
        self.assertEqual(refused[0]['tools'], ['list_files', 'read_file', 'read_skill', 'report'])
        self.assertEqual(job.finish_attempts, 0)

    async def test_experiment_may_write_and_run_but_sources_are_restored(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn main() { let x = 1; }'
        job, result, workspace, chat = await self.run_job([
            turn(call('delegate', task='Does the build pass with x = 2?', kind='experiment')),
            turn(call('apply_edit', path='main.rs', old='x = 1', new='x = 2'),
                 call('write_file', path='probe.rs', content='fn main() {}'),
                 call('run_check', profile='rust_build', path='main.rs')),
            turn(call('report', result='Yes, rust_build passes with x = 2.')),
        ] + [turn()] * 3, workspace)
        self.assertEqual(workspace.files, {'main.rs': 'fn main() { let x = 1; }'})
        self.assertEqual(workspace.runs[0][2], 'fn main() { let x = 2; }')
        report = self.delegate_result(chat, 3)
        self.assertTrue(report['ok'])
        self.assertEqual(report['restored'], ['main.rs', 'probe.rs'])
        self.assertIn('write_file', names(chat.tools[1]))
        self.assertNotIn('finish', names(chat.tools[1]))

    async def test_diagnose_runs_checks_but_cannot_edit(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn main() {}'
        job, result, workspace, chat = await self.run_job([
            turn(call('delegate', task='Why does the test fail?', kind='diagnose')),
            turn(call('run_check', profile='rust_test', path='main.rs'), call('apply_edit', path='main.rs',
                                                                              old='main', new='other')),
            turn(call('report', result='It passes; nothing fails.')),
        ] + [turn()] * 3, workspace)
        self.assertEqual(names(chat.tools[1]), ['list_files', 'read_file', 'read_skill', 'report', 'run_check',
                                                'run_command'])
        self.assertEqual([r[0] for r in workspace.runs], ['rust_test'])
        self.assertEqual(tool_results(chat.seen[2])[-1]['reason'], 'not_allowed_for_subagent')
        self.assertEqual(workspace.files['main.rs'], 'fn main() {}')

    async def test_turn_budget_ends_with_one_report_only_turn(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = 'fn main() {}'
        script = [turn(call('delegate', task='Read forever.'))]
        script += [turn(call('list_files')) for _ in range(subagent.MAX_TURNS)]
        script += [turn(call('report', result='Partial: only main.rs exists.'))]
        job, result, workspace, chat = await self.run_job(script + [turn()] * 3, workspace)
        forced = subagent.MAX_TURNS + 1
        self.assertEqual(names(chat.tools[forced]), ['report'])
        self.assertIn('turn budget', json.dumps(chat.seen[forced][-1]))
        report = self.delegate_result(chat, forced + 1)
        self.assertEqual((report['ok'], report['result'], report['budget_reached']),
                         (True, 'Partial: only main.rs exists.', 'turns'))

    async def test_no_report_after_the_forced_turn_is_a_failed_delegation(self):
        script = [turn(call('delegate', task='Read forever.'))]
        script += [turn(call('list_files')) for _ in range(subagent.MAX_TURNS + 1)]
        job, result, workspace, chat = await self.run_job(script + [turn()] * 3)
        report = self.delegate_result(chat, subagent.MAX_TURNS + 2)
        self.assertEqual((report['ok'], report['reason']), (False, 'subagent_no_report'))

    async def test_result_is_bounded_and_prose_counts_as_a_report(self):
        long = 'x' * (subagent.RESULT_CHARS + 500)
        job, result, workspace, chat = await self.run_job([
            turn(call('delegate', task='Summarise.')),
            turn(call('report', result=long)),
            turn(call('delegate', task='Summarise again, differently.')),
            turn(content='The project is empty.'),
        ] + [turn()] * 3)
        first, second = self.delegate_result(chat, 2), self.delegate_result(chat, 4)
        self.assertEqual(len(first['result']), subagent.RESULT_CHARS)
        self.assertTrue(first['truncated'])
        self.assertEqual((second['ok'], second['result']), (True, 'The project is empty.'))

    async def test_context_budget_forces_the_report(self):
        workspace = MemoryWorkspace()
        workspace.files = {f'f{i}.txt': chr(97 + i) * 30000 for i in range(4)}
        job, result, workspace, chat = await self.run_job([
            turn(call('delegate', task='Read every file.')),
            turn(call('read_file', path='f0.txt'), call('read_file', path='f1.txt'),
                 call('read_file', path='f2.txt'), call('read_file', path='f3.txt')),
            turn(call('report', result='Four large files of repeated letters.')),
        ] + [turn()] * 3, workspace)
        self.assertEqual(names(chat.tools[2]), ['report'])
        self.assertEqual(self.delegate_result(chat, 3)['budget_reached'], 'context')

    async def test_disabled_delegate_is_not_offered_and_is_refused(self):
        job, result, workspace, chat = await self.run_job([
            turn(call('delegate', task='Look around.')),
        ] + [turn()] * 3, delegate=False)
        self.assertNotIn('delegate', names(chat.tools[0]))
        # Off, the default job is exactly as before delegate existed (frozen for the Rust host).
        refused = tool_results(chat.seen[1])[-1]
        self.assertEqual(refused['reason'], 'unknown_tool')
        self.assertNotIn('delegate', refused['tools'])
        self.assertEqual(len(chat.seen), 4)  # no subagent turn ran

    async def test_error_results_list_only_the_offered_tools(self):
        for enabled in (False, True):
            job, result, workspace, chat = await self.run_job([
                turn(call('run_shell', command='ls')),
            ] + [turn()] * 3, delegate=enabled)
            listed = tool_results(chat.seen[1])[-1]['tools']
            self.assertEqual('delegate' in listed, enabled)
            self.assertEqual(sorted(listed), names(chat.tools[0]))

    async def test_delegations_per_job_and_task_size_are_limited(self):
        script = []
        for index in range(subagent.DELEGATIONS_PER_JOB + 1):
            script += [turn(call('delegate', task=f'Question {index}.')), turn(call('report', result='ok'))]
        script[-1:] = []  # the last delegation is refused before any subagent turn
        script += [turn(call('delegate', task='y' * (subagent.TASK_CHARS + 1)))]
        script += [turn(call('delegate', task='Q.', kind='rewrite'))]
        job, result, workspace, chat = await self.run_job(script + [turn()] * 3)
        reasons = [r.get('reason') for seen in chat.seen for r in tool_results(seen)[-1:]]
        self.assertIn('delegation_limit', reasons)
        self.assertIn('task_too_long', reasons)
        self.assertIn('unknown_kind', reasons)

    async def test_subagent_turn_uses_the_jobs_context_size_and_a_smaller_output_cap(self):
        job, result, workspace, chat = await self.run_job([
            turn(call('delegate', task='Summarise.')),
            turn(call('report', result='Empty project.')),
        ] + [turn()] * 3)
        parent, child = chat.options[0], chat.options[1]
        self.assertEqual(child['num_ctx'], parent['num_ctx'])
        self.assertLessEqual(child['num_predict'], parent['num_predict'])
        self.assertEqual(child['num_predict'], subagent.OUTPUT_TOKENS)


if __name__ == '__main__':
    unittest.main()
