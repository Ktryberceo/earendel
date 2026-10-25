"""Run unchanged Python test modules with developer_runtime in Rust.

    cd tests && EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \
        python3 -B rust_port/runtime/run_tests.py [--jobs] [--port <spec> ...] test_developer_runtime ...

Installs the developer_runtime proxies (runtime/runtime_glue.py: every function and LiveView); with
--jobs also the Rust developer job (jobs/proxy.py), with --workspace the Rust Workspace
(sandbox/rust_workspace.py, needs EARENDEL_SANDBOX_HELPER), with --sessions developer_sessions and
with --rea rea_contract/rea_job/ReaJob in Rust (the parallel ports, through their own glue);
`--port` adds shim specs of other modules.
`--count` prints how often each Rust entry point was called (a function with 0 calls is not
proven by these modules).
"""
import argparse
import importlib
import importlib.util
import os
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, HERE.parent, HERE.parent / 'jobs', ROOT / 'scripts', ROOT / 'tests'):
    sys.path.insert(0, str(path))
import shim  # noqa: E402
import runtime_glue as glue  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', action='append', default=[])
    parser.add_argument('--jobs', action='store_true')
    parser.add_argument('--workspace', action='store_true', help='developer_workspace.Workspace = RustWorkspace')
    parser.add_argument('--sessions', action='store_true', help='developer_sessions in Rust (sessions/sessions_proxy.py)')
    parser.add_argument('--rea', action='store_true', help='rea_contract, rea_job and ReaJob in Rust (rea/glue.py)')
    parser.add_argument('--count', action='store_true')
    parser.add_argument('-v', '--verbose', action='store_true')
    parser.add_argument('-k', dest='pattern', action='append', default=None)
    parser.add_argument('tests', nargs='+')
    args = parser.parse_args()
    if os.environ.get('RUST_PORT_WATCHDOG'):
        import faulthandler
        faulthandler.dump_traceback_later(float(os.environ['RUST_PORT_WATCHDOG']), exit=True)
    replaced = {}
    if args.workspace:
        sys.path.insert(0, str(HERE.parent / 'sandbox'))
        import developer_workspace
        from rust_workspace import RustWorkspace
        developer_workspace.Workspace = RustWorkspace
    if args.jobs:
        import proxy as jobs  # tests/rust_port/jobs/proxy.py
        replaced.update(jobs.install())
    ports = list(args.port)
    if args.sessions:
        sys.path.insert(0, str(HERE.parent / 'sessions'))
        import sessions_proxy
        ports.append('developer_sessions')
    if args.rea:
        ports += ['rea_contract', 'rea_job']
    if ports:
        replaced.update(shim.install(ports))
    if args.sessions:
        replaced.update(sessions_proxy.install())
    if args.rea:
        spec = importlib.util.spec_from_file_location('rea_glue', HERE.parent / 'rea' / 'glue.py')
        rea_glue = sys.modules.get('glue') or importlib.util.module_from_spec(spec)
        if 'glue' not in sys.modules:
            spec.loader.exec_module(rea_glue)
        replaced.update(rea_glue.install())
    replaced.update(glue.install())
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    if args.pattern:
        loader.testNamePatterns = [f'*{p}*' for p in args.pattern]
    for name in args.tests:
        module = importlib.import_module(name)
        shim.rebind(replaced)
        suite.addTests(loader.loadTestsFromModule(module))
    shim.rebind(replaced)
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    if args.count:
        import bridge
        native = bridge.shared().call('developer_runtime._native_counts', {})
        names = glue.FUNCTIONS + ['_notify', '_observe_progress', '_finish_owned_cleanup'] + \
            [f'LiveView.{m}' for m in ('sink', 'schedule', 'flush', 'render', 'close')]
        print('  proxy  native  function (proxy: called from Python; native: its Rust body ran, any caller)')
        for name in names:
            print(f'{glue.CALLS[name]:7d} {native.get(name, 0):7d}  developer_runtime.{name}')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
