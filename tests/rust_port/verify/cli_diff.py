"""Differential: `python3 -B portable_verification.py ...` vs `earendel-verify ...` (the native
VerificationWindow's export command): exit code, stdout, stderr and the archive written.

    VERIFY_BIN=<target>/release/earendel-verify <python 3.12> -B tests/rust_port/verify/cli_diff.py

Each process runs with HOME=<a scratch folder> and EARENDEL_DIAGNOSTICS_DIR inside it; the scratch
holds a run folder (report.json), a diagnostics store with events, a symlinked report, a malformed
report. Archives are compared entry by entry (names and bytes; the zip headers carry the local time).
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PY = sys.executable
SCRIPT = ROOT / 'scripts' / 'portable_verification.py'
BIN = os.environ['VERIFY_BIN']
RUN, OTHER, LINKED, BROKEN, MISSING = 'a' * 32, 'b' * 32, 'c' * 32, 'd' * 32, 'e' * 32


def prepare(home):
    root = home / 'Library/Application Support/Earendel/Verification'
    (root / RUN).mkdir(parents=True)
    (root / RUN / 'report.json').write_text(json.dumps({'suite': 'ear-003.quick.1', 'run_id': RUN, 'state': 'finished',
        'prompt': 'SECRET', 'cases': [{'id': 'arithmetic', 'outcome': 'passed', 'reason': 'deterministic_match', 'elapsed_ms': 812.5,
                                       'evidence': {'matched': True, 'request_id': '1' * 32}}]}))
    (root / OTHER).mkdir()
    (root / OTHER / 'report.json').write_text(json.dumps({'suite': 'ear-004.extended.1', 'run_id': OTHER, 'state': 'running', 'cases': []}))
    (root / LINKED).mkdir()
    (root / LINKED / 'report.json').symlink_to(root / RUN / 'report.json')
    (root / BROKEN).mkdir()
    (root / BROKEN / 'report.json').write_text('{"run_id": ')
    diagnostics = home / 'diag'
    diagnostics.mkdir()
    events = [{'event': 'request', 'validation_run_id': RUN, 'request_id': '1' * 32, 'timestamp': 1.0},
              {'event': 'terminal', 'validation_run_id': RUN, 'request_id': '1' * 32, 'outcome': 'succeeded', 'timestamp': 2.0},
              {'event': 'request', 'validation_run_id': OTHER, 'request_id': '2' * 32, 'timestamp': 3.0}]
    (diagnostics / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in events))


def run(argv, home, side):
    env = {'HOME': str(home), 'EARENDEL_DIAGNOSTICS_DIR': str(home / 'diag'), 'PATH': '/usr/bin:/bin', 'PYTHONDONTWRITEBYTECODE': '1',
           'EARENDEL_RESOURCES_DIR': str(ROOT / 'scripts')}
    command = [PY, '-B', str(SCRIPT), *argv] if side == 'python' else [BIN, *argv]
    done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout, done.stderr


def entries(path):
    """Names and bytes; in the store's summary.json, `exported_at` (a clock) and
    configuration.python_version (the Rust exporter runs no Python) are left out."""
    if not path.exists():
        return None
    with zipfile.ZipFile(path) as z:
        out = []
        for n in z.namelist():
            data = z.read(n)
            if n == 'diagnostics/summary.json':
                value = json.loads(data)
                value.pop('exported_at', None)
                value.get('configuration', {}).pop('python_version', None)
                data = json.dumps(value, indent=2).encode()
            out.append((n, data))
        return out


def main():
    differences = 0
    cases = 0
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        argvs = [
            ['export', '--run-id', RUN, '--destination', '{out}'],
            ['export', '--run-id', OTHER, '--destination', '{out}'],
            ['--run-id=' + RUN, 'export', '--destination={out}'],
            ['export', '--run', RUN, '--dest', '{out}'],
            ['export', '--run-id', LINKED, '--destination', '{out}'],
            ['export', '--run-id', BROKEN, '--destination', '{out}'],
            ['export', '--run-id', MISSING, '--destination', '{out}'],
            ['export', '--run-id', 'A' * 32, '--destination', '{out}'],
            ['export', '--run-id', RUN, '--destination', '{nodir}'],
            ['export', '--run-id', RUN, '--destination', '{dir}'],
            ['-h'], ['--help'], [], ['export'], ['bogus', '--run-id', RUN, '--destination', '{out}'],
            ['export', '--run-id', RUN], ['export', '--run-id', '--destination', '{out}'],
            ['export', '--run-id', RUN, '--destination', '{out}', '--zzz'], ['export', '-x', '--run-id', RUN, '--destination', '{out}'],
            ['export', 'export', '--run-id', RUN, '--destination', '{out}'], ['export', '--run-id', '-5', '--destination', '{out}'],
            ['export', '--run-id', RUN, '--run-id', OTHER, '--destination', '{out}'],
        ]
        for argv in argvs:
            results = {}
            for side in ('python', 'rust'):
                home = base / side / 'home'
                if home.parent.exists():
                    shutil.rmtree(home.parent)
                home.mkdir(parents=True)
                prepare(home)
                out = home / 'out' / 'export.zip'
                (home / 'out').mkdir()
                (home / 'dir.zip').mkdir()
                old = home / 'old.zip'
                old.write_bytes(b'old')
                mapping = {'{out}': str(out), '{nodir}': str(home / 'missing' / 'x.zip'), '{dir}': str(home / 'dir.zip')}
                concrete = [mapping.get(a, a.replace('{out}', str(out))) for a in argv]
                code, stdout, stderr = run(concrete, home, side)
                results[side] = (code, stdout, stderr.replace(str(home), '<home>'), entries(out), sorted(p.name for p in (home / 'Library/Application Support/Earendel/Verification').iterdir()))
            cases += 1
            if results['python'] != results['rust']:
                differences += 1
                print('DIFF', argv)
                for i, name in enumerate(('code', 'stdout', 'stderr', 'archive', 'folder')):
                    if results['python'][i] != results['rust'][i]:
                        print('  ', name, '\n    python:', str(results['python'][i])[:600], '\n    rust:  ', str(results['rust'][i])[:600])
            else:
                print('same', argv[:3], 'rc', results['python'][0], 'entries', len(results['python'][3] or []))
    print(f'{cases} command lines, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
