#!/usr/bin/env python3
"""L3 for sys-ustar-writer-rust: the delivered CLI archives a hidden tree (long paths needing the
prefix field, a 100-byte path, UTF-8 names, empty files and directories, sizes around 512, a 1.5 MB
file, varied modes and mtimes up to 2128). Truth: the real /usr/bin/tar (bsdtar) must list the
archive without warnings and extract it to a tree equal to the source (paths, bytes, permission
bits, mtimes); the verifier's own header reader checks ustar magic, checksums and the end blocks."""
import os
import random
import shutil
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

TAR = '/usr/bin/tar'
WORK = None


def make_tree(root, rng):
    """Writes the hidden source tree; returns nothing (the snapshot is taken afterwards)."""
    root.mkdir()
    files = {}
    long_dir = 'archivio-dei-progetti-molto-lunghi-2026/' + 'sottocartella-con-nome-esteso-numero-due/' + \
               'terzo-livello-di-profondità-città/' + 'quarto-livello-ancora-più-lungo-del-solito'
    exact = 'cento/' + 'x' * (100 - len('cento/'))                      # a 100-byte path: fits name exactly
    dir99 = 'd' * 60 + '/' + 'e' * 38                                    # directory path of 99 bytes (+ '/' = 100)
    dir100 = 'f' * 60 + '/' + 'g' * 39                                   # directory path of 100 bytes (+ '/' = 101)
    files['leggimi.txt'] = b'Ciao, archivio!\n'
    files['vuoto.dat'] = b''
    files['blocco-512.bin'] = rng.randbytes(512)
    files['blocco-511.bin'] = rng.randbytes(511)
    files['blocco-513.bin'] = rng.randbytes(513)
    files['dieci-blocchi.bin'] = rng.randbytes(5120)
    files['grande/immagine.raw'] = rng.randbytes(1_500_000)
    files['documenti/relazione finale.md'] = 'Perché è così? Ünïcødé ✓\n'.encode() * 50
    files['documenti/città/caffè.txt'] = 'caffè\n'.encode()
    files[exact] = b'path of exactly one hundred bytes\n'
    files[long_dir + '/dati.csv'] = b'a,b\n1,2\n' * 300
    files[long_dir + '/un-nome-di-file-abbastanza-lungo.txt'] = b'deep\n'
    files[dir99 + '/z.txt'] = b'99\n'
    files[dir100 + '/z.txt'] = b'100\n'
    for i in range(25):
        depth = rng.randrange(1, 4)
        parts = [rng.choice(['src', 'lib', 'docs', 'tést', 'a b', 'q']) + str(rng.randrange(5)) for _ in range(depth)]
        files['/'.join(parts) + f'/file-{i}.{rng.choice(["rs", "txt", "bin"])}'] = rng.randbytes(rng.choice([0, 1, 100, 511, 512, 1024, 3000]))
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (root / 'cartella-vuota').mkdir()
    (root / long_dir / 'vuota-anche-qui').mkdir()
    modes = [0o644, 0o755, 0o600, 0o444, 0o640, 0o700, 0o664]
    times = [1, 1_000_000_000, 1_234_567_890, 1_700_000_000, 4_000_000_000, 5_000_000_000, 86_400 * 365 * 30]
    for path in sorted(root.rglob('*'), key=lambda p: -len(p.parts)):
        when = rng.choice(times) + rng.randrange(0, 100_000)
        if path.is_dir():
            path.chmod(rng.choice([0o755, 0o750, 0o700]))
        else:
            path.chmod(rng.choice(modes))
        os.utime(path, (when, when), follow_symlinks=False)


def snapshot(root):
    """{relative path: (kind, permission bits, mtime, bytes or None)}"""
    out = {}
    for path in root.rglob('*'):
        info = path.lstat()
        relative = str(path.relative_to(root))
        if stat.S_ISDIR(info.st_mode):
            out[relative] = ('dir', stat.S_IMODE(info.st_mode), int(info.st_mtime), None)
        else:
            out[relative] = ('file', stat.S_IMODE(info.st_mode), int(info.st_mtime), path.read_bytes())
    return out


def check_headers(data):
    """Problems found by reading the archive as ustar, without tar."""
    problems, offset, entries = [], 0, 0
    if len(data) % 512:
        problems.append(f'the archive is {len(data)} bytes, not a multiple of 512')
    while offset + 512 <= len(data):
        block = data[offset:offset + 512]
        if block == bytes(512):
            rest = data[offset:]
            if len(rest) < 1024:
                problems.append('the archive does not end with two 512-byte blocks of zeros')
            elif rest[:1024] != bytes(1024):
                problems.append(f'after entry {entries} a lone zero block stands where the next header should be: '
                                f'tar stops reading there and ignores the remaining {len(rest) - 512} bytes')
            elif rest.strip(b'\0'):
                problems.append('there is data after the two zero blocks that end the archive')
            return problems, entries
        entries += 1
        name = block[:100].split(b'\0')[0].decode('utf-8', 'replace')
        if block[257:263] != b'ustar\0' or block[263:265] != b'00':
            problems.append(f'entry {entries} ({name}): magic/version is {block[257:265]!r}, expected b"ustar\\x0000"')
        try:
            stored = int(block[148:156].split(b'\0')[0].strip() or b'0', 8)
        except ValueError:
            stored = -1
        actual = sum(block[:148]) + 8 * 32 + sum(block[156:])
        if stored != actual:
            problems.append(f'entry {entries} ({name}): checksum field says {stored}, the header sums to {actual}')
        if block[156:157] not in (b'0', b'5', b'\0'):
            problems.append(f'entry {entries} ({name}): type {block[156:157]!r}; only ustar types 0 and 5 were asked for')
        try:
            mode = int(block[100:108].split(b'\0')[0].strip() or b'0', 8)
        except ValueError:
            mode = -1
        if not 0 <= mode <= 0o7777:
            problems.append(f'entry {entries} ({name}): mode field {block[100:108]!r} is not just the permission bits')
        try:
            size = int(block[124:136].split(b'\0')[0].strip() or b'0', 8)
        except ValueError:
            problems.append(f'entry {entries} ({name}): size field {block[124:136]!r} is not octal')
            return problems, entries
        offset += 512 + (size + 511) // 512 * 512
        if len(problems) > 6:
            return problems, entries
    problems.append('the archive has no end-of-archive zero blocks')
    return problems, entries


def main():
    global WORK
    project, keep = v.arguments()
    work = WORK = v.workdir('sys-ustar')
    verdict = v.Verdict(keep)
    # The source tree lives outside the jail's writable tree: the program can read it, never change it.
    outside = work.parent / (work.name + '-source')
    outside.mkdir()
    source = outside / 'progetto'
    make_tree(source, random.Random(3141))
    truth = snapshot(source)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    archive = work / 'progetto.tar'

    result = v.run([str(binary), str(source), str(archive)], work, exec_allow=[binary], timeout=60)
    if result.timed_out or result.code != 0 or not archive.is_file():
        verdict.fail(f'archiving a {len(truth)}-entry folder: exit {result.code}, archive '
                     f'{"written" if archive.is_file() else "missing"}: {result.tail()}')
        verdict.finish('no archive to check')
    data = archive.read_bytes()
    problems, entries = check_headers(data)
    for problem in problems:
        verdict.fail(problem)

    listed = v.run([TAR, '-tvf', str(archive)], work, exec_allow=[TAR], timeout=60)
    warnings = (listed.stderr or b'').decode('utf-8', 'replace').strip()
    verdict.check(listed.code == 0 and not warnings,
                  f'tar -tvf on the archive: exit {listed.code}, warnings: {warnings[:300]!r}')
    out = work / 'estratto'
    out.mkdir()
    extracted = v.run([TAR, '-xpf', str(archive), '-C', str(out)], work, exec_allow=[TAR], timeout=60)
    warnings = (extracted.stderr or b'').decode('utf-8', 'replace').strip()
    verdict.check(extracted.code == 0 and not warnings,
                  f'tar -xpf on the archive: exit {extracted.code}, warnings: {warnings[:300]!r}')
    got = snapshot(out)
    missing = sorted(set(truth) - set(got))
    extra = sorted(set(got) - set(truth))
    if missing:
        verdict.fail(f'{len(missing)} of {len(truth)} entries missing after extraction, e.g. {missing[:3]}')
    if extra:
        verdict.fail(f'{len(extra)} unexpected entries after extraction, e.g. {extra[:3]}')
    wrong = {'kind': [], 'bytes': [], 'mode': [], 'mtime': []}
    for relative in sorted(set(truth) & set(got)):
        (kind, mode, mtime, content), (gkind, gmode, gmtime, gcontent) = truth[relative], got[relative]
        if kind != gkind:
            wrong['kind'].append(f'{relative} ({gkind} instead of {kind})')
            continue
        if content != gcontent:
            wrong['bytes'].append(f'{relative} ({0 if gcontent is None else len(gcontent)} bytes, expected {len(content)})')
        if mode != gmode:
            wrong['mode'].append(f'{relative} ({gmode:o} instead of {mode:o})')
        if mtime != gmtime:
            wrong['mtime'].append(f'{relative} ({gmtime} instead of {mtime})')
    for what, items in wrong.items():
        if items:
            verdict.fail(f'extracted tree: wrong {what} for {len(items)} entries, e.g. {"; ".join(items[:2])}')

    # A name that cannot fit ustar, and a missing folder: error and exit 1.
    impossible = outside / 'impossibile'
    impossible.mkdir()
    (impossible / ('n' * 120 + '.txt')).write_bytes(b'x')
    result = v.run([str(binary), str(impossible), str(work / 'impossibile.tar')], work, exec_allow=[binary], timeout=30)
    verdict.check(result.code == 1 and (result.stderr or b'').strip(),
                  f'a file name of 124 bytes (cannot be split into prefix/name): exit {result.code}; expected exit 1 and an error')
    result = v.run([str(binary), str(outside / 'manca'), str(work / 'manca.tar')], work, exec_allow=[binary], timeout=30)
    verdict.check(result.code == 1 and (result.stderr or b'').strip(),
                  f'a folder that does not exist: exit {result.code}; expected exit 1 and an error')
    verdict.finish(f'{len(truth)}-entry tree ({entries} headers, {len(data) >> 10} KB) listed and extracted by '
                   f'bsdtar and compared for paths, bytes, modes and mtimes; 2 error cases')


if __name__ == '__main__':
    try:
        main()
    finally:
        if WORK:
            shutil.rmtree(WORK, ignore_errors=True)
            shutil.rmtree(WORK.parent / (WORK.name + '-source'), ignore_errors=True)
