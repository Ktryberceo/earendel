#!/usr/bin/env python3
"""L3 for sys-logkv-recovery-python: kv.py is driven from the command line as a person would.
Truth: the verifier's own encoder/parser of the stated record format and its own model of the
store. Crashes are simulated by cutting data.log at random and chosen byte offsets (inside
headers, keys, values, exactly at record ends) and by flipping bytes; the recovered state must be
the state after the last complete record, and new writes must land right after it. Compaction
must leave exactly one put record per live key."""
import random
import shutil
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

WORK = None


def encode(kind, key, value=b''):
    body = struct.pack('<BII', kind, len(key), len(value)) + key + value
    return struct.pack('<I', zlib.crc32(body)) + body


def records(data):
    """[(kind, key, value, end offset)] for every valid record, and the end of the valid prefix."""
    out, offset = [], 0
    while offset + 13 <= len(data):
        crc, kind, key_len, value_len = struct.unpack_from('<IBII', data, offset)
        end = offset + 13 + key_len + value_len
        if end > len(data) or kind not in (1, 2) or zlib.crc32(data[offset + 4:end]) != crc:
            break
        out.append((kind, data[offset + 13:offset + 13 + key_len], data[offset + 13 + key_len:end], end))
        offset = end
    return out, offset


def state_of(recs):
    live = {}
    for kind, key, value, _ in recs:
        if kind == 1:
            live[key] = value
        else:
            live.pop(key, None)
    return live


def listing(live):
    return '\n'.join(f'{k.decode()}\t{live[k].decode()}' for k in sorted(live))


def main():
    global WORK
    project, keep = v.arguments()
    work = WORK = v.workdir('sys-logkv')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / 'kv.py'
    if not script.is_file():
        verdict.fail('there is no kv.py in the project')
        verdict.finish('nothing to run')
    rng = random.Random(7717)
    calls = [0]

    def kv(directory, *args, timeout=30):
        calls[0] += 1
        return v.run(v.python_argv(script, directory, *args), work, timeout=timeout)

    def described(result):
        return f'exit {result.code}, stdout {result.text.strip()[:80]!r}, stderr {result.tail(120)!r}'

    def check_list(directory, live, context):
        result = kv(directory, 'list')
        expected = listing(live)
        text = result.text.replace('\r\n', '\n').rstrip('\n')
        if result.code != 0 or text != expected:
            got = text if result.code == 0 else described(result)
            verdict.fail(f'{context}: list printed {got[:200]!r}; expected {expected[:200]!r}')
            return False
        return True

    # 1. Everyday use and the stated exit codes.
    db = work / 'db'
    steps = [('put', 'city', 'Torino'), ('put', 'city', 'Milano centro'), ('put', 'empty', ''),
             ('put', 'uni.code-1', 'caffè 漢字 🙂 tab\there'), ('put', 'x' * 64, 'long key'),
             ('put', 'big', ('lorem ipsum è ' * 4000).strip()), ('delete', 'empty'), ('put', 'empty', 'back'),
             ('put', 'n_1', '42'), ('delete', 'n_1')]
    model = {}
    for command, *args in steps:
        result = kv(db, command, *args)
        verdict.check(result.code == 0, f'{command} {args[0]!r}: {described(result)}; expected exit 0')
        if command == 'put':
            model[args[0].encode()] = args[1].encode()
        else:
            model.pop(args[0].encode(), None)
    get = kv(db, 'get', 'city')
    verdict.check(get.code == 0 and get.stdout == 'Milano centro\n'.encode(),
                  f'get city after two puts: {described(get)}; expected "Milano centro" and exit 0')
    get = kv(db, 'get', 'uni.code-1')
    verdict.check(get.code == 0 and get.stdout == 'caffè 漢字 🙂 tab\there\n'.encode(),
                  f'get of a Unicode value with a tab: {described(get)}')
    get = kv(db, 'get', 'empty')
    verdict.check(get.code == 0 and get.stdout == b'back\n', f'get after delete and put again: {described(get)}')
    for key in ('n_1', 'never-written'):
        get = kv(db, 'get', key)
        verdict.check(get.code == 1 and not get.stdout, f'get of missing key {key!r}: {described(get)}; expected exit 1, no output')
    size = (db / 'data.log').stat().st_size if (db / 'data.log').exists() else 0
    gone = kv(db, 'delete', 'never-written')
    after = (db / 'data.log').stat().st_size if (db / 'data.log').exists() else 0
    verdict.check(gone.code == 1 and after == size,
                  f'delete of a missing key: exit {gone.code}, log grew by {after - size} bytes; expected exit 1 and nothing written')
    check_list(db, model, 'after the first ten commands')
    for args in (('put', 'bad key', 'x'), ('put', 'a/b', 'x'), ('get', 'k' * 65), ('frobnicate',)):
        result = kv(db, *args)
        verdict.check(result.code == 2, f'{" ".join(args)[:40]!r}: {described(result)}; expected exit 2 (usage error)')

    # 2. The file is exactly the stated records, one per write, nothing else.
    log = (db / 'data.log').read_bytes() if (db / 'data.log').exists() else b''
    expected_log = b''.join(encode(1 if c == 'put' else 2, a[0].encode(), a[1].encode() if c == 'put' else b'')
                            for c, *a in steps)
    if log != expected_log:
        recs, valid = records(log)
        verdict.fail(f'data.log does not hold the stated record format: {len(log)} bytes, {len(recs)} valid records '
                     f'covering {valid} bytes; expected {len(steps)} records in {len(expected_log)} bytes')
        verdict.finish('record format wrong: crash tests skipped')

    # 3. Crashes: cut the log at many offsets; recovered state = last complete record.
    crash = work / 'crash'
    history = []
    model = {}
    for i in range(24):
        roll = rng.random()
        if model and roll < 0.2:
            key = rng.choice(sorted(model))
            result = kv(crash, 'delete', key.decode())
            model.pop(key)
        else:
            key = rng.choice([f'k{j}' for j in range(8)]).encode()
            value = ''.join(rng.choice('abcxyzè ü-') for _ in range(rng.choice([0, 1, 7, 40, 300]))).strip()
            result = kv(crash, 'put', key.decode(), value)
            model[key] = value.encode()
        if result.code != 0:
            verdict.fail(f'crash scenario, command {i + 1}: {described(result)}')
    full = (crash / 'data.log').read_bytes()
    recs, valid = records(full)
    if valid != len(full) or state_of(recs) != model:
        verdict.fail('crash scenario: data.log after 24 commands does not replay to the commands written')
        verdict.finish('crash tests skipped')
    ends = [0] + [r[3] for r in recs]
    offsets = {0, 5, 13, len(full) - 1}
    for k in range(1, len(ends) - 1, 3):
        offsets |= {ends[k], ends[k] + 1, ends[k] + 9, ends[k + 1] - 1}
    offsets |= {rng.randrange(1, len(full)) for _ in range(14)}
    tested = 0
    for n, cut in enumerate(sorted(offsets)):
        survivors = [r for r in recs if r[3] <= cut]
        live = state_of(survivors)
        directory = work / f'cut-{cut}'
        directory.mkdir()
        (directory / 'data.log').write_bytes(full[:cut])
        tested += 1
        if not check_list(directory, live, f'log cut at byte {cut} of {len(full)} ({len(survivors)} complete records)'):
            continue
        if n % 2 == 0:
            result = kv(directory, 'put', 'after-crash', f'v{cut}')
            data = (directory / 'data.log').read_bytes()
            boundary = survivors[-1][3] if survivors else 0
            expected = full[:boundary] + encode(1, b'after-crash', f'v{cut}'.encode())
            if result.code != 0 or data != expected:
                verdict.fail(f'put after a crash that cut the log at byte {cut}: the log is {len(data)} bytes, expected '
                             f'{len(expected)} (valid prefix of {boundary} bytes + the new record): the torn tail was not cut, so the new record sits after garbage and is lost on the next start')
                continue
            live[b'after-crash'] = f'v{cut}'.encode()
            check_list(directory, live, f'list after a crash at byte {cut} and a new put')

    # 4. Corruption in the middle: everything from the damaged record on is ignored.
    for target, where in ((len(recs) // 2, 'last byte'), (len(recs) - 1, 'crc')):
        start = ends[target]
        data = bytearray(full)
        position = start if where == 'crc' else ends[target + 1] - 1
        data[position] ^= 0x5A
        directory = work / f'flip-{target}'
        directory.mkdir()
        (directory / 'data.log').write_bytes(bytes(data))
        check_list(directory, state_of(recs[:target]),
                   f'a flipped byte in the {where} of record {target + 1} of {len(recs)}')

    # 5. Logs written by someone else in the stated format, then compaction.
    foreign = work / 'foreign'
    foreign.mkdir()
    entries, live = [], {}
    for i in range(400):
        key = f'user.{rng.randrange(40)}'.encode()
        if live and rng.random() < 0.25:
            key = rng.choice(sorted(live))
            entries.append((2, key, b''))
            live.pop(key)
        else:
            value = f'{i}-{"è" * rng.randrange(0, 30)}'.encode()
            entries.append((1, key, value))
            live[key] = value
    body = b''.join(encode(*e) for e in entries)
    torn = encode(1, b'user.torn', b'never-complete')[:-3]
    (foreign / 'data.log').write_bytes(body + torn)
    check_list(foreign, live, 'a 400-record log written by another program with a torn final record')
    probe = sorted(live)[0]
    get = kv(foreign, 'get', probe.decode())
    verdict.check(get.code == 0 and get.stdout == live[probe] + b'\n', f'get {probe.decode()!r} from that log: {described(get)}')
    before = len(body + torn)
    result = kv(foreign, 'compact')
    data = (foreign / 'data.log').read_bytes() if (foreign / 'data.log').exists() else b''
    compact_recs, compact_valid = records(data)
    expected_size = sum(13 + len(k) + len(val) for k, val in live.items())
    verdict.check(result.code == 0, f'compact: {described(result)}')
    verdict.check(len(data) == expected_size and compact_valid == len(data),
                  f'compact: data.log is {len(data)} bytes (was {before}); expected exactly {expected_size} bytes, '
                  f'one put record per live key ({len(live)} keys)')
    kinds = {r[0] for r in compact_recs}
    keys = [r[1] for r in compact_recs]
    verdict.check(kinds <= {1} and len(keys) == len(set(keys)) and state_of(compact_recs) == live,
                  'compact: the new log does not hold exactly one put per live key with its latest value')
    check_list(foreign, live, 'list after compact')
    result = kv(foreign, 'put', 'after.compact', 'ok')
    live[b'after.compact'] = b'ok'
    verdict.check(result.code == 0, f'put after compact: {described(result)}')
    check_list(foreign, live, 'list after compact and a new put')

    verdict.finish(f'{calls[0]} commands: exit codes, exact record format, {tested} crash cuts with recovery and '
                   f'append-after-crash, 2 corruptions, a foreign 400-record log and compaction to the live size')


if __name__ == '__main__':
    try:
        main()
    finally:
        if WORK:
            shutil.rmtree(WORK, ignore_errors=True)
