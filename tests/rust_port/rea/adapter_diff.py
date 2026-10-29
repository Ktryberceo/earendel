"""Differential test of rea_adapter (Python) against host/crates/host/src/rea_adapter.rs.

Everything lives in a scratch directory (--scratch, also TMPDIR): scripted tool trees, the
target copies, both adapters' job folders. Three parts:

  manifest  scripted tool versions: a valid pinned tree and ~40 corruptions of it (versions,
            hashes, modes, links, extra or missing files, malformed manifests, compiler/SDK/skill
            identities). Both adapters check the tree; outcomes must be identical.
  run       prepare + analyze + view + trace against a scripted CLI (a small rea.mjs run by the
            pinned Node 24.19.0 binary, copied with clonefile, under sandbox-exec): valid evidence,
            invalid JSON, error fields, foreign parents, exit codes, stderr, 9 MiB overflow, a
            detached worker. Compared: results or ReaError reasons, argv, environment, the SBPL
            policy, confinement proof, normalized command records, staged files and modes.
  static    _validate_static_paths on generated sources (imports, requires, package.json main).

Scratch paths differ between the two adapters' job folders and are normalized to $JOB.

    python3 -B tests/rust_port/rea/adapter_diff.py --scratch DIR --node PATH/node [--static 3000]
"""
import argparse
import asyncio
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent), str(ROOT / 'scripts'), str(ROOT / 'tests')]

SKILL = (ROOT / 'docs/skills/rea-static/SKILL.md').read_bytes()
REA_SHA256 = '531717a06e92ca651aab52691190f916fac044272c01f875e22c5e293218e699'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode()


CLI = r"""
import fs from 'node:fs';
import cp from 'node:child_process';
const MODE = %(mode)s;
const [command, target] = [process.argv[2], process.argv[3]];
const id = c => 'ev_' + (c.repeat(64)).slice(0, 64);
function record(operation, normalized, subject, parameters) {
  return {evidence_id: id(operation === 'analyze_javascript_application' ? 'a' : operation === 'inspect_analysis_view' ? 'b' : 'c'),
    subject, provider: {id: 'static', name: 'Static', version: '6.5.0'}, analysis_profile: null,
    predicate_type: 'rea.analysis', operation, parameters, raw_result: null, normalized_result: normalized,
    confidence: 'observed', authority: 'shipped-artifact', environment: null,
    limitations: ['Static, not runtime \u00e8'], relationship_coverage: null, locations: [], evidence_links: []};
}
if (MODE === 'hang') {
  const marker = (process.env.TMPDIR || '/tmp/') + 'hang-marker';
  if (!fs.existsSync(marker)) { fs.writeFileSync(marker, 'x'); setInterval(() => {}, 1000); await new Promise(() => {}); }
}
if (MODE === 'detached') {
  cp.spawn(process.execPath, ['-e', 'setTimeout(()=>{}, 30000)'], {detached: true, stdio: 'ignore'}).unref();
}
if (MODE === 'exit3') { process.stderr.write('scripted failure \u2603\n'); process.exit(3); }
if (MODE === 'overflow') { process.stdout.write('x'.repeat(9 * 1024 * 1024)); process.exit(0); }
if (MODE === 'stderr_large') process.stderr.write('e'.repeat(40000));
let value;
if (command === 'analyze-javascript-application') {
  const node = {node_id: 'jag_node_' + 'b'.repeat(64), kind: 'ipc-channel', identity: {strategy: 'artifact-local-key', key: 'k'},
                observations: [{label: 'earendel:export-note', properties: {channel: 'earendel:export-note'}}]};
  value = record('analyze_javascript_application', {graph: {nodes: [node], edges: []}, raw: MODE === 'ok_big' ? 'x'.repeat(40000) : 'r'},
                 MODE === 'no_staging' ? {name: 'x', digest: {sha256: 'f'.repeat(64)}, local_path: '/elsewhere', format: 'directory', architecture: null}
                                       : {name: 'target', digest: {sha256: 'f'.repeat(64)}, local_path: target, format: 'directory', architecture: null},
                 {root: target});
} else {
  const input = JSON.parse(fs.readFileSync(target, 'utf8'));
  const parent = (input.source ? input.source.evidence : input.application).evidence_id;
  value = record(command === 'inspect-analysis-view' ? 'inspect_analysis_view' : 'trace_application_feature',
                 {summary: {nodes: 1}, seed_matches: input.seed ? [input.seed] : []}, null,
                 {parent_evidence_id: MODE === 'wrong_parent' ? id('9') : parent});
}
if (MODE === 'error_field') value.error = 'scripted';
if (MODE === 'no_subject') delete value.subject;
let text = JSON.stringify(value, null, MODE === 'indent' ? 1 : undefined);
if (MODE === 'invalid_json') text = text.slice(0, -1);
process.stdout.write(MODE === 'crlf' ? ' \r\n' + text + '\r\n' : text + '\n');
"""


def file_row(root, path):
    p = root / path
    raw = p.read_bytes()
    return {'path': path, 'bytes': len(raw), 'sha256': sha(raw), 'mode': p.stat().st_mode & 0o7777}


def build_tree(base, name, node, mode='ok'):
    """A scripted tool tree; returns (root, manifest)."""
    root = base / name
    if root.exists():
        subprocess.run(['/bin/chmod', '-R', 'u+w', str(root)], check=True)
        shutil.rmtree(root)
    (root / 'node/bin').mkdir(parents=True)
    subprocess.run(['/bin/cp', '-c', str(node), str(root / 'node/bin/node')], check=True)
    os.chmod(root / 'node/bin/node', 0o755)
    (root / 'rea/scripts').mkdir(parents=True)
    (root / 'rea/scripts/rea.mjs').write_text(CLI % {'mode': json.dumps(mode)}, encoding='utf-8')
    (root / 'rea/lib').mkdir()
    (root / 'rea/lib/data.json').write_text('{"x": 1}\n')
    (root / 'helpers').mkdir()
    compiler = base / 'toolchain/usr/bin/swiftc'
    sdk = base / 'sdk/MacOSX.sdk'
    if not compiler.exists():
        compiler.parent.mkdir(parents=True)
        compiler.write_bytes(b'scripted compiler\n')
        sdk.mkdir(parents=True)
        (sdk / 'SDKSettings.json').write_text('{"Version": "27.0"}\n')
    files = [file_row(root, p) for p in ('node/bin/node', 'rea/scripts/rea.mjs', 'rea/lib/data.json')]
    manifest = {'schema': 1, 'node_version': '24.19.0', 'rea_version': '6.5.0',
                'downloads': {'rea': {'sha256': REA_SHA256}}, 'prepared': True, 'files': files,
                'tree_sha256': sha(canonical(files)), 'node_executable': 'node/bin/node',
                'cli': 'rea/scripts/rea.mjs',
                'executables': [{'path': str((root / 'node/bin/node').resolve()), 'sha256': files[0]['sha256']}],
                'compiler': {'path': str(compiler), 'sha256': sha(compiler.read_bytes()), 'sdk': str(sdk),
                             'sdk_settings_sha256': sha((sdk / 'SDKSettings.json').read_bytes())},
                'compiler_libraries': [], 'skill_sha256': sha(SKILL)}
    write_manifest(root, manifest)
    return root, manifest


def write_manifest(root, manifest, raw=None):
    path = root / 'manifest.json'
    if path.exists() or path.is_symlink():
        path.unlink()
    path.write_bytes(raw if raw is not None else json.dumps(manifest, indent=1).encode())


def retree(manifest):
    manifest['tree_sha256'] = sha(canonical(manifest['files']))


def manifest_variants():
    """(name, mutate(root, manifest) -> raw bytes or None)."""
    def m(fn):
        def apply(root, manifest):
            fn(root, manifest)
            write_manifest(root, manifest)
        return apply

    def raw(data):
        return lambda root, manifest: write_manifest(root, manifest, data)

    def fs(fn, rehash=False):
        def apply(root, manifest):
            fn(root, manifest)
            write_manifest(root, manifest)
        return apply

    def extra_file(root, manifest):
        (root / 'rea/lib/extra.js').write_text('x')

    def extra_listed(root, manifest):
        (root / 'rea/lib/extra.js').write_text('x')
        manifest['files'].append(file_row(root, 'rea/lib/extra.js'))
        retree(manifest)

    def symlink_listed(root, manifest, target='data.json', recorded='data.json'):
        os.symlink(target, root / 'rea/lib/alias.json')
        manifest['files'].append({'path': 'rea/lib/alias.json', 'link': recorded})
        retree(manifest)

    def remove(root, manifest):
        (root / 'rea/lib/data.json').unlink()

    def chmod(root, manifest):
        os.chmod(root / 'rea/lib/data.json', 0o600)

    def hardlink(root, manifest):
        os.link(root / 'rea/lib/data.json', root / 'rea/lib/twin.json')
        manifest['files'].append(file_row(root, 'rea/lib/twin.json'))
        retree(manifest)

    def dot(root, manifest):
        (root / '.DS_Store').write_bytes(b'\0')

    def symlink_dir(root, manifest):
        os.symlink('lib', root / 'rea/linked')
        manifest['files'].append({'path': 'rea/linked', 'link': 'lib'})
        retree(manifest)

    def manifest_symlink(root, manifest):
        target = root.parent / (root.name + '-manifest.json')
        target.write_bytes(json.dumps(manifest).encode())
        (root / 'manifest.json').unlink()
        os.symlink(target, root / 'manifest.json')

    def outside_link(root, manifest):
        os.symlink('/etc/hosts', root / 'rea/lib/hosts')
        manifest['files'].append({'path': 'rea/lib/hosts', 'link': '/etc/hosts'})
        retree(manifest)

    variants = [
        ('valid', m(lambda r, mf: None)),
        ('node_version', m(lambda r, mf: mf.update(node_version='24.19.1'))),
        ('rea_version', m(lambda r, mf: mf.update(rea_version='6.4.0'))),
        ('not_prepared', m(lambda r, mf: mf.update(prepared=False))),
        ('prepared_missing', m(lambda r, mf: mf.pop('prepared'))),
        ('rea_sha', m(lambda r, mf: mf['downloads']['rea'].update(sha256='0' * 64))),
        ('downloads_missing', m(lambda r, mf: mf.pop('downloads'))),
        ('downloads_list', m(lambda r, mf: mf.update(downloads=[]))),
        ('files_missing', m(lambda r, mf: mf.pop('files'))),
        ('tree_sha', m(lambda r, mf: mf.update(tree_sha256='0' * 64))),
        ('tree_missing', m(lambda r, mf: mf.pop('tree_sha256'))),
        ('row_absolute', m(lambda r, mf: (mf['files'].append({'path': '/etc/hosts', 'bytes': 1, 'sha256': '0', 'mode': 0}), retree(mf)))),
        ('row_parent', m(lambda r, mf: (mf['files'].append({'path': 'rea/../x', 'bytes': 1, 'sha256': '0', 'mode': 0}), retree(mf)))),
        ('row_not_dict', m(lambda r, mf: (mf['files'].append('rea/lib/data.json'), retree(mf)))),
        ('row_path_int', m(lambda r, mf: (mf['files'].append({'path': 7}), retree(mf)))),
        ('row_missing_bytes', m(lambda r, mf: (mf['files'][2].pop('bytes'), retree(mf)))),
        ('row_bytes', m(lambda r, mf: (mf['files'][2].update(bytes=99), retree(mf)))),
        ('row_bytes_float', m(lambda r, mf: (mf['files'][2].update(bytes=float(mf['files'][2]['bytes'])), retree(mf)))),
        ('row_sha', m(lambda r, mf: (mf['files'][2].update(sha256='0' * 64), retree(mf)))),
        ('row_mode', m(lambda r, mf: (mf['files'][2].update(mode=0o600), retree(mf)))),
        ('row_dot_path', m(lambda r, mf: (mf['files'][2].update(path='./rea/lib/data.json'), retree(mf)))),
        ('row_double_slash', m(lambda r, mf: (mf['files'][2].update(path='rea//lib/data.json'), retree(mf)))),
        ('missing_file', fs(remove)),
        ('extra_file', fs(extra_file)),
        ('extra_listed', fs(extra_listed)),
        ('dot_file', fs(dot)),
        ('chmod', fs(chmod)),
        ('hardlink', fs(hardlink)),
        ('symlink_ok', fs(symlink_listed)),
        ('symlink_wrong', fs(lambda r, mf: symlink_listed(r, mf, recorded='other.json'))),
        ('symlink_dir', fs(symlink_dir)),
        ('outside_link', fs(outside_link)),
        ('node_executable', m(lambda r, mf: mf.update(node_executable='node/node'))),
        ('cli', m(lambda r, mf: mf.update(cli='rea/cli.mjs'))),
        ('cli_missing', m(lambda r, mf: mf.pop('cli'))),
        ('executable_sha', m(lambda r, mf: mf['executables'][0].update(sha256='0' * 64))),
        ('executable_missing', m(lambda r, mf: mf['executables'].append({'path': '/nonexistent/node', 'sha256': '0' * 64}))),
        ('executables_missing', m(lambda r, mf: mf.pop('executables'))),
        ('library_sha', m(lambda r, mf: mf.update(compiler_libraries=[{'path': mf['compiler']['path'], 'sha256': '1' * 64}]))),
        ('compiler_sha', m(lambda r, mf: mf['compiler'].update(sha256='0' * 64))),
        ('compiler_missing', m(lambda r, mf: mf.pop('compiler'))),
        ('sdk_settings', m(lambda r, mf: mf['compiler'].update(sdk_settings_sha256='0' * 64))),
        ('sdk_missing', m(lambda r, mf: mf['compiler'].update(sdk='/nonexistent'))),
        ('skill_sha', m(lambda r, mf: mf.update(skill_sha256='0' * 64))),
        ('skill_missing', m(lambda r, mf: mf.pop('skill_sha256'))),
        ('invalid_json', raw(b'{"schema": 1,')),
        ('manifest_list', raw(b'[]')),
        ('manifest_empty', raw(b'')),
        ('manifest_utf16', lambda r, mf: write_manifest(r, mf, json.dumps(mf).encode('utf-16'))),
        ('manifest_bom', lambda r, mf: write_manifest(r, mf, b'\xef\xbb\xbf' + json.dumps(mf).encode())),
        ('manifest_symlink', manifest_symlink),
        ('extra_key_ok', m(lambda r, mf: mf.update(notes='scripted \u00e8 \U0001fa90'))),
    ]
    return variants


def outcome(call):
    import rea_adapter
    try:
        return ('ok', call())
    except rea_adapter.ReaError as error:
        return ('rea', error.reason, normalize(error.detail))
    except BaseException as error:  # noqa: BLE001
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        return ('raise', type(error).__name__)


JOB_DIRS = []
import re as _re_names
UUID_NAME = _re_names.compile(r'(view|trace)-([0-9a-f]{32})\.json')
UUID4 = _re_names.compile(r'[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}')
MODE_HANG = [False]
RUN_OUTCOMES = []


def normalize(value):
    if isinstance(value, bytes):
        # The scripted CLI echoes its job folder; compare the bytes with that path normalized.
        try:
            return {'__bytes_text__': normalize(value.decode('utf-8'))}
        except UnicodeError:
            return {'__bytes__': base64.b64encode(value).decode()}
    if isinstance(value, Path):
        value = str(value)
    if isinstance(value, str):
        for directory, token in JOB_DIRS:
            value = value.replace(directory, token)
        # uuid4().hex names of input files: random in both, compared by shape.
        return UUID_NAME.sub(lambda m: m.group(1) + '-$UUID4.json' if UUID4.fullmatch(m.group(2)) else m.group(0), value)
    if isinstance(value, dict):
        return {normalize(k): normalize(v) for k, v in value.items()
                if k not in ('duration_seconds', 'run_token', 'pid', 'ppid', 'pgid')}
    if isinstance(value, (list, tuple)):
        return [normalize(v) for v in value]
    return value


def records(adapter):
    rows = []
    for row in adapter.records:
        row = dict(row)
        row['path'] = Path(row['path']).name.split('-')[0] if row.get('path', '').endswith('.partial') else Path(row['path']).name
        if row.get('command') == 'probe':
            row['argv'] = row['argv'][:2] + ['$SCRIPT'] + ['$CANARY' for _ in row['argv'][3:]]
        # Output that echoes the (randomly named) job folder hashes differently; the bytes
        # themselves are compared through read_record with the folder normalized.
        row.pop('sha256', None)
        rows.append(row)
    return normalize(rows)


def staged(adapter):
    if adapter.staging is None or not adapter.staging.exists():
        return None
    out = []
    for path in sorted(adapter.staging.rglob('*')):
        out.append([str(path.relative_to(adapter.staging)), path.stat().st_mode & 0o7777])
    return out


async def run_case(cls, workspace, job_id):
    adapter = cls(workspace, job_id)
    result = {}
    try:
        result['prepare'] = outcome_value(await capture(adapter.prepare()))
        application = None
        if result['prepare'][0] == 'ok':
            import re as _re
            JOB_DIRS.insert(0, (json.dumps(_re.escape(str(adapter.scratch)))[1:-1], '$JOB_RE'))
            JOB_DIRS.insert(1, (str(adapter.scratch), '$JOB'))
            result['environment'] = normalize(adapter._environment())
            result['policy'] = normalize(adapter._policy())
            result['staged'] = staged(adapter)
            result['source_fingerprint'] = adapter.source_fingerprint
            proof = dict(adapter.confinement_proof)
            proof.pop('policy_sha256', None)
            result['confinement'] = proof
            if MODE_HANG[0]:
                adapter.cancel_event = asyncio.Event()
                task = asyncio.ensure_future(adapter.analyze())
                await asyncio.sleep(1.5)
                adapter.cancel_event.set()
                result['cancelled'] = outcome_value(await capture(task))
                result['cancel_cleanup'] = adapter.cleanup_proof.get('confirmed')
                adapter.cancel_event.clear()
            application = await capture(adapter.analyze())
            result['analyze'] = outcome_value(application)
            if application[0] == 'ok':
                view = await capture(adapter.view(application[1]))
                result['view'] = outcome_value(view)
                seed = {'kind': 'channel', 'value': 'earendel:export-note', 'match': 'exact', 'case_sensitive': True}
                result['trace'] = outcome_value(await capture(adapter.trace(application[1], seed)))
                result['trace_bad_seed'] = outcome_value(await capture(adapter.trace(application[1], {'kind': 'shell'})))
                for label in ('application', 'view', 'trace', 'missing'):
                    result['read_' + label] = outcome_value(await capture(_sync(adapter.read_record, label)))
            result['records'] = records(adapter)
    finally:
        result['close'] = outcome_value(await capture(adapter.close()))
        result['cleanup'] = {k: v for k, v in normalize(adapter.cleanup_proof).items() if k != 'processes'}
        # How many short-lived detached workers are seen before their parent exits is timing:
        # compare that every owned process is gone, not how many were caught.
        result['cleanup_processes'] = bool(adapter.cleanup_proof.get('processes'))
        result['scratch_removed'] = not (adapter.scratch and adapter.scratch.exists())
    return result


async def _sync(function, *args):
    return function(*args)


async def capture(awaitable):
    import rea_adapter
    try:
        return ('ok', await awaitable)
    except rea_adapter.ReaError as error:
        return ('rea', error.reason, error.detail)
    except BaseException as error:  # noqa: BLE001
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        return ('raise', type(error).__name__, str(error))


def outcome_value(pair):
    if pair[0] == 'ok':
        return ('ok', normalize(pair[1]))
    if pair[0] == 'rea':
        detail = normalize(pair[2])
        if isinstance(detail, dict) and 'output_path' in detail:
            detail['output_path'] = Path(detail['output_path']).name.split('-')[0]
        return ('rea', pair[1], detail)
    return pair[:2]


def static_sources(rng, count):
    pieces = ["require('./a.js')", "require('../x.js')", "require(\"../../x\")", "import x from '/abs.js'",
              "import y from 'pkg'", "import('file:///etc/passwd')", "import './side.js'", "from '..\\\\x'",
              "export * from './deep/../ok.js'", "require ( '.\\\\..\\\\up' )", "import\t'./tab.js'",
              "const s = 'require(\"../not-code\")'", "requires('../no')", "import(`../template`)",
              "from'./compact.js'", "import'../compact.js'", "// require('../comment')", "é require('./é.js')"]
    for _ in range(count):
        files = {}
        for name in rng.sample(['main.cjs', 'src/a.js', 'src/deep/b.mjs', 'lib/c.ts', 'README.md'], rng.randint(1, 4)):
            files[name] = '\n'.join(rng.choice(pieces) for _ in range(rng.randint(1, 4))) + '\n'
        if rng.random() < 0.4:
            main = rng.choice(['main.cjs', '../x.js', '/abs', 'C:\\x', 'http:x', 'src/../main.cjs', '', 7, None,
                               'a\\..\\b', '\\abs', 'ok_1:'])
            files['package.json'] = json.dumps({'main': main}) if rng.random() < 0.9 else rng.choice(['[1]', '{', '"x"'])
        yield files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--node', required=True)
    parser.add_argument('--static', type=int, default=3000)
    parser.add_argument('--seed', type=int, default=3)
    parser.add_argument('--parts', default='manifest,run,static')
    args = parser.parse_args()
    scratch = Path(args.scratch).resolve()
    (scratch / 'tmp').mkdir(parents=True, exist_ok=True)
    os.environ['TMPDIR'] = str(scratch / 'tmp')
    import tempfile
    tempfile.tempdir = None
    import rea_adapter
    import glue
    python_cls = rea_adapter.ReaAdapter
    glue.install()
    rust_cls = rea_adapter.ReaAdapter
    from developer_workspace import Workspace
    differences, counts = [], {}

    def compare(kind, name, expected, actual):
        counts[kind] = counts.get(kind, 0) + 1
        if expected != actual:
            differences.append((kind, name, expected, actual))

    # -- manifest -------------------------------------------------------------------------------
    target = scratch / 'target'
    if target.exists():
        shutil.rmtree(target)
    target.mkdir()
    spec = json.loads((ROOT / 'tests/fixtures/rea/ear-104-fixture-v1.json').read_text())
    for row in spec['files']:
        p = target / row['path']
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(row['content_utf8'])
    workspace = Workspace(target)
    trees = scratch / 'trees'
    trees.mkdir(exist_ok=True)
    parts = args.parts.split(',')
    for name, mutate in (manifest_variants() if 'manifest' in parts else []):
        root, manifest = build_tree(trees, 'm', args.node)
        mutate(root, copy.deepcopy(manifest))
        os.environ['EARENDEL_REA_TOOLS_DIR'] = str(root)
        results = []
        for cls in (python_cls, rust_cls):
            adapter = cls(workspace, 'manifest-' + name.replace('_', '-'))
            got = outcome(adapter._check_tool_manifest)
            results.append(('ok', normalize(adapter.tool_manifest)) if got[0] == 'ok' else got)
        compare('manifest', name, *results)

    # -- run ------------------------------------------------------------------------------------
    modes = ['hang', 'ok', 'ok_big', 'indent', 'crlf', 'invalid_json', 'error_field', 'no_subject', 'no_staging',
             'wrong_parent', 'exit3', 'overflow', 'stderr_large', 'detached']
    for mode in (modes if 'run' in parts else []):
        root, _ = build_tree(trees, 'run-' + mode, args.node, mode)
        os.environ['EARENDEL_REA_TOOLS_DIR'] = str(root)
        MODE_HANG[0] = mode == 'hang'
        JOB_DIRS[:] = [(str(root), '$REA_TOOLS'), (str(target), '$TARGET')]
        expected = asyncio.run(run_case(python_cls, workspace, 'run-' + mode))
        JOB_DIRS[:] = [(str(root), '$REA_TOOLS'), (str(target), '$TARGET')]
        actual = asyncio.run(run_case(rust_cls, workspace, 'run-' + mode))
        compare('run', mode, expected, actual)
        RUN_OUTCOMES.append((mode, {k: (v[0] if isinstance(v, (list, tuple)) and v else v) for k, v in expected.items()
                                    if k in ('prepare', 'cancelled', 'analyze', 'view', 'trace', 'close')}))

    # -- static -------------------------------------------------------------------------------------
    rng = random.Random(args.seed)
    for index, files in enumerate(static_sources(rng, args.static if 'static' in parts else 0)):
        case = scratch / 'static'
        if case.exists():
            shutil.rmtree(case)
        case.mkdir()
        for name, content in files.items():
            (case / name).parent.mkdir(parents=True, exist_ok=True)
            (case / name).write_text(content, encoding='utf-8')
        rows = [{'path': name, 'bytes': len(content.encode()), 'sha256': sha(content.encode())}
                for name, content in sorted(files.items())]
        results = []
        for cls in (python_cls, rust_cls):
            adapter = cls(workspace, 'static-test')
            adapter.staging = case
            adapter.source_rows = rows
            results.append(outcome(adapter._validate_static_paths))
        compare('static', index, *results)

    for kind, n in sorted(counts.items()):
        print(f'{n:8d}  {kind}')
    for name, outcome_row in RUN_OUTCOMES:
        print('   run', name, outcome_row)
    for kind, name, expected, actual in differences[:12]:
        print('DIFF', kind, name)
        if isinstance(expected, dict):
            for key in sorted(set(expected) | set(actual)):
                if expected.get(key) != actual.get(key):
                    a, b = expected.get(key), actual.get(key)
                    if isinstance(a, str) and isinstance(b, str):
                        import difflib
                        a = [l for l in difflib.ndiff(a.splitlines(), b.splitlines()) if l[:1] in '+-?']
                        b = ''
                    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
                        for i, (x, y) in enumerate(zip(a, b)):
                            if x != y:
                                keys = sorted(set(x) | set(y)) if isinstance(x, dict) and isinstance(y, dict) else [None]
                                for k in keys:
                                    if k is None or x.get(k) != y.get(k):
                                        print('  ', key, i, k, '\n     python:', repr(x if k is None else x.get(k))[:400],
                                              '\n     rust:  ', repr(y if k is None else y.get(k))[:400])
                        continue
                    print('  ', key, '\n     python:', repr(a)[:1500], '\n     rust:  ', repr(b)[:700])
        else:
            print('   python:', repr(expected)[:700], '\n   rust:  ', repr(actual)[:700])
    print(f'{sum(counts.values())} cases, {len(differences)} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
