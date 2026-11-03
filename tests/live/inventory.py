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
wins) and output/live/inventory/<part>.md, rebuilt from the jsonl after every row."""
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
        rec = {"id": row.id, "title": row.title, "status": status, "evidence": evidence,
               "at": time.strftime("%H:%M:%S"), "seconds": time.monotonic() - t0, "dry": a.dry_run}
        with (out / f"{part}.jsonl").open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        write_md(out, part)
        print(f"{row.id} {status} {evidence[:160]}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
