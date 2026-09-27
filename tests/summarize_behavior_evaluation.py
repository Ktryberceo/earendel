"""Summarize all frozen EAR-006 attempts without relabelling failed cases."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path


def summarize(root):
    phases = ('baseline-development', 'quick-diagnostic', 'baseline-development-02',
              'candidate-1-development', 'candidate-2-development')
    output = {'schema':1, 'protocol':'ear-006.v1', 'attempts':{}, 'comparisons':{}}
    reports = {}
    for phase in phases:
        report_path = root/phase/'report.json'
        report = json.loads(report_path.read_text())
        if report['state'] not in ('finished','error','cancelled'):
            raise ValueError('campaign not terminal')
        reports[phase] = report
        groups = defaultdict(Counter)
        for case in report['cases']:
            groups[case['case_id']][case['outcome']] += 1
        output['attempts'][phase] = {
            'report_sha256':hashlib.sha256(report_path.read_bytes()).hexdigest(),
            'state':report['state'], 'cleanup':report['cleanup'], 'counts':report['counts'],
            'elapsed_ms':report['elapsed_ms'], 'started_at':report['started_at'],
            'finished_at':report['finished_at'], 'per_case':dict(groups),
            'cases':[{k:c.get(k) for k in ('id','case_id','repetition','model','outcome','reason','elapsed_ms','evidence')}
                     for c in report['cases']]}
    baseline = {c['id']:c for c in reports['baseline-development-02']['cases']}
    baseline_configuration = json.loads((root/'baseline-development-02/configuration.json').read_text())
    for phase in phases[-2:]:
        rows = reports[phase]['cases']
        configuration = json.loads((root/phase/'configuration.json').read_text())
        matched = all(configuration[k]==baseline_configuration[k] for k in
                      ('comparison','parameters','model_parameters','fixture_sha256','driver_sha256'))
        changed_sources = [k for k,v in baseline_configuration['source_sha256'].items()
                           if configuration['source_sha256'].get(k)!=v]
        required = [c for c in rows if baseline[c['id']]['outcome']=='passed']
        affected = [c for c in rows if c['case_id'] in ('pdf-technical','txt-technical')]
        before = sum(baseline[c['id']]['outcome']=='passed' for c in affected)/len(affected)
        after = sum(c['outcome']=='passed' for c in affected)/len(affected)
        output['comparisons'][phase] = {
            'constants_match':matched, 'changed_sources':changed_sources,
            'tool_unchanged':configuration['installed']['write_file']==baseline_configuration['installed']['write_file'],
            'affected_before_pass_rate':before, 'affected_after_pass_rate':after,
            'gain_percentage_points':100*(after-before),
            'all_affected_passed':all(c['outcome']=='passed' for c in affected),
            'previously_passing_case_repetitions':len(required),
            'regressions':[c['id'] for c in required if c['outcome']!='passed'],
            'development_gate_passed':matched and after==1 and after-before>=.30 and
                all(c['outcome']=='passed' for c in required) and reports[phase]['cleanup']=='released'}
    output['reserved'] = {'executed':False, 'reason':'development gate required before reserved evaluation'}
    output['promotion'] = False
    return output


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('root',type=Path);parser.add_argument('destination',type=Path)
    args=parser.parse_args()
    result=summarize(args.root)
    args.destination.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result['comparisons'],indent=2))
