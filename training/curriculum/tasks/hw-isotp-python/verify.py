"""hw-isotp-python: run isotp.py jailed on CAN logs the verifier builds itself.

Truth: the verifier segments random payloads into ISO-TP frames, interleaves the IDs and injects
flow control frames, stray consecutive frames, sequence errors and interruptions; while generating
it records the output event each frame must produce. Nothing is decoded by the verifier.
"""
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

EXAMPLE = ('(0.000000) 7E0#0322F19000000000\n(0.001000) 7E8#100A62F190414243\n'
           '(0.002000) 7E0#3000000000000000\n(0.003000) 7E8#2144454647CCCCCC\n')
EXAMPLE_OUT = '7E0 3 22F190\n7E8 10 62F19041424344454647'


def segment(payload):
    if len(payload) <= 7:
        return [bytes([len(payload)]) + payload]
    n = len(payload)
    frames = [bytes([0x10 | (n >> 8), n & 0xFF]) + payload[:6]]
    sn, pos = 1, 6
    while pos < n:
        frames.append(bytes([0x20 | sn]) + payload[pos:pos + 7])
        sn, pos = (sn + 1) % 16, pos + 7
    return frames


def pad(frame, style):
    return frame if style is None else frame + bytes([style]) * (8 - len(frame))


def stream(can_id, rng, messages, style, faults=True):
    """Frames of one ID as [(data, [events])], following a plan of (payload, kind) messages."""
    out, in_progress = [], False

    def noise(idle):
        if not faults:
            return
        roll = rng.random()
        if roll < 0.15:
            out.append((pad(bytes([0x30, rng.randrange(3), rng.randrange(128)]), style), []))
        elif roll < 0.2:
            out.append((pad(bytes([rng.choice([0x40, 0x5F, 0x7F, 0xF0])]) + bytes(rng.randrange(8) for _ in range(3)), style), []))
        elif roll < 0.27 and idle:
            out.append((pad(bytes([0x20 | rng.randrange(16)]) + bytes(rng.randrange(256) for _ in range(7)), style), []))

    for payload, kind in messages:
        frames = segment(payload)
        prefix = [f'{can_id} messaggio interrotto'] if in_progress else []
        in_progress = False
        if kind == 'ok' or len(frames) == 1:
            for index, data in enumerate(frames):
                events = prefix if index == 0 else []
                if index == len(frames) - 1:
                    events = events + [f'{can_id} {len(payload)} {payload.hex().upper()}']
                out.append((pad(data, style), events))
                if index < len(frames) - 1:
                    noise(False)
        elif kind == 'seq':
            bad = rng.randrange(1, len(frames))
            expected = bad % 16
            wrong = rng.choice([x for x in range(16) if x != expected])
            for index, data in enumerate(frames):
                events = prefix if index == 0 else []
                if index == bad:
                    data = bytes([0x20 | wrong]) + data[1:]
                    events = [f'{can_id} errore sequenza: atteso {expected}, ricevuto {wrong}']
                out.append((pad(data, style), events))
                noise(False)
        else:  # interrupted: only the first part is sent
            keep = rng.randrange(1, len(frames))
            for index, data in enumerate(frames[:keep]):
                out.append((pad(data, style), prefix if index == 0 else []))
                noise(False)
            in_progress = True
            continue
        noise(True)
    return out


def interleave(streams, rng):
    queues = {k: list(s) for k, s in streams.items() if s}
    pointers = {k: 0 for k in queues}
    merged = []
    while queues:
        key = rng.choice(sorted(queues))
        merged.append((key,) + queues[key][pointers[key]])
        pointers[key] += 1
        if pointers[key] == len(queues[key]):
            del queues[key]
    return merged


def render(merged, rng, lower=False):
    lines, events, t = [], [], 0.0
    for can_id, data, evs in merged:
        t += rng.uniform(0.0001, 0.01)
        text = data.hex().upper()
        lines.append(f'({t:.6f}) {can_id}#{text.lower() if lower else text}')
        events += evs
    return '\n'.join(lines) + '\n', '\n'.join(events)


def random_payload(rng, size=None):
    if size is None:
        roll = rng.random()
        size = rng.randint(1, 7) if roll < 0.3 else rng.randint(8, 130) if roll < 0.85 else rng.randint(131, 4095)
    return bytes(rng.randrange(256) for _ in range(size))


def random_case(seed, ids=None, messages=None, big=False):
    rng = random.Random(seed)
    pool = ['7E0', '7E8', '7DF', '7E1', '7E9', '18DAF110', '18DA10F1', '123', '641', '5A5']
    chosen = ids or rng.sample(pool, rng.randint(2, 5))
    streams = {}
    for can_id in chosen:
        plan = []
        for _ in range(messages or rng.randint(3, 15)):
            payload = random_payload(rng, rng.choice([4095, 4000, 2500]) if big and rng.random() < 0.4 else None)
            roll = rng.random()
            plan.append((payload, 'seq' if roll < 0.15 else 'cut' if roll < 0.25 else 'ok'))
        style = rng.choice([None, 0xCC, 0xAA, 0x55, 0x00])
        streams[can_id] = stream(can_id, rng, plan, style)
    return render(interleave(streams, rng), rng, lower=rng.random() < 0.2)


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-isotp-python')
    src = v.copy_project(project, work / 'src', ('.py',))
    verdict = v.Verdict(keep)
    script = src / 'isotp.py'
    if not script.is_file():
        verdict.fail('there is no isotp.py in the delivered project')
        verdict.finish('nothing to run')
    cases_dir = work / 'cases'
    cases_dir.mkdir()
    counter = [0]

    def run_file(name, text):
        path = cases_dir / name
        path.write_text(text, encoding='utf-8')
        counter[0] += 1
        return v.run(v.python_argv(script, path.name), work, cwd=cases_dir, timeout=30)

    def expect(name, text, expected, code=0):
        result = run_file(name, text)
        if result.timed_out:
            verdict.fail(f'{name}: isotp.py did not finish within 30 s')
            return False
        got = v.normalize(result.text)
        ok = verdict.check(got == v.normalize(expected),
                           f'{name}: output differs from the reassembled messages, '
                           f'{v.first_difference(got, v.normalize(expected))}')
        ok = verdict.check(result.code == code, f'{name}: exit code {result.code}, expected {code} '
                                                f'({result.tail(160)})') and ok
        if not ok:
            verdict.save(name, text)
        return ok

    # The request's own example.
    expect('example.log', EXAMPLE, EXAMPLE_OUT)

    # Boundaries: single frame limits, first CF only, the sequence wrap (111/112/113 bytes), 4095.
    rng = random.Random(7)
    sizes = [1, 7, 8, 12, 13, 14, 20, 104, 111, 112, 113, 118, 119, 223, 224, 225, 4095]
    plan = [(random_payload(rng, n), 'ok') for n in sizes]
    expected_events = [f'7E8 {len(p)} {p.hex().upper()}' for p, _ in plan]
    lines = render([('7E8',) + f for f in stream('7E8', rng, plan, 0xCC, faults=False)], rng)[0]
    expect('boundaries.log', lines, '\n'.join(expected_events))

    # Wrong sequence number right at the wrap: after 15 must come 0.
    payload = random_payload(rng, 300)
    frames = [pad(f, 0x55) for f in segment(payload)]
    frames[16] = bytes([0x21]) + frames[16][1:]
    text = ''.join(f'({i / 1000:.6f}) 7E0#{f.hex().upper()}\n' for i, f in enumerate(frames))
    expect('wrap-error.log', text, '7E0 errore sequenza: atteso 0, ricevuto 1')

    # Random interleaved logs with every kind of event.
    failures = 0
    for seed in range(1, 41):
        log, events = random_case(seed)
        if not expect(f'random-{seed}.log', log, events):
            failures += 1
            if failures >= 3:
                break

    # Beyond a toy: several IDs, multi-kilobyte messages, thousands of frames.
    log, events = random_case(1000, ids=['7E0', '7E8', '18DAF110', '18DA10F1', '641', '123'], messages=25, big=True)
    frames_count = log.count('\n')
    expect('big.log', log, events)

    # Empty file.
    expect('empty.log', '', '')

    # Malformed lines: reported on stderr with their number, the rest still decoded, exit 1.
    rng = random.Random(99)
    good_log, good_events = random_case(55, ids=['7E0', '7E8'], messages=6)
    lines = good_log.splitlines()
    bad = ['(1.000000) 7E8 0322F190', '(1.000000) 7E8#0322F19', '(1.000000) 7E8#0322G190',
           '(1.000000) 7E8#000102030405060708', '(1.000000) 7Z8#0102', 'questa riga non è un frame']
    positions = sorted(rng.sample(range(len(lines) + 1), len(bad)), reverse=True)
    for position, text in zip(positions, bad):
        lines.insert(position, text)
    bad_numbers = [i + 1 for i, line in enumerate(lines) if line in bad]
    result = run_file('malformed.log', '\n'.join(lines) + '\n')
    got = v.normalize(result.text)
    verdict.check(got == v.normalize(good_events),
                  'malformed.log: the valid frames around bad lines were not decoded correctly, '
                  + v.first_difference(got, v.normalize(good_events)))
    verdict.check(result.code == 1, f'malformed.log: exit code {result.code} with invalid lines, expected 1')
    stderr = result.stderr.decode('utf-8', 'replace')
    missing = [n for n in bad_numbers if not re.search(rf'riga {n} non valida', stderr)]
    verdict.check(not missing, f'malformed.log: stderr did not report "riga N non valida" for lines {missing} '
                               f'(stderr: {stderr.strip()[:200]!r})')
    reported = {int(n) for n in re.findall(r'riga (\d+)', stderr)}
    extra = sorted(reported - set(bad_numbers))
    verdict.check(not extra, f'malformed.log: valid lines {extra[:5]} were reported as invalid')

    # Missing file.
    result = v.run(v.python_argv(script, 'non-esiste.log'), work, cwd=cases_dir, timeout=30)
    verdict.check(result.code == 2, f'a missing file gave exit code {result.code}, expected 2')
    verdict.check(result.stderr.strip() != b'', 'a missing file printed nothing on stderr')
    verdict.check(result.stdout.strip() == b'', 'a missing file printed something on stdout')

    verdict.finish(f'{counter[0] + 1} logs: example, boundaries 1..4095 bytes, sequence wrap, 40 random interleaved '
                   f'logs with errors and interruptions, {frames_count} frames in the large log, empty, '
                   f'malformed lines, missing file')


if __name__ == '__main__':
    main()
