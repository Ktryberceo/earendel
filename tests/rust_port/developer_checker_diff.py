"""Differential test of developer_checker (Rust) against scripts/developer_checker.py.

Fuzzed contracts (valid and broken), observations (ran or not, timed out, empty, equal or different
outputs, perturbations), judge answers and acceptance verdicts go through every pure function the
checker and the host's wording use: validate_contract, contract_text, normalize, shows_found,
perturbations, sanity, verdict, judged_answers, labelled_verified, headline, feedback. Results must
be identical. Usage:

    python3 tests/rust_port/developer_checker_diff.py [--count N] [--seed S]

Exit 1 on any difference.
"""
import argparse
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import bridge  # noqa: E402
import developer_checker as dc  # noqa: E402

WORDS = ['7', '35', 'Totale', 'totale: 7', '3.12', '12', 'è', 'Straße', '', ' ', 'a,b', '-4', '+1,5', 'ΟΔΟΣ', 'x y']
NAMES = ['dati.txt', 'spese.csv', '../etc', '.hidden', 'a b.txt', 'ok-1.json', '']


def text(rng, lines=4):
    return '\n'.join(' '.join(rng.choice(WORDS) for _ in range(rng.randint(0, 3))) + (str(rng.randint(0, 120)) if rng.random() < 0.6 else '')
                     for _ in range(rng.randint(0, lines))) + rng.choice(['', '\n', '\r\n', '  \n\n'])


def raw_contract(rng):
    def given():
        return {'args': [rng.choice(NAMES + ['--x', '3']) for _ in range(rng.randint(0, 2))],
                'stdin': text(rng) if rng.random() < 0.6 else '',
                'files': [{'name': rng.choice(NAMES), 'text': text(rng)} for _ in range(rng.randint(0, 1))],
                'keys': rng.choice(['', '', 'R@1', 'a@2.5,b@3', 'bad keys'])}
    value = {'kind': rng.choice(dc.KINDS + ('other',)), 'command': rng.choice([[], ['python3', 'main.py'], ['{program}'], ['', 'x']]),
             'output': rng.choice(['', 'out.txt', 'build/img.png', '../x', '/abs']),
             'checks': [{'given': given(), 'sees': rng.choice(['il totale 7', 'un riepilogo', '', '  ', 'Totale 35']),
                         'shows': [rng.choice(WORDS) for _ in range(rng.randint(0, 3))]} for _ in range(rng.randint(0, 5))]}
    if rng.random() < 0.05:
        value = rng.choice([None, [], 'x', {'kind': 'cli'}])
    return value


def observations(rng, contract):
    rows = []
    outputs = [text(rng, 2) for _ in range(2)]
    for index, check in enumerate(contract['checks']):
        given = check['given']
        ran = rng.random() < 0.9
        row = {'origin': 'check', 'index': index, 'given': given, 'key': dc.input_key(given), 'ran': ran,
               'timed_out': ran and rng.random() < 0.05, 'observed': dc.normalize(rng.choice(outputs)) if ran else ''}
        if rng.random() < 0.5:
            row['text'] = row['observed'] + rng.choice(['', '\nTotale 7'])
        if not ran:
            row['why'] = rng.choice(['command_not_allowed', 'no_frames'])
        rows.append(row)
    if rows and rows[0]['ran']:
        for how, given in dc.perturbations(rows[0]['given'], {}):
            rows.append({'origin': 'perturbation', 'index': 0, 'how': how, 'given': given, 'key': dc.input_key(given),
                         'ran': True, 'timed_out': rng.random() < 0.05, 'observed': dc.normalize(rng.choice(outputs + ['']))})
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=3000)
    parser.add_argument('--seed', type=int, default=20261028)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    rust = bridge.shared()
    differences = 0
    calls = {}

    def check(name, params, want):
        nonlocal differences
        calls[name] = calls.get(name, 0) + 1
        got = rust.call(f'developer_checker.{name}', params)
        if json.loads(json.dumps(want)) != got:
            differences += 1
            if differences <= 20:
                print(name, json.dumps(params, ensure_ascii=False)[:400], '\n  python', json.dumps(want, ensure_ascii=False)[:600],
                      '\n  rust  ', json.dumps(got, ensure_ascii=False)[:600])

    for _ in range(args.count):
        value = raw_contract(rng)
        contract = dc.validate_contract(value)
        check('validate_contract', {'value': value}, contract)
        fragment, observed = rng.choice(WORDS), text(rng, 2)
        check('shows_found', {'fragment': fragment, 'observed': observed}, dc.shows_found(fragment, observed))
        check('normalize', {'text': observed}, dc.normalize(observed))
        if not contract:
            check('verdict', {'contract': None, 'observations': [], 'judged': {}, 'source_state': 's'},
                  dc.verdict(None, [], {}, 's'))
            continue
        check('contract_text', {'contract': contract}, dc.contract_text(contract))
        for check_ in contract['checks']:
            attachments = {'spese.csv': text(rng)} if rng.random() < 0.3 else {}
            given = dict(check_['given'], **({'attachment': 'spese.csv'} if attachments and rng.random() < 0.5 else {}))
            check('perturbations', {'given': given, 'attachments': attachments},
                  [[h, g] for h, g in dc.perturbations(given, attachments)])
        rows = observations(rng, contract)
        check('sanity', {'contract': contract, 'observations': rows}, [list(p) for p in dc.sanity(contract, rows)])
        answer = {'checks': [{'index': rng.randint(0, 4), 'matches': rng.random() < 0.7,
                              'quote': rng.choice(['', 'Totale', 'x', 'riepilogo completo'] + [r['observed'][:6] for r in rows])}
                             for _ in range(rng.randint(0, 4))]}
        check('judged_answers', {'value': answer, 'observations': rows}, dc.judged_answers(answer, rows))
        judged = dc.judged_answers(answer, rows)
        result = dc.verdict(contract, rows, judged, 'state')
        check('verdict', {'contract': contract, 'observations': rows, 'judged': {str(k): v for k, v in judged.items()},
                          'source_state': 'state'}, result)
        concerns = rng.choice([None, '', 'Not delivered. Verified problems:\n- totals  wrong', 'x.'])
        check('headline', {'verification': 'build e test superati', 'concerns': concerns, 'acceptance': result},
              dc.headline('build e test superati', concerns, result))
        job = {'ok': rng.random() < 0.9, 'review_concerns': concerns, 'acceptance': result}
        check('labelled_verified', {'result': job}, dc.labelled_verified(job))
        if result['state'] == 'reserved':
            result['observed'] = [{'origin': r['origin'], 'index': r['index'], 'observed': r['observed'][:300]} for r in rows]
            check('feedback', {'result': result}, dc.feedback(result))
    print(json.dumps({'differences': differences, 'calls': calls}))
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
