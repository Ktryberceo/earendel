"""Run unchanged test modules with rea_contract and rea_job in Rust (functions and the ReaJob class).

    cd tests && python3 -B rust_port/rea/run_tests.py [--count] test_rea_job test_rea_generation_options ...

Like shim.py, plus glue.install(): rea_job.ReaJob becomes the Rust job's proxy class, and every
module that imported a replaced name gets the proxy.
"""
import argparse
import importlib
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parents[1]), str(HERE.parents[2] / 'scripts')]
import shim  # noqa: E402
from ported import PORTED  # noqa: E402
import glue  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', action='store_true')
    parser.add_argument('-v', '--verbose', action='store_true')
    parser.add_argument('--port', action='append', default=None)
    parser.add_argument('tests', nargs='+')
    args = parser.parse_args()
    ports = args.port or ['rea_contract', 'rea_job']
    replaced = shim.install(ports)
    replaced.update(glue.install())
    suite = unittest.TestSuite()
    for name in args.tests:
        module = importlib.import_module(name)
        shim.rebind(replaced)
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
    shim.rebind(replaced)
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    if args.count:
        for name in sorted({f'{m}.{f}' for m in ports for f in PORTED[m]['functions']}):
            print(f'{shim.CALLS[name]:7d}  {name}')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
