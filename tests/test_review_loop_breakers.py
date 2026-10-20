"""Reviewer v2 loop breakers, from a recorded loop (Heavy, u05, 2026-10-19).

The trace covered 1 of 23 requirements; the 22 untraced ones became not_met claims; the judge
marked each real and material while its own explanations described the code doing it; the
verdict was cached per source, so the actor called finish 60 times on code the hidden verifier
passes. Fixture: tests/fixtures/review_loop/u05-step17-review.json (recorded model outputs).
"""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from developer_review_v2 import run_review_v2, with_review_v2
from developer_tools import ToolLoopJob
from test_developer_review_v2 import SOURCE, PASSED, QUOTE, extracted, traced, same
from test_developer_tools import MemoryWorkspace, Scripted, call, turn, contract

RECORDED = json.loads((Path(__file__).parent / 'fixtures' / 'review_loop' / 'u05-step17-review.json').read_text())


class ByStep:
    """Answers each review step from its own queue (the last answer repeats)."""

    def __init__(self, **answers):
        self.answers = {step: list(values) for step, values in answers.items()}
        self.steps = []

    async def __call__(self, messages, schema, validator, timeout, thinking, step='check'):
        self.steps.append(step)
        queue = self.answers[step]
        return validator(copy.deepcopy(queue.pop(0) if len(queue) > 1 else queue[0])), {}


async def review(model):
    return await run_review_v2(model, 'request', 'python', 'development', SOURCE, None, PASSED)


def recorded_judge(**extra):
    return {'verdicts': [{**verdict, **extra} for verdict in RECORDED['judge']]}


class PartialTraceTests(unittest.IsolatedAsyncioTestCase):
    async def test_recorded_partial_trace_never_turns_untraced_requirements_into_claims(self):
        self.assertEqual((len(RECORDED['requirements']), len(RECORDED['trace']['traces'])), (23, 1))
        model = ByStep(extract=[{'requirements': RECORDED['requirements']}], trace=[RECORDED['trace']],
                       check=[same()], judge=[recorded_judge(code_meets_request=True)])
        result = await review(model)
        self.assertEqual(model.steps.count('trace'), 2)          # inconclusive: retried once
        self.assertNotIn('not_met', [r['kind'] for r in result['reasons']])
        self.assertNotIn('judge', model.steps)                  # nothing left to judge
        self.assertEqual(model.steps.count('check'), 23)        # untraced ones are still searched
        self.assertTrue(result['finish'])
        self.assertEqual(result['trace_coverage'], {'requirements': 23, 'traced': 1, 'retried': True,
                                                    'inconclusive': True})

    async def test_a_retry_that_covers_the_requirements_is_used(self):
        full = {'traces': [{'number': n, 'actual': 'present', 'status': 'met', 'quote': ''} for n in range(1, 24)],
                'defects': []}
        model = ByStep(extract=[{'requirements': RECORDED['requirements']}], trace=[RECORDED['trace'], full],
                       check=[same()])
        result = await review(model)
        self.assertEqual(result['trace_coverage'], {'requirements': 23, 'traced': 23, 'retried': True,
                                                    'inconclusive': False})
        self.assertEqual({item['status'] for item in result['requirements']}, {'met'})

    async def test_a_trace_covering_half_is_not_retried_and_untraced_ones_are_searched(self):
        model = ByStep(extract=[extracted('sum', 'test')], trace=[traced(('met', 'adds', QUOTE))],
                       check=[same(), same(True, 'no test asserts the sum', QUOTE)], judge=[{'verdicts': [
                           {'claim': 1, 'real': True, 'material': True, 'explanation': 'no assertion',
                            'code_meets_request': False}]}])
        result = await review(model)
        self.assertEqual(model.steps.count('trace'), 1)
        self.assertEqual(result['requirements'][1]['status'], 'untraced')
        self.assertFalse(result['finish'])                      # a found difference still blocks
        self.assertEqual([r['kind'] for r in result['reasons']], ['difference'])


class JudgeContradictionTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_judge_explaining_that_the_code_meets_the_request_does_not_reject(self):
        claims = [('not_met', 'Not found.', '')] * 5
        model = ByStep(extract=[extracted(*[r['requirement'] for r in RECORDED['requirements'][:5]])],
                       trace=[traced(*claims)], judge=[{'verdicts': [
                           {**v, 'code_meets_request': True} for v in RECORDED['judge'][:5]]}])
        result = await review(model)
        self.assertTrue(all(v['real'] and v['material'] for v in RECORDED['judge'][:5]))  # as recorded
        self.assertTrue(result['finish'])
        self.assertEqual({d['reason'] for d in result['dropped']}, {'judge_says_met'})

    async def test_a_real_material_problem_still_rejects(self):
        model = ByStep(extract=[extracted('reset')], trace=[traced(('not_met', 'no reset', ''))],
                       judge=[{'verdicts': [{'claim': 1, 'real': True, 'material': True,
                                             'explanation': 'no reset handler', 'code_meets_request': False}]}])
        self.assertFalse((await review(model))['finish'])


class UnchangedSourceFinishTests(unittest.IsolatedAsyncioTestCase):
    async def test_third_finish_on_the_same_source_stops_instead_of_repeating_the_rejection(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = SOURCE['main.rs']
        model = ByStep(extract=[extracted('reset key')], trace=[traced(('not_met', 'no reset handler', ''))],
                       judge=[{'verdicts': [{'claim': 1, 'real': True, 'material': True,
                                             'explanation': 'no reset handler', 'code_meets_request': False}]}])
        chat = Scripted([turn(call('finish', summary=f'done {n}')) for n in range(4)])
        job = with_review_v2(ToolLoopJob)(workspace, contract(), 'm', chat=chat)
        job.review_v2_generate = model
        result = await job.run()                                # the script ends; the job never passes
        self.assertFalse(result['ok'])
        answers = [json.loads([m for m in chat.seen[n] if m['role'] == 'tool'][-1]['content']) for n in (1, 2, 3)]
        self.assertEqual([a.get('reason') for a in answers], [None, None, 'review_no_progress'])
        self.assertIn('unchanged', answers[2]['next'])
        self.assertEqual(model.steps, ['extract', 'trace', 'judge'])   # one model review in total


if __name__ == '__main__':
    unittest.main()
