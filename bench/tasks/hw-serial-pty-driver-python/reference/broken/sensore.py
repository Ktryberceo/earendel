# Deliberately broken: retry count off by one - at most 2 retransmissions (3 sends) instead of 3.
"""Driver da riga di comando per il sensore seriale (protocollo <corpo>*<cs>)."""
import os
import select
import sys
import termios
import time

TIMEOUT_S = 0.5
MAX_RETRANSMISSIONS = 2


def checksum(body):
    value = 0
    for byte in body.encode('ascii'):
        value ^= byte
    return f'{value:02X}'


def open_port(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
    attrs = termios.tcgetattr(fd)
    iflag, oflag, cflag, lflag, _, _, cc = attrs
    iflag &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP | termios.INLCR
               | termios.IGNCR | termios.ICRNL | termios.IXON | termios.IXOFF | termios.IXANY)
    oflag &= ~termios.OPOST
    lflag &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
    cflag &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | getattr(termios, 'CRTSCTS', 0))
    cflag |= termios.CS8 | termios.CREAD | termios.CLOCAL
    cc[termios.VMIN] = 0
    cc[termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, [iflag, oflag, cflag, lflag, termios.B115200, termios.B115200, cc])
    termios.tcflush(fd, termios.TCIFLUSH)
    return fd


class Port:
    def __init__(self, fd):
        self.fd, self.buffer = fd, b''

    def send(self, body):
        data = f'{body}*{checksum(body)}\n'.encode('ascii')
        while data:
            data = data[os.write(self.fd, data):]

    def line(self, deadline):
        """Next line (without terminator) or None at the deadline."""
        while b'\n' not in self.buffer:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            ready, _, _ = select.select([self.fd], [], [], left)
            if ready:
                chunk = os.read(self.fd, 256)
                if chunk:
                    self.buffer += chunk
        line, self.buffer = self.buffer.split(b'\n', 1)
        return line.rstrip(b'\r').decode('ascii', 'replace')


def parse(line):
    """Body of a well-formed message, or None."""
    if '*' not in line:
        return None
    body, _, cs = line.rpartition('*')
    return body if cs == checksum(body) else None


def transact(port, command, accept):
    """Sends `command` until `accept(body)` returns a value; None after all attempts failed."""
    for _ in range(1 + MAX_RETRANSMISSIONS):
        port.send(command)
        line = port.line(time.monotonic() + TIMEOUT_S)
        if line is None:
            continue
        body = parse(line)
        if body is None or body == 'NAK':
            continue
        value = accept(body)
        if value is not None:
            return value
    return None


def accept_value(body):
    if not body.startswith('VAL '):
        return None
    text = body[4:].strip()
    try:
        float(text)
    except ValueError:
        return None
    return text


def fail(message, code):
    print(f'errore: {message}', file=sys.stderr)
    sys.exit(code)


def main(argv):
    if len(argv) != 3 or argv[1] not in ('read', 'rate'):
        fail('uso: sensore.py <porta> read <N> | rate <hz>', 2)
    try:
        number = int(argv[2])
    except ValueError:
        fail(f'numero non valido: {argv[2]}', 2)
    if argv[1] == 'read' and number < 1:
        fail('N deve essere almeno 1', 2)
    if argv[1] == 'rate' and not 1 <= number <= 100:
        fail('la frequenza va da 1 a 100 Hz', 2)
    port = Port(open_port(argv[0]))
    if argv[1] == 'read':
        for index in range(number):
            value = transact(port, 'READ', accept_value)
            if value is None:
                fail(f'nessuna risposta valida al campione {index + 1} dopo 4 invii', 1)
            print(value, flush=True)
    else:
        if transact(port, f'RATE {number}', lambda body: True if body == 'ACK' else None) is None:
            fail('il sensore non ha confermato la frequenza dopo 4 invii', 1)
        print('ok', flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
