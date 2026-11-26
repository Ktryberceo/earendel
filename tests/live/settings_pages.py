"""The settings pages and the menu items that open them, read from packaging/SettingsSections.swift.

The app's own source is the list: a page renamed there («Aiutanti» → «Sotto-agenti») is expected
here at once, without a second list to keep in step.
"""

from __future__ import annotations

import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "packaging" / "SettingsSections.swift"

# Menu entries that do more than open their page: a file export, Verifica's own window.
ACTING_ENTRIES = ("Esporta diagnostica", "Verifica Earendel")

_STRING = r'(?:L\()?"((?:[^"\\]|\\.)*)"\)?'


def _strings(text: str) -> list[str]:
    return [m.group(1) for m in re.finditer(_STRING, text)]


def _switch(source: str, var: str) -> str:
    """The body of `var <name>: … { switch self { … } }`."""
    start = source.index(f"var {var}:")
    end = source.index("\n    }\n", start)
    return source[start:end]


def pages(source: str | None = None) -> list[tuple[str, list[str]]]:
    """[(section title, subsections)] in the sidebar's order; one entry for an unpaged section."""
    source = source if source is not None else SOURCE.read_text()
    cases = _cases(source)
    titles = dict(re.findall(r'case \.(\w+): return ' + _STRING, _switch(source, "title")))
    subs = {c: _strings(body) for c, body in re.findall(r"case \.(\w+): return \[([^\]]*)\]", _switch(source, "subsections"))}
    arc = source[source.index("func arcSection"):]
    for case, title, body in re.findall(r'case \.(\w+): return ArcSectionInfo\(title: (?:L\()?"([^"]*)"\)?.*?subsections: \[([^\]]*)\]', arc, re.S):
        titles.setdefault(case, title)
        subs.setdefault(case, _strings(body))
    return [(titles[c], subs.get(c, [])) for c in cases]


def menu_pages(source: str | None = None) -> list[tuple[str, list[str]]]:
    """[(menu item, expected breadcrumb below Impostazioni)] for the app menu's entries."""
    source = source if source is not None else SOURCE.read_text()
    by_case = dict(zip(_cases(source), pages(source)))
    block = source[source.index("let settingsMenuEntries"):]
    block = block[:block.index("\n]")]
    out = []
    for m in re.finditer(r"SettingsMenuEntry\(italian: " + _STRING + r", english: [^,]+(?:\([^)]*\))?, section: \.(\w+)(?:, pane: (\d+))?\)", block):
        item, case, pane = m.group(1), m.group(2), int(m.group(3) or 0)
        if any(item.startswith(a) for a in ACTING_ENTRIES):
            continue
        title, subs = by_case[case]
        out.append((item, [title, subs[pane]] if len(subs) > 1 else [title]))
    return out


def _cases(source: str) -> list[str]:
    order = re.search(r"enum SettingsSection: String, CaseIterable \{\s*case ([^\n]+)", source).group(1)
    return [c.strip() for c in order.split(",")]
