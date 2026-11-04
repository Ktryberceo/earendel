"""Helpers shared by the inventory parts (tests/live/inventory_parts/part_<letter>.py).

Each part keeps its helpers in a section of its own, named for the part: edit only yours (other
sessions write theirs in the same file)."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from livekit import (KEY_A, KEY_DELETE, KEY_ESCAPE, KEY_RETURN, SUPPORT, TEST_PREFIX, Blocked,  # noqa: E402
                     defaults_read)


# --- part B: pages and secondary windows (Agenti, Artefatti, Capacità, Routine, Memoria, ...) ---

B_WORK = "Earendel"
B_SETTINGS = "Impostazioni"
B_AGENTS = "Agenti"
B_PROJECTS = "Progetti · Earendel"
B_VERIFY = "Verifica Earendel"
B_DESKTOP = Path.home() / "Desktop"
B_TRASH = Path.home() / ".Trash"


class BCheck:
    """One row's verdict: every expectation seen or not, with what was read. Dry runs report the
    labels they would have checked and PASS (the driver did nothing)."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.seen: list[str] = []
        self.missed: list[str] = []
        self.notes: list[str] = []

    def ok(self, label: str, cond, detail: str = "") -> bool:
        good = bool(cond) or self.ctx.d.dry
        text = label + (f" [{b_short(detail, 140)}]" if detail else "")
        (self.seen if good else self.missed).append(text)
        return good

    def note(self, text: str) -> None:
        self.notes.append(text)

    def done(self, changed: str = "") -> tuple[str, str]:
        tail = (" · notes: " + "; ".join(self.notes)) if self.notes else ""
        if self.ctx.d.dry:
            return "PASS", f"dry run: {len(self.seen) + len(self.missed)} checks" + (" (would be CHANGED)" if changed else "")
        if self.missed:
            return "FAIL", "NOT: " + "; ".join(self.missed) + " · seen: " + "; ".join(self.seen) + tail
        if changed:
            return "CHANGED", changed + " · seen: " + "; ".join(self.seen) + tail
        return "PASS", "; ".join(self.seen) + tail


def b_short(text: str, n: int = 200) -> str:
    return " ".join(str(text).split())[:n]


def b_need(ctx, cond, why: str):
    """Blocked unless `cond` (a dry run goes on): the app could not be driven to the row's state."""
    if not cond and not ctx.d.dry:
        raise Blocked(why)
    return cond


def b_text(ctx, window=B_WORK, within=None, sheet=False) -> str:
    """Every static text of a native window (no web area), joined: what a person reads there."""
    return " ⏎ ".join(ctx.d.texts(window=window, within=within, sheet=sheet))


def b_labels(ctx, window=B_WORK, role="*", within=None, sheet=False, limit=400) -> list[dict]:
    return ctx.d.find(role, "*", window=window, within=within, sheet=sheet, limit=limit)


def b_reads(ctx, needle: str, window=B_WORK, within=None, sheet=False) -> bool:
    """`needle` shown in that window: a static text's value, or an element's title or description."""
    return needle in b_text(ctx, window, within, sheet) or \
        bool(ctx.d.find("*", "~" + needle, window=window, within=within, sheet=sheet, limit=1))


def b_wait_reads(ctx, needle: str, timeout: float = 6, **kw) -> bool:
    return bool(ctx.d.wait(lambda: b_reads(ctx, needle, **kw), timeout))


def b_first(rows: list[dict], key: str = "desc", default: str = "") -> str:
    return (rows[0].get(key) or rows[0].get("title") or default) if rows else default


def b_window_close(ctx, title: str) -> bool:
    """The window's red close button (AXCloseButton: an untitled button described «chiudi…» /
    «close…»), else ⌘W to the pid; true once the window is gone."""
    d = ctx.d
    close = next((r for r in d.find("AXButton", "*", window=title, limit=40)
                  if not r.get("title") and r.get("desc", "").lower().startswith(("chiud", "close"))), None)
    if close:
        d.press("AXButton", "=" + close["desc"], window=title, required=False)
    else:
        d.raise_window(title)
        d.key(13, "cmd")  # ⌘W
    return bool(d.wait(lambda: title not in d.windows(), 5)) or d.dry


# Each page's own line, so a sidebar row of the same name never counts as the page being shown.
B_PAGE_LINES = {
    "Artefatti": "Quello che Arc ha consegnato nelle tue sessioni",
    "Capacità": "Cosa può fare Arc su questo Mac",
    "Routine": "Richieste salvate che Arc ripete da solo",
    "Memoria": "Memoria: cosa Arc sa di te",
    "Attività di Arc": "Cosa ha fatto Arc in tutte le sessioni",
    "Connettori": "I servizi da cui Arc può leggere",
}


def b_page_shown(ctx, row: str) -> bool:
    return ctx.L(B_PAGE_LINES[row])[:30] in b_text(ctx)


def b_page(ctx, row: str, heading: str | None = None, timeout: float = 8) -> bool:
    """Clicks a sidebar row (Artefatti, Capacità, Routine, Memoria, Attività di Arc, Connettori)
    and waits for its page's own intro line among the work window's static texts."""
    ctx.work_window()
    ctx.d.press("AXButton", "=" + ctx.L(row), window=B_WORK)
    return bool(ctx.d.wait(lambda: b_page_shown(ctx, row), timeout))


def b_back(ctx, row: str | None = None) -> bool:
    """«Torna alla conversazione» on the page shown; true once pressed (and, with `row`, once that
    page's own line is gone). Each matching button is tried in turn: on 2026-11-04 the first match
    was not the shown page's (B-060, B-073), while the same press hid Capacità (B-026)."""
    d = ctx.d
    match = "=" + ctx.L("Torna alla conversazione")
    count = max(1, len(d.find("AXButton", match, window=B_WORK, limit=8)))
    for nth in range(1, count + 1):
        pressed = d.act("press", "AXButton", match, window=B_WORK, nth=nth, required=False)
        if row is None:
            if pressed:
                return True
            continue
        if d.wait(lambda: not b_page_shown(ctx, row), 3) or d.dry:
            return True
    return False


def b_leave_page(ctx) -> None:
    """Back to the chat from whatever page: its own button, else the shown session's sidebar row."""
    if not b_back(ctx) and not ctx.d.dry:
        tab = ctx.selected_tab()
        if tab:
            ctx.d.press("AXButton", "=" + tab, window=B_WORK, required=False)


def b_settings(ctx, section: str, sub: str | None = None) -> str:
    """Opens Impostazioni at section › sub through its sidebar and returns the window title."""
    W = ctx.open_settings(ctx.L("Impostazioni…"))
    ctx.d.press("AXButton", "=" + ctx.L(section), window=W, required=False)
    if sub:
        ctx.d.press("AXButton", "=" + ctx.L(sub), window=W, required=False)
    want = " › ".join([ctx.L("Impostazioni"), ctx.L(section)] + ([ctx.L(sub)] if sub else []))
    ctx.d.wait(lambda: ctx.d.value("AXGroup", "=" + ctx.L("Percorso"), window=W) == want, 4)
    return W


def b_close_settings(ctx) -> None:
    ctx.d.press("AXButton", "=" + ctx.L("Chiudi le impostazioni"), window=ctx.L("Impostazioni"), required=False)


def b_type(ctx, role: str, match: str, text: str, window=B_WORK, clear: bool = True, sheet=False) -> bool:
    """Keyboard focus on a native field, its text selected and replaced by `text` typed as keys;
    true once the field's value holds it (AXValue set as a fallback, noted by the caller)."""
    d = ctx.d
    d.focus(role, match, window=window, sheet=sheet, required=False)
    if clear:
        d.key(KEY_A, "cmd")
        d.key(KEY_DELETE)
    if text:
        d.type(text)
    got = lambda: text[:40] in d.value(role, match, window=window, sheet=sheet) if text else \
        d.value(role, match, window=window, sheet=sheet) == ""
    if d.wait(got, 3):
        return True
    return bool(d.set(role, match, text, window=window, sheet=sheet, required=False) and d.wait(got, 2))


def b_menu_items(ctx, popup_match: str, window=B_WORK, sheet=False) -> list[str]:
    """The titles of a native pop-up's menu, read while it is open (pressed twice if the first
    read finds nothing: on 2026-11-04 the menu was sometimes not there yet, B-037…B-057)."""
    d = ctx.d
    for _ in range(2):
        d.press("AXPopUpButton", popup_match, window=window, sheet=sheet, required=False)
        items = d.wait(lambda: [r["title"] for r in d.find("AXMenuItem", "*", window=window, limit=80) if r.get("title")]
                       or [r["title"] for r in d.find("AXMenuItem", "*", limit=80) if r.get("title")], 6) or []
        d.key(KEY_ESCAPE)
        if items:
            return items
        time.sleep(0.5)
    return []


def b_choose(ctx, popup_match: str, item: str, window=B_WORK, sheet=False) -> bool:
    """Opens a native pop-up button and picks a menu item by its exact title; true once the
    pop-up shows it (its action has run)."""
    d = ctx.d
    d.press("AXPopUpButton", popup_match, window=window, sheet=sheet, required=False)
    d.wait(lambda: d.find("AXMenuItem", "=" + item, window=window, limit=1) or d.find("AXMenuItem", "=" + item, limit=1), 6)
    if not (d.press("AXMenuItem", "=" + item, window=window, required=False) or d.press("AXMenuItem", "=" + item, required=False)):
        d.key(KEY_ESCAPE)
        return False
    return bool(d.wait(lambda: b_popup_value(ctx, popup_match, window, sheet) == item, 4)) or d.dry


def b_popup_value(ctx, popup_match: str, window=B_WORK, sheet=False) -> str:
    rows = ctx.d.find("AXPopUpButton", popup_match, window=window, sheet=sheet, limit=1)
    return rows[0].get("value", "") if rows else ""


def b_front_app(ctx) -> str:
    """The process name of the app in front (the driver's `frontmost` pid, then ps): to see that
    an action brought another app forward. lsappinfo answered «[ NULL ]» on 2026-11-04 (B-015/016)."""
    if ctx.d.dry:
        return ""
    pid = ctx.d.run("frontmost", pid=False, quiet=True)[1].strip()
    if not pid.isdigit():
        return ""
    out = subprocess.run(["ps", "-p", pid, "-o", "comm="], capture_output=True, text=True).stdout.strip()
    return Path(out).name if out else ""


def b_choose_in_panel(ctx, path: Path, button: str, window: str | None = None, timeout: float = 8) -> bool:
    """An open panel, as a sheet on `window` or a window of its own (NSOpenPanel.begin): ⌘⇧G, the
    path, Return, then its button; true once the panel is gone."""
    d = ctx.d
    where = lambda: next((r for r in d.find("AXButton", "=" + button, limit=4)
                          if window is None or r.get("window") != window or r.get("sheet") == "1"), None)
    found = d.wait(where, timeout)
    if not found:
        return False
    d.key(5, "cmd,shift")
    time.sleep(0.8)
    d.type(str(path))
    d.key(KEY_RETURN)
    time.sleep(1.0)
    d.press("AXButton", "=" + button, window=found["window"], sheet=found.get("sheet") == "1", required=False)
    return bool(d.wait(lambda: not where(), 6))


def b_to_trash(path: Path) -> str:
    """Moves a file this run made to the Trash (never deletes): AGENTS.md §7.7."""
    if not path.exists():
        return "nothing to move"
    target = B_TRASH / f"{path.name}.{int(time.time())}"
    shutil.move(str(path), target)
    return f"moved to the Trash as {target.name}"


def b_log_since(seconds: int, grep: str) -> list[str]:
    """Earendel's unified-log lines of the last seconds that contain `grep` (NSLog of the app)."""
    p = subprocess.run(["log", "show", "--style", "compact", "--last", f"{seconds}s", "--predicate",
                        'process == "Earendel"'], capture_output=True, text=True, timeout=60)
    return [l for l in p.stdout.splitlines() if grep in l]


def b_memory_file() -> Path | None:
    files = sorted((SUPPORT / "memory").glob("*.json"))
    return files[0] if files else None


def b_memory_entries() -> list[dict]:
    f = b_memory_file()
    try:
        return json.loads(f.read_text()).get("entries", []) if f else []
    except (OSError, ValueError):
        return []


def b_routine_files() -> list[Path]:
    return sorted((SUPPORT / "Projects").glob("*/*/.earendel/routines.json"))


def b_routine_names() -> dict[str, Path]:
    out = {}
    for f in b_routine_files():
        try:
            for r in json.loads(f.read_text()).get("routines", []):
                out[r.get("name", "")] = f
        except (OSError, ValueError):
            continue
    return out


def b_dev_settings() -> dict:
    try:
        return json.loads((SUPPORT / "developer-settings.json").read_text())
    except (OSError, ValueError):
        return {}


def b_defaults(key: str) -> str | None:
    return defaults_read(key)


def b_test_name(ctx, what: str) -> str:
    return f"{TEST_PREFIX} {what} {ctx.run_id}"


def b_escape(ctx, times: int = 1) -> None:
    for _ in range(times):
        ctx.d.key(KEY_ESCAPE)


def b_return(ctx) -> None:
    ctx.d.key(KEY_RETURN)


def b_app_windows(ctx) -> dict[str, list[str]]:
    """Every GUI app's on-screen windows (the driver's `cgwindows` per pid): name → window titles
    («?» when macOS hides the title). To see that an action opened a window in another app even
    when macOS does not bring that app to the front (cooperative activation, B-016 on 2026-11-04)."""
    if ctx.d.dry:
        return {}
    out = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True).stdout
    apps: dict[str, list[str]] = {}
    for line in out.splitlines():
        pid, _, comm = line.strip().partition(" ")
        if ".app/Contents/MacOS/" not in comm or not pid.isdigit():
            continue
        code, rows = ctx.d.run("cgwindows", pid, pid=False, quiet=True)
        titles = [(l.split("\t") + ["", ""])[1] or "?" for l in rows.splitlines() if l.endswith("onscreen=true")] if code == 0 else []
        if titles:
            apps.setdefault(Path(comm.split(".app/")[0]).name, []).extend(titles)
    return apps


def b_new_windows(before: dict[str, list[str]], after: dict[str, list[str]], skip: str = "Earendel") -> list[str]:
    """«App: title» for windows `after` has beyond `before` (by count per title), other apps only."""
    new = []
    for app, titles in after.items():
        if app == skip:
            continue
        rest = list(before.get(app, []))
        for t in titles:
            if t in rest:
                rest.remove(t)
            else:
                new.append(f"{app}: {t}")
    return new
