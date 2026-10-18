#!/usr/bin/env python3
"""L3 for sys-macho-inspect-rust: the delivered CLI reads real Mach-O files of this Mac (universal
system binaries and libraries, the dynamic linker, a thin x86_64 daemon, thin arm64 executable,
dylib and object built here by rustc) and damaged copies. Truth is the verifier's own parser,
cross-checked against `otool -h`, `otool -l` and `otool -L` for every valid file before use."""
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

CPU_X86_64, CPU_ARM64 = 0x01000007, 0x0100000C
FILETYPES = {1: 'OBJECT', 2: 'EXECUTE', 6: 'DYLIB', 7: 'DYLINKER', 8: 'BUNDLE'}
DYLIB_COMMANDS = {0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023}
LC_ID_DYLIB = 0xD
SYSTEM_FILES = ['/bin/ls', '/usr/bin/file', '/usr/bin/login', '/usr/bin/ssh', '/usr/lib/dyld',
                '/usr/lib/libruby.2.6.dylib', '/usr/lib/libgmalloc.dylib', '/usr/libexec/displaypolicyd',
                '/usr/bin/xxd', '/usr/libexec/smcupdater']
WORK = None


class Damaged(Exception):
    pass


def cpu_name(cputype):
    return {CPU_X86_64: 'x86_64', CPU_ARM64: 'arm64'}.get(cputype, str(cputype))


def parse_thin(data):
    """Returns the fields of one thin image or raises Damaged."""
    if len(data) < 32:
        raise Damaged('header')
    magic, cputype, subtype, filetype, ncmds, sizeofcmds = struct.unpack_from('<6I', data, 0)
    if magic != 0xFEEDFACF:
        raise Damaged('magic')
    end = 32 + sizeofcmds
    if end > len(data):
        raise Damaged('sizeofcmds')
    at, segments, dylibs, all_dylibs = 32, [], [], []
    for _ in range(ncmds):
        if at + 8 > end:
            raise Damaged('ncmds')
        cmd, size = struct.unpack_from('<II', data, at)
        if size < 8 or at + size > end:
            raise Damaged('cmdsize')
        body = data[at:at + size]
        if cmd == 0x19:
            name = body[8:24].split(b'\0')[0].decode('latin-1')
            vmaddr, vmsize = struct.unpack_from('<QQ', body, 24)
            segments.append((name, vmaddr, vmsize))
        elif cmd in DYLIB_COMMANDS or cmd == LC_ID_DYLIB:
            offset = struct.unpack_from('<I', body, 8)[0]
            name = body[offset:].split(b'\0')[0].decode('utf-8', 'replace')
            all_dylibs.append(name)
            if cmd != LC_ID_DYLIB:
                dylibs.append(name)
        at += size
    return {'cputype': cputype, 'subtype': subtype & 0x00FFFFFF, 'filetype': filetype, 'ncmds': ncmds,
            'segments': segments, 'dylibs': dylibs, 'all_dylibs': all_dylibs}


def describe(info):
    lines = [f'cpu: {cpu_name(info["cputype"])}', f'cpusubtype: {info["subtype"]}',
             f'filetype: {FILETYPES.get(info["filetype"], str(info["filetype"]))}', f'ncmds: {info["ncmds"]}']
    lines += [f'segment {n} vmaddr={a:#x} vmsize={s:#x}' for n, a, s in info['segments']]
    lines += [f'dylib {d}' for d in info['dylibs']]
    return lines


def parse(data):
    """(expected stdout lines, slice info, slice cpusubtype or None). Raises Damaged with the lines
    printed before the error in `.args[1]` for a universal file without arm64."""
    if len(data) >= 4 and struct.unpack_from('>I', data, 0)[0] == 0xCAFEBABE:
        if len(data) < 8:
            raise Damaged('fat header')
        count = struct.unpack_from('>I', data, 4)[0]
        if 8 + 20 * count > len(data):
            raise Damaged('fat table')
        lines, chosen = [f'universal: {count} architectures'], None
        for i in range(count):
            cputype, subtype, offset, size, _align = struct.unpack_from('>5I', data, 8 + 20 * i)
            if offset + size > len(data):
                raise Damaged('slice')
            lines.append(f'arch {i}: cpu={cpu_name(cputype)} cpusubtype={subtype & 0xFFFFFF} offset={offset} size={size}')
            if cputype == CPU_ARM64 and chosen is None:
                chosen = (i, offset, size, subtype & 0xFFFFFF)
        if chosen is None:
            raise Damaged('no arm64', lines)
        index, offset, size, subtype = chosen
        info = parse_thin(data[offset:offset + size])
        return lines + [f'slice: {index}'] + describe(info), info, subtype
    info = parse_thin(data)
    return describe(info), info, None


def otool(*args):
    done = subprocess.run(['/usr/bin/otool', *args], capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise RuntimeError(f'otool {" ".join(args)} failed: {done.stderr.strip()[:300]}')
    return done.stdout


def cross_check(path, info, fat_subtype):
    """The verifier's parser must agree with otool on the same slice; disagreement is a verifier
    error (an exception), never a verdict on the model."""
    if fat_subtype is None:
        arch = []
    elif fat_subtype in (0, 2):
        arch = ['-arch', 'arm64' if fat_subtype == 0 else 'arm64e']
    else:
        return False
    header = otool(*arch, '-h', str(path)).strip().splitlines()[-1].split()
    assert int(header[1]) == info['cputype'] and int(header[2]) == info['subtype'], (path, header)
    assert int(header[4]) == info['filetype'] and int(header[5]) == info['ncmds'], (path, header)
    segments, current = [], None
    for line in otool(*arch, '-l', str(path)).splitlines():
        words = line.split()
        if words[:2] == ['cmd', 'LC_SEGMENT_64']:
            current = {}
        elif current is not None and words and words[0] in ('segname', 'vmaddr', 'vmsize') and words[0] not in current:
            current[words[0]] = words[1] if len(words) > 1 else ''
            if len(current) == 3:
                segments.append((current['segname'], int(current['vmaddr'], 16), int(current['vmsize'], 16)))
                current = None
    assert segments == info['segments'], (path, segments, info['segments'])
    names = [re.sub(r' \((compatibility|current) version.*$', '', line.strip())
             for line in otool(*arch, '-L', str(path)).splitlines()[1:] if line.startswith('\t')]
    assert names == info['all_dylibs'], (path, names, info['all_dylibs'])
    return True


def build_samples(directory):
    """Thin arm64 executable, dylib and object compiled here by rustc (trusted inputs)."""
    rustc = shutil.which('rustc') or str(Path.home() / '.cargo/bin/rustc')
    (directory / 'hello.rs').write_text('fn main() { println!("hello"); }\n')
    (directory / 'lib.rs').write_text('#[no_mangle]\npub extern "C" fn answer() -> i32 { 42 }\n')
    built = {}
    for name, args in (('thin-exe', ['hello.rs', '-o', 'thin-exe']),
                       ('thin-dylib', ['--crate-type', 'cdylib', 'lib.rs', '-o', 'thin-dylib']),
                       ('thin-object', ['--emit=obj', 'hello.rs', '-o', 'thin-object'])):
        done = subprocess.run([rustc, '--edition=2021', '-O', *args], cwd=directory, capture_output=True, timeout=300)
        if done.returncode == 0:
            built[name] = directory / name
    for leftover in ('hello.rs', 'lib.rs'):
        (directory / leftover).unlink()
    return built


def damaged_samples(directory, thin_exe, fat):
    exe, fat_data = thin_exe.read_bytes(), fat.read_bytes()
    ncmds, sizeofcmds = struct.unpack_from('<II', exe, 16)
    cases = {
        'an empty file': b'',
        'a shell script': b'#!/bin/sh\necho hello\n',
        'a Mach-O header cut at 20 bytes': exe[:20],
        'a thin binary cut in the middle of its load commands': exe[:32 + sizeofcmds // 2],
        'a thin binary whose ncmds is 50 too high': exe[:16] + struct.pack('<I', ncmds + 50) + exe[20:],
        'a thin binary whose first load command has cmdsize 0': exe[:36] + struct.pack('<I', 0) + exe[40:],
        'a thin binary whose sizeofcmds runs past the end of the file': exe[:20] + struct.pack('<I', len(exe)) + exe[24:],
        'a universal binary cut at 4096 bytes': fat_data[:4096],
        'a universal binary claiming a million architectures': fat_data[:4] + struct.pack('>I', 1_000_000) + fat_data[8:],
    }
    paths = {}
    for i, (name, data) in enumerate(cases.items()):
        path = directory / f'damaged-{i}'
        path.write_bytes(data)
        paths[name] = path
    return paths


def main():
    global WORK
    project, keep = v.arguments()
    work = WORK = v.workdir('sys-macho-inspect')
    verdict = v.Verdict(keep)
    # Samples live outside the jail's writable tree: the program can read them, never change them.
    samples = work.parent / (work.name + '-samples')
    samples.mkdir()
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)

    valid = {}
    for index, system_path in enumerate(p for p in SYSTEM_FILES if os.path.isfile(p)):
        copy = samples / f'system-{index}'
        shutil.copyfile(system_path, copy)
        valid[system_path] = copy
    if len(valid) < 6:
        raise RuntimeError(f'only {len(valid)} of the expected system Mach-O files exist on this Mac')
    for name, path in build_samples(samples).items():
        valid[f'{name} built by rustc'] = path
    if 'thin-exe built by rustc' not in valid:
        raise RuntimeError('rustc could not build the thin sample executable')
    no_arm64 = samples / 'fat-x86_64-only'
    subprocess.run(['/usr/bin/lipo', str(valid['/bin/ls']), '-extract', 'x86_64', '-output', str(no_arm64)],
                   check=True, capture_output=True)

    expected, cross_checked = {}, 0
    for name, path in valid.items():
        lines, info, fat_subtype = parse(path.read_bytes())
        cross_checked += cross_check(path, info, fat_subtype)
        expected[name] = '\n'.join(lines)
    try:
        parse(no_arm64.read_bytes())
        raise RuntimeError('lipo did not produce a universal file without arm64')
    except Damaged as error:
        no_arm64_lines = '\n'.join(error.args[1])
    damaged = damaged_samples(samples, valid['thin-exe built by rustc'], valid['/bin/ls'])
    for name, path in damaged.items():
        try:
            parse(path.read_bytes())
            raise RuntimeError(f'damaged sample is not damaged for the truth parser: {name}')
        except Damaged:
            pass

    def run(path):
        return v.run([str(binary), str(path)], work, exec_allow=[binary], timeout=20)

    universal = 0
    for name, path in valid.items():
        result = run(path)
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: the program did not finish normally (exit {result.code}): {result.tail()}')
            continue
        universal += expected[name].startswith('universal:')
        got = v.normalize(result.text)
        if got != expected[name]:
            verdict.save(Path(name).name.replace(' ', '-') + '.got', result.stdout)
            verdict.fail(f'{name}: output differs at ' + v.first_difference(got, expected[name]))

    def expect_error(name, result):
        stderr = (result.stderr or b'').decode('utf-8', 'replace').strip()
        if result.timed_out:
            verdict.fail(f'{name}: the program hung (no exit within 20 s)')
        elif result.code != 1 or not stderr.startswith('error:'):
            verdict.fail(f'{name}: exit {result.code}, stderr {stderr[:120]!r}; expected exit 1 and a message starting with "error:"')

    result = run(no_arm64)
    expect_error('a universal binary with only x86_64', result)
    if not result.timed_out and v.normalize(result.text) != no_arm64_lines:
        verdict.fail('a universal binary with only x86_64: architecture list differs at ' +
                     v.first_difference(v.normalize(result.text), no_arm64_lines))
    for name, path in damaged.items():
        expect_error(name, run(path))
    expect_error('a file that does not exist', run(samples / 'missing'))
    verdict.finish(f'{len(valid)} real Mach-O files ({universal} universal, {cross_checked} cross-checked with otool) '
                   f'and {len(damaged) + 2} damaged, missing or arm64-less files')


if __name__ == '__main__':
    try:
        main()
    finally:
        if WORK:
            shutil.rmtree(WORK, ignore_errors=True)
            shutil.rmtree(WORK.parent / (WORK.name + '-samples'), ignore_errors=True)
