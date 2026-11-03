"""Helpers shared by the inventory parts (tests/live/inventory_parts/part_<letter>.py).

Each part keeps its own helpers in a section named for it. Everything here acts through the
suite's driver (ctx.d, livekit.Driver) and reads what the app wrote; in a dry run (ctx.d.dry) the
driver does nothing and every lookup comes back empty, so a check must still return a status.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request

import scenarios as sc
from livekit import KEY_A, KEY_DELETE, KEY_ESCAPE, KEY_RETURN, SUPPORT, TEST_PREFIX, Blocked, defaults_read


# --- G: final26 additions (Fornitori, Arc, Aiuto, Sviluppo, carta di conferma, presentazione) ---

SET = "Impostazioni"
WORK = sc.WORK
HELP = "Aiuto di Earendel"
KEY_COMMA, KEY_F, KEY_M, KEY_N, KEY_T, KEY_W, KEY_SLASH = 43, 3, 46, 45, 17, 13, 44
KEY_MINUS, KEY_DOWN = 27, 125


def g_ok(ctx, ok, evidence: str) -> tuple[str, str]:
    """PASS or FAIL with what was seen; a dry run has seen nothing, so it says so."""
    if ctx.d.dry:
        return "PASS", "dry run"
    return ("PASS" if ok else "FAIL"), evidence


def g_changed(ctx, now_ok, evidence: str) -> tuple[str, str]:
    """The row's control changed by design: CHANGED when the app does what the code says now
    (evidence names what it does and the file:line), FAIL when it does neither."""
    if ctx.d.dry:
        return "CHANGED", "dry run"
    return ("CHANGED" if now_ok else "FAIL"), evidence


def g_missing(blob: str, needles) -> list[str]:
    return [n for n in needles if n not in blob]


def g_short(text: str, n: int = 200) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def g_tree(ctx, window=SET, sheet=False, web=False, within=None) -> list[dict]:
    """The window's elements in order: role, title, desc, value (from `live tree`)."""
    out = []
    for line in ctx.d.tree(window=window, sheet=sheet, web=web, within=within).splitlines():
        m = re.match(r"\[[^\]]*\](?:\[sheet\])? *(\S+) · (.*?) · (.*?) · (.*)$", line)
        if m:
            out.append({"role": m.group(1), "title": m.group(2), "desc": m.group(3), "value": m.group(4)})
    return out


def g_blob(ctx, window=SET, sheet=False, web=False, within=None) -> str:
    """Every title, description and value of the window, as one text to search in."""
    rows = g_tree(ctx, window, sheet, web, within)
    return " ⏐ ".join(x for r in rows for x in (r["title"], r["desc"], r["value"]) if x)


def g_frames(ctx, window: str, role: str = "*", match: str = "*", web: bool = False) -> list[tuple[int, int, int, int, str]]:
    """(x, y, w, h, line) of the window's elements whose line contains `match` ("*": all)."""
    code, out = ctx.d.run("frames", "--window", window, *(["--web"] if web else []), quiet=True)
    rows = []
    for line in out.splitlines() if code == 0 else []:
        m = re.match(r"(-?\d+) (-?\d+) (\d+) (\d+)  (.*)$", line)
        if m and (match == "*" or match in m.group(5)) and (role == "*" or f" {role} · " in m.group(5)):
            rows.append((int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5)))
    return rows


def g_window_frame(ctx, window: str):
    """The window's own frame (its first line in `frames`), or None."""
    rows = g_frames(ctx, window, "AXWindow")
    return rows[0][:4] if rows else None


def g_crumb(ctx) -> str:
    return ctx.d.value("AXGroup", "=" + ctx.L("Percorso"), window=SET)


def g_settings(ctx, section: str | None = None, sub: str | None = None, item: str = "Impostazioni…") -> str:
    """Opens Impostazioni by a menu item of the Earendel menu, then the section and its page by
    their rows in the left column; returns the breadcrumb shown («Impostazioni › …»)."""
    ctx.open_settings(ctx.L(item))
    for name in [n for n in (section, sub) if n]:
        ctx.d.press("AXButton", "=" + ctx.L(name), window=SET, required=False)
        time.sleep(0.4)
    if section and not ctx.d.dry:
        want = " › ".join([ctx.L("Impostazioni"), ctx.L(section)] + ([ctx.L(sub)] if sub else []))
        if not ctx.d.wait(lambda: g_crumb(ctx).startswith(want), 5):
            raise Blocked(f"Impostazioni did not reach «{want}» (breadcrumb «{g_crumb(ctx)}»)")
        time.sleep(0.6)  # pages that ask the host (Fornitori, Arc) fill in a moment later
    return g_crumb(ctx)


def g_close_settings(ctx) -> None:
    if ctx.d.dry or SET in ctx.d.windows():
        ctx.d.press("AXButton", "=" + ctx.L("Chiudi le impostazioni"), window=SET, required=False)
        ctx.d.wait(lambda: SET not in ctx.d.windows(), 4)


def g_wait_text(ctx, needle: str, window=SET, timeout: float = 8, sheet=False, web=False) -> str:
    """Waits until `needle` is among the window's texts; returns the whole text then (or now)."""
    got = ctx.d.wait(lambda: (b := g_blob(ctx, window, sheet, web)) if needle in b else None, timeout)
    return got or g_blob(ctx, window, sheet, web)


def g_switch(ctx, label: str, window=SET) -> str | None:
    """A switch's value ("1" on, "0" off) by its row's title, None when not found."""
    rows = ctx.d.find("AXCheckBox", "=" + label, window=window, limit=1)
    return rows[0]["value"] if rows else None


def g_popup(ctx, label: str, window=SET) -> str:
    """The title a popup shows now, found by its row's title."""
    return ctx.d.value("AXPopUpButton", "=" + label, window=window)


def g_pick(ctx, label: str, item: str, window=SET) -> bool:
    """Opens the popup labelled `label` and picks the menu item `item` (exact title)."""
    ctx.d.press("AXPopUpButton", "=" + label, window=window, required=False)
    if not ctx.d.wait(lambda: ctx.d.find("AXMenuItem", "=" + item, window=window, limit=1), 4) and not ctx.d.dry:
        ctx.d.key(KEY_ESCAPE)
        return False
    ctx.d.press("AXMenuItem", "=" + item, window=window, required=False)
    time.sleep(0.6)
    return ctx.d.dry or g_popup(ctx, label, window) == item


def g_popup_items(ctx, label: str, window=SET) -> list[str]:
    """The items of the popup labelled `label` (it is opened and closed again with Escape)."""
    ctx.d.press("AXPopUpButton", "=" + label, window=window, required=False)
    rows = ctx.d.wait(lambda: ctx.d.find("AXMenuItem", "*", window=window), 4) or []
    ctx.d.key(KEY_ESCAPE)
    time.sleep(0.3)
    return [r["title"] for r in rows if r["title"]]


def g_json(name: str) -> dict:
    """A JSON file of Application Support/Earendel ({} when missing or unreadable)."""
    try:
        return json.loads((SUPPORT / name).read_text())
    except (OSError, ValueError):
        return {}


def g_engine(path: str):
    """The engine's own API on 127.0.0.1:11434 (`/api/ps`, `/api/tags`), None when it does not answer."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434" + path, timeout=3) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None


def g_downloading() -> list[str]:
    """Model files growing on disk now (a download running): names under models/ whose size moves."""
    roots = [p for p in (SUPPORT / "models").glob("**/*") if p.is_file()] if (SUPPORT / "models").exists() else []
    before = {p: p.stat().st_size for p in roots if p.suffix in ("", ".partial", ".gguf", ".tmp")}
    time.sleep(1.5)
    return [p.name for p, size in before.items() if p.exists() and p.stat().st_size != size]


def g_shortcut_rows(ctx) -> list[tuple[str, str]]:
    """Impostazioni › Scorciatoie as (command, keys shown), read in the page's order: each row's
    title is a static text and its keys the button that follows it."""
    rows, title = [], None
    for r in g_tree(ctx, SET):
        if r["role"] == "AXStaticText" and r["value"]:
            title = r["value"]
        elif r["role"] == "AXButton" and title and r["title"] and r["title"] not in ("Ripristina", "Togli"):
            if re.search(r"[⌘⌃⌥⇧]|Nessuna|Premi", r["title"]):
                rows.append((title, r["title"]))
                title = None
    return rows


def g_record_shortcut(ctx, command: str, code: int, mods: str) -> bool:
    """Impostazioni › Scorciatoie (open): presses the keys button of `command` (its row's title)
    and posts the new keys to the app, which records them."""
    keys = dict(g_shortcut_rows(ctx)).get(command)
    if not keys and not ctx.d.dry:
        raise Blocked(f"no shortcut row «{command}» in Impostazioni › Scorciatoie")
    ctx.d.press("AXButton", "=" + (keys or command), window=SET)
    time.sleep(0.4)
    ctx.d.key(code, mods)
    time.sleep(0.6)
    return True


def g_saved_shortcuts() -> str:
    return defaults_read("EarendelShortcuts") or ""


def g_terminal_tabs(ctx) -> list[str]:
    return [r["desc"] for r in ctx.d.find("AXRadioButton", "*", window=WORK, within="=" + ctx.L("Terminali"))]


def g_layout(ctx) -> str:
    """The layout the saved state matches (LayoutPresets.swift current): Semplice, Sviluppo,
    Concentrato, or «a mano»."""
    mode = defaults_read("EarendelViewMode") or ""
    hidden = defaults_read("EarendelSessionsHidden") == "1"
    panel = defaults_read("EarendelRightColumn") == "1"
    bottom = defaults_read("EarendelTerminalBottom") == "1"
    for name, want in (("Semplice", ("simple", False, False, False)), ("Sviluppo", ("advanced", False, True, True)),
                       ("Concentrato", ("simple", True, False, False))):
        if (mode or "simple", hidden, panel, bottom) == want:
            return name
    return f"a mano (mode={mode or '-'}, sessions hidden={hidden}, panel={panel}, terminal bottom={bottom})"


def g_choose_layout(ctx, name: str) -> bool:
    """Impostazioni › Aspetto › Finestra: presses the drawn tile of a layout."""
    g_settings(ctx, "Aspetto", "Finestra")
    ctx.d.press("AXRadioButton", "^" + ctx.L(name) + ":", window=SET, required=False)
    return bool(ctx.d.dry or ctx.d.wait(lambda: g_layout(ctx) == name, 4))


def g_test_session(ctx, label: str, new: bool = True) -> str:
    """A «[prova]» session with one short answer (a new one unless `new` is False: the session
    shown, empty, is used); returns its first message, the marker g_finish checks before it
    renames and deletes the session."""
    if new:
        ctx.new_session()
    turn = ctx.send(f"Rispondi soltanto con la parola: {label}.", timeout=180)
    if not ctx.shows_own_session(turn.question):
        raise Blocked("the shown chat is not the one just sent")
    return turn.question


def g_finish(ctx, marker: str, label: str) -> None:
    """Renames the shown test session «[prova] label run» and deletes it (scenarios.Ctx.finish_session:
    only when the page shows this run's message and the delete sheet names a «[prova]» session).
    A session not shown any more is left to the suite's final sweep."""
    ctx.work_window()
    ctx.finish_session(marker, label)


def g_context_pick(ctx, role: str, match: str, position: int, within: str | None = None) -> None:
    """Opens an element's right-click menu through accessibility (AXShowMenu) and chooses its
    `position`-th item with ↓ and Return (separators are skipped by the menu itself)."""
    ctx.d.act("showmenu", role, match, window=WORK, within=within)
    time.sleep(0.5)
    ctx.d.key(KEY_DOWN, "")
    for _ in range(position - 1):
        ctx.d.key(KEY_DOWN, "")
    ctx.d.key(KEY_RETURN)
    time.sleep(0.6)


def g_sheet_text(ctx, window=WORK) -> str:
    return " ".join(ctx.d.wait(lambda: ctx.d.texts(window=window, sheet=True), 5) or [])


def g_cancel_sheet(ctx, window=WORK) -> None:
    if not ctx.d.press("AXButton", "=" + ctx.L("Annulla"), window=window, sheet=True, required=False):
        ctx.d.key(KEY_ESCAPE)
    ctx.d.wait(lambda: not ctx.d.find("*", "*", window=window, sheet=True, limit=1), 4)


def g_alert_text(ctx) -> str:
    """The text of an app-modal alert (NSAlert.runModal: an untitled window of its own)."""
    return " ".join(ctx.d.wait(lambda: ctx.d.texts(window=""), 5) or [])


def g_alert_press(ctx, button: str) -> bool:
    """Presses a button of the app-modal alert, and only there."""
    return ctx.d.press("AXButton", "=" + button, window="", required=False)


def g_close_window(ctx, title: str) -> None:
    """Closes a secondary window (Aiuto, Agenti) with ⌘W once it is the app's key window."""
    if ctx.d.dry or title in ctx.d.windows():
        ctx.d.raise_window(title)
        ctx.d.key(KEY_W, "cmd")
        ctx.d.wait(lambda: title not in ctx.d.windows(), 4)


def g_show_terminal(ctx) -> None:
    """The terminals in view: Vista › Mostra il terminale when its tab bar is not shown."""
    ctx.work_window()
    if not ctx.d.dry and not g_terminal_tabs(ctx):
        ctx.d.menu("Mostra il terminale", bar="Vista")
        ctx.d.wait(lambda: g_terminal_tabs(ctx), 4)


def g_new_shell(ctx, show: bool = True) -> str:
    """Opens a shell with «Nuovo terminale» and returns its tab's name."""
    if show:
        g_show_terminal(ctx)
    before = g_terminal_tabs(ctx)
    ctx.d.press("AXButton", "=" + ctx.L("Nuovo terminale"), window=WORK)
    added = ctx.d.wait(lambda: [t for t in g_terminal_tabs(ctx) if t not in before], 8)
    if not added and not ctx.d.dry:
        raise Blocked("«Nuovo terminale» opened no tab")
    return (added or ["zsh"])[0]


def g_shell_run(ctx, command: str, pattern: str, timeout: float = 8) -> str:
    """Types `command` into the shown shell, Return, and returns the first output line matching
    `pattern` (a regular expression) that appears after it, or ""."""
    screen = lambda: ctx.d.value("AXTextArea", "=" + ctx.L("Terminale"), window=WORK)
    focus = lambda: ctx.d.focus("AXTextArea", "=" + ctx.L("Terminale"), window=WORK)
    ctx.enter(command, lambda: command in screen(), focus)
    ctx.d.key(KEY_RETURN)

    def found():
        text = screen()
        tail = text[text.rfind(command) + len(command):] if command in text else ""
        return next((m.group(1) if m.groups() else m.group(0) for line in tail.splitlines() for m in [re.search(pattern, line.strip())] if m), "")
    return ctx.d.wait(found, timeout) or ""


def g_close_shell(ctx, tab: str) -> None:
    """Ends a shell with «exit» when it is shown, then closes its tab."""
    if ctx.d.dry or not tab:
        return
    tabs = g_terminal_tabs(ctx)
    name = next((t for t in tabs if t.startswith(tab)), None)
    if not name:
        return
    ctx.d.press("AXRadioButton", "=" + name, window=WORK, within="=" + ctx.L("Terminali"), required=False)
    ctx.d.press("AXButton", "=" + ctx.L("Chiudi la tab"), window=WORK, within="=" + name, required=False)
    ctx.d.wait(lambda: not any(t.startswith(tab) for t in g_terminal_tabs(ctx)), 4)


def g_status_line(ctx) -> str:
    rows = ctx.d.find("AXStaticText", "v~Arc ", window=WORK, limit=3)
    return " · ".join(r["value"] for r in rows if r["value"].startswith("Arc "))


def g_clear_field(ctx) -> None:
    """Empties the focused text field: ⌘A, Delete."""
    ctx.d.key(KEY_A, "cmd")
    ctx.d.key(KEY_DELETE)


def g_onboarding(ctx) -> bool:
    """Opens la presentazione from Aiuto › Rivedi la presentazione; True once it shows."""
    ctx.work_window()
    ctx.d.menu(ctx.L("Rivedi la presentazione"), bar=ctx.L("Aiuto"))
    return bool(ctx.d.dry or ctx.d.wait(lambda: ctx.d.find("AXGroup", "=" + ctx.L("Presentazione di Arc"), window=WORK, limit=1), 6))


def g_onboarding_skip(ctx) -> bool:
    ctx.d.press("AXButton", "=" + ctx.L("Salta"), window=WORK, within="=" + ctx.L("Presentazione di Arc"), required=False)
    return bool(ctx.d.dry or ctx.d.wait(lambda: not ctx.d.find("AXGroup", "=" + ctx.L("Presentazione di Arc"), window=WORK, limit=1), 6))


def g_onboarding_step(ctx) -> str:
    """The step's header («Presentazione · 3 di 9», «Riepilogo»)."""
    rows = ctx.d.find("AXStaticText", "v~Presentazione ·", window=WORK, within="=" + ctx.L("Presentazione di Arc"), limit=1) or \
        ctx.d.find("AXStaticText", "v=" + ctx.L("Riepilogo"), window=WORK, within="=" + ctx.L("Presentazione di Arc"), limit=1)
    return rows[0]["value"] if rows else ""


def g_onboarding_continue(ctx, times: int = 1) -> str:
    for _ in range(times):
        before = g_onboarding_step(ctx)
        ctx.d.press("AXButton", "=" + ctx.L("Continua"), window=WORK, within="=" + ctx.L("Presentazione di Arc"), required=False)
        ctx.d.wait(lambda: g_onboarding_step(ctx) != before, 4)
    return g_onboarding_step(ctx)


def g_prova(ctx, text: str) -> str:
    return f"{TEST_PREFIX} {text}"


