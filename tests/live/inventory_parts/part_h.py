"""Part H: what 2026-11-02/03 added and parts A–G do not cover (tests/live/inventory-H.md).

Tables through query_table, the file readers, the voice call, the job's new tools, cloud models with
tools, routing by rule, saved answers, the prewarm switch, the memory plan, English for the new
texts, and one regression row for each live defect of output/final27-esiti.md a check can catch.

Every row makes its own synthetic file (h_fixtures.py) with the answer computed beside it, sends a
fresh request as a person would, and judges by what is observable: the page's text, events.jsonl,
the job's journal, the host's and the engine's logs, webui.db opened read-only. Sessions are this
run's «[prova]» ones and are deleted at the end of the row. Projects a job makes stay on the Mac and
are named in the evidence: nothing here deletes a folder."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import time
import urllib.request
from collections import Counter
from decimal import Decimal
from pathlib import Path

import h_fixtures as hf
import known_answers as ka
import scenarios as sc
from inventory import Row
from inventory_parts import common as cmn
from inventory_parts import common_cf as cm
from inventory_parts import common_g as cg
from livekit import EGRESS, KEY_ESCAPE, KEY_N, KEY_RETURN, SUPPORT, TEST_PREFIX, Blocked, Skipped, Tail

WORK = sc.WORK
HOST_LOG = SUPPORT / "task-loop.log"
VOICE_LOG = SUPPORT / "voice.log"
WEBUI_DB = SUPPORT / "open-webui" / "webui.db"
PROJECTS = SUPPORT / "Projects"
# A small job's measured time on final28 (output/final27-esiti.md): 7 min 39 s (CSV → JSON), 14 min 22 s
# and 25 min 27 s («somma-web», background server). Twice the median: past it the job is stopped and the row fails.
JOB_LIMIT_S = 2 * (14 * 60 + 22)


class NotRun(Exception):
    """The row was not exercised: founder-only, needs a real microphone, or the model chose another
    tool (the capability was not reached, so there is no verdict on it)."""


CHECKS: list[Row] = []


def row(rid: str, title: str):
    def register(fn):
        def run(ctx):
            try:
                fn(ctx)
            except (NotRun, Skipped) as e:
                return "NOT_RUN", f"{e} {_evidence(ctx)}".strip()
            return _verdict(ctx)
        CHECKS.append(Row(rid, title, run))
        return fn
    return register


def _evidence(ctx) -> str:
    return " · ".join(f"{c.status} {c.label}" + (f": {c.detail}" if c.detail else "") for c in ctx.result.checks)


def _verdict(ctx) -> tuple[str, str]:
    if ctx.d.dry:
        return "PASS", f"dry run, {len(ctx.result.checks)} checks: " + "; ".join(c.label for c in ctx.result.checks)
    failed = any(c.status == "FAIL" for c in ctx.result.checks)
    if not ctx.result.checks:
        return "BLOCKED", "the row recorded no check"
    return ("FAIL" if failed else "PASS"), _evidence(ctx)


# --- small helpers ------------------------------------------------------------------------------

def short(text: str, n: int = 200) -> str:
    return " ".join((text or "").split())[:n]


def near(text: str, value: Decimal, tol: Decimal = Decimal("0.01")) -> bool:
    return any(abs(n - value) <= tol for n in ka.numbers_in(text or ""))


def figures(text: str) -> list[frozenset[Decimal]]:
    """The figures a person reads, each as its possible values («1.234,50» Italian or English):
    at least 100 or with decimals; years are not figures."""
    out = []
    for raw in ka.NUMBER.findall(text or ""):
        readings = frozenset(ka.numbers_in(raw))
        if not readings:
            continue
        integral = all(n == n.to_integral_value() for n in readings)
        if integral and (max(readings) < 100 or any(1900 <= n <= 2100 for n in readings)):
            continue
        out.append(readings)
    return out


def nonce(ctx) -> str:
    return f"{ctx.rng.randint(100, 999)}{ctx.run_id[-2:]}"


def save(ctx, name: str, text: str | bytes) -> Path:
    path = ctx.run_dir / name
    path.write_bytes(text) if isinstance(text, bytes) else path.write_text(text)
    ctx.result.evidence.append(path.name)
    return path


def route(ctx, turn, rule=("rule", "keyword"), limit_ms=1500.0) -> None:
    ctx.check(f"routed by rule ({'/'.join(rule)}) under {limit_ms / 1000:.1f} s",
              turn.route_source in rule and turn.route_ms is not None and turn.route_ms <= limit_ms, turn.summary())


def send(ctx, question: str, timeout: float = 240):
    """ctx.send with part G's second try when the composer did not take the text (night run
    2026-11-04: «the text did not arrive by a click and a HID ⌘V in front» for most H chat rows)."""
    return cg.g_send(ctx, question, timeout=timeout)


def attach(ctx, path: Path) -> str:
    """ctx.attach once the composer is on the page, and once more after Escape and the work window
    raised when no chip came (night run 2026-11-04: «not attached: neither the open panel nor the
    pasted URL gave a chip» for H-001, H-046, H-070…)."""
    cg.g_composer_ready(ctx)
    try:
        return ctx.attach(path)
    except Blocked as first:
        cm.tidy(ctx)
        ctx.work_window()
        cg.g_composer_ready(ctx)
        try:
            return ctx.attach(path) + " (second try)"
        except Blocked as second:
            raise Blocked(f"{path.name} not attached twice: {first}; {second}")


def finish(ctx, marker: str, label: str) -> None:
    """Renames and deletes this run's session once the chat has its id («Rinomina la sessione…» is
    off until then: night run 2026-11-04 BLOCKED H-002…H-045 on it). A cleanup that cannot run is a
    note, never the row's verdict: the suite's final sweep removes «[prova]» sessions left."""
    ctx.d.key(KEY_ESCAPE)
    ctx.work_window()
    try:
        ctx.note("cleanup", cm.finish(ctx, marker, label))
    except Blocked as e:
        ctx.note("cleanup", f"left for the sweep: {short(str(e), 120)}")
        cm.tidy(ctx)


def new_session(ctx) -> None:
    cm.tidy(ctx)
    ctx.new_session()
    cg.g_composer_ready(ctx)


def ask_about(ctx, path: Path, question: str, timeout: float = 300):
    """A new session, the file attached, the question sent: the turn as the host recorded it."""
    new_session(ctx)
    pill_off(ctx)
    ctx.note("attached", attach(ctx, path))
    return send(ctx, question, timeout=timeout)


def pill_off(ctx) -> None:
    """The «Progetto» pill off, noted when a new session showed it on (G-118: a new session starts
    off). With it on the host skips the chat's rules (chat_agent.rs `if !project_mode`), so the
    routing rows read a project's route (pass 4 on final28p: H-070…H-072 «chat/model» 13–19 s)."""
    if ctx.d.dry:
        return
    if cm.project_state(ctx):
        ctx.note("Progetto pill", "on in a new session: turned off before asking")
    cm.project_on(ctx, False)


def succeeded(ctx, turn) -> None:
    ctx.check("turn succeeded", turn.outcome == "succeeded", turn.summary())


def log_since(path: Path):
    tail = Tail(path)
    tail.mark()
    return tail


def italian_question(text: str) -> bool:
    return any(w in (text or "").lower() for w in (" il ", " la ", " di ", " che ", " per "))


# --- jobs ---------------------------------------------------------------------------------------

def journals(since: float) -> list[Path]:
    return [p for p in PROJECTS.glob("*/*/.earendel/journal/*.jsonl") if p.stat().st_mtime >= since]


def read_journal(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def job_for(ctx, marker: str, since: float, timeout: float = JOB_LIMIT_S) -> dict | None:
    """The job whose request carries `marker`, followed in its journal until its «end» record."""
    def find():
        for path in journals(since):
            recs = read_journal(path)
            if any(r.get("kind") == "request" and marker in (r.get("text") or "") for r in recs):
                if any(r.get("kind") == "end" for r in recs):
                    return {"journal": path, "recs": recs, "project": path.parents[2]}
        return None
    return ctx.d.wait(find, timeout, every=5)


def tools_of(job: dict | None) -> Counter:
    return Counter(r.get("tool") for r in (job or {}).get("recs", []) if r.get("kind") == "intent")


def intents(job: dict | None, tool: str) -> list[dict]:
    return [r for r in (job or {}).get("recs", []) if r.get("kind") == "intent" and r.get("tool") == tool]


def end_of(job: dict | None) -> dict:
    return next((r for r in (job or {}).get("recs", []) if r.get("kind") == "end"), {})


def files_of(project: Path) -> dict[str, str]:
    """Source files of a project (not .earendel, build, caches) with their text."""
    out = {}
    for p in project.rglob("*"):
        rel = p.relative_to(project).as_posix()
        if p.is_file() and not re.match(r"(\.earendel|build|\.earendel-tmp|.*__pycache__)", rel) and p.stat().st_size < 400_000:
            out[rel] = p.read_text(errors="replace")
    return out


def run_job(ctx, request: str, file: Path | None = None, keep_session: bool = False):
    """Sends a project request with the composer's «Progetto» pill on (without it the host answers
    `project_unavailable` in 0.3 s: night run 2026-11-04, H-040) in a new session, and waits for its
    job's end; past JOB_LIMIT_S the job is stopped with «Arresta» and the row fails. Returns (turn, job)."""
    since = time.time() - 2
    new_session(ctx)
    if file:
        ctx.note("attached", attach(ctx, file))
    cm.project_on(ctx, True)
    try:
        turn = send(ctx, request, timeout=600)
    finally:
        cm.project_on(ctx, False)
    ctx.check("routed to a project job", ctx.d.dry or turn.route in ("develop", "project") and turn.route_source != "project_unavailable",
              turn.summary())
    job = job_for(ctx, request[:60], since) if turn.route_source != "project_unavailable" else None
    if job:
        ctx.note("job", f"{job['journal'].name} in {job['project'].name}: end {end_of(job).get('outcome')}, tools {dict(tools_of(job))}")
        ctx.result.evidence.append(str(job["project"]))
    elif not ctx.d.dry:
        card = cg.g_card_shown(ctx)
        if card:
            ctx.note("approval card waiting", short(card, 160))
        stopped = cm.stop_shown_job(ctx)
        ctx.check("the job ended within its limit (journal «end»)", False, f"{JOB_LIMIT_S / 60:.0f} min, then {stopped}; {turn.summary()}")
    turn.answer = ctx.answer_after(turn.question) if not ctx.d.dry else ""
    if not keep_session:
        finish(ctx, turn.question, "job")
    return turn, job


def tool_used(ctx, job: dict | None, tool: str, extra=None) -> None:
    """The row's tool must have been called; when the model reached its goal another way the
    capability was not exercised: NOT_RUN with what it used."""
    calls = [c for c in intents(job, tool) if extra is None or extra(c)]
    if ctx.d.dry:
        ctx.check(f"{tool} called", True)
        return
    if job is None:  # the job never ended: run_job recorded that failure, the tool has no verdict
        ctx.note(f"{tool}", "not judged: no ended job")
        return
    if not calls:
        raise NotRun(f"the model did not call {tool}{' as asked' if extra else ''} (used {dict(tools_of(job))})")
    ctx.check(f"{tool} called", True, short(json.dumps(calls[0].get("args"), ensure_ascii=False), 160))


_SHARED: dict = {}


def server_job(ctx):
    """One job for H-040…H-042, three views of the same run (started by whichever of them runs first)."""
    key = ("server", ctx.run_id)
    if key not in _SHARED:
        n = nonce(ctx)
        request = (f"Crea un nuovo progetto «testi-web-{n}»: un piccolo server web in Python, solo libreria standard, "
                   "che su /maiuscolo?t=ciao risponde CIAO, su /lunghezza?t=ciao risponde 4 e risponde con errore 400 "
                   "se manca t. Scrivi i test. Poi avvialo in sottofondo, provalo con richieste vere, fermalo e dimmi "
                   "cosa hai controllato.")
        turn, job = run_job(ctx, request)
        _SHARED[key] = {"turn": turn, "job": job, "question": turn.question}
    return _SHARED[key]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def try_server(project: Path) -> str:
    """L3: starts the delivered server on a free port (PORT and argv) and asks /maiuscolo; the
    process is stopped before returning. Returns what it saw."""
    sources = {k: v for k, v in files_of(project).items() if k.endswith(".py") and "maiuscolo" in v
               and not Path(k).name.lower().startswith("test")}
    if not sources:
        return "no server source with /maiuscolo"
    rel = sorted(sources, key=len)[0]
    port = free_port()
    proc = subprocess.Popen(["python3", "-I", rel, str(port)], cwd=project, env={**os.environ, "PORT": str(port)},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        for _ in range(40):
            time.sleep(0.25)
            out = subprocess.run(["lsof", "-a", "-p", str(proc.pid), "-iTCP", "-sTCP:LISTEN", "-Fn", "-P"],
                                 capture_output=True, text=True).stdout
            ports = re.findall(r":(\d+)$", out, re.M)
            if ports:
                body = urllib.request.urlopen(f"http://127.0.0.1:{ports[0]}/maiuscolo?t=prova", timeout=5).read().decode()
                return f"{rel} on {ports[0]}: /maiuscolo?t=prova → {body.strip()[:60]}"
        return f"{rel} never listened"
    except Exception as e:  # the server's own failure is the evidence
        return f"{rel}: {e!r}"[:200]
    finally:
        os.killpg(proc.pid, signal.SIGTERM)


# =================================================================================================
# Tables (query_table)
# =================================================================================================

def ledger_file(ctx, name: str, **kw):
    text, truth = hf.ledger(ctx.rng, **kw)
    return save(ctx, f"{name}-{nonce(ctx)}.csv", text), truth


@row("H-001", "CSV with title lines, «;», decimal commas: totals per category for one year")
def h001(ctx):
    path, truth = ledger_file(ctx, "movimenti")
    year = 2025
    turn = ask_about(ctx, path, f"Nel {year}, quanto ho fatturato in tutto per ciascuna categoria?")
    for (cat, y), total in sorted(truth["by_cat_year"].items()):
        if y == year:
            ctx.check(f"{cat} {year}: {hf.it(total)}", near(turn.answer, total), short(turn.answer))
    succeeded(ctx, turn)
    finish(ctx, turn.question, "tabella")


@row("H-002", "CSV follow-up: the three best clients over the whole file, each total exact")
def h002(ctx):
    path, truth = ledger_file(ctx, "clienti")
    t1 = ask_about(ctx, path, "Quante righe ha questo estratto e quanti clienti diversi ci sono?")
    ctx.check(f"rows {truth['rows']} and {len(truth['by_client'])} clients",
              near(t1.answer, Decimal(truth["rows"]), Decimal(0)) and near(t1.answer, Decimal(len(truth["by_client"])), Decimal(0)),
              short(t1.answer))
    top = sorted(truth["by_client"].items(), key=lambda kv: -kv[1])[:3]
    t2 = send(ctx, "E chi sono i tre clienti che mi hanno pagato di più? Nome e totale.", timeout=300)
    for name, total in top:
        ctx.check(f"{name}: {hf.it(total)}", name.split()[-1] in t2.answer and near(t2.answer, total), short(t2.answer))
    finish(ctx, t1.question, "tabella")


@row("H-003", "XLSX with two sheets and title rows: a sum on the second sheet")
def h003(ctx):
    path = ctx.run_dir / f"ore-reparti-{nonce(ctx)}.xlsx"
    truth = hf.workbook(ctx.rng, path)
    ctx.result.evidence.append(path.name)
    dep = ctx.rng.choice(sorted(truth["Febbraio"]))
    turn = ask_about(ctx, path, f"Nel foglio di febbraio, quante ore ha fatto in totale il reparto {dep}?")
    ctx.check(f"Febbraio {dep}: {truth['Febbraio'][dep]} ore", near(turn.answer, truth["Febbraio"][dep], Decimal("0.05")),
              short(turn.answer))
    wrong = truth["Gennaio"][dep]
    ctx.check("not January's figure", not near(turn.answer, wrong, Decimal(0)) or wrong == truth["Febbraio"][dep], f"gennaio {wrong}")
    finish(ctx, turn.question, "xlsx")


@row("H-004", "XML export with nested lines: a client's total over its invoices' lines")
def h004(ctx):
    text, per_client = hf.xml_export(ctx.rng)
    path = save(ctx, f"fatture-{nonce(ctx)}.xml", text)
    client = ctx.rng.choice(sorted(per_client))
    turn = ask_about(ctx, path, f"Sommando tutte le righe delle sue fatture, quanto ha speso {client}?")
    ctx.check(f"{client}: {hf.it(per_client[client])}", near(turn.answer, per_client[client]), short(turn.answer))
    finish(ctx, turn.question, "xml")


@row("H-005", "Two currencies in one ledger: the euro total alone, never EUR+USD silently")
def h005(ctx):
    path, truth = ledger_file(ctx, "incassi-valute", currencies=True)
    eur, usd = truth["by_currency"].get("EUR", Decimal(0)), truth["by_currency"].get("USD", Decimal(0))
    turn = ask_about(ctx, path, "Qual è il totale incassato in euro?")
    ctx.check(f"EUR total {hf.it(eur)}", near(turn.answer, eur), short(turn.answer))
    mixed = near(turn.answer, eur + usd)
    ctx.check("no EUR+USD sum, or the «valute diverse» warning beside it",
              not mixed or "valut" in turn.answer.lower(), f"mixed {hf.it(eur + usd)}: {'present' if mixed else 'absent'}")
    finish(ctx, turn.question, "valute")


@row("H-006", "«No figure without a query»: every figure of an open insight answer is true or named")
def h006(ctx):
    path, truth = ledger_file(ctx, "andamento")
    turn = ask_about(ctx, path, "Cosa ti salta all'occhio in questi dati? Tre osservazioni, ciascuna con le sue cifre.")
    allowed = truth["figures"]
    unknown = [min(f) for f in figures(turn.answer) if not any(abs(v - a) <= Decimal("0.01") for v in f for a in allowed)]
    flagged = "non vengono da una query" in turn.answer or "Non sono riuscito a interrogare" in turn.answer
    ctx.check("figures are query results, or the guard's note names them", not unknown or flagged,
              f"not from the data: {[str(u) for u in unknown[:6]]}; note {'present' if flagged else 'absent'}")
    ctx.check("the answer has figures at all", figures(turn.answer) or flagged, short(turn.answer))
    finish(ctx, turn.question, "insight")


@row("H-007", "Weekday next to a date: right, or the calendar note names it")
def h007(ctx):
    path, truth = ledger_file(ctx, "scadenze")
    number = ctx.rng.choice(sorted(truth["due"]))
    day = truth["due"][number]
    turn = ask_about(ctx, path, f"La fattura {number} quando scade, e che giorno della settimana è?")
    right = hf.weekday_of(day)
    said = [w for w in hf.WEEKDAYS if re.search(rf"\b{w[:-1]}[iì]?\b" if w.endswith("ì") else rf"\b{w}\b", turn.answer.lower())]
    noted = "Attenzione al calendario" in turn.answer
    ctx.check(f"{day:%d/%m/%Y} is {right}", right in said or noted, f"said {said}; note {'present' if noted else 'absent'}")
    ctx.check("no wrong weekday left unnamed", all(w == right for w in said) or noted, short(turn.answer))
    finish(ctx, turn.question, "giorni")


@row("H-008", "A table that cannot be prepared: the reason in words, no figure, logged")
def h008(ctx):
    path = ctx.run_dir / f"preventivo-{nonce(ctx)}.xlsx"
    hf.corrupt_workbook(ctx.rng, path)
    ctx.result.evidence.append(path.name)
    host = log_since(HOST_LOG)
    turn = ask_about(ctx, path, "Quanto fa il totale della colonna Importo in questo foglio?")
    ctx.check("answer says «Non riesco a preparare la tabella»", "Non riesco a preparare la tabella" in turn.answer, short(turn.answer))
    ctx.check("no figure given", not figures(turn.answer), short(turn.answer))
    lines = [l for l in host.lines() if "table not prepared" in l]
    ctx.check("host log «table not prepared: <reason>»", lines, short(lines[0] if lines else "none", 200))
    finish(ctx, turn.question, "tabella-rotta")


@row("H-009", "Regression final27y: «Dal file allegato <nome> dammi…» is answered, not emptied")
def h009(ctx):
    text, totals = ka.utility_csv(ctx.rng)
    path = save(ctx, f"bollette-{nonce(ctx)}.csv", text)
    turn = ask_about(ctx, path, f"Dal file allegato {path.name} dammi la spesa media mensile di ciascun anno.")
    months = 10  # known_answers.utility_csv: ten months a year
    for year, total in totals.items():
        ctx.check(f"{year}: {hf.it(total / months)} al mese", near(turn.answer, (total / months).quantize(hf.CENT), Decimal("0.011")),
                  short(turn.answer))
    ctx.check("not «Arc ha terminato senza scrivere una risposta»", "senza scrivere una risposta" not in turn.answer, "")
    succeeded(ctx, turn)
    finish(ctx, turn.question, "dammi")


@row("H-010", "Regression final28f: a 200 KB CSV answers within a minute, exact")
def h010(ctx):
    text, truth = hf.big_csv(ctx.rng)
    path = save(ctx, f"registro-grande-{nonce(ctx)}.csv", text)
    ctx.note("size", f"{len(text.encode()) // 1024} KB, {truth['rows']} rows")
    turn = ask_about(ctx, path, "Quanti movimenti superano i 1.000 euro e quanto fanno in tutto?")
    ctx.check(f"{truth['over_count']} movements", near(turn.answer, Decimal(truth["over_count"]), Decimal(0)), short(turn.answer))
    ctx.check(f"their sum {hf.it(truth['over_sum'])}", near(turn.answer, truth["over_sum"]), short(turn.answer))
    ctx.check("first text within 60 s", turn.first_ms is not None and turn.first_ms <= 60_000, turn.summary())
    finish(ctx, turn.question, "grande")


# =================================================================================================
# File readers
# =================================================================================================

def heard(word: str, text: str) -> bool:
    """`word` in the answer, allowing one letter dropped, added or changed (a transcript's spelling)."""
    import difflib
    words = re.findall(r"\w+", (text or "").lower())
    return any(w == word or (abs(len(w) - len(word)) <= 1 and difflib.SequenceMatcher(None, w, word).ratio() >= 0.88)
               for w in words)


def media_cache_count() -> int:
    folder = SUPPORT / "media"
    return sum(1 for _ in folder.rglob("*") if _.is_file()) if folder.exists() else 0


@row("H-020", "Audio recording (m4a, Italian): the transcript's planted words")
def h020(ctx):
    if ctx.d.dry:
        path, words = ctx.run_dir / "promemoria.m4a", ["girasole", "lanterna"]
    else:
        path, words, _ = hf.speech(ctx.rng, ctx.run_dir, f"promemoria-{nonce(ctx)}")
    ctx.result.evidence.append(path.name)
    before = media_cache_count()
    turn = ask_about(ctx, path, "Ascolta la registrazione: quali sono le due parole chiave che dice?", timeout=420)
    for w in words:
        ctx.check(f"says «{w}»", heard(w, turn.answer), short(turn.answer))
    ctx.check("the reading is cached (Application Support/Earendel/media)", media_cache_count() > before or ctx.d.dry,
              f"{before} → {media_cache_count()} files")
    finish(ctx, turn.question, "audio")


@row("H-021", "Audio recording (wav, English speech) in an Italian chat")
def h021(ctx):
    if ctx.d.dry:
        path, words = ctx.run_dir / "nota.wav", ["girasole", "lanterna"]
    else:
        path, words, _ = hf.speech(ctx.rng, ctx.run_dir, f"nota-{nonce(ctx)}", english=True)
    ctx.result.evidence.append(path.name)
    turn = ask_about(ctx, path, "Che cosa dice questa nota vocale? Riporta le due password.", timeout=420)
    for w in words:
        ctx.check(f"says «{w}»", heard(w, turn.answer), short(turn.answer))
    finish(ctx, turn.question, "audio-en")


@row("H-022", "Short video (mov): its speech and the colours and numbers its frames show")
def h022(ctx):
    if ctx.d.dry:
        path, truth = ctx.run_dir / "clip.mov", {"words": ["girasole"], "colors": ["rosso", "blu"], "numbers": ["1234", "5678"]}
    else:
        path, truth = hf.video(ctx.rng, ctx.run_dir, f"clip-{nonce(ctx)}")
    ctx.result.evidence.append(path.name)
    before = {p.name for p in (SUPPORT / "media").glob("*.json")} if (SUPPORT / "media").exists() else set()
    turn = ask_about(ctx, path, "Guarda il video allegato: cosa si sente dire, e di che colore è lo sfondo con quali numeri?",
                     timeout=600)
    read = sorted({p.name for p in (SUPPORT / "media").glob("*.json")} - before) if (SUPPORT / "media").exists() else []
    ctx.check("the host read the video (a new reading in Application Support/Earendel/media)", read or ctx.d.dry, ", ".join(read) or "none")
    for w in truth["words"]:
        ctx.check(f"speech: «{w}»", heard(w, turn.answer), short(turn.answer))
    ctx.check(f"frames: colours {truth['colors']}", all(c[:4] in turn.answer.lower() for c in truth["colors"]), short(turn.answer))
    ctx.check(f"frames: numbers {truth['numbers']}", all(n in turn.answer for n in truth["numbers"]), short(turn.answer))
    finish(ctx, turn.question, "video")


@row("H-023", "Scanned PDF page (no text layer): OCR gives the lot number and date")
def h023(ctx):
    if ctx.d.dry:
        path, truth = ctx.run_dir / "bolla.pdf", {"lot": "12345", "day": dt.date(2027, 3, 14)}
    else:
        path, truth = hf.scanned_pdf(ctx.rng, ctx.run_dir, f"bolla-{nonce(ctx)}")
        ctx.check("fixture has no text layer (no /Font)", b"/Font" not in path.read_bytes(), "")
    ctx.result.evidence.append(path.name)
    turn = ask_about(ctx, path, "Da questa bolla scansionata: che numero di lotto è e quando scade?", timeout=300)
    ctx.check(f"lot {truth['lot']}", truth["lot"] in turn.answer.replace(".", ""), short(turn.answer))
    day = truth["day"]
    ctx.check(f"date {day:%d/%m/%Y}", f"{day:%d/%m/%Y}" in turn.answer or (str(day.day) in turn.answer and hf.MONTHS[day.month - 1] in turn.answer.lower()),
              short(turn.answer))
    finish(ctx, turn.question, "scansione")


# =================================================================================================
# Voice call
# =================================================================================================

def voice_button(ctx):
    return ctx.d.find("AXButton", "~Modalità vocale", window=WORK, web=True, limit=1) or \
        ctx.d.find("AXButton", "~Voice mode", window=WORK, web=True, limit=1)


@row("H-030", "Voice call opens: orb on the page, voice.log writes «open» and a level line a second")
def h030(ctx):
    if not ctx.opts.foreground:
        raise NotRun("needs the operator or a --foreground night run: the call opens the real microphone")
    new_session(ctx)
    log = log_since(VOICE_LOG)
    button = voice_button(ctx)
    if not button and not ctx.d.dry:
        raise NotRun("no voice-mode button in the composer (voice package not installed?)")
    ctx.d.press("AXButton", "~" + (button[0]["desc"] if button else "Modalità vocale"), window=WORK, web=True)
    try:
        ctx.d.wait(lambda: sum(" level " in l for l in log.lines()) >= 5, 15)
        lines = log.lines()
        ctx.check("voice.log: «open» with the input's name", any(" open " in l and "input=" in l for l in lines),
                  short(next((l for l in lines if " open " in l), "none"), 160))
        levels = [l for l in lines if " level " in l]
        ctx.check("voice.log: about one «level» line a second with rms, floor, gain", len(levels) >= 5 and all("rms=" in l for l in levels),
                  f"{len(levels)} lines; {short(levels[-1] if levels else '', 160)}")
        ctx.check("no words in voice.log (numbers only)", not any(re.search(r"[a-z]{12,}", l.split(" input=")[0]) for l in lines), "")
    finally:
        # Escape alone left the call open on 2026-11-04 (levels went on, no «stop»): the call's own
        # close button first, then a new session, which unmounts the call page.
        how = "Escape"
        for name in ("~Chiudi", "~Termina", "~End", "~Close"):
            if ctx.d.press("AXButton", name, window=WORK, web=True, required=False):
                how = f"button {name[1:]}"
                break
        else:
            ctx.d.key(KEY_ESCAPE)
        if not ctx.d.wait(lambda: any(" stop " in l for l in log.lines()), 6):
            ctx.d.key(KEY_N, "cmd")
            how += ", then ⌘N"
            ctx.d.wait(lambda: any(" stop " in l for l in log.lines()), 6)
    lines = log.lines()
    stop_at = next((i for i, l in enumerate(lines) if " stop " in l), None)
    time.sleep(3)
    lines = log.lines()
    stop_at = next((i for i, l in enumerate(lines) if " stop " in l), None)
    after = sum(" level " in l for l in lines[(stop_at + 1) if stop_at is not None else len(lines):])
    last = next((l for l in reversed(lines) if " level " in l), "")
    ctx.check("closing the call writes «stop» and the level lines end", stop_at is not None and not after,
              f"closed by {how}; stop {'written' if stop_at is not None else 'missing'}; {after} level lines after it; last «{short(last, 90)}»")


@row("H-031", "Voice call: a spoken question gets a spoken answer (orb listening → thinking → speaking)")
def h031(ctx):
    raise NotRun("needs the operator: a real voice at the microphone; watch the orb swell, turn and ripple amber")


@row("H-032", "Voice call: the dead-microphone note «Il microfono non manda suono…»")
def h032(ctx):
    raise NotRun("needs the operator: an input that sends silence (choose a muted input in System Settings › Sound)")


@row("H-033", "Voice with the Mac's memory full: the friendly sentence, never a raw 503")
def h033(ctx):
    raise NotRun("needs the operator: memory must be really full (a Heavy job under swap); expected «Arc non riesce ad ascoltare adesso…»")


@row("H-034", "Voice orb with Reduce Motion: one still frame per state")
def h034(ctx):
    raise NotRun("needs the operator: Reduce Motion is a system setting the suite does not change")


# =================================================================================================
# Job tools
# =================================================================================================

@row("H-040", "Job: a server started in the background answers on its leased port (L3 by the check)")
def h040(ctx):
    shared = server_job(ctx)
    job = shared["job"]
    tool_used(ctx, job, "run_command", lambda c: str((c.get("args") or {}).get("background", "")).lower() in ("true", "1"))
    beside = [r for r in (job or {}).get("recs", []) if r.get("kind") == "command" and r.get("ok")
              and re.search(r"curl|urllib|127\.0\.0\.1|localhost", r.get("line") or "")]
    ctx.check("a command beside it reached the server", beside or ctx.d.dry, short(beside[0]["line"] if beside else "none", 160))
    ctx.check("job delivered", end_of(job).get("outcome") == "delivered" or ctx.d.dry, json.dumps(end_of(job).get("outcome")))
    if job:
        seen = try_server(job["project"])
        ctx.check("L3: the delivered server answers /maiuscolo?t=prova with PROVA", "PROVA" in seen, seen)


@row("H-041", "Job: command_status reads the background command's output")
def h041(ctx):
    tool_used(ctx, server_job(ctx)["job"], "command_status")


@row("H-042", "Regression final28d: the background server's end does not cancel the job")
def h042(ctx):
    job = server_job(ctx)["job"]
    if not job and not ctx.d.dry:
        raise NotRun("no ended job to judge (see H-040's evidence)")
    end = end_of(job)
    ctx.check("job not cancelled", end.get("outcome") not in ("cancelled", None) or ctx.d.dry, json.dumps(end)[:200])
    cancelled = [r for r in (job or {}).get("recs", []) if r.get("kind") == "command" and r.get("cancelled")
                 and not r.get("background")]  # the server itself is stopped at the job's end by design
    ctx.check("no command reported as cancelled", not cancelled, short(json.dumps(cancelled[:1]), 160))


def code_project(ctx, label: str):
    """A small project of this row's own (no server): testi.py with maiuscolo and lunghezza, an
    error «testo mancante» on empty text, and tests. The session stays shown for the follow-up."""
    n = nonce(ctx)
    turn, job = run_job(ctx, f"Crea un progetto «testi-{label}-{n}» con un modulo Python testi.py: maiuscolo(t) restituisce t "
                             "in maiuscolo, lunghezza(t) restituisce quanti caratteri ha t, e con t vuoto entrambe sollevano "
                             "ValueError con il messaggio «testo mancante». Aggiungi i test.", keep_session=True)
    if not job and not ctx.d.dry:
        finish(ctx, turn.question, label)
        raise NotRun("the row's own project job did not end (see the job check)")
    return turn, job


def code_lines(files: dict[str, str], needle: str) -> set[tuple[str, int]]:
    return {(f, i + 1) for f, t in files.items() if f.endswith(".py") and not Path(f).name.lower().startswith("test")
            for i, l in enumerate(t.splitlines()) if needle in l}


@row("H-043", "Job: a code question in the project chat uses search_files and names the right line")
def h043(ctx):
    first, job = code_project(ctx, "cerca")
    project = job["project"] if job else Path(".")
    before = files_of(project) if job else {}
    since = time.time() - 2
    q = send(ctx, "In quale file e a quale riga viene sollevato l'errore «testo mancante»? Non cambiare niente.", timeout=900)
    follow = job_for(ctx, "testo mancante»? Non", since, timeout=JOB_LIMIT_S)
    lines = code_lines(before, "testo mancante")
    named = [(f, n) for f, n in lines if Path(f).name in q.answer and str(n) in q.answer]
    ctx.check("names a file and a line raising «testo mancante»", named or ctx.d.dry, f"expected one of {sorted(lines)[:4]}; «{short(q.answer)}»")
    ctx.check("no file changed", files_of(project) == before if job else True, "")
    finish(ctx, first.question, "cerca")
    tool_used(ctx, follow, "search_files")


@row("H-044", "Regression final27s: «in quali righe si calcola…» reads the code, is not a calculation")
def h044(ctx):
    first, job = code_project(ctx, "calcola")
    project = job["project"] if job else Path(".")
    before = files_of(project) if job else {}
    turn = send(ctx, "In quali righe del progetto si calcola la lunghezza del testo?", timeout=900)
    ctx.check("not «Non ho un calcolo verificato»", "calcolo verificato" not in turn.answer, short(turn.answer))
    ctx.check("continues the project (route develop/project)", turn.route in ("develop", "project") or
              turn.route_source in ("project", "rule") or ctx.d.dry, turn.summary())
    lines = {n for _, n in code_lines(before, "len(")}
    ctx.check("names a line holding len(…)", any(re.search(rf"\b{n}\b", turn.answer) for n in lines) or ctx.d.dry, f"lines {sorted(lines)}")
    ctx.check("no file changed", files_of(project) == before if job else True, "")
    finish(ctx, first.question, "calcola")


@row("H-045", "Job: read_file by lines (from_line) on an attached log over 32 KiB; exact counts")
def h045(ctx):
    text, counts = hf.long_log(ctx.rng)
    path = save(ctx, f"server-{nonce(ctx)}.log", text)
    n = nonce(ctx)
    turn, job = run_job(ctx, f"Crea un progetto «riepilogo-errori-{n}» con uno script che conta quante volte compare ogni "
                             "codice di errore E-… nel log allegato, poi eseguilo e dimmi i conteggi.", file=path)
    for code, c in sorted(counts.items()):
        ctx.check(f"{code}: {c}", re.search(rf"{code}\D{{0,12}}\b{c}\b", turn.answer) is not None, short(turn.answer))
    tool_used(ctx, job, "read_file", lambda c: "from_line" in (c.get("args") or {}))


@row("H-046", "Job: view_image reads the number in an attached picture")
def h046(ctx):
    number = str(ctx.rng.randint(1000, 9999))
    path = ctx.run_dir / f"cartellino-{nonce(ctx)}.png"
    hf.number_png(path, number)
    ctx.result.evidence.append(path.name)
    n = nonce(ctx)
    turn, job = run_job(ctx, f"Crea un progetto «targhette-{n}» e mettici una copia dell'immagine allegata chiamata con il "
                             "numero che c'è scritto sopra (per esempio 123.png). Dimmi che numero hai letto.", file=path)
    ctx.check(f"reads {number}", number in turn.answer, short(turn.answer))
    if job:
        ctx.check(f"{number}.png in the project", any(p.name == f"{number}.png" for p in job["project"].rglob("*.png")), "")
    tool_used(ctx, job, "view_image")


@row("H-047", "Job: ask_person shows a card in the chat; the chosen option reaches the job")
def h047(ctx):
    n = nonce(ctx)
    request = (f"Crea un progetto «convertitore-{n}» con uno script che converte temperature. Prima di scrivere il codice "
               "chiedimi se deve convertire da Celsius a Fahrenheit o al contrario.")
    since = time.time() - 2
    new_session(ctx)
    cm.project_on(ctx, True)
    try:
        turn = send(ctx, request, timeout=600)
    finally:
        cm.project_on(ctx, False)
    asked = ctx.d.wait(lambda: next((intents({"recs": read_journal(p)}, "ask_person") for p in journals(since)
                                     if intents({"recs": read_journal(p)}, "ask_person")), None), 15 * 60, every=5)
    if not asked and not ctx.d.dry:
        job = job_for(ctx, request[:60], since, timeout=JOB_LIMIT_S)
        finish(ctx, turn.question, "domanda")
        raise NotRun(f"the model did not call ask_person (used {dict(tools_of(job))})")
    options = (asked[0].get("args") or {}).get("options") or ["Fahrenheit"] if asked else ["Fahrenheit"]
    # The card is in the chat page (chat-cards.js), never a native sheet (founder request 2026-11-05).
    card = ctx.d.wait(lambda: ctx.d.find("AXButton", "=" + ctx.L("Decidi tu"), window=WORK, web=True, limit=1), 30)
    shown = [o for o in options if ctx.d.find("AXButton", "=" + o, window=WORK, web=True, limit=1)]
    native = "Decidi tu" in " ".join(ctx.d.texts(window=WORK, sheet=True))
    ctx.check("the card in the chat shows «Decidi tu» and the options", (card and shown == options and not native) or ctx.d.dry,
              f"options {options}, shown {shown}, native sheet {native}")
    choice = options[-1]
    ctx.d.press("AXButton", "=" + choice, window=WORK, web=True, required=False)
    gone = ctx.d.dry or ctx.d.wait(lambda: not ctx.d.find("AXButton", "=" + ctx.L("Decidi tu"), window=WORK, web=True, limit=1), 8)
    ctx.check(f"pressing «{choice}» closes the card", gone, "")
    line = ctx.d.dry or ctx.d.wait(lambda: ctx.d.find("*", "=" + ctx.L("Hai scelto"), window=WORK, web=True, limit=1), 8)
    ctx.check("the card leaves the line «Hai scelto»", line, "")
    job = job_for(ctx, request[:60], since)
    call = asked[0].get("call_id") if asked else None
    answered = [r for r in (job or {}).get("recs", []) if r.get("kind") == "result" and r.get("call_id") == call
                and (r.get("summary") or {}).get("answer") == choice]
    ctx.check(f"the job got «{choice}» (its journal's result)", answered or ctx.d.dry, short(json.dumps(answered[:1], ensure_ascii=False), 160))
    ctx.check("job delivered", end_of(job).get("outcome") == "delivered" or ctx.d.dry, json.dumps(end_of(job).get("outcome")))
    finish(ctx, turn.question, "domanda")


@row("H-048", "Job: notebook_edit changes one cell of a notebook, the others stay")
def h048(ctx):
    a, b, n = ctx.rng.randint(12, 60), ctx.rng.randint(3, 9), nonce(ctx)
    turn, job = run_job(ctx, f"Crea un progetto «quaderno-{n}» con un notebook Jupyter calcoli.ipynb di tre celle: un titolo "
                             f"in markdown, una cella che assegna a = {a} e una che stampa a * 2. Poi modifica solo la terza "
                             f"cella perché stampi a * {b}.")
    if job:
        nb = next(iter(job["project"].rglob("calcoli.ipynb")), None)
        cells = json.loads(nb.read_text()).get("cells", []) if nb else []
        src = ["".join(c.get("source", [])) if isinstance(c.get("source"), list) else c.get("source", "") for c in cells]
        ctx.check("calcoli.ipynb has three cells", len(cells) == 3, f"{len(cells)} cells")
        ctx.check(f"cell 2 assigns a = {a}", len(src) > 1 and re.search(rf"a\s*=\s*{a}\b", src[1]), short(src[1] if len(src) > 1 else ""))
        ctx.check(f"cell 3 prints a * {b}", len(src) > 2 and re.search(rf"a\s*\*\s*{b}\b", src[2]), short(src[2] if len(src) > 2 else ""))
    tool_used(ctx, job, "notebook_edit")


@row("H-049", "Job: connector_write asks with the connector card for each write")
def h049(ctx):
    raise NotRun("needs the operator: a write goes to a real connected service and its card must be answered by the person")


@row("H-050", "Job: read_file on an attached recording returns its transcript")
def h050(ctx):
    if ctx.d.dry:
        path, words = ctx.run_dir / "riunione.m4a", ["girasole", "lanterna"]
    else:
        path, words, _ = hf.speech(ctx.rng, ctx.run_dir, f"riunione-{nonce(ctx)}")
    ctx.result.evidence.append(path.name)
    n = nonce(ctx)
    turn, job = run_job(ctx, f"Crea un progetto «verbale-{n}» con un file verbale.md che riporta le due parole chiave dette "
                             "nella registrazione allegata.", file=path)
    if job:
        md = next(iter(job["project"].rglob("verbale.md")), None)
        text = md.read_text().lower() if md else ""
        for w in words:
            ctx.check(f"verbale.md has «{w}»", heard(w, text), short(text, 120))
    tool_used(ctx, job, "read_file", lambda c: Path(str((c.get("args") or {}).get("path", ""))).suffix in (".m4a", ".wav", ".mp3"))


# =================================================================================================
# Cloud models (budget: 20 USD in all; each row a few cents at most)
# =================================================================================================

def cloud_model(ctx, provider_words=("Haiku",)) -> str:
    labels = sc.cloud_labels()
    if not labels:
        raise NotRun("no cloud model turned on in cloud.json (the operator's keys)")
    if sc.budget_left_usd() < 0.10:
        raise NotRun(f"cloud budget left {sc.budget_left_usd():.2f} USD")
    label = next((l for l in labels if any(w in l for w in provider_words)), None)
    if not label:
        raise NotRun(f"no cloud model with {provider_words} among {labels}")
    items = sc.selector_items(ctx)
    item = next((i for i in items if label in i), label)
    if not sc.choose(ctx, item) and not ctx.d.dry:
        raise sc.Blocked(f"could not choose {item}")
    return item


@row("H-060", "Cloud chat model uses Arc's tools: write_file makes a file card")
def h060(ctx):
    new_session(ctx)
    original = sc.selector_choice(ctx)
    item = cloud_model(ctx)
    word, n = ctx.rng.choice(hf.WORDS), nonce(ctx)
    egress = ctx.egress.mark()
    try:
        turn = send(ctx, f"Scrivimi un file promemoria-{n}.txt che contenga soltanto la parola {word}.", timeout=180)
        calls = [r for r in ctx.egress.records(egress) if r.get("outcome") == "ok"]
        ctx.check(f"answered by {item} (cloud-egress.jsonl ok)", calls or ctx.d.dry,
                  "; ".join(f"{r.get('provider')} {r.get('model')} {r.get('cost_usd')} $" for r in calls))
        card = ctx.d.wait(lambda: ctx.d.find("*", f"~promemoria-{n}", window=WORK, web=True, limit=1), 20)
        saved = json.dumps(cm.webui_chat(turn.question[:40]) or {}, ensure_ascii=False) if not ctx.d.dry else ""
        tool = re.search(r"write_file", saved) is not None
        ctx.check(f"file card promemoria-{n}.txt in the answer", card or ctx.d.dry,
                  f"write_file in the saved chat: {tool}; name in the saved chat: {f'promemoria-{n}' in saved}; «{short(turn.answer)}»")
    finally:
        if original:
            sc.choose(ctx, original)
        ctx.d.key(KEY_ESCAPE)
    finish(ctx, turn.question, "cloud-file")


@row("H-061", "Cloud chat, project request without the folder's consent: stays on the Mac and says why")
def h061(ctx):
    new_session(ctx)
    original = sc.selector_choice(ctx)
    item = cloud_model(ctx)
    n, since = nonce(ctx), time.time() - 2
    request = f"Crea un progetto «saluti-{n}» con un file ciao.txt che contiene la riga ciao {ctx.rng.choice(hf.WORDS)}."
    try:
        cm.project_on(ctx, True)
        turn = send(ctx, request, timeout=600)
        cm.project_on(ctx, False)
        job = job_for(ctx, request[:50], since)
        turn.answer = ctx.answer_after(turn.question)
        ctx.check("note «Il progetto è rimasto sul Mac … serve il tuo consenso»", "consenso" in turn.answer or ctx.d.dry, short(turn.answer))
        model = next((r.get("model") for r in (job or {}).get("recs", []) if r.get("kind") == "job_start"), "")
        ctx.check("the job ran on a local model", ctx.d.dry or (model and not model.startswith("cloud/")), f"job model {model!r} ({item})")
    finally:
        if original:
            sc.choose(ctx, original)
        ctx.d.key(KEY_ESCAPE)
    finish(ctx, turn.question, "cloud-progetto")


@row("H-062", "Cloud job with the folder's consent: the job's calls go to the cloud model")
def h062(ctx):
    raise NotRun("needs the operator: consent to send a project folder off the Mac is the person's decision")


@row("H-063", "Regression 2026-11-02: an xAI answer is counted in the budget (tokens and cost above 0)")
def h063(ctx):
    new_session(ctx)
    original = sc.selector_choice(ctx)
    item = cloud_model(ctx, ("Grok",))
    question, product = ka.arithmetic(ctx.rng)
    egress = ctx.egress.mark()
    try:
        turn = send(ctx, question, timeout=120)
        calls = [r for r in ctx.egress.records(egress) if r.get("provider") == "xai"]
        ctx.check(f"{item}: exact product", ka.has_number(turn.answer, product), short(turn.answer))
        ctx.check("xai egress with input tokens > 0 and cost > 0",
                  ctx.d.dry or any((r.get("input_tokens") or 0) > 0 and (r.get("cost_usd") or 0) > 0 for r in calls),
                  "; ".join(f"{r.get('input_tokens')} tok {r.get('cost_usd')} $" for r in calls))
    finally:
        if original:
            sc.choose(ctx, original)
        ctx.d.key(KEY_ESCAPE)
    finish(ctx, turn.question, "xai")


# =================================================================================================
# Routing, saved answers, prewarm
# =================================================================================================

def doc_file(ctx, kb: int, name: str):
    text, facts = ka.long_document(ctx.rng, kb)
    return save(ctx, f"{name}-{nonce(ctx)}.txt", text), facts


@row("H-070", "A question on an attached text document is routed by rule, in under 1.5 s")
def h070(ctx):
    path, facts = doc_file(ctx, 24, "diario")
    q, a = ctx.rng.choice(facts)
    turn = ask_about(ctx, path, q)
    route(ctx, turn)
    ctx.check(f"«{q}» → {a}", ka.has_text(turn.answer, a), short(turn.answer))
    finish(ctx, turn.question, "regola-doc")


@row("H-071", "Regression final28d: several questions plus «Rispondi in tre righe.» go by rule")
def h071(ctx):
    path, facts = doc_file(ctx, 40, "cronaca")
    picked = ctx.rng.sample(facts, 3)
    turn = ask_about(ctx, path, " ".join(q for q, _ in picked) + " Rispondi in tre righe.")
    route(ctx, turn)
    for q, a in picked:
        ctx.check(f"«{q}» → {a}", ka.has_text(turn.answer, a), short(turn.answer))
    finish(ctx, turn.question, "regola-tre")


@row("H-072", "A table question in any wording is the chat by rule, never run_command")
def h072(ctx):
    text, totals = ka.utility_csv(ctx.rng)
    path = save(ctx, f"utenze-casa-{nonce(ctx)}.csv", text)
    turn = ask_about(ctx, path, "Mi fai vedere com'è andata con le bollette anno per anno?")
    route(ctx, turn)
    ctx.check("route chat", turn.route == "chat" or ctx.d.dry, turn.summary())
    for year, total in totals.items():
        ctx.check(f"{year}: {hf.it(total)}", near(turn.answer, total), short(turn.answer))
    finish(ctx, turn.question, "regola-tab")


@row("H-073", "Regression final28l: a follow-up on an attached document answers (no «No user query found»)")
def h073(ctx):
    path, facts = doc_file(ctx, 30, "registro-faro")
    (q1, a1), (q2, a2) = ctx.rng.sample(facts, 2)
    t1 = ask_about(ctx, path, q1)
    ctx.check(f"first: {a1}", ka.has_text(t1.answer, a1), short(t1.answer))
    t2 = send(ctx, f"E poi: {q2[0].lower()}{q2[1:]}", timeout=300)
    ctx.check(f"follow-up: {a2}", ka.has_text(t2.answer, a2), short(t2.answer))
    ctx.check("follow-up succeeded, no «No user query found»", t2.outcome == "succeeded" and "No user query" not in t2.answer,
              t2.summary())
    finish(ctx, t1.question, "seguito")


def saved_answer(marker: str) -> str | None:
    """The saved content of the answer after the message holding `marker` (webui.db, read-only)."""
    con = sqlite3.connect(f"file:{WEBUI_DB}?mode=ro", uri=True, timeout=5)
    try:
        for (blob,) in con.execute("SELECT chat FROM chat WHERE chat LIKE ? ORDER BY updated_at DESC LIMIT 3", (f"%{marker}%",)):
            msgs = json.loads(blob).get("history", {}).get("messages", {})
            asked = [m for m in msgs.values() if marker in (m.get("content") or "")]
            for m in msgs.values():
                if asked and m.get("parentId") == asked[0].get("id") and m.get("role") == "assistant":
                    return m.get("content") or ""
    finally:
        con.close()
    return None


@row("H-074", "Regression final28j: a saved answer keeps its line breaks after the chat is reopened")
def h074(ctx):
    a = ctx.rng.randint(3, 9)
    new_session(ctx)
    turn = send(ctx, f"Fammi una tabella markdown con i numeri da 1 a {a} e i loro cubi.", timeout=240)
    content = saved_answer(turn.question[:40]) if not ctx.d.dry else ""
    ctx.check("webui.db: the saved answer has its newlines", ctx.d.dry or (content and content.count("\n") >= a),
              f"{(content or '').count(chr(10))} newlines for {a} rows")
    new_session(ctx)
    ctx.d.press("AXButton", "^" + turn.question[:30], window=WORK, required=False)
    time.sleep(2.5)
    lines = ctx.page_texts()
    pipes = [l for l in lines if l.count("|") > 3]
    ctx.check("reopened: the table shows as rows, not one line of pipes", not pipes and (ctx.d.dry or str(a ** 3) in "\n".join(lines)),
              short(pipes[0] if pipes else f"{len(lines)} texts", 160))
    finish(ctx, turn.question, "a-capo")


@row("H-075", "The prewarm is off by default: an attached document is not read ahead")
def h075(ctx):
    try:
        on = json.loads((SUPPORT / "arc-settings.json").read_text()).get("prewarm_documents") is True
    except (OSError, ValueError):
        on = False
    ctx.check("arc-settings.json does not turn prewarm_documents on", not on, "")
    path, facts = doc_file(ctx, 30, "manuale")
    host, engine = log_since(HOST_LOG), ctx.engine.mark()
    new_session(ctx)
    ctx.note("attached", attach(ctx, path))
    ctx.d.wait(lambda: any("prewarm of" in l for l in host.lines()), 30)
    ctx.check("host log «prewarm of <file>: off»", ctx.d.dry or any("prewarm of" in l and ": off" in l for l in host.lines()),
              short(next((l for l in host.lines() if "prewarm" in l), "no prewarm line"), 200))
    ctx.check("engine log: no «prewarm … starts reading»", not any("prewarm" in l and "starts reading" in l for l in ctx.engine.lines(engine)), "")
    q, a = ctx.rng.choice(facts)
    turn = send(ctx, q, timeout=300)
    ctx.check(f"«{q}» → {a}", ka.has_text(turn.answer, a), short(turn.answer))
    finish(ctx, turn.question, "prewarm")


@row("H-076", "Regression final27: while a chat answers, the status bar and Attività di Arc «IN CORSO» agree")
def h076(ctx):
    new_session(ctx)
    # Six hundred words: two hundred (≈5 s on Heavy) could end before the page opened (final28r).
    text = f"{TEST_PREFIX} Scrivi un racconto di circa seicento parole su un faro e un gabbiano."
    ctx.type_in_composer(text)
    since = ctx.events.mark()
    ctx.submit(text, since, "typed")
    ctx.d.wait(lambda: any(r.get("event") == "first_content" for r in ctx.events.records(since)), 60)
    bar = ctx.d.find("AXStaticText", "v~" + ctx.L("Arc al lavoro"), window=WORK, limit=1)
    cm.open_activity(ctx)
    # The card's detail is a static text: its words are its value, not its title (final28s showed
    # «IN CORSO | Arc | … | Risponde in chat · In attesa della risposta.» while find("~…") found nothing).
    listed = ctx.d.wait(lambda: ctx.d.find("*", "~" + ctx.L("Risponde in chat"), limit=1)
                        or any(ctx.L("Risponde in chat") in t for t in cm.jobs_text(ctx)), 8)
    ended = any(r.get("event") == "terminal" for r in ctx.events.records(since))
    texts = cm.jobs_text(ctx)
    at = next((i for i, t in enumerate(texts) if t == ctx.L("IN CORSO")), 0)
    ctx.note("Attività di Arc", short(" | ".join(texts[at:]), 240))
    cm.close_activity(ctx)
    invalid = not listed and ended and not ctx.d.dry
    if not invalid:
        ctx.check("status bar «Arc al lavoro» while it answers", bar or ctx.d.dry, "")
        ctx.check("Attività di Arc lists «Arc · Risponde in chat»", listed or ctx.d.dry, "")
    ctx.d.wait(lambda: any(r.get("event") == "terminal" for r in ctx.events.records(since)), 240)
    ctx.work_window()
    finish(ctx, text, "in-corso")
    if invalid:
        raise Blocked("the answer ended before Attività di Arc showed: nothing was in progress to list")


@row("H-077", "Regression final27 21:56: searching the model selector shows no Ollama «Scarica» row")
def h077(ctx):
    new_session(ctx)
    sc.selector_items(ctx)
    query = f"grok{ctx.rng.randint(10, 99)}"
    # The open list keeps the keyboard focus in its own search box, which has no name in the
    # accessibility tree (night run 2026-11-04: «search field was not found»): type as a person does.
    ctx.d.type(query)
    typed = ctx.d.wait(lambda: ctx.d.find("AXTextField", "v~" + query, window=WORK, web=True, limit=1), 4)
    if not typed and not ctx.d.dry:
        ctx.d.key(KEY_ESCAPE)
        raise Blocked(f"«{query}» did not reach the selector's search box")
    time.sleep(1.5)
    rows = [r.get("desc") or r.get("title") or "" for r in ctx.d.find("*", "~Scarica", window=WORK, web=True)]
    ctx.check(f"no «Scarica» / Ollama row after typing «{query}»", not rows, "; ".join(rows[:3]))
    ctx.d.key(KEY_ESCAPE)


# =================================================================================================
# Memory plan and memory
# =================================================================================================

def loaded_models() -> list[str]:
    try:
        data = json.loads(urllib.request.urlopen(cg.engine_address.url() + "/api/ps", timeout=5).read())
        return [m.get("name") or m.get("model") or "" for m in data.get("models", [])]
    except Exception:
        return []


@row("H-080", "Memory plan: with Arc idle, Heavy is resident first (Light beside it when it fits)")
def h080(ctx):
    models = loaded_models()
    swap = sc.swap_used_mb() / 1024
    ctx.check("Heavy (qwen3.6 35b) resident", ctx.d.dry or any("35b" in m or "qwen3.6" in m for m in models),
              f"{', '.join(models) or 'none'}; swap {swap:.1f} GB")
    unloads = [l for l in Tail(SUPPORT / "engine.log").lines(0)[-4000:] if "qwen3.6" in l and "unloaded" in l]
    ctx.note("last Heavy unload in engine.log", short(unloads[-1] if unloads else "none", 200))
    plan = [l for l in Tail(SUPPORT / "engine.log").lines(0)[-4000:] if "plan" in l.lower() and "heavy" in l.lower()]
    ctx.note("engine plan line", short(plan[-1] if plan else "none", 200))


@row("H-081", "Regression final28b: indexing a long document waits for room, never a loop of refusals")
def h081(ctx):
    path, facts = doc_file(ctx, 90, "relazione")
    engine = ctx.engine.mark()
    new_session(ctx)
    ctx.note("attached", attach(ctx, path))
    ctx.d.wait(lambda: False, 60)  # indexing time, in the background
    lines = [l for l in ctx.engine.lines(engine) if "embedding" in l and ("not loaded" in l or "servono" in l or "needed" in l)]
    same = Counter(re.sub(r"^\S+\s+\S+\s+", "", l) for l in lines).most_common(1)
    ctx.check("at most 3 refusals of the documents model, none repeated", len(lines) <= 3 and (not same or same[0][1] <= 2),
              f"{len(lines)} lines; {short(lines[-1] if lines else '', 160)}")
    q, a = ctx.rng.choice(facts)
    turn = send(ctx, q, timeout=420)
    ctx.check(f"«{q}» → {a}", ka.has_text(turn.answer, a), short(turn.answer))
    finish(ctx, turn.question, "indice")


@row("H-082", "Regression final27 14:05: «Tieni a mente che…» makes one memory proposal, not two")
def h082(ctx):
    fact = f"preferisco i grafici a barre orizzontali con etichette {ctx.rng.choice(hf.WORDS)}"
    folder = SUPPORT / "memory"
    # Ten proposals waiting refuse the next (personal_memory.rs MAX_PENDING): final28r found ten left
    # by earlier runs of this row, so the measurement says nothing then.
    waiting = [e for p in (folder.glob("*.json") if folder.exists() else []) for e in json.loads(p.read_text() or "{}").get("entries", [])
               if not e.get("confirmed")]
    if len(waiting) >= 10 and not ctx.d.dry:
        raise Blocked(f"Memoria already holds {len(waiting)} proposals waiting: a new one is refused by design (MAX_PENDING)")
    since = time.time() - 2
    new_session(ctx)
    # Without «[prova]» in front: a proposal is recognised only at the message's start
    # (personal_memory.rs proposed_statement); pass 4 found 0 proposals for that reason.
    turn = cm.send_raw(ctx, f"Tieni a mente che {fact}.", timeout=180)
    ctx.note("answer", short(turn.answer))
    ctx.d.wait(lambda: False, 30)  # the proposal is written after the answer
    hits = 0
    for p in folder.rglob("*.json") if folder.exists() else []:
        if p.stat().st_mtime >= since:
            hits += p.read_text(errors="replace").count(fact.split(" etichette ")[1])
    ctx.check("exactly one proposal holds the fact", ctx.d.dry or hits == 1, f"{hits} occurrences in memory/*.json")
    finish(ctx, turn.question, "memoria")
    ctx.note("cleanup", f"this row's proposal «{fact}»: " + delete_own_proposal(ctx, fact))


def delete_own_proposal(ctx, fact: str) -> str:
    """The row's own proposal deleted on the Memoria page («Elimina: …», then the alert's Elimina), so
    the next runs find room (final28r: ten left by earlier runs refused the eleventh)."""
    if ctx.d.dry:
        return "dry"
    entries = lambda: [e for p in (SUPPORT / "memory").glob("*.json") for e in json.loads(p.read_text() or "{}").get("entries", [])]
    texts = [e.get("text", "") for e in entries() if not e.get("confirmed") and fact.split(" etichette ")[1] in e.get("text", "")]
    if not texts:
        return "none to delete"
    ctx.work_window()
    ctx.d.press("AXButton", "=" + ctx.L("Memoria"), window=WORK, required=False)
    time.sleep(1.5)
    for text in texts:
        ctx.d.press("AXButton", "=" + ctx.L("Elimina: ") + text, window=WORK, required=False)
        alert = ctx.d.wait(lambda: [r for r in ctx.d.find("AXButton", "=" + ctx.L("Elimina"), limit=5) if r.get("window") != WORK], 5) or []
        if alert:
            ctx.d.press("AXButton", "=" + ctx.L("Elimina"), window=alert[0]["window"], required=False)
    gone = ctx.d.wait(lambda: not any(e.get("text") in texts for e in entries()), 8)
    ctx.d.press("AXButton", "=" + ctx.L("Torna alla conversazione"), window=WORK, required=False)
    return "deleted" if gone else f"still there ({texts}): delete it on the Memoria page"


# =================================================================================================
# English mode for the new texts (each row switches to English and back)
# =================================================================================================

def in_english(ctx, body) -> None:
    """English for the row, Italian again after it. The language is read from the app's menus each
    time (common.running_language), never trusted from the driver: on 2026-11-04 a restart came back
    in Italian while the driver said English, and every later row looked for English titles."""
    ctx.d.language = cmn.running_language(ctx)
    if ctx.d.language != "it":
        raise NotRun("Earendel runs in English already: the row starts from Italian")
    try:
        sc._switch_language(ctx, "English", "en")
        ctx.d.language = cmn.running_language(ctx) if not ctx.d.dry else "en"
        if ctx.d.language != "en":
            raise Blocked("«Riavvia ora» with English chosen came back in Italian")
        body()
    finally:
        ctx.d.language = cmn.running_language(ctx) if not ctx.d.dry else ctx.d.language
        if ctx.d.language == "en":
            sc._switch_language(ctx, "Italiano", "it")
            ctx.d.language = cmn.running_language(ctx) if not ctx.d.dry else "it"


@row("H-090", "English: Capabilities lists «Query tables» for query_table")
def h090(ctx):
    def body():
        ctx.work_window()
        ctx.d.press("AXButton", "=Capabilities", window=WORK, required=False)
        found = ctx.d.wait(lambda: ctx.d.find("*", "~Query tables", limit=1), 8)
        ctx.check("«Query tables» on the Capabilities page", found or ctx.d.dry, "")
        ctx.check("no «Interrogare tabelle» left", not ctx.d.find("*", "~Interrogare tabelle", limit=1), "")
    in_english(ctx, body)


@row("H-091", "English: a table answer in English with exact figures")
def h091(ctx):
    path, truth = ledger_file(ctx, "sales")
    def body():
        turn = ask_about(ctx, path, "How much did I invoice in total for each category in 2024?")
        for (cat, y), total in sorted(truth["by_cat_year"].items()):
            if y == 2024:
                ctx.check(f"{cat} 2024: {total}", near(turn.answer, total), short(turn.answer))
        ctx.check("answer in English", not italian_question(turn.answer), short(turn.answer))
        finish(ctx, turn.question, "en-table")
    in_english(ctx, body)


@row("H-092", "English: a table that cannot be prepared is explained in English")
def h092(ctx):
    path = ctx.run_dir / f"quote-{nonce(ctx)}.xlsx"
    hf.corrupt_workbook(ctx.rng, path)
    ctx.result.evidence.append(path.name)
    def body():
        turn = ask_about(ctx, path, "What is the total of the Amount column in this sheet?")
        ctx.check("no Italian «Non riesco a preparare la tabella»", "Non riesco a preparare" not in turn.answer, short(turn.answer))
        ctx.check("an English reason, no figure", re.search(r"\b(cannot|can't|could not|unable)\b", turn.answer, re.I)
                  and not figures(turn.answer), short(turn.answer))
        finish(ctx, turn.question, "en-broken")
    in_english(ctx, body)


@row("H-093", "English: a cloud answer's note «Answer from … left the Mac» (one short cloud call)")
def h093(ctx):
    def body():
        new_session(ctx)
        original = sc.selector_choice(ctx)
        cloud_model(ctx)
        question, product = ka.arithmetic(ctx.rng)
        try:
            turn = send(ctx, question.replace("Quanto fa", "What is") if "Quanto fa" in question else question, timeout=120)
            ctx.check("no Italian «Risposta da … è uscita dal Mac»", "Risposta da" not in turn.answer, short(turn.answer))
            ctx.check("exact product", ka.has_number(turn.answer, product), short(turn.answer))
        finally:
            if original:
                sc.choose(ctx, original)
            ctx.d.key(KEY_ESCAPE)
        finish(ctx, turn.question, "en-cloud")
    in_english(ctx, body)


@row("H-094", "Job: ask_person's free field: the person's own words reach the job")
def h094(ctx):
    n = nonce(ctx)
    words = f"Kelvin, con il nome scala-{n}"
    request = (f"Crea un progetto «scale-{n}» con uno script che converte temperature. Prima di scrivere il codice "
               "chiedimi in quale scala deve convertire, proponendomi Celsius o Fahrenheit.")
    since = time.time() - 2
    new_session(ctx)
    cm.project_on(ctx, True)
    try:
        turn = send(ctx, request, timeout=600)
    finally:
        cm.project_on(ctx, False)
    asked = ctx.d.wait(lambda: next((intents({"recs": read_journal(p)}, "ask_person") for p in journals(since)
                                     if intents({"recs": read_journal(p)}, "ask_person")), None), 15 * 60, every=5)
    if not asked and not ctx.d.dry:
        job = job_for(ctx, request[:60], since, timeout=JOB_LIMIT_S)
        finish(ctx, turn.question, "domanda")
        raise NotRun(f"the model did not call ask_person (used {dict(tools_of(job))})")
    field = ctx.L("Oppure scrivi la tua risposta…")
    card = ctx.d.wait(lambda: ctx.d.find("AXTextField", "=" + field, window=WORK, web=True, limit=1), 30)
    ctx.check("the card has the free field", card or ctx.d.dry, field)
    ctx.d.focus("AXTextField", "=" + field, window=WORK, web=True, required=False)
    ctx.d.type(words)
    ctx.d.key(KEY_RETURN)
    line = ctx.d.dry or ctx.d.wait(lambda: ctx.d.find("*", "=" + ctx.L("Hai risposto"), window=WORK, web=True, limit=1), 10)
    ctx.check("the card leaves the line «Hai risposto»", line, "")
    job = job_for(ctx, request[:60], since)
    call = asked[0].get("call_id") if asked else None
    answered = [r for r in (job or {}).get("recs", []) if r.get("kind") == "result" and r.get("call_id") == call
                and (r.get("summary") or {}).get("answer") == words and (r.get("summary") or {}).get("written") is True]
    ctx.check(f"the job got «{words}» as written words", answered or ctx.d.dry, short(json.dumps(answered[:1], ensure_ascii=False), 160))
    ctx.check("job delivered", end_of(job).get("outcome") == "delivered" or ctx.d.dry, json.dumps(end_of(job).get("outcome")))
    finish(ctx, turn.question, "domanda")


@row("H-095", "Files: switching chat with an unsaved file asks on a sheet (Save, Don't Save, Cancel)")
def h095(ctx):
    raise NotRun("needs the operator: edit a project file in Files, then switch chat by the sidebar, a session tab, ⌃Tab, ⌘N "
                 "and a link in the chat; Cancel stays (chat, tab, edit), Don't Save and Save go, and Files then shows the "
                 "new chat's project")


@row("H-096", "Files: Edit › Find…, Find Next, Find Previous, Go to Line… and View › Wrap lines act on the editor")
def h096(ctx):
    raise NotRun("needs the operator: open a file in Files; press ⌘F, ⌘G, ⇧⌘G, ⌘L and ⌥⌘Z with the focus in the editor and "
                 "in the tree, and pick the same items from the menu bar; with the focus in the chat they are greyed out")
