"""kv.py: an append-only, log-structured key-value store that survives torn writes."""
import os
import re
import struct
import sys
import zlib

LOG = 'data.log'
HEADER = struct.Struct('<IBII')  # crc, type, key length, value length
PUT, DELETE = 1, 2
KEY = re.compile(r'[A-Za-z0-9_.-]{1,64}')


def encode(kind, key, value=b''):
    body = struct.pack('<BII', kind, len(key), len(value)) + key + value
    return struct.pack('<I', zlib.crc32(body)) + body


def load(path):
    """Replays the log. Returns (live dict, end offset of the last valid record)."""
    try:
        with open(path, 'rb') as handle:
            data = handle.read()
    except FileNotFoundError:
        return {}, 0
    live, offset = {}, 0
    while offset + HEADER.size <= len(data):
        crc, kind, key_len, value_len = HEADER.unpack_from(data, offset)
        end = offset + HEADER.size + key_len + value_len
        if end > len(data) or kind not in (PUT, DELETE):
            break
        if zlib.crc32(data[offset + 4:end]) != crc:
            break
        key = data[offset + HEADER.size:offset + HEADER.size + key_len]
        if kind == PUT:
            live[key] = data[offset + HEADER.size + key_len:end]
        else:
            live.pop(key, None)
        offset = end
    return live, offset


class Store:
    def __init__(self, directory):
        os.makedirs(directory, exist_ok=True)
        self.directory = directory
        self.path = os.path.join(directory, LOG)
        self.live, self.valid_end = load(self.path)

    def append(self, record):
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            # Cut a torn or corrupt tail first, so the new record follows the last valid one.
            if os.fstat(fd).st_size != self.valid_end:
                os.ftruncate(fd, self.valid_end)
            os.lseek(fd, self.valid_end, os.SEEK_SET)
            os.write(fd, record)
            os.fsync(fd)
        finally:
            os.close(fd)
        self.valid_end += len(record)

    def put(self, key, value):
        self.append(encode(PUT, key, value))
        self.live[key] = value

    def delete(self, key):
        if key not in self.live:
            return False
        self.append(encode(DELETE, key))
        del self.live[key]
        return True

    def compact(self):
        temporary = self.path + '.compact'
        with open(temporary, 'wb') as handle:
            for key in sorted(self.live):
                handle.write(encode(PUT, key, self.live[key]))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.path)
        dir_fd = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


def usage(message):
    print(f'error: {message}', file=sys.stderr)
    print('usage: kv.py <data-dir> put <key> <value> | get <key> | delete <key> | list | compact', file=sys.stderr)
    sys.exit(2)


def main(argv):
    if len(argv) < 2:
        usage('missing arguments')
    directory, command, rest = argv[0], argv[1], argv[2:]
    arity = {'put': 2, 'get': 1, 'delete': 1, 'list': 0, 'compact': 0}
    if command not in arity:
        usage(f'unknown command {command!r}')
    if len(rest) != arity[command]:
        usage(f'{command} takes {arity[command]} argument(s)')
    if rest and not KEY.fullmatch(rest[0]):
        usage(f'invalid key {rest[0]!r}')
    if command == 'put' and ('\n' in rest[1] or '\r' in rest[1]):
        usage('values cannot contain newlines')
    store = Store(directory)
    key = rest[0].encode() if rest else None
    if command == 'put':
        store.put(key, rest[1].encode('utf-8'))
    elif command == 'get':
        if key not in store.live:
            return 1
        sys.stdout.write(store.live[key].decode('utf-8') + '\n')
    elif command == 'delete':
        return 0 if store.delete(key) else 1
    elif command == 'list':
        for k in sorted(store.live):
            sys.stdout.write(f'{k.decode()}\t{store.live[k].decode("utf-8")}\n')
    else:
        store.compact()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
