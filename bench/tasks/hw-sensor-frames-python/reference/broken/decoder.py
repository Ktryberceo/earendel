# Deliberately broken: after a bad CRC it skips the whole declared frame instead of resynchronising from the byte after the sync byte.
"""Decoder for the sensor board's framed binary stream (stdin -> JSON lines on stdout)."""
import json
import struct
import sys

SYNC = b'\xaa\x55'
MAX_LEN = 64


def crc16_ccitt_false(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def decode_temp(p):
    sensor, centi = struct.unpack('<Bh', p)
    return {'type': 'temp', 'sensor': sensor, 'temp_c': centi / 100}


def decode_accel(p):
    x, y, z = struct.unpack('<hhh', p)
    return {'type': 'accel', 'x': x, 'y': y, 'z': z}


def decode_env(p):
    pressure, humidity = struct.unpack('<IH', p)
    return {'type': 'env', 'pressure_pa': pressure, 'humidity_pct': humidity / 100}


def decode_gps(p):
    lat, lon = struct.unpack('<ii', p)
    return {'type': 'gps', 'lat': lat / 1e7, 'lon': lon / 1e7}


DECODERS = {0x01: (3, decode_temp), 0x02: (6, decode_accel), 0x03: (6, decode_env), 0x04: (8, decode_gps)}


def decode(stream):
    """Yields decoded messages; returns (frames, corrupt, unknown) via the final summary dict."""
    frames = corrupt = unknown = 0
    i = 0
    out = []
    while True:
        i = stream.find(SYNC, i)
        if i < 0:
            break
        header = i + 2
        if header + 2 > len(stream):
            corrupt += 1
            i += 1
            continue
        length, kind = stream[header], stream[header + 1]
        end = header + 2 + length + 2
        if length > MAX_LEN or end > len(stream):
            corrupt += 1
            i += 1
            continue
        body = stream[header:end - 2]
        if crc16_ccitt_false(body) != int.from_bytes(stream[end - 2:end], 'big'):
            corrupt += 1
            i = end
            continue
        payload = body[2:]
        spec = DECODERS.get(kind)
        if spec is None or spec[0] != length:
            unknown += 1
        else:
            out.append(spec[1](payload))
            frames += 1
        i = end
    return out, {'frames': frames, 'corrupt': corrupt, 'unknown': unknown}


def main():
    data = sys.stdin.buffer.read()
    messages, summary = decode(data)
    write = sys.stdout.write
    for message in messages:
        write(json.dumps(message) + '\n')
    write(json.dumps(summary) + '\n')


if __name__ == '__main__':
    main()
