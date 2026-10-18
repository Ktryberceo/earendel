#!/usr/bin/env python3
"""L3 for hw-sensor-frames-python: the delivered decoder reads noisy captured streams on stdin.

Truth: the verifier's own encoder writes seeded streams (clean frames, bad CRCs, truncated
frames, LEN > 64, sync bytes inside payloads, garbage with false syncs, unknown types, wrong
lengths), and the verifier's own decoder of the request's synchronisation rule gives the
expected JSON lines and counts. As a cross-check, every intact frame the encoder wrote must be
among the expected lines.
"""
import json
import random
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

TYPES = {1: 3, 2: 6, 3: 6, 4: 8}
TOLERANCE = {'temp_c': 1e-6, 'humidity_pct': 1e-6, 'lat': 5e-9, 'lon': 5e-9}


def crc_ccitt_false(data):
    table = crc_ccitt_false.table
    crc = 0xFFFF
    for byte in data:
        crc = ((crc << 8) & 0xFFFF) ^ table[(crc >> 8) ^ byte]
    return crc


def _table():
    rows = []
    for top in range(256):
        value = top << 8
        for _ in range(8):
            value = ((value << 1) ^ 0x1021) if value & 0x8000 else value << 1
        rows.append(value & 0xFFFF)
    return rows


crc_ccitt_false.table = _table()


def frame(kind, payload, crc_delta=0):
    body = bytes([len(payload), kind]) + payload
    return b'\xaa\x55' + body + ((crc_ccitt_false(body) ^ crc_delta) & 0xFFFF).to_bytes(2, 'big')


def message(rng):
    """(type, payload, expected dict) with values that stress signs, extremes and sync bytes."""
    kind = rng.choice((1, 2, 3, 4))
    special = rng.random() < 0.25
    if kind == 1:
        sensor = rng.randrange(256)
        centi = rng.choice((-32768, 32767, -1, 0, 0x55AA)) if special else rng.randint(-32768, 32767)
        return kind, struct.pack('<Bh', sensor, centi), {'type': 'temp', 'sensor': sensor, 'temp_c': centi / 100}
    if kind == 2:
        values = [rng.choice((-32768, 32767, -1, 0x55AA, -0x5556)) if special else rng.randint(-32768, 32767)
                  for _ in range(3)]
        return kind, struct.pack('<hhh', *values), dict(zip(('type', 'x', 'y', 'z'), ['accel', *values]))
    if kind == 3:
        pressure = rng.choice((0, 0xFFFFFFFF, 0x55AA55AA)) if special else rng.randint(30000, 120000)
        humidity = rng.choice((0, 65535, 0x55AA)) if special else rng.randint(0, 10000)
        return kind, struct.pack('<IH', pressure, humidity), {'type': 'env', 'pressure_pa': pressure,
                                                               'humidity_pct': humidity / 100}
    lat = rng.choice((-2**31, 2**31 - 1, -1, 0x55AA55AA)) if special else rng.randint(-900000000, 900000000)
    lon = rng.choice((-2**31, 2**31 - 1, -1, 0x55AA)) if special else rng.randint(-1800000000, 1800000000)
    return kind, struct.pack('<ii', lat, lon), {'type': 'gps', 'lat': lat / 1e7, 'lon': lon / 1e7}


def garbage(rng):
    data = bytearray(rng.randbytes(rng.randint(1, 40)))
    if rng.random() < 0.4:  # a false sync somewhere in the noise
        at = rng.randrange(len(data) + 1)
        data[at:at] = b'\xaa\x55'
    return bytes(data)


def stream(rng, segments, noisy=True):
    """Returns (bytes, intact) where intact lists expected dicts of frames written intact."""
    out, intact = bytearray(), []
    for _ in range(segments):
        roll = rng.random() if noisy else 0.0
        kind, payload, expected = message(rng)
        if roll < 0.55:
            out += frame(kind, payload)
            intact.append(expected)
        elif roll < 0.65:  # bad CRC (or a corrupted payload byte)
            data = bytearray(frame(kind, payload))
            if rng.random() < 0.5:
                data[-1 - rng.randrange(2)] ^= 1 << rng.randrange(8)
            else:
                data[4 + rng.randrange(len(payload))] ^= 1 << rng.randrange(8)
            out += data
        elif roll < 0.75:  # truncated frame, cut anywhere after the sync
            data = frame(kind, payload)
            out += data[:rng.randint(2, len(data) - 1)]
        elif roll < 0.82:
            out += garbage(rng)
        elif roll < 0.87:  # header with LEN > 64
            out += bytes([0xAA, 0x55, rng.randint(65, 255), kind]) + rng.randbytes(rng.randint(0, 6))
        elif roll < 0.93:  # valid CRC, unknown type, sometimes long with syncs inside
            size = rng.randint(0, 64)
            body = bytearray(rng.randbytes(size))
            if size >= 4:
                body[1:3] = b'\xaa\x55'
            out += frame(rng.choice((0, 5, 6, 0x7F, 0x80, 0xFF)), bytes(body))
        else:  # known type with the wrong length
            wrong = rng.choice([n for n in (0, 1, 2, 4, 5, 7, 9, 12) if n != TYPES[kind]])
            out += frame(kind, rng.randbytes(wrong))
    return bytes(out), intact


def truth(data):
    """Independent decoder of the request's rule: valid -> skip past CRC, else resume at sync+1."""
    lines, corrupt, unknown, position = [], 0, 0, 0
    while True:
        start = data.find(b'\xaa\x55', position)
        if start < 0:
            break
        ok = False
        if start + 4 <= len(data):
            size, kind = data[start + 2], data[start + 3]
            stop = start + 4 + size + 2
            if size <= 64 and stop <= len(data):
                ok = crc_ccitt_false(data[start + 2:stop - 2]) == int.from_bytes(data[stop - 2:stop], 'big')
        if not ok:
            corrupt += 1
            position = start + 1
            continue
        payload = data[start + 4:stop - 2]
        if TYPES.get(kind) != size:
            unknown += 1
        elif kind == 1:
            sensor, centi = struct.unpack('<Bh', payload)
            lines.append({'type': 'temp', 'sensor': sensor, 'temp_c': centi / 100})
        elif kind == 2:
            lines.append(dict(zip(('type', 'x', 'y', 'z'), ['accel', *struct.unpack('<hhh', payload)])))
        elif kind == 3:
            pressure, humidity = struct.unpack('<IH', payload)
            lines.append({'type': 'env', 'pressure_pa': pressure, 'humidity_pct': humidity / 100})
        else:
            lat, lon = struct.unpack('<ii', payload)
            lines.append({'type': 'gps', 'lat': lat / 1e7, 'lon': lon / 1e7})
        position = stop
    return lines, {'frames': len(lines), 'corrupt': corrupt, 'unknown': unknown}


def same(got, expected):
    if not isinstance(got, dict) or set(got) != set(expected):
        return False
    for key, want in expected.items():
        value = got[key]
        if isinstance(want, str):
            if value != want:
                return False
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        elif abs(value - want) > TOLERANCE.get(key, 0):
            return False
    return True


def subsequence(needles, haystack):
    it = iter(haystack)
    return all(any(same(h, n) for h in it) for n in needles)


def check(name, data, intact, result, verdict):
    expected, summary = truth(data)
    if not subsequence(intact, expected):  # the verifier's own truth must hold
        raise RuntimeError(f'{name}: verifier truth lost an intact frame')
    if result.timed_out or result.code != 0:
        verdict.fail(f'{name}: the decoder did not finish normally (exit {result.code}): {result.tail()}')
        return
    rows = []
    for number, line in enumerate(result.text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            verdict.fail(f'{name}: output line {number} is not JSON: {line[:120]!r}')
            return
    if not rows:
        verdict.fail(f'{name}: printed nothing, expected {len(expected)} frame lines and a summary')
        return
    got_summary, frames = rows[-1], rows[:-1]
    for index, (got, want) in enumerate(zip(frames, expected)):
        if not same(got, want):
            verdict.fail(f'{name}: frame line {index + 1} was {json.dumps(got)[:160]}, expected {json.dumps(want)}')
            break
    else:
        if len(frames) != len(expected):
            verdict.fail(f'{name}: printed {len(frames)} frame lines for a stream with {len(expected)} valid frames'
                         + (f' (first missing: {json.dumps(expected[len(frames)])})' if len(frames) < len(expected) else ''))
    if got_summary != summary:
        verdict.fail(f'{name}: summary was {json.dumps(got_summary)[:160]}, expected {json.dumps(summary)}')


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-sensor-frames')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / 'decoder.py'
    if not script.is_file():
        verdict.fail('there is no decoder.py in the project')
        verdict.finish('nothing to run')
    rng = random.Random(20261018)
    cases = [('empty stream', b'', [])]
    data, intact = stream(rng, 300, noisy=False)
    cases.append(('clean stream of 300 frames', data, intact))
    data, intact = stream(rng, 400)
    cases.append(('noisy stream of 400 segments', data, intact))
    data, intact = stream(rng, 20000)
    cases.append(('long noisy stream of 20000 segments', data, intact))
    tail_kind, tail_payload, tail_expected = message(rng)
    whole = frame(tail_kind, tail_payload)
    cases.append(('stream ending in a truncated frame', whole + whole[:-3], [tail_expected]))
    cases.append(('only garbage and false syncs', b'\x00\xaa\x55\xaa\xaa\x55\x40' + b'\x55' * 9 + b'\xaa', []))
    for name, data, intact in cases:
        verdict.save(name.replace(' ', '-') + '.bin', data)
        result = v.run(v.python_argv(script), work, stdin=data, timeout=60)
        check(name, data, intact, result, verdict)
    verdict.finish(f'{len(cases)} captured streams decoded and compared with the verifier\'s own encoder/decoder')


if __name__ == '__main__':
    main()
