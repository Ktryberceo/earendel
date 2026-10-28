"""Differential test of developer_intent: Python vs Rust on every corpus text (regex_diff corpus).

For each text: developer_request on {user_message: text} without routes, with a model route per
runtime (graphical/desktop variants), as a follow-up of each earlier text, plus the public
predicates. Exit 1 on any difference.
"""
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import bridge  # noqa: E402
import developer_intent as di  # noqa: E402
from regex_diff import corpus  # noqa: E402


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def main():
    texts = corpus(0)
    rust = bridge.Bridge()
    cases = differences = 0

    def same(name, params, state=None, python=None):
        nonlocal cases, differences
        cases += 1
        expected = python()
        got = rust.call(f'developer_intent.{name}', params, state or {'_ROUTES': {}})
        if expected != got:
            differences += 1
            if differences <= 10:
                print('DIFF', name, repr(params)[:200], '\n  py', repr(expected)[:300], '\n  rs', repr(got)[:300])

    previous = ''
    for text in texts:
        di.clear_routes()
        body = {'user_message': text}
        same('developer_request', {'body': body, 'use_routes': True}, python=lambda: di.developer_request(body))
        same('migration_requested', {'text': text}, python=lambda: di.migration_requested(text))
        same('source_verification_requested', {'text': text}, python=lambda: di.source_verification_requested(text))
        same('_selection_intent', {'text': text}, python=lambda: di._selection_intent(text))
        for runtime, graphical, desktop in (('rust', True, True), ('python', False, False), ('node', False, True), (None, False, False),
                                             (None, True, False)):
            route = {'route': 'develop', 'runtime': runtime, 'graphical': graphical, 'desktop': desktop,
                     'source': 'model', 'text_sha256': sha(text)}
            routed = {'user_message': text, 'earendel_route': route}
            same('developer_request', {'body': routed, 'use_routes': True}, python=lambda: di.developer_request(routed))
        # follow-up of the previous text, keyword and remembered-route variants
        chain = {'messages': [{'role': 'user', 'content': previous}, {'role': 'assistant', 'content': 'ok'},
                              {'role': 'user', 'content': text}]}
        same('developer_request', {'body': chain, 'use_routes': True}, python=lambda: di.developer_request(chain))
        di.remember_route(previous, {'route': 'develop', 'runtime': 'python', 'graphical': False, 'desktop': False,
                                     'source': 'model', 'text_sha256': sha(previous)})
        state = {'_ROUTES': dict(di._ROUTES)}
        same('developer_request', {'body': chain, 'use_routes': True}, state, python=lambda: di.developer_request(chain))
        previous = text
    rust.close()
    print(f'texts {len(texts)}, cases {cases}, differences {differences}')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
