"""Run unchanged Python test modules with pin-chat-models' plug-in builders served by Rust.

    cd tests && EARENDEL_AGENT_OFF=1 PYTHONDONTWRITEBYTECODE=1 HOME=<scratch>/home \
        EARENDEL_SETUP=<target>/debug/earendel-setup python3 rust_port/setup/shim_setup.py \
        test_first_launch test_reasoning test_chat_agent ...

Every time any code (a test module, a test function, `task_loop.skill_readiness`) executes
`scripts/pin-chat-models.py` as a module, its `budget_source`, `file_tool_source` and
`model_body` are replaced by proxies that run `earendel-setup plugin-source …` with that module's
current `CHAT_NUM_CTX`/`COMPACT_AT` and its scripts folder, and return what Rust printed. The
earendel-core bridge is not involved (the setup crate is not wired into it yet); a proxy whose
Rust call fails raises, never falls back to Python. `--count` prints the calls per function.
"""
import collections
from importlib.machinery import SourceFileLoader
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
SETUP = os.environ['EARENDEL_SETUP']
CALLS = collections.Counter()


def _rust(module, args):
    env = dict(os.environ, EARENDEL_SCRIPTS_DIR=str(Path(module.__file__).resolve().parent))
    done = subprocess.run([SETUP, 'plugin-source', *args, '--num-ctx', str(module.CHAT_NUM_CTX),
                           '--compact-at', str(module.COMPACT_AT)], env=env, capture_output=True)
    if done.returncode != 0:
        raise RuntimeError(f'earendel-setup plugin-source {args[0]} failed: {done.stderr.decode()[-500:]}')
    return done.stdout.decode('utf-8')


def install(module):
    def budget_source():
        CALLS['pin_chat_models.budget_source'] += 1
        return _rust(module, ['budget'])

    def file_tool_source():
        CALLS['pin_chat_models.file_tool_source'] += 1
        return _rust(module, ['file-tool'])

    def model_body(model_id, active, with_files):
        CALLS['pin_chat_models.model_body'] += 1
        return json.loads(_rust(module, ['model-body', json.dumps(model_id), json.dumps(bool(active)), json.dumps(bool(with_files))]))

    module.budget_source = budget_source
    module.file_tool_source = file_tool_source
    module.model_body = model_body


_exec_module = SourceFileLoader.exec_module


def exec_module(self, module):
    _exec_module(self, module)
    if str(getattr(module, '__file__', '')).endswith('pin-chat-models.py'):
        install(module)


SourceFileLoader.exec_module = exec_module


def main(argv):
    count = '--count' in argv
    names = [a for a in argv if not a.startswith('--')]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if count:
        for name in ('pin_chat_models.budget_source', 'pin_chat_models.file_tool_source', 'pin_chat_models.model_body'):
            print(f'{name}: {CALLS[name]} calls')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
