import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from isotp import Reassembler, parse_line  # noqa: E402


def frames(payload):
    """Segmenta un payload in frame ISO-TP (senza padding)."""
    if len(payload) <= 7:
        return [bytes([len(payload)]) + payload]
    n = len(payload)
    out = [bytes([0x10 | (n >> 8), n & 0xFF]) + payload[:6]]
    sn, pos = 1, 6
    while pos < n:
        out.append(bytes([0x20 | sn]) + payload[pos:pos + 7])
        sn, pos = (sn + 1) % 16, pos + 7
    return out


def feed_all(reassembler, can_id, data_frames):
    events = []
    for data in data_frames:
        events += reassembler.feed(can_id, data)
    return events


class ReassemblerTests(unittest.TestCase):
    def test_single_frame_ignores_padding(self):
        r = Reassembler()
        self.assertEqual(r.feed('7E0', bytes.fromhex('0322F190CCCCCCCC')), ['7E0 3 22F190'])

    def test_long_message_wraps_sequence_number(self):
        payload = bytes(range(256)) * 2
        r = Reassembler()
        sns = [f[0] & 0x0F for f in frames(payload)[1:]]
        self.assertIn(0, sns)
        self.assertEqual(feed_all(r, '7E8', frames(payload)), [f'7E8 512 {payload.hex().upper()}'])

    def test_sequence_error_drops_message(self):
        r = Reassembler()
        fs = frames(bytes(30))
        fs[2] = bytes([0x25]) + fs[2][1:]
        events = feed_all(r, '7E8', fs)
        self.assertEqual(events, ['7E8 errore sequenza: atteso 2, ricevuto 5'])

    def test_interleaved_ids_are_independent(self):
        r = Reassembler()
        a, b = frames(b'A' * 20), frames(b'B' * 9)
        events = []
        events += r.feed('7E0', a[0])
        events += r.feed('7E8', b[0])
        events += r.feed('7E8', bytes([0x30, 0, 0]))
        events += r.feed('7E0', a[1])
        events += r.feed('7E8', b[1])
        events += r.feed('7E0', a[2])
        self.assertEqual(events, ['7E8 9 ' + '42' * 9, '7E0 20 ' + '41' * 20])

    def test_new_first_frame_interrupts(self):
        r = Reassembler()
        first = frames(bytes(20))
        events = r.feed('100', first[0]) + feed_all(r, '100', frames(b'\x01' * 3))
        self.assertEqual(events, ['100 messaggio interrotto', '100 3 010101'])

    def test_parse_line(self):
        self.assertEqual(parse_line('(1.5) 7E8#0102'), ('7E8', b'\x01\x02'))
        self.assertIsNone(parse_line('(1.5) 7E8#012'))
        self.assertIsNone(parse_line('(1.5) 7E8 0102'))
        self.assertIsNone(parse_line('(1.5) 7E8#000102030405060708'))


if __name__ == '__main__':
    unittest.main()
