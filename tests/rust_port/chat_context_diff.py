"""Differential: chat_context.apply_chat_context in Python vs Rust: the psql command line and the
SQL bytes on stdin for both context profiles (8192, 32768), a failing psql (SystemExit with the
last 500 characters of stderr, invalid UTF-8 included). `subprocess.run` is replaced on both
sides by the same recorder: nothing runs docker.

    EARENDEL_CORE_BRIDGE=… <app python3.12> -B tests/rust_port/chat_context_diff.py
"""
import importlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import types

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import bridge  # noqa: E402

_spec = importlib.util.spec_from_file_location('rust_port_host_resident', HERE / 'specs' / 'resident_model.py')
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)


def main():
    cases = diffs = 0
    for profile in ('8192', '32768'):
        os.environ['EARENDEL_NUM_CTX'] = profile
        sys.modules.pop('chat_context', None)
        chat_context = importlib.import_module('chat_context')
        for returncode, stderr in ((0, b''), (1, ('é' * 400 + 'ERROR: x' * 30).encode()), (2, b'\xff\xfe bad')):
            seen = {}

            def run(argv, input=None, capture_output=False, timeout=None, _side=None):
                seen.setdefault(_side, []).append((list(argv), input, capture_output))
                return types.SimpleNamespace(returncode=returncode, stdout=b'', stderr=stderr)

            def outcome(call):
                try:
                    call()
                    return ('ok',)
                except BaseException as error:  # noqa: BLE001 - SystemExit compared too
                    return ('raise', type(error).__name__, str(error) if not isinstance(error, UnicodeError) else '')

            real = subprocess.run
            subprocess.run = lambda *a, **k: run(*a, **k, _side='py')
            try:
                expected = outcome(chat_context.apply_chat_context)
            finally:
                subprocess.run = real
            subprocess.run = lambda *a, **k: run(*a, **k, _side='rs')
            try:
                over = {}
                host.stdlib_seams(over, ('run',))
                state = {k: getattr(chat_context, k) for k in ('CHAT_NUM_CTX', 'COMPACT_AT', 'COMPACT_CAP', 'CHAT_MODELS',
                                                               'SUMMARY_PROMPT', 'MODEL_NUM_CTX')}
                got = outcome(lambda: host.result(bridge.shared().call('chat_context.apply_chat_context',
                                                                      {'_over': over}, state)))
            finally:
                subprocess.run = real
            if got[:2] == ('raise', 'RuntimeError') and expected[:2] == ('raise', 'UnicodeDecodeError'):
                pass  # never: kept explicit so a mismatch shows below
            cases += 1
            if expected[:2] != got[:2] or expected[2:] != got[2:] or seen.get('py') != seen.get('rs'):
                diffs += 1
                print('DIFF', profile, returncode, expected, got, (seen.get('py') or [[None]])[0][0])
    print(f'chat_context: {cases} cases, {diffs} differences ({sys.version.split()[0]})')
    return 1 if diffs else 0


if __name__ == '__main__':
    sys.exit(main())
