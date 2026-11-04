"""Helpers shared by the inventory parts (tests/live/inventory.py). Each part keeps its own section;
other sessions add theirs, so a section never reaches into another's names."""
from __future__ import annotations

import json
import plistlib
import subprocess
import time
from pathlib import Path

from livekit import (BUNDLE, KEY_A, KEY_DELETE, KEY_ESCAPE, KEY_G, KEY_RETURN, KEY_TAB, SUPPORT, Blocked,
                     defaults_read)


# === Part D: Impostazioni, page by page (part_d.py) ==============================================
# Each check opens Impostazioni through the menu, walks the sidebar to the page, changes a control
# through accessibility and reads the effect where the app keeps it (UserDefaults of
# com.formray.earendel, arc-settings.json, cloud.json, developer-settings.json), then puts the
# original back and reads that too. A dry run only records the driver's actions.

D_KEYS = {"comma": 43, "f": 3, "k": 40, "n": 45, "c": 8, "w": 13, "d": 2, "space": 49,
          "equal": 24, "minus": 27, "zero": 29}
# Keys that change on their own while the app runs: never a difference made by a check.
D_VOLATILE = ("NS", "settingsLastSection", "EarendelSidebarWidth", "EarendelPanelWidth", "SU", "Apple",
              "EarendelLastSeen", "EarendelSeen", "WebKit", "com.apple")


class DRun:
    """One row's verdict: checks that must hold, notes, and why the row no longer matches the app.
    FAIL beats CHANGED beats PASS; a dry run passes with the number of driver actions."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.fails: list[str] = []
        self.notes: list[str] = []
        self.change: list[str] = []
        self.start = len(ctx.d.trace)

    @property
    def dry(self) -> bool:
        return self.ctx.d.dry

    def ok(self, label: str, cond, detail: str = "") -> bool:
        if self.dry:
            return True
        line = f"{label}" + (f" ({detail})" if detail else "")
        (self.notes if cond else self.fails).append(("ok: " if cond else "NO: ") + line)
        return bool(cond)

    def note(self, text: str) -> None:
        self.notes.append(text)

    def changed(self, text, file: str | None = None, needle: str | None = None) -> None:
        """Why the row no longer matches the app. With `file` and `needle` (or `text` given as such a
        triple) the reason cites the source line that makes it so by design, found at run time; a
        reason whose line is gone is a FAIL, never a CHANGED (second night pass 2026-11-04: cited
        lines had drifted and D-001 named a size the app no longer has)."""
        if isinstance(text, tuple):
            text, file, needle = text
        if file is None:
            self.change.append(text)
            return
        at = d_source_line(file, needle)
        if at:
            self.change.append(f"{text} ({at})")
        else:
            self.fails.append(f"NO: the design reason is gone from {file} («{needle}»): {text}")

    def verdict(self) -> tuple[str, str]:
        if self.dry:
            return "PASS", f"dry run: {len(self.ctx.d.trace) - self.start} driver actions"
        if self.fails:
            return "FAIL", "; ".join(self.fails + self.notes)
        if self.change:
            return "CHANGED", "; ".join(self.change + self.notes)
        return "PASS", "; ".join(self.notes)


def d_settings_window(ctx) -> str:
    return ctx.L("Impostazioni")


def d_open(ctx, section: str | None = None, sub: str | None = None) -> str:
    """Impostazioni open (menu «Impostazioni…» when it is not), on `section` › `sub` when given."""
    W = d_settings_window(ctx)
    d_close_panels(ctx)
    if ctx.d.dry or W not in ctx.d.windows():
        ctx.open_settings(ctx.L("Impostazioni…"))
    else:
        ctx.d.raise_window(W)
    if section:
        d_goto(ctx, section, sub)
    return W


def d_crumb(ctx) -> str:
    return ctx.d.value("AXGroup", "=" + ctx.L("Percorso"), window=d_settings_window(ctx))


def d_crumb_for(ctx, *parts: str) -> str:
    return " › ".join([ctx.L("Impostazioni")] + [ctx.L(p) for p in parts])


def d_at(ctx, *parts: str, timeout: float = 4) -> bool:
    want = d_crumb_for(ctx, *parts)
    return bool(ctx.d.wait(lambda: d_crumb(ctx) == want, timeout))


def d_goto(ctx, section: str, sub: str | None = None) -> None:
    """The sidebar's section, then its subsection. A name may be both (Aspetto › Chat and the
    section Chat): the n-th match is tried until the breadcrumb starts with the section."""
    d, W = ctx.d, d_settings_window(ctx)
    d_clear_search(ctx)
    prefix = d_crumb_for(ctx, section)
    for nth in (1, 2, 3):
        d.press("AXButton", "=" + ctx.L(section), window=W, nth=nth, required=False)
        if d.dry or d.wait(lambda: d_crumb(ctx).startswith(prefix), 3):
            break
    else:
        raise Blocked(f"the sidebar did not open {section} (breadcrumb «{d_crumb(ctx)}»)")
    if sub:
        want = d_crumb_for(ctx, section, sub)
        for nth in (1, 2, 3):
            d.press("AXButton", "=" + ctx.L(sub), window=W, nth=nth, required=False)
            if d.dry or d.wait(lambda: d_crumb(ctx) == want, 3):
                return
        raise Blocked(f"the sidebar did not open {section} › {sub} (breadcrumb «{d_crumb(ctx)}»)")


def d_close(ctx) -> None:
    W = d_settings_window(ctx)
    ctx.d.press("AXButton", "=" + ctx.L("Chiudi le impostazioni"), window=W, required=False)


def d_texts(ctx, window: str | None = None, sheet: bool = False) -> list[str]:
    return ctx.d.texts(window=window or d_settings_window(ctx), sheet=sheet)


def d_shows(ctx, text: str, timeout: float = 3, window: str | None = None, sheet: bool = False) -> str:
    """The first line of the window (or its sheet) holding `text`, "" when none shows in time."""
    def hit():
        return next((l for l in d_texts(ctx, window, sheet) if text in l), "")
    return ctx.d.wait(hit, timeout) or ""


def d_search_field(ctx) -> str:
    return "=" + ctx.L("Cerca (⌘F)")


def d_clear_search(ctx) -> None:
    d, W = ctx.d, d_settings_window(ctx)
    if d.dry or d.value("AXTextField", d_search_field(ctx), window=W):
        d.press("AXButton", "=" + ctx.L("Cancella la ricerca"), window=W, required=False)


def d_search(ctx, text: str) -> None:
    d, W = ctx.d, d_settings_window(ctx)
    d.focus("AXTextField", d_search_field(ctx), window=W)
    d.key(KEY_A, "cmd")
    d.type(text)
    time.sleep(0.5)


# Controls of the pages (SettingsKit: the row's title is its control's accessibility label).

def d_popup(ctx, title: str) -> str:
    return ctx.d.value("AXPopUpButton", "=" + ctx.L(title), window=d_settings_window(ctx))


def d_choose(ctx, title: str, item: str, match: str | None = None) -> bool:
    """Opens the menu of the row `title` and picks `item` (already in the app's language): AXPress
    on the item, then, when the value did not follow, once more with a real click on it
    (--foreground). Night run 2026-11-04: a put-back that AXPress alone left undone (D-042)."""
    d, W = ctx.d, d_settings_window(ctx)
    popup = match or "=" + ctx.L(title)
    chosen = lambda: d.value("AXPopUpButton", popup, window=W) == item
    for attempt in (1, 2):
        d.press("AXPopUpButton", popup, window=W)
        if not d.wait(lambda: d.find("AXMenuItem", "=" + item, window=W, limit=1), 3) and not d.dry:
            d.key(KEY_ESCAPE)
            continue
        if attempt == 2 and d.foreground:
            d.click_element("AXMenuItem", "=" + item, window=W) or d.press("AXMenuItem", "=" + item, window=W, required=False)
        else:
            d.press("AXMenuItem", "=" + item, window=W, required=False)
        if d.dry or d.wait(chosen, 3):
            return True
        d.key(KEY_ESCAPE)
    return False


def d_switch(ctx, title: str, **kw) -> str:
    """"1" on, "0" off, "" when not found."""
    return ctx.d.value("AXCheckBox", "=" + title, window=kw.pop("window", d_settings_window(ctx)), **kw)


def d_flip(ctx, title: str, **kw) -> str:
    """Presses the switch and returns its new value."""
    d = ctx.d
    window = kw.pop("window", d_settings_window(ctx))
    before = d_switch(ctx, title, window=window, **kw)
    d.press("AXCheckBox", "=" + title, window=window, **kw)
    return d.wait(lambda: (lambda v: v if v and v != before else "")(d_switch(ctx, title, window=window, **kw)), 3) or ""


def _pill_where(ctx, label: str, row: str | None) -> dict:
    """Where the row's pill `label` is: inside the control labelled `row` (the row's title) when it
    holds it. The other pages' pills stay in the accessibility tree while hidden, so a bare
    «=Stretta» was Interlinea's on Aspetto › Chat (night run 2026-11-04, D-047)."""
    W = d_settings_window(ctx)
    if row and ctx.d.find("AXRadioButton", "=" + label, window=W, within="=" + row, limit=1):
        return {"window": W, "within": "=" + row}
    return {"window": W}


def d_pill(ctx, labels: list[str], row: str | None = None) -> str:
    """The chosen one of a row of pills (a segmented control: one AXRadioButton per label)."""
    for label in labels:
        rows = ctx.d.find("AXRadioButton", "=" + label, limit=1, **_pill_where(ctx, label, row))
        if rows and rows[0].get("value") == "1":
            return label
    return ""


def d_pick(ctx, label: str, labels: list[str], row: str | None = None) -> bool:
    d = ctx.d
    d.press("AXRadioButton", "=" + label, **_pill_where(ctx, label, row))
    return bool(d.dry or d.wait(lambda: d_pill(ctx, labels, row) == label, 3))


def d_fill(ctx, role: str, match: str, text: str, end: int | None = KEY_TAB, window: str | None = None) -> None:
    """Types `text` over the field's content (focus, ⌘A, the text; ⌫ for none), then `end`."""
    d = ctx.d
    d.focus(role, match, window=window or d_settings_window(ctx))
    d.key(KEY_A, "cmd")
    if text:
        d.type(text)
    else:
        d.key(KEY_DELETE)
    if end is not None:
        d.key(end)
    time.sleep(0.4)


D_PAGES_WINDOWS = ("Impostazioni", "Earendel", "Progetti · Earendel")


def d_press_opening(ctx, role: str, match: str, **where) -> bool:
    """Presses a control whose action opens an app-modal alert (NSAlert.runModal). AXPress first:
    it does not return until the alert is answered, so it fails with -25204 although it worked
    (first night run 2026-11-04), but it reaches a control scrolled out of sight, where a real
    click lands on whatever is drawn there instead (fourth pass: D-120's new memory entry, at the
    bottom of a long list, was never clicked). A real click only when no alert or sheet came up."""
    d = ctx.d
    window = where.get("window")
    before = d.windows()
    d.press(role, match, required=False, **where)
    came = lambda: len(d.windows()) > len(before) or (window and d.find("*", "*", window=window, sheet=True, limit=1))
    if d.dry or d.wait(came, 3):
        return True
    if d.foreground:
        d.click_element(role, match, **where)
    return bool(d.wait(came, 3))


def _alert_button(ctx, title: str, window: str | None) -> int:
    """The global nth (from 1) of an alert's button `title`: in a sheet of `window`, or in a window
    that is none of the app's pages (an alert's window has no title). 0 when none shows."""
    d, W = ctx.d, window or d_settings_window(ctx)
    pages = {ctx.L(x) for x in D_PAGES_WINDOWS} | set(D_PAGES_WINDOWS)
    for i, row in enumerate(d.find("AXButton", "=" + title), start=1):
        if (row.get("sheet") == "1" and (window is None or row.get("window") == W)) or row.get("window") not in pages:
            return i
    return 0


def d_sheet_button(ctx, title: str, window: str | None = None, timeout: float = 4) -> bool:
    """Waits for a sheet of `window` or an alert holding the button `title` and presses it, never a
    page's own button of the same name (a memory row's «Elimina» is titled «Elimina» too)."""
    d = ctx.d
    nth = d.wait(lambda: _alert_button(ctx, title, window), timeout)
    if d.dry:
        return True
    if not nth:
        return False
    if d.foreground and d.click_element("AXButton", "=" + title, nth=nth):
        return True
    return d.press("AXButton", "=" + title, nth=nth, required=False)


def d_dialog_text(ctx, text: str, timeout: float = 4) -> str:
    """A line holding `text` in a sheet of Impostazioni or in any window of the app (an alert)."""
    d = ctx.d
    def hit():
        # An alert of runModal is a window without a title: «--window ""» does not reach it, the
        # all-windows listing does (second night pass 2026-11-04: D-107, D-120, D-123).
        lines = d.texts(window=d_settings_window(ctx), sheet=True) + d.texts()
        return next((l for l in lines if text in l), "")
    return d.wait(hit, timeout) or ""


def d_panel(ctx, path: Path, then: str | None = None, timeout: float = 6) -> bool:
    """In an open or save panel of the app: ⌘⇧G, the path, Return; then Return again (or presses
    `then`) to choose, open or save. True when the panel went away."""
    d = ctx.d
    before = set(d.windows())
    W = d_settings_window(ctx)
    shown = lambda: [w for w in d.windows() if w not in before] or d.find("*", "*", window=W, sheet=True, limit=1)
    d.wait(shown, timeout)
    time.sleep(0.6)
    d.key(KEY_G, "cmd,shift")
    time.sleep(0.8)
    d.type(str(path))
    d.key(KEY_RETURN)
    time.sleep(1.0)
    if then:
        if not d.press("AXButton", "=" + then, required=False):
            d.key(KEY_RETURN)
    else:
        d.key(KEY_RETURN)
    time.sleep(1.0)
    return bool(d.dry or d.wait(lambda: not d.find("AXButton", "=" + ctx.L("Annulla"), window=W, sheet=True, limit=1), 4))


def d_close_panels(ctx) -> None:
    """Annulla on every open or save panel the app shows as a window of its own («Apri», «Salva»):
    a panel left open keeps the keys of the next rows (night run 2026-11-04: D-026's chooser stayed
    open, then D-041's ⌘+ and D-089's ⌘⇧G went to it)."""
    d = ctx.d
    titles = {ctx.L("Apri"), "Apri", "Open", ctx.L("Salva"), "Salva", "Save"}
    for _ in range(5):
        open_ = [w for w in d.windows() if w in titles]
        if d.dry or not open_:
            return
        if not d.press("AXButton", "=" + ctx.L("Annulla"), window=open_[0], required=False) and \
                not d.press("AXButton", "=Cancel", window=open_[0], required=False):
            d.raise_window(open_[0])
            d.key(KEY_ESCAPE)
        time.sleep(0.6)


def d_cancel_panel(ctx) -> None:
    """Escape until no panel or sheet of Impostazioni is left."""
    d, W = ctx.d, d_settings_window(ctx)
    d_close_panels(ctx)
    for _ in range(3):
        if d.dry or not d.find("AXButton", "=" + ctx.L("Annulla"), window=W, sheet=True, limit=1):
            return
        if not d.press("AXButton", "=" + ctx.L("Annulla"), window=W, sheet=True, required=False):
            d.key(KEY_ESCAPE)
        time.sleep(0.6)


# Where the app keeps the choices.

def d_default(key: str) -> str | None:
    return defaults_read(key)


def d_prefs() -> dict:
    """The app's UserDefaults as a dict (`defaults export`), {} when unreadable."""
    p = subprocess.run(["defaults", "export", BUNDLE, "-"], capture_output=True)
    try:
        return plistlib.loads(p.stdout) if p.returncode == 0 else {}
    except Exception:
        return {}


def d_pref_diff(before: dict, after: dict) -> list[str]:
    """Keys whose value differs, leaving out what the app changes on its own."""
    keys = {k for k in set(before) | set(after) if not k.startswith(D_VOLATILE)}
    return sorted(k for k in keys if before.get(k) != after.get(k))


def d_json(name: str) -> dict:
    """A JSON file of Application Support/Earendel, {} when missing or damaged."""
    try:
        value = json.loads((SUPPORT / name).read_text())
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def d_store(kind: str, key: str):
    """One stored value: kind "defaults" (UserDefaults), "arc" (arc-settings.json), "cloud"
    (cloud.json, a dotted key such as "anthropic.enabled"), "dev" (developer-settings.json)."""
    if kind == "defaults":
        return d_default(key)
    value = d_json({"arc": "arc-settings.json", "cloud": "cloud.json", "dev": "developer-settings.json",
                    "connectors": "connectors.json"}[kind])
    for part in key.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def d_wait_store(ctx, kind: str, key: str, pred, timeout: float = 4):
    """Waits until pred(stored value) holds; returns the last value read."""
    last = [None]
    def check():
        last[0] = d_store(kind, key)
        return pred(last[0])
    ctx.d.wait(check, timeout)
    if not ctx.d.dry:
        last[0] = d_store(kind, key)
    return last[0]


def d_tiny_png(path: Path, rgb: tuple[int, int, int] = (110, 63, 127)) -> Path:
    """A 64×64 PNG of one colour, written without any library."""
    import struct
    import zlib
    w = h = 64
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


def d_dismiss(ctx) -> list[str]:
    """Answers «Annulla» to every alert or sheet still open and closes every file panel: what a row
    opened never outlives it, also when its press failed (night run 2026-11-04: D-107's «Installare
    il connettore di Blender?», D-118…D-120's «Eliminare questo ricordo?», D-123's «Faccio una
    copia.» and three «Apri» panels left the whole app modal for parts E and F). Never a confirm:
    only «Annulla». Returns what it closed."""
    d, closed = ctx.d, []
    if d.dry:
        return closed
    for _ in range(8):
        nth = _alert_button(ctx, ctx.L("Annulla"), None)
        if not nth:
            break
        rows = d.find("AXButton", "=" + ctx.L("Annulla"))
        closed.append(f"alert in «{rows[nth - 1].get('window', '')}»" if len(rows) >= nth else "alert")
        if not d.press("AXButton", "=" + ctx.L("Annulla"), nth=nth, required=False):
            d.key(KEY_ESCAPE)
        time.sleep(0.6)
    panels = [w for w in d.windows() if w in {ctx.L("Apri"), "Apri", "Open", ctx.L("Salva"), "Salva", "Save"}]
    d_close_panels(ctx)
    return closed + [f"panel «{w}»" for w in panels]


def d_press_row(ctx, row_title: str, button_title: str, window: str | None = None) -> bool:
    """Presses the button titled `button_title` of the row `row_title` (its accessibility label):
    a sidebar entry may carry the same words («Cartella di lavoro» is a subsection and the row of
    «Scegli…», second night pass 2026-11-04: D-089 pressed the sidebar)."""
    d, W = ctx.d, window or d_settings_window(ctx)
    rows = d.find("AXButton", "=" + row_title, window=W)
    nth = next((i for i, x in enumerate(rows, start=1) if x.get("title") == button_title), 0)
    if d.dry:
        return d.press("AXButton", "=" + row_title, window=W, required=False)
    return bool(nth) and d.press("AXButton", "=" + row_title, window=W, nth=nth, required=False)


D_PACKAGING = Path(__file__).resolve().parents[3] / "packaging"


def d_source_line(file: str, needle: str) -> str:
    """"File.swift:N" of the first line of packaging/File.swift holding `needle`, "" when none does."""
    try:
        for n, line in enumerate((D_PACKAGING / file).read_text().splitlines(), start=1):
            if needle in line:
                return f"{file}:{n}"
    except OSError:
        pass
    return ""
