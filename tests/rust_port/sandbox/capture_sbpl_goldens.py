"""Capture SBPL golden files from scripts/developer_workspace.py (Python is the specification).

Writes tests/rust_port/goldens/sbpl/:
- `<host>__<profile>.sbpl`: the exact text of every policy the workspace produces (probe and run
  steps of each profile, observe_app, run_command, run_shell, migration, developer API), with the
  workspace root replaced by `@ROOT@`;
- `cases.json`: the inputs of each golden (host tools and lease ports, private directory,
  options) and, per host, the sha256 of every option combination of `_policy` (192 per host).

Hosts: `synthetic` (fixed realistic tool paths), `minimal` (only Python), `this-mac` (the tools a
real `Workspace` detects on this Mac). The Rust test `host/crates/sandbox/tests/sbpl_goldens.rs`
regenerates each one and must match byte for byte; a difference is a security finding.

    python3 tests/rust_port/sandbox/capture_sbpl_goldens.py
"""
import hashlib
import itertools
import json
from pathlib import Path
import sys
import tempfile
import types

sys.path.insert(0, str(Path(__file__).resolve().parent))
from differential import bare, ROOT  # noqa: E402
import developer_workspace as dw  # noqa: E402

OUT = ROOT / 'tests/rust_port/goldens/sbpl'
GOLDEN_ROOT = '/private/tmp/earendel-sbpl-golden/project'
PLACEHOLDER = '@ROOT@'
TEST_PORTS = (40001, 40002, 40003)
CELLAR = '/opt/homebrew/Cellar'
SYNTHETIC = {
    'python': CELLAR + '/python@3.15/3.15.0/Frameworks/Python.framework/Versions/3.15/bin/python3.15',
    'rustc': '/Users/someone/.rustup/toolchains/stable-aarch64-apple-darwin/bin/rustc',
    'cargo': '/Users/someone/.rustup/toolchains/stable-aarch64-apple-darwin/bin/cargo',
    'node': CELLAR + '/node/25.0.0/bin/node', 'sandbox-exec': '/usr/bin/sandbox-exec',
    'clang': '/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/clang',
    'ffmpeg': CELLAR + '/ffmpeg/9.0/bin/ffmpeg', 'ffprobe': CELLAR + '/ffmpeg/9.0/bin/ffprobe'}
MINIMAL = {'python': '/usr/local/bin/python3', 'rustc': None, 'cargo': None, 'node': None,
           'sandbox-exec': '/usr/bin/sandbox-exec', 'clang': None, 'ffmpeg': None, 'ffprobe': None}


def profiles(ws, root, shell_programs):
    """name -> (kind, args, text): every policy the workspace builds, as its callers build it."""
    run = root / '.earendel-tmp' / 'run-0123456789abcdef'
    found = {}

    def add(name, kind, args, text):
        found[name] = (kind, args, text)

    def policy(name, private, **options):
        options.setdefault('test_ports', ())
        text = ws._policy(private, options.get('loopback', False), options.get('gui', False),
                          options.get('compiler', False), options.get('children', False),
                          writes=options.get('writes', 'workspace'), screen_capture=options.get('screen_capture', False),
                          test_ports=tuple(options['test_ports']))
        add(name, 'policy', {'private': str(private), 'options': {**options, 'test_ports': list(options['test_ports'])}},
            text)

    for profile in sorted(dw.PROFILES):
        loopback, gui, children = profile in dw.LOOPBACK_PROFILES, profile == 'launch_gui', profile in dw.CHILD_PROFILES
        probe = run / 'probe-00000000000000000000000000000000'
        policy('probe_' + profile, probe, loopback=loopback, gui=gui, children=children)
        steps = 2 if profile == 'rust_test' else 1
        for index in range(steps):
            compiler = profile in ('rust_build', 'rust_test') and index == 0
            policy('run_%s_step%d' % (profile, index), run / ('step-%d' % index), loopback=loopback, gui=gui,
                   compiler=compiler, children=children, test_ports=TEST_PORTS if loopback else ())
    policy('probe_compiler', run / 'probe-11111111111111111111111111111111', compiler=True)
    policy('observe_app', run / 'step', gui=True, writes='private', screen_capture=True)
    policy('run_command_python', run / 'command', children=True, writes='build', test_ports=TEST_PORTS)
    policy('run_command_rustc', run / 'command', children=True, writes='build', compiler=True, test_ports=TEST_PORTS)
    policy('developer_api', root / '.earendel-tmp' / 'api-0123', loopback=True)
    step = run / 'command'
    add('run_shell', 'shell_policy', {'private': str(step), 'programs': sorted(shell_programs),
                                      'test_ports': list(TEST_PORTS)},
        ws._shell_policy(step, frozenset(shell_programs), TEST_PORTS))
    stage = root / '.earendel-tmp' / 'data-stages' / 'stage-0123'
    migration = types.SimpleNamespace(directory=stage / 'work', sql=stage / 'work' / 'migration.sql')
    add('migration', 'migration_policy', {'directory': str(migration.directory), 'sql': str(migration.sql)},
        ws._migration_policy(migration))
    return found


def matrix(ws, root):
    rows = []
    private = root / '.earendel-tmp' / 'run-matrix' / 'step-0'
    for loopback, gui, compiler, children, writes, screen, ports in itertools.product(
            (False, True), (False, True), (False, True), (False, True), ('workspace', 'private', 'build'),
            (False, True), ((), TEST_PORTS)):
        text = ws._policy(private, loopback, gui, compiler, children, writes=writes, screen_capture=screen,
                          test_ports=ports)
        rows.append({'options': {'loopback': loopback, 'gui': gui, 'compiler': compiler, 'children': children,
                                 'writes': writes, 'screen_capture': screen, 'test_ports': list(ports)},
                     'sha256': hashlib.sha256(text.replace(str(root), PLACEHOLDER).encode()).hexdigest()})
    return {'private': str(private), 'rows': rows}


def normalized(value, root):
    if isinstance(value, str):
        return value.replace(str(root), PLACEHOLDER)
    if isinstance(value, list):
        return [normalized(item, root) for item in value]
    if isinstance(value, dict):
        return {key: normalized(item, root) for key, item in value.items()}
    return value


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cases = {'placeholder': PLACEHOLDER, 'hosts': {}}
    with tempfile.TemporaryDirectory(prefix='earendel-sbpl-golden-') as temp:
        real = dw.Workspace(Path(temp) / 'project')
        shell = {name: path for name, path in real.shell_programs().items()}
        real_programs = sorted({str(Path(path).resolve()) for path in shell.values()})
        hosts = {
            'synthetic': (bare(GOLDEN_ROOT, SYNTHETIC, (47001, 47002)), ['/bin/cat', '/usr/bin/sed', SYNTHETIC['python']]),
            'minimal': (bare(GOLDEN_ROOT, MINIMAL, ()), []),
            'this-mac': (bare(str(real.root), real._tools, (47003,)), real_programs),
        }
        for host, (ws, programs) in hosts.items():
            root = ws.root
            found = profiles(ws, root, programs)
            entry = {'tools': normalized(dict(ws._tools), root),
                     'lease_ports': [row[4] for row in ws._lease_snapshot()],
                     'profiles': {}, 'matrix': normalized(matrix(ws, root), root)}
            for name, (kind, args, text) in sorted(found.items()):
                file = '%s__%s.sbpl' % (host, name)
                (OUT / file).write_text(text.replace(str(root), PLACEHOLDER), encoding='utf-8')
                entry['profiles'][name] = {'kind': kind, 'file': file, **normalized(args, root)}
            cases['hosts'][host] = entry
    (OUT / 'cases.json').write_text(json.dumps(cases, indent=1, sort_keys=True, ensure_ascii=True) + '\n')
    print('goldens:', sum(len(h['profiles']) for h in cases['hosts'].values()),
          'matrix rows:', sum(len(h['matrix']['rows']) for h in cases['hosts'].values()))


if __name__ == '__main__':
    main()
