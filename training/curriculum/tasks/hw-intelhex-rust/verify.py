"""hw-intelhex-rust: build main.rs, convert Intel HEX files the verifier writes itself, compare bytes.

Truth: random firmware images (fixed seeds) made of separate regions; the verifier writes them as
Intel HEX (types 00/01/02/04, plus ignored 03/05, shuffled order, CRLF, lower case) and knows the
exact expected binary: lowest address to highest, gaps 0xFF. Error files are derived from valid
ones by one known corruption.
"""
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

EXAMPLE = ':0400000001020304F2\n:02000600AABB93\n:00000001FF\n'


def record(kind, offset, data=b''):
    body = bytes([len(data), offset >> 8, offset & 0xFF, kind]) + bytes(data)
    return ':' + (body + bytes([(-sum(body)) & 0xFF])).hex().upper()


def random_image(rng, mode, regions, max_len, origin):
    """{address: byte} made of non-overlapping regions."""
    memory, cursor = {}, origin
    for _ in range(regions):
        far = rng.randint(1000, 70000) if mode != 'none' else rng.randint(1, 300)
        cursor += rng.choice([0, 1, rng.randint(1, 300), far])
        length = rng.randint(1, max_len)
        for i in range(length):
            memory[cursor + i] = rng.randrange(256)
        cursor += length
    if mode == 'segment':
        assert max(memory) < 0xFFFF0 + 0x10000
    return memory


def chunks(memory, rng, sizes):
    """Contiguous runs split into data records that never cross a 64 KiB boundary."""
    addresses = sorted(memory)
    out, i = [], 0
    while i < len(addresses):
        start = addresses[i]
        length = rng.choice(sizes)
        run = [start]
        while (len(run) < length and i + len(run) < len(addresses)
               and addresses[i + len(run)] == start + len(run) and (start + len(run)) % 0x10000 != 0):
            run.append(addresses[i + len(run)])
        out.append((start, bytes(memory[a] for a in run)))
        i += len(run)
    return out


def write_hex(memory, rng, mode, sizes=(16,), shuffle=False, extras=False):
    """Intel HEX lines for memory, addressing with 04 (linear) or 02 (segment) records."""
    blocks = []
    for start, data in chunks(memory, rng, sizes):
        if mode == 'segment':
            low = max(0, start + len(data) - 0x10000)
            base = rng.randint((low + 15) // 16, min(start // 16, 0xFFFF)) * 16
            lines = [record(2, 0, (base // 16).to_bytes(2, 'big'))]
        else:
            base = start & ~0xFFFF
            lines = [record(4, 0, (base >> 16).to_bytes(2, 'big'))]
        lines.append(record(0, start - base, data))
        blocks.append(lines)
    if shuffle:
        rng.shuffle(blocks)
    out, current = [], None
    for lines in blocks:
        if lines[0] != current or shuffle or rng.random() < 0.05:
            out.append(lines[0])
            current = lines[0]
        out.append(lines[1])
        if extras and rng.random() < 0.01:
            out.append(record(rng.choice([3, 5]), 0, bytes(rng.randrange(256) for _ in range(4))))
    if mode == 'none':
        out = [line for line in out if line[7:9] != '04']
    out.append(record(1, 0))
    return out


def expected_image(memory):
    if not memory:
        return 0, b''
    low, high = min(memory), max(memory)
    image = bytearray(b'\xff' * (high - low + 1))
    for address, byte in memory.items():
        image[address - low] = byte
    return low, bytes(image)


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-intelhex-rust')
    src = v.copy_project(project, work / 'src', ('.rs',))
    verdict = v.Verdict(keep)
    if not (src / 'main.rs').is_file():
        verdict.fail('there is no main.rs in the delivered project')
        verdict.finish('nothing to build')
    binary = v.build_rust(src, work, verdict)
    cases = work / 'cases'
    cases.mkdir()
    count = [0]

    def convert(name, text, args=None):
        count[0] += 1
        (cases / 'in.hex').write_bytes(text.encode())
        output = cases / 'out.bin'
        if output.exists():
            output.unlink()
        result = v.run([str(binary), *(args if args is not None else ['in.hex', 'out.bin'])], work,
                       cwd=cases, exec_allow=[binary], timeout=30)
        data = output.read_bytes() if output.is_file() and not output.is_symlink() else None
        return result, data

    def expect_image(name, text, memory):
        start, image = expected_image(memory)
        result, data = convert(name, text)
        line = f'start 0x{start:08X} size {len(image)}'
        if result.code == -25:
            why = f'tried to write an output file over 256 MB for an image of {len(image)} bytes'
        elif result.code is not None and result.code < 0:
            why = f'was killed by signal {-result.code}'
        else:
            why = f'exit code {result.code} ({result.tail(200)})'
        ok = verdict.check(result.code == 0, f'{name}: the program {why} for a valid file')
        if ok:
            ok = verdict.check(v.normalize(result.text) == line,
                               f'{name}: printed {result.text.strip()[:80]!r}, expected {line!r}')
            if data is None:
                ok = verdict.check(False, f'{name}: no output file was written')
            elif data != image:
                first = next((i for i, (a, b) in enumerate(zip(data, image)) if a != b), min(len(data), len(image)))
                ok = verdict.check(False, f'{name}: output has {len(data)} bytes, expected {len(image)}; first '
                                          f'difference at offset {first} (address 0x{start + first:08X})')
        if not ok:
            verdict.save(name, text)
        return ok

    def expect_error(name, text, line_number=None):
        result, data = convert(name, text)
        ok = verdict.check(result.code == 1, f'{name}: exit code {result.code}, expected 1 '
                                             f'(stdout {result.text.strip()[:80]!r})')
        ok = verdict.check(result.stderr.strip() != b'', f'{name}: no message on stderr') and ok
        ok = verdict.check(data is None, f'{name}: an output file was written although the input is invalid') and ok
        if line_number is not None:
            stderr = result.stderr.decode('utf-8', 'replace')
            ok = verdict.check(re.search(rf'\bline {line_number}\b', stderr) is not None,
                               f'{name}: the message does not give the line number {line_number}: '
                               f'{stderr.strip()[:120]!r}') and ok
        if not ok:
            verdict.save(name, text)

    # The request's example.
    example = {0: 1, 1: 2, 2: 3, 3: 4, 6: 0xAA, 7: 0xBB}
    expect_image('example.hex', EXAMPLE, example)
    expect_image('only-eof.hex', ':00000001FF\n', {})

    # Generated images in every addressing mode.
    rng = random.Random(2026)
    configs = [('none', 3, 3000, 0x0000), ('none', 1, 200, 0x1234), ('linear', 4, 20000, 0x08000000),
               ('linear', 3, 70000, 0x0800F000), ('linear', 2, 5000, 0x20000000), ('segment', 3, 20000, 0x0),
               ('segment', 4, 30000, 0x3FF00), ('linear', 5, 4000, 0x00FFF000)]
    failures = 0
    for seed in range(24):
        mode, regions, max_len, origin = configs[seed % len(configs)]
        rng = random.Random(seed)
        memory = random_image(rng, mode, regions, max_len, origin)
        sizes = [(16,), (32,), (16, 32, 8, 1), (255,), tuple(range(1, 256))][seed % 5]
        lines = write_hex(memory, rng, mode, sizes, shuffle=seed % 3 == 0, extras=seed % 2 == 1)
        newline = '\r\n' if seed % 4 == 1 else '\n'
        text = newline.join(lines) + newline
        if seed % 6 == 2:
            text = text.lower()
        if seed % 7 == 3:
            text = text.replace(newline, newline + newline, 3)
        if not expect_image(f'image-{seed}-{mode}.hex', text, memory):
            failures += 1
            if failures >= 3:
                break

    # Beyond a toy: half a megabyte across several 64 KiB pages, about 30 000 records.
    rng = random.Random(4242)
    memory = random_image(rng, 'linear', 6, 90000, 0x08000000)
    big_lines = write_hex(memory, rng, 'linear', (16,), extras=True)
    expect_image('big.hex', '\n'.join(big_lines) + '\n', memory)

    # Errors.
    rng = random.Random(77)
    memory = random_image(rng, 'linear', 2, 800, 0x08000000)
    lines = write_hex(memory, rng, 'linear', (16,))
    data_lines = [i for i, line in enumerate(lines) if line[7:9] == '00']
    for which in range(3):
        index = rng.choice(data_lines)
        bad = list(lines)
        last = int(bad[index][-2:], 16)
        bad[index] = bad[index][:-2] + f'{(last + rng.randint(1, 255)) & 0xFF:02X}'
        expect_error(f'checksum-{which}.hex', '\n'.join(bad) + '\n', index + 1)
    malformed = {
        'no-colon': lines[data_lines[0]][1:],
        'non-hex': lines[data_lines[0]][:12] + 'G' + lines[data_lines[0]][13:],
        'odd-digits': lines[data_lines[0]][:-1],
        'count-mismatch': record(0, 0x10, b'\x01\x02\x03\x04').replace(':04', ':06', 1)[:-2] + '{:02X}'.format(
            (-(6 + 0x10 + 1 + 2 + 3 + 4)) & 0xFF),
        'unknown-type': record(6, 0, b'\x01'),
        'long-04': record(4, 0, b'\x08\x00\x00'),
    }
    for name, line in malformed.items():
        bad = list(lines)
        position = rng.randrange(1, len(bad) - 1)
        bad.insert(position, line)
        expect_error(f'malformed-{name}.hex', '\n'.join(bad) + '\n')
    expect_error('missing-eof.hex', '\n'.join(lines[:-1]) + '\n')
    # The overlapping record goes right after the one it overlaps, under the same base address.
    first = next(i for i in data_lines[1:] if len(lines[i]) >= 11 + 2 * 8)
    data = bytes.fromhex(lines[first][9:-2])
    offset = int(lines[first][3:7], 16)
    overlap = list(lines)
    overlap.insert(first + 1, record(0, offset + 5, bytes([data[5] ^ 0x5A, 0x11])))
    expect_error('overlap.hex', '\n'.join(overlap) + '\n')
    same = list(lines)
    same.insert(first + 1, record(0, offset + 3, data[3:6]))
    expect_error('overlap-same-values.hex', '\n'.join(same) + '\n')

    result, data = convert('missing-input', '', ['does-not-exist.hex', 'out.bin'])
    verdict.check(result.code == 1, f'a missing input file gave exit code {result.code}, expected 1')
    verdict.check(data is None, 'a missing input file still produced an output file')
    result, _ = convert('no-arguments', '', ['in.hex'])
    verdict.check(result.code == 2, f'one argument only gave exit code {result.code}, expected 2')
    verdict.check(result.stderr.strip() != b'', 'one argument only printed no usage message on stderr')

    verdict.finish(f'{count[0]} runs: example, empty image, 24 generated images (types 00/02/04, ignored 03/05, '
                   f'shuffled, CRLF, lower case), {len(big_lines)} records in the large file, bad checksum line '
                   f'numbers, 6 malformed lines, missing EOF, overlaps, usage')


if __name__ == '__main__':
    main()
