"""Differential test of the delivery text (S4, 2026-10-28): developer_runtime.delivery_text and
developer_tools._example, Python against the Rust port, over every combination of project kind,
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
    PY_DELIVERY, PY_EXAMPLE = rust_delivery.__wrapped_python__, rust_example.__wrapped_python__
    assert PY_DELIVERY is not rust_delivery and PY_EXAMPLE is not rust_example
    cases = differences = 0
    for args in itertools.product(CONTRACTS, VERIFICATIONS, CONCERNS, DESKTOPS, EXAMPLES):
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
    print(f'delivery_text and _example: {cases} cases, {differences} differences')
    return 1 if differences else 0

sys.exit(asyncio.run(main()))
