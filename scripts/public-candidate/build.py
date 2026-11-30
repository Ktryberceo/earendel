"""Build and audit a local bare Git repository. Diagnostics must never quote inputs."""
from collections import Counter
from contextlib import contextmanager
from functools import cache
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CONFIG = Path(__file__).resolve().parent
MAIN = 'refs/heads/main'
ENV = {key: value for key, value in os.environ.items()
       if not key.startswith(('GIT_', 'GITLEAKS_'))}
ENV.update(GIT_NO_REPLACE_OBJECTS='1', GIT_CONFIG_NOSYSTEM='1',
           GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0')


class Failed(Exception):
    pass


def require(condition, check):
    if not condition:
        raise Failed(check)


def run(cwd, args, check, data=None):
    result = subprocess.run(args, cwd=cwd, input=data, capture_output=True, env=ENV)
    require(result.returncode == 0, check)
    if check == 'git fsck':
        require(not result.stderr.strip(), check)
    return result.stdout


def git(repo, *args, check='git object read', data=None):
    return run(repo, ['git', *args], check, data)


def refs(repo):
    return dict(line.split(' ', 1) for line in git(repo, 'for-each-ref',
                '--format=%(refname) %(objectname)').decode().splitlines())


def literals(paths_file, replace_file):
    paths = []
    for line in paths_file.read_bytes().split(b'\n'):
        line = line.rstrip(b'\r')
        if not line or line.startswith(b'#'):
            continue
        require(not line.startswith((b'regex:', b'glob:')) and b'==>' not in line,
                'paths must be literal repository-relative prefixes')
        parts = line.removeprefix(b'literal:').removesuffix(b'/').split(b'/')
        require(all(part not in (b'', b'.', b'..') and b'\x00' not in part for part in parts),
                'invalid path prefix')
        paths.append(tuple(parts))
    needles = {}
    for line in replace_file.read_bytes().split(b'\n'):
        old = line.rstrip(b'\r').rsplit(b'==>', 1)[0]
        require(not old.startswith((b'regex:', b'glob:')), 'replacements must be literal strings')
        old = old.removeprefix(b'literal:')
        if old:
            needles[old] = sha256(old).digest()
    require(paths and needles, 'empty private input')
    return tuple(paths), needles


@contextmanager
def object_reader(repo):
    with subprocess.Popen(['git', 'cat-file', '--batch'], cwd=repo, env=ENV,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        def read(oid):
            proc.stdin.write(oid + b'\n')
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            require(len(header) == 3 and header[0] == oid, 'git object read')
            body = proc.stdout.read(int(header[2]))
            require(proc.stdout.read(1) == b'\n', 'git object read')
            return header[1], body
        try:
            yield read
        finally:
            proc.stdin.close()
            proc.stdout.close()


def inventory(repo, paths, *, reject_paths=False):
    """Follow prefixes in each historical root, including refs pointing directly to trees."""
    roots = set(git(repo, 'log', '--all', '--format=%T').splitlines())
    tips = refs(repo).values()
    peeled = git(repo, 'cat-file', '--batch-check=%(objectname) %(objecttype)',
                 data=b''.join(t.encode() + b'^{}\n' for t in tips)).splitlines()
    roots.update(row.split()[0] for row in peeled if row.endswith(b' tree'))
    width = 32 if git(repo, 'rev-parse', '--show-object-format').strip() == b'sha256' else 20
    found = set()
    with object_reader(repo) as read:
        @cache
        def visit(oid, remaining):
            kind, tree = read(oid)
            require(kind == b'tree', 'tree inventory')
            offset = 0
            while offset < len(tree):
                split = tree.index(b' ', offset)
                end = tree.index(b'\0', split)
                mode, name = tree[offset:split], tree[split + 1:end]
                offset = end + 1 + width
                child = tree[end + 1:offset].hex().encode()
                suffixes = tuple(p[1:] for p in remaining if p[0] == name)
                whole = not remaining or () in suffixes
                if whole:
                    require(not reject_paths, 'removed path')
                if mode == b'40000' and (whole or suffixes):
                    visit(child, () if whole else suffixes)
                elif whole and mode != b'160000':
                    found.add(child)
        for root in roots:
            visit(root, paths)
        visit.cache_clear()
    return found


def inspect_objects(repo, removed, needles, emails):
    index = git(repo, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname) %(objecttype)').splitlines()
    counts = Counter()
    with object_reader(repo) as read:
        for row in index:
            oid, kind = row.split()
            require(oid not in removed, 'removed blob still in object store')
            counts[kind.decode()] += 1
            if kind not in (b'blob', b'commit', b'tag'):
                continue
            _, body = read(oid)
            if kind != b'blob':
                headers, separator, body = body.partition(b'\n\n')
                require(separator, 'malformed message')
                for line in headers.splitlines():
                    if line.startswith((b'author ', b'committer ', b'tagger ')):
                        addr = line.rpartition(b'<')[2].partition(b'>')[0]
                        require(addr in emails, 'identity outside allowed addresses')
            for needle, digest in needles.items():
                start = body.find(needle)
                if start >= 0 and sha256(body[start:start + len(needle)]).digest() == digest:
                    raise Failed('blob text remains' if kind == b'blob' else 'message text remains')
    return counts


def scan(repo, scratch):
    # A raw Gitleaks report may contain commit messages, names and fragments. Publish only rule/file.
    raw = scratch / 'raw.json'
    run(scratch, ['gitleaks', 'git', '--log-opts=--all', '--no-banner', '--redact',
                  '--report-format=json', '--report-path', raw, '--exit-code=0', repo], 'gitleaks execution')
    findings = [(item['RuleID'], item['File']) for item in json.loads(raw.read_text())]
    allowed = [tuple(row.split('\t')) for row in (CONFIG / 'gitleaks-allowlist.tsv').read_text().splitlines()]
    return findings, Counter(allowed) == Counter(findings)


def build(output, mailmap, replace, paths_file):
    policy = json.loads((CONFIG / 'policy.json').read_text())
    selected = set(policy['refs'])
    emails = {addr.encode() for addr in policy['emails']}
    require(MAIN in selected and emails, 'invalid public policy')
    paths, needles = literals(paths_file, replace)
    source = Path.cwd()
    leakfile = Path(str(output) + '.gitleaks.json')
    report = Path(str(output) + '.report.json')
    require(all(not os.path.lexists(p) for p in (output, report, leakfile)), 'output or report already exists')
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.candidate-') as tmp:
        scratch = Path(tmp)
        mirror = scratch / 'private.git'
        git(source, 'clone', '--mirror', '--no-local', '--', source, mirror, check='mirror clone')
        source_refs = refs(mirror)
        require(source_refs == refs(source) and selected <= source_refs.keys(), 'source refs missing or changed')
        private_ids = git(mirror, 'hash-object', '--no-filters', '--', mailmap, replace, paths_file)
        presence = git(mirror, 'cat-file', '--batch-check', data=private_ids)
        require(all(row.endswith(b' missing') for row in presence.splitlines()),
                'private input already in source history')
        # Blobs that ever lived under a sealed prefix must be gone under every name. The other removed
        # paths are bulk leftovers (old output folders) that hold byte-identical copies of ordinary
        # source files, which stay public at their own paths: for those the paths must be gone, not the
        # content. Without a `sealed` list every removed path is sealed.
        sealed = [tuple(prefix.encode().rstrip(b'/').split(b'/')) for prefix in policy.get('sealed', [])]
        strict = tuple(path for path in paths if any(path[:len(prefix)] == prefix for prefix in sealed)) if sealed else paths
        require(strict or not sealed, 'no removed path under a sealed prefix')
        removed = inventory(mirror, strict) if strict else set()
        git(mirror, 'config', '--remove-section', 'remote.origin')
        git(mirror, 'symbolic-ref', 'HEAD', MAIN)
        for ref in source_refs.keys() - selected:
            git(mirror, 'update-ref', '--no-deref', '-d', ref)
        git(mirror, 'filter-repo', '--force', '--replace-refs', 'delete-no-add', '--mailmap', mailmap,
            '--replace-text', replace, '--replace-message', replace, '--invert-paths', '--paths-from-file',
            paths_file, check='history rewrite')
        require(set(refs(mirror)) == selected, 'unexpected rewritten refs')
        # Transfer only the rewritten refs into a fresh store, leaving rewrite maps and metadata behind.
        candidate = scratch / 'public.git'
        fmt = git(mirror, 'rev-parse', '--show-object-format').decode().strip()
        git(scratch, 'init', '--bare', '--initial-branch=main', '--object-format=' + fmt, candidate)
        git(candidate, 'fetch', '--no-write-fetch-head', '--no-tags', mirror,
            *[f'{ref}:{ref}' for ref in sorted(selected)], check='candidate transfer')
        require(refs(candidate) == refs(mirror) and not git(candidate, 'remote'), 'candidate refs or remotes')
        require(not git(candidate, 'fsck', '--full', '--strict', '--no-reflogs', check='git fsck'), 'git fsck')
        inventory(candidate, paths, reject_paths=True)
        counts = inspect_objects(candidate, removed, needles, emails)
        findings, accepted = scan(candidate, scratch)
        # Link completed reports exclusively; never overwrite another run's files.
        def publish_json(path, value):
            staging = scratch / path.name
            staging.write_text(json.dumps(value, indent=2) + '\n')
            os.link(staging, path)
        publish_json(leakfile, [{'RuleID': rule, 'File': file} for rule, file in sorted(findings)])
        require(accepted, f'gitleaks allowlist mismatch ({len(findings)} findings)')
        summary = {'refs': sorted(selected), 'HEAD': git(candidate, 'rev-parse', 'HEAD').decode().strip(),
                   'objects': counts, 'private_blob_ids_checked': len(removed), 'gitleaks_findings': len(findings),
                   'passed': ['refs', 'removed paths', 'removed blob IDs', 'identities', 'blob and message hashes',
                              'fsck', 'gitleaks allowlist', 'no remote']}
        publish_json(report, summary)
        candidate.rename(output)
    print('Public candidate verified. Reports are beside the bare repository.')


if __name__ == '__main__':
    try:
        os.umask(0o077)
        build(*(Path(p).absolute() for p in sys.argv[1:]))
    except Failed as error:
        sys.exit(f'Public candidate failed: {error}')
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f'Public candidate failed: input, report or tool error ({type(error).__name__})')
