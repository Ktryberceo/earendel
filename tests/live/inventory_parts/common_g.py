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
from pathlib import Path

import scenarios as sc
from livekit import ROOT as _ROOT
import sys as _sys
_sys.path.insert(0, str(_ROOT / 'scripts'))
import engine_address  # noqa: E402
from inventory_parts.common_cf import close_shell, open_shell, project_on, project_session, shell_type
from inventory_parts.common_cf import screen as cf_screen
from livekit import KEY_A, KEY_DELETE, KEY_ESCAPE, KEY_RETURN, SUPPORT, TEST_PREFIX, Blocked, defaults_read


# --- G: final26 additions (Fornitori, Arc, Aiuto, Sviluppo, carta di conferma, presentazione) ---

SET = "Impostazioni"
WORK = sc.WORK
HELP = "Aiuto di Earendel"
KEY_COMMA, KEY_F, KEY_M, KEY_N, KEY_T, KEY_W, KEY_SLASH = 43, 3, 46, 45, 17, 13, 44
KEY_MINUS, KEY_DOWN, KEY_J = 27, 125, 38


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
    """The window's elements in order: role, title, desc, value, help (from `live find --json`).
    Not `live tree`: a title with a line break (a menu row with its hint, display:block) split its
    line in two and the hint was lost (G-112, runs of 2026-11-04); values there stop at 300 chars."""
    out = []
    for r in ctx.d.find("*", "*", window=window, sheet=sheet, web=web, within=within):
        if sheet and r.get("sheet") != "1":
            continue
        out.append({k: " ".join(str(r.get(k, "")).split()) for k in ("role", "title", "desc", "value", "help")})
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
    # A search left in the field (the window keeps it between openings) lists results instead of
    # the sections: second run 2026-11-04, every row from G-045 stayed on «Fornitori › Account».
    if ctx.d.value("AXTextField", "=" + ctx.L("Cerca (⌘F)"), window=SET):
        ctx.d.focus("AXTextField", "=" + ctx.L("Cerca (⌘F)"), window=SET, required=False)
        g_clear_field(ctx)
        ctx.d.key(KEY_ESCAPE)
        ctx.d.wait(lambda: not ctx.d.value("AXTextField", "=" + ctx.L("Cerca (⌘F)"), window=SET), 3)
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


def g_blob_if(ctx, test, window=SET, sheet=False, web=False) -> str | None:
    """The window's text when test(text) holds, else None: the condition for ctx.d.wait."""
    blob = g_blob(ctx, window, sheet, web)
    return blob if test(blob) else None


def g_wait_text(ctx, needle: str, window=SET, timeout: float = 8, sheet=False, web=False) -> str:
    """Waits until `needle` is among the window's texts; returns the whole text then (or now)."""
    got = ctx.d.wait(lambda: g_blob_if(ctx, lambda b: needle in b, window, sheet, web), timeout)
    return got or g_blob(ctx, window, sheet, web)


def g_switch(ctx, label: str, window=SET) -> str | None:
    """A switch's value ("1" on, "0" off) by its row's title, None when not found."""
    rows = ctx.d.find("AXCheckBox", "=" + label, window=window, limit=1)
    return rows[0]["value"] if rows else None


def g_popup(ctx, label: str, window=SET) -> str:
    """The title a popup shows now, found by its row's title."""
    return ctx.d.value("AXPopUpButton", "=" + label, window=window)


def g_pick(ctx, label: str, item: str, window=SET, match: str | None = None) -> bool:
    """Opens the popup labelled `label` (or found by `match`) and picks the menu item `item`
    (exact title); the open menu's items are looked for in the window, then anywhere."""
    match = match or "=" + label
    ctx.d.press("AXPopUpButton", match, window=window, required=False)
    if not ctx.d.wait(lambda: _menu_rows(ctx, window, "=" + item), 6) and not ctx.d.dry:
        ctx.d.key(KEY_ESCAPE)
        return False
    if not ctx.d.press("AXMenuItem", "=" + item, window=window, required=False):
        ctx.d.press("AXMenuItem", "=" + item, required=False)
    time.sleep(0.6)
    return ctx.d.dry or ctx.d.value("AXPopUpButton", match, window=window) == item


def _menu_rows(ctx, window, match: str = "*") -> list[dict]:
    """The items of an open popup menu: in the window first, then wherever accessibility shows them."""
    return ctx.d.find("AXMenuItem", match, window=window, limit=80) or ctx.d.find("AXMenuItem", match, limit=80)


def g_popup_items(ctx, label: str, window=SET, match: str | None = None) -> list[str]:
    """The items of the popup labelled `label` (or found by `match`); opened, read, closed with
    Escape, and checked closed (no menu left open for the next row)."""
    ctx.d.press("AXPopUpButton", match or "=" + label, window=window, required=False)
    rows = ctx.d.wait(lambda: _menu_rows(ctx, window), 6) or []
    ctx.d.key(KEY_ESCAPE)
    if not ctx.d.wait(lambda: not _menu_rows(ctx, window), 3) and not ctx.d.dry:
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
    """The engine's own API (`/api/ps`, `/api/tags`) at its address, None when it does not answer."""
    try:
        with urllib.request.urlopen(engine_address.url() + path, timeout=3) as r:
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
    turn = g_send(ctx, f"Rispondi soltanto con la parola: {label}.", timeout=180)
    if not ctx.shows_own_session(turn.question):
        raise Blocked("the shown chat is not the one just sent")
    g_wait_chat_id(ctx)
    return turn.question


def g_composer_ready(ctx, timeout: float = 15) -> bool:
    """The chat's composer is on the page (a session just opened may not have it yet)."""
    return bool(ctx.d.dry or ctx.d.wait(lambda: ctx.d.find("*", "#chat-input", window=WORK, web=True, limit=1), timeout))


def g_composer_clear(ctx) -> None:
    ctx.d.focus("AXTextArea", "#chat-input", window=WORK, web=True, required=False)
    g_clear_field(ctx)


def g_type(ctx, text: str) -> str:
    """Types `text` into the composer: once; once more after Escape, the work window raised and
    the composer emptied (as parts B and C do); then by setting the composer's value through
    accessibility. When none arrives, the Blocked message says what held the screen (sheets, la
    presentazione, the front app, the focused composer) and pictures of the windows are saved:
    every chat row of part G failed this way on 2026-11-04 from 02:45, and F-068… with it."""
    landed = lambda: text[:30] in ctx.composer_text()
    g_composer_ready(ctx)
    try:
        return ctx.type_in_composer(text)
    except Blocked as first:
        ctx.d.key(KEY_ESCAPE)
        ctx.work_window()
        g_composer_ready(ctx)
        g_composer_clear(ctx)
        try:
            return ctx.type_in_composer(text) + " (second try)"
        except Blocked as second:
            g_composer_clear(ctx)
            ctx.d.set("AXTextArea", "#chat-input", text, window=WORK, web=True, required=False)
            if ctx.d.wait(landed, 3):
                return "set through accessibility (third try)"
            raise Blocked(f"the composer did not take the text three times ({first}; {second}); on screen: {g_screen_state(ctx)}")


def g_screen_state(ctx) -> str:
    """What may hold the keyboard: sheets, la presentazione, the front app, the composer's focus;
    pictures of Earendel's windows go to the run's folder."""
    sheets = [t[:60] for t in ctx.d.texts(window=WORK, sheet=True)][:3]
    onboarding = bool(ctx.d.find("AXGroup", "=" + ctx.L("Presentazione di Arc"), window=WORK, limit=1))
    focused = ctx.d.focused("AXTextArea", "#chat-input", window=WORK, web=True)
    shots = g_shot(ctx, "composer")
    return (f"windows {ctx.d.windows()}, sheet texts {sheets}, la presentazione open {onboarding}, "
            f"Earendel in front {ctx.d.frontmost()}, composer focused {focused}, composer «{g_short(ctx.composer_text(), 60)}», pictures {shots}")


def g_type_send(ctx, text: str):
    """Types `text` and sends it; returns the events mark the request is followed from."""
    how = g_type(ctx, text)
    since = ctx.events.mark()
    ctx.submit(text, since, how)
    return since


def g_send(ctx, question: str, timeout: float = 240) -> sc.Turn:
    """ctx.send, with g_type's second try when the composer did not take the text."""
    try:
        return ctx.send(question, timeout=timeout)
    except Blocked as first:
        if "did not arrive" not in str(first) and "reached neither" not in str(first):
            raise
        ctx.d.key(KEY_ESCAPE)
        ctx.work_window()
        g_composer_ready(ctx)
        g_composer_clear(ctx)
        return ctx.send(question, timeout=timeout)


def g_wait_chat_id(ctx, timeout: float = 60) -> bool:
    """«Rinomina la sessione…» is enabled only once the new chat has its id (EarendelWindow.swift:
    shownChat); right after the first answer it may still be off (part B, night run 2026-11-04)."""
    on = lambda: ctx.d.menu_items("Vista").get("Rinomina la sessione…")
    return bool(ctx.d.dry or ctx.d.wait(on, timeout, every=1))


def g_finish(ctx, marker: str, label: str) -> None:
    """Renames the shown test session «[prova] label run» and deletes it (scenarios.Ctx.finish_session:
    only when the page shows this run's message and the delete sheet names a «[prova]» session).
    A session not shown any more is left to the suite's final sweep."""
    ctx.d.key(KEY_ESCAPE)  # a menu or sheet a failed step left open goes first
    ctx.work_window()
    ctx.finish_session(marker, label)


def g_context_pick(ctx, role: str, match: str, position: int, within: str | None = None) -> None:
    """Opens an element's right-click menu through accessibility (AXShowMenu) and chooses its
    `position`-th item with ↓ and Return (separators are skipped by the menu itself)."""
    # AXShowMenu is refused by the sidebar rows and the tabs (-25206, run of 2026-11-04): a real
    # right click on the element in --foreground.
    if not ctx.d.act("showmenu", role, match, window=WORK, within=within, required=not ctx.d.foreground):
        if not ctx.d.right_click_element(role, match, window=WORK, within=within):
            raise Blocked(f"neither AXShowMenu nor a right click opened the menu of {match}")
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
    """Opens a shell with «Nuovo terminale» (common_cf.open_shell) and returns its tab's name."""
    if show:
        g_show_terminal(ctx)
    return open_shell(ctx)


def g_shell_run(ctx, command: str, pattern: str, timeout: float = 8) -> str:
    """Types `command` into the shown shell, Return, and returns the last match of `pattern` (a
    regular expression; its group when it has one) once one more match is on the screens than
    before. Every shell's screen is read (common_cf.screen: a hidden tab's screen comes first)."""
    found = lambda: list(re.finditer(pattern, cf_screen(ctx), re.M))
    before = len(found())
    shell_type(ctx, command)
    ctx.d.key(KEY_RETURN)
    got = ctx.d.wait(lambda: (m := found()) and len(m) > before and m, timeout)
    if not got:
        return ""
    last = got[-1]
    return last.group(1) if last.groups() else last.group(0)


def g_close_shell(ctx, tab: str) -> None:
    """Closes the shell's tab (common_cf.close_shell)."""
    if not ctx.d.dry and tab:
        close_shell(ctx, tab)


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




def g_zoom_back(ctx, scale: float) -> None:
    """Steps Vista › Ingrandisci / Rimpicciolisci until the interface scale is `scale` again."""
    now = lambda: float(defaults_read("EarendelInterfaceScale") or 100)
    for _ in range(8):
        if ctx.d.dry or now() == scale:
            return
        before = now()
        ctx.d.menu("Ingrandisci" if before < scale else "Rimpicciolisci", bar="Vista")
        ctx.d.wait(lambda: now() != before, 3)


def g_shot(ctx, name: str) -> list[str]:
    """Pictures of Earendel's own windows (screencapture -l) in the run's folder, for a person to
    judge what accessibility cannot (colours, shapes); returns the files' names."""
    path = ctx.run_dir / f"{ctx.result.name if ctx.result else 'G'}-{name}.png"
    ctx.d.screenshot(path)
    return sorted(p.name for p in ctx.run_dir.glob(f"{path.stem}-*.png"))


# The approval card (G-093…G-098): a test project's job asked to remove a file it just made.

def g_popup_set(ctx, section: str, sub: str, label: str, item: str) -> str:
    """Sets a popup of Impostazioni and returns the title it had (to put it back)."""
    g_settings(ctx, section, sub)
    before = g_popup(ctx, label)
    if before != item:
        g_pick(ctx, label, item)
    g_close_settings(ctx)
    return before


# Since 2026-11-05 Arc's approvals and questions are cards inside the chat page (packaging/chat-cards.js),
# never a native sheet: they are read and pressed in the chat's web content.
CARD_BUTTONS = ("Nega", "Consenti una volta", "Consenti sempre questo comando")


def g_card_shown(ctx) -> str:
    """The chat's text while an approval card is in it (its «Nega» button is there), else ""."""
    if not ctx.d.find("AXButton", "=Nega", window=WORK, web=True, limit=1):
        return ""
    text = " ".join(ctx.d.texts(window=WORK, web=True))
    return text if "Arc vuole" in text else ""


def g_native_card(ctx) -> bool:
    """The old native sheet asking for an approval: it must never come again."""
    return "Arc vuole" in " ".join(ctx.d.texts(window=WORK, sheet=True))


def g_card_buttons(ctx) -> list[str]:
    return [b for b in CARD_BUTTONS if ctx.d.find("AXButton", "=" + b, window=WORK, web=True, limit=1)]


def g_banner(ctx) -> str:
    """The line above the composer that leads to a card in another chat, else ""."""
    text = " ".join(ctx.d.texts(window=WORK, web=True))
    return text if "Arc aspetta una tua risposta" in text else ""


def g_closed_line(ctx, badge: str, timeout: float = 8) -> bool:
    """The line a closed card leaves in the chat («Negato», «Consentito una volta», «Tempo scaduto», …)."""
    return bool(ctx.d.dry or ctx.d.wait(lambda: ctx.d.find("*", "=" + badge, window=WORK, web=True, limit=1), timeout))


def g_approval_card(ctx, nonce: str, other_session: bool = False, timeout: float = 600) -> dict:
    """Shows the test project («[prova] progetto g», common_cf.project_session) and asks its job to
    make prova-NONCE.txt and remove it with rm: with «Solo rischiosi» the rm waits for a card.
    With other_session a new empty session is shown right after sending: then the card stays in
    its own chat and «banner» is the line above the other chat's composer. Returns {"since",
    "folder", "file", "session", "card" (its text), "buttons", "banner", "native", "tab"}."""
    state = project_session(ctx, "g")
    project_on(ctx, True)
    name = f"prova-{nonce}.txt"
    since = g_type_send(ctx, f"{TEST_PREFIX} Nel progetto crea il file vuoto {name} e poi cancellalo con il comando rm {name}.")
    if other_session:
        ctx.d.key(KEY_N, "cmd")
        banner = ctx.d.wait(lambda: g_banner(ctx), timeout, every=2) or ""
        return {"since": since, "folder": state["folder"], "file": str(Path(state["folder"]) / name), "session": state["session"],
                "card": "", "buttons": [], "banner": banner, "native": g_native_card(ctx), "tab": ctx.selected_tab()}
    card = ctx.d.wait(lambda: g_card_shown(ctx), timeout, every=2) or ""
    return {"since": since, "folder": state["folder"], "file": str(Path(state["folder"]) / name), "session": state["session"],
            "card": card, "buttons": g_card_buttons(ctx) if card else [], "banner": "", "native": g_native_card(ctx), "tab": ctx.selected_tab()}


def g_card_answer(ctx, button: str) -> bool:
    """Presses the chat card's button; True once the card has gone."""
    ctx.d.press("AXButton", "=" + button, window=WORK, web=True, required=False)
    return bool(ctx.d.dry or ctx.d.wait(lambda: not g_card_shown(ctx), 8))


def g_job_end(ctx, since, timeout: float = 900) -> sc.Turn:
    return sc.follow_request(ctx.events, since, timeout, ctx.d, ctx.claimed)


def g_tool_events(ctx, since) -> list[str]:
    """The host's «tool» events (tool, outcome) of the first request after `since` (events.jsonl)."""
    recs = ctx.events.records(since)
    rid = next((r.get("request_id") for r in recs if r.get("event") == "request"), None)
    return [f"{r.get('tool')}:{r.get('tool_outcome')}" for r in recs if r.get("event") == "tool" and r.get("request_id") == rid]
