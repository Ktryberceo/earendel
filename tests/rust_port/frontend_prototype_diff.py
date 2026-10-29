"""Differential test of frontend_prototype (Python) against its Rust port, on the regex corpus.

Every function of specs/frontend_prototype.py runs on every text of regex_diff.corpus() (all
string literals of tests/*.py and bench/routing/*.json, plus variants), placed where the function
reads it: a body, a documented brief, a spec field, raw JSON. Results, or the exception type and
message, must be identical. Usage:

    python3 tests/rust_port/frontend_prototype_diff.py [--limit N]

`run_cases` is shared with file_contract_diff.py and rea_intent_diff.py. Exit 1 on a difference.
"""
import argparse
import collections
import copy
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import bridge  # noqa: E402
from regex_diff import corpus  # noqa: E402

_spec = importlib.util.spec_from_file_location('rust_port_intent_codec', HERE / 'specs' / 'frontend_prototype.py')
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)


def _outcome(call):
    try:
        return ('ok', call())
    except Exception as error:  # noqa: BLE001 - the exception is the compared outcome
        return ('raise', type(error).__name__, str(error) if isinstance(error, ValueError)
                and not isinstance(error, UnicodeError) else '')


def rust(module, name, params, convert=None):
    params = dict(params)
    codec.encode_params(None, params)
    result = bridge.shared().call(f'{module}.{name}', params, {})
    return convert(result) if convert else codec.decode(result)


def run_cases(module, cases, rust_convert=None):
    """cases: iterable of (function name, python callable, params dict). Returns differences."""
    calls, differences = collections.Counter(), []
    rust_convert = rust_convert or {}
    for name, function, params in cases:
        calls[name] += 1
        expected = _outcome(lambda: function(**copy.deepcopy(params)))
        actual = _outcome(lambda: rust(module, name, params, rust_convert.get(name)))
        if expected != actual:
            differences.append((name, params, expected, actual))
    return calls, differences


def report(calls, differences):
    for name in sorted(calls):
        print(f'{calls[name]:8d}  {name}')
    for name, params, expected, actual in differences[:20]:
        print('DIFF', name, repr(params)[:300], '\n  python:', repr(expected)[:300], '\n  rust:  ', repr(actual)[:300])
    print(f'{len(differences)} differences')
    return 1 if differences else 0


def bodies(text):
    yield {'messages': [{'role': 'user', 'content': text}]}
    yield {'user_message': {'content': [{'type': 'text', 'text': text}, {'type': 'image'}]}}


def spec(layout, text):
    items = {'catalog': [{'title': text, 'description': 'Descrizione', 'tag': 'Attrezzi'},
                         {'title': 'Martello', 'description': text, 'tag': text[:40]}],
             'form': [{'label': text, 'type': 'email', 'required': True}, {'label': 'Note', 'type': 'textarea', 'required': False}],
             'faq': [{'question': text, 'answer': text}]}[layout]
    return {'version': 1, 'title': text, 'description': text, 'layout': layout, 'accent': 'rose', 'items': items}


def cases(texts):
    import frontend_prototype as fp
    for text in texts:
        brief_request = 'Crea un prototipo frontend chiamato demo.html con questo brief:\n```text\n' + text + '\n```'
        for body in [*bodies(text), *bodies(brief_request)]:
            yield '_fp_current_text', fp._fp_current_text, {'body': body}
            yield 'frontend_prototype', fp.frontend_prototype, {'body': body}
        yield '_fp_text', fp._fp_text, {'value': [{'text': text}, {}, {'text': None}, 'x']}
        yield '_fp_valid_text', fp._fp_valid_text, {'value': text, 'maximum': 120, 'allow_empty': False}
        yield '_fp_escape', fp._fp_escape, {'value': text}
        yield '_fp_canonical', fp._fp_canonical, {'value': {'z': text, 'a': [text, 1, True, None]}}
        yield '_fp_json', fp._fp_json, {'content': text}
        yield '_fp_keys', fp._fp_keys, {'value': {text: 1}, 'expected': ['title']}
        yield '_fp_requested_title', fp._fp_requested_title, {'brief': text}
        yield '_fp_declared_categories', fp._fp_declared_categories, {'brief': text}
        contract = fp.frontend_prototype({'messages': [{'role': 'user', 'content': brief_request}]})
        yield '_fp_binding', fp._fp_binding, {'contract': contract}
        for layout in ('catalog', 'form', 'faq'):
            value = spec(layout, text)
            yield 'validate_spec', fp.validate_spec, {'content': value}
            yield '_fp_workspace', fp._fp_workspace, {'spec': value}
            if contract.get('brief'):
                yield 'render_prototype', fp.render_prototype, {'content': value, 'contract': contract}
                try:
                    payload = fp.render_prototype(value, contract)
                except ValueError:
                    payload = text.encode('utf-8', 'surrogatepass')
                yield 'verify_prototype', fp.verify_prototype, {'payload': payload, 'contract': contract}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()
    return report(*run_cases('frontend_prototype', cases(corpus(args.limit)),
                             {'_fp_declared_categories': codec.SPEC['results']['_fp_declared_categories']}))


if __name__ == '__main__':
    sys.exit(main())
