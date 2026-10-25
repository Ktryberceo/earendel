"""Differential: backup-extract.py, backup-state.py and check-backup.py vs their
`earendel-setup` subcommands, on scratch archives and fake services.

1. backup-extract `check` (with and without `--outer`) and `extract` on generated archives:
   ustar, GNU and pax formats; long names and links; directories, symlinks, hard links, devices,
   FIFOs, unknown types; absolute, `..`, backslash and non-UTF-8 names; pax global headers and
   damaged pax records; base-256 numbers, negative sizes, bad checksums; gzip; truncated, empty
   and garbage files; files over directories and directories over files; plus random mutations.
   Compared: stdout, stderr (a traceback's final exception text), exit status, and for `extract`
   the extracted tree (paths, kinds, permission bits, sizes, contents, mtimes).
2. backup-state with a fake `docker` (psql JSON and the Qdrant counts) and a files root:
   compared the state file bytes and mode, stdout, stderr, exit status, and the docker calls.
3. check-backup on manifest/chats/restored/live JSON variants and argparse variants.
"""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import random
import shutil
import stat
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SCRIPTS, SCRATCH, Report, base_env, docker_calls, fake_tools, fresh, python, rust, tail  # noqa: E402

WORK = SCRATCH / 'backup'


def info(name, kind=tarfile.REGTYPE, data=b'', **kw):
    t = tarfile.TarInfo(name)
    t.type = kind
    t.size = len(data) if kind in (tarfile.REGTYPE, tarfile.AREGTYPE) else 0
    t.mtime = kw.pop('mtime', 1_700_000_000)
    t.mode = kw.pop('mode', 0o644)
    for k, v in kw.items():
        setattr(t, k, v)
    return t, data


def archive(members, fmt=tarfile.PAX_FORMAT, pax_headers=None):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w', format=fmt, pax_headers=pax_headers) as t:
        for ti, data in members:
            t.addfile(ti, io.BytesIO(data) if ti.isreg() else None)
    return buf.getvalue()


def raw_header(name=b'x', size=0, kind=b'0', mode=b'0000644\0', checksum=None, prefix=b'', sizefield=None, linkname=b''):
    h = bytearray(512)
    h[0:len(name)] = name[:100]
    h[100:108] = mode
    h[108:116] = b'0000000\0'
    h[116:124] = b'0000000\0'
    h[124:136] = sizefield if sizefield is not None else b'%011o\0' % size
    h[136:148] = b'14000000000\0'
    h[156:157] = kind
    h[157:157 + len(linkname)] = linkname
    h[257:263] = b'ustar\0'
    h[263:265] = b'00'
    h[345:345 + len(prefix)] = prefix
    h[148:156] = b'        '
    if checksum is None:
        checksum = b'%06o\0 ' % sum(h)
    h[148:156] = checksum
    return bytes(h)


def raw(*blocks, end=True):
    out = b''.join(blocks)
    if end:
        out += b'\0' * 1024
    return out


def pad(data):
    return data + b'\0' * (-len(data) % 512)


def corpus():
    c = {}
    c['good-pax'] = archive([info('manifest.json', data=b'{}\n'), info('dir', tarfile.DIRTYPE, mode=0o755), info('dir/a.txt', data=b'hello', mode=0o600)])
    c['good-gnu'] = archive([info('a' * 150, data=b'long'), info('d/' + 'b' * 120, data=b'x', mode=0o4755)], fmt=tarfile.GNU_FORMAT)
    c['good-ustar'] = archive([info('p/' * 60 + 'leaf', data=b'deep'), info('exec.sh', data=b'#!/bin/sh\n', mode=0o777)], fmt=tarfile.USTAR_FORMAT)
    c['outer-names'] = archive([info(n, data=n.encode()) for n in ['manifest.json', 'checksums.sha256', 'postgres.dump', 'chats.json', 'open-webui.tar', 'qdrant.tar']])
    c['outer-extra'] = archive([info('manifest.json', data=b'{}'), info('extra.txt', data=b'x')])
    c['dot-slash'] = archive([info('./manifest.json', data=b'{}'), info('./uploads/x', data=b'y')])
    c['symlink'] = archive([info('jump', tarfile.SYMTYPE, linkname='manifest.json')])
    c['hardlink'] = archive([info('a', data=b'1'), info('b', tarfile.LNKTYPE, linkname='a')])
    c['fifo'] = archive([info('pipe', tarfile.FIFOTYPE)])
    c['chardev'] = archive([info('dev', tarfile.CHRTYPE)])
    c['blockdev'] = archive([info('blk', tarfile.BLKTYPE)])
    c['parent'] = archive([info('../manifest.json', data=b'{}')])
    c['parent-inner'] = archive([info('a/../../b', data=b'{}')])
    c['absolute'] = archive([info('/tmp/manifest.json', data=b'{}')])
    c['backslash'] = archive([info('\\evil', data=b'{}')])
    c['empty-name'] = raw(raw_header(name=b'', size=0))
    c['unknown-type'] = raw(raw_header(name=b'odd', kind=b'Z', size=5), pad(b'12345'))
    c['volume-type'] = raw(raw_header(name=b'vol', kind=b'V'))
    c['contiguous'] = raw(raw_header(name=b'cont', kind=b'7', size=3), pad(b'abc'))
    c['v7-dir'] = raw(raw_header(name=b'olddir/', kind=b'\0'))
    c['prefix'] = raw(raw_header(name=b'leaf.txt', size=2, prefix=b'some/prefix'), pad(b'ok'))
    c['non-utf8'] = raw(raw_header(name=b'caf\xe9.txt', size=1), pad(b'x'))
    c['non-utf8-outer'] = raw(raw_header(name=b'\xff', size=1), pad(b'x'))
    c['bad-checksum'] = raw(raw_header(name=b'a', size=1, checksum=b'0000001\0'), pad(b'x'))
    c['bad-checksum-second'] = raw(raw_header(name=b'a', size=1), pad(b'x'), raw_header(name=b'b', size=1, checksum=b'0000002\0'), pad(b'y'))
    c['bad-size-field'] = raw(raw_header(name=b'a', sizefield=b'00000000x00\0'))
    c['base256-size'] = raw(raw_header(name=b'a', sizefield=b'\x80' + b'\0' * 10 + b'\x03'), pad(b'abc'))
    c['negative-size'] = raw(raw_header(name=b'a', sizefield=b'\xff' * 12))
    c['negative-size-second'] = raw(raw_header(name=b'a', size=1), pad(b'x'), raw_header(name=b'b', sizefield=b'\xff' * 12))
    c['octal-prefix-size'] = raw(raw_header(name=b'a', sizefield=b'0o3        \0'), pad(b'abc'))
    c['spaces-size'] = raw(raw_header(name=b'a', sizefield=b'  3        \0'), pad(b'abc'))
    c['truncated-header'] = archive([info('manifest.json', data=b'{}\n')])[:24]
    c['truncated-data'] = archive([info('a', data=b'x' * 3000)], fmt=tarfile.USTAR_FORMAT)[:1024]
    c['truncated-second-header'] = archive([info('a', data=b'x'), info('b', data=b'y')], fmt=tarfile.USTAR_FORMAT)[:1024 + 100]
    c['empty'] = b''
    c['garbage'] = b'not a tar archive at all' * 30
    c['zeros'] = b'\0' * 10240
    c['no-end-marker'] = archive([info('a', data=b'x')], fmt=tarfile.USTAR_FORMAT)[:1024]
    c['gzip'] = gzip.compress(archive([info('manifest.json', data=b'{}')]), mtime=0)
    c['gzip-truncated'] = gzip.compress(archive([info('manifest.json', data=b'{}')]), mtime=0)[:40]
    c['gzip-garbage'] = b'\x1f\x8b' + b'\x00' * 100
    gz = gzip.compress(archive([info('a', data=b'x' * 5000), info('b', data=b'y' * 7000)]), mtime=0)
    c['gzip-truncated-middle'] = gz[:len(gz) // 2]
    c['gzip-bad-crc'] = gz[:-8] + b'\0\0\0\0' + gz[-4:]
    c['gzip-two-members'] = gzip.compress(archive([info('a', data=b'1')])[:1024], mtime=0) + gzip.compress(b'\0' * 9216, mtime=0)
    c['gzip-trailing-zeros'] = gz + b'\0' * 100
    c['gzip-trailing-garbage'] = gz + b'garbage'
    c['gzip-corrupt-block'] = gz[:12] + b'\xff' * 8 + gz[20:]
    c['gzip-header-cut'] = gz[:5]
    c['gzip-not-tar'] = gzip.compress(b'not a tar' * 100, mtime=0)
    c['gzip-name-flag'] = gzip.compress(archive([info('n', data=b'1')]), mtime=0)[:3] + b'\x08' + gzip.compress(archive([info('n', data=b'1')]), mtime=0)[4:10] + b'file.tar\0' + gzip.compress(archive([info('n', data=b'1')]), mtime=0)[10:]
    c['pax-global'] = archive([info('a', data=b'1'), info('b', data=b'2')], pax_headers={'comment': 'x', 'mtime': '1600000000.5'})
    c['pax-path'] = archive([info('é/ü' * 40, data=b'unicode'), info('n' * 300, tarfile.DIRTYPE)])
    c['pax-size-override'] = raw(raw_header(name=b'././@PaxHeader', kind=b'x', size=len(b'11 size=3\n')), pad(b'11 size=3\n'),
                                 raw_header(name=b'f', size=999), pad(b'abc'))
    c['pax-bad-record'] = raw(raw_header(name=b'././@PaxHeader', kind=b'x', size=10), pad(b'99 path=a\n'), raw_header(name=b'f', size=0))
    c['pax-bad-second'] = raw(raw_header(name=b'ok', size=0), raw_header(name=b'././@PaxHeader', kind=b'x', size=8), pad(b'4 x=y\n\n'), raw_header(name=b'f'))
    c['pax-mtime-float'] = raw(raw_header(name=b'././@PaxHeader', kind=b'x', size=len(b'22 mtime=1234567.75\n')), pad(b'22 mtime=1234567.75\n'),
                               raw_header(name=b'f', size=1), pad(b'z'))
    c['pax-binary-path'] = raw(raw_header(name=b'././@PaxHeader', kind=b'x', size=len(b'21 hdrcharset=BINARY\n13 path=\xff\xfe\n')),
                               pad(b'21 hdrcharset=BINARY\n13 path=\xff\xfe\n'), raw_header(name=b'f', size=0))
    c['pax-eof-after'] = raw(raw_header(name=b'././@PaxHeader', kind=b'x', size=8), pad(b'8 a=bb\n'), end=False)
    c['gnu-longname-eof'] = raw(raw_header(name=b'././@LongLink', kind=b'L', size=5), pad(b'abcde'), end=False)
    c['file-then-dir'] = archive([info('x', data=b'1'), info('x', tarfile.DIRTYPE)])
    c['dir-then-file'] = archive([info('x', tarfile.DIRTYPE), info('x', data=b'1')])
    c['file-under-file'] = archive([info('x', data=b'1'), info('x/y', data=b'2')])
    c['implicit-dirs'] = archive([info('a/b/c/d.txt', data=b'deep')])
    c['dir-modes'] = archive([info('ro', tarfile.DIRTYPE, mode=0o500), info('ro/f', data=b'1', mode=0o400), info('sticky', tarfile.DIRTYPE, mode=0o1777)])
    c['mtimes'] = archive([info('old', data=b'1', mtime=0), info('neg', data=b'2', mtime=-5), info('future', data=b'3', mtime=4_000_000_000)], fmt=tarfile.GNU_FORMAT)
    c['duplicate-files'] = archive([info('same', data=b'first'), info('same', data=b'second!')])
    c['trailing-slash-file'] = raw(raw_header(name=b'dir/', kind=b'0', size=0))
    c['big-member'] = archive([info('blob.bin', data=bytes(range(256)) * 400)])
    c['sparse-old-gnu'] = raw(raw_header(name=b'sp', kind=b'S', size=0))
    rng = random.Random(7)
    base = c['good-pax']
    for i in range(60):
        b = bytearray(base)
        for _ in range(rng.randint(1, 4)):
            b[rng.randrange(len(b))] = rng.randrange(256)
        c[f'mutation-{i}'] = bytes(b)
    return c


def tree(folder):
    out = []
    if not folder.exists():
        return None
    for p in sorted(folder.rglob('*')):
        st = os.lstat(p)
        kind = 'dir' if stat.S_ISDIR(st.st_mode) else 'file' if stat.S_ISREG(st.st_mode) else 'other'
        entry = (str(p.relative_to(folder)), kind, oct(stat.S_IMODE(st.st_mode)))
        if kind == 'file':
            entry += (st.st_size, hashlib.sha256(p.read_bytes()).hexdigest(), st.st_mtime_ns)
        elif kind == 'dir':
            entry += (st.st_mtime_ns if st.st_mtime_ns < 1_700_000_100 * 10 ** 9 else 'now',)
        out.append(entry)
    return out


def extract_side(report):
    archives = fresh(WORK / 'archives')
    for name, data in corpus().items():
        path = archives / f'{name}.tar'
        path.write_bytes(data)
        for args in (['check', str(path)], ['check', str(path), '--outer']):
            p = python(SCRIPTS / 'backup-extract.py', args, base_env())
            r = rust('backup-extract', args, base_env())
            report.check(f'{name}/{" ".join(args[2:]) or "check"}', (p[0], p[1], tail(p[2])), (r[0], r[1], tail(r[2])))
        results = []
        for side in ('python', 'rust'):
            dest = WORK / 'out' / side
            if dest.exists():
                for p in dest.rglob('*'):
                    if p.is_dir():
                        p.chmod(0o755)
                shutil.rmtree(dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            args = ['extract', str(path), str(dest)]
            if side == 'python':
                code, out, err = python(SCRIPTS / 'backup-extract.py', args, base_env())
            else:
                code, out, err = rust('backup-extract', args, base_env())
            results.append((code, out, tail(err).replace(str(WORK / 'out' / side), '<dest>'), tree(dest)))
        report.check(f'{name}/extract', results[0], results[1])
    for args in ([], ['bogus'], ['check'], ['extract', 'a'], ['self-check']):
        p = python(SCRIPTS / 'backup-extract.py', args, base_env())
        r = rust('backup-extract', args, base_env())
        report.check(f'cli {args}', (p[0], p[1], tail(p[2])), (r[0], r[1], tail(r[2])))


# ----------------------------------------------------------------------------- backup-state

def state_side(report):
    fake_tools()
    root = fresh(WORK / 'files')
    (root / 'uploads').mkdir()
    (root / 'uploads' / 'a.pdf').write_bytes(b'%PDF-1.4 fixture')
    (root / 'uploads' / 'b.txt').write_bytes(b'')
    ok_rows = [{'filename': 'a.pdf', 'path': '/app/backend/data/uploads/a.pdf'}, {'filename': 'b.txt', 'path': '/app/backend/data/uploads/b.txt'}]
    state = {'users': 1, 'emails': ['utente@earendel.local'], 'chats': 2, 'chat_ids': ['c1', 'c2'], 'messages': 3,
             'message_ids': ['m1', 'm2', 'm3'], 'files': ok_rows}
    qdrant = {'open-webui_files': 12, 'knowledge': None}
    cases = {
        'ok': (json.dumps(state), json.dumps(qdrant), '0', '0', []),
        'psql-fails': ('', '', '1', '0', ['psql: FATAL'], ),
        'psql-fails-silent': ('', '', '2', '0', []),
        'psql-bad-json': ('{"users": ', '', '0', '0', []),
        'outside-prefix': (json.dumps({**state, 'files': [{'filename': 'x', 'path': '/etc/passwd'}]}), json.dumps(qdrant), '0', '0', []),
        'missing-upload': (json.dumps({**state, 'files': [{'filename': 'gone.pdf', 'path': '/app/backend/data/uploads/gone.pdf'}]}), '{}', '0', '0', []),
        'null-path': (json.dumps({**state, 'files': [{'filename': None, 'path': None}]}), '{}', '0', '0', []),
        'int-path': (json.dumps({**state, 'files': [{'filename': 'n', 'path': 5}]}), '{}', '0', '0', []),
        'no-files-key': (json.dumps({'users': 0}), '{}', '0', '0', []),
        'files-not-list': (json.dumps({**state, 'files': 3}), '{}', '0', '0', []),
        'qdrant-fails': (json.dumps(state), '', '0', '1', ['qdrant: no network']),
        'qdrant-bad-json': (json.dumps(state), 'nope', '0', '0', []),
        'unicode': (json.dumps({**state, 'emails': ['ü@x.it'], 'files': []}), json.dumps({'é': 1}), '0', '0', []),
    }
    for name, (psql_out, qdrant_out, psql_rc, qdrant_rc, errs) in cases.items():
        results = []
        for side in ('python', 'rust'):
            fake_dir = fresh(WORK / 'docker' / side)
            (fake_dir / 'docker-out-1').write_text(psql_out)
            (fake_dir / 'docker-rc-1').write_text(psql_rc)
            (fake_dir / 'docker-out-2').write_text(qdrant_out)
            (fake_dir / 'docker-rc-2').write_text(qdrant_rc)
            if errs:
                (fake_dir / f'docker-err-{1 if psql_rc != "0" else 2}').write_text(errs[0] + '\n')
            output = WORK / 'state' / side / 'state.json'
            fresh(output.parent)
            args = ['--output', str(output), '--files-root', str(root)]
            env = base_env(FAKE_DIR=fake_dir)
            if side == 'python':
                code, out, err = python(SCRIPTS / 'backup-state.py', args, env)
            else:
                code, out, err = rust('backup-state', args, env)
            written = (output.read_bytes(), oct(output.stat().st_mode & 0o777)) if output.exists() else None
            results.append((code, out, tail(err), written, [c.replace(str(output), '<out>').encode() if isinstance(c, str) else c for c in docker_calls(fake_dir)]))
        report.check(f'state/{name}', results[0], results[1])
    for args in ([], ['-h'], ['--output'], ['--output', 'x'], ['--out=x', '--files-root', str(root), '--network', 'n'], ['--files-root', 'r', '--output', 'o', 'extra'],
                 ['--output', 'o', '--files-root', 'r', '--bogus'], ['--o', 'x']):
        p = python(SCRIPTS / 'backup-state.py', args, base_env(FAKE_DIR=fresh(WORK / 'docker' / 'cli')))
        r = rust('backup-state', args, base_env(FAKE_DIR=fresh(WORK / 'docker' / 'cli')))
        report.check(f'state cli {args}', (p[0], p[1], tail(p[2])), (r[0], r[1], tail(r[2])))


# ----------------------------------------------------------------------------- check-backup

def check_side(report):
    folder = fresh(WORK / 'check')
    files = [{'filename': 'a.pdf', 'relative': 'uploads/a.pdf', 'sha256': 'ab', 'bytes': 3}]
    manifest = {'format': 1, 'users': 1, 'chats': 2, 'messages': 2, 'files': files, 'qdrant': {'b': 2, 'a': 1}}
    chats = {'chats': [{'id': 'c2'}, {'id': 'c1'}], 'messages': [{'id': 'm1'}, {'id': 'm2'}]}
    restored = {'users': 1, 'emails': ['utente@earendel.local', 'b@x'], 'chats': 2, 'chat_ids': ['c1', 'c2'], 'messages': 2,
                'message_ids': ['m2', 'm1'], 'files': files, 'qdrant': {'a': 1, 'b': 2}}
    variants = {
        'ok': (manifest, chats, restored, None),
        'ok-live': (manifest, chats, restored, restored),
        'format-float': ({**manifest, 'format': 1.0}, chats, restored, None),
        'format-2': ({**manifest, 'format': 2}, chats, restored, None),
        'format-missing': ({k: v for k, v in manifest.items() if k != 'format'}, chats, restored, None),
        'chat-ids-differ': (manifest, chats, {**restored, 'chat_ids': ['c1']}, None),
        'message-ids-differ': (manifest, chats, {**restored, 'message_ids': ['m1', 'm3']}, None),
        'files-differ': (manifest, chats, {**restored, 'files': []}, None),
        'qdrant-differ': (manifest, chats, {**restored, 'qdrant': {'a': 1}}, None),
        'users-differ': (manifest, chats, {**restored, 'users': 2}, None),
        'chats-count': (manifest, chats, {**restored, 'chats': 3}, None),
        'messages-count': (manifest, chats, {**restored, 'messages': 1.0}, None),
        'live-chats': (manifest, chats, restored, {**restored, 'chat_ids': []}),
        'live-emails': (manifest, chats, restored, {**restored, 'emails': ['x']}),
        'live-files': (manifest, chats, restored, {**restored, 'files': [{}]}),
        'live-qdrant': (manifest, chats, restored, {**restored, 'qdrant': {}}),
        'missing-key': (manifest, chats, {k: v for k, v in restored.items() if k != 'qdrant'}, None),
        'mixed-ids': (manifest, {**chats, 'chats': [{'id': 1}, {'id': 'c1'}]}, restored, None),
        'int-email': (manifest, chats, {**restored, 'emails': ['a', 3]}, None),
        'qdrant-list': ({**manifest, 'qdrant': [1]}, chats, {**restored, 'qdrant': [1]}, None),
        'files-int': ({**manifest, 'files': 5}, chats, {**restored, 'files': 5}, None),
        'manifest-list': ([1], chats, restored, None),
        'unicode': (manifest, chats, {**restored, 'emails': ['ü@é.it']}, None),
    }
    for name, (m, ch, re_, live) in variants.items():
        paths = {}
        for key, value in (('manifest', m), ('chats', ch), ('restored', re_), ('live', live)):
            if value is not None:
                paths[key] = folder / f'{name}-{key}.json'
                paths[key].write_text(json.dumps(value))
        args = ['--manifest', str(paths['manifest']), '--chats', str(paths['chats']), '--restored', str(paths['restored'])]
        if 'live' in paths:
            args += ['--live', str(paths['live'])]
        p = python(SCRIPTS / 'check-backup.py', args, base_env())
        r = rust('check-backup', args, base_env())
        report.check(f'check/{name}', (p[0], p[1], tail(p[2])), (r[0], r[1], tail(r[2])))
    (folder / 'bad.json').write_text('{"format": 1,')
    for args in ([], ['-h'], ['--help'], ['--manifest', str(folder / 'bad.json'), '--chats', 'x', '--restored', 'y'],
                 ['--manifest', str(folder / 'nope.json'), '--chats', 'x', '--restored', 'y'], ['--m', 'a'], ['--manifest'],
                 ['--manifest', 'a', '--chats', 'b', '--restored', 'c', '--x'], ['--manifest=a', '--chats=b', '--restored', '-c'],
                 ['--manifest', 'a', '--chats', 'b', '--restored', '-5']):
        p = python(SCRIPTS / 'check-backup.py', args, base_env())
        r = rust('check-backup', args, base_env())
        report.check(f'check cli {args}', (p[0], p[1], tail(p[2])), (r[0], r[1], tail(r[2])))


def main():
    extract = Report('backup-extract')
    extract_side(extract)
    state = Report('backup-state')
    state_side(state)
    check = Report('check-backup')
    check_side(check)
    sys.exit(extract.done() | state.done() | check.done())


if __name__ == '__main__':
    main()
