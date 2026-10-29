"""Differential: Python LocalSocket vs Rust LocalSocket (earendel-verify) on scripted fake servers.

    EARENDEL_CORE_BRIDGE=<target>/release/earendel-verify-bridge <python 3.12> -B tests/rust_port/verify/frames_diff.py

Each scenario is a fake Engine.IO/Socket.IO websocket server on 127.0.0.1 (an ephemeral port; no
other host or port is touched) that answers the upgrade, then plays frames: fragmentation, TCP
segments split byte by byte, ping/pong, close codes, binary frames, oversize and malformed frames,
bad handshakes and bad sid packets. Both clients run the same session (open, N receives, optional
drain); compared: the sid, the packets, the error that ended the session, the upgrade request
(key masked) and every frame the client sent (FIN/RSV/opcode/mask bit/length form/unmasked payload).
"""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))
os.environ.setdefault('EARENDEL_AGENT_OFF', '1')
import bridge  # noqa: E402
import portable_verification as v  # noqa: E402

GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def frame(payload, opcode=1, fin=True, rsv=0, mask=False, length_form=None):
    if isinstance(payload, str):
        payload = payload.encode()
    size = len(payload)
    head = bytes([(0x80 if fin else 0) | rsv << 4 | opcode])
    form = length_form or ('7' if size < 126 else '16' if size < 65536 else '64')
    bit = 0x80 if mask else 0
    if form == '7':
        head += bytes([bit | size])
    elif form == '16':
        head += bytes([bit | 126]) + struct.pack('>H', size)
    else:
        head += bytes([bit | 127]) + struct.pack('>Q', size)
    if mask:
        head += b'\0\0\0\0'
    return head + payload


def header_only(size, opcode=1, fin=True):
    return bytes([(0x80 if fin else 0) | opcode, 127]) + struct.pack('>Q', size)


OK_HEAD = 'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n'
OPEN = frame('0{"sid":"engine","upgrades":[],"pingInterval":25000,"pingTimeout":20000}')


def connected(sid='"abc"'):
    return [('send', OPEN), ('expect', 1), ('send', frame('40{"sid":%s}' % sid))]


SCENARIOS = {
    'plain': (connected() + [('send', frame('42["hello"]')), ('close',)], 3, False),
    'sid-int-and-engine-ping': ([('send', OPEN), ('expect', 1), ('send', frame('2')), ('expect', 2),
                                 ('send', frame('40{"sid":1}')), ('close',)], 0, False),
    'fragmented-with-ping': (connected() + [('send', frame('4', fin=False)), ('send', frame(b'\x01\x02', opcode=9)),
                                            ('send', frame('2["a', opcode=0, fin=False)), ('send', frame('"]', opcode=0)),
                                            ('expect', 2), ('close',)], 2, False),
    'byte-by-byte': (connected() + [('trickle', frame('42["slow é"]') + frame('3'))] + [('close',)], 3, False),
    'head-and-frames-one-segment': ([('head+', OPEN), ('expect', 1), ('send', frame('40{"sid":"x"}') + frame('42[1]')),
                                     ('close',)], 2, False),
    'binary-frame': (connected() + [('send', frame('42["bin"]', opcode=2)), ('close',)], 2, False),
    'binary-not-utf8': (connected() + [('send', frame(b'\xff\xfe', opcode=2)), ('close',)], 2, False),
    'text-not-utf8': (connected() + [('send', frame(b'4\xc3')), ('close',)], 2, False),
    'pong-skipped': (connected() + [('send', frame(b'', opcode=10)), ('send', frame('42[2]')), ('close',)], 2, False),
    'ping-125': (connected() + [('send', frame(b'p' * 125, opcode=9)), ('expect', 2), ('send', frame('42[]')), ('close',)], 2, False),
    'length-16': (connected() + [('send', frame('4' + 'x' * 300)), ('close',)], 2, False),
    'length-64': (connected() + [('send', frame('4' + 'y' * 70000)), ('close',)], 2, False),
    'length-64-small': (connected() + [('send', frame('42[3]', length_form='64')), ('close',)], 2, False),
    'rsv-bits': (connected() + [('send', frame('42[4]', rsv=7)), ('close',)], 2, False),
    'close-1000': (connected() + [('send', frame(struct.pack('>H', 1000) + b'bye', opcode=8)), ('close',)], 3, False),
    'close-1006-empty': (connected() + [('send', frame(b'', opcode=8)), ('close',)], 3, False),
    'close-during-open': ([('send', OPEN), ('expect', 1), ('send', frame(struct.pack('>H', 1011), opcode=8)), ('close',)], 0, False),
    'masked-server-frame': (connected() + [('send', frame('42[5]', mask=True)), ('close',)], 2, False),
    'opcode-3': (connected() + [('send', frame('x', opcode=3)), ('close',)], 2, False),
    'opcode-11': (connected() + [('send', frame('x', opcode=11)), ('close',)], 2, False),
    'oversize-single': (connected() + [('send', header_only(16 * 1024 * 1024 + 1)), ('close',)], 2, False),
    'exactly-16mib': (connected() + [('send', frame(b'4' * (16 * 1024 * 1024))), ('close',)], 2, False),
    'oversize-fragments': (connected() + [('send', frame(b'4' * (10 * 1024 * 1024), fin=False)),
                                          ('send', header_only(7 * 1024 * 1024, opcode=0)), ('close',)], 2, False),
    'eof-mid-frame': (connected() + [('send', frame('42["cut"]')[:5]), ('close',)], 2, False),
    'eof-mid-length': (connected() + [('send', b'\x81\x7e\x01'), ('close',)], 2, False),
    'drain-pings': (connected() + [('send', frame('2')), ('expect', 2), ('send', frame('42[6]')), ('send', frame('2')),
                                   ('expect', 3), ('send', frame(b'\x00', opcode=9)), ('expect', 4), ('close',)], 0, True),
    'drain-close': (connected() + [('send', frame('2')), ('expect', 2), ('send', frame(b'', opcode=8)), ('close',)], 0, True),
    'auth-refused': ([('send', OPEN), ('expect', 1), ('send', frame('44{"message":"no"}')), ('close',)], 0, False),
    'engine-wrong': ([('send', frame('40{"sid":"early"}')), ('close',)], 0, False),
    'other-packets-before-sid': ([('send', OPEN), ('expect', 1), ('send', frame('42["noise"]')), ('send', frame('6')),
                                  ('send', frame('40{"sid":"late"}')), ('close',)], 0, False),
    'sid-bad-json': ([('send', OPEN), ('expect', 1), ('send', frame('40{bad')), ('close',)], 0, False),
    'sid-list': ([('send', OPEN), ('expect', 1), ('send', frame('40[]')), ('close',)], 0, False),
    'sid-missing': ([('send', OPEN), ('expect', 1), ('send', frame('40{}')), ('close',)], 0, False),
    'sid-string': ([('send', OPEN), ('expect', 1), ('send', frame('40"s"')), ('close',)], 0, False),
    'sid-null': ([('send', OPEN), ('expect', 1), ('send', frame('40null')), ('close',)], 0, False),
    'sid-object': ([('send', OPEN), ('expect', 1), ('send', frame('40{"sid":{"a":[1,2.5]}}')), ('close',)], 0, False),
    'head-403': ([('head', 'HTTP/1.1 403 Forbidden\r\nSec-WebSocket-Accept: {accept}\r\n\r\n'), ('close',)], 0, False),
    'head-no-accept': ([('head', 'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n'), ('close',)], 0, False),
    'head-wrong-accept': ([('head', 'HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: AAAA\r\n\r\n'), ('close',)], 0, False),
    'head-accept-elsewhere': ([('head', 'HTTP/1.1 101 OK\r\nX-Note: {accept}\r\n\r\n')] + connected()[0:] + [('close',)], 0, False),
    'head-101-not-first-line': ([('head', 'HTTP/1.1 200 OK\r\nX: 101 \r\nSec-WebSocket-Accept: {accept}\r\n\r\n'), ('close',)], 0, False),
    'head-eof': ([('raw', b'HTTP/1.1 101 Switching'), ('close',)], 0, False),
    'head-at-limit': ([('head', 'HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: {accept}\r\nX: {pad}\r\n\r\n', 65536)]
                      + connected() + [('close',)], 0, False),
    'head-over-limit': ([('head', 'HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: {accept}\r\nX: {pad}\r\n\r\n', 65537)]
                        + [('close',)], 0, False),
    'head-huge-no-separator': ([('raw', b'HTTP/1.1 101 ' + b'x' * 70000), ('close',)], 0, False),
}


class Server:
    """One connection: answer the upgrade, play the script, record the client's frames."""

    def __init__(self, script):
        self.script = script
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        self.request = b''
        self.frames = []
        self.cond = threading.Condition()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def read_frames(self, conn, pending):
        buf = bytearray(pending)

        def need(n):
            while len(buf) < n:
                chunk = conn.recv(65536)
                if not chunk:
                    raise EOFError
                buf.extend(chunk)
        try:
            while True:
                need(2)
                a, b = buf[0], buf[1]
                size, at = b & 127, 2
                form = '7'
                if size == 126:
                    need(4)
                    size, at, form = struct.unpack('>H', bytes(buf[2:4]))[0], 4, '16'
                elif size == 127:
                    need(10)
                    size, at, form = struct.unpack('>Q', bytes(buf[2:10]))[0], 10, '64'
                masked = bool(b & 128)
                mask = b'\0\0\0\0'
                if masked:
                    need(at + 4)
                    mask, at = bytes(buf[at:at + 4]), at + 4
                need(at + size)
                payload = bytes(x ^ mask[i % 4] for i, x in enumerate(buf[at:at + size]))
                del buf[:at + size]
                with self.cond:
                    self.frames.append({'fin': bool(a & 128), 'rsv': (a >> 4) & 7, 'opcode': a & 15, 'masked': masked,
                                        'form': form, 'payload': payload.decode('latin-1')})
                    self.cond.notify_all()
        except (EOFError, OSError):
            return

    def serve(self):
        conn, _ = self.listener.accept()
        self.listener.close()
        try:
            data = b''
            while b'\r\n\r\n' not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            head, _, rest = data.partition(b'\r\n\r\n')
            self.request = head + b'\r\n\r\n'
            key = [line.split(b': ', 1)[1] for line in head.split(b'\r\n') if line.lower().startswith(b'sec-websocket-key:')][0]
            accept = base64.b64encode(hashlib.sha1(key + GUID.encode()).digest()).decode()
            reader = threading.Thread(target=self.read_frames, args=(conn, rest), daemon=True)
            reader.start()
            first = self.script[0][0] if self.script else None
            if first not in ('head', 'raw', 'head+'):
                conn.sendall(OK_HEAD.format(accept=accept).encode())
            for step in self.script:
                kind = step[0]
                if kind == 'head':
                    text = step[1]
                    if '{pad}' in text and len(step) > 2:
                        # pad so that the separator starts at offset step[2]
                        base = len(text.replace('{pad}', '').format(accept=accept).encode()) - 4
                        text = text.replace('{pad}', 'p' * (step[2] - base))
                    conn.sendall(text.format(accept=accept).encode())
                elif kind == 'head+':
                    conn.sendall(OK_HEAD.format(accept=accept).encode() + step[1])
                elif kind == 'raw':
                    conn.sendall(step[1])
                elif kind == 'send':
                    conn.sendall(step[1])
                elif kind == 'trickle':
                    for byte in step[1]:
                        conn.sendall(bytes([byte]))
                        time.sleep(0.001)
                elif kind == 'expect':
                    with self.cond:
                        self.cond.wait_for(lambda: len(self.frames) >= step[1], timeout=5)
                elif kind == 'close':
                    time.sleep(0.05)
                    try:
                        conn.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            reader.join(timeout=5)
        finally:
            conn.close()

    def result(self):
        self.thread.join(timeout=10)
        key = [line for line in self.request.split(b'\r\n') if line.lower().startswith(b'sec-websocket-key:')]
        request = self.request.replace(key[0], b'Sec-WebSocket-Key: <key>') if key else self.request
        request = request.replace(str(self.port).encode(), b'<port>')
        return {'request': request.decode('latin-1'), 'frames': self.frames}


def error_name(error):
    if isinstance(error, RuntimeError):
        return 'RuntimeError:' + str(error)
    if isinstance(error, asyncio.IncompleteReadError):
        return 'IncompleteReadError'
    if isinstance(error, asyncio.LimitOverrunError):
        return 'LimitOverrunError'
    if isinstance(error, UnicodeDecodeError):
        return 'UnicodeDecodeError'
    if isinstance(error, json.JSONDecodeError):
        return 'JSONDecodeError'
    if isinstance(error, (KeyError, TypeError)):
        return type(error).__name__
    if isinstance(error, TimeoutError):
        return 'TimeoutError'
    if isinstance(error, OSError):
        return 'OSError'
    return type(error).__name__


async def python_session(port, receives, drain):
    sock = v.LocalSocket()
    out = {}
    try:
        out['sid'] = await asyncio.wait_for(sock.open(('127.0.0.1', port), 'tok'), 10)
        packets = []
        try:
            for _ in range(receives):
                packets.append(await sock.receive())
            if drain:
                await sock.drain()
        except Exception as error:  # noqa: BLE001
            out['error'] = error_name(error)
        out['packets'] = packets
    except Exception as error:  # noqa: BLE001
        out['error'] = error_name(error)
    finally:
        await sock.close()
    return out


def rust_session(port, receives, drain):
    return bridge.shared().call('portable_verification.socket_probe',
                                {'host': '127.0.0.1', 'port': port, 'token': 'tok', 'receives': receives, 'drain': drain})


def main():
    differences = 0
    for name, (script, receives, drain) in SCENARIOS.items():
        results = {}
        for side in ('python', 'rust'):
            server = Server(script)
            if side == 'python':
                session = asyncio.run(python_session(server.port, receives, drain))
            else:
                session = rust_session(server.port, receives, drain)
            results[side] = {'session': session, **server.result()}
        same = results['python'] == results['rust']
        if not same:
            differences += 1
            print('DIFF', name)
            for side in ('python', 'rust'):
                shown = json.dumps(results[side], ensure_ascii=False)
                print(' ', side, shown[:600])
        else:
            print('same', name, json.dumps(results['python']['session'], ensure_ascii=False)[:120])
    print(f'{len(SCENARIOS)} scenarios, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
