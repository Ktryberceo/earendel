"""Differential test of the delivery text (S4, 2026-10-28): developer_runtime.delivery_text and
developer_tools._example and example_from, and developer_runtime.shell_path, Python against the Rust port, over every combination of project kind,
verification, reservations, Desktop copy and example run. Exit 1 on any difference.

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge python3 -B tests/rust_port/delivery_text_diff.py
"""
import asyncio
import itertools
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
for path in (HERE / 'runtime', HERE, HERE / 'jobs', HERE.parents[1] / 'scripts'):
    sys.path.insert(0, str(path))
import developer_runtime  # noqa: E402
import developer_tools  # noqa: E402

import runtime_glue  # noqa: E402
import proxy  # noqa: E402

CONTRACTS = [{'runtime': runtime, 'needs_launch': launch, **({'role': role} if role else {})}
             for runtime in ('rust', 'python', 'node', None) for launch in (False, True)
             for role in (None, 'backend', 'frontend', 'development')]
VERIFICATIONS = ['build e test superati', 'controlli sui sorgenti e test superati']
CONCERNS = [None, '', 'Not delivered. Verified problems:  0 BPM   prints inf.', 'x' * 900]
DESKTOPS = [None, '', 'orto']
DIRS = [None, '', '~/Library/Application\\ Support/Earendel/Projects/a/b']
ACCEPTANCES = [None, {'state': 'observed_pass', 'reason': None, 'detail': ''},
               {'state': 'reserved', 'reason': 'input_ignored', 'detail': 'same output for 3 inputs'}]
PATHS = ['/Users/p/Library/Application Support/Earendel/Projects/a/b', '/Users/p', '/Users/px/a b', "/tmp/x'y$z",
         '/Users/p/è ok/(1)', '', '/Users/p/', 'relative/dir']
HOMES = ['/Users/p', '/Users/p/', '', '/']
EXAMPLES = [None, {}, {'command': 'build/app 120', 'output': '500.00'}, {'command': 'build/app  `rm`', 'output': 'a `b`\tc'},
            {'command': 'python3 main.py 60', 'output': ''}, {'command': 'node app.mjs', 'output': 'ok'}, 'not a dict']
COMMANDS = ['build/app 120', './build/app 1 2', 'build/app', 'build/apple 3', 'python3 main.py 60', 'python main.py',
            'node app.mjs x', 'node app.ts', 'ls build', 'build/app 1 | head', 'build/app $HOME', 'build/app ' + 'x' * 130,
            '  build/app   7  ', '', None, 7]
RESULTS = [{'ok': True, 'exit_code': 0, 'stdout': '\n500.00\nmore\n'}, {'ok': True, 'exit_code': 0, 'stdout': '  \n'},
           {'ok': True, 'exit_code': 0, 'stdout': 'y' * 200}, {'ok': True, 'exit_code': 1, 'stdout': '1'},
           {'ok': False, 'exit_code': 0, 'stdout': '1'}, {'ok': True, 'exit_code': 0}, {'ok': True, 'exit_code': 0, 'stdout': None}]


def outcome(function, *args):
    try:
        return ('ok', function(*args))
    except Exception as error:  # noqa: BLE001 - the error class is part of the comparison
        return ('raise', type(error).__name__)


async def main():
    runtime_glue.install()
    proxy.install()
    # rebind() points every reference to the originals at the proxies: take Python from the proxy.
    rust_delivery, rust_example = developer_runtime.delivery_text, developer_tools._example
    rust_from, rust_path = developer_tools.example_from, developer_runtime.shell_path
    PY_DELIVERY, PY_EXAMPLE = rust_delivery.__wrapped_python__, rust_example.__wrapped_python__
    PY_FROM, PY_PATH = rust_from.__wrapped_python__, rust_path.__wrapped_python__
    assert PY_DELIVERY is not rust_delivery and PY_EXAMPLE is not rust_example
    assert PY_FROM is not rust_from and PY_PATH is not rust_path
    cases = differences = 0
    for args in itertools.product(CONTRACTS, VERIFICATIONS, CONCERNS, DESKTOPS, EXAMPLES, DIRS, ACCEPTANCES):
        cases += 1
        python, rust = outcome(PY_DELIVERY, *args), outcome(rust_delivery, *args)
        if python != rust:
            differences += 1
            if differences <= 5:
                print('DIFF delivery_text', args, '\n  python:', python, '\n  rust:  ', rust)
    for name, command, stdin, result in itertools.product(('run_command', 'run_check'), COMMANDS, (None, '', '5'), RESULTS):
        arguments = {'command': command, **({'stdin': stdin} if stdin is not None else {})}
        cases += 1
        python, rust = outcome(PY_EXAMPLE, name, arguments, result), outcome(rust_example, name, arguments, result)
        if python != rust:
            differences += 1
            if differences <= 5:
                print('DIFF _example', name, arguments, result, '\n  python:', python, '\n  rust:  ', rust)
    rows = [{'phase': 'command', 'program': 'build/app', 'ok': ok, 'exit_code': code, 'command': command,
             'with_stdin': stdin, 'stdout_head': out}
            for ok, code, command, stdin, out in itertools.product((True, False), (0, 1), COMMANDS[:9] + ['build/app 7'],
                                                                   (False, True), ('500.00\n', '', '  \nx'))]
    histories = [[], [{'phase': 'check'}], rows[:7], rows[7:30], rows, list(reversed(rows)), [{'phase': 'command'}], 'x']
    for history in histories:
        cases += 1
        if outcome(PY_FROM, history) != outcome(rust_from, history):
            differences += 1
            print('DIFF example_from', str(history)[:200])
    for path, home in itertools.product(PATHS, HOMES):
        cases += 1
        python, rust = outcome(PY_PATH, path, home), outcome(rust_path, path, home)
        if python != rust:
            differences += 1
            print('DIFF shell_path', path, home, python, rust)
    print(f'delivery_text, _example, example_from and shell_path: {cases} cases, {differences} differences')
    return 1 if differences else 0

sys.exit(asyncio.run(main()))
