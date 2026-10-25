"""Run every test module scripts/check.sh runs, unchanged, with every Rust port active at once.

    EARENDEL_BUILD=<host target>/release python3 -B tests/rust_port/run_all.py \\
        [--python <interpreter>] [--only python|rust] [--jobs N] [--out DIR] [module ...]

Each module runs in a fresh process twice: on plain Python (the baseline) and with all ports
installed (`install_all`): every shim spec in specs/ plus portable_verification (verify/run_shim.py),
the developer job classes (jobs/proxy.py), `ProjectSessions` and the external agents
(sessions/), `ReaJob`/`ReaAdapter` (rea/glue.py), developer_runtime with `LiveView`
(runtime/runtime_glue.py), `Workspace`/`FrontendPreview`/`OwnedAPI` on one Rust helper with the
Rust data store (preview/rust_preview.py), and pin-chat-models' plug-in builders
(setup/shim_setup.py). The install hooks are those modules' own; this file only orders them.

Conflicts between the per-module runners, and how they are resolved here:
- Workspace: the sandbox runner's `RustWorkspace` talks to `earendel-workspace-helper` (Rust data
  store), the preview runner's `RustPreviewWorkspace` to `earendel-preview-helper` (previews and
  API sessions, Python data store). Previews need their workspace in the same process, so the
  preview helper now links the Rust store too, and serves every workspace of this run.
- portable_verification was served by its own `earendel-verify-bridge`; `earendel-core-bridge`
  now dispatches it as well, so one bridge serves every port.
- Both `rea/glue.py` and runtime's `--rea` import the REA glue; it is loaded once, by path.

Binaries come from $EARENDEL_BUILD (default host/target/release); explicit EARENDEL_CORE_BRIDGE,
EARENDEL_PREVIEW_HELPER, EARENDEL_SETUP or EARENDEL_MIGRATE win. The migration runner must be
where the migration policy allows exec (inside the interpreter's home, see rust_workspace.py):
`<python's bin>/earendel-migrate` is used when it exists. Every run gets a scratch HOME in --out
(`scratch_home`: links to ~/.cargo and ~/.rustup, an empty .ssh); the summary records whether the
app's data folder in ~/Library/Application Support changed meanwhile (a running Earendel app
writes there too).

Output in --out: `<module>.<impl>.json` per run (outcomes, proxy call counts), `results.tsv`
(one row per test: python outcome, rust outcome, Rust requests the test made, first line of
the Rust failure) and
`summary.json`. Exit 1 when a test passes on Python and not with the ports.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import collections
import importlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import threading
import time
import traceback
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TESTS = ROOT / 'tests'
ROOT_MODULES = ('tests.test_developer_data',)  # check.sh runs this one from the repository root
ACCOUNT_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)
APP_SUPPORT = ACCOUNT_HOME / 'Library' / 'Application Support' / 'Earendel'
sys.path.insert(0, str(HERE / 'sandbox'))
import run_tests as sandbox_runs  # noqa: E402  (Recorder, first_line)


def check_modules():
    """The modules scripts/check.sh runs, in its order."""
    names = sorted(p.stem for p in TESTS.glob('test_*.py') if p.name != 'test_developer_data.py')
    return names + list(ROOT_MODULES)


def _load(name, path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def install_all():
    """Install every port; returns ({id(original): proxy}, {label: Counter of Rust calls})."""
    for path in (HERE / 'preview', HERE / 'runtime', HERE / 'sessions', HERE / 'jobs', HERE,
                 ROOT / 'scripts', TESTS):
        sys.path.insert(0, str(path))
    import shim
    verify = _load('run_shim', HERE / 'verify' / 'run_shim.py').spec  # registers portable_verification
    setup = _load('shim_setup', HERE / 'setup' / 'shim_setup.py')  # hooks pin-chat-models loads
    import developer_api
    import developer_preview
    import developer_workspace
    originals = (developer_workspace.Workspace, developer_workspace._LoopbackLease,
                 developer_preview.FrontendPreview, developer_api.OwnedAPI)
    import rust_preview
    rust_preview.install()
    replaced = {id(original): proxy for original, proxy in zip(originals, (
        rust_preview.RustPreviewWorkspace, rust_preview.RustLease, rust_preview.RustFrontendPreview,
        rust_preview.RustOwnedAPI))}
    import proxy as jobs  # jobs/proxy.py: before the shim specs and the agents (sessions runner order)
    replaced.update(jobs.install())
    replaced.update(shim.install(sorted(shim.PORTED)))
    import agents_proxy
    import sessions_proxy
    replaced.update(agents_proxy.install())
    replaced.update(sessions_proxy.install())
    rea = _load('glue', HERE / 'rea' / 'glue.py')
    replaced.update(rea.install())
    import runtime_glue
    replaced.update(runtime_glue.install())
    counters = {'shim': shim.CALLS, 'jobs': jobs.CALLS, 'sessions': sessions_proxy.CALLS,
                'agents': agents_proxy.CALLS, 'runtime': runtime_glue.CALLS, 'verify': verify.CALLS,
                'setup': setup.CALLS}
    return replaced, counters


LIVE_PORTS = (11434, 47321, 47322)  # the person's Ollama, task module and Open WebUI
LOOPBACK = ('127.0.0.1', 'localhost', '::1', '0.0.0.0', '::', '')


def block_live_ports():
    """No test of either run may reach the live Ollama (11434), task module (47321) or Open
    WebUI (47322): `chat_turn` and `thinking_supported` hard-code 11434, and a harness that only
    redirected urllib once let a real request reach the GPU (AGENT-BRIEF). Every Python connect
    goes through `socket.socket.connect`/`connect_ex` (asyncio, urllib, http.client included);
    a connect to a live port is refused as if nothing listened there."""
    import socket

    def refused(address):
        return (isinstance(address, tuple) and len(address) >= 2 and address[1] in LIVE_PORTS
                and str(address[0]).lower() in LOOPBACK)
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex

    def guarded_connect(self, address):
        if refused(address):
            raise ConnectionRefusedError(61, f'test isolation: {address[0]}:{address[1]} is a live service')
        return connect(self, address)

    def guarded_connect_ex(self, address):
        if refused(address):
            return 61  # ECONNREFUSED
        return connect_ex(self, address)
    socket.socket.connect, socket.socket.connect_ex = guarded_connect, guarded_connect_ex


RUST_CALLS = [0]  # requests sent to a Rust process (bridge, workspace helper, earendel-setup)


def _counting(owner, name):
    original = getattr(owner, name)

    def counted(*args, **kwargs):
        RUST_CALLS[0] += 1
        return original(*args, **kwargs)
    counted.__wrapped__ = original
    setattr(owner, name, counted)


def count_rust_calls(setup):
    import bridge
    import rust_preview
    import rust_workspace
    _counting(bridge.Bridge, 'call')
    _counting(rust_workspace._Helper, 'request')
    _counting(rust_preview._PreviewHelper, 'request')  # its own request(): the helper of this run
    _counting(setup, '_rust')


class Recorder(sandbox_runs.Recorder):
    """Outcomes plus `rust_calls`: Rust requests made while the test ran (0: Python code only)."""

    def startTest(self, test):
        super().startTest(test)
        self._calls_before = RUST_CALLS[0]

    def stopTest(self, test):
        super().stopTest(test)
        if test.id() in self.outcomes:
            self.outcomes[test.id()]['rust_calls'] = RUST_CALLS[0] - self._calls_before


def worker(impl, module, out):
    os.chdir(ROOT if module in ROOT_MODULES else TESTS)
    sys.path.insert(0, os.getcwd())
    sys.path.insert(0, str(ROOT / 'scripts'))
    counters = {}
    block_live_ports()
    if os.environ.get('RUST_PORT_WATCHDOG'):
        import faulthandler
        faulthandler.dump_traceback_later(float(os.environ['RUST_PORT_WATCHDOG']), exit=True)
    try:
        if impl == 'rust':
            replaced, counters = install_all()
            count_rust_calls(sys.modules['shim_setup'])
            import shim
            importlib.import_module(module)
            shim.rebind(replaced)
        suite = unittest.defaultTestLoader.loadTestsFromName(module)
    except Exception:  # noqa: BLE001 - an install or import failure is a result
        Path(out).write_text(json.dumps({'import_error': traceback.format_exc()[-3000:]}))
        return
    with open(os.devnull, 'w') as sink:
        runner = unittest.TextTestRunner(stream=sink, resultclass=Recorder, verbosity=0)
        result = runner.run(suite)
    calls = {label: dict(counter) for label, counter in counters.items() if counter}
    Path(out).write_text(json.dumps({'outcomes': result.outcomes, 'calls': calls}))


def environment(build, python):
    # EARENDEL_TEST_ISOLATION: Rust code refuses the live Ollama and the person's data folders.
    env = dict(os.environ, EARENDEL_AGENT_OFF='1', PYTHONDONTWRITEBYTECODE='1', EARENDEL_TEST_ISOLATION='1')
    # The migration policy lets the sandbox execute only inside the interpreter's home: use the
    # runner placed there (a copy of the app's home with earendel-migrate in bin/), if any.
    runner = Path(python).parent / 'earendel-migrate'
    if runner.exists():
        env.setdefault('EARENDEL_MIGRATE', str(runner))
    for key, name in (('EARENDEL_CORE_BRIDGE', 'earendel-core-bridge'),
                      ('EARENDEL_PREVIEW_HELPER', 'earendel-preview-helper'),
                      ('EARENDEL_SANDBOX_HELPER', 'earendel-preview-helper'),
                      ('EARENDEL_SETUP', 'earendel-setup')):
        env.setdefault(key, str(build / name))
    return env


def app_support_state():
    """(name, size, mtime) of every entry in the app's data folder: read only, to show it untouched."""
    try:
        return sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in APP_SUPPORT.iterdir())
    except OSError:
        return None


def scratch_home(out_dir):
    """The HOME of every test run: empty, apart from links to the person's Rust toolchain (tests
    that build Rust need ~/.cargo and ~/.rustup) and an empty .ssh the sandbox must refuse to read
    (test_developer_agents). The real HOME is never used: tests write diagnostics and project
    state under HOME (~/Library/Application Support/Earendel)."""
    home = out_dir / 'home'
    home.mkdir(exist_ok=True)
    for name in ('.cargo', '.rustup'):
        if (ACCOUNT_HOME / name).exists() and not (home / name).is_symlink():
            (home / name).symlink_to(ACCOUNT_HOME / name)
    (home / '.ssh').mkdir(mode=0o700, exist_ok=True)
    return home


def run_one(python, impl, module, out_dir, env, timeout):
    out = out_dir / f'{module}.{impl}.json'
    log = out_dir / 'logs' / f'{module}.{impl}.log'
    started = time.monotonic()
    with open(log, 'w') as sink:
        try:
            subprocess.run([python, '-B', str(Path(__file__).resolve()), '--worker', impl, module, '--out', str(out)],
                           env=env, timeout=timeout, stdout=sink, stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired:
            return {'timeout': True}, time.monotonic() - started
    try:
        return json.loads(out.read_text()), time.monotonic() - started
    except (OSError, ValueError):
        return {'crashed': True}, time.monotonic() - started


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('modules', nargs='*')
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--worker')
    parser.add_argument('--out')
    parser.add_argument('--only', choices=('python', 'rust'))
    parser.add_argument('--jobs', type=int, default=4, help='module runs at the same time')
    parser.add_argument('--timeout', type=float, default=3600)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.modules[0], args.out)
        return 0
    build = Path(os.environ.get('EARENDEL_BUILD') or ROOT / 'host' / 'target' / 'release')
    out_dir = Path(args.out or ROOT / 'output' / 'rust-port-all' / time.strftime('%Y%m%d-%H%M%S'))
    (out_dir / 'logs').mkdir(parents=True, exist_ok=True)
    env = dict(environment(build, args.python), HOME=str(scratch_home(out_dir)))
    if os.environ.get('CARGO_HOME') is None and (ACCOUNT_HOME / '.cargo' / 'bin').exists():
        env['PATH'] = f"{ACCOUNT_HOME / '.cargo' / 'bin'}:{env.get('PATH', '')}"
    support_before = app_support_state()
    modules = args.modules or check_modules()
    impls = [args.only] if args.only else ['python', 'rust']
    report = collections.defaultdict(dict)
    lock = threading.Lock()

    def job(item):
        module, impl = item
        outcome, seconds = run_one(args.python, impl, module, out_dir, env, args.timeout)
        with lock:
            report[module][impl] = outcome
            report[module][impl + '_seconds'] = round(seconds, 1)
            counts = outcome.get('outcomes')
            text = ('%d/%d pass' % (sum(o['outcome'] == 'pass' for o in counts.values()), len(counts))
                    if counts is not None else 'ERROR ' + ', '.join(outcome))
            print(f'{module} [{impl}] {text} in {seconds:.0f} s', flush=True)

    started = time.monotonic()
    # Rust runs first in the queue: they are the slow ones.
    items = [(m, i) for i in sorted(impls, key=lambda i: i != 'rust') for m in modules]
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(job, items))

    rows, regressions, totals = [], [], collections.Counter()
    for module in modules:
        row = report[module]
        py, rs = row.get('python', {}).get('outcomes', {}), row.get('rust', {}).get('outcomes', {})
        for impl in impls:
            if 'outcomes' not in row.get(impl, {}):
                problem = sandbox_runs.first_line(row.get(impl, {}).get('import_error', '')) or ', '.join(row.get(impl, {}))
                rows.append((f'{module}.*', *(['module_error' if i == impl else '-' for i in ('python', 'rust')]), '', problem))
        for test in sorted(set(py) | set(rs)):
            p = py.get(test, {}).get('outcome', 'missing') if 'python' in impls else '-'
            r = rs.get(test, {}).get('outcome', 'missing') if 'rust' in impls else '-'
            detail = sandbox_runs.first_line(rs.get(test, {}).get('detail', '')) if r not in ('pass', '-') else ''
            calls = str(rs.get(test, {}).get('rust_calls', '')) if r != '-' else ''
            rows.append((test, p, r, calls, detail.replace('\t', ' ')))
            totals[f'python_{p}'] += p != '-'
            totals[f'rust_{r}'] += r != '-'
            if p == 'pass' and r not in ('pass', '-'):
                regressions.append(test)
    (out_dir / 'results.tsv').write_text('test\tpython\trust\trust_calls\trust_detail\n' + ''.join('\t'.join(r) + '\n' for r in rows))
    python_version = subprocess.run([args.python, '-c', 'import sys; print(sys.version.split()[0])'],
                                    capture_output=True, text=True).stdout.strip()
    summary = {'python': args.python, 'version': python_version, 'modules': len(modules),
               'home': env['HOME'],
               'app_support_unchanged': app_support_state() == support_before,
               'seconds': round(time.monotonic() - started), 'totals': dict(totals),
               'python_pass_rust_not': regressions,
               'module_seconds': {m: {i: report[m].get(i + '_seconds') for i in impls} for m in modules}}
    (out_dir / 'summary.json').write_text(json.dumps(summary, indent=1))
    print(json.dumps({k: summary[k] for k in ('version', 'modules', 'seconds', 'totals')}))
    for test in regressions:
        print(f'  DIFF {test}')
    if not summary['app_support_unchanged']:
        print(f'WARNING: {APP_SUPPORT} changed during the run (by this run or by another process '
              'that writes there, such as a running Earendel app: check which before going on)')
    print(f'tests passing on Python but not with all ports: {len(regressions)}  ({out_dir})')
    return 1 if regressions else 0


if __name__ == '__main__':
    sys.exit(main())
