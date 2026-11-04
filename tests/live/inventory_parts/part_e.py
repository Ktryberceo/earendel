"""Inventory part E (output/final26-inventario.md): the setup screen at launch and the presentation
(onboarding). One check per row, E-001…E-050, on the running app.

The setup screen shows at every launch until the chat answers (EarendelWindow.prepare), so its rows
quit Earendel, open it again in the background and watch that screen once per run; the presses
(Dettagli tecnici, Sfondo, Pausa, Movimento ridotto) happen while it is up. Rows that need a model
download, a failing setup or a first run on a reset Mac say so. The presentation is opened with
Aiuto › Rivedi la presentazione and closed with Salta, which saves nothing; only the Salva rows save,
with the answers already saved, and check nothing changed."""
from __future__ import annotations

import re
import subprocess
import time

from inventory import Row
from inventory_parts.common import (L, close_settings, default, flag, gone, goto, not_run, prepare,
                                    short, texts, verdict, wait, app_path)
from inventory_parts.part_a import close_onboarding, ob_header, ob_up, open_onboarding, step_number, to_step, \
    layout_now, restore_layout, tile
from livekit import Blocked
from scenarios import WORK


def row(fn):
    def run(ctx):
        prepare(ctx)
        ctx.d.reset()
        return fn(ctx)
    return run


# --- the setup screen, watched once per run --------------------------------------------------------

def setup_seen(ctx) -> list[str]:
    """What the setup screen shows now: its texts and its step rows' spoken labels."""
    shown = ctx.d.texts(window=WORK)
    steps = [r["desc"] for r in ctx.d.find("*", "^" + L(ctx, "Passo"), window=WORK)]
    return shown + steps


def on_setup(seen: list[str], ctx) -> bool:
    return any(L(ctx, "Il tuo spazio AI, su questo Mac.") in s for s in seen)


def observe_setup(ctx) -> dict:
    """Quits Earendel, opens it in the background and records the setup screen until the chat is up,
    pressing its controls while it shows. Kept on ctx: every setup row reads the same watch."""
    if getattr(ctx, "_setup_watch", None) is not None:
        return ctx._setup_watch
    obs = {"frames": [], "acts": {}, "sky_before": default("EarendelSetupSky"), "lasted": 0.0}
    ctx._setup_watch = obs
    if ctx.d.dry:
        return obs
    path = app_path(ctx)
    ctx.d.menu(L(ctx, "Esci da Earendel"), bar="Earendel")
    if not gone(ctx, 60):
        raise Blocked("Earendel did not quit, so its setup screen could not be watched")
    from inventory_parts.common import keep_language
    wrote = keep_language(ctx.d.language)
    if wrote:
        obs["language"] = wrote
    time.sleep(12)
    ctx.d.mark_own()
    subprocess.run(["open", "-g", path])
    ctx.d.forget_pid()
    t0 = time.monotonic()
    first = None
    while time.monotonic() - t0 < 240:
        try:
            seen = setup_seen(ctx) if ctx.d.app_pids() else []
        except Blocked:
            seen = []
        if seen:
            obs["frames"].append((round(time.monotonic() - t0, 1), seen))
        if seen and on_setup(seen, ctx):
            if first is None:
                first = time.monotonic()
                press_setup_controls(ctx, obs)
            obs["lasted"] = time.monotonic() - first
        elif first is not None and seen:
            break  # the work window took the setup's place
        time.sleep(0.25)
    ctx.d.forget_pid()
    ok = wait(ctx, lambda: len(ctx.d.app_pids()) == 1 and ctx.ready(), 240, 1.0)
    ctx.d.reset()
    ctx.events.mark()
    from inventory_parts.common import running_language
    if running_language(ctx) != ctx.d.language:
        raise Blocked(f"Earendel came back in {running_language(ctx)} after the setup watch, not {ctx.d.language}")
    # The sky choice is saved by the screen; this run's switch is undone.
    before = obs["sky_before"]
    if default("EarendelSetupSky") != before:
        cmd = ["defaults", "write", "com.formray.earendel", "EarendelSetupSky", before] if before else \
            ["defaults", "delete", "com.formray.earendel", "EarendelSetupSky"]
        subprocess.run(cmd, capture_output=True)
    obs["ready_again"] = bool(ok)
    return obs


def press_setup_controls(ctx, obs: dict) -> None:
    """Each press while the screen is up; a press after it went is recorded as such."""
    def act(name, fn):
        try:
            if not on_setup(setup_seen(ctx), ctx):
                obs["acts"][name] = (None, "the setup screen was gone")
                return
            obs["acts"][name] = fn()
        except Blocked as e:
            obs["acts"][name] = (False, f"could not press: {e}")

    def sky():
        rows = {r["desc"]: r.get("value") for r in ctx.d.find("AXRadioButton", "*", window=WORK)
                if r["desc"] in (L(ctx, "Nebulosa"), L(ctx, "Polvere stellare"))}
        current = next((k for k, v in rows.items() if v == "1"), L(ctx, "Nebulosa"))
        other = L(ctx, "Polvere stellare") if current == L(ctx, "Nebulosa") else L(ctx, "Nebulosa")
        ctx.d.press("AXRadioButton", "=" + other, window=WORK)
        time.sleep(1.2)
        now = ctx.d.value("AXRadioButton", "=" + other, window=WORK)
        caption = [t for t in ctx.d.texts(window=WORK) if t.isupper() and ("NEBULOSA" in t or "POLVERE" in t or "NEBULA" in t or "STARDUST" in t)]
        return (now == "1", f"{current} → {other}: chosen {now == '1'}, caption {caption}, saved {default('EarendelSetupSky')}")

    def pause():
        ctx.d.press("AXButton", "=" + L(ctx, "Pausa sfondo"), window=WORK)
        time.sleep(0.6)
        resumed = bool(ctx.d.find("AXButton", "=" + L(ctx, "Riprendi sfondo"), window=WORK, limit=1))
        status = [t for t in ctx.d.texts(window=WORK) if t == L(ctx, "Sfondo in pausa")]
        ctx.d.press("AXButton", "=" + L(ctx, "Riprendi sfondo"), window=WORK, required=False)
        return (resumed and bool(status), f"after Pausa: «Riprendi sfondo» {resumed}, status {status}")

    def reduce():
        ctx.d.press("*", "=" + L(ctx, "Movimento ridotto"), window=WORK)
        time.sleep(0.6)
        status = [t for t in ctx.d.texts(window=WORK) if t.startswith(L(ctx, "Movimento ridotto · composizione statica")[:18])]
        ctx.d.press("*", "=" + L(ctx, "Movimento ridotto"), window=WORK, required=False)
        return (bool(status), f"status {status}")

    def details():
        ctx.d.press("AXButton", "=" + L(ctx, "Dettagli tecnici"), window=WORK)
        time.sleep(0.6)
        hide = bool(ctx.d.find("AXButton", "=" + L(ctx, "Nascondi dettagli"), window=WORK, limit=1))
        log = ctx.d.find("AXTextArea", "*", window=WORK, limit=1)
        lines = len((log[0].get("value") or "").splitlines()) if log else 0
        ctx.d.press("AXButton", "=" + L(ctx, "Nascondi dettagli"), window=WORK, required=False)
        return (hide and bool(log), f"«Nascondi dettagli» {hide}; detail area {bool(log)} with {lines} lines")

    for name, fn in (("details", details), ("sky", sky), ("pause", pause), ("reduce", reduce)):
        act(name, fn)


def all_seen(obs: dict) -> list[str]:
    out = []
    for _, seen in obs["frames"]:
        out += [s for s in seen if s not in out]
    return out


def setup_row(check):
    @row
    def run(ctx):
        obs = observe_setup(ctx)
        seen = all_seen(obs)
        if not ctx.d.dry and not any(L(ctx, "Il tuo spazio AI, su questo Mac.") in s for s in seen):
            raise Blocked(f"the setup screen was not seen during the launch ({len(obs['frames'])} looks)")
        return check(ctx, obs, seen)
    return run


def setup_press(name: str, what: str):
    def check(ctx, obs, seen):
        got = obs["acts"].get(name)
        if got is None and not ctx.d.dry:
            raise Blocked(f"{what}: not pressed")
        if got and got[0] is None:
            raise Blocked(f"{what}: the setup screen was gone ({obs['lasted']:.1f} s up) before the press")
        return verdict(ctx, got and got[0], f"{what}: {got[1] if got else ''}")
    return setup_row(check)


def e001(ctx, obs, seen):
    names = [L(ctx, n) for n in ("Questo Mac", "Motore AI", "Modelli", "La tua chat", "Ricerca web")]
    steps = [s for s in seen if s.startswith(L(ctx, "Passo"))]
    listed = [n for n in names if any(n in s for s in steps)]
    brand = any(s.lower() == "earendel" for s in seen)
    return verdict(ctx, len(listed) == 5, f"tagline seen; steps {listed}; mark «earendel» as text {brand}; up {obs['lasted']:.1f} s")


def e002(ctx, obs, seen):
    head = [s for s in seen if re.match(r"^(PREPARAZIONE|SETUP) · \d+ (DI|OF) \d+$", s) or s in (L(ctx, "PRONTO"),)]
    return verdict(ctx, bool(head), f"header lines seen: {head}")


def e003(ctx, obs, seen):
    want = [L(ctx, t) for t in ("Prepariamo Earendel.", "Controllo questo Mac.", "Earendel è pronto.", "Apro la finestra di lavoro.")]
    got = [w for w in want if w in seen]
    phases = [s for s in seen if s.endswith(".") and len(s) < 80 and s not in want][:6]
    return verdict(ctx, bool(got), f"headings seen {got}; other phase lines {phases}")


def e004(ctx, obs, seen):
    steps = [s for s in seen if s.startswith(L(ctx, "Passo"))]
    states = sorted({s.rsplit(":", 1)[-1].strip() for s in steps})
    return verdict(ctx, len(steps) >= 5 and len(states) >= 1, f"spoken step rows: {steps[:5]}…; states seen {states}")


def e008(ctx, obs, seen):
    lines = [s for s in seen if s.startswith((L(ctx, "Avvio in corso…"), L(ctx, "Tempo trascorso ")))]
    return verdict(ctx, bool(lines), f"time line {lines[:3]} (the 30 s «nessun aggiornamento» was not provoked)")


def e009(ctx, obs, seen):
    old = L(ctx, "Puoi chiudere l’app e riprendere in seguito. I download completati vengono conservati.")
    new = L(ctx, "Puoi chiudere l’app: alla prossima apertura il download riprende da dove era arrivato.")
    # The hint since 7ed58d28 (honest setup progress): what resumes is the download, not «completed
    # downloads kept»; the final26 text would be a regression.
    return verdict(ctx, new in seen and old not in seen, f"hint «{new}» shown {new in seen}; the final26 text shown {old in seen} "
                   "(SetupView.swift:290, 7ed58d28)")


def e017(ctx, obs, seen):
    lock = L(ctx, "Diagnostica locale · nessun invio automatico") in seen
    motion = [s for s in seen if s in (L(ctx, "Sfondo animato"), L(ctx, "Animazione sospesa mentre la finestra non è visibile"),
                                       L(ctx, "Sfondo statico di riserva · animazione non disponibile"), L(ctx, "Sfondo in pausa"))
              or s.startswith(L(ctx, "Movimento ridotto · composizione statica")[:18])]
    renderer = L(ctx, "Rendering locale · nessun asset remoto") in seen
    return verdict(ctx, lock and motion, f"«Diagnostica locale…» {lock}; motion status {motion}; «Rendering locale…» {renderer}")


# --- the presentation --------------------------------------------------------------------------------

def press(ctx, title: str, required: bool = True) -> bool:
    return ctx.d.press("*", "=" + L(ctx, title), window=WORK, required=required)


GROUP = "=Presentazione di Arc"
# The presentation's fields have only a placeholder (AXPlaceholderValue), no title or description to
# match (live run 2026-11-04): each is the n-th text field of the step shown, inside the presentation.
FIELD_NTH = {"Il tuo nome": 1, "Come vuoi che ti chiami (facoltativo)": 2, "Cerca un servizio": 1,
             "Per esempio: sviluppo app per il Mac e voglio un aiuto con i test.": 1}


def fields(ctx) -> list[dict]:
    return ctx.d.find("AXTextField", "*", window=WORK, within="=" + L(ctx, "Presentazione di Arc"))


def field_value(ctx, label: str) -> str:
    rows = fields(ctx)
    n = FIELD_NTH[label]
    return (rows[n - 1].get("value") or "") if len(rows) >= n else ""


def type_field(ctx, label: str, text: str) -> str:
    """Replaces a field's text with key events (so the page sees each change), checked on screen."""
    focus = lambda: ctx.d.focus("AXTextField", "*", window=WORK, within="=" + L(ctx, "Presentazione di Arc"), nth=FIELD_NTH[label])
    focus()
    ctx.d.key(0, "cmd")
    ctx.d.key(51)
    if not text:
        return "cleared"
    return ctx.enter(text, lambda: text[:20] in field_value(ctx, label), focus)


def ob_texts(ctx) -> list[str]:
    """The presentation's own texts (not the sidebar's or the panel's behind it)."""
    return ctx.d.texts(window=WORK, within="=" + L(ctx, "Presentazione di Arc")) or ctx.d.texts(window=WORK)


def tile_labels(ctx) -> list[str]:
    """The App step's service tiles, spoken as «Collega <servizio>, <stato>» (OnboardingApps.swift:189)."""
    return [r["desc"] for r in ctx.d.find("AXButton", "^" + L(ctx, "Collega "), window=WORK, within="=" + L(ctx, "Presentazione di Arc"))]


SAVED = ("EarendelPersonName", "EarendelCallName", "EarendelAbout", "EarendelProjectsFolder", "EarendelAccent", "EarendelAppearance",
         "appLanguage", "chatLocale", "EarendelVoiceReadAloud", "EarendelVoiceDictation", "EarendelOnboardingMemory")


def saved_now() -> dict:
    return {k: default(k) for k in SAVED}


def onboarding_row(fn):
    """Opens the presentation, runs the check, and always leaves with Salta (nothing saved)."""
    @row
    def run(ctx):
        snap = layout_now()
        open_onboarding(ctx)
        try:
            return fn(ctx)
        finally:
            close_onboarding(ctx)
            if layout_now() != snap and not ctx.d.dry:
                restore_layout(ctx, snap)
    return run


@row
def e021(ctx):
    W = L(ctx, "Impostazioni")
    at = goto(ctx, "Generale", "Presentazione")
    ctx.d.press("AXButton", "=" + L(ctx, "Rifai…"), window=W)
    up = wait(ctx, lambda: ob_up(ctx), 6)
    still = W in ctx.d.windows()
    name = field_value(ctx, "Il tuo nome")
    ctx.d.press("AXButton", "=" + L(ctx, "Rifai…"), window=W, required=False)
    once = len(ctx.d.find("*", "=" + L(ctx, "Presentazione di Arc"), window=WORK)) <= 1
    close_onboarding(ctx)
    close_settings(ctx)
    saved = default("EarendelPersonName") or ""
    return verdict(ctx, at and up and still and name == saved and once,
                   f"page reached {at}; presentation up {bool(up)}; Impostazioni still open {still}; name field «{name}» = saved «{saved}»; one copy {once}")


@onboarding_row
def e022(ctx):
    headers = [ob_header(ctx)]
    for _ in range(12):
        if headers[-1] == L(ctx, "Riepilogo") or ctx.d.dry:
            break
        now = step_number(ctx)
        press(ctx, "Continua", required=False)
        if not wait(ctx, lambda: step_number(ctx) != now or ob_header(ctx) == L(ctx, "Riepilogo"), 3):
            press(ctx, "No, mostrami tutto", required=False)  # the App step asks first
            time.sleep(1.5)
            continue
        headers.append(ob_header(ctx))
    first = re.search(r"\d+\D+(\d+)$", headers[0])
    return verdict(ctx, bool(first) and first.group(1) in ("8", "9") and headers[-1] == L(ctx, "Riepilogo"),
                   f"headers in order: {headers}")


@onboarding_row
def e023(ctx):
    before = saved_now()
    to_step(ctx, 2)
    dots = [r for r in ctx.d.find("AXRadioButton", "*", window=WORK)
            if r["desc"] in [L(ctx, t) for t in ("Earendel", "Indaco", "Salvia", "Prugna", "Grafite")]]
    other = next((r["desc"] for r in dots if r.get("value") != L(ctx, "scelto")), L(ctx, "Prugna"))
    ctx.d.press("AXRadioButton", "=" + other, window=WORK)
    press(ctx, "Salta")
    closed = wait(ctx, lambda: not ob_up(ctx), 4)
    after = saved_now()
    return verdict(ctx, closed and after == before and flag("EarendelOnboardingSeen"),
                   f"chose {other}, then Salta: closed {bool(closed)}; saved choices unchanged {after == before}; "
                   f"EarendelOnboardingSeen {default('EarendelOnboardingSeen')}")


@onboarding_row
def e024(ctx):
    no_back = not ctx.d.find("*", "=" + L(ctx, "Indietro"), window=WORK, limit=1)
    name = field_value(ctx, "Il tuo nome")
    to_step(ctx, 2)
    press(ctx, "Indietro")
    back = wait(ctx, lambda: step_number(ctx) == 1, 3)
    kept = field_value(ctx, "Il tuo nome")
    return verdict(ctx, no_back and back and kept == name, f"no Indietro at step 1 {no_back}; back to 1 {bool(back)}; name «{name}» kept «{kept}»")


@onboarding_row
def e025(ctx):
    name = field_value(ctx, "Il tuo nome")
    press(ctx, "Continua")
    moved = wait(ctx, lambda: step_number(ctx) == 2, 3)
    bubble = name and any(t.strip() == name.strip() or t.startswith(name.strip() + ",") for t in ob_texts(ctx))
    return verdict(ctx, moved and bubble, f"step {step_number(ctx)}; the answer «{name}» shown as a bubble {bool(bubble)}")


@onboarding_row
def e026(ctx):
    name = field_value(ctx, "Il tuo nome")
    type_field(ctx, "Il tuo nome", "")
    press(ctx, "Continua", required=False)
    time.sleep(0.6)
    stayed = step_number(ctx) == 1
    ctx.d.key(36)  # Return
    time.sleep(0.6)
    still = step_number(ctx) == 1
    focused = ctx.d.focused("*", "=" + L(ctx, "Il tuo nome"), window=WORK)
    type_field(ctx, "Il tuo nome", name)
    return verdict(ctx, stayed and still, f"empty name: Continua stays at step 1 {stayed}, Return too {still}; caret back in the field {focused}")


@onboarding_row
def e027(ctx):
    name = field_value(ctx, "Il tuo nome") or default("EarendelPersonName") or ""
    press(ctx, "Continua")
    moved = wait(ctx, lambda: step_number(ctx) == 2, 3)
    bubble = [t for t in ob_texts(ctx) if name and t.startswith(name.strip())]
    return verdict(ctx, moved and bubble, f"name «{name}» → step 2 {bool(moved)}, bubble {bubble[:1]} (saving: E-046, EarendelPersonName {default('EarendelPersonName')!r})")


@onboarding_row
def e028(ctx):
    call = field_value(ctx, "Come vuoi che ti chiami (facoltativo)")
    word = f"Prova{ctx.rng.randint(10, 99)}"
    type_field(ctx, "Come vuoi che ti chiami (facoltativo)", word)
    press(ctx, "Continua")
    wait(ctx, lambda: step_number(ctx) == 2, 3)
    bubble = [t for t in ob_texts(ctx) if word in t]
    return verdict(ctx, bubble, f"bubble {bubble[:1]} (expected «…, per Arc {word}»); was «{call}»; not saved (Salta)")


@onboarding_row
def e029(ctx):
    accent = default("EarendelAccent")
    to_step(ctx, 2)
    names = [L(ctx, t) for t in ("Earendel", "Indaco", "Salvia", "Prugna", "Grafite")]
    dots = [r for r in ctx.d.find("AXRadioButton", "*", window=WORK) if r["desc"] in names]
    other = next((r["desc"] for r in dots if r.get("value") != L(ctx, "scelto")), L(ctx, "Indaco"))
    ctx.d.press("AXRadioButton", "=" + other, window=WORK)
    chosen = wait(ctx, lambda: ctx.d.value("AXRadioButton", "=" + other, window=WORK) == L(ctx, "scelto"), 3)
    caption = other in ob_texts(ctx)
    unsaved = default("EarendelAccent") == accent
    return verdict(ctx, len(dots) == 5 and chosen and caption and unsaved,
                   f"dots {[d['desc'] for d in dots]}; {other} chosen {bool(chosen)}, name shown {caption}; EarendelAccent still {accent!r} "
                   "(the colour on the app: drawn, not read)")


@onboarding_row
def e030(ctx):
    look = default("EarendelAppearance")
    to_step(ctx, 3)
    target = L(ctx, "Chiaro") if look != "light" else L(ctx, "Scuro")
    ctx.d.press("*", "=" + target, window=WORK)
    time.sleep(0.6)
    unsaved = default("EarendelAppearance") == look
    return verdict(ctx, unsaved, f"«{target}» pressed at step 3; EarendelAppearance still {look!r} until Salva "
                   "(the preview on the whole app is drawn, not read)")


@onboarding_row
def e031(ctx):
    before = layout_now()
    to_step(ctx, 4)
    target = "Concentrato" if not flag("EarendelSessionsHidden") else "Semplice"
    ctx.d.press("AXRadioButton", tile(ctx, target), window=WORK)
    at_once = wait(ctx, lambda: layout_now() != before, 4)
    press(ctx, "Salta")
    back = wait(ctx, lambda: layout_now() == before, 4)
    return verdict(ctx, at_once and back, f"«{target}»: the layout changes at once {bool(at_once)} ({layout_now() if not back else 'then'} "
                   f"Salta puts it back {bool(back)}), by design since final26 (G-126, G-127)")


def apps_step(ctx, answer: str) -> list[str]:
    to_step(ctx, 5)
    press(ctx, answer)
    time.sleep(2.0)
    return ob_texts(ctx)


@onboarding_row
def e032(ctx):
    seen = apps_step(ctx, "Sì, dai un’occhiata")
    note = [t for t in seen if t.startswith((L(ctx, "Ho guardato")[:10], L(ctx, "Non ho trovato app da collegare.")))]
    return verdict(ctx, note, f"note {note}")


@onboarding_row
def e033(ctx):
    seen = apps_step(ctx, "No, mostrami tutto")
    note = L(ctx, "Non guardo niente. Ecco tutti i servizi che posso collegare.") in seen
    suggested = any(t.lower() == L(ctx, "Suggeriti").lower() for t in seen)
    return verdict(ctx, note and not suggested, f"note shown {note}; no «Suggeriti» {not suggested}")


@onboarding_row
def e034(ctx):
    seen = apps_step(ctx, "Sì, dai un’occhiata")
    suggested = any(t.lower() == L(ctx, "Suggeriti").lower() for t in seen)
    found_none = L(ctx, "Non ho trovato app da collegare.") in seen
    return verdict(ctx, suggested or found_none, f"«Suggeriti» {suggested} (none when nothing matched: {found_none})")


STATES = ("Collegato", "Da collegare", "Spento", "Non disponibile")


@onboarding_row
def e035(ctx):
    seen = apps_step(ctx, "No, mostrami tutto")
    all_ = any(t.lower() == L(ctx, "Tutte").lower() for t in seen)
    tiles = tile_labels(ctx)
    states = sorted({t.rsplit(", ", 1)[-1] for t in tiles if ", " in t})
    down = L(ctx, "Il modulo locale non risponde ancora: puoi collegare le app più tardi da Impostazioni › Connessioni.") in seen
    return verdict(ctx, all_ and states, f"«Tutte» {all_}; {len(tiles)} tiles, states {states}; host down note {down}")


@onboarding_row
def e036(ctx):
    apps_step(ctx, "No, mostrami tutto")
    label = "Cerca un servizio"
    every = tile_labels(ctx)
    type_field(ctx, label, "git")
    time.sleep(0.8)
    some = tile_labels(ctx)
    kept = field_value(ctx, label) == "git"
    type_field(ctx, label, "zzqx")
    time.sleep(0.8)
    none = L(ctx, "Nessun servizio con questo nome.") in ob_texts(ctx)
    type_field(ctx, label, "")
    ok = some and len(some) < len(every) and kept and none
    return verdict(ctx, ok, f"«git» keeps {len(some)} of {len(every)} tiles {some[:4]}, field kept every key {kept}; «zzqx»: «Nessun servizio…» {none}")


@onboarding_row
def e038(ctx):
    apps_step(ctx, "No, mostrami tutto")
    tiles = tile_labels(ctx)
    if not tiles and not ctx.d.dry:
        raise Blocked("no service tile on the App step")
    name = tiles[0] if tiles else "GitHub"
    base = len(ctx.d.find("AXStaticText", "v=" + L(ctx, "Connettori"), window=WORK))
    ctx.d.press("*", "=" + name, window=WORK)
    page = wait(ctx, lambda: len(ctx.d.find("AXStaticText", "v=" + L(ctx, "Connettori"), window=WORK)) > base, 6)
    ctx.d.press("AXButton", "=" + L(ctx, "Torna alla conversazione"), window=WORK, required=False)
    back = wait(ctx, lambda: ob_up(ctx) and step_number(ctx) == 5 and len(ctx.d.find("AXStaticText", "v=" + L(ctx, "Connettori"), window=WORK)) == base, 6)
    return verdict(ctx, page and back, f"tile «{short(name, 60)}» opens Connettori {bool(page)}; «Torna alla conversazione» back to the step {bool(back)}")


@onboarding_row
def e039(ctx):
    apps_step(ctx, "No, mostrami tutto")
    press(ctx, "Continua")
    moved = wait(ctx, lambda: step_number(ctx) == 6, 3)
    bubble = [t for t in ob_texts(ctx) if t == L(ctx, "Nessuna per ora") or "GitHub" in t]
    return verdict(ctx, moved and bubble, f"step 6 {bool(moved)}; bubble {bubble[:1]}")


@onboarding_row
def e040(ctx):
    locale = default("chatLocale")
    to_step(ctx, 6)
    ctx.d.press("*", "=" + L(ctx, "Inglese"), window=WORK)
    time.sleep(0.5)
    press(ctx, "Continua")
    moved = wait(ctx, lambda: step_number(ctx) == 7, 3)
    bubble = [t for t in ob_texts(ctx) if t == L(ctx, "Inglese")]
    return verdict(ctx, moved and bubble and default("chatLocale") == locale,
                   f"Inglese → bubble {bubble}; chatLocale still {locale!r} (saving would reload the chat and write a memory: not done)")


@onboarding_row
def e041(ctx):
    about = default("EarendelAbout")
    to_step(ctx, 7)
    label = "Per esempio: sviluppo app per il Mac e voglio un aiuto con i test."
    word = f"prova{ctx.rng.randint(100, 999)}"
    type_field(ctx, label, f"Scrivo test {word}")
    press(ctx, "Continua")
    wait(ctx, lambda: step_number(ctx) == 8, 3)
    bubble = [t for t in ob_texts(ctx) if word in t]
    return verdict(ctx, bubble and default("EarendelAbout") == about, f"bubble {bubble[:1]}; EarendelAbout unchanged (Salta)")


@onboarding_row
def e042(ctx):
    to_step(ctx, 8)
    shown = [t for t in ob_texts(ctx) if t.startswith(("~", "/")) or t == L(ctx, "Nessuna cartella scelta")]
    before = set(ctx.d.windows())
    press(ctx, "Scegli…")
    # NSOpenPanel.begin (OnboardingView.swift:47): a window of its own, «Apri», not a sheet.
    panel = wait(ctx, lambda: [w for w in ctx.d.windows() if w not in before and ctx.d.find("AXButton", "=" + L(ctx, "Usa questa cartella"), window=w, limit=1)], 6)
    title = (panel or [""])[0]
    message = bool(title) and L(ctx, "La cartella dove tieni i tuoi progetti. Earendel non la modifica.") in " ".join(ctx.d.texts(window=title))
    if title:
        ctx.d.press("AXButton", "=" + L(ctx, "Annulla"), window=title, required=False)
    closed = wait(ctx, lambda: title not in ctx.d.windows(), 4) or not title
    if title and not closed:
        ctx.d.raise_window(title)
        ctx.d.key(53)
        closed = wait(ctx, lambda: title not in ctx.d.windows(), 3)
    folder = default("EarendelProjectsFolder")
    return verdict(ctx, panel and closed, f"folder line {shown}; panel «{title}» with «Usa questa cartella» {bool(panel)}, its message {message}; "
                   f"Annulla closed it {bool(closed)}; EarendelProjectsFolder still {folder!r} (choosing one would save it at Salva: not done)")


@onboarding_row
def e043(ctx):
    header = ob_header(ctx)
    if not ctx.d.dry and not header.endswith(("9", "9 ")):
        return "NOT_RUN", f"no voice pack in this build: the Voce step is absent by design («{header}»)"
    to_step(ctx, 9)
    ctx.d.press("*", "=" + L(ctx, "No"), window=WORK)
    press(ctx, "Continua")
    summary = wait(ctx, lambda: ob_header(ctx) == L(ctx, "Riepilogo"), 3)
    line = [t for t in ob_texts(ctx) if t == L(ctx, "No")]
    return verdict(ctx, summary and line, f"No → Riepilogo {bool(summary)}, its line {line}; voice settings not saved (Salta)")


def to_summary(ctx) -> None:
    for _ in range(12):
        if ob_header(ctx) == L(ctx, "Riepilogo") or ctx.d.dry:
            return
        now = step_number(ctx)
        press(ctx, "Continua", required=False)
        if not wait(ctx, lambda: step_number(ctx) != now or ob_header(ctx) == L(ctx, "Riepilogo"), 3):
            press(ctx, "No, mostrami tutto", required=False)
            time.sleep(1.5)
    raise Blocked(f"the summary was not reached («{ob_header(ctx)}»)")


SUMMARY_ROWS = ("Nome", "Colore", "Tema", "Finestra", "App collegate", "Lingua", "Di cosa ti occupi", "Cartella dei progetti", "Voce")


@onboarding_row
def e044(ctx):
    to_summary(ctx)
    seen = ob_texts(ctx)
    intro = L(ctx, "Ecco cosa ho capito. Puoi cambiare ogni riga prima di salvare.") in seen
    rows = [r for r in SUMMARY_ROWS if L(ctx, r) in seen]
    return verdict(ctx, intro and len(rows) >= 8, f"intro {intro}; rows {rows}")


@onboarding_row
def e045(ctx):
    to_summary(ctx)
    ctx.d.press("*", "=" + L(ctx, "Modifica") + " " + L(ctx, "Nome"), window=WORK, required=False) or \
        ctx.d.press("*", "^" + L(ctx, "Modifica"), window=WORK)
    at_one = wait(ctx, lambda: step_number(ctx) == 1, 3)
    back = bool(ctx.d.find("*", "=" + L(ctx, "Indietro"), window=WORK, limit=1))
    press(ctx, "Continua")
    summary = wait(ctx, lambda: ob_header(ctx) == L(ctx, "Riepilogo"), 3)
    # Indietro during a Modifica: the summary with the answer as it was (Onboarding.swift:167-175,
    # OnboardingView.swift:480; commit 7ed58d28, final27): no longer hidden as final26 had it.
    ctx.d.press("*", "=" + L(ctx, "Modifica") + " " + L(ctx, "Nome"), window=WORK, required=False)
    wait(ctx, lambda: step_number(ctx) == 1, 3)
    if back:
        press(ctx, "Indietro", required=False)
    back_to_summary = wait(ctx, lambda: ob_header(ctx) == L(ctx, "Riepilogo"), 3)
    return verdict(ctx, at_one and summary and back and back_to_summary,
                   f"Modifica → step 1 {bool(at_one)}; Continua → Riepilogo {bool(summary)}; Indietro shown during the Modifica {back} "
                   f"and it returns to Riepilogo {bool(back_to_summary)} (by design since 7ed58d28)")


def save_unchanged(ctx) -> dict:
    """Through every step with the answers already saved, then Salva: nothing may change."""
    before, layout = saved_now(), layout_now()
    open_onboarding(ctx)
    to_summary(ctx)
    press(ctx, "Salva")
    done = wait(ctx, lambda: ob_header(ctx) == L(ctx, "Presentazione completata"), 15)
    seen = ob_texts(ctx)
    after = saved_now()
    return {"before": before, "after": after, "done": bool(done), "seen": seen, "layout": (layout, layout_now()),
            "no_skip": not ctx.d.find("*", "=" + L(ctx, "Salta"), window=WORK, limit=1)}


BOOL_KEYS = ("EarendelVoiceReadAloud", "EarendelVoiceDictation")


def finish(ctx, layout_before: dict, before: dict | None = None) -> str:
    """Inizia, then the person's settings back as they were: the layout through the app, any key
    Salva rewrote through `defaults` (read where they are used: Quick Entry's microphone, the chat's
    locale at its next load). Returns what was put back."""
    press(ctx, "Inizia", required=False)
    wait(ctx, lambda: not ob_up(ctx), 4)
    close_onboarding(ctx)
    if layout_now() != layout_before and not ctx.d.dry:
        restore_layout(ctx, layout_before)
    put_back = []
    for k, old in (before or {}).items():
        if ctx.d.dry or k == "EarendelOnboardingMemory" or default(k) == old:
            continue
        if old is None:
            cmd = ["defaults", "delete", "com.formray.earendel", k]
        elif k in BOOL_KEYS:
            cmd = ["defaults", "write", "com.formray.earendel", k, "-bool", "true" if old in ("1", "true") else "false"]
        else:
            cmd = ["defaults", "write", "com.formray.earendel", k, "-string", old]
        subprocess.run(cmd, capture_output=True)
        put_back.append(k)
    return f"; put back {put_back}" if put_back else ""


def expected_change(k: str, old, new) -> bool:
    """chatLocale follows the app's language at Salva (L10n.save writes both): a stale chatLocale
    brought in line with appLanguage is by design."""
    if k == "chatLocale":
        lang = default("appLanguage")
        return lang in ("it", "en") and new == ("en-US" if lang == "en" else "it-IT")
    return False


@row
def e046(ctx):
    got = save_unchanged(ctx)
    restored = ""
    try:
        diff = {k: (got["before"][k], got["after"][k]) for k in SAVED if got["before"][k] != got["after"][k]}
        unexpected = {k: v for k, v in diff.items() if not expected_change(k, *v)}
        status = verdict(ctx, got["done"] and not unexpected and got["no_skip"] and got["layout"][0] == got["layout"][1],
                         f"«Presentazione completata» {got['done']}; Salta gone {got['no_skip']}; changed keys {unexpected or 'none'} "
                         f"(by design: {[k for k in diff if k not in unexpected]}; memory ids kept: "
                         f"{got['before']['EarendelOnboardingMemory'] == got['after']['EarendelOnboardingMemory']}); "
                         f"layout {got['layout'][0]} → {got['layout'][1]}")
    finally:
        restored = finish(ctx, got["layout"][0], got["before"])
    return status[0], status[1] + restored


@row
def e047(ctx):
    got = save_unchanged(ctx)
    try:
        name = (default("EarendelCallName") or default("EarendelPersonName") or "").strip()
        greet = [t for t in got["seen"] if (name and name in t and len(t) <= 200) or t.startswith((L(ctx, "Piacere")[:7], "Nice to meet"))]
        status = verdict(ctx, got["done"] and greet, f"greeting {greet[:2]} (fixed line, or the model's when Light answers within 12 s)")
    finally:
        restored = finish(ctx, got["layout"][0], got["before"])
    return status[0], status[1] + restored


@row
def e049(ctx):
    got = save_unchanged(ctx)
    press(ctx, "Inizia", required=False)
    closed = wait(ctx, lambda: not ob_up(ctx), 4)
    focus = ctx.d.focused("AXTextArea", "#chat-input", window=WORK, web=True)
    restored = finish(ctx, got["layout"][0], got["before"])
    return verdict(ctx, got["done"] and closed and focus, f"Inizia closes the presentation {bool(closed)}; the chat field has the focus {focus}{restored}")


CHECKS = [
    Row("E-001", "Schermata di preparazione (intera)", setup_row(e001)),
    Row("E-002", "Riga in alto «PREPARAZIONE · N DI 5»", setup_row(e002)),
    Row("E-003", "Titolo grande (heading)", setup_row(e003)),
    Row("E-004", "Elenco dei 5 passi (segni)", setup_row(e004)),
    Row("E-005", "Riga quantità «Arc Light · 3.200 di 6.550 MB»", not_run("needs a model download during setup: a first run on a reset Mac (real data)")),
    Row("E-006", "Percentuale e barra (meter)", not_run("needs a model download during setup: a first run on a reset Mac (real data)")),
    Row("E-007", "Velocità e tempo rimasto", not_run("needs a model download during setup: a first run on a reset Mac (real data)")),
    Row("E-008", "Riga del tempo", setup_row(e008)),
    Row("E-009", "Suggerimento sotto", setup_row(e009)),
    Row("E-010", "Testo dell'errore", not_run("needs the setup to fail (the chat service made unreachable at launch); breaking a service with real data is not done")),
    Row("E-011", "Riprova", not_run("shows only after a setup failure (E-010)")),
    Row("E-012", "Mostra rapporto", not_run("shows only after a setup failure with a diagnostic report (E-010)")),
    Row("E-013", "Dettagli tecnici / Nascondi dettagli", setup_press("details", "Dettagli tecnici")),
    Row("E-014", "Sfondo: Nebulosa / Polvere stellare", setup_press("sky", "Sfondo")),
    Row("E-015", "Pausa sfondo / Riprendi sfondo (icona)", setup_press("pause", "Pausa sfondo")),
    Row("E-016", "Movimento ridotto", setup_press("reduce", "Movimento ridotto")),
    Row("E-017", "Riga di stato e didascalie", setup_row(e017)),
    Row("E-018", "Finestra minimizzata o coperta", not_run("needs a model download running during setup to see that it continues (first run on a reset Mac)")),
    Row("E-019", "SetupPreview (eseguibile di sola anteprima)", not_run("a preview executable for developers, not part of the release app")),
    Row("E-020", "Prima apertura", not_run("first run: needs EarendelOnboardingSeen absent, i.e. a reset of the person's data")),
    Row("E-021", "Rifai la presentazione · «Rifai…»", e021),
    Row("E-022", "Intestazione «Presentazione · N di 9»", e022),
    Row("E-023", "Salta", e023),
    Row("E-024", "Indietro", e024),
    Row("E-025", "Continua (Invio)", e025),
    Row("E-026", "Nome vuoto", e026),
    Row("E-027", "Nome", e027),
    Row("E-028", "Arc ti chiama", e028),
    Row("E-029", "Pallini colore: Earendel, Indaco, Salvia, Prugna, Grafite", e029),
    Row("E-030", "Come il Mac / Chiaro / Scuro", e030),
    Row("E-031", "Semplice / Sviluppo / Concentrato (riquadri con anteprima)", e031),
    Row("E-032", "Sì, dai un’occhiata", e032),
    Row("E-033", "No, mostrami tutto", e033),
    Row("E-034", "Elenco «SUGGERITI»", e034),
    Row("E-035", "Elenco «TUTTE»", e035),
    Row("E-036", "Cerca un servizio", e036),
    Row("E-037", "Modulo locale fermo", not_run("needs the local host stopped while the app runs; stopping it under the person's data is not done")),
    Row("E-038", "Riquadro di un servizio", e038),
    Row("E-039", "Continua (passo App)", e039),
    Row("E-040", "Italiano / Inglese", e040),
    Row("E-041", "Di cosa ti occupi", e041),
    Row("E-042", "Scegli… (cartella)", e042),
    Row("E-043", "Voce Sì / No", e043),
    Row("E-044", "Righe del Riepilogo", e044),
    Row("E-045", "Modifica (una per riga)", e045),
    Row("E-046", "Salva", e046),
    Row("E-047", "Saluto di Arc", e047),
    Row("E-048", "Avviso memoria", not_run("needs the local host stopped while saving; stopping it under the person's data is not done")),
    Row("E-049", "Inizia", e049),
    Row("E-050", "Memoria al secondo giro", not_run("rewrites the person's real name and deletes their «about» memory entry; there is no test profile")),
]
