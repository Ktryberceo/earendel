"""Run unchanged Python test modules with the developer job replaced by the Rust job.

    cd tests && EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \
        python3 -B rust_port/jobs/run_tests.py [--port <shim spec> ...] test_developer_tools ...

developer_jobs.DeveloperJob, developer_tools.ToolLoopJob and developer_review_v2.ReviewV2Mixin
become proxies of host/crates/job (tests/rust_port/jobs/proxy.py), in every module that imported
them. `--port` additionally replaces module functions through shim.py specs (as shim.py does).
`--count` prints how often each Rust job method was called.
"""
import argparse
import importlib
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import proxy  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', action='append', default=[])
    parser.add_argument('--count', action='store_true')
    parser.add_argument('-k', dest='pattern', action='append', default=None)
    parser.add_argument('tests', nargs='+')
    args = parser.parse_args()
    replaced = {}
    if args.port:
        import shim
        replaced = shim.install(args.port)
    jobs = proxy.install()
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    if args.pattern:
        loader.testNamePatterns = [f'*{p}*' for p in args.pattern]
    for name in args.tests:
        module = importlib.import_module(name)
        proxy.rebind(jobs)
        if replaced:
            shim.rebind(replaced)
        suite.addTests(loader.loadTestsFromModule(module))
    proxy.rebind(jobs)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if args.count:
        for name, n in sorted(proxy.CALLS.items()):
            print(f'{n:7d}  Job.{name}')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
