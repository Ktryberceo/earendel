"""Differential test of reasoning: Python vs Rust on the corpus (regex_diff) in many body and
turn shapes. Every ported function is called directly; mutated bodies and turns are compared too.
Exit 1 on any difference.
"""
import copy
import random
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'specs'))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import bridge  # noqa: E402
import developer_intent  # noqa: E402
import reasoning  # noqa: E402
from regex_diff import corpus  # noqa: E402
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location('codec', HERE / 'specs' / 'frontend_prototype.py')
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)


def decision(d):
    return {'kind': d.kind, 'verified': d.verified, 'expression': d.expression, 'think': d.think, 'limit_s': d.limit_s}


def rust_decision(v):
    return {'kind': v['kind'], 'verified': v['verified'], 'expression': v['expression'],
            'think': reasoning.THINK[v['kind']], 'limit_s': reasoning.LIMIT_S[v['kind']]}


def main():
    rng = random.Random(20261025)
    texts = corpus(0)
    rust = bridge.Bridge()
    counts, differences = {}, 0

    def call(name, params):
        params = dict(params)
        params['_routes'] = {}
        codec.encode_params(None, params)
        return codec.decode(rust.call(f'reasoning.{name}', params, {}))

    def check(name, expected, got, case):
        nonlocal differences
        counts[name] = counts.get(name, 0) + 1
        if expected != got:
            differences += 1
            if differences <= 10:
                print('DIFF', name, repr(case)[:240], '\n  py', repr(expected)[:300], '\n  rs', repr(got)[:300])

    developer_intent.clear_routes()
    for text in texts:
        has = rng.random() < 0.3
        routed = rng.random() < 0.2
        check('choose', decision(reasoning.choose(text, has_files=has, routed=routed)),
              rust_decision(call('choose', {'text': text, 'has_files': has, 'routed': routed})), text)
        answer = rng.choice([text, '24', '48', 'Il valore è 391.', '', '-0', '1.0E+2', text[:20]])
        check('model_answer_passes', reasoning.model_answer_passes(text, answer, has_files=has),
              call('model_answer_passes', {'user_text': text, 'answer': answer, 'has_files': has}), (text, answer))
        content = rng.choice([text, [{'type': 'text', 'text': text}], [text, {'type': 'input_text', 'text': 5}],
                              [{'type': 'image', 'text': text}], None, {'text': text}])
        check('_text_of', reasoning._text_of(content), call('_text_of', {'content': content}), content)
        shapes = [{'messages': [{'role': 'system', 'content': 'Sei Arc.'}, {'role': 'user', 'content': text}]},
                  {'user_message': text, 'messages': [{'role': 'user', 'content': 'prima'}]},
                  {'user_message': {'content': [{'type': 'text', 'text': text}], 'files': [{'type': 'file'}]},
                   'messages': []},
                  {'messages': [{'role': 'user', 'content': text}], 'files': [{'type': 'file', 'id': 'x'}],
                   'features': {'web_search': True}, 'tools': [1], 'options': {'temperature': 0.5}},
                  {'metadata': {'files': [{'type': 'file'}]}, 'messages': [{'role': 'user', 'content': text},
                                                                          'not a dict']}]
        body = copy.deepcopy(rng.choice(shapes))
        check('latest_user_text', reasoning.latest_user_text(body), call('latest_user_text', {'body': body}), body)
        check('has_files', reasoning.has_files(body), call('has_files', {'body': body}), body)
        py_body = copy.deepcopy(body)
        try:
            expected = (decision(reasoning.apply_request(py_body)), py_body)
        except Exception as error:  # noqa: BLE001 - the same exception must come from Rust
            expected = (type(error).__name__, str(error))
        rs_body = copy.deepcopy(body)
        try:
            result = call('apply_request', {'body': rs_body})
            got = (rust_decision(result['result']), result['body'])
        except Exception as error:  # noqa: BLE001
            got = (type(error).__name__, str(error))
        check('apply_request', expected, got, body)
        py_body = copy.deepcopy(body)
        reasoning._ensure_system(py_body, text)
        check('_ensure_system', py_body, call('_ensure_system', {'body': copy.deepcopy(body), 'text': text})['body'], body)
        now = rng.choice([1000, 1000.5, 1044.9, 1045, 1200, 1700.25])
        turn = {'kind': rng.choice(['extraction', 'analysis', 'calculation', 'tool', 'developer', None]),
                'started_at': 1000, 'deadline': rng.choice([1045, 1120, None, 1600.5]),
                'shown_chars': rng.choice([0, 5, 400]), 'verified': rng.choice(['', '24', '391']),
                'file_contract': rng.choice([None, {'suffix': '.txt'}]), 'outcome': rng.choice(['', 'annullata']),
                'cancelled': rng.random() < 0.1, 'phase': rng.choice(['inoltro', 'annullata']),
                'error': rng.choice([None, '', 'boom']), 'thought_seen': rng.random() < 0.5,
                'shown': rng.choice([None, '', text, '```py\nx'])}
        if turn['deadline'] is None:
            del turn['deadline']
        prose = rng.choice([text, '', '24', '```\ncode', '  spazi  '])
        finished = rng.random() < 0.5
        py_turn = copy.deepcopy(turn)
        reasoning.extend(py_turn, prose, now)
        check('extend', py_turn, call('extend', {'turn': copy.deepcopy(turn), 'prose': prose, 'now': now})['turn'], turn)
        check('expired', reasoning.expired(turn, prose, now), call('expired', {'turn': turn, 'prose': prose, 'now': now}), turn)
        check('resolution', reasoning.resolution(turn, prose, finished, now),
              call('resolution', {'turn': turn, 'prose': prose, 'finished': finished, 'now': now}), (turn, prose))
        py_turn = {}
        expected = (decision(reasoning.attach_decision(py_turn, body, now)), py_turn)
        result = call('attach_decision', {'turn': {}, 'body': body, 'now': now})
        check('attach_decision', expected, (rust_decision(result['result']), result['turn']), body)
    rust.close()
    print(f'texts {len(texts)}, calls {counts}, differences {differences}')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
