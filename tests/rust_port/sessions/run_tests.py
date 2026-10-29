"""Run unchanged Python test modules with developer_sessions (and developer_agents) in Rust.

    cd tests && EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \
        python3 -B rust_port/sessions/run_tests.py [--agents] [--port <spec> ...] test_developer_sessions ...

Installs `ProjectSessions` (sessions/sessions_proxy.py) and the shim spec of `handle_control`
(specs/developer_sessions.py); with --agents also the developer job proxies
(jobs/proxy.py) and the developer_agents proxies (sessions/agents_proxy.py). `--port` adds
further shim specs. `--count` prints how often each Rust entry point was called.
"""
import argparse
import importlib
import os
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, HERE.parent, HERE.parent / 'jobs', ROOT / 'scripts', ROOT / 'tests'):
    sys.path.insert(0, str(path))
import shim  # noqa: E402
import sessions_proxy  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', action='append', default=[])
    parser.add_argument('--agents', action='store_true')
    parser.add_argument('--count', action='store_true')
    parser.add_argument('-k', dest='pattern', action='append', default=None)
    parser.add_argument('tests', nargs='+')
    args = parser.parse_args()
    if os.environ.get('RUST_PORT_WATCHDOG'):
        import faulthandler
        faulthandler.dump_traceback_later(float(os.environ['RUST_PORT_WATCHDOG']), exit=True)
    replaced = {}
    agents = None
    if args.agents:
        import proxy as jobs  # tests/rust_port/jobs/proxy.py
        replaced.update(jobs.install())
        job_calls = jobs.CALLS
        import agents_proxy
        agents = agents_proxy
        replaced.update(shim.install(['developer_agents']))
        replaced.update(agents_proxy.install())
    replaced.update(shim.install(['developer_sessions', *args.port]))
    replaced.update(sessions_proxy.install())
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    if args.pattern:
        loader.testNamePatterns = [f'*{p}*' for p in args.pattern]
    for name in args.tests:
        module = importlib.import_module(name)
        shim.rebind(replaced)
        suite.addTests(loader.loadTestsFromModule(module))
    shim.rebind(replaced)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if args.count:
        for name, n in sorted(sessions_proxy.CALLS.items()):
            print(f'{n:7d}  ProjectSessions.{name}')
        for name, n in sorted(shim.CALLS.items()):
            print(f'{n:7d}  {name}')
        if agents is not None:
            for name, n in sorted(agents.CALLS.items()):
                print(f'{n:7d}  developer_agents.{name}')
            for name, n in sorted(job_calls.items()):
                print(f'{n:7d}  ExternalAgentJob/Job.{name}')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
