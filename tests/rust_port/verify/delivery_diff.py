"""Differential: scripts/verify-delivery.py's main() in Python vs earendel_verify::delivery::run,
both driving the same fake `probe_live` (no sign-in, no chat service, no network).

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-verify-bridge HOME=<scratch>/home \\
        <python 3.12> -B tests/rust_port/verify/delivery_diff.py

Compared per scenario: the probe calls (prompts, message histories, web flag, wait), every printed
line, the JSONL bytes written (the `timestamp` field set to a placeholder) and the exit code; also
the CASES/HISTORY tables.
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import re
import sys
import tempfile
import types

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))
os.environ.setdefault('EARENDEL_AGENT_OFF', '1')
import bridge  # noqa: E402


class Probe:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.calls = []

    def answer(self, expected):
        r = self.rng.random()
        content = expected
        if r < 0.15:
            content = 'altro'
        elif r < 0.3:
            content = f'<think>pensiero</think> `{expected}.`'
        elif r < 0.4:
            content = expected.upper() + ' '
        result = {'content': content, 'total_s': round(self.rng.uniform(0.5, 9), 3), 'first_text_s': self.rng.choice([None, 0.4, 1])}
        if r > 0.95:
            result['done_event'] = self.rng.choice([0, None, ''])
        elif r > 0.05:
            result['done_event'] = True
        return result

    def sign_in(self):
        self.calls.append(['sign_in'])
        return 'fixture-token'

    def ask(self, token, prompt, web=True, wait=90):
        self.calls.append(['ask', token, prompt, web, wait])
        return self.answer(EXPECT.get(prompt, '?'))

    def ask_messages(self, token, messages, web=False, wait=420):
        self.calls.append(['ask_messages', token, messages, web, wait])
        return self.answer(EXPECT.get(messages[-1]['content'], '?'))

    def http(self, *args, **kwargs):
        return {}

    def delete_chat(self, *args):
        pass


EXPECT = {}


def load_script(probe):
    sys.modules['probe_live'] = probe
    spec = importlib.util.spec_from_file_location('verify_delivery_script', ROOT / 'scripts' / 'verify-delivery.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def normalize_output(text):
    return re.sub(r'"timestamp": [0-9.e+]+', '"timestamp": <float>', text)


def main():
    script = load_script(types.SimpleNamespace())
    for _, prompt, expected in script.CASES:
        EXPECT[prompt] = expected
    for _, _, question, expected in script.HISTORY:
        EXPECT[question] = expected
    tables = bridge.shared().call('portable_verification.delivery_tables', {}, {})['result']
    differences = 0
    if tables != {'cases': [list(c) for c in script.CASES], 'history': [[a, list(f), q, e] for a, f, q, e in script.HISTORY]}:
        differences += 1
        print('DIFF tables')
    runs = 0
    for seed in range(40):
        phase = ['quick', 'history', 'all'][seed % 3]
        rounds = 1 + seed % 2
        sides = {}
        for side in ('python', 'rust'):
            probe = Probe(seed)
            with tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / 'nested' / 'acceptance.jsonl'
                if side == 'python':
                    module = load_script(probe)
                    printed = io.StringIO()
                    argv = sys.argv
                    sys.argv = ['verify-delivery.py', '--output', str(output), '--phase', phase, '--rounds', str(rounds)]
                    try:
                        with contextlib.redirect_stdout(printed):
                            try:
                                code = module.main()
                            except Exception as error:  # noqa: BLE001
                                code = type(error).__name__
                    finally:
                        sys.argv = argv
                    lines = printed.getvalue().splitlines()
                else:
                    value = bridge.shared().call('portable_verification.delivery_run',
                                                 {'output': str(output), 'phase': phase, 'rounds': rounds, '_probe': probe}, {})
                    if 'raise' in value:
                        code, lines = value['raise']['kind'], value.get('printed', [])
                    else:
                        code, lines = value['result']['code'], value['result']['printed']
                written = normalize_output(output.read_text()) if output.exists() else None
            sides[side] = {'code': code, 'lines': lines, 'written': written, 'calls': probe.calls}
        runs += 1
        if sides['python'] != sides['rust']:
            differences += 1
            print('DIFF seed', seed)
            for key in sides['python']:
                if sides['python'][key] != sides['rust'][key]:
                    print('  ', key, '\n    python:', str(sides['python'][key])[:500], '\n    rust:  ', str(sides['rust'][key])[:500])
    print(f'{runs} runs (+ tables), {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
