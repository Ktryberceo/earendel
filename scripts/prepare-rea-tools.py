#!/usr/bin/env python3
"""Explicit EAR-104 private preparation. Never invoked implicitly by a job.

Network is needed here only; runtime preflight never downloads. Uses a frozen
Node release-key keyring and gpgv, keeps provenance/lock/notices, and disables
npm lifecycle scripts and optional dependencies. Output must not exist.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.request

NODE_VERSION = '24.19.0'
NODE_FILE = 'node-v24.19.0-darwin-arm64.tar.xz'
NODE_SHA256 = '3f1cf157479c1480352083105e13faf9d008ede98e7e157746b6df940d197b94'
REA_VERSION = '6.5.0'
REA_SHA256 = '531717a06e92ca651aab52691190f916fac044272c01f875e22c5e293218e699'
KEYS_COMMIT = '481637f813e912c4aa3622d7964ab426c97b8e8d'

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def run(argv, *, env=None, timeout=180):
    p = subprocess.run(argv, capture_output=True, env=env, timeout=timeout)
    if p.returncode:
        raise RuntimeError('preparation_command_failed: ' + Path(argv[0]).name + ': ' + p.stderr.decode(errors='replace')[-2000:])
    return p.stdout.decode().strip(), p.stderr.decode(errors='replace')

def fetch(url, path):
    with urllib.request.urlopen(url, timeout=90) as response, path.open('xb') as output:
        shutil.copyfileobj(response, output)
    return {'url': url, 'bytes': path.stat().st_size, 'sha256': digest(path)}

def tree_rows(root):
    rows = []
    for p in sorted(root.rglob('*')):
        relative = p.relative_to(root).as_posix()
        if p.is_symlink():
            destination = p.resolve(strict=True)
            destination.relative_to(root.resolve())
            rows.append({'path': relative, 'link': os.readlink(p)})
        elif p.is_file():
            rows.append({'path': relative, 'bytes': p.stat().st_size, 'sha256': digest(p),
                         'mode': stat.S_IMODE(p.stat().st_mode)})
    return rows

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--skill', type=Path, required=True)
    parser.add_argument('--gpgv', default=shutil.which('gpgv'))
    args = parser.parse_args()
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise SystemExit('rea_prerequisite_missing: pinned platform darwin-arm64 required')
    if not args.gpgv or not args.skill.is_file():
        raise SystemExit('rea_prerequisite_missing: gpgv and product skill required')
    root = args.output.absolute()
    if root.exists() or root.is_symlink():
        raise SystemExit('preparation_output_exists')
    root.mkdir(parents=True, mode=0o700)
    (root / '.earendel-rea-preparation-owned').write_text('EAR-104-I01\n')
    provenance = root / 'provenance'
    provenance.mkdir(mode=0o700)
    scratch = Path(tempfile.mkdtemp(prefix='.preparation-', dir=root))
    os.chmod(scratch, 0o700)
    receipt = {'schema': 1, 'node_version': NODE_VERSION, 'rea_version': REA_VERSION,
               'keyring_commit': KEYS_COMMIT, 'downloads': {}, 'scripts_disabled': True,
               'optional_omitted': True, 'dev_omitted': True, 'target_executed': False}
    try:
        base = 'https://nodejs.org/dist/v' + NODE_VERSION + '/'
        for name in ('SHASUMS256.txt', 'SHASUMS256.txt.sig'):
            receipt['downloads'][name] = fetch(base + name, provenance / name)
        keyring = provenance / 'node-release-keys.kbx'
        receipt['downloads']['keyring'] = fetch('https://raw.githubusercontent.com/nodejs/release-keys/' + KEYS_COMMIT + '/gpg/pubring.kbx', keyring)
        ghome = scratch / 'gnupg'
        ghome.mkdir(mode=0o700)
        signed, signature_log = run([args.gpgv, '--homedir', str(ghome), '--keyring', str(keyring), '--status-fd', '1', str(provenance / 'SHASUMS256.txt.sig'), str(provenance / 'SHASUMS256.txt')])
        if '[GNUPG:] VALIDSIG ' not in signed:
            raise RuntimeError('node_signature_not_valid')
        (provenance / 'node-signature.txt').write_text(signed + '\n' + signature_log)
        receipt['node_signature'] = next(line for line in signed.splitlines() if 'VALIDSIG ' in line)
        sums = dict((line.split()[1].lstrip('*'), line.split()[0]) for line in (provenance / 'SHASUMS256.txt').read_text().splitlines())
        if sums.get(NODE_FILE) != NODE_SHA256:
            raise RuntimeError('node_signed_checksum_mismatch')
        node_tar = scratch / NODE_FILE
        receipt['downloads']['node'] = fetch(base + NODE_FILE, node_tar)
        if digest(node_tar) != NODE_SHA256:
            raise RuntimeError('node_digest_mismatch')
        with tarfile.open(node_tar) as tf:
            tf.extractall(scratch, filter='data')
        shutil.move(str(scratch / NODE_FILE.removesuffix('.tar.xz')), root / 'node')
        rea_tar = scratch / 'rea.tgz'
        receipt['downloads']['rea'] = fetch('https://registry.npmjs.org/rea-agents/-/rea-agents-' + REA_VERSION + '.tgz', rea_tar)
        if digest(rea_tar) != REA_SHA256:
            raise RuntimeError('rea_digest_mismatch')
        with tarfile.open(rea_tar) as tf:
            tf.extractall(scratch, filter='data')
        shutil.move(str(scratch / 'package'), root / 'rea')
        environment = {'PATH': str(root / 'node/bin') + ':/usr/bin:/bin', 'HOME': str(scratch),
                       'TMPDIR': str(scratch), 'LANG': 'en_US.UTF-8', 'npm_config_cache': str(scratch / 'npm-cache'),
                       'npm_config_ignore_scripts': 'true', 'npm_config_audit': 'false', 'npm_config_fund': 'false'}
        npm_argv = [str(root / 'node/bin/node'), str(root / 'node/lib/node_modules/npm/bin/npm-cli.js'),
                    'install', '--prefix', str(root / 'rea'), '--ignore-scripts', '--omit=optional', '--omit=dev', '--no-audit', '--no-fund']
        out, err = run(npm_argv, env=environment, timeout=300)
        (provenance / 'npm-install.txt').write_text(out + '\n' + err)
        compiler, _ = run(['/usr/bin/xcrun', '--find', 'swiftc'])
        sdk, _ = run(['/usr/bin/xcrun', '--show-sdk-path'])
        compiler = str(Path(compiler).absolute())
        sdk = str(Path(sdk).resolve(strict=True))
        toolchain = Path(compiler).parent
        # swiftc is the swift-driver executable and launches these exact helpers.
        helpers = [compiler, str(toolchain / 'swift-frontend'), str(toolchain / 'swift-driver'), str(toolchain / 'clang'), str(toolchain / 'ld'), '/bin/ps']
        helpers = list(dict.fromkeys(str(Path(p).resolve(strict=True)) for p in helpers))
        receipt['compiler'] = {'path': compiler, 'sha256': digest(compiler),
                               'version': run([compiler, '--version'])[0], 'sdk': sdk,
                               'sdk_settings_sha256': digest(Path(sdk) / 'SDKSettings.json')}
        receipt['executables'] = [{'path': p, 'sha256': digest(p)} for p in helpers]
        (root / 'helpers').mkdir()
        shutil.copyfile('/bin/ps', root / 'helpers/ps')
        os.chmod(root / 'helpers/ps', 0o755)
        receipt['ps_copy'] = {'path': 'helpers/ps', 'source': '/bin/ps', 'sha256': digest('/bin/ps'), 'mode': 0o755}
        reader = root / 'helpers/process-token-reader'
        reader_sources = [root / 'rea/bridge/process/ProcessRunTokenReader.swift',
                          root / 'rea/bridge/process/ProcessRunTokenReaderMain.swift']
        compile_env = {'PATH': '/usr/bin:/bin', 'HOME': str(scratch), 'TMPDIR': str(scratch),
                       'SDKROOT': sdk, 'CLANG_MODULE_CACHE_PATH': str(scratch / 'swift-cache')}
        run([compiler, '-sdk', sdk, '-module-cache-path', str(scratch / 'swift-cache'),
             *map(str, reader_sources), '-o', str(reader)], env=compile_env, timeout=30)
        receipt['reader'] = {'path': 'helpers/process-token-reader', 'sha256': digest(reader),
                             'sources': [{'path': str(p.relative_to(root)), 'sha256': digest(p)} for p in reader_sources]}
        llbuild = Path('/Applications/Xcode.app/Contents/SharedFrameworks/llbuild.framework/Versions/A/llbuild')
        receipt['compiler_libraries'] = ([{'path': str(llbuild), 'sha256': digest(llbuild)}] if llbuild.is_file() else [])
        (root / 'instructions').mkdir()
        shutil.copyfile(args.skill, root / 'instructions/SKILL.md')
        notices = []
        for package in sorted((root / 'rea/node_modules').rglob('package.json')):
            if package.parent.name.startswith('.'):
                continue
            data = json.loads(package.read_text())
            if not data.get('name') or not data.get('version'):
                continue
            texts = []
            for p in package.parent.iterdir():
                if p.is_file() and p.name.lower().startswith(('license', 'licence', 'copying', 'notice')):
                    texts.append({'path': str(p.relative_to(root)), 'sha256': digest(p)})
            notices.append({'name': data['name'], 'version': data['version'], 'license': data.get('license'), 'notices': texts})
        (provenance / 'dependency-notices.json').write_text(json.dumps(notices, indent=2) + '\n')
        receipt['lock_sha256'] = digest(root / 'rea/package-lock.json')
        receipt['skill_sha256'] = digest(root / 'instructions/SKILL.md')
        receipt['node_executable'] = 'node/bin/node'
        receipt['cli'] = 'rea/scripts/rea.mjs'
        receipt['prepared'] = True
        (provenance / 'preparation.json').write_text(json.dumps(receipt, indent=2) + '\n')
    finally:
        # Only the unique scratch directory created above is disposable.
        if scratch.parent == root and scratch.name.startswith('.preparation-'):
            shutil.rmtree(scratch)
    manifest = {**receipt, 'files': tree_rows(root)}
    manifest['tree_sha256'] = hashlib.sha256(json.dumps(manifest['files'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    os.chmod(root / 'manifest.json', 0o600)
    print(json.dumps({'output': str(root), 'manifest_sha256': digest(root / 'manifest.json'),
                      'tree_sha256': manifest['tree_sha256'], 'signature': receipt['node_signature']}))

if __name__ == '__main__':
    main()
