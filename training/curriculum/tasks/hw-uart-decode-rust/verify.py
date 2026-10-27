"""Verifier for hw-uart-decode-rust: encodes random bytes as UART 8N1 line samples (fixed seeds,
random idle gaps, edge noise inside data bits, framing errors with line breaks, truncated tails),
feeds them to the compiled program jailed and compares its output with the verifier's decoder."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402


def decode(samples):
    """Reference receiver over a str of '0'/'1'. Returns the expected stdout."""
    out, line = [], []
    n, i, prev = len(samples), 0, '1'
    while True:
        while i < n and not (prev == '1' and samples[i] == '0'):
            prev = samples[i]
            i += 1
        if i >= n:
            break
        s = i
        stop = s + 76
        if stop >= n:
            break
        if samples[stop] == '1':
            line.append('%02X' % sum(1 << b for b in range(8) if samples[s + 8 * (b + 1) + 4] == '1'))
        else:
            if line:
                out.append(' '.join(line))
                line = []
            out.append(f'framing error at sample {stop}')
        i, prev = stop + 1, '0'
    if line:
        out.append(' '.join(line))
    return '\n'.join(out)


class Line:
    """Builds a sample string and records what was meant to be sent."""

    def __init__(self, rng, noise=0.0):
        self.rng, self.noise, self.parts, self.intent = rng, noise, [], []
        self.length = 0

    def add(self, text):
        self.parts.append(text)
        self.length += len(text)

    def idle(self, count):
        self.add('1' * count)

    def frame(self, byte, stop_ok=True, stop_low=8, brk=0):
        r = self.rng
        start = self.length
        bits = ['0' * 8]
        for b in range(8):
            level = '1' if byte >> b & 1 else '0'
            cells = [level] * 8
            for k in (0, 1, 6, 7):
                if r.random() < self.noise:
                    cells[k] = '1' if cells[k] == '0' else '0'
            bits.append(''.join(cells))
        bits.append('1' * 8 if stop_ok else '0' * stop_low + '1' * (8 - stop_low))
        self.add(''.join(bits))
        if not stop_ok:
            self.add('0' * brk)
        self.intent.append(('%02X' % byte) if stop_ok else f'framing error at sample {start + 76}')

    def text(self):
        return ''.join(self.parts)

    def intent_text(self):
        out, line = [], []
        for item in self.intent:
            if item.startswith('framing'):
                if line:
                    out.append(' '.join(line))
                    line = []
                out.append(item)
            else:
                line.append(item)
        if line:
            out.append(' '.join(line))
        return '\n'.join(out)


def layout(rng, samples):
    """Whitespace the program must ignore: spaces, tabs, newlines, CRLF."""
    out, i = [], 0
    while i < len(samples):
        step = rng.choice([8, 8, 13, 64, 80, 1])
        out.append(samples[i:i + step])
        i += step
        out.append(rng.choice([' ', '\n', '\r\n', '\t', '', '  ']))
    return ''.join(out)


def generated(rng, count, noise, error_rate, gap_max=30, first_gap_zero=False):
    line = Line(rng, noise)
    for index in range(count):
        gap = 0 if (index == 0 and first_gap_zero) else rng.randint(0 if index else 1, gap_max)
        line.idle(gap)
        if rng.random() < error_rate:
            stop_low = rng.choice([8, 8, 5, 6])
            line.frame(rng.randrange(256), stop_ok=False, stop_low=stop_low,
                       brk=rng.randint(0, 20) if stop_low == 8 else 0)
            line.idle(rng.randint(1, 10))
        else:
            line.frame(rng.randrange(256))
    line.idle(rng.randint(0, 12))
    return line


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-uart')
    src = v.copy_project(project, work / 'src', ('.rs',))
    verdict = v.Verdict(keep)
    if not (src / 'main.rs').is_file():
        verdict.fail('there is no main.rs in the project')
        verdict.finish('nothing to build')
    binary = v.build_rust(src, work, verdict)
    count = [0]

    def case(name, samples, stdin=None, intent=None):
        count[0] += 1
        expected = decode(samples)
        if intent is not None and expected != intent:
            raise RuntimeError(f'verifier self-check failed on {name}')
        result = v.run([str(binary)], work, stdin=(stdin if stdin is not None else samples).encode(),
                       exec_allow=[binary], timeout=30)
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: exit code {result.code}{" (timed out)" if result.timed_out else ""}: {result.tail()}')
            return
        got = v.normalize(result.text)
        if got != expected:
            verdict.fail(f'{name} ({len(samples)} samples): {v.first_difference(got, expected)}')

    def bad_input(name, stdin):
        result = v.run([str(binary)], work, stdin=stdin.encode(), exec_allow=[binary], timeout=30)
        verdict.check(result.code == 2, f'{name}: exit code {result.code}, expected 2')
        verdict.check(result.stdout.strip() == b'', f'{name}: printed {result.text.strip()[:60]!r} on stdout instead of nothing')
        verdict.check(b'invalid character' in result.stderr, f'{name}: stderr {result.tail(80)!r} does not say "invalid character"')

    rng = random.Random(8081)

    # 1. The two examples in the request.
    ex1 = Line(rng)
    ex1.idle(4), ex1.frame(0x41), ex1.idle(2), ex1.frame(0x0F), ex1.idle(3)
    lines = ['1111', ' '.join(ex1.text()[4:84][i:i + 8] for i in range(0, 80, 8)), '11',
             ' '.join(ex1.text()[86:166][i:i + 8] for i in range(0, 80, 8)), '111']
    case('example 1 of the request', ex1.text(), stdin='\n'.join(lines) + '\n', intent='41 0F')
    ex2 = Line(rng)
    ex2.idle(2), ex2.frame(0x55, stop_ok=False), ex2.idle(4), ex2.frame(0xA0)
    case('example 2 of the request', ex2.text(), intent='framing error at sample 78\nA0')

    # 2. Boundaries.
    case('empty input', '', stdin='', intent='')
    case('only idle samples and whitespace', '1' * 50, stdin='1111 1111\n' * 6 + '11', intent='')
    b = Line(rng)
    b.frame(0x00), b.frame(0xFF), b.frame(0x80), b.frame(0x01)
    case('frame at sample 0, back-to-back frames, 00/FF/80/01', b.text(), intent='00 FF 80 01')
    t = Line(rng)
    t.idle(3), t.frame(0x5A), t.idle(2)
    tail = Line(rng)
    tail.frame(0xC3)
    case('a frame cut off before its stop bit', t.text() + tail.text()[:76], intent='5A')
    case('a frame whose stop-bit middle is the last sample', t.text() + tail.text()[:77], intent='5A C3')
    e = Line(rng)
    e.idle(1), e.frame(0x12, stop_ok=False, brk=13), e.idle(1), e.frame(0x34)
    case('framing error followed by a long break, then a byte', e.text(), intent='framing error at sample 77\n34')
    f = Line(rng)
    f.idle(5), f.frame(0x99), f.frame(0x66, stop_ok=False, stop_low=5), f.frame(0x77), f.idle(2)
    f.frame(0x11, stop_ok=False), f.idle(1), f.frame(0x22, stop_ok=False), f.idle(1)
    case('consecutive framing errors and a short low stop bit', f.text(), intent=f.intent_text())

    # 3. Generated captures with noise near bit edges, gaps, framing errors and whitespace.
    for seed in range(10):
        r = random.Random(900 + seed)
        line = generated(r, r.randint(5, 60), noise=0.3, error_rate=0.15, first_gap_zero=seed % 3 == 0)
        case(f'generated capture #{seed + 1}', line.text(), stdin=layout(r, line.text()), intent=line.intent_text())

    # 4. Beyond a toy: 5000 bytes.
    r = random.Random(4242)
    line = generated(r, 5000, noise=0.25, error_rate=0.01)
    case('5000-byte capture', line.text(), stdin=layout(r, line.text()), intent=line.intent_text())

    # 5. Malformed input.
    bad_input('a letter in the samples', '0101x0101')
    bad_input('a "2" in the samples', '111\n1121\n')

    verdict.finish(f'{count[0]} captures (examples, boundaries, framing errors with resync, 10 noisy generated, '
                   '5000 bytes) and 2 malformed inputs, compared with an independent 8N1 receiver')


if __name__ == '__main__':
    main()
