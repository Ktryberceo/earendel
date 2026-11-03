"""Inventory part D (output/final26-inventario.md, D-001…D-130): Impostazioni page by page, the
search, Esporta / Importa / Ripristina, and the Earendel menu entries that open a page.

Every check changes a control on the real app through accessibility, reads the effect where the
app keeps it (UserDefaults, arc-settings.json, cloud.json, developer-settings.json, the page
itself), puts the original value back and reads that too. Rows that need a key, an account, a
microphone or Giuseppe's real data return NOT_RUN with the reason; rows whose control moved or
changed by design since final26 return CHANGED with what the app does now, after looking at it.
Files a check makes («[prova]» data, exports, test images) stay in the run's folder."""
from __future__ import annotations

import hashlib
import json
import shutil
import time

import settings_pages
from inventory import Row
from livekit import KEY_ESCAPE, KEY_RETURN, KEY_TAB, SUPPORT, TEST_PREFIX
from scenarios import WORK

from inventory_parts.common import (D_KEYS, DRun, d_at, d_cancel_panel, d_choose, d_close, d_crumb, d_crumb_for,
                                    d_default, d_dialog_text, d_fill, d_flip, d_goto, d_json, d_open, d_panel,
                                    d_pick, d_pill, d_popup, d_pref_diff, d_prefs, d_search, d_search_field,
                                    d_settings_window, d_sheet_button, d_shows, d_store, d_switch, d_tiny_png,
                                    d_wait_store)

SOURCE_CASES = settings_pages._cases(settings_pages.SOURCE.read_text())
PAGES = settings_pages.pages()
SECTION_TITLE = dict(zip(SOURCE_CASES, [title for title, _ in PAGES]))
AVATAR = SUPPORT / "avatar-person.png"


def not_run(reason: str):
    return lambda ctx: ("NOT_RUN", reason)


def _same(before, after) -> bool:
    return before == after


# --- generic round trips -------------------------------------------------------------------------

def popup_round(section, sub, title, candidates, kind, key, expect=None, note="", change="", match=None):
    """A menu row: pick the first candidate that differs from what it shows, read the store, pick
    the original again, read the store again."""
    def run(ctx):
        r, L = DRun(ctx), ctx.L
        d_open(ctx, section, sub)
        shown = lambda: ctx.d.value("AXPopUpButton", match, window=d_settings_window(ctx)) if match else d_popup(ctx, title)
        original = shown()
        stored = d_store(kind, key)
        r.ok(f"«{title}» shows a value", original, original)
        target = next((L(c) for c in candidates if L(c) != original), L(candidates[0]))
        try:
            r.ok(f"chose «{target}»", d_choose(ctx, title, target, match=match))
            want = (lambda v: v == expect) if expect is not None else (lambda v: v != stored)
            got = d_wait_store(ctx, kind, key, want)
            r.ok(f"{key} saved", want(got), f"{stored!r} → {got!r}")
        finally:
            if original:
                r.ok(f"put back «{original}»", d_choose(ctx, title, original, match=match), shown())
                back = d_wait_store(ctx, kind, key, lambda v: v == stored)
                r.ok(f"{key} back", _same(stored, back), f"{back!r}")
        if note:
            r.note(note)
        if change:
            r.changed(change)
        return r.verdict()
    return run


def switch_round(section, sub, title, kind, key, note="", change="", within=None, window=None):
    """An on/off row: flip, read the store, flip back, read it again."""
    def run(ctx):
        r, L = DRun(ctx), ctx.L
        d_open(ctx, section, sub)
        kw = {"within": within} if within else {}
        if window:
            kw["window"] = window
        name = L(title)
        original = d_switch(ctx, name, **kw)
        stored = d_store(kind, key)
        r.ok(f"«{title}» found", original in ("0", "1"), original)
        try:
            now = d_flip(ctx, name, **kw)
            r.ok("switch flipped", now and now != original, f"{original} → {now}")
            got = d_wait_store(ctx, kind, key, lambda v: v != stored)
            r.ok(f"{key} saved", got != stored, f"{stored!r} → {got!r}")
        finally:
            if d_switch(ctx, name, **kw) != original:
                d_flip(ctx, name, **kw)
            r.ok("switch back", d_switch(ctx, name, **kw) == original, original)
            back = d_wait_store(ctx, kind, key, lambda v: v == stored)
            r.ok(f"{key} back", _same(stored, back), f"{back!r}")
        if note:
            r.note(note)
        if change:
            r.changed(change)
        return r.verdict()
    return run


def pill_round(section, sub, labels, kind, key, note="", change=""):
    """A row of pills: pick another, read the store, pick the original, read it again."""
    def run(ctx):
        r, L = DRun(ctx), ctx.L
        d_open(ctx, section, sub)
        names = [L(x) for x in labels]
        original = d_pill(ctx, names)
        stored = d_store(kind, key)
        r.ok("a pill is chosen", original, original)
        targets = [n for n in names if n != original] or names
        try:
            for target in targets:
                r.ok(f"chose «{target}»", d_pick(ctx, target, names))
                got = d_wait_store(ctx, kind, key, lambda v: v != stored)
                r.ok(f"{key} saved for «{target}»", got != stored, f"{stored!r} → {got!r}")
        finally:
            if original:
                r.ok(f"put back «{original}»", d_pick(ctx, original, names))
                back = d_wait_store(ctx, kind, key, lambda v: v == stored)
                r.ok(f"{key} back", _same(stored, back), f"{back!r}")
        if note:
            r.note(note)
        if change:
            r.changed(change)
        return r.verdict()
    return run


def menu_entry(item, parts, gone="", change=""):
    """An Earendel menu entry: it opens Impostazioni on its page. `gone` is a title final26 had."""
    def run(ctx):
        r, d = DRun(ctx), ctx.d
        if gone:
            items = d.menu_items("Earendel")
            r.ok(f"«{gone}» is no longer in the menu", d.dry or gone not in items, ", ".join(items)[:200])
        ctx.open_settings(ctx.L(item))
        r.ok(f"«{item}» → {' › '.join(parts)}", d_at(ctx, *parts), d_crumb(ctx))
        if change:
            r.changed(change)
        return r.verdict()
    return run


# --- D.0 Finestra, navigazione, ricerca, percorso, piè di pagina -------------------------------------

def d001(ctx):
    r, d = DRun(ctx), ctx.d
    W = d_settings_window(ctx)
    last = SECTION_TITLE.get(d_default("settingsLastSection") or "general", "Generale")
    if W in d.windows():
        d_close(ctx)
        d.wait(lambda: W not in d.windows(), 3)
    ctx.work_window()
    d.key(D_KEYS["comma"], "cmd")
    opened = d.wait(lambda: W in d.windows(), 6)
    if not opened and not d.dry:
        d.raise_window(W)
        opened = d.wait(lambda: W in d.windows(), 3)
    r.ok("⌘, opens Impostazioni", opened)
    r.ok(f"on the last section ({last})", d_crumb(ctx).startswith(d_crumb_for(ctx, last)), d_crumb(ctx))
    r.ok("the first key goes to the search", d.focused("AXTextField", d_search_field(ctx), window=W))
    r.changed("fixed size following the main window less a margin (920×640 at least, SettingsWindow.swift:174-195) "
              "instead of 900×640 resizable; the search has the focus on opening (G-017, G-020)")
    return r.verdict()


def d002(ctx):
    r, d = DRun(ctx), ctx.d
    W = d_open(ctx)
    titles = [ctx.L(t) for t, _ in PAGES]
    shown = [x["desc"] or x["title"] for x in d.find("AXButton", "*", window=W)]
    order = [t for t in shown if t in titles]
    r.ok(f"{len(titles)} sections in the source's order", d.dry or order[:len(titles)] == titles, " · ".join(order))
    for title, subs in PAGES:
        d_goto(ctx, title)
        r.ok(f"{title}", d_crumb(ctx).startswith(d_crumb_for(ctx, title)), d_crumb(ctx))
        if len(subs) > 1:
            listed = [s for s in subs if d.exists("AXButton", "=" + ctx.L(s), window=W)]
            r.ok(f"{title} expands to {len(subs)} subsections", len(listed) == len(subs), ", ".join(listed))
    r.changed("16 sections: Fornitori between Sessioni and Modelli; Modelli holds Sotto-agenti and Riserva "
              "(SettingsSections.swift:6, 53-63)")
    return r.verdict()


def d003(ctx):
    r = DRun(ctx)
    d_open(ctx)
    for title, subs in PAGES:
        if len(subs) < 2:
            continue
        for sub in subs:
            d_goto(ctx, title, sub)
            r.ok(f"{title} › {sub}", d_at(ctx, title, sub, timeout=2), d_crumb(ctx))
    r.changed("every subsection is a page of its own (SettingsSections.swift:65-66, SettingsWindow.swift:212-215); "
              "no page scrolls to a group any more, so anomaly 3 is gone (G-019)")
    return r.verdict()


def d004(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx, "Fornitori", "Chiavi API")
    r.ok("breadcrumb of a subsection", d_at(ctx, "Fornitori", "Chiavi API"), d_crumb(ctx))
    d.press("AXButton", "=" + L("Fornitori"), window=W, within="=" + L("Percorso"))
    r.ok("«Fornitori» in the breadcrumb → its first page", d_at(ctx, "Fornitori", "Account"), d_crumb(ctx))
    d.press("AXButton", "=" + L("Impostazioni"), window=W, within="=" + L("Percorso"))
    r.ok("«Impostazioni» → Generale › Lingua", d_at(ctx, "Generale", "Lingua"), d_crumb(ctx))
    d_goto(ctx, "Progetti")
    r.ok("a section with one subsection stops at the section", d_at(ctx, "Progetti"), d_crumb(ctx))
    r.changed("the row's example Modelli › Nel cloud is now Fornitori › Chiavi API (SettingsSections.swift:186-189, G-023)")
    return r.verdict()


def d005(ctx):
    r, d = DRun(ctx), ctx.d
    W = d_open(ctx, "Aspetto", "Testo")
    for key in ("f", "k"):
        d.focus("AXPopUpButton", "=" + ctx.L("Carattere dell’interfaccia"), window=W, required=False)
        d.key(D_KEYS[key], "cmd")
        r.ok(f"⌘{key.upper()} puts the cursor in the search", d.wait(lambda: d.focused("AXTextField", d_search_field(ctx), window=W), 2))
    return r.verdict()


def _results(ctx) -> list[str]:
    W = d_settings_window(ctx)
    return [x["desc"] for x in ctx.d.find("AXButton", "~, ", window=W)]


def d006(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    d_open(ctx)
    try:
        d_search(ctx, "prugna")
        want = f"{L('Colore d’accento')}, {L('Aspetto')} › {L('Tema e colore')}"
        r.ok("«prugna» finds the accent with its place", d.wait(lambda: want in _results(ctx), 3), "; ".join(_results(ctx))[:200])
        d_search(ctx, "PRUGNA")
        r.ok("capitals do not matter", d.wait(lambda: want in _results(ctx), 3))
        d_search(ctx, "attivita")
        r.ok("«attivita» without the accent finds rows", d.wait(lambda: _results(ctx), 3), "; ".join(_results(ctx))[:200])
        d_search(ctx, "accento zzz")
        r.ok("every word must appear", d.wait(lambda: not _results(ctx), 3))
        d_search(ctx, "zzz")
        r.ok("«zzz»: nothing found", d_shows(ctx, L("Nessuna impostazione trovata. Prova con un’altra parola.")))
    finally:
        d_search(ctx, "")
    return r.verdict()


def d007(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx)
    d_search(ctx, "interlinea")
    d.wait(lambda: _results(ctx), 3)
    d.key(KEY_RETURN)
    r.ok("Return opens the first result: Aspetto › Testo", d_at(ctx, "Aspetto", "Testo"), d_crumb(ctx))
    r.ok("the search field empties", d.wait(lambda: not d.value("AXTextField", d_search_field(ctx), window=W), 2))
    r.note("the 1.2 s flash of «Interlinea della chat» is drawn, not readable by accessibility")
    d_search(ctx, "budget")
    d.wait(lambda: _results(ctx), 3)
    d.press("AXButton", "~, ", window=W)
    r.ok("«budget» opens Fornitori › Chiavi API", d_at(ctx, "Fornitori", "Chiavi API"), d_crumb(ctx))
    r.changed("«budget» lands on Fornitori › Chiavi API, not Modelli › Nel cloud (SettingsSections.swift settingsIndex «cloud», G-024)")
    return r.verdict()


def d008(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx, "Aspetto", "Codice")
    before = d_crumb(ctx)
    d_search(ctx, "ripristina")
    hit = f"{L('Ripristina i predefiniti')}, {L('In basso a sinistra, sotto le sezioni')}"
    r.ok("the footer action is a result", d.wait(lambda: hit in _results(ctx), 3), "; ".join(_results(ctx))[:200])
    d.press("AXButton", "=" + hit, window=W, required=False)
    time.sleep(1.5)
    r.ok("no page change", d_crumb(ctx) == before, d_crumb(ctx))
    r.ok("no sheet opened", d.dry or not d.find("AXButton", "=" + L("Annulla"), window=W, sheet=True, limit=1))
    r.note("the 1.2 s highlight of the button is drawn, not readable by accessibility")
    return r.verdict()


def _export_file(ctx):
    return ctx.run_dir / ctx.L("Impostazioni Earendel.json")


def _export(ctx, r) -> dict:
    """Esporta into the run's folder; returns the file's JSON ({} when it did not arrive)."""
    d, L = ctx.d, ctx.L
    W = d_open(ctx)
    target = _export_file(ctx)
    if target.exists():
        target.unlink()
    d.press("AXButton", "=" + L("Esporta le impostazioni"), window=W)
    d_panel(ctx, ctx.run_dir)
    arrived = d.wait(target.exists, 6)
    r.ok(f"the file arrived in the chosen folder ({target.name})", arrived)
    r.ok("footer says it", d_shows(ctx, L(f"Impostazioni esportate in {target.name}.")))
    try:
        return json.loads(target.read_text()) if arrived else {}
    except ValueError:
        return {}


def d009(ctx):
    r, L = DRun(ctx), ctx.L
    data = _export(ctx, r)
    if not r.dry:
        r.ok("format and version", data.get("format") in ("earendel-impostazioni", L("earendel-impostazioni")) and data.get("version") == 1,
             f"{data.get('format')!r} v{data.get('version')!r}")
        r.ok("settings, one_plan_per_round, arc", all(k in data for k in ("settings", "one_plan_per_round", "arc")), ", ".join(data))
        settings = data.get("settings", {})
        r.ok("no «Consenti sempre» in arc", "allow_commands" not in data.get("arc", {}))
        r.ok("no terminal variables, no avatar image", "EarendelTerminalEnv" not in settings and not any("image" in k.lower() for k in settings),
             f"{len(settings)} settings")
    return r.verdict()


def d010(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    target = _export_file(ctx)
    if not target.exists():
        _export(ctx, r)
    accent0 = d_default("EarendelAccent")
    W = d_open(ctx, "Aspetto", "Tema e colore")
    shown = d_popup(ctx, "Colore d’accento")
    other = next(L(c) for c in ("Grafite", "Salvia", "Indaco") if L(c) != shown)
    r.ok(f"accent changed to {other}", d_choose(ctx, "Colore d’accento", other))

    def import_(path):
        d.press("AXButton", "=" + L("Importa le impostazioni"), window=W)
        d_panel(ctx, path)
        return d_sheet_button(ctx, L("Importa e sostituisci"))

    try:
        r.ok("sheet «Importare queste impostazioni?» confirmed", import_(target))
        r.ok("footer: N impostazioni importate", d_shows(ctx, L("impostazioni importate"), 5) or d_shows(ctx, L("1 impostazione importata.")))
        r.ok("the accent is the file's again", d_wait_store(ctx, "defaults", "EarendelAccent", lambda v: v == accent0) == accent0)
        foreign = ctx.run_dir / f"{TEST_PREFIX} estraneo.json"
        foreign.write_text(json.dumps({"format": "altro", "version": 1}))
        import_(foreign)
        r.ok("a foreign file is refused", d_shows(ctx, L("Questo file non è un’esportazione delle impostazioni di Earendel."), 5))
        big = ctx.run_dir / f"{TEST_PREFIX} grande.json"
        big.write_text(json.dumps({"format": "earendel-impostazioni", "pad": "x" * 1_100_000}))
        import_(big)
        r.ok("a file over 1 MB does not open", d_shows(ctx, L("Il file non si apre."), 5))
    finally:
        d_cancel_panel(ctx)
        if d_default("EarendelAccent") != accent0:
            original = next((L(c) for c in ("Earendel", "Indaco", "Salvia", "Prugna", "Grafite")
                             if c.lower() == (accent0 or "earendel")[:len(c)].lower()), shown)
            d_goto(ctx, "Aspetto", "Tema e colore")
            d_choose(ctx, "Colore d’accento", original)
        r.ok("accent back", d_default("EarendelAccent") == accent0, f"{d_default('EarendelAccent')!r}")
    r.note("the chat's reload for the language is not readable here (part F reads the chat)")
    return r.verdict()


def d011(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx)
    prefs, arc, dev = d_prefs(), d_json("arc-settings.json"), d_json("developer-settings.json")
    d.press("AXButton", "=" + L("Ripristina i predefiniti"), window=W)
    r.ok("sheet «Ripristinare i predefiniti?»", d_dialog_text(ctx, L("Ripristinare i predefiniti?")))
    r.ok("its «Ripristina» button", d.dry or d.find("AXButton", "=" + L("Ripristina", ), window=W, sheet=True, limit=1)
         or d.find("AXButton", "=" + L("Ripristina"), limit=1))
    if arc.get("allow_commands"):
        r.ok("two actions with allowed commands", d.dry or d.find("AXButton", "=" + L("Ripristina e togli i comandi permessi"), limit=1))
    r.ok("Annulla closes it", d_sheet_button(ctx, L("Annulla")))
    time.sleep(1)
    diff = d_pref_diff(prefs, d_prefs())
    r.ok("nothing changed after Annulla", not diff and d_json("arc-settings.json") == arc and d_json("developer-settings.json") == dev,
         ", ".join(diff))
    r.note("the confirmed reset is Giuseppe's (it resets his real settings)")
    return r.verdict()


# The Earendel menu entries (SettingsSections.swift settingsMenuEntries).
d012 = menu_entry("Lingua", ["Generale", "Lingua"])
d013 = menu_entry("Copia di sicurezza", ["Memoria e copia", "Copia di sicurezza"])
d014 = menu_entry("Modelli di Arc…", ["Fornitori", "Arc"], gone="Scarica Arc Heavy…",
                  change="«Scarica Arc Heavy…» is gone; «Modelli di Arc…» opens Fornitori › Arc (SettingsSections.swift:89, G-001)")
d015 = menu_entry("Esporta diagnostica runtime (24 ore)…", ["Diagnostica", "Diagnostica runtime"])
d016 = menu_entry("Verifica Earendel…", ["Diagnostica", "Verifica"])
d017 = menu_entry("Modelli cloud…", ["Fornitori", "Chiavi API"],
                  change="opens Fornitori › Chiavi API, not Modelli › Nel cloud (SettingsSections.swift:92, G-002)")
d018 = menu_entry("Progetti locali…", ["Progetti"])
d019 = menu_entry("App collegate…", ["Connessioni", "App collegate"])
d020 = menu_entry("Sviluppo con un piano per giro…", ["Avanzate", "Motore dei progetti"])
d021 = menu_entry("Avvisa quando Arc finisce un lavoro…", ["Notifiche", "Notifiche di macOS"])
d022 = menu_entry("Tieni sveglio il Mac mentre Arc lavora…", ["Generale", "Lavoro di Arc"])


# --- D.1 Generale ------------------------------------------------------------------------------------

def d023(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx, "Generale", "Lingua")
    original = "English" if d.exists("AXPopUpButton", "v=English", window=W) and not d.dry else "Italiano"
    other = "Italiano" if original == "English" else "English"
    saved0, host0 = d_default("appLanguage"), (SUPPORT / "language").read_text().strip() if (SUPPORT / "language").exists() else ""

    def pick(frm, to):
        d.press("AXPopUpButton", "v=" + frm, window=W)
        d.wait(lambda: d.find("AXMenuItem", "=" + to, window=W, limit=1), 3)
        d.press("AXMenuItem", "=" + to, window=W, required=False)
        return d.dry or d.wait(lambda: d.exists("AXPopUpButton", "v=" + to, window=W), 3)

    try:
        r.ok(f"chose {other}", pick(original, other))
        r.ok("appLanguage saved", d_wait_store(ctx, "defaults", "appLanguage", lambda v: v != saved0) != saved0)
        r.ok("the host's language file follows", d.dry or d.wait(lambda: (SUPPORT / "language").read_text().strip() != host0, 3))
        r.ok("«Riavvia ora» offered for windows and menus", d.wait(lambda: d.find("AXButton", "=" + L("Riavvia ora"), window=W, limit=1), 3))
    finally:
        r.ok(f"back to {original}", pick(other, original))
        r.ok("appLanguage back", d_wait_store(ctx, "defaults", "appLanguage", lambda v: v == saved0) == saved0)
        r.ok("«Riavvia ora» hidden again", d.dry or d.wait(lambda: not d.find("AXButton", "=" + L("Riavvia ora"), window=W, limit=1), 3))
    r.changed("menus and windows change language after «Riavvia ora» (SettingsWindow.swift:1153-1163), not «stay in the Mac's "
              "language»; the restart itself is the suite's «language» scenario")
    return r.verdict()


d024 = switch_round("Generale", "Lavoro di Arc", "Tieni sveglio il Mac", "defaults", "keepMacAwakeWhileArcWorks",
                    note="the switch persists; the pmset assertion during a long Arc job is not run here (it needs a model job)")


def _preview(text):
    def run(ctx):
        r = DRun(ctx)
        W = d_open(ctx, "Generale", "Il tuo avatar" if "compari" in text else "Avatar di Arc")
        r.ok(f"«{text}» row", d_shows(ctx, ctx.L(text)))
        shot = ctx.run_dir / f"{ctx.result.name}-preview.png"
        if not r.dry:
            r.note(f"the disc is drawn: picture {shot.name}" if ctx.d.screenshot(shot) else "no picture of the window")
        return r.verdict()
    return run


d025 = _preview("Così compari in chat.")


def d026(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx, "Generale", "Il tuo avatar")
    names = [L("Iniziali"), L("Immagine")]
    original, stored = d_pill(ctx, names), d_default("EarendelPersonAvatar")
    r.ok("a kind is chosen", original, original)
    if AVATAR.exists() or r.dry:
        return pill_round("Generale", "Il tuo avatar", ["Iniziali", "Immagine"], "defaults", "EarendelPersonAvatar",
                          note="sidebar and message avatars follow the same preference")(ctx)
    before = set(d.windows())
    d.press("AXRadioButton", "=" + L("Immagine"), window=W)
    r.ok("Immagine without a photo opens the file chooser", d.wait(lambda: set(d.windows()) - before or
                                                                   d.find("*", "*", window=W, sheet=True, limit=1), 4))
    d.key(KEY_ESCAPE)
    time.sleep(0.8)
    r.ok("cancelled: kind unchanged", d_default("EarendelPersonAvatar") == stored and d_pill(ctx, names) == original, d_pill(ctx, names))
    return r.verdict()


def d027(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx, "Generale", "Il tuo avatar")
    field = "=" + L("Nome")
    original = d.value("AXTextField", field, window=W)
    new = "Prova Test" if original != "Prova Test" else "Altra Prova"
    try:
        d_fill(ctx, "AXTextField", field, new)
        r.ok("name saved", d_wait_store(ctx, "defaults", "EarendelPersonName", lambda v: v == new) == new)
        r.ok("the sidebar shows it", d.wait(lambda: d.find("*", "v=" + new, window=WORK, limit=1) or d.find("*", "=" + new, window=WORK, limit=1), 3))
    finally:
        d_fill(ctx, "AXTextField", field, original)
        back = d_wait_store(ctx, "defaults", "EarendelPersonName", lambda v: (v or "") == original)
        r.ok("name back", (back or "") == original, f"{back!r}")
    r.note("the placeholder initials («PT») are not exposed by accessibility")
    return r.verdict()


def d028(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx, "Generale", "Il tuo avatar")
    if d_pill(ctx, [L("Iniziali"), L("Immagine")]) == L("Immagine") and not r.dry:
        return "NOT_RUN", "the avatar is Giuseppe's image: the initials field is off by design and his kind is not changed"
    field = "=" + L("Iniziali")
    original = d.value("AXTextField", field, window=W)
    try:
        d_fill(ctx, "AXTextField", field, "xyz")
        got = d_wait_store(ctx, "defaults", "EarendelPersonInitials", lambda v: v == "XY")
        r.ok("only two capitals saved", got == "XY", f"{got!r}")
    finally:
        d_fill(ctx, "AXTextField", field, original)
        r.ok("initials back", (d_default("EarendelPersonInitials") or "") == original.upper()[:2], f"{d_default('EarendelPersonInitials')!r}")
    return r.verdict()


def _digest(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.exists() else ""


def _choose_image(ctx, path) -> None:
    W = d_open(ctx, "Generale", "Il tuo avatar")
    ctx.d.press("AXButton", "=" + ctx.L("Scegli…"), window=W)
    d_panel(ctx, path)


def d029(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    d_open(ctx, "Generale", "Il tuo avatar")
    kind0 = d_pill(ctx, [L("Iniziali"), L("Immagine")])
    real = ctx.run_dir / "avatar-before.png"
    had = AVATAR.exists()
    if had:
        shutil.copy2(AVATAR, real)
    digest0 = _digest(AVATAR)
    test = d_tiny_png(ctx.run_dir / f"{TEST_PREFIX} avatar.png")
    broken = ctx.run_dir / f"{TEST_PREFIX} rotta.png"
    broken.write_bytes(b"not an image")
    try:
        _choose_image(ctx, test)
        r.ok("avatar-person.png written from the chosen file", d.wait(lambda: _digest(AVATAR) not in ("", digest0), 5), _digest(AVATAR))
        _choose_image(ctx, broken)
        r.ok("a broken file is refused", d_shows(ctx, L("Questa immagine non si apre. Scegline un’altra."), 4))
    finally:
        d_cancel_panel(ctx)
        if had:
            _choose_image(ctx, real)
            r.ok("Giuseppe's image back (re-cropped from the saved copy)", d.wait(AVATAR.exists, 4))
            r.note(f"his image before the check is kept as {real}")
        elif AVATAR.exists():
            W = d_open(ctx, "Generale", "Il tuo avatar")
            d.press("AXButton", "=" + L("Rimuovi"), window=W)
            d_sheet_button(ctx, L("Rimuovi"))
            r.ok("test image removed", d.wait(lambda: not AVATAR.exists(), 4))
        if kind0 and d_pill(ctx, [L("Iniziali"), L("Immagine")]) != kind0:
            d_pick(ctx, kind0, [L("Iniziali"), L("Immagine")])
        r.ok("kind back", d.dry or d_pill(ctx, [L("Iniziali"), L("Immagine")]) == kind0, kind0)
    return r.verdict()


def d030(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx, "Generale", "Il tuo avatar")
    kind0 = d_pill(ctx, [L("Iniziali"), L("Immagine")])
    if AVATAR.exists() and not r.dry:
        d.press("AXButton", "=" + L("Rimuovi"), window=W)
        r.ok("sheet «Rimuovere l’immagine?»", d_dialog_text(ctx, L("Rimuovere l’immagine?")))
        r.ok("Annulla", d_sheet_button(ctx, L("Annulla")))
        r.ok("Giuseppe's image is still there", AVATAR.exists())
        r.note("Rimuovi confirmed is not run on Giuseppe's real photo")
        return r.verdict()
    _choose_image(ctx, d_tiny_png(ctx.run_dir / f"{TEST_PREFIX} avatar.png"))
    r.ok("test image set", d.wait(AVATAR.exists, 5))
    W = d_open(ctx, "Generale", "Il tuo avatar")
    d.press("AXButton", "=" + L("Rimuovi"), window=W)
    r.ok("sheet «Rimuovere l’immagine?»", d_dialog_text(ctx, L("Rimuovere l’immagine?")))
    r.ok("Rimuovi confirmed", d_sheet_button(ctx, L("Rimuovi")))
    r.ok("the file is deleted", d.wait(lambda: not AVATAR.exists(), 4))
    r.ok("the avatar is back to the initials", d.dry or d_pill(ctx, [L("Iniziali"), L("Immagine")]) == L("Iniziali"))
    if kind0 and d_pill(ctx, [L("Iniziali"), L("Immagine")]) != kind0:
        d_pick(ctx, kind0, [L("Iniziali"), L("Immagine")])
    return r.verdict()


d031 = _preview("Così compare Arc.")
d032 = pill_round("Generale", "Avatar di Arc", ["Cerchio di Earendel", "Particelle"], "defaults", "EarendelArcAvatar",
                  note="the avatar beside Arc's answers is drawn in the chat (part F)")
d033 = switch_round("Generale", "Quick Entry", "Quick Entry da qualunque app", "defaults", "EarendelQuickEntryEnabled",
                    note="the global combination in another app is not pressed: it would type into Giuseppe's apps",
                    change="row titled «Quick Entry da qualunque app» (SettingsSections.swift settingsIndex «quickEntry»)")


def _qe_button(ctx, combo):
    return ctx.d.exists("AXButton", "=" + combo, window=d_settings_window(ctx))


def _record_qe(ctx, r):
    """Records ⌃⌥K on Quick Entry's combination; True when the app shows and saves it."""
    d, L = ctx.d, ctx.L
    W = d_open(ctx, "Generale", "Quick Entry")
    standard = "⌃⌥" + L("Spazio")
    r.ok(f"button shows {standard}", _qe_button(ctx, standard))
    d.press("AXButton", "=" + standard, window=W)
    r.ok("«Premi la combinazione…» while recording", d.wait(lambda: _qe_button(ctx, L("Premi la combinazione…")), 3))
    d.key(40, "ctrl,opt")  # K
    return r.ok("⌃⌥K recorded", d.wait(lambda: _qe_button(ctx, "⌃⌥K"), 3)) and \
        r.ok("saved", d_wait_store(ctx, "defaults", "EarendelQuickEntryShortcut", lambda v: v is not None) is not None)


def _qe_reset(ctx):
    W = d_open(ctx, "Generale", "Quick Entry")
    ctx.d.press("AXButton", "=" + ctx.L("Ripristina"), window=W, required=False)


def d034(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    if d_default("EarendelQuickEntryShortcut") is not None and not r.dry:
        return "NOT_RUN", "Giuseppe chose his own Quick Entry combination: the check records only over the standard one"
    try:
        if _record_qe(ctx, r):
            W = d_settings_window(ctx)
            d.press("AXButton", "=⌃⌥K", window=W)
            d.key(40)  # K alone
            r.ok("without ⌘/⌃/⌥: refused", d_shows(ctx, L("Usa almeno"), 3))
            d.key(KEY_ESCAPE)
            r.ok("Esc keeps ⌃⌥K", d.wait(lambda: _qe_button(ctx, "⌃⌥K"), 3))
    finally:
        _qe_reset(ctx)
        r.ok("standard combination back", d_wait_store(ctx, "defaults", "EarendelQuickEntryShortcut", lambda v: v is None) is None)
    return r.verdict()


def d035(ctx):
    r, L = DRun(ctx), ctx.L
    if d_default("EarendelQuickEntryShortcut") is not None and not r.dry:
        return "NOT_RUN", "Giuseppe chose his own Quick Entry combination: Ripristina would discard it"
    try:
        _record_qe(ctx, r)
    finally:
        _qe_reset(ctx)
    r.ok("Ripristina: back to ⌃⌥Spazio", ctx.d.wait(lambda: _qe_button(ctx, "⌃⌥" + L("Spazio")), 3))
    r.ok("saved choice removed", d_wait_store(ctx, "defaults", "EarendelQuickEntryShortcut", lambda v: v is None) is None)
    return r.verdict()


def d036(ctx):
    r, d, L = DRun(ctx), ctx.d, ctx.L
    W = d_open(ctx, "Generale", "Presentazione")
    prefs = d_prefs()
    d.press("AXButton", "=" + L("Rifai…"), window=W)
    shown = d.wait(lambda: d.find("AXButton", "=" + L("Salta"), window=WORK, limit=1), 6)
    r.ok("the presentation opens over the work window's chat", shown)
    d.press("AXButton", "=" + L("Salta"), window=WORK, required=False)
    r.ok("Salta closes it", d.dry or d.wait(lambda: not d.find("AXButton", "=" + L("Salta"), window=WORK, limit=1), 4))
    time.sleep(1)
    diff = d_pref_diff(prefs, d_prefs())
    r.ok("Salta changes nothing", not diff, ", ".join(diff))
    return r.verdict()


CHECKS = [
    Row("D-001", "Impostazioni… (⌘,)", d001),
    Row("D-002", "Elenco sezioni", d002),
    Row("D-003", "Sottosezione", d003),
    Row("D-004", "Percorso", d004),
    Row("D-005", "Campo «Cerca (⌘F)»", d005),
    Row("D-006", "Risultati", d006),
    Row("D-007", "Salto alla voce", d007),
    Row("D-008", "Voci del piè di pagina", d008),
    Row("D-009", "Esporta le impostazioni…", d009),
    Row("D-010", "Importa le impostazioni…", d010),
    Row("D-011", "Ripristina i predefiniti…", d011),
    Row("D-012", "Lingua", d012),
    Row("D-013", "Copia di sicurezza", d013),
    Row("D-014", "Scarica Arc Heavy…", d014),
    Row("D-015", "Esporta diagnostica runtime (24 ore)…", d015),
    Row("D-016", "Verifica Earendel…", d016),
    Row("D-017", "Modelli cloud…", d017),
    Row("D-018", "Progetti locali…", d018),
    Row("D-019", "App collegate…", d019),
    Row("D-020", "Sviluppo con un piano per giro…", d020),
    Row("D-021", "Avvisa quando Arc finisce un lavoro…", d021),
    Row("D-022", "Tieni sveglio il Mac mentre Arc lavora…", d022),
    Row("D-023", "Lingua della chat", d023),
    Row("D-024", "Tieni sveglio il Mac", d024),
    Row("D-025", "Anteprima (Il tuo avatar)", d025),
    Row("D-026", "Tipo di avatar", d026),
    Row("D-027", "Nome", d027),
    Row("D-028", "Iniziali", d028),
    Row("D-029", "Immagine › Scegli…", d029),
    Row("D-030", "Immagine › Rimuovi", d030),
    Row("D-031", "Anteprima (Avatar di Arc)", d031),
    Row("D-032", "Avatar di Arc", d032),
    Row("D-033", "Apri Quick Entry da qualunque app con", d033),
    Row("D-034", "Pulsante combinazione", d034),
    Row("D-035", "Ripristina", d035),
    Row("D-036", "Rifai la presentazione (Rifai…)", d036),
]
