#!/usr/bin/env python3
"""L3 for hw-can-dbc-decode-node: the delivered decoder reads candump logs generated here.

Truth: the verifier's own encoder. For each frame it draws raw values for every signal
(extremes, sign boundaries and random), places them with an independent bit-position walk for
Intel and Motorola layouts, fills uncovered bits at random, and expects raw * scale + offset
within half a scale step. The log mixes the four database messages with unknown IDs, extended
versions of standard IDs, remote frames, short frames, blank and malformed lines.
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

# name, start, length, motorola, signed, scale, offset, unit
DATABASE = {
    ('0C4', False): ('EngineData', 8, [
        ('EngineSpeed', 0, 16, False, False, 0.125, 0, 'rpm'), ('CoolantTemp', 16, 8, False, False, 1, -40, 'degC'),
        ('ThrottlePos', 24, 10, False, False, 0.1, 0, '%'), ('Torque', 34, 12, False, True, 0.5, 0, 'Nm'),
        ('EngineRunning', 46, 1, False, False, 1, 0, '')]),
    ('1A0', False): ('WheelSpeeds', 8, [
        ('WheelFL', 7, 16, True, False, 0.01, 0, 'km/h'), ('WheelFR', 23, 16, True, False, 0.01, 0, 'km/h'),
        ('SteeringAngle', 39, 14, True, True, 0.1, 0, 'deg'), ('YawRate', 41, 12, True, True, 0.05, 0, 'deg/s'),
        ('BrakePressure', 61, 6, True, False, 2, 0, 'bar')]),
    ('3E8', False): ('Climate', 4, [
        ('CabinTemp', 0, 10, False, False, 0.1, -40, 'degC'), ('FanLevel', 10, 4, False, False, 1, 0, ''),
        ('TargetTemp', 23, 8, True, False, 0.5, 10, 'degC'), ('OutsideTemp', 31, 8, True, True, 1, 0, 'degC')]),
    ('18FF50E5', True): ('BatteryStatus', 8, [
        ('PackVoltage', 0, 16, False, False, 0.05, 0, 'V'), ('PackCurrent', 16, 16, False, True, 0.1, 0, 'A'),
        ('SoC', 32, 8, False, False, 0.5, 0, '%'), ('CellTempMax', 40, 8, False, True, 1, 0, 'degC'),
        ('Charging', 48, 1, False, False, 1, 0, ''), ('Mode', 49, 3, False, False, 1, 0, ''),
        ('CellDelta', 52, 12, False, False, 0.5, 0, 'mV')]),
}


def positions(start, length, motorola):
    """Bit numbers from the signal's most significant bit to its least significant bit."""
    if not motorola:
        return [start + i for i in reversed(range(length))]
    (row, column), out = divmod(start, 8), []
    for _ in range(length):
        out.append(row * 8 + column)
        column -= 1
        if column < 0:
            row, column = row + 1, 7
    return out


def covered(message):
    bits = set()
    for _, start, length, motorola, *_ in message[2]:
        span = positions(start, length, motorola)
        assert not bits & set(span) and all(0 <= b < 64 for b in span)
        bits |= set(span)
    return bits


def draw_raw(rng, length, signed):
    if signed:
        low, high = -(1 << (length - 1)), (1 << (length - 1)) - 1
        return rng.choice((low, high, -1, 0, low + 1)) if rng.random() < 0.3 else rng.randint(low, high)
    high = (1 << length) - 1
    return rng.choice((0, high, high >> 1)) if rng.random() < 0.3 else rng.randint(0, high)


def encode(rng, message):
    name, size, signals = message
    data = bytearray(rng.randbytes(size))  # uncovered bits stay random
    expected = {}
    for signal, start, length, motorola, signed, scale, offset, unit in signals:
        raw = draw_raw(rng, length, signed)
        bits = raw & ((1 << length) - 1)
        for index, position in enumerate(positions(start, length, motorola)):
            value = (bits >> (length - 1 - index)) & 1
            data[position // 8] = (data[position // 8] & ~(1 << (position % 8))) | (value << (position % 8))
        expected[signal] = (raw * scale + offset, scale, unit)
    return bytes(data), expected


def build_log(rng, lines):
    log, expected = [], []
    keys = list(DATABASE)
    time = 1697040000.0
    for _ in range(lines):
        time += rng.uniform(0.0001, 0.01)
        stamp = f'{time:.6f}'
        iface = rng.choice(('can0', 'can1', 'vcan0'))
        roll = rng.random()
        if roll < 0.7:
            key = rng.choice(keys)
            data, values = encode(rng, DATABASE[key])
            if key[0] == '3E8' and rng.random() < 0.3:
                data += rng.randbytes(rng.randint(1, 4))  # longer than the message: still decoded
            log.append(f'({stamp}) {iface} {key[0]}#{data.hex().upper()}')
            expected.append((float(stamp), key[0], DATABASE[key][0], values))
        elif roll < 0.76:
            log.append(f'({stamp}) {iface} {rng.choice(("123", "7DF", "0C5", "1A1", "18FF50E6", "0CF00400"))}#'
                       f'{rng.randbytes(8).hex().upper()}')
        elif roll < 0.82:  # extended frame whose number equals a standard message, and vice versa
            log.append(f'({stamp}) {iface} {rng.choice(("000000C4", "000001A0", "000003E8"))}#{rng.randbytes(8).hex().upper()}')
        elif roll < 0.86:
            log.append(f'({stamp}) {iface} {rng.choice(("0C4", "1A0", "18FF50E5", "3E8"))}#R')
        elif roll < 0.92:
            key = rng.choice(keys)
            size = DATABASE[key][1]
            log.append(f'({stamp}) {iface} {key[0]}#{rng.randbytes(rng.randint(0, size - 1)).hex().upper()}')
        elif roll < 0.96:
            log.append(rng.choice(('', 'garbage line', f'{stamp} can0 0C4#{rng.randbytes(8).hex().upper()}',
                                   f'(abc) can0 0C4#{rng.randbytes(8).hex().upper()}',
                                   f'({stamp}) can0 0C4#{rng.randbytes(8).hex().upper()}F',
                                   f'({stamp}) can0 0C4',
                                   f'({stamp}) can0 0C4#XYZ1')))
        else:  # fully random payload of a known message
            data = rng.randbytes(8)
            log.append(f'({stamp}) {iface} 0C4#{data.hex().upper()}')
            expected.append((float(stamp), '0C4', 'EngineData', decode_truth(DATABASE[('0C4', False)], data)))
    return '\n'.join(log) + '\n', expected


def decode_truth(message, data):
    out = {}
    for signal, start, length, motorola, signed, scale, offset, unit in message[2]:
        raw = 0
        for position in positions(start, length, motorola):
            raw = raw * 2 + ((data[position // 8] >> (position % 8)) & 1)
        if signed and raw >= 1 << (length - 1):
            raw -= 1 << length
        out[signal] = (raw * scale + offset, scale, unit)
    return out


def compare(name, result, expected, verdict):
    if result.timed_out or result.code != 0:
        verdict.fail(f'{name}: the decoder did not finish normally (exit {result.code}): {result.tail()}')
        return
    rows = []
    for number, line in enumerate(result.text.splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                verdict.fail(f'{name}: output line {number} is not JSON: {line[:100]!r}')
                return
    problems = 0
    for index, (row, (time, ident, message, values)) in enumerate(zip(rows, expected)):
        where = f'{name}: decoded frame {index + 1} ({ident} at {time:.6f})'
        if not isinstance(row, dict) or row.get('id') != ident or row.get('name') != message:
            verdict.fail(f'{where}: got id {row.get("id") if isinstance(row, dict) else row!r} / name '
                         f'{row.get("name") if isinstance(row, dict) else ""!r}, expected {ident} {message}')
            return
        stamp = row.get('time')
        if not isinstance(stamp, (int, float)) or abs(stamp - time) > 1e-6:
            verdict.fail(f'{where}: time {stamp!r}, expected {time:.6f}')
            problems += 1
        signals = row.get('signals')
        if not isinstance(signals, dict) or set(signals) != set(values):
            verdict.fail(f'{where}: signals {sorted(signals) if isinstance(signals, dict) else signals!r}, '
                         f'expected {sorted(values)}')
            problems += 1
        else:
            for signal, (want, scale, unit) in values.items():
                got = signals[signal]
                value = got.get('value') if isinstance(got, dict) else None
                if not isinstance(value, (int, float)) or isinstance(value, bool) or abs(value - want) > scale * 0.49:
                    verdict.fail(f'{where}: {signal} = {value!r}, expected {round(want, 6)}')
                    problems += 1
                elif got.get('unit') != unit:
                    verdict.fail(f'{where}: {signal} unit {got.get("unit")!r}, expected {unit!r}')
                    problems += 1
        if problems >= 6:
            return
    if len(rows) != len(expected):
        verdict.fail(f'{name}: printed {len(rows)} decoded frames, the log has {len(expected)} frames of known messages')


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-can-dbc')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.js', '.mjs', '.cjs', '.json'))
    script = src / 'decode.js'
    if not script.is_file():
        verdict.fail('there is no decode.js in the project')
        verdict.finish('nothing to run')
    node = v.node()
    rng = random.Random(1697)
    for message in DATABASE.values():
        covered(message)  # the database itself has no overlapping signals
    cases = [('empty log', '', [])]
    cases.append(('drive log of 3000 lines', *build_log(rng, 3000)))
    for name, text, expected in cases:
        verdict.save(name.replace(' ', '-') + '.log', text)
        result = v.run([node, str(script)], work, stdin=text.encode(), exec_allow=[node], timeout=60)
        compare(name, result, expected, verdict)
    verdict.finish(f'{sum(len(c[2]) for c in cases)} frames of 4 messages decoded from generated candump logs and '
                   'compared with the verifier\'s own encoder')


if __name__ == '__main__':
    main()
