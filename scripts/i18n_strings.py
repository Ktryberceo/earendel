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
                    r'\s*(?::|=|\()\s*$|\breturn\s+$')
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
Diagnostics exported Export failed Project verified One Pine'''.split()) | {'Arc answered', 'Download failed',
    'Diagnostics exported', 'Export failed', 'Project verified', 'Rosé Pine'}


def italianish(text: str, before: str) -> bool:
    """A text the person reads: Italian words or letters, or a single word handed to a UI sink."""
    if not re.search(r'[a-zà-ù]', text) or text in NAMES:
        return False
    core = text.strip(' ·:–—|-')
    if core and core != text:  # «"Scarica · " + size»: the word before a separator is the text
        return italianish(core, before)
    if _SINKS.search(before) and text not in NAMES and re.match(r'^[A-ZÀ-Ù][a-zà-ù]+[a-zà-ù…]*$', text):
        return True
    if _CODE.search(text) and not _ITALIAN.search(text):
        return False
    if _ITALIAN.search(text):
        return True
    return text not in NAMES and bool(re.match(r"^[A-ZÀ-Ù][a-zà-ù’']+(?: [a-zà-ù’']+){0,3}…?$", text))


def _after_case_label(before: str) -> bool:
    """`before` is a `case` line up to a literal: True when the literal comes after the label's
    colon (`case .done: return "Fatto"`), so it is a value the code hands on, not the pattern."""
    depth, quoted, i = 0, False, 0
    while i < len(before):
        c = before[i]
        if quoted:
            if c == '\\':
                i += 1
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c in '([':
            depth += 1
        elif c in ')]':
            depth -= 1
        elif c == ':' and depth == 0:
            return True
        i += 1
    return False


def unwrapped(path: Path) -> list[Literal]:
    src = path.read_text()
    lines = src.split('\n')
    found = []
    for lit in swift_literals(src):
        if _wrapped(src, lit):
            continue
        line = lines[lit.line - 1]
        if KEEP in line or re.match(r'\s*(NSLog|print\(|os_log|logger\.|Logger\()', line):
            continue
        before = src[src.rfind('\n', 0, lit.start) + 1:lit.start]
        if re.match(r'\s*case\b', line) and not _after_case_label(before):
            continue  # the pattern a switch matches, not a text it shows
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


# ---------------------------------------------------------------- the setup window

SETUP_MODEL = PACKAGING / 'SetupModel.swift'
# What the first-start window shows (setup-runner forwards these lines; SetupModel.swift `setupText`).
SETUP_SCRIPT = ROOT / 'scripts' / 'mac-setup.sh'
SETUP_RUST = [ROOT / 'host' / 'crates' / 'setup' / 'src' / 'prepare_models.rs',
              ROOT / 'host' / 'crates' / 'engine' / 'src' / 'pull.rs',
              ROOT / 'host' / 'crates' / 'engine' / 'src' / 'downloads.rs']
_SETUP_ITALIAN = re.compile(r'[àèéìòù«»]|\b(il|la|le|di|che|non|per|un|una|con|questo|questa|premi|scarico|carico|'
                            r'pronto|pronti|preparo|controllo|avvio|aspetto|sistemo|ricerca|chat|scaricato|caricato|installato|aggiorno|'
                            r'memoria|modelli|motore|servizi|pacchetto|manca|richiede)\b', re.I)


def _rust_literals(src: str) -> list[tuple[int, str]]:
    """(line, text) of the string literals of a Rust file's product code, `{…}` written as %@."""
    src = src.split('#[cfg(test)]')[0]
    out = []
    for m in re.finditer(r'(?<![\w#])"((?:[^"\\]|\\.)*)"', src):
        if src[src.rfind('\n', 0, m.start()):m.start()].lstrip().startswith('//'):
            continue
        text = re.sub(r'\\\n\s*', '', m.group(1)).replace('\\"', '"').replace('\\n', '\n')
        text = re.sub(r'\{[^{}]*\}', '%@', text)
        out.append((src.count('\n', 0, m.start()) + 1, text))
    return out


def setup_lines() -> list[tuple[str, str]]:
    """(where, line) of every Italian line the setup path can put in the setup window: the script's
    phases, failures and notes (the «Dettagli tecnici» log) and its JSON messages, prepare-models'
    reports and errors, the engine's download errors. A value is written %@."""
    out = []
    script = SETUP_SCRIPT.read_text()
    for n, line in enumerate(script.split('\n'), 1):
        code = line.split(' #')[0]
        for m in re.finditer(r'\b(?:phase \w+|failure|note) "((?:[^"\\]|\\.)*)"', code):
            text = m.group(1)
            for j in re.finditer(r'\\"(?:message|detail)\\":\\"((?:[^"\\]|\\.)*?)\\"', text):
                out.append((f'mac-setup.sh:{n}', j.group(1)))
            if text.startswith('EARENDEL_'):
                continue
            text = re.sub(r'\$\{?\w+\}?', '%@', text.replace('\\"', '"'))
            if _SETUP_ITALIAN.search(text):
                out.append((f'mac-setup.sh:{n}', text))
        for j in re.finditer(r'"(?:message|detail)":"([^"]*)"', code):
            out.append((f'mac-setup.sh:{n}', j.group(1)))
    for path in SETUP_RUST:
        for n, text in _rust_literals(path.read_text()):
            # A sentence: a capital or a value first; fragments (`contains("non entra")`) are not shown.
            if len(text) > 12 and ' ' in text and re.match(r'[A-ZÀ-Ù%]|il |l’|lo |ora |poi ', text) and re.search(r'[.…]$', text):
                out.append((f'{path.name}:{n}', text))
    return out


def setup_known() -> tuple[set[str], list[str]]:
    """The lines `setupText` translates whole (setupLine's cases) and its templates (setupPatterns)."""
    src = SETUP_MODEL.read_text()
    body = src[src.index('private func setupLine'):src.index('private let setupPatterns')]
    lines = {json.loads('"' + m + '"') for m in re.findall(r'case "((?:[^"\\]|\\.)*)":', body)}
    patterns = src[src.index('private let setupPatterns'):src.index('private func captures')]
    templates = [json.loads('"' + m + '"') for m in re.findall(r'^\s*\("((?:[^"\\]|\\.)*)",', patterns, re.M)]
    return lines, templates


def setup_translated(line: str, lines: set[str], templates: list[str]) -> bool:
    """Whether `setupText` gives this line in English: a known line, or a template it fits (each %@
    stands for a value such as «Arc Light»)."""
    sample = line.replace('%@', 'Arc Light')
    if sample in lines or line in lines:
        return True
    for template in templates:
        pattern = '^' + re.escape(template).replace('%@', '(.+?)') + '$'
        if re.match(pattern, sample, re.S):
            return True
    return False


# ---------------------------------------------------------------- the table

def table(path: Path = TABLE) -> dict[str, str]:
    out = subprocess.run(['plutil', '-convert', 'json', '-o', '-', str(path)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


OFFERS = Path(__file__).resolve().parents[1] / 'host/crates/engine/src/offers.rs'
PRICES = Path(__file__).resolve().parents[1] / 'host/crates/engine/src/cloud/prices.rs'


def catalog_keys() -> list[str]:
    """The engine catalog's texts the app shows through `catalogText` (Settings › Models): each
    model's description, parameters and badges, written in Italian in offers.rs; and each cloud model's line
    in the verified price table, prices.rs (Settings › Cloud, CloudModels.swift)."""
    src = OFFERS.read_text()
    offer_texts = [json.loads('"' + m + '"') for m in re.findall(r'(?:about|params): "((?:[^"\\]|\\.)*)"', src)]
    badges = re.findall(r'badges\.push\("([^"]+)"\.into\(\)\)', src) + ['Contesto 256K pieno']
    prices = PRICES.read_text().split('#[cfg(test)]')[0]
    cloud = [json.loads('"' + m + '"') for m in re.findall(r'm\(\w, "[^"]*", "[^"]*", "((?:[^"\\]|\\.)*)"', prices)]
    return offer_texts + badges + list(dict.fromkeys(cloud))


def used_keys() -> dict[str, list[str]]:
    used: dict[str, list[str]] = {}
    for path in app_sources():
        for key in swift_keys(path):
            used.setdefault(key, []).append(path.name)
    for key in catalog_keys():
        used.setdefault(key, []).append(OFFERS.name)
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
