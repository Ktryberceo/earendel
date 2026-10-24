"""Reviewer v2: scripted model responses; the host verdict rules are what is tested."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import developer_review_v2 as v2
from developer_review_v2 import (run_review_v2, ollama_generate, quote_found, fingerprint, render_context, with_review_v2,
                                 EXTRACT_SCHEMA, TRACE_SCHEMA, MISMATCH_SCHEMA, JUDGE_SCHEMA,
                                 EXTRACT_INSTRUCTION, TRACE_INSTRUCTION, MISMATCH_INSTRUCTION, JUDGE_INSTRUCTION)
from developer_tools import ToolLoopJob
from test_developer_tools import MemoryWorkspace, Scripted, call, turn, contract

SOURCE = {'main.rs': 'fn add(a: i32, b: i32) -> i32 { a + b }\nfn main() { println!("{}", add(2, 3)); }\n'
                     '#[cfg(test)] mod t { use super::*; #[test] fn adds() { assert_eq!(add(2, 3), 5); } }\n'}
PASSED = [{'profile': 'rust_test', 'path': 'main.rs', 'ok': True, 'exit_code': 0,
           'stdout': 'running 1 test\ntest t::adds_two_numbers ... ok\ntest result: ok. 1 passed', 'stderr': ''}]
QUOTE = 'fn add(a: i32, b: i32)'


def extracted(*names):
    return {'requirements': [{'requirement': n, 'expected': f'{n} as requested'} for n in names]}


def traced(*rows, defects=()):
    return {'traces': [{'number': i, 'actual': actual, 'status': status, 'quote': quote}
                       for i, (status, actual, quote) in enumerate(rows, 1)], 'defects': list(defects)}


def same(found=False, difference='', quote=''):
    return {'difference_found': found, 'difference': difference, 'quote': quote}


def judged(*rows):
    """rows of (real, material) for claims 1..n."""
    return {'verdicts': [{'claim': i, 'real': r, 'material': m, 'explanation': 'judged', 'code_meets_request': not (r and m)}
                         for i, (r, m) in enumerate(rows, 1)]}


class FakeModel:
    """Answers by schema so each step's prompt can be asserted."""

    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    async def __call__(self, messages, schema, validator, timeout, thinking, step='check'):
        self.calls.append((messages, schema, thinking))
        return validator(self.responses.pop(0)), {'thinkingbytes': 10}


async def run(model, source=SOURCE, checks=PASSED, request='Sum two numbers with a test.'):
    return await run_review_v2(model, request, 'rust', 'development', source, None, checks)


class ReviewV2RulesTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_hosts_copy_path_is_never_a_requirement(self):
        # Repair run 2026-10-24: "must read build/in/estratto.csv" rejected a correct program six times.
        model = FakeModel(extracted('sum', 'reads build/in/estratto.csv'), traced(('met', 'add returns a+b', QUOTE)),
                          {'difference_found': False, 'difference': '', 'quote': ''})
        result = await run(model)
        self.assertEqual([r['requirement'] for r in result['requirements']], ['sum'])
        self.assertTrue(any(d['reason'] == 'host_path' for d in result['dropped']))

    def test_extraction_never_freezes_a_file_layout(self):
        self.assertIn('never a path, folder, delimiter, header or layout', v2.EXTRACT_INSTRUCTION)

    async def test_steps_run_in_order_with_focused_prompts(self):
        model = FakeModel(extracted('sum', 'test'), traced(('met', 'add returns a+b', QUOTE),
                                                            ('met', 'asserts 5', 'assert_eq!(add(2, 3), 5)')),
                          same(), same())
        result = await run(model)
        self.assertTrue(result['finish'])
        self.assertEqual([c[1] for c in model.calls], [EXTRACT_SCHEMA, TRACE_SCHEMA, MISMATCH_SCHEMA, MISMATCH_SCHEMA])
        self.assertNotIn('<files>', model.calls[0][0][1]['content'])  # extraction sees only the request
        self.assertIn('2. test | expected: test as requested', model.calls[1][0][1]['content'])
        self.assertEqual([c[2] for c in model.calls], [False, True, False, False])  # think to trace; no judge needed
        prefix = model.calls[1][0][1]['content'].split('\n\n<requirements>')[0]
        self.assertTrue(all(c[0][1]['content'].startswith(prefix) for c in model.calls[2:]))

    async def test_judge_sees_all_candidates_once_and_only_real_material_ones_block(self):
        model = FakeModel(extracted('test asserts exactly 5', 'window', 'display precision'),
                          traced(('met', 'asserts 5', QUOTE), ('not_met', 'prints to terminal', ''),
                                 ('met', 'shows integers', QUOTE)),
                          same(True, 'test asserts at least 5', 'assert_eq!(add(2, 3), 5)'),
                          same(True, 'values shown as integers', 'fn nowhere()'),
                          judged((True, True), (False, True), (True, False)))
        result = await run(model)
        self.assertFalse(result['finish'])
        self.assertEqual([r['kind'] for r in result['reasons']], ['difference'])
        self.assertEqual(sorted(d['reason'] for d in result['dropped']), ['immaterial', 'not_real'])
        judge = model.calls[-1]
        self.assertIs(judge[1], JUDGE_SCHEMA)
        self.assertTrue(judge[2])  # the judge thinks
        self.assertIn('| line: assert_eq!(add(2, 3), 5)', judge[0][1]['content'])
        self.assertNotIn('line: fn nowhere()', judge[0][1]['content'])  # unverified quotes are not shown

    async def test_unjudged_candidates_block_delivery(self):
        model = FakeModel(extracted('window'), traced(('not_met', 'prints to terminal', '')), judged())
        result = await run(model)
        self.assertFalse(result['finish'])
        self.assertIn('not judged', result['reasons'][0]['detail'])

    async def test_untraced_requirement_is_searched_never_claimed_by_itself(self):
        model = FakeModel(extracted('sum', 'unit test'), traced(('met', 'adds', QUOTE)), same(), same())
        result = await run(model)
        self.assertTrue(result['finish'])  # not being traced is not evidence of a problem
        self.assertEqual(result['requirements'][1]['status'], 'untraced')
        self.assertEqual(len(result['searches']), 2)

    async def test_defects_need_a_real_quote_to_reach_the_judge(self):
        model = FakeModel(extracted('sum'),
                          traced(('met', 'adds', QUOTE), defects=[
                              {'description': 'invented', 'quote': 'fn nowhere() {}'},
                              {'description': 'weak test', 'quote': 'assert_eq!(add(2, 3), 5)'}]),
                          same(), judged((True, True)))
        result = await run(model)
        self.assertFalse(result['finish'])
        self.assertEqual([r['kind'] for r in result['reasons']], ['defect'])
        self.assertEqual(result['dropped'][0]['reason'], 'defect_quote_not_in_source')

    def test_summary_groups_the_same_issue_raised_for_several_requirements(self):
        reasons = [{'kind': 'difference', 'requirement': f'r{i}', 'detail':
                    f'Requirement: r{i} | claimed difference: the tests assert at least two colors instead of exactly two'}
                   for i in range(5)] + [{'kind': 'not_met', 'requirement': 'x',
                                          'detail': 'Requirement: x | claimed not met: no reset key handler'}]
        groups = v2.distinct_problems(reasons)
        self.assertEqual([g['count'] for g in groups], [5, 1])

    async def test_claims_that_a_passing_test_fails_are_discarded_by_the_host(self):
        model = FakeModel(extracted('test adds'), traced(('met', 'asserts 5', QUOTE)),
                          same(True, 'the test adds_two_numbers would fail because add returns 4', QUOTE))
        result = await run(model)
        self.assertTrue(result['finish'])
        self.assertEqual(result['dropped'][0]['reason'], 'contradicted_by_executed_tests')
        self.assertEqual(len(model.calls), 3)  # nothing left to judge

    async def test_a_judge_explanation_contradicting_executed_tests_does_not_reject(self):
        model = FakeModel(extracted('exact sum'), traced(('partial', 'only checks one case', '')),
                          {'verdicts': [{'claim': 1, 'real': True, 'material': True,
                                         'explanation': 'adds_two_numbers will fail since it expects 5 but receives 4',
                                         'code_meets_request': False}]})
        result = await run(model)
        self.assertTrue(result['finish'])
        self.assertEqual(result['dropped'][0]['reason'], 'contradicted_by_executed_tests')

    def test_passed_test_names_are_read_from_rust_and_unittest_output(self):
        rows = [{'profile': 'rust_test', 'ok': True, 'stdout': 'test tests::two_pure_colours_give_2 ... ok\n'},
                {'profile': 'python_test', 'ok': True, 'stderr': 'test_gradient_check (test_mlp.T.test_gradient_check) ... ok'},
                {'profile': 'rust_test', 'ok': False, 'stdout': 'test tests::broken ... ok'}]
        self.assertEqual(v2.passed_tests(rows), {'two_pure_colours_give_2', 'test_gradient_check'})

    def test_quotes_match_literally_modulo_whitespace_and_reject_trivial_fragments(self):
        self.assertTrue(quote_found('fn add(a: i32,   b: i32)', SOURCE))
        self.assertFalse(quote_found('a + b', SOURCE))
        self.assertFalse(quote_found('fn subtract(a: i32)', SOURCE))

    def test_context_includes_check_tails_and_fails_closed_when_too_large(self):
        self.assertIn('test result: ok. 1 passed', render_context('req', 'rust', 'development', SOURCE, None, PASSED))
        with self.assertRaisesRegex(ValueError, 'project_context_too_large'):
            render_context('req', 'rust', 'development', {'main.rs': 'x' * (70 * 1024)}, None, PASSED)

    def test_fingerprint_binds_request_and_source_bytes(self):
        base = fingerprint('r', 'rust', 'development', SOURCE, None)
        self.assertNotEqual(base, fingerprint('r2', 'rust', 'development', SOURCE, None))
        self.assertNotEqual(base, fingerprint('r', 'rust', 'development', {'main.rs': SOURCE['main.rs'] + ' '}, None))

    def test_instructions_are_generic(self):
        text = (EXTRACT_INSTRUCTION + TRACE_INSTRUCTION + MISMATCH_INSTRUCTION + JUDGE_INSTRUCTION).lower()
        for word in ('kohonen', 'neural', 'screen', 'rgb', 'snake', 'u04', 'u05', 'mlp', 'swatch'):
            self.assertNotIn(word, text)


class BoundedGenerationTests(unittest.IsolatedAsyncioTestCase):
    async def test_thinking_cut_off_by_time_or_tokens_retries_once_without_thinking(self):
        for failure in (TimeoutError('local_model_timeout'), 'length', ValueError('model_output_too_large')):
            calls = []

            async def fake_chat(model, messages, tools, timeout, port=11434, *, format_schema=None, think=False,
                                num_predict=None):
                calls.append((think, timeout, num_predict, format_schema))
                if think:
                    if isinstance(failure, Exception):
                        raise failure
                    return {'content': '', 'tool_calls': [], 'done_reason': 'length'}, {}
                return {'content': '{"verdicts": []}', 'tool_calls': [], 'done_reason': 'stop'}, {}
            generate = ollama_generate('m', think_limit=5, chat=fake_chat)
            value, metrics = await generate([], JUDGE_SCHEMA, lambda v: v, 900, True, 'trace')
            self.assertEqual(value, {'verdicts': []})
            self.assertEqual([c[0] for c in calls], [True, False])
            self.assertEqual(calls[0][1], 5)
            self.assertGreater(calls[0][2], calls[1][2])  # thinking gets a larger token cap
            self.assertIs(calls[1][3], JUDGE_SCHEMA)
            self.assertIn('thinking_fallback', metrics)

    async def test_a_runaway_judgment_is_cut_well_before_five_minutes(self):
        # 0.2.11 engine run (2026-10-24): the judge reasoned 300 s, hit the time limit and was redone
        # in 19 s without reasoning; successful judgments reason about 4,500 tokens (100 s on Heavy).
        calls = []

        async def fake_chat(model, messages, tools, timeout, port=11434, *, format_schema=None, think=False,
                            num_predict=None):
            calls.append((think, num_predict))
            return {'content': '{"verdicts": []}', 'tool_calls': [], 'done_reason': 'stop'}, {}
        await ollama_generate('m', chat=fake_chat)([], JUDGE_SCHEMA, lambda v: v, 900, True, 'judge')
        self.assertEqual(calls[0][0], True)
        self.assertLessEqual(calls[0][1], 8000)

    async def test_searches_without_answers_leave_approvals_and_a_failed_judge_blocks(self):
        class Limited(FakeModel):
            async def __call__(self, messages, schema, validator, timeout, thinking, step='check'):
                if step in ('check', 'judge'):
                    self.calls.append((messages, schema, thinking))
                    raise v2.OutputLimit('review_output_limit')
                return await super().__call__(messages, schema, validator, timeout, thinking, step)
        model = Limited(extracted('sum', 'reset'), traced(('met', 'adds', QUOTE), ('not_met', 'no reset', '')))
        result = await run(model)
        self.assertFalse(result['finish'])  # the unjudged rejection stays
        self.assertEqual([r['requirement'] for r in result['reasons']], ['reset'])
        self.assertTrue(result['searches'][0]['inconclusive'])


class ReviewV2JobTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_loop_gets_verified_reasons_and_cached_verdict_until_source_changes(self):
        workspace = MemoryWorkspace()
        workspace.files['main.rs'] = SOURCE['main.rs']
        model = FakeModel(extracted('reset key'), traced(('not_met', 'no reset handler', '')), judged((True, True)),
                          extracted('reset key'), traced(('met', 'reset exists', 'fn reset() {}')), same())
        chat = Scripted([
            turn(call('finish', summary='done')),
            turn(call('finish', summary='still done')),
            turn(call('apply_edit', path='main.rs', old='fn main()', new='fn reset() {}\nfn main()')),
            turn(call('finish', summary='added reset')),
        ])
        job = with_review_v2(ToolLoopJob)(workspace, contract(), 'm', chat=chat)
        job.review_v2_generate = model
        result = await job.run()
        first = [m for m in chat.seen[1] if m['role'] == 'tool'][-1]['content']
        second = [m for m in chat.seen[2] if m['role'] == 'tool'][-1]['content']
        self.assertIn('reset key', first)
        self.assertEqual(first, second)  # cached verdict, no new model call
        self.assertTrue(result['ok'])
        self.assertEqual(len(model.calls), 6)
        reviews = [h for h in job.history if h.get('phase') == 'review']
        self.assertEqual([h['finish'] for h in reviews], [False, True])
        self.assertEqual(reviews[0]['scope'], 'model_static_review_v2')

    def test_review_model_and_thinking_are_explicit_options(self):
        job_class = with_review_v2(ToolLoopJob, model='heavy-model', thinking=False)
        self.assertEqual((job_class.review_v2_model, job_class.review_v2_thinking), ('heavy-model', False))
        self.assertIsNone(with_review_v2(ToolLoopJob).review_v2_model)


if __name__ == '__main__':
    unittest.main()
