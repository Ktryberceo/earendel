"""Differential test of rea_intent (Python) against its Rust port, on the regex corpus.

Each text of regex_diff.corpus() runs alone and behind the documented static-analysis prefix and
project id. Usage: python3 tests/rust_port/rea_intent_diff.py [--limit N]
"""
import argparse
import sys

from frontend_prototype_diff import corpus, report, run_cases


def cases(texts):
    import rea_intent as rea
    for text in texts:
        for request in (text, 'Analizza staticamente il progetto progetto-0123456789ab: ' + text,
                        '1. Explain statically project ' + text):
            for body in ({'messages': [{'role': 'user', 'content': request}]},
                         {'user_message': {'content': [{'type': 'text', 'text': request}, {'type': None, 'text': 'x'}]}},
                         {'user_message': {'role': 'assistant', 'content': request}}):
                yield '_rea_current', rea._rea_current, {'body': body}
                yield 'rea_request', rea.rea_request, {'body': body}
        yield '_rea_text', rea._rea_text, {'value': [{'text': text}, {'type': 'image', 'text': 'x'}]}
        yield '_rea_unquoted', rea._rea_unquoted, {'text': text}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()
    return report(*run_cases('rea_intent', cases(corpus(args.limit))))


if __name__ == '__main__':
    sys.exit(main())
