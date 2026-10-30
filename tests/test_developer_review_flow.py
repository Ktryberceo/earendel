"""Candidate reviewer lifecycle using in-memory files and explicit check fixtures."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import time
import threading
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_jobs import DeveloperJob, GENERATION_LIMIT_S, CONTEXT_BYTES, MAX_ROUNDS, plan_schema_for_messages
from developer_runtime import job_receipt, review_receipt
import developer_runtime as runtime
from developer_workspace import Workspace


def plan(source=None, **extra):
    return {'files': [] if source is None else [{'path': 'main.rs', 'content': source}],
            'checks': [], 'finish': True, 'summary': 'fixture plan', **extra}


def verdict(finish=True, summary='Observed two coherent state transitions.', **extra):
    return {'files': [], 'checks': [], 'finish': finish, 'summary': summary, **extra}


def contract():
    return {'request': 'Implement a local counter with coherent ordered event history.',
            'runtime': 'rust', 'role': 'development', 'needs_launch': False, 'limit_s': 3600}


# What each real runner prints on success (the host only accepts a pass with a summary).
SUMMARY = {'rust_test': 'running 1 test\ntest fixture ... ok\n\ntest result: ok. 1 passed; 0 failed',
           'python_test': 'test_fixture ... ok\n\nRan 1 test in 0.001s\n\nOK',
           'node_test': '✔ fixture\nℹ tests 1\nℹ pass 1\nℹ fail 0'}


# These tests exercise the plan context's overflow, compaction and fallbacks with fixtures sized
# for the 27648-byte budget of the old 32768 window, so they run at that budget. The production
# budget of the 262144 window (256K for every service, 2026-10-29) is pinned and exercised in
# test_context_budget_256k.py.
MECHANICS_BUDGET = 27648
import developer_jobs as _budget_jobs  # noqa: E402
_BUDGET_PATCHES = [patch.object(_budget_jobs, 'CONTEXT_BYTES', MECHANICS_BUDGET)]
CONTEXT_BYTES = MECHANICS_BUDGET  # the name this module imported from developer_jobs


def setUpModule():
    for budget_patch in _BUDGET_PATCHES:
        budget_patch.start()


def tearDownModule():
    for budget_patch in reversed(_BUDGET_PATCHES):
        budget_patch.stop()


class MemoryWorkspace:
    """No compiler or application is run; PASS is explicit fixture feedback."""
    root = Path('/owned-fixture/project')
    def __init__(self):
        self.files, self.checks, self.exports, self.packages = {}, [], 0, 0
        self._lock, self._running = threading.RLock(), False
    def list_files(self):
        return [{'path': p, 'bytes': len(self.files[p].encode())} for p in sorted(self.files)]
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
        self.checks.append((profile, path, self.files['main.rs']))
        return {'ok': True, 'exit_code': 0, 'stdout': SUMMARY.get(profile, ''), 'stderr': ''}
    def export_zip(self):
        self.exports += 1
        return json.dumps(self.files, sort_keys=True).encode()
    def package_app(self):
        self.packages += 1


class ReviewFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_unfinished_repeated_passes_require_new_source_or_new_canonical_check(self):
        class AliasWorkspace(MemoryWorkspace):
            def check_identity(self, profile, path=''):
                return profile, path or 'main.rs'
        workspace = AliasWorkspace()
        original, repaired = 'fn main() { let value = 1; }', 'fn main() { let value = 2; }'
        workspace.files = {'main.rs': original, 'other.rs': 'fn main() {}'}
        actors, reviews = [], []
        async def actor(model, messages, timeout):
            context = json.loads(messages[1]['content']); actors.append(context)
            turn = len(actors)
            if turn > 2 and turn <= 5:
                self.assertEqual(context['last_feedback'][-1]['reason'], 'unfinished_verification_no_progress')
                self.assertIn('finish:true requests fresh checks and review', context['current_task'])
                self.assertEqual(len(workspace.checks), 2)
            if turn == 1 or turn == 2:
                return plan(finish=False), {}
            if turn == 3:
                return plan(original, finish=False), {}
            if turn == 4:
                return plan(finish=False, edits=[{'path': 'main.rs',
                    'before_sha256': hashlib.sha256(original.encode()).hexdigest(),
                    'old': 'value = 1', 'new': 'value = 1'}]), {}
            if turn == 5:
                return plan(finish=False, checks=[{'profile': 'rust_test', 'path': 'other.rs'}]), {}
            if turn == 6:
                self.assertEqual(len(workspace.checks), 5)
                # Reordering and the real host alias cannot invent new work.
                return plan(finish=False, checks=[{'profile': 'rust_test', 'path': ''},
                    {'profile': 'rust_test', 'path': 'other.rs'}]), {}
            if turn == 7:
                self.assertEqual(context['last_feedback'][-1]['reason'], 'unfinished_verification_no_progress')
                self.assertEqual(len(workspace.checks), 5)
                return plan(repaired, finish=False), {}
            if turn == 8:
                self.assertEqual(len(workspace.checks), 7)
                # A -> B -> A is an effective edit, even though A passed earlier.
                return plan(original, finish=False), {}
            if turn == 9:
                self.assertEqual(len(workspace.checks), 9)
                return plan(repaired, finish=False), {}
            self.assertEqual(turn, 10)
            self.assertEqual(len(workspace.checks), 11)
            return plan(), {}
        async def reviewer(*args, **kwargs):
            reviews.append(1)
            self.assertEqual(workspace.files['main.rs'], repaired)
            self.assertEqual(len(workspace.checks), 13)  # Fresh checks, never cached PASS.
            return verdict(), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertTrue(result['ok'], result)
        self.assertEqual(len(actors), 10)
        self.assertEqual(len(reviews), 1)
        self.assertEqual([r['step'] for r in result['history'] if r['phase'] == 'source'], [2, 3, 4, 6])
        self.assertEqual(workspace.files['other.rs'], 'fn main() {}')
        self.assertEqual(workspace.exports, 1)

    async def test_readonly_unfinished_rechecks_remain_fresh(self):
        workspace = MemoryWorkspace(); workspace.files['main.rs'] = 'fn main() {}'
        calls = []
        async def actor(*args, **kwargs):
            calls.append(1)
            return plan(finish=len(calls) == 3), {}
        job = DeveloperJob(workspace, {**contract(), 'runtime': 'node', 'source_readonly': True},
                           'fixture', generator=actor, reviewer=AsyncMock(return_value=(verdict(), {})))
        result = await job.run()
        self.assertTrue(result['ok'], result)
        self.assertEqual(len(workspace.checks), 6)
        self.assertEqual(job._completed_check_batches, {})
        self.assertFalse(any(r.get('reason') == 'unfinished_verification_no_progress' for r in result['history']))

    async def test_interrupted_check_batch_is_not_completed_and_fresh_job_verifies_after_stop(self):
        class InterruptedWorkspace(MemoryWorkspace):
            async def run(self, profile, path, **kwargs):
                result = await super().run(profile, path, **kwargs)
                if len(self.checks) == 2:
                    return {**result, 'ok': False, 'cancelled': True}
                return result
        workspace = InterruptedWorkspace(); workspace.files['main.rs'] = 'fn main() {}'
        actor = AsyncMock(return_value=(plan(finish=False), {}))
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor)
        with self.assertRaises(asyncio.CancelledError):
            await job.run()
        self.assertEqual(job._completed_check_batches, {})
        recovered = DeveloperJob(workspace, contract(), 'fixture',
            generator=AsyncMock(return_value=(plan(), {})), reviewer=AsyncMock(return_value=(verdict(), {})))
        result = await recovered.run()
        self.assertTrue(result['ok'], result)
        self.assertEqual(len(workspace.checks), 4)
        self.assertEqual(workspace.exports, 1)

    async def test_completed_negative_reconsideration_requires_actual_repair_before_rechecks(self):
        workspace = MemoryWorkspace(); actors, reviews = [], []
        original, repaired = 'fn main() { let value = 1; }', 'fn main() { let value = 2; }'
        async def actor(model, messages, timeout):
            context = json.loads(messages[1]['content']); actors.append(context)
            turn = len(actors)
            if turn == 1:
                return plan(original), {}
            if turn == 2:
                self.assertNotIn('review_repair_required', context)
                self.assertTrue(any(branch['properties']['finish']['enum'] == [True]
                                    for branch in plan_schema_for_messages(messages)['anyOf']))
                return plan(summary='The existing source already establishes the requested value.'), {}
            self.assertTrue(context['review_repair_required'])
            self.assertEqual(len(workspace.checks), 4)
            self.assertIn('Independent reconsideration completed', context['current_task'])
            self.assertIn('do not make arbitrary changes', context['current_task'])
            branches = plan_schema_for_messages(messages)['anyOf']
            self.assertTrue(all(branch['properties']['finish']['enum'] == [False] for branch in branches))
            self.assertTrue(all(branch['properties']['files'].get('minItems') == 1
                                or branch['properties']['edits'].get('minItems') == 1 for branch in branches))
            if turn == 3:
                # A generator ignoring the dynamic grammar still cannot recheck
                # unchanged source or reopen the same critic contestation.
                return plan(summary='A second unchanged completion claim.'), {}
            self.assertEqual(turn, 4)
            self.assertEqual(context['last_feedback'][-1]['reason'], 'source_change_required')
            return plan(repaired), {}
        async def reviewer(model, messages, timeout):
            context = json.loads(messages[1]['content']); reviews.append(context)
            if len(reviews) < 3:
                self.assertEqual(context['source']['main.rs'], original)
                self.assertEqual('reconsideration' in context, len(reviews) == 2)
                return verdict(False, 'Requested state change remains absent.'), {}
            self.assertEqual(context['source']['main.rs'], repaired)
            self.assertNotIn('reconsideration', context)
            return verdict(), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertTrue(result['ok'], result)
        self.assertEqual(len(actors), 4)
        self.assertEqual(len(reviews), 3)
        self.assertEqual(len(workspace.checks), 6)
        self.assertEqual(len(job._review_reconsideration_completed), 1)
        self.assertFalse(job.review_repair_required())
        self.assertEqual([row['step'] for row in result['history'] if row['phase'] == 'source'], [3])
        self.assertEqual(workspace.files['main.rs'], repaired)
        self.assertEqual(workspace.exports, 1)

    async def test_readonly_completed_reconsideration_never_requires_source_changes(self):
        workspace = MemoryWorkspace(); workspace.files['main.rs'] = 'fn main() {}'
        actors, reviews = [], []
        async def actor(model, messages, timeout):
            context = json.loads(messages[1]['content']); actors.append(context)
            self.assertNotIn('review_repair_required', context)
            self.assertNotIn('anyOf', plan_schema_for_messages(messages))
            return plan(summary='Trace the unchanged source, attempt ' + str(len(actors))), {}
        async def reviewer(*args, **kwargs):
            reviews.append(1)
            return verdict(False, 'The static concern remains unresolved.'), {}
        job = DeveloperJob(workspace, {**contract(), 'runtime': 'node', 'source_readonly': True},
                           'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertEqual(result['reason'], 'review_no_progress')
        self.assertEqual(len(actors), 3)
        self.assertEqual(len(reviews), 2)
        self.assertEqual(len(workspace.checks), 6)
        self.assertEqual(len(job._review_reconsideration_completed), 1)
        self.assertFalse(job.review_repair_required())
        self.assertFalse(any(row.get('reason') == 'source_change_required' for row in result['history']))
        self.assertEqual(workspace.files['main.rs'], 'fn main() {}')
        self.assertEqual(workspace.exports, 0)

    def test_critic_progress_uses_host_rust_alias_identity_without_conflating_other_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory).resolve() / 'project')
            for name in ('main.rs', 'other.rs'):
                workspace.write_file(name, 'fn main() {}\n')
            workspace._tools.update({'rustc': '/fixture/rustc', 'clang': '/fixture/clang'})
            workspace._sdk = '/fixture/sdk'
            job = DeveloperJob(workspace, contract(), 'fixture')
            def identity(path):
                job.feedback = [{'profile': 'rust_test', 'path': path, 'ok': True, 'exit_code': 0}]
                with patch.object(workspace, '_execute', side_effect=AssertionError('identity is read-only')):
                    return job.check_identity()
            default = identity('')
            self.assertEqual(default, identity('main.rs'))
            self.assertNotEqual(default, identity('other.rs'))
            self.assertNotEqual(default, identity('missing.rs'))
            job.feedback += [{'profile': 'rust_test', 'path': 'main.rs', 'ok': True, 'exit_code': 0}]
            self.assertEqual(len(job.check_identity()), 2)
            self.assertFalse(workspace._running)

    async def test_unfinished_static_repair_rejects_empty_identical_and_noop_edits_before_rechecks(self):
        workspace = MemoryWorkspace()
        original, repaired = 'fn main() { let value = 1; }', 'fn main() { let value = 2; }'
        actors, reviews = [], []
        async def actor(model, messages, timeout):
            context = json.loads(messages[1]['content']); actors.append(context)
            turn = len(actors)
            if turn == 1:
                return plan(original), {}
            self.assertFalse(context['model_review']['finish'])
            self.assertEqual(context['source']['main.rs'], original)
            checks = [row for row in context['last_feedback'] if 'profile' in row]
            self.assertTrue(all(row['ok'] for row in checks))
            self.assertEqual(len(workspace.checks), 2)
            self.assertIn('With finish:false', context['current_task'])
            self.assertIn('finish:true and explain', context['current_task'])
            branches = plan_schema_for_messages(messages)['anyOf']
            self.assertTrue(any(branch['properties']['finish'].get('enum') == [True]
                                and branch['properties']['files'].get('minItems', 0) == 0 for branch in branches))
            for branch in branches:
                if branch['properties']['finish']['enum'] == [False]:
                    self.assertTrue(branch['properties']['files'].get('minItems') == 1
                                    or branch['properties']['edits'].get('minItems') == 1)
            if turn > 2:
                self.assertEqual(context['last_feedback'][-1]['reason'], 'source_change_required')
                self.assertNotIn('Checks remain failed', context['current_task'])
            if turn == 2:
                return plan(finish=False), {}
            if turn == 3:
                return plan(original, finish=False), {}
            if turn == 4:
                self.assertEqual(context['repair_strategy'], 'complete_files_after_repeated_unchanged_source')
                return plan(finish=False, edits=[{'path': 'main.rs',
                    'before_sha256': hashlib.sha256(original.encode()).hexdigest(),
                    'old': original, 'new': original}]), {}
            self.assertEqual(turn, 5)
            return plan(repaired), {}
        async def reviewer(model, messages, timeout):
            context = json.loads(messages[1]['content']); reviews.append(context)
            return (verdict(False, 'The source retains the old value.') if len(reviews) == 1 else verdict()), {}
        result = await DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer).run()
        self.assertTrue(result['ok'], result)
        self.assertEqual(workspace.files, {'main.rs': repaired})
        self.assertEqual(len(workspace.checks), 4)
        self.assertEqual(len(reviews), 2)
        self.assertEqual([row['step'] for row in result['history'] if row['phase'] == 'source'], [2, 3, 4])
        self.assertTrue(all(row['ok'] for row in result['history'] if row['phase'] == 'check'))
        self.assertEqual(workspace.exports, 1)

    async def test_source_readonly_static_concern_never_forces_edits_or_unchanged_repair_grammar(self):
        workspace = MemoryWorkspace(); workspace.files['main.rs'] = 'fn main() {}'
        actors = []
        async def actor(model, messages, timeout):
            context = json.loads(messages[1]['content']); actors.append(context)
            if len(actors) > 1:
                self.assertFalse(context['model_review']['finish'])
                self.assertNotIn('anyOf', plan_schema_for_messages(messages))
                self.assertNotIn('With finish:false', context['current_task'])
            return plan(finish=len(actors) != 2), {}
        async def reviewer(*args, **kwargs):
            return verdict(False, 'A static concern without an executed failure.'), {}
        with patch('developer_jobs.MAX_ROUNDS', 3):
            result = await DeveloperJob(workspace, {**contract(), 'runtime': 'node', 'source_readonly': True},
                                        'fixture', generator=actor, reviewer=reviewer).run()
        self.assertFalse(result['ok'])
        self.assertEqual(workspace.files, {'main.rs': 'fn main() {}'})
        self.assertEqual(len(workspace.checks), 6)
        self.assertFalse(any(row.get('reason') == 'source_change_required' for row in result['history']))
        self.assertEqual(workspace.exports, 0)

    async def test_changed_rebuttal_requires_fresh_independent_verdict_before_export(self):
        workspace = MemoryWorkspace()
        actors, reviews = [], []
        claim = 'main.rs uses the admitted state directly; the prior trace assumes an absent mutation.'
        concern = 'main.rs appears to mutate state after the callback.'
        async def actor(*args, **kwargs):
            actors.append(1)
            return (plan('fn main() {}') if len(actors) == 1 else plan(summary=claim)), {}
        async def reviewer(model, messages, timeout):
            captured = json.loads(messages[1]['content']); reviews.append(captured)
            self.assertEqual(workspace.exports, 0)
            self.assertEqual(captured['source'], {'main.rs': 'fn main() {}'})
            if len(reviews) == 1:
                self.assertNotIn('reconsideration', captured)
                return verdict(False, concern), {}
            material = captured['reconsideration']
            self.assertEqual(material['prior_concern'], concern)
            self.assertEqual(material['actor_response'], claim)
            self.assertEqual(reviews[0]['review_fingerprint'], captured['review_fingerprint'])
            return verdict(True, 'After independently tracing source, no concrete defect found.'), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertTrue(result['ok'])
        self.assertEqual(len(reviews), 2)
        self.assertEqual(workspace.exports, 1)
        self.assertFalse(result['model_review']['acceptance_verified'])
        self.assertFalse(result['model_review']['execution_observed'])
        reports = [row for row in result['history'] if row['phase'] == 'review']
        self.assertFalse(reports[0]['finish'])
        self.assertTrue(reports[1]['finish'])
        self.assertEqual(reports[0]['base_review_input_sha256'], reports[1]['base_review_input_sha256'])
        self.assertNotEqual(reports[0]['review_input_sha256'], reports[1]['review_input_sha256'])
        self.assertEqual(len(job._review_reconsidered), 1)

    async def test_different_second_rebuttal_cannot_reopen_consumed_unchanged_identity(self):
        workspace = MemoryWorkspace()
        actors, reviews = [], []
        async def actor(*args, **kwargs):
            actors.append(1)
            return (plan('fn main() {}') if len(actors) == 1 else
                    plan(summary='main.rs trace rebuttal number ' + str(len(actors)))), {}
        async def reviewer(*args, **kwargs):
            reviews.append(1)
            return verdict(False, 'Required behavior remains unestablished.'), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'correction_limit')
        self.assertEqual(len(actors), MAX_ROUNDS)
        self.assertEqual(len(reviews), 2)
        self.assertEqual(len(job._review_reconsidered), 1)
        self.assertEqual(len(job._review_reconsideration_completed), 1)
        self.assertEqual(len(workspace.checks), 4)
        self.assertTrue(all(row['reason'] == 'source_change_required' for row in result['history']
                            if row['phase'] == 'source'))
        self.assertEqual(workspace.exports, 0)
        self.assertNotIn('payload', result)

    async def test_unchanged_empty_or_oversized_actor_summary_does_not_request_reconsideration(self):
        for summary in ('fixture plan', ' ', 'α' * 1025):
            with self.subTest(summary_bytes=len(summary.encode())):
                workspace = MemoryWorkspace(); calls = []
                async def actor(*args, **kwargs):
                    calls.append('actor')
                    return (plan('fn main() {}') if calls.count('actor') == 1 else plan(summary=summary)), {}
                async def reviewer(*args, **kwargs):
                    calls.append('review')
                    return verdict(False, 'A source-bound concern.'), {}
                job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
                result = await job.run()
                self.assertFalse(result['ok'])
                self.assertEqual(result['reason'], 'review_no_progress')
                self.assertEqual(calls.count('review'), 1)
                self.assertEqual(job._review_reconsidered, set())
                self.assertEqual(workspace.exports, 0)

    async def test_stop_during_reconsideration_then_new_job_succeeds_on_retained_sources(self):
        workspace = MemoryWorkspace(); entered = asyncio.Event(); calls = []
        async def actor(*args, **kwargs):
            calls.append('actor')
            return (plan('fn main() {}') if calls.count('actor') == 1 else
                    plan(summary='main.rs retains the correct state; inspect the same source again.')), {}
        async def reviewer(model, messages, timeout):
            calls.append('review')
            if calls.count('review') == 1:
                return verdict(False, 'Unverified concern.'), {}
            self.assertIn('reconsideration', json.loads(messages[1]['content']))
            entered.set()
            await asyncio.Event().wait()
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        task = asyncio.create_task(job.run())
        await asyncio.wait_for(entered.wait(), 1)
        self.assertEqual(len(job._review_reconsidered), 1)
        self.assertEqual(job._review_reconsideration_completed, set())
        job.cancel.set(); task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(job.review_status, 'incomplete')
        self.assertFalse(job.review_report['finish'])
        self.assertEqual(workspace.exports, 0)
        async def retry_actor(*args, **kwargs): return plan(), {}
        async def retry_reviewer(*args, **kwargs): return verdict(), {}
        retry = DeveloperJob(workspace, contract(), 'fixture', generator=retry_actor, reviewer=retry_reviewer)
        self.assertEqual(retry._review_reconsidered, set())
        self.assertEqual(retry._review_reconsideration_completed, set())
        result = await retry.run()
        self.assertTrue(result['ok'])
        self.assertEqual(workspace.files, {'main.rs': 'fn main() {}'})
        self.assertEqual(workspace.exports, 1)

    async def test_reconsideration_timeout_keeps_concern_and_never_exports(self):
        workspace = MemoryWorkspace(); actors, reviews = [], []
        async def actor(*args, **kwargs):
            actors.append(1)
            return (plan('fn main() {}') if len(actors) == 1 else
                    plan(summary='main.rs contradicts the reported trace; inspect its stored state.')), {}
        async def reviewer(*args, **kwargs):
            reviews.append(1)
            if len(reviews) == 1: return verdict(False, 'Prior concern retained.'), {}
            raise TimeoutError('local_model_timeout')
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'local_model_timeout')
        self.assertEqual(result['review_status'], 'incomplete')
        self.assertEqual(result['model_review']['summary'], 'Prior concern retained.')
        self.assertEqual(len(job._review_reconsidered), 1)
        self.assertEqual(job._review_reconsideration_completed, set())
        self.assertEqual(workspace.exports, 0)

    async def test_source_change_during_reconsideration_rejects_fresh_verdict(self):
        workspace = MemoryWorkspace(); actors, reviews = [], []
        async def actor(*args, **kwargs):
            actors.append(1)
            return (plan('fn main() {}') if len(actors) == 1 else plan(summary='main.rs trace rebuttal.')), {}
        async def reviewer(*args, **kwargs):
            reviews.append(1)
            if len(reviews) == 1: return verdict(False, 'A source-bound concern.'), {}
            workspace.files['main.rs'] += '\n// external byte change'
            return verdict(), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'review_source_changed')
        self.assertEqual(job._review_reconsideration_completed, set())
        self.assertEqual(workspace.exports, 0)

    async def test_unchanged_actor_disagreement_gets_one_reconsideration_then_requires_repair(self):
        class VariableOutputWorkspace(MemoryWorkspace):
            async def run(self, *args, **kwargs):
                result = await super().run(*args, **kwargs)
                return {**result, 'stdout': result['stdout'] + '\nelapsed/order fixture ' + str(len(self.checks))}
        workspace = VariableOutputWorkspace()
        actors, reviews = [], []
        disagreement = 'The trace does not follow the admitted implementation; preserve correct source.'
        async def actor(model, messages, timeout):
            data = json.loads(messages[1]['content']); actors.append(data)
            if len(actors) == 1:
                return plan('fn main() {}'), {}
            self.assertFalse(data['model_review']['finish'])
            return plan(summary=disagreement), {}
        async def reviewer(*args, **kwargs):
            reviews.append(1)
            return verdict(False, 'Unverified model concern about ordered state.'), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'correction_limit')
        self.assertEqual(result['review_status'], 'concern')
        self.assertEqual(len(actors), MAX_ROUNDS)
        self.assertEqual(len(reviews), 2)
        self.assertEqual(len(workspace.checks), 4)
        self.assertEqual(workspace.files['main.rs'], 'fn main() {}')
        checks = [h for h in result['history'] if h['phase'] == 'check']
        self.assertTrue(all(h['ok'] for h in checks))
        self.assertEqual(len({h['stdout'] for h in checks}), 4)
        progress = next(row for row in result['history'] if row['phase'] == 'review_progress')
        self.assertEqual(progress['phase'], 'review_progress')
        self.assertEqual(progress['actor_summary'], disagreement)
        self.assertEqual(progress['actor_summary_sha256'], hashlib.sha256(disagreement.encode()).hexdigest())
        self.assertTrue(progress['reconsideration_requested'])
        self.assertEqual(result['history'][-1]['reason'], 'source_change_required')
        self.assertEqual(result['model_review']['summary'], 'Unverified model concern about ordered state.')
        self.assertEqual(workspace.exports, 0)
        self.assertNotIn('payload', result)

    async def test_new_check_identity_breaks_no_progress_without_source_change(self):
        workspace = MemoryWorkspace()
        actors, reviews = [], []
        async def actor(*args, **kwargs):
            actors.append(1)
            if len(actors) == 1:
                return plan(files=[{'path': 'main.rs', 'content': 'fn main() {}'},
                                   {'path': 'extra.rs', 'content': '// admitted check fixture'}]), {}
            return plan(checks=[{'profile': 'rust_test', 'path': 'extra.rs'}]), {}
        async def reviewer(model, messages, timeout):
            reviews.append(json.loads(messages[1]['content']))
            return (verdict(False, 'Cannot establish one boundary.') if len(reviews) == 1 else verdict()), {}
        result = await DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer).run()
        self.assertTrue(result['ok'])
        self.assertEqual(len(reviews), 2)
        self.assertEqual(reviews[0], reviews[1])
        self.assertIn(('rust_test', 'extra.rs', 'fn main() {}'), workspace.checks)
        self.assertEqual(len(workspace.checks), 5)
        self.assertEqual(workspace.exports, 1)

    async def test_request_sdk_model_or_reviewer_change_requires_fresh_review(self):
        for change in ('request', 'sdk', 'model', 'reviewer'):
            with self.subTest(change=change):
                workspace = MemoryWorkspace()
                actors, reviews = [], []
                job = None
                async def fresh_reviewer(model, messages, timeout):
                    reviews.append((model, json.loads(messages[1]['content'])))
                    return verdict(), {}
                async def reviewer(model, messages, timeout):
                    reviews.append((model, json.loads(messages[1]['content'])))
                    return (verdict(False, 'Unverified concern.') if len(reviews) == 1 else verdict()), {}
                async def actor(*args, **kwargs):
                    actors.append(1)
                    if len(actors) == 1:
                        return plan('fn main() {}'), {}
                    if change == 'request': job.contract['request'] += ' and reset'
                    elif change == 'sdk': job.support['api'] += '\nAdditional authoritative fixture detail.'
                    elif change == 'model': job.model = 'other-fixture'
                    else: job.reviewer = fresh_reviewer
                    return plan(), {}
                job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
                if change == 'sdk':
                    original = (Path(__file__).resolve().parents[1] / 'scripts/developer-support/earendel_macos.rs').read_bytes()
                    seed = original.split(b'#[cfg(test)]\nmod tests {', 1)[0].decode()
                    workspace.files['earendel_macos.rs'] = seed
                    job.support = {'path': 'earendel_macos.rs', 'source_sha256': hashlib.sha256(original).hexdigest(),
                                   'workspace_sha256': hashlib.sha256(seed.encode()).hexdigest(), 'api': 'known API'}
                result = await job.run()
                self.assertTrue(result['ok'])
                self.assertEqual(len(actors), 2)
                self.assertEqual(len(reviews), 2)
                if change in ('request', 'sdk'):
                    self.assertNotEqual(reviews[0][1]['review_fingerprint'], reviews[1][1]['review_fingerprint'])
                elif change == 'model': self.assertNotEqual(reviews[0][0], reviews[1][0])
                self.assertEqual(workspace.exports, 1)

    async def test_stop_during_actor_opportunity_never_exports_or_repeats_review(self):
        workspace = MemoryWorkspace()
        entered = asyncio.Event()
        actors, reviews = [], []
        async def actor(*args, **kwargs):
            actors.append(1)
            if len(actors) == 1: return plan('fn main() {}'), {}
            entered.set()
            await asyncio.Event().wait()
        async def reviewer(*args, **kwargs):
            reviews.append(1)
            return verdict(False, 'Unverified model concern.'), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        task = asyncio.create_task(job.run())
        await asyncio.wait_for(entered.wait(), 1)
        job.cancel.set(); task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(len(reviews), 1)
        self.assertEqual(len(workspace.checks), 2)
        self.assertEqual(workspace.exports, 0)

    async def test_caller_or_old_concern_cannot_supply_current_job_progress_cache(self):
        workspace = MemoryWorkspace()
        reviews = []
        async def actor(*args, **kwargs): return plan('fn main() {}'), {}
        async def reviewer(*args, **kwargs):
            reviews.append(1)
            return verdict(), {}
        supplied = {**contract(), 'model_review': {'finish': False},
                    '_review_attempt': {'identity': 'forged', 'checks': []},
                    '_review_reconsidered': {'forged'}}
        job = DeveloperJob(workspace, supplied, 'fixture', generator=actor, reviewer=reviewer)
        job.history = [{'phase': 'review', 'step': 0, 'finish': False,
                        'review_input_sha256': 'forged'}]
        self.assertIsNone(job._review_attempt)
        self.assertEqual(job._review_reconsidered, set())
        result = await job.run()
        self.assertTrue(result['ok'])
        self.assertEqual(reviews, [1])
        self.assertEqual(workspace.exports, 1)

    async def test_overflow_concern_can_repair_with_complete_source_and_real_check_statuses(self):
        class VerboseWorkspace(MemoryWorkspace):
            async def run(self, profile, path, **kwargs):
                result = await super().run(profile, path, **kwargs)
                return {**result, 'stdout': result['stdout'] + profile + 'x' * 3000}
        workspace = VerboseWorkspace()
        original = '// complete source\n' + 'x' * 19000
        summary = 'α' * 1000
        contexts, reports = [], []
        async def actor(model, messages, timeout):
            contexts.append(messages)
            data = json.loads(messages[1]['content'])
            if len(contexts) == 1:
                return plan(original), {}
            self.assertLessEqual(len(json.dumps(messages, ensure_ascii=False).encode()), CONTEXT_BYTES)
            self.assertEqual(data['source'], {'main.rs': original})
            self.assertEqual(data['request'], contract()['request'])
            self.assertEqual(data['source_sha256']['main.rs'], hashlib.sha256(original.encode()).hexdigest())
            self.assertEqual(list(data)[-1], 'current_task')
            self.assertEqual(data['model_review']['summary_sha256'], hashlib.sha256(summary.encode()).hexdigest())
            self.assertNotIn('review_fingerprint', data['model_review'])
            self.assertFalse(data['model_review']['finish'])
            self.assertGreater(data['model_review']['summary_omitted_bytes'], 1000)
            for row in data['last_feedback']:
                self.assertTrue(row['ok'])
                self.assertGreater(row['stdout_omitted_bytes'], 2400)
            return plan('fn main() {} // actual replacement'), {}
        async def reviewer(model, messages, timeout):
            reports.append(json.loads(messages[1]['content']))
            return (verdict(False, summary) if len(reports) == 1 else verdict()), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertTrue(result['ok'])
        self.assertEqual(len(reports), 2)
        self.assertNotEqual(reports[0]['review_fingerprint'], reports[1]['review_fingerprint'])
        first = next(h for h in job.history if h['phase'] == 'review')
        self.assertEqual(first['summary'], summary)
        self.assertEqual(first['review_fingerprint'], reports[0]['review_fingerprint'])
        self.assertNotIn('summary_omitted_bytes', first)
        self.assertTrue(all(h['ok'] for h in job.history if h['phase'] == 'check'))
        self.assertTrue(all(len(h['stdout']) > 3000 for h in job.history if h['phase'] == 'check'))
        self.assertEqual(workspace.exports, 1)

    async def test_small_concern_context_keeps_existing_format_and_full_binding(self):
        workspace = MemoryWorkspace()
        captures = []
        async def actor(model, messages, timeout):
            captures.append(messages)
            return plan('fn main() {}'), {}
        async def reviewer(*args, **kwargs):
            return verdict(False, 'main.rs: required observable reset behavior is absent.'), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        with patch('developer_jobs.MAX_ROUNDS', 2):
            result = await job.run()
        self.assertFalse(result['ok'])
        content = captures[1][1]['content']
        data = json.loads(content)
        self.assertEqual(content, json.dumps(data, ensure_ascii=False))
        self.assertEqual(data['model_review'], job.review_report)
        self.assertEqual(data['required_action'], data['current_task'])
        self.assertEqual(workspace.exports, 0)

    def test_structural_fallback_still_rejects_oversized_complete_source(self):
        workspace = MemoryWorkspace()
        source = 'x' * 30000
        workspace.files['main.rs'] = source
        job = DeveloperJob(workspace, contract(), 'fixture')
        with self.assertRaisesRegex(ValueError, 'project_context_too_large'):
            job.context()
        self.assertEqual(workspace.files['main.rs'], source)

    async def test_first_pass_cannot_export_until_independent_reviewer_completes(self):
        workspace = MemoryWorkspace()
        entered, release = asyncio.Event(), asyncio.Event()
        actor_calls = []
        async def actor(*args, **kwargs):
            actor_calls.append(args)
            return plan('fn main() {}'), {}
        async def reviewer(model, messages, timeout):
            self.assertEqual(messages[0]['role'], 'system')
            captured = json.loads(messages[1]['content'])
            self.assertEqual(captured['source'], {'main.rs': 'fn main() {}'})
            self.assertNotIn('last_feedback', captured)
            self.assertLessEqual(timeout, GENERATION_LIMIT_S)
            entered.set()
            await release.wait()
            return verdict(), {'outputbytes': 100}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        task = asyncio.create_task(job.run())
        await asyncio.wait_for(entered.wait(), 1)
        self.assertEqual(len(workspace.checks), 2)
        self.assertTrue(all(row['ok'] for row in job.feedback))
        self.assertEqual(workspace.exports, 0)
        self.assertEqual(job.review_status, 'pending')
        release.set()
        result = await task
        self.assertTrue(result['ok'])
        self.assertEqual(workspace.exports, 1)
        self.assertEqual(len(actor_calls), 1)  # No additional actor confirmation.
        self.assertEqual(result['model_review']['state'], 'model_review_completed')
        self.assertFalse(result['model_review']['acceptance_verified'])
        self.assertFalse(result['launch_observed'])

    async def test_reviewer_concern_preserves_check_pass_then_actual_repair_gets_new_review(self):
        workspace = MemoryWorkspace()
        contexts, reviews = [], []
        async def actor(model, messages, timeout):
            data = json.loads(messages[1]['content']); contexts.append(data)
            if len(contexts) == 1:
                return plan('fn value()->i32{0}\nfn main(){}'), {}
            self.assertTrue(all(row['ok'] for row in data['last_feedback']))
            self.assertEqual(data['task_phase'], 'repair')
            self.assertEqual(data['model_review']['state'], 'model_review_completed')
            self.assertFalse(data['model_review']['finish'])
            self.assertEqual(data['source']['main.rs'], 'fn value()->i32{0}\nfn main(){}')
            return plan('fn value()->i32{1}\nfn main(){}'), {}
        async def reviewer(model, messages, timeout):
            data = json.loads(messages[1]['content']); reviews.append(data)
            if len(reviews) == 1:
                return verdict(False, 'main.rs value returns0; increment should yield1.'), {}
            self.assertEqual(data['source']['main.rs'], 'fn value()->i32{1}\nfn main(){}')
            return verdict(), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        result = await job.run()
        self.assertTrue(result['ok'])
        self.assertEqual(len(workspace.checks), 4)
        self.assertNotEqual(reviews[0]['review_fingerprint'], reviews[1]['review_fingerprint'])
        self.assertTrue(all(row['ok'] for row in result['history'] if row['phase'] == 'check'))
        reports = [row for row in result['history'] if row['phase'] == 'review']
        self.assertEqual([row['finish'] for row in reports], [False, True])
        self.assertEqual(workspace.exports, 1)

    async def test_changes_during_review_invalidate_response_before_any_export(self):
        for change in ('bytes', 'path', 'request', 'sdk_api', 'sdk_bytes'):
            with self.subTest(change=change):
                workspace = MemoryWorkspace()
                async def actor(*args, **kwargs): return plan('fn main() {}'), {}
                job = None
                async def reviewer(*args, **kwargs):
                    if change == 'bytes': workspace.files['main.rs'] += ' '
                    elif change == 'path': workspace.files['added.rs'] = '// new source'
                    elif change == 'request': job.contract['request'] += ' and reset'
                    elif change == 'sdk_api': job.support['api'] += ' changed'
                    else: workspace.files['earendel_macos.rs'] += ' '
                    return verdict(), {}
                job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
                if change.startswith('sdk'):
                    original = (Path(__file__).resolve().parents[1] / 'scripts/developer-support/earendel_macos.rs').read_bytes()
                    seed = original.split(b'#[cfg(test)]\nmod tests {', 1)[0].decode()
                    workspace.files['earendel_macos.rs'] = seed
                    job.support = {'path': 'earendel_macos.rs', 'source_sha256': hashlib.sha256(original).hexdigest(),
                                   'workspace_sha256': hashlib.sha256(seed.encode()).hexdigest(), 'api': 'known API'}
                result = await job.run()
                self.assertFalse(result['ok'])
                self.assertIn(result['reason'], ('review_source_changed', 'host_support_changed'))
                self.assertEqual(workspace.exports, 0)
                self.assertNotIn('payload', result)
                self.assertEqual(result['review_status'], 'incomplete')

    async def test_reviewer_actions_and_unmotivated_failure_never_write_or_run(self):
        for bad in (verdict(files=[{'path': 'injected.rs', 'content': 'forbidden'}]),
                    verdict(checks=[{'profile': 'rust_test', 'path': 'main.rs'}]),
                    verdict(edits=[{'path': 'main.rs', 'before_sha256': 'a'*64, 'old': 'fn', 'new': 'bad'}]),
                    verdict(False, ' '), verdict(True, ' ')):
            with self.subTest(bad=bad):
                workspace = MemoryWorkspace()
                async def actor(*args, **kwargs): return plan('fn main() {}'), {}
                async def reviewer(*args, **kwargs): return bad, {}
                result = await DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer).run()
                self.assertFalse(result['ok'])
                self.assertEqual(workspace.files, {'main.rs': 'fn main() {}'})
                self.assertEqual(len(workspace.checks), 2)
                self.assertEqual(workspace.exports, 0)

    async def test_caller_and_old_history_cannot_approve_new_snapshot(self):
        workspace = MemoryWorkspace()
        calls = []
        async def actor(*args, **kwargs): return plan('fn main() {}'), {}
        async def reviewer(*args, **kwargs):
            calls.append(1)
            return verdict(False, 'Cannot establish requested behavior.'), {}
        body = {**contract(), 'model_review': {'finish': True, 'state': 'model_review_completed'}}
        job = DeveloperJob(workspace, body, 'fixture', generator=actor, reviewer=reviewer)
        job.history = [{'phase': 'review', 'finish': True, 'state': 'model_review_completed'}]
        job.feedback = [{'profile': 'rust_build', 'ok': True}, {'profile': 'rust_test', 'ok': True}]
        with patch('developer_jobs.MAX_ROUNDS', 1): result = await job.run()
        self.assertEqual(calls, [1])
        self.assertFalse(result['ok'])
        self.assertEqual(result['review_status'], 'concern')
        self.assertEqual(workspace.exports, 0)

    async def test_large_report_is_bound_and_excerpted_without_truncating_source(self):
        workspace = MemoryWorkspace()
        source = '// complete material\n' + 'x' * 18000
        summary = '😀' * 2000
        contexts = []
        async def actor(model, messages, timeout):
            data = json.loads(messages[1]['content']); contexts.append(data)
            if len(contexts) == 1: return plan(source), {}
            self.assertEqual(data['source']['main.rs'], source)
            report = data['model_review']
            self.assertGreater(report['summary_omitted_bytes'], 0)
            self.assertEqual(report['summary_sha256'], hashlib.sha256(summary.encode()).hexdigest())
            self.assertTrue(all(row['ok'] for row in data['last_feedback']))
            return plan(), {}
        async def reviewer(*args, **kwargs): return verdict(False, summary), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        with patch('developer_jobs.MAX_ROUNDS', 2): result = await job.run()
        self.assertFalse(result['ok'])
        self.assertEqual(job.review_report['summary'], summary)
        self.assertEqual(workspace.files['main.rs'], source)
        self.assertEqual(workspace.exports, 0)

    async def test_outer_owner_deadline_cancels_reviewer_ignoring_inner_timeout(self):
        workspace = MemoryWorkspace()
        closed = asyncio.Event()
        async def actor(*args, **kwargs): return plan('fn main() {}'), {}
        async def reviewer(*args, **kwargs):
            try: await asyncio.sleep(2)
            finally: closed.set()
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        job.deadline = time.monotonic() + 1.02
        result = await job.run()
        self.assertEqual(result['reason'], 'developer_deadline')
        self.assertEqual(result['review_status'], 'incomplete')
        self.assertTrue(closed.is_set())
        self.assertEqual(workspace.exports, 0)

    def test_context_floor_uses_compact_reference_preserving_complete_late_action(self):
        workspace = MemoryWorkspace()
        source = '// material\n' + 'x' * 20800
        workspace.files['main.rs'] = source
        job = DeveloperJob(workspace, contract(), 'fixture')
        job.feedback = [{'profile': 'rust_build', 'path': 'main.rs', 'ok': False,
                         'stderr': 'error[E0277]: cause\n --> main.rs:1:2\n'}]
        messages = job.context(); data = json.loads(messages[1]['content'])
        self.assertLess(len(data['required_action']), len(data['current_task']))
        self.assertEqual(data['source'], {'main.rs': source})
        self.assertEqual(data['source_sha256']['main.rs'], hashlib.sha256(source.encode()).hexdigest())
        self.assertEqual(data['request'], job.contract['request'])
        self.assertEqual(list(data)[-1], 'current_task')
        self.assertIn('FAILED', data['current_task'])
        self.assertEqual(data['last_feedback'][0]['ok'], False)
        smaller = MemoryWorkspace(); smaller.files['main.rs'] = source[:100]
        smaller_job = DeveloperJob(smaller, contract(), 'fixture'); smaller_job.feedback = job.feedback
        normal = json.loads(smaller_job.context()[1]['content'])
        self.assertEqual(normal['required_action'], normal['current_task'])
        smaller.files['main.rs'] = source + 'x' * 10000
        with self.assertRaisesRegex(ValueError, 'project_context_too_large'):
            smaller_job.context()

    async def test_stop_during_review_closes_owned_coroutine_and_never_exports(self):
        workspace = MemoryWorkspace()
        entered, closed = asyncio.Event(), asyncio.Event()
        async def actor(*args, **kwargs): return plan('fn main() {}'), {}
        async def reviewer(*args, **kwargs):
            entered.set()
            try: await asyncio.Event().wait()
            finally: closed.set()
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        task = asyncio.create_task(job.run())
        await asyncio.wait_for(entered.wait(), 1)
        job.cancel.set(); task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        self.assertTrue(closed.is_set())
        self.assertEqual(job.review_status, 'incomplete')
        self.assertEqual(workspace.exports, 0)

    async def test_review_deadline_clamp_and_partial_metrics_are_preserved(self):
        workspace = MemoryWorkspace()
        observed = []
        async def actor(*args, **kwargs): return plan('fn main() {}'), {}
        async def reviewer(model, messages, timeout):
            observed.append(timeout)
            error = TimeoutError('local_model_timeout'); error.metrics = {'outputbytes': 23}
            raise error
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        job.deadline = time.monotonic() + 4
        result = await job.run()
        self.assertGreater(observed[0], 2)
        self.assertLessEqual(observed[0], 3)
        self.assertEqual(result['reason'], 'developer_deadline')
        self.assertEqual(result['metrics']['outputbytes'], 23)
        self.assertEqual(result['review_status'], 'incomplete')
        self.assertEqual(result['history'][-1]['scope'], 'model_static_review')
        self.assertEqual(workspace.exports, 0)

    async def test_change_after_review_before_export_invalidates_approval(self):
        workspace = MemoryWorkspace()
        async def actor(*args, **kwargs): return plan('fn main() {}'), {}
        async def reviewer(*args, **kwargs): return verdict(), {}
        async def notify(phase):
            if phase == 'Progetto: verifico gli artefatti.': workspace.files['main.rs'] += ' '
        result = await DeveloperJob(workspace, contract(), 'fixture', generator=actor,
                                    reviewer=reviewer, notify=notify).run()
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'review_source_changed')
        self.assertEqual(workspace.exports, 0)

    async def test_receipt_uses_current_job_review_only_and_does_not_copy_caller_approval(self):
        workspace = MemoryWorkspace()
        async def actor(*args, **kwargs): return plan('fn main() {}'), {}
        async def reviewer(*args, **kwargs): return verdict(), {}
        job = DeveloperJob(workspace, contract(), 'fixture', generator=actor, reviewer=reviewer)
        await job.run()
        turn = {'chat_id': 'owned', 'developer_job': job}
        receipt = job_receipt(turn, {'model': 'fixture'}, 'verified_build')
        self.assertEqual(receipt['model_review']['state'], 'model_review_completed')
        self.assertNotIn('summary', receipt['model_review'])
        self.assertFalse(receipt['model_review']['acceptance_verified'])
        self.assertNotIn('model_review', job_receipt({'chat_id': 'owned', 'developer_model_review': receipt['model_review']}, {}, 'running'))
        job.review_report['review_fingerprint'] = 'forged'
        self.assertIsNone(review_receipt(job))

    async def test_runtime_review_failure_is_truthful_has_no_attachment_and_finishes_lifecycle(self):
        import test_developer_runtime as fixtures
        helper = fixtures.Boundaries()
        for state, reason in (('incomplete', 'local_model_timeout'), ('concern', 'correction_limit')):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as directory:
                loop, turn, workspace, job = helper.job_fixture()
                job.run.return_value = {'ok': False, 'reason': reason, 'review_status': state, 'history': []}
                with patch.object(runtime, 'DeveloperJob', return_value=job), \
                     patch.object(runtime, 'upload', AsyncMock()) as upload:
                    await runtime.run_owned(loop, {'model': 'fixture'}, turn, workspace, Path(directory)/'record.json', {})
                text = loop.declare_message.await_args.args[3]
                self.assertIn('review statica', text)
                if state == 'incomplete':
                    self.assertIn('La generazione locale non è terminata', text)
                self.assertNotIn('non ha superato build e test', text)
                self.assertEqual(loop.declare_message.await_args.kwargs['files'], [])
                upload.assert_not_awaited()
                self.assertTrue(turn['stopped_event'].is_set())
                self.assertTrue(turn['stop_ok'])


if __name__ == '__main__': unittest.main()
