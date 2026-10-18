#!/usr/bin/env python3
"""L3 for hw-debounce-rust: the delivered debouncer reads synthetic logic-analyser traces.

Truth: intended gestures. The verifier draws presses (short clicks, long presses, fast and slow
gaps) whose filtered edge times keep 10-30 ms margins from every threshold, then synthesises the
raw pin: a contact-bounce burst ending exactly at each filtered edge, short glitches inside
stable periods, duplicate same-level samples, comments, blank lines and, in some traces,
fixed-interval sampling. The expected events follow from the gestures alone; tolerance 1 ms.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

ORDER = {'PRESS': 0, 'DOUBLE': 1, 'LONG': 2, 'RELEASE': 3}


def expected_events(presses, end):
    """presses: [(press, release or None)] filtered edge times."""
    events, short_release = [], None
    for press, release in presses:
        events.append((press, 'PRESS'))
        completes = short_release is not None and press - short_release <= 300
        if completes:
            events.append((press, 'DOUBLE'))
        held_until = release if release is not None else end
        if held_until - press >= 800:
            events.append((press + 800, 'LONG'))
        if release is not None:
            events.append((release, 'RELEASE'))
            short_release = release if release - press < 800 and not completes else None
        else:
            short_release = None
    return sorted(events, key=lambda e: (e[0], ORDER[e[1]]))


def draw_presses(rng, count, start):
    presses, t = [], start
    for _ in range(count):
        duration = rng.randint(45, 770) if rng.random() < 0.75 else rng.randint(830, 2200)
        presses.append((t, t + duration))
        t += duration + (rng.randint(45, 285) if rng.random() < 0.5 else rng.randint(315, 1400))
    return presses


def burst(rng, edge, level, earliest):
    """Raw transitions ending with `level` exactly at `edge`, starting after `earliest`."""
    count = rng.choice((1, 3, 3, 5, 5, 7))
    gaps = [rng.randint(1, 15 // max(1, count - 1) if count > 1 else 1) for _ in range(count - 1)]
    times, t = [edge], edge
    for gap in reversed(gaps):
        t -= gap
        times.insert(0, t)
    assert times[0] > earliest
    return [(time, level if (count - 1 - i) % 2 == 0 else 1 - level) for i, time in enumerate(times)]


def raw_transitions(rng, presses, glitches=True):
    edges = []
    for press, release in presses:
        edges.append((press, 1))
        if release is not None:
            edges.append((release, 0))
    transitions, previous = [], 0
    bursts = []
    for edge, level in edges:
        bursts.append(burst(rng, edge, level, previous + 25))
        previous = edge
    for index, edge_burst in enumerate(bursts):
        transitions += edge_burst
        if not glitches or index + 1 >= len(bursts):
            continue
        level = edge_burst[-1][1]
        low, high = edge_burst[-1][0] + 25, bursts[index + 1][0][0] - 25 - 8
        if high > low and rng.random() < 0.35:
            at, width = rng.randint(low, high), rng.randint(1, 8)
            transitions += [(at, 1 - level), (at + width, level)]
    times = [t for t, _ in transitions]
    assert times == sorted(times) and len(set(times)) == len(times)
    return transitions


def trace_lines(rng, transitions, end, sampled):
    if sampled:
        lines, level, index = [], 0, 0
        for t in range(0, end + 1):
            while index < len(transitions) and transitions[index][0] <= t:
                level = transitions[index][1]
                index += 1
            lines.append(f'{t} {level}')
        return '\n'.join(lines) + '\n'
    lines, level = ['# pin log', '0 0'], 0
    for index, (t, new) in enumerate(transitions):
        lines.append(f'{t} {new}')
        level = new
        following = transitions[index + 1][0] if index + 1 < len(transitions) else end
        if following - t >= 4 and rng.random() < 0.3:
            lines.append(f'{rng.randint(t + 1, following - 1)} {level}')  # same level again: not a change
        if rng.random() < 0.03:
            lines.append(rng.choice(('', '# marker')))
    lines.append(f'{end} {level}')
    return '\n'.join(lines) + '\n'


def compare(name, result, expected, verdict):
    if result.timed_out or result.code != 0:
        verdict.fail(f'{name}: the program did not finish normally (exit {result.code}): {result.tail()}')
        return
    got = []
    for line in result.text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 2 or not parts[0].isdigit() or parts[1] not in ORDER:
            verdict.fail(f'{name}: output line {line[:60]!r} is not "<ms> <EVENT>"')
            return
        got.append((int(parts[0]), parts[1]))
    for index, ((t, event), (want_t, want_event)) in enumerate(zip(got, expected)):
        if event != want_event or abs(t - want_t) > 1:
            context = ', '.join(f'{a} {b}' for a, b in expected[max(0, index - 2):index + 2])
            verdict.fail(f'{name}: event {index + 1} was "{t} {event}", expected "{want_t} {want_event}" '
                         f'(expected around there: {context})')
            return
    if len(got) != len(expected):
        extra = got[len(expected)] if len(got) > len(expected) else expected[len(got)]
        verdict.fail(f'{name}: printed {len(got)} events, expected {len(expected)} '
                     f'({"first extra" if len(got) > len(expected) else "first missing"}: {extra[0]} {extra[1]})')


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-debounce')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    rng = random.Random(30126)
    cases = [('empty input', '', [])]

    presses = draw_presses(rng, 80, 300)
    end = presses[-1][1] + rng.randint(400, 900)
    cases.append(('edge log of 80 gestures', trace_lines(rng, raw_transitions(rng, presses), end, False),
                  expected_events(presses, end)))
    presses = draw_presses(rng, 30, 150)
    end = presses[-1][1] + rng.randint(400, 900)
    cases.append(('log sampled every millisecond, 30 gestures',
                  trace_lines(rng, raw_transitions(rng, presses), end, True), expected_events(presses, end)))
    quick = [(300, 420), (560, 690), (830, 960), (1100, 1230), (1380, 1500), (2400, 2520)]
    cases.append(('five quick clicks then a single one', trace_lines(rng, raw_transitions(rng, quick), 3200, False),
                  expected_events(quick, 3200)))
    held = [(300, 500), (700, None)]
    cases.append(('log ending while held for 1.1 s', trace_lines(rng, raw_transitions(rng, held), 1800, False),
                  expected_events(held, 1800)))
    held_short = [(400, None)]
    cases.append(('log ending 600 ms into a press', trace_lines(rng, raw_transitions(rng, held_short), 1000, False),
                  expected_events(held_short, 1000)))
    unstable = [(300, 600)]
    transitions = raw_transitions(rng, unstable) + [(1500, 1)]
    cases.append(('log ending 10 ms after a new press edge', trace_lines(rng, transitions, 1510, False),
                  expected_events(unstable, 1510)))
    glitches, t = [], 100
    for _ in range(25):
        width = rng.randint(1, 15)
        glitches += [(t, 1), (t + width, 0)]
        t += width + rng.randint(25, 200)
    cases.append(('only glitches shorter than 20 ms', trace_lines(rng, glitches, t + 300, False), []))
    for name, text, expected in cases:
        verdict.save(name.replace(' ', '-') + '.txt', text)
        result = v.run([str(binary)], work, stdin=text.encode(), exec_allow=[binary], timeout=30)
        compare(name, result, expected, verdict)
    verdict.finish(f'{len(cases)} pin logs with bounce, glitches and gestures compared event by event with the '
                   'intended gestures')


if __name__ == '__main__':
    main()
