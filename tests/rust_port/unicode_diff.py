"""Differential test of every Unicode-dependent pycompat function over all code points.

Reference: the interpreter the app ships, CPython 3.12.14 with Unicode 15.0 (decision D6). Run
it with that interpreter (any other version exits 2):

    HOME=<scratch>/home PYTHONDONTWRITEBYTECODE=1 \\
      .../Earendel.app/Contents/Resources/python/bin/python3 -B tests/rust_port/unicode_diff.py

Compared over U+0000..U+10FFFF without surrogates, through `unicode_probe` in the core bridge:
`text::{is_space, split_ws, strip, is_alnum, is_digit, is_decimal, is_printable, is_cased,
is_case_ignorable, lower (with final sigma), upper, title, casefold, nfc, nfd, nfkd}`,
`decimal::digit_value` (`unicodedata.decimal`), the translated regex classes `\\w \\W \\d \\D \\s
\\S \\b \\B` (Unicode and ASCII) and `re.IGNORECASE` for every pattern character as a literal and
inside a class, plus whole-range IGNORECASE classes. Normalization and casing are also checked
on sequences around characters that are unassigned in Unicode 15.0. Exit 1 on any difference.
"""
import argparse
import ctypes
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge  # noqa: E402

MAX = 0x10FFFF
RUST_FLAG = {re.I: 1, re.M: 2, re.S: 4, re.A: 8}
API = ctypes.pythonapi
for _name in ('_PyUnicode_IsCased', '_PyUnicode_IsCaseIgnorable'):
    getattr(API, _name).restype = ctypes.c_int
    getattr(API, _name).argtypes = [ctypes.c_uint32]


def points():
    return (c for c in range(MAX + 1) if not 0xD800 <= c <= 0xDFFF)


def ranges(pred):
    out = []
    for c in points():
        if pred(chr(c)):
            if out and (out[-1][1] + 1 == c or (out[-1][1] == 0xD7FF and c == 0xE000)):
                out[-1][1] = c
            else:
                out.append([c, c])
    return out


def expand(rs):
    return {c for a, b in rs for c in range(a, b + 1) if not 0xD800 <= c <= 0xDFFF}


def mapping(fn):
    return {c: fn(chr(c)) for c in points() if fn(chr(c)) != chr(c)}


PRED = {
    'is_space': str.isspace,
    'split_ws': lambda c: len(f'a{c}b'.split()) == 2,
    'strip': lambda c: f'{c}a{c}'.strip() == 'a',
    'is_alnum': str.isalnum,
    'is_digit': str.isdigit,
    'is_decimal': str.isdecimal,
    'is_printable': str.isprintable,
    'is_cased': lambda c: bool(API._PyUnicode_IsCased(ord(c))),
    'is_case_ignorable': lambda c: bool(API._PyUnicode_IsCaseIgnorable(ord(c))),
    'sigma_after': lambda c: f'{c}Σ'.lower().endswith('ς'),
    'sigma_skip': lambda c: f'A{c}Σ'.lower().endswith('ς'),
    'sigma_before': lambda c: f'AΣ{c}'.lower().startswith('aς'),
    'title_cased': lambda c: f'{c}a'.title().endswith('a'),
}
MAP = {
    'lower': str.lower, 'upper': str.upper, 'title': str.title, 'casefold': str.casefold,
    'nfc': lambda c: unicodedata.normalize('NFC', c),
    'nfd': lambda c: unicodedata.normalize('NFD', c),
    'nfkd': lambda c: unicodedata.normalize('NFKD', c),
}

REGEX_CASES = [
    (r'\w', 0, ''), (r'\W', 0, ''), (r'\d', 0, ''), (r'\D', 0, ''), (r'\s', 0, ''), (r'\S', 0, ''),
    (r'[\w]', 0, ''), (r'[^\w]', 0, ''), (r'[\W\d]', 0, ''), (r'[\s\d]', 0, ''), (r'[^\s\d_]', 0, ''),
    (r'(?s)\b.', 0, ''), (r'(?s).\b', 0, ''), (r'(?s)\B.', 0, ''), (r'(?s)a\b.', 0, 'a'),
    (r'(?s)a\B.', 0, 'a'), (r'(?s)́\b.', 0, '́'),
    (r'\w', re.A, ''), (r'\d', re.A, ''), (r'\s', re.A, ''), (r'[^\w\s]', re.A, ''),
    (r'(?s)a\b.', re.A, 'a'),
    (r'[a-z]', re.I, ''), (r'[A-Z]', re.I, ''), (r'[^a-z]', re.I, ''), (r'[a-zA-Z0-9_]', re.I, ''),
    (r'[\w]', re.I, ''), (r'[^\W\d_]', re.I, ''), (r'[\x00-\U0010ffff]', re.I, ''),
    (r'[^\x00-￿]', re.I, ''), (r'[\U00010400-\U0001044f]', re.I, ''),
    (r'[Ā-ſ]', re.I, ''), (r'[Ͱ-Ͽἀ-῿]', re.I, ''),
    (r'[Ⰰ-ⱟႠ-ჿ]', re.I, ''), (r'[ꭰ-ꮿ]', re.I, ''),
    (r'[\U00010c80-\U00010cff\U0001e900-\U0001e95f]', re.I, ''), (r'[İ-ık]', re.I, ''),
    (r'[\w.-]', re.I, ''), (r'[^\s]', re.I, ''), (r'(?i:[a-z])', 0, ''), (r'x(?i:k)', 0, 'x'),
    (r'(?i)x(?-i:k)', 0, 'x'), (r'(?i)\w', 0, ''), (r'[À-ÿ]', re.I, ''),
    (r'[a-z]', re.I | re.A, ''), (r'k', re.I | re.A, ''), (r'[^k]', re.I | re.A, ''),
]


def rust_regex(rust):
    cases = [{'pattern': p, 'flags': sum(v for k, v in RUST_FLAG.items() if f & k), 'prefix': pre}
             for p, f, pre in REGEX_CASES]
    return rust.call('unicode_probe.regex_ranges', {'cases': cases})


def lower_simple_targets():
    tolower = ctypes.pythonapi._PyUnicode_ToLowercase
    tolower.restype = ctypes.c_uint32
    tolower.argtypes = [ctypes.c_uint32]
    return {tolower(c) for c in points() if tolower(c) != c}


def icase_pool(std_cased):
    from re import _casefix
    import _sre
    pool = {c for c in points() if _sre.unicode_iscased(c)}
    pool |= lower_simple_targets()
    for k, vs in _casefix._EXTRA_CASES.items():
        pool |= {k, *vs}
    pool |= expand(std_cased)
    return sorted(c for c in pool if not 0xD800 <= c <= 0xDFFF)


def icase_pattern(form, c):
    if form == 'lit':
        return re.escape(chr(c))
    if form == 'class':
        return r'[\x00\U%08x]' % c
    return r'[^\x00\U%08x]' % c


def python_icase(form, pool):
    # One character per position: finditer over the whole pool runs the real sre matcher on
    # every pool member at C speed.
    text = ''.join(chr(u) for u in pool)
    out = {}
    for c in pool:
        rx = re.compile(icase_pattern(form, c), re.I)
        hits = [pool[m.start()] for m in rx.finditer(text)]
        plain = [u for u in pool if u not in (c, 0)] if form == 'negclass' else [c]
        if hits != plain:
            out[c] = hits
    return out


def sequences():
    """Short texts around Unicode-15 unassigned characters of planes 0-1 and combining marks."""
    unassigned = [c for c in range(0x20000) if not 0xD800 <= c <= 0xDFFF and unicodedata.category(chr(c)) == 'Cn']
    marks = [c for c in range(0x20000) if not 0xD800 <= c <= 0xDFFF and unicodedata.combining(chr(c))]
    out = []
    for u in unassigned:
        ch = chr(u)
        out += [f'a{ch}́', f'é{ch}', f'{ch}̖̀', f'A{ch}Σ', f'ᄀ{ch}ᅡ']
    for m in marks:
        ch = chr(m)
        out += [f'a{ch}̖', f'a̖{ch}', f'e{ch}́', f'Σ{ch}']
    return out


def report(name, diffs, examples=5):
    if diffs:
        shown = ', '.join(diffs[:examples])
        print(f'DIFF {name}: {len(diffs)} code points, e.g. {shown}')
    else:
        print(f'ok   {name}')
    return len(diffs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--skip-icase', action='store_true', help='skip the per-character IGNORECASE scan')
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12) or unicodedata.unidata_version != '15.0.0':
        print(f'run with the bundled CPython 3.12 (Unicode 15.0.0), not {sys.version.split()[0]} '
              f'/ {unicodedata.unidata_version}')
        return 2
    rust = bridge.Bridge()
    total = 0
    dump = rust.call('unicode_probe.dump')
    for name, fn in PRED.items():
        want, got = ranges(fn), dump['pred'].get(name)
        if got is None:
            print(f'SKIP {name}: not in the Rust dump')
            continue
        diff = sorted(expand(want) ^ expand(got)) if want != got else []
        w = expand(want) if diff else set()
        total += report(name, [f'U+{c:04X} py={c in w}' for c in diff])
    for name, fn in MAP.items():
        want = mapping(fn)
        got = {c: r for c, r in dump['map'].get(name, [])} if name in dump['map'] else None
        if got is None:
            print(f'SKIP {name}: not in the Rust dump')
            continue
        diff = sorted(c for c in set(want) | set(got) if want.get(c, chr(c)) != got.get(c, chr(c)))
        total += report(name, [f'U+{c:04X} py={want.get(c, chr(c))!r} rs={got.get(c, chr(c))!r}' for c in diff])
    want = {c: unicodedata.decimal(chr(c)) for c in points() if unicodedata.decimal(chr(c), None) is not None}
    got = {c: v for c, v in dump['map']['digit_value']}
    diff = sorted(c for c in set(want) | set(got) if want.get(c) != got.get(c))
    total += report('digit_value', [f'U+{c:04X} py={want.get(c)} rs={got.get(c)}' for c in diff])

    for (pattern, flags, prefix), got in zip(REGEX_CASES, rust_regex(rust)):
        rx = re.compile(pattern, flags)
        want = ranges(lambda c: rx.fullmatch(prefix + c) is not None)
        diff = sorted(expand(want) ^ expand(got)) if want != got else []
        w = expand(want) if diff else set()
        name = f're {pattern!r} flags={flags!r} prefix={prefix!r}'
        total += report(name, [f'U+{c:04X} py={c in w}' for c in diff])

    texts = sequences()
    got = []
    for i in range(0, len(texts), 20000):
        got += rust.call('unicode_probe.normalize', {'texts': texts[i:i + 20000]})
    diffs = []
    for t, r in zip(texts, got):
        want = [unicodedata.normalize('NFC', t), unicodedata.normalize('NFD', t),
                unicodedata.normalize('NFKD', t), t.lower(), t.title()]
        if want != r:
            diffs.append(f'{t!r} py={want} rs={r}')
    total += report(f'sequences ({len(texts)} texts: nfc, nfd, nfkd, lower, title)', diffs, 3)

    if not args.skip_icase:
        pool = icase_pool(dump['aux']['std_cased'])
        for form in ('lit', 'class', 'negclass'):
            want = python_icase(form, pool)
            got = {c: hits for c, hits in rust.call('unicode_probe.icase', {'pool': pool, 'form': form})}
            diff = sorted(c for c in set(want) | set(got) if want.get(c) != got.get(c))
            total += report(f'IGNORECASE {form} ({len(pool)} cased characters x pool, others by translation)',
                            [f'U+{c:04X} py={[hex(x) for x in want.get(c, [c])]} '
                             f'rs={[hex(x) for x in got.get(c, [c])] if isinstance(got.get(c, []), list) else got[c]}'
                             for c in diff])
    rust.close()
    print(f'{total} differences')
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
