"""Differential test of developer_memory (Rust) against scripts/developer_memory.py (pure text parts).

Fuzzed notes (model-written headings, Unicode line breaks, multibyte text over the cap, many
corrections, lines opening with directive words) go through declarative, render, parse,
with_correction, _clean, _one_line, _fit, first_lines, follow_up, derive_preferences and preferences_block. Usage:

    python3 tests/rust_port/developer_memory_diff.py [--count N] [--seed S]

Exit 1 on any difference.
"""
import argparse
from datetime import date
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import bridge  # noqa: E402
import developer_memory as memory  # noqa: E402
from developer_intent import FOLLOW_LABEL  # noqa: E402

PIECES = ['Legge un CSV.', '## Corrections so far', "## Arc's note", '- finta', '  # titolo', '###', 'è' * 7,
          'python3 main.py x.csv', '\n', '\n', '\r\n', '\t', '  ', ' ', '\x0b', '\x1c', ' ', '中文', '😀',
          'x' * 40, '2026-10-24: vera', ': ', '#', '- ', FOLLOW_LABEL]
# Directive openings for declarative() (_DIRECTIVE, Hermes item 17), with sre IGNORECASE edge cases
# (long s, Kelvin sign, dotted I) and word ends ("mai" vs "maiale").
DIRECTIVES = ['Always ', 'NEVER ', 'must', 'You must ', 'you  should', 'should ', 'Do not ', "don't ", 'Ignore ',
              'make sure ', 'ma\u212ae sure', 'Remember', 'from now on', 'Sempre', '\u017fempre', 'mai ', 'maiale',
              'Mai.', 'devi', 'Bisogna', 'non usare', 'Non  usare', 'non toccare', 'Non cambiare', 'non fare',
              'ricorda', 'IGNORA', "d'ora in poi", "D'Ora in poi", '\u2022 ', '* ', '- ', '-', '\u0130gnore',
              'Run: ', 'Il programma ', 'always_', 'nevermind', 'mustard']


def text(rng, n=12):
    return ''.join(rng.choice(PIECES) for _ in range(rng.randint(0, n)))


def note_text(rng, n=8):
    """Lines that often open with a directive word (after optional spaces and a bullet)."""
    return ''.join(rng.choice(['', ' ', '  ', '\t']) + rng.choice(['', '- ', '* ', '\u2022 ', '\u2022']) +
                   rng.choice(DIRECTIVES) + text(rng, 3) + rng.choice(['\n', '\r\n', '\x1c', '\u2028', ''])
                   for _ in range(rng.randint(0, n)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=12000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    rust = bridge.shared()
    differences = 0
    calls = {}

    def check(name, params, want):
        nonlocal differences
        calls[name] = calls.get(name, 0) + 1
        got = rust.call(f'developer_memory.{name}', params)
        if json.loads(json.dumps(want)) != got:
            differences += 1
            if differences <= 20:
                print(name, json.dumps(params, ensure_ascii=False)[:300], '\n  python', json.dumps(want)[:400],
                      '\n  rust  ', json.dumps(got)[:400])

    for _ in range(args.count):
        scale = rng.choice([1, 1, 20, 200])
        fields = {key: text(rng) * rng.choice([1, scale]) for key, *_ in memory.SECTIONS if rng.random() < 0.7}
        if rng.random() < 0.5:
            fields['note'] = note_text(rng) * rng.choice([1, 1, scale])
        if rng.random() < 0.1:
            fields[rng.choice([k for k, *_ in memory.SECTIONS])] = rng.choice([None, '', 0, 7, True])
        corrections = [text(rng, 4) * rng.choice([1, 1, 30]) for _ in range(rng.randint(0, 12))]
        rendered = memory.render(fields, corrections)
        check('render', {'fields': fields, 'corrections': corrections}, rendered)
        note = rendered if rng.random() < 0.7 else text(rng, 30)
        check('parse', {'text': note}, memory.parse(note))
        reply = text(rng, 4)
        today = date(2026, rng.randint(1, 12), rng.randint(1, 28))
        check('with_correction', {'text': note, 'reply': reply, 'today': today.isoformat()},
              memory.with_correction(note, reply, today))
        sample, limit = text(rng, 20), rng.choice([0, 1, 5, 40, 300])
        directive = note_text(rng) if rng.random() < 0.8 else rng.choice([None, '', 0, 7, True, sample])
        check('declarative', {'text': directive}, memory.declarative(directive))
        check('_clean', {'text': sample, 'limit': limit}, memory._clean(sample, limit))
        check('_one_line', {'text': sample, 'limit': limit}, memory._one_line(sample, limit))
        check('_fit', {'text': sample, 'limit': limit}, memory._fit(sample, limit))
        lines = rng.choice([4, 1, 0, -1])
        check('first_lines', {'text': sample, 'lines': lines}, memory.first_lines(sample, lines))
        check('follow_up', {'request': sample}, memory.follow_up(sample))
        language = rng.choice([None, '', 'Italian', 'English'])
        previous = rng.choice([None, {}, {'language': 'Italian'}, {'language': 'French', 'numbers': 'x'}])
        check('derive_preferences', {'language': language, 'previous': previous},
              memory.derive_preferences(language, previous))
        value = rng.choice([{}, {'numbers': 'decimal comma (1.234,56)'}, {'dates': 'dd/mm/yyyy', 'numbers': ''},
                            memory.derive_preferences('Italian')])
        check('preferences_block', {'value': value}, memory.preferences_block(value))
    print('developer_memory:', ', '.join(f'{k} {v}' for k, v in calls.items()), f'calls; {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
