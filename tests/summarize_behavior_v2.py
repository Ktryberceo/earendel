"""Audit EAR-006 v2 comparisons and independent artifact/typed-JSON evidence."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from portable_verification import pdf_text


def typed_equal(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(typed_equal(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(typed_equal(a, b) for a, b in zip(actual, expected))
    return actual == expected


def inspect(root, fixture):
    report = json.loads((root / 'report.json').read_text())
    assert report['state'] in ('finished', 'error', 'cancelled')
    config = json.loads((root / 'configuration.json').read_text())
    assert config['fixture_sha256'] == hashlib.sha256(fixture.read_bytes()).hexdigest()
    assert all(x['matches_source'] for x in config['installed'].values())
    spec = json.loads(fixture.read_text())
    cases = {c['id']: c for c in spec['cases']}
    expected_ids = {f'r{n}-{c}' for n in range(1, spec['repetitions'] + 1) for c in cases}
    assert {c['id'] for c in report['cases']} == expected_ids
    assert len(report['cases']) == len(expected_ids)
    observations = json.loads((root / 'synthetic-observations.json').read_text())
    groups = defaultdict(Counter)
    artifacts = 0
    structured = 0
    for result in report['cases']:
        groups[result['case_id']][result['outcome']] += 1
        if result['outcome'] != 'passed':
            continue
        case = cases[result['case_id']]
        if case.get('artifact'):
            payload = (root / 'runs' / report['run_id'] / ('fixture-' + result['id'] + case['artifact'])).read_bytes()
            proof = result['evidence']
            assert len(payload) == proof['bytes'] and hashlib.sha256(payload).hexdigest() == proof['sha256']
            assert proof['duplicate_replay'] is True and proof['artifacts'] == 1
            if case['artifact'] == '.pdf':
                assert all(x in pdf_text(payload) for x in case['expected'])
            elif case['artifact'] == '.csv':
                assert list(csv.reader(io.StringIO(payload.decode('utf-8-sig')))) == case['expected']
            else:
                assert payload.decode().strip() == case['expected']
            artifacts += 1
        elif isinstance(case.get('expected'), (dict, list)):
            # The production runner's Python equality alone accepts True == 1.
            actual = json.loads(observations[result['id']]['synthetic_response'])
            assert typed_equal(actual, case['expected']), result['id']
            structured += 1
    summary = {k: report.get(k) for k in ('state', 'counts', 'cleanup', 'started_at', 'finished_at', 'elapsed_ms')}
    summary.update(report_sha256=hashlib.sha256((root / 'report.json').read_bytes()).hexdigest(),
                   per_case=dict(groups), artifacts_independently_checked=artifacts,
                   typed_json_checked=structured,
                   cases=[{k: c.get(k) for k in ('id', 'case_id', 'repetition', 'outcome', 'reason', 'elapsed_ms', 'evidence')}
                          for c in report['cases']])
    return report, config, summary


def compare(baseline, candidate, fixture):
    before, before_config, before_summary = inspect(baseline, fixture)
    after, after_config, after_summary = inspect(candidate, fixture)
    constants = all(before_config[k] == after_config[k] for k in
                    ('comparison', 'parameters', 'model_parameters', 'fixture_sha256', 'driver_sha256'))
    baseline_cases = {c['id']: c for c in before['cases']}
    regressions = [c['id'] for c in after['cases'] if baseline_cases[c['id']]['outcome'] == 'passed' and c['outcome'] != 'passed']
    affected = [c for c in after['cases'] if c['case_id'] in ('pdf-technical', 'txt-technical')]
    gain = (100 * sum(c['outcome'] == 'passed' for c in affected) / len(affected)
            - 100 * sum(baseline_cases[c['id']]['outcome'] == 'passed' for c in affected) / len(affected)) if affected else None
    passed = (constants and not regressions and after['state'] == 'finished' and after['cleanup'] == 'released'
              and all(c['outcome'] == 'passed' for c in after['cases']) and (gain is None or gain >= 30))
    return {'baseline': before_summary, 'candidate': after_summary, 'constants_match': constants,
            'changed_sources': [k for k, v in before_config['source_sha256'].items() if after_config['source_sha256'].get(k) != v],
            'changed_installed_components': [k for k, v in before_config['installed'].items() if after_config['installed'].get(k) != v],
            'regressions': regressions, 'affected_gain_percentage_points': gain, 'gate_passed': passed}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    result = compare(args.baseline, args.candidate, args.fixture)
    args.destination.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({k: v for k, v in result.items() if k not in ('baseline', 'candidate')}, indent=2))
    raise SystemExit(0 if result['gate_passed'] else 1)
