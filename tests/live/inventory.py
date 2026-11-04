"""Runs the inventory of live controls (output/final26-inventario.md), one check per row ID.

Each part is a module `tests/live/inventory_parts/part_<letter>.py` that defines

    CHECKS = [Row("A-001", "Impostazioni… (⌘,)", run), ...]

where `run(ctx)` drives the real app through the suite's driver and returns `(status, evidence)`:
status is "PASS", "FAIL", "NOT_RUN" (with the reason: founder-only, needs voice, needs an account)
or "CHANGED" (the row no longer matches the app: evidence says what the app does now). A check may
raise livekit.Blocked (the app could not be driven) or livekit.PersonBack (someone is at the Mac:
the run stops and can be resumed with --from).

Usage: python3 tests/live/inventory.py --part A [--from A-031] [--only A-001,A-002] [--dry-run] [--foreground]
Results: output/live/inventory/<part>.jsonl (one line per row, appended; the last line for an ID
wins) and output/live/inventory/<part>.md, rebuilt from the jsonl after every row. A dry run writes
under output/live/inventory/dry/, never over the live results."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import random
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenarios as sc  # noqa: E402
from livekit import ROOT, Blocked, Driver, PersonBack, Result  # noqa: E402

STATUSES = ("PASS", "FAIL", "NOT_RUN", "CHANGED", "BLOCKED")


@dataclass
class Row:
    id: str
    title: str
    run: Callable[[sc.Ctx], tuple[str, str]]


def load(part: str) -> list[Row]:
    module = importlib.import_module(f"inventory_parts.part_{part.lower()}")
    return list(module.CHECKS)


TIDY = '''tell application "System Events" to tell process "Earendel"
set n to 0
repeat 6 times
  set ds to (every window whose subrole is "AXDialog")
  set found to false
  repeat with d in ds
    if exists button "Annulla" of d then
      click button "Annulla" of d
      set n to n + 1
      set found to true
      exit repeat
    end if
  end repeat
  if not found then
    repeat with w in (every window)
      if exists sheet 1 of w then
        set s to sheet 1 of w
        if exists button "Annulla" of s then
          click button "Annulla" of s
          set n to n + 1
          set found to true
        else if exists button "Lascia così" of s then
          click button "Lascia così" of s
          set n to n + 1
          set found to true
        end if
        if found then exit repeat
      end if
    end repeat
  end if
  if not found then exit repeat
  delay 0.4
end repeat
set p to count of (every window whose name is "Apri")
return (n as text) & " " & (p as text)
end tell'''


def tidy(ctx) -> str:
    """Cancels what a row left open (never confirms): dialogs through «Annulla», open panels through
    Esc. Night of 2026-11-03: three «Eliminare questo ricordo?», «Installare il connettore di
    Blender?» and three «Apri» panels left by part D disabled every menu of part E."""
    if ctx.d.dry:
        return ""
    import subprocess
    done = subprocess.run(["osascript", "-e", TIDY], capture_output=True, text=True).stdout.split()
    cancelled, panels = (int(done[0]), int(done[1])) if len(done) == 2 else (0, 0)
    for _ in range(panels):
        subprocess.run(["osascript", "-e", 'tell application "System Events" to tell process "Earendel"\n'
                        'set frontmost to true\nperform action "AXRaise" of window "Apri"\nend tell'],
                       capture_output=True)
        time.sleep(0.5)
        ctx.d.key(53)  # Esc
        time.sleep(0.6)
    return f"tidied {cancelled} dialog(s), {panels} panel(s)" if cancelled or panels else ""


def write_md(out: Path, part: str) -> None:
    rows = {}
    for line in (out / f"{part}.jsonl").read_text().splitlines():
        r = json.loads(line)
        rows[r["id"]] = r
    counts = {s: sum(1 for r in rows.values() if r["status"] == s) for s in STATUSES}
    lines = [f"# Inventory part {part}", "", " · ".join(f"{s} {n}" for s, n in counts.items() if n), "",
             "| ID | Control | Result | Time | Evidence |", "|---|---|---|---|---|"]
    for r in sorted(rows.values(), key=lambda r: r["id"]):
        ev = r["evidence"].replace("|", "/").replace("\n", " ")[:300]
        lines.append(f"| {r['id']} | {r['title']} | {r['status']} | {r['at']} ({r['seconds']:.1f} s) | {ev} |")
    (out / f"{part}.md").write_text("\n".join(lines) + "\n")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--part", required=True)
    p.add_argument("--from", dest="start", default="")
    p.add_argument("--only", default="")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--foreground", action="store_true")
    a = p.parse_args(argv)
    part = a.part.upper()
    rows = load(part)
    if a.only:
        wanted = set(a.only.split(","))
        rows = [r for r in rows if r.id in wanted]
    elif a.start:
        rows = [r for r in rows if r.id >= a.start]
    out = ROOT / "output" / "live" / "inventory"
    if a.dry_run:  # 2026-11-05: 53 dry lines once overwrote the live results (the last line for an ID wins)
        out = out / "dry"
    out.mkdir(parents=True, exist_ok=True)
    run_dir = out / f"{part}-{time.strftime('%Y%m%d_%H%M%S')}"
    run_dir.mkdir()
    opts = sc.Options(dry=a.dry_run, foreground=a.foreground,
                      idle_min_s=float(os.environ.get("LIVE_IDLE_MIN_S", 60)))
    d = Driver(dry=a.dry_run, foreground=a.foreground)
    ctx = sc.Ctx(d=d, opts=opts, run_dir=run_dir, run_id="i" + part.lower() + time.strftime("%H%M"),
                 rng=random.Random(int(time.time())))
    for row in rows:
        ctx.result = Result(name=row.id, title=row.title)
        t0 = time.monotonic()
        try:
            status, evidence = row.run(ctx)
        except PersonBack as e:
            print(f"STOPPED at {row.id}: {e}. Resume with --from {row.id}")
            return 3
        except Blocked as e:
            status, evidence = "BLOCKED", f"could not drive the app: {e}"
        except Exception as e:  # a check's own bug: recorded, the run goes on
            status, evidence = "BLOCKED", f"check error: {e!r} {traceback.format_exc(limit=2)[-300:]}"
        if status not in STATUSES:
            status, evidence = "BLOCKED", f"unknown status {status!r}: {evidence}"
        try:
            left = tidy(ctx)
        except Exception as e:  # tidying must never stop the run
            left = f"tidy failed: {e!r}"
        if left:
            evidence = f"{evidence} [left open: {left}]"
        rec = {"id": row.id, "title": row.title, "status": status, "evidence": evidence,
               "at": time.strftime("%H:%M:%S"), "seconds": time.monotonic() - t0, "dry": a.dry_run}
        with (out / f"{part}.jsonl").open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        write_md(out, part)
        print(f"{row.id} {status} {evidence[:160]}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
