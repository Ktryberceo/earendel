"""Actual failure causes remain data with explicit output-budget omissions."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from developer_python_diagnostics import MAX_PARSE_BYTES, python_traceback_summary


def trace(exception='ValueError: invalid value', path='/owned/tests/test_a.py', line=12,
          label=None, source='    operation()'):
    return ((f'ERROR: {label}\n' if label else '') +
            '----------------------------------------------------------------------\n'
            'Traceback (most recent call last):\n'
            f'  File "{path}", line {line}, in test_value\n{source}\n'
            f'{exception}\n\n')


RECORDED_RUNS = (ROOT / 'output/ear-102').is_dir()
RECORDED_RUNS_ABSENT = 'the recorded EAR-102 runs of 2026-10-10 (output/ear-102) are not in the public repository: they hold the development Mac\'s paths, and these tests check their exact bytes; they run where that folder exists'


class PythonDiagnosticsTests(unittest.TestCase):
    def assert_bounded(self, summary, limit=768):
        self.assertLessEqual(len(json.dumps(summary, ensure_ascii=False).encode()), limit)
        self.assertEqual(summary['max_bytes'], limit)

    def test_actual_three_operational_errors_group_two_causes_and_keep_all_locations(self):
        # The retained native run's exact exception texts/last source lines.
        raw = (trace('sqlite3.OperationalError: near "notnull": syntax error',
                     '/owned/tests/test_migration.py', 65,
                     'test_canonical_email_column_is_not_null_without_default '
                     '(test_migration.MigrationTests.test_canonical_email_column_is_not_null_without_default)') +
               trace('sqlite3.OperationalError: no such table: contacts_v2',
                     '/owned/tests/test_migration.py', 162,
                     'test_first_retry_after_rollback_succeeds '
                     '(test_migration.MigrationTests.test_first_retry_after_rollback_succeeds)') +
               trace('sqlite3.OperationalError: no such table: contacts_v2',
                     '/owned/tests/test_migration.py', 133,
                     'test_rollback_after_sql_error_preserves_v1_schema '
                     '(test_migration.MigrationTests.test_rollback_after_sql_error_preserves_v1_schema)') +
               '----------------------------------------------------------------------\nRan 8 tests in 0.006s\n\nFAILED (errors=3)\n')
        result = python_traceback_summary(raw, '/owned')
        self.assertFalse(result['fallback'])
        self.assertEqual((result['parsed'], result['unique'], result['duplicates'], result['omitted']), (3, 2, 1, 0))
        self.assertEqual(result['errors'][0]['exception'], 'sqlite3.OperationalError: near "notnull": syntax error')
        self.assertEqual(result['errors'][0]['locations'], ['tests/test_migration.py:65'])
        self.assertEqual(result['errors'][1]['locations'], ['tests/test_migration.py:162', 'tests/test_migration.py:133'])
        self.assertGreater(result['omitted_test_labels'], 0)
        self.assert_bounded(result)

    @unittest.skipUnless(RECORDED_RUNS, RECORDED_RUNS_ABSENT)
    def test_frozen_full_actual_eight_test_stderr_preserved_read_only(self):
        evidence = ROOT / 'output/ear-102/review-tools-dev-2026-10-10/first-retry/independent-python-checks.json'
        source = json.loads(evidence.read_text())
        check = next(row['result'] for row in source['checks'] if row['profile'] == 'python_test' and row['path'] == 'tests')
        before = copy.deepcopy(check)
        raw = check['stderr']
        marker = '/tests/test_migration.py", line '
        frame = next(line for line in raw.splitlines() if marker in line)
        root = frame.split('  File "', 1)[1].split(marker, 1)[0]
        result = python_traceback_summary(raw, root)
        self.assertFalse(result['fallback'])
        self.assertEqual((result['parsed'], result['unique'], result['omitted']), (3, 2, 0))
        self.assertEqual(sum(len(row['locations']) for row in result['errors']), 3)
        self.assertEqual(result['raw_sha256'], hashlib.sha256(raw.encode()).hexdigest())
        self.assertEqual(check, before)
        self.assertIn('Ran 8 tests', raw)
        self.assertIn('FAILED (errors=3)', raw)
        self.assert_bounded(result)

    def test_escaped_unicode_exception_preserved_exactly(self):
        exception = 'ValueError: "città 界" \\backslash\tletterale'
        result = python_traceback_summary(trace(exception, '/owned/tèst.py'), '/owned')
        self.assertEqual(result['errors'][0]['exception'], exception)
        self.assertEqual(result['errors'][0]['locations'], ['tèst.py:12'])
        self.assertEqual(json.loads(json.dumps(result))['errors'][0]['exception'], exception)
        self.assert_bounded(result)

    def test_last_workspace_frame_ignores_external_frames_and_prefix_collisions(self):
        raw = ('Traceback (most recent call last):\n'
               '  File "/owned/tests/a.py", line 3, in test_a\n    call()\n'
               '  File "/ownedness/secret.py", line 4, in external\n    call()\n'
               '  File "/usr/lib/a.py", line 5, in external\n    call()\n'
               'RuntimeError: actual failure\n')
        result = python_traceback_summary(raw, '/owned/')
        self.assertEqual(result['errors'][0]['locations'], ['tests/a.py:3'])
        self.assertNotIn('/usr/lib', json.dumps(result))

    def test_relative_paths_and_unsafe_paths(self):
        self.assertEqual(python_traceback_summary(trace(path='tests/a.py'))['errors'][0]['locations'], ['tests/a.py:12'])
        for path in ('../secret.py', '/external/a.py', '/owned/../secret.py', '<string>', 'a\\b.py'):
            result = python_traceback_summary(trace(path=path), '/owned')
            self.assertEqual(result['errors'][0]['locations'], [], path)

    def test_duplicate_causes_locations_and_labels_are_not_repeated(self):
        raw = trace(label='test_a (suite.Tests.test_a)') * 3
        result = python_traceback_summary(raw, '/owned')
        self.assertEqual((result['parsed'], result['unique'], result['duplicates']), (3, 1, 2))
        self.assertEqual(result['errors'][0]['locations'], ['tests/test_a.py:12'])
        self.assertEqual(result['errors'][0]['tests'], ['test_a (suite.Tests.test_a)'])
        self.assertEqual(result['omitted_test_labels'], 0)

    def test_multiple_tracebacks_and_different_exact_exception_texts(self):
        result = python_traceback_summary(trace('ValueError: one') + trace('ValueError: two'), '/owned')
        self.assertEqual(result['unique'], 2)
        self.assertEqual([row['exception'] for row in result['errors']], ['ValueError: one', 'ValueError: two'])

    def test_unrecognized_success_and_non_python_output_requires_raw_fallback(self):
        for raw in ('', 'Ran 8 tests\nOK\n', 'error: not Python', 'SyntaxError: invalid syntax\n'):
            result = python_traceback_summary(raw, '/owned')
            self.assertTrue(result['fallback'])
            self.assertEqual(result['reason'], 'unrecognized_output')
            self.assertEqual(result['errors'], [])
            self.assertNotIn('ok', result)
            self.assert_bounded(result)

    def test_malformed_tracebacks_never_silently_claim_complete_parse(self):
        cases = ('Traceback (most recent call last):\nValueError: no frame\n',
                 'Traceback (most recent call last):\n  File "a.py", line 2\n',
                 trace() + 'Traceback (most recent call last):\n  File malformed\n',
                 trace().replace('ValueError: invalid value', 'not an exception'),
                 trace().replace('    operation()', '    operation()\n  File malformed'),
                 trace().replace('ValueError: invalid value', 'OK'),
                 trace().replace('ValueError: invalid value\n', 'ValueError: first\nsecond line\n'))
        for raw in cases:
            result = python_traceback_summary(raw, '/owned')
            self.assertTrue(result['fallback'], raw)
            self.assertEqual(result['reason'], 'malformed_traceback')
            self.assert_bounded(result)

    def test_oversized_cause_preserves_omission_count_and_order(self):
        result = python_traceback_summary(trace('ValueError: ' + '界' * 3000) + trace('ValueError: small'), '/owned', 512)
        self.assertEqual((result['parsed'], result['unique'], result['omitted']), (2, 2, 2))
        self.assertEqual(result['errors'], [])
        self.assertTrue(result['fallback'])
        self.assertEqual(result['reason'], 'causes_too_large')
        self.assert_bounded(result, 512)

    def test_many_causes_have_explicit_omissions_and_no_success_inference(self):
        raw = ''.join(trace(f'ValueError: cause {i}', line=i+1) for i in range(20))
        result = python_traceback_summary(raw, '/owned', 512)
        self.assertEqual(result['unique'], 20)
        self.assertEqual(result['omitted'], 20 - len(result['errors']))
        self.assertGreater(result['omitted'], 0)
        self.assert_bounded(result, 512)

    def test_oversized_input_requires_raw_fallback_and_keeps_raw_fingerprint(self):
        raw = 'x' * (MAX_PARSE_BYTES + 1)
        result = python_traceback_summary(raw)
        self.assertTrue(result['fallback'])
        self.assertEqual(result['reason'], 'input_too_large')
        self.assertEqual(result['raw_bytes'], len(raw))
        self.assertEqual(result['raw_sha256'], hashlib.sha256(raw.encode()).hexdigest())
        self.assert_bounded(result)

    def test_invalid_inputs_and_limits_fail_explicitly(self):
        for limit in (True, 0, 511, '768', None):
            with self.assertRaisesRegex(ValueError, 'invalid_diagnostic_limit'):
                python_traceback_summary('', max_bytes=limit)
        for raw in (None, b'x', {}, '\ud800'):
            with self.assertRaisesRegex(ValueError, 'invalid_python_diagnostic_output'):
                python_traceback_summary(raw)


if __name__ == '__main__':
    unittest.main()
