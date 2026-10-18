#!/usr/bin/env python3
"""L3 for hw-cobs-rust: the delivered COBS command-line tool on hidden inputs.

Truth: the verifier's own COBS encoder/decoder (written from the Cheshire-Baker definition).
Inputs are seeded: empty, single and all-zero data, runs of 253/254/255/256/508/509 non-zero
bytes, zeros around 254-byte runs, random data with and without zeros, in several hex layouts
(upper/lower case, spaces, line breaks). Decode gets every encoding back plus invalid encodings
(zero inside, a code that overruns, missing or doubled delimiter, empty) and invalid hex.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v


def cobs_encode(data):
    """Split on zeros; each chunk becomes 0xFF blocks of 254 bytes plus a final shorter block. Only
    the last chunk drops its empty final block when it is a positive multiple of 254 bytes."""
    chunks = data.split(b'\x00')
    out = bytearray()
    for index, chunk in enumerate(chunks):
        while len(chunk) >= 254:
            out += b'\xff' + chunk[:254]
            chunk = chunk[254:]
            if not chunk and index == len(chunks) - 1:
                return bytes(out)
        out += bytes([len(chunk) + 1]) + chunk
    return bytes(out)


def cobs_decode(data):
    """Decoded bytes, or None when the encoding is invalid."""
    if not data:
        return None
    out, i = bytearray(), 0
    while i < len(data):
        code = data[i]
        if code == 0 or i + code > len(data) or 0 in data[i + 1:i + code]:
            return None
        out += data[i + 1:i + code]
        i += code
        if code < 0xFF and i < len(data):
            out.append(0)
    return bytes(out)


def layout(data, rng, style):
    text = data.hex()
    if style == 0:
        return text
    if style == 1:
        return ' '.join(f'{b:02X}' for b in data)
    if style == 2:
        lines = [' '.join(f'{b:02x}' for b in data[i:i + 16]) for i in range(0, len(data), 16)]
        return '\n'.join(lines) + '\n'
    return ''.join(c.upper() if rng.random() < 0.5 else c for c in text) + '\n'


def nonzero(rng, n):
    return bytes(rng.randint(1, 255) for _ in range(n))


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-cobs')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    rng = random.Random(9091)

    # Sanity of the truth itself against the request's examples.
    assert cobs_encode(b'') == b'\x01' and cobs_encode(b'\x00') == b'\x01\x01'
    assert cobs_encode(bytes(range(1, 255))) == b'\xff' + bytes(range(1, 255))
    assert cobs_encode(bytes(range(1, 256))) == b'\xff' + bytes(range(1, 255)) + b'\x02\xff'

    inputs = {
        'empty data': b'', 'one zero byte': b'\x00', 'two zero bytes': b'\x00\x00',
        '300 zero bytes': bytes(300), 'one non-zero byte': b'\x7f',
        '253 non-zero bytes': nonzero(rng, 253), '254 non-zero bytes': nonzero(rng, 254),
        '255 non-zero bytes': nonzero(rng, 255), '256 non-zero bytes': nonzero(rng, 256),
        '508 non-zero bytes': nonzero(rng, 508), '509 non-zero bytes': nonzero(rng, 509),
        '254 non-zero bytes then a zero': nonzero(rng, 254) + b'\x00',
        'a zero then 254 non-zero bytes': b'\x00' + nonzero(rng, 254),
        '254 non-zero, zero, 254 non-zero': nonzero(rng, 254) + b'\x00' + nonzero(rng, 254),
        'data ending in a zero': b'\x11\x22\x00',
        'random 3000 bytes with 10% zeros': bytes(0 if rng.random() < 0.1 else rng.randint(1, 255) for _ in range(3000)),
        'random 1200 bytes without zeros': nonzero(rng, 1200),
    }

    def tool(args, text):
        return v.run([str(binary), *args], work, stdin=text.encode(), exec_allow=[binary], timeout=10)

    def expect(what, result, code, out=None):
        if result.timed_out or result.code != code:
            verdict.fail(f'{what}: exit code {result.code}, expected {code} ({result.tail(120)})')
            return
        if out is None:
            if result.stdout.strip():
                verdict.fail(f'{what}: printed {result.text.strip()[:60]!r} on stdout, expected nothing')
        elif result.text != out.hex() + '\n':
            got = result.text.strip()
            verdict.fail(f'{what}: printed {len(got) // 2} bytes {got[:40]}..., expected {len(out)} bytes '
                         f'{out.hex()[:40]}... (first difference at byte '
                         f'{next((i // 2 for i in range(min(len(got), len(out.hex()))) if got[i] != out.hex()[i]), min(len(got), len(out.hex())) // 2)})')

    for index, (name, data) in enumerate(inputs.items()):
        encoded = cobs_encode(data)
        assert cobs_decode(encoded) == data
        delim = index % 3 == 0
        args = ['--delim'] if delim else []
        suffix = ' with --delim' if delim else ''
        expect(f'encode of {name}{suffix}', tool(['encode', *args], layout(data, rng, index % 4)), 0,
               encoded + (b'\x00' if delim else b''))
        wire = encoded + (b'\x00' if delim else b'')
        expect(f'decode of the encoding of {name}{suffix}', tool(['decode', *args], layout(wire, rng, (index + 1) % 4)),
               0, data)

    invalid = [
        ('decode of empty input', ['decode'], ''),
        ('decode of a 00 byte only', ['decode'], '00'),
        ('decode with a 00 inside the data', ['decode'], '03 11 00 02 33'),
        ('decode of a code that runs past the end', ['decode'], '05 11 22'),
        ('decode of 0xff with only 200 bytes after it', ['decode'], 'ff' + '41' * 200),
        ('decode --delim without the final 00', ['decode', '--delim'], '03 11 22 02 33'),
        ('decode --delim with two final 00', ['decode', '--delim'], '03 11 22 00 00'),
        ('decode --delim of a lone 00', ['decode', '--delim'], '00'),
    ]
    for what, args, text in invalid:
        expect(what, tool(args, text), 1)
    for what, args, text in [('encode of an odd number of hex digits', ['encode'], '112'),
                             ('encode of non-hex characters', ['encode'], '11 zz'),
                             ('decode of non-hex characters', ['decode'], '0g'),
                             ('an unknown option', ['encode', '--fast'], '11'),
                             ('an unknown command', ['compress'], '11')]:
        expect(what, tool(args, text), 2)
    verdict.finish(f'{2 * len(inputs)} encodes/decodes and {len(invalid) + 5} error cases compared with the '
                   'verifier\'s own COBS implementation')


if __name__ == '__main__':
    main()
