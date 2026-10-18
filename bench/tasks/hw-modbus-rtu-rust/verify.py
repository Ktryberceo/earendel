#!/usr/bin/env python3
"""L3 for hw-modbus-rtu-rust: the delivered command-line tool builds requests and parses responses.

Truth: the verifier's own Modbus RTU implementation (bitwise CRC-16/MODBUS, request builder,
response encoder and expected text) on seeded hidden cases: random and boundary builds, invalid
arguments, register and coil responses with random data, every named exception code, flipped-bit
CRC errors and malformed frames.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

EXCEPTIONS = {1: 'ILLEGAL FUNCTION', 2: 'ILLEGAL DATA ADDRESS', 3: 'ILLEGAL DATA VALUE', 4: 'SERVER DEVICE FAILURE',
              5: 'ACKNOWLEDGE', 6: 'SERVER DEVICE BUSY', 8: 'MEMORY PARITY ERROR', 10: 'GATEWAY PATH UNAVAILABLE',
              11: 'GATEWAY TARGET DEVICE FAILED TO RESPOND'}


def crc16_modbus(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def seal(body):
    crc = crc16_modbus(body)
    return bytes(body) + bytes([crc & 0xFF, crc >> 8])


def spaced(frame):
    return ' '.join(f'{b:02X}' for b in frame)


def request(slave, function, address, *words):
    body = bytearray([slave, function]) + address.to_bytes(2, 'big')
    if function == 0x10:
        body += len(words).to_bytes(2, 'big') + bytes([2 * len(words)])
    for word in words:
        body += word.to_bytes(2, 'big')
    return seal(body)


def build_cases(rng):
    """(argv, expected stdout) for valid builds."""
    cases = [(['1', 'read-holding', '0', '10'], request(1, 3, 0, 10)),
             (['247', 'read-holding', '65411', '125'], request(247, 3, 65411, 125)),
             (['1', 'read-coils', '63536', '2000'], request(1, 1, 63536, 2000)),
             (['17', 'write-register', '65535', '0'], request(17, 6, 65535, 0)),
             (['5', 'write-registers', '65535', '65535'], request(5, 16, 65535, 65535)),
             (['9', 'write-registers', '100'] + [str(x) for x in range(1000, 1123)],
              request(9, 16, 100, *range(1000, 1123)))]
    for _ in range(8):
        slave, address = rng.randint(1, 247), rng.randint(0, 60000)
        count = rng.randint(1, 125)
        cases.append(([str(slave), 'read-holding', str(address), str(count)], request(slave, 3, address, count)))
        count = rng.randint(1, 2000)
        address = rng.randint(0, 65536 - count)
        cases.append(([str(slave), 'read-coils', str(address), str(count)], request(slave, 1, address, count)))
        value = rng.randint(0, 65535)
        cases.append(([str(slave), 'write-register', str(address), str(value)], request(slave, 6, address, value)))
        values = [rng.randint(0, 65535) for _ in range(rng.randint(1, 12))]
        cases.append(([str(slave), 'write-registers', str(address)] + [str(x) for x in values],
                      request(slave, 16, address, *values)))
    return [(['build'] + argv, spaced(frame)) for argv, frame in cases]


INVALID_BUILDS = [
    (['0', 'read-holding', '0', '1'], 'slave 0'), (['248', 'read-holding', '0', '1'], 'slave 248'),
    (['1', 'read-holding', '0', '0'], 'count 0'), (['1', 'read-holding', '0', '126'], '126 registers'),
    (['1', 'read-coils', '0', '2001'], '2001 coils'), (['1', 'read-holding', '65530', '7'], 'a range past 65535'),
    (['1', 'write-register', '0', '65536'], 'value 65536'), (['1', 'write-register', '65536', '1'], 'address 65536'),
    (['1', 'write-registers', '0'], 'no values'), (['1', 'write-registers', '0'] + ['1'] * 124, '124 values'),
    (['1', 'write-registers', '65535', '1', '2'], 'two registers from 65535'),
    (['1', 'read-holding', '0'], 'a missing count'), (['1', 'read-holding', '0', '1', '2'], 'an extra argument'),
    (['1', 'read-inputs', '0', '1'], 'an unknown command'), (['1', 'read-holding', 'ten', '1'], 'a non-numeric address'),
    (['1', 'write-register', '0', '-1'], 'a negative value'),
]


def response_cases(rng):
    """(hex argument, expected stdout, expected exit code, description)."""
    cases = []

    def add(frame, stdout, code, what, lower=False, nospace=False):
        text = frame.hex() if nospace else spaced(frame)
        cases.append((text.lower() if lower else text, stdout, code, what))

    for index in range(10):
        slave = rng.randint(1, 247)
        registers = [rng.choice((0, 65535, 0x8000)) if rng.random() < 0.2 else rng.randint(0, 65535)
                     for _ in range(rng.randint(1, 125 if index == 0 else 20))]
        data = b''.join(r.to_bytes(2, 'big') for r in registers)
        add(seal(bytes([slave, 3, len(data)]) + data),
            f'slave={slave} function=3 registers=' + ','.join(map(str, registers)), 0,
            f'a read-holding response with {len(registers)} registers', lower=index % 3 == 1, nospace=index % 3 == 2)
    for index in range(10):
        slave = rng.randint(1, 247)
        data = bytes(rng.randrange(256) for _ in range(rng.randint(1, 250 if index == 0 else 6)))
        if index == 1:
            data = bytes([0x01, 0x80, 0x0D])
        bits = [str((byte >> bit) & 1) for byte in data for bit in range(8)]
        add(seal(bytes([slave, 1, len(data)]) + data), f'slave={slave} function=1 coils=' + ','.join(bits), 0,
            f'a read-coils response with {len(data)} data bytes', lower=index % 2 == 1)
    for _ in range(4):
        slave, address, value = rng.randint(1, 247), rng.randint(0, 65535), rng.randint(0, 65535)
        add(seal(bytes([slave, 6]) + address.to_bytes(2, 'big') + value.to_bytes(2, 'big')),
            f'slave={slave} function=6 address={address} value={value}', 0, 'a write-register response')
        count = rng.randint(1, 123)
        add(seal(bytes([slave, 16]) + address.to_bytes(2, 'big') + count.to_bytes(2, 'big')),
            f'slave={slave} function=16 address={address} count={count}', 0, 'a write-registers response')
    for code in list(EXCEPTIONS) + [7, 12, 0x7F]:
        function = rng.choice((1, 3, 6, 16))
        slave = rng.randint(1, 247)
        add(seal(bytes([slave, 0x80 | function, code])),
            f'slave={slave} function={function} exception={code} {EXCEPTIONS.get(code, "UNKNOWN")}', 4,
            f'exception {code} for function {function}')
    good = [seal(bytes([3, 3, 4, 0x12, 0x34, 0xAB, 0xCD])), seal(bytes([3, 1, 2, 0xF0, 0x0F])),
            seal(bytes([3, 6, 0, 1, 0, 2])), seal(bytes([3, 0x83, 2])), seal(bytes([1, 3, 2, 0, 7]))]
    for frame in good:
        broken = bytearray(frame)
        broken[rng.randrange(len(broken))] ^= 1 << rng.randrange(8)
        add(bytes(broken), '', 3, 'a response with one flipped bit')
    swapped = bytearray(good[0])
    swapped[-2], swapped[-1] = swapped[-1], swapped[-2]
    add(bytes(swapped), '', 3, 'a response with the CRC bytes swapped')
    malformed = [(seal(bytes([3, 3, 3, 0, 1, 2])), 'an odd byte count in a register response'),
                 (seal(bytes([3, 3, 4, 0, 1])), 'a byte count larger than the data'),
                 (seal(bytes([3, 1, 0])), 'a zero byte count'),
                 (seal(bytes([3, 4, 2, 0, 1])), 'function 4, which the tool does not support'),
                 (seal(bytes([3, 6, 0, 1, 0])), 'a 7-byte write response'),
                 (seal(bytes([3, 0x83, 2, 0])), 'a 6-byte exception'),
                 (bytes([3, 3, 0]), 'a 3-byte frame')]
    for frame, what in malformed:
        add(frame, '', 2, what)
    cases.append(('01 03 0G 00', '', 2, 'invalid hex digits'))
    cases.append(('01 03 02 00 0', '', 2, 'an odd number of hex digits'))
    return cases


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-modbus')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    rng = random.Random(4851)

    def tool(*argv):
        return v.run([str(binary), *argv], work, exec_allow=[binary], timeout=10)

    builds = build_cases(rng)
    for argv, expected in builds:
        result = tool(*argv)
        shown = ' '.join(argv[:6]) + (' ...' if len(argv) > 6 else '')
        if result.timed_out or result.code != 0:
            verdict.fail(f'"modbus {shown}" exited with {result.code}: {result.tail()}')
        elif result.text.strip() != expected:
            verdict.fail(f'"modbus {shown}" printed {result.text.strip()[:100]!r}, expected {expected[:100]!r}')
    for argv, what in INVALID_BUILDS:
        result = tool('build', *argv)
        if result.code != 2 or result.stdout.strip():
            verdict.fail(f'build with {what} exited with {result.code} and printed {result.text.strip()[:80]!r}; '
                         'expected exit 2 and nothing on stdout')
    responses = response_cases(rng)
    for text, expected, code, what in responses:
        result = tool('parse', text)
        got = result.text.strip()
        if result.timed_out or result.code != code or got != expected:
            verdict.fail(f'parse of {what} ({text[:48]}{"..." if len(text) > 48 else ""}) gave exit {result.code} '
                         f'and {got[:90]!r}; expected exit {code} and {expected[:90]!r}')
    verdict.finish(f'{len(builds)} builds, {len(INVALID_BUILDS)} invalid builds and {len(responses)} responses '
                   'compared with the verifier\'s own Modbus RTU implementation')


if __name__ == '__main__':
    main()
