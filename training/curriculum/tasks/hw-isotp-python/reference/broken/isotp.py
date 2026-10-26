# DIFETTO: dopo 15 il numero di sequenza atteso riparte da 1 invece che da 0
"""Ricompone i messaggi ISO-TP (ISO 15765-2, CAN classico) da un log in formato candump.

Uso: python isotp.py <file>

Lo stato della ricomposizione è tenuto per ID CAN: sul bus più centraline trasmettono insieme
e i frame di messaggi diversi arrivano mescolati, quindi ogni ID è un flusso indipendente.
"""
import re
import sys

LINE = re.compile(r'^\s*\([^)]*\)\s+([0-9A-Fa-f]{1,8})#([0-9A-Fa-f]*)\s*$')


class Pending:
    def __init__(self, length, data):
        self.length = length
        self.data = bytearray(data)
        self.next_sn = 1


class Reassembler:
    def __init__(self):
        self.pending = {}

    def _start(self, can_id, out):
        if self.pending.pop(can_id, None) is not None:
            out.append(f'{can_id} messaggio interrotto')

    def feed(self, can_id, data):
        """Elabora un frame e restituisce le righe di output che produce."""
        out = []
        if not data:
            return out
        kind = data[0] >> 4
        if kind == 0:
            length = data[0] & 0x0F
            if not 1 <= length <= min(7, len(data) - 1):
                return out
            self._start(can_id, out)
            out.append(f'{can_id} {length} {bytes(data[1:1 + length]).hex().upper()}')
        elif kind == 1:
            if len(data) < 2:
                return out
            length = ((data[0] & 0x0F) << 8) | data[1]
            if length < 8:
                return out
            self._start(can_id, out)
            self.pending[can_id] = Pending(length, data[2:8])
        elif kind == 2:
            message = self.pending.get(can_id)
            if message is None:
                return out
            sn = data[0] & 0x0F
            if sn != message.next_sn:
                del self.pending[can_id]
                out.append(f'{can_id} errore sequenza: atteso {message.next_sn}, ricevuto {sn}')
                return out
            missing = message.length - len(message.data)
            message.data += data[1:1 + min(7, missing)]
            message.next_sn = message.next_sn % 15 + 1
            if len(message.data) >= message.length:
                del self.pending[can_id]
                out.append(f'{can_id} {message.length} {bytes(message.data).hex().upper()}')
        return out


def parse_line(line):
    """(id, dati) oppure None se la riga non è valida."""
    match = LINE.match(line)
    if not match:
        return None
    can_id, hex_data = match.groups()
    if len(hex_data) % 2 or len(hex_data) > 16:
        return None
    return can_id, bytes.fromhex(hex_data)


def main(argv):
    if len(argv) != 2:
        print('uso: python isotp.py <file>', file=sys.stderr)
        return 2
    try:
        with open(argv[1], encoding='utf-8', errors='replace') as handle:
            lines = handle.read().splitlines()
    except OSError as error:
        print(f'isotp: impossibile leggere {argv[1]}: {error.strerror}', file=sys.stderr)
        return 2
    reassembler = Reassembler()
    status = 0
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        frame = parse_line(line)
        if frame is None:
            print(f'isotp: riga {number} non valida', file=sys.stderr)
            status = 1
            continue
        for event in reassembler.feed(*frame):
            print(event)
    return status


if __name__ == '__main__':
    sys.exit(main(sys.argv))
