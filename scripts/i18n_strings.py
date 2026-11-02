"""Earendel's texts in Italian and English (docs/i18n.md).

The native app writes its texts in Italian through L("…") (packaging/L10n.swift) and loader.js
through t("…"); the English is in packaging/en.lproj/Localizable.strings (Loader.strings for the
page), keyed by the Italian text
exactly as the code builds the key: an interpolation becomes %@, a literal % becomes %%.

    python3 scripts/i18n_strings.py missing            # keys the code uses that have no English
    python3 scripts/i18n_strings.py unwrapped [FILE…]  # Italian-looking literals outside L(…)
    python3 scripts/i18n_strings.py wrap FILE…         # wrap those literals in L(…) (review the diff)
    python3 scripts/i18n_strings.py pending OUT.json [FILE…]  # numbered missing keys, to translate
    python3 scripts/i18n_strings.py merge OUT.json ANSWERS.txt  # "N<TAB>English" lines → .strings

A line that must keep its Italian literal as it is (a model prompt, a value matched elsewhere) ends
with the comment `// i18n: keep`.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging'
TABLE = PACKAGING / 'en.lproj' / 'Localizable.strings'
LOADER_TABLE = PACKAGING / 'en.lproj' / 'Loader.strings'
LOADER = PACKAGING / 'loader.js'
KEEP = '// i18n: keep'


def app_sources() -> list[Path]:
    """The Swift files the build compiles into the app (scripts/build-mac-app.sh), checks excluded."""
    build = (ROOT / 'scripts' / 'build-mac-app.sh').read_text()
    call = re.search(r'^swiftc .*?-framework', build, re.M | re.S).group(0)
    return [ROOT / name for name in re.findall(r'packaging/\w+\.swift', call)]


# ---------------------------------------------------------------- Swift literals

_ESCAPES = {'n': '\n', 't': '\t', 'r': '\r', '0': '\0', '"': '"', "'": "'", '\\': '\\'}


class Literal:
    """One single-line Swift string literal: where it is, its key and its source text."""

    def __init__(self, start: int, end: int, key: str, plain: bool, line: int):
        self.start, self.end, self.key, self.plain, self.line = start, end, key, plain, line

    @property
    def text(self) -> str:
        return self.key.replace('%@', '…').replace('%%', '%')

    @property
    def probe(self) -> str:
        """The text with each interpolation as a neutral X, for telling Italian from code."""
        return self.key.replace('%@', 'X').replace('%%', '%')


def _skip_interpolation(src: str, i: int) -> int:
    """`i` is just after `\\(`: the index after the matching `)`."""
    depth = 1
    while i < len(src) and depth:
        c = src[i]
        if c == '"':
            i = _read_literal(src, i)[0]
            continue
        if c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
        i += 1
    return i


def _read_literal(src: str, i: int) -> tuple[int, str, bool]:
    """`src[i]` is the opening quote: (index after the closing quote, key, has no interpolation)."""
    i += 1
    key, plain = [], True
    while i < len(src) and src[i] != '"':
        c = src[i]
        if c == '\n':
            break
        if c == '\\':
            nxt = src[i + 1]
            if nxt == '(':
                i = _skip_interpolation(src, i + 2)
                key.append('%@')
                plain = False
                continue
            if nxt == 'u':
                close = src.index('}', i)
                key.append(chr(int(src[i + 3:close], 16)))
                i = close + 1
                continue
            key.append(_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        key.append('%%' if c == '%' else c)
        i += 1
    return i + 1, ''.join(key), plain


def swift_literals(src: str) -> list[Literal]:
    """Every single-line literal outside comments, multi-line strings and raw strings."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith('//', i):
            i = src.find('\n', i)
            i = n if i < 0 else i
            continue
        if src.startswith('/*', i):
            i = src.find('*/', i) + 2
            continue
        if src.startswith('"""', i):
            i = src.find('"""', i + 3) + 3
            continue
        if c == '#' and src.startswith('#"', i):
            i = src.find('"#', i + 2) + 2
            continue
        if c == '"':
            end, key, plain = _read_literal(src, i)
            out.append(Literal(i, end, key, plain, src.count('\n', 0, i) + 1))
            i = end
            continue
        i += 1
    return out


def _wrapped(src: str, lit: Literal) -> bool:
    return src[max(0, lit.start - 2):lit.start] == 'L(' and (lit.start < 3 or not (src[lit.start - 3].isalnum() or src[lit.start - 3] == '_'))


def swift_keys(path: Path) -> list[str]:
    """The table keys: `L("…")`, and `L("…", context: "x")` as "… #x"."""
    src = path.read_text()
    keys = []
    for lit in swift_literals(src):
        if not _wrapped(src, lit):
            continue
        context = re.match(r'\s*,\s*context:\s*"([^"]*)"\s*\)', src[lit.end:lit.end + 80])
        keys.append(lit.key + (' #' + context.group(1) if context else ''))
    return keys


_SINKS = re.compile(r'(?:title|Title|toolTip|label|Label|placeholder|Placeholder|message|Message|prompt|informativeText|'
                    r'messageText|stringValue|summary|detail|text|help|footnote|subtitle|caption|button|Button|say|status)'
                    r'\s*(?::|=|\()\s*$')
_CODE = re.compile(r'https?://|^/|^[~.]/|\.(swift|json|js|sh|py|png|txt|md|db|log|plist|gguf|sqlite3?)$|^[\w.\-/:+@]*$'
                   r'|\bfunction\b|=>|document\.|querySelector|localStorage|^\s*[{}\[\];]|;\s*$|^%@$|^[\W\d_%@]*$')
_ITALIAN = re.compile(r'[àèéìòùÀÈÉÌÒÙ’«»…]|\b(il|lo|la|le|gli|di|da|del|della|dei|che|non|per|un|una|con|nel|nella|sul|'
                      r'sulla|questo|questa|sono|è|ancora|anche|tutti|tutte|ora|qui|dove|come|quando|apri|chiudi|'
                      r'nessun|nessuna|errore|sessione|progetto|lavoro|impostazioni|modello|modelli|cartella|scegli)\b',
                      re.I)


# Capitalised words that are names, English already, or the same in both languages.
NAMES = set('''Account Anthropic Arc Authorization Backup Build Budget Catppuccin Chat Charter Console Earendel
Endpoint English Esc Everforest Heavy Light Medium Menlo Monaco Mono Nord Solarized Tab Test Download Repository
Library Applications Localizable Language None One No Cancel Continue Minimize Italiano Arc answered Download failed
Diagnostics exported Export failed Project verified'''.split()) | {'Arc answered', 'Download failed',
    'Diagnostics exported', 'Export failed', 'Project verified'}


def italianish(text: str, before: str) -> bool:
    """A text the person reads: Italian words or letters, or a single word handed to a UI sink."""
    if not re.search(r'[a-zà-ù]', text):
        return False
    if _SINKS.search(before) and re.match(r'^[A-ZÀ-Ù][a-zà-ù]+[a-zà-ù…]*$', text):
        return True
    if _CODE.search(text) and not _ITALIAN.search(text):
        return False
    if _ITALIAN.search(text):
        return True
    return text not in NAMES and bool(re.match(r"^[A-ZÀ-Ù][a-zà-ù’']+(?: [a-zà-ù’']+){0,3}…?$", text))


def unwrapped(path: Path) -> list[Literal]:
    src = path.read_text()
    lines = src.split('\n')
    found = []
    for lit in swift_literals(src):
        if _wrapped(src, lit):
            continue
        line = lines[lit.line - 1]
        if KEEP in line or re.match(r'\s*(case\b|NSLog|print\(|os_log|logger\.|Logger\()', line):
            continue
        before = src[src.rfind('\n', 0, lit.start) + 1:lit.start]
        if re.search(r'keywords:\s*$|keywords:.*\?\s*$', before):
            continue  # search words, bilingual on purpose (SettingsSections)
        if re.search(r'(forKey|identifier|Identifier|withExtension|forResource|named|systemSymbolName|symbol|'
                     r'keyEquivalent|evaluateJavaScript|setValue)\s*[:(=]\s*$', before):
            continue
        if italianish(lit.probe, before):
            found.append(lit)
    return found


def wrap(path: Path) -> int:
    src = path.read_text()
    lits = unwrapped(path)
    for lit in sorted(lits, key=lambda x: -x.start):
        src = src[:lit.start] + 'L(' + src[lit.start:lit.end] + ')' + src[lit.end:]
    path.write_text(src)
    return len(lits)


# ---------------------------------------------------------------- loader.js

def loader_keys(src: str | None = None) -> list[str]:
    """The texts loader.js writes through t("…") (double-quoted, no concatenation)."""
    src = LOADER.read_text() if src is None else src
    keys = []
    for m in re.finditer(r'(?<![\w.$])t\("((?:[^"\\\n]|\\.)*)"', '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith('//'))):
        keys.append(json.loads('"' + m.group(1) + '"'))
    return keys


# ---------------------------------------------------------------- the table

def table(path: Path = TABLE) -> dict[str, str]:
    out = subprocess.run(['plutil', '-convert', 'json', '-o', '-', str(path)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def used_keys() -> dict[str, list[str]]:
    used: dict[str, list[str]] = {}
    for path in app_sources():
        for key in swift_keys(path):
            used.setdefault(key, []).append(path.name)
    return used


def escape(text: str) -> str:
    return text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')


def main(argv: list[str]) -> int:
    command = argv[0] if argv else 'missing'
    files = [Path(a).resolve() for a in argv[1:]]
    if command == 'missing':
        have = table()
        missing = {k: v for k, v in used_keys().items() if k not in have}
        for key, where in missing.items():
            print(f'{sorted(set(where))}: {key!r}')
        page = table(LOADER_TABLE)
        lost = sorted(set(loader_keys()) - set(page))
        for key in lost:
            print(f'loader.js (Loader.strings): {key!r}')
        return 1 if missing or lost else 0
    if command == 'unwrapped':
        total = 0
        for path in files or app_sources():
            for lit in unwrapped(path):
                total += 1
                print(f'{path.name}:{lit.line}: {lit.text!r}')
        print(total, file=sys.stderr)
        return 0
    if command == 'wrap':
        for path in files:
            print(path.name, wrap(path))
        return 0
    if command == 'pending':
        out = Path(argv[1])
        names = {Path(a).name for a in argv[2:]}
        have = table()
        keys = [k for k, where in used_keys().items() if k not in have and (not names or names & set(where))]
        out.write_text(json.dumps(keys, ensure_ascii=False, indent=0))
        for n, key in enumerate(keys):
            print(f'{n}\t{escape(key)}')
        return 0
    if command == 'merge':
        keys = json.loads(Path(argv[1]).read_text())
        lines = []
        for raw in Path(argv[2]).read_text().split('\n'):
            if not raw.strip():
                continue
            number, english = raw.split('\t', 1)
            english = english.replace('\\n', '\n')
            lines.append(f'"{escape(keys[int(number)])}" = "{escape(english)}";')
        with TABLE.open('a') as handle:
            handle.write('\n' + '\n'.join(lines) + '\n')
        print(len(lines), 'added')
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
