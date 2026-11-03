"""Runs the live scenarios against the running Earendel.app and writes a dated report.

Called by run.sh (which builds the Swift driver first). Exit codes: 0 every scenario passed or
was skipped, 1 a check failed, 2 refused to start, 3 something could not be driven (BLOCKED) or the
app answered but the suite did not see it (UNSEEN),
4 a --foreground run stopped because someone came back to the Mac.
"""

from __future__ import annotations

import argparse
import os
import random
import secrets
import shutil
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scenarios as sc  # noqa: E402
from livekit import (ROOT, TOOL, Blocked, PersonBack, Driver, Result, Skipped, Tail, Unseen, EVENTS, defaults_read,  # noqa: E402
                     open_requests, other_model_jobs, swap_used_mb, write_report)


def preflight(d: Driver, ctx: sc.Ctx, opts: sc.Options) -> list[str]:
    """Reasons not to start; empty when the Mac is free for one live run."""
    reasons = []
    jobs = other_model_jobs()
    if jobs:
        reasons.append("another model job is running: " + "; ".join(j[:120] for j in jobs))
    if opts.launch and not (Path(opts.launch) / "Contents" / "MacOS").is_dir():
        # Checked before anything is quit: a failed build must not leave the Mac without Earendel.
        reasons.append(f"--launch: no app at {opts.launch} (did the build produce it?)")
    if opts.dry:
        return reasons
    if opts.foreground:
        idle = d.idle_seconds()
        if idle < opts.idle_min_s:
            reasons.append(f"--foreground needs nobody at the Mac: last keyboard/mouse event {idle:.0f} s ago "
                           f"(needs {opts.idle_min_s:.0f} s, LIVE_IDLE_MIN_S)")
    if d.run("trusted", pid=False, quiet=True)[1] != "yes":
        reasons.append("this terminal has no Accessibility permission (System Settings › Privacy › Accessibility)")
    pids = d.app_pids()
    if not pids and not opts.launch:
        reasons.append("Earendel is not running (open it, or pass --launch <path to Earendel.app>)")
    if len(pids) > 1:
        reasons.append(f"{len(pids)} copies of Earendel are running: {pids}")
    if len(pids) == 1:
        if d.find("AXStaticText", "v~Arc al lavoro", window=sc.WORK) or d.find("AXStaticText", "v~Arc is working", window=sc.WORK):
            reasons.append("Arc is working (status bar): wait for it to finish")
        busy = open_requests(Tail(EVENTS))
        if busy:
            reasons.append(f"{len(busy)} chat request(s) of the last 3 minutes have not ended: someone is using Arc")
        if "Settings…" in d.menu_items("Earendel"):
            d.language = "en"
    return reasons


def main() -> int:
    p = argparse.ArgumentParser(description="Earendel live suite (tests/live/README.md)")
    p.add_argument("--quick", action="store_true", help="the short set: no attachments, no restart")
    p.add_argument("--dry-run", action="store_true", help="print every action, touch nothing")
    p.add_argument("--only", default="", help="comma-separated scenario names")
    p.add_argument("--list", action="store_true", help="list the scenarios and exit")
    p.add_argument("--launch", help="path of the Earendel.app to open (and time) when it is not running")
    p.add_argument("--relaunch", action="store_true", help="with --launch: quit the running copy first")
    p.add_argument("--hid-hotkey", action="store_true", help="allow the one HID key event of Quick Entry")
    p.add_argument("--foreground", action="store_true",
                   help="unattended runs only: Earendel may come to the front (refused unless the Mac had no input for 10 min; stops when someone comes back)")
    p.add_argument("--no-pasteboard", action="store_true",
                   help="never use the pasteboard (no paste fallback for text, no background attachments)")
    p.add_argument("--report-dir", default=str(ROOT / "output" / "live"))
    a = p.parse_args()

    if a.list:
        for name, title, quick, _ in sc.SCENARIOS:
            print(f"{name:16} {'quick' if quick else 'full '}  {title}")
        return 0

    opts = sc.Options(quick=a.quick, dry=a.dry_run, launch=a.launch, relaunch=a.relaunch,
                      hid_hotkey=a.hid_hotkey, no_pasteboard=a.no_pasteboard, foreground=a.foreground,
                      idle_min_s=float(os.environ.get("LIVE_IDLE_MIN_S", 600)),
                      first_text_limit_s=float(os.environ.get("LIVE_FIRST_TEXT_LIMIT_S", 10)),
                      start_limit_s=float(os.environ.get("LIVE_START_LIMIT_S", 60)),
                      swap_tolerance_mb=float(os.environ.get("LIVE_SWAP_TOLERANCE_MB", 512)),
                      longdoc_kb=int(os.environ.get("LIVE_LONGDOC_KB", 120)))
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    run_id = "r" + secrets.token_hex(2)
    run_dir = Path(a.report_dir) / (stamp + ("-dry" if opts.dry else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    seed = int(os.environ.get("LIVE_SEED", secrets.randbits(32)))
    d = Driver(dry=opts.dry, foreground=opts.foreground)
    ctx = sc.Ctx(d=d, opts=opts, run_dir=run_dir, run_id=run_id, rng=random.Random(seed))

    lock = Path(a.report_dir) / ".lock"
    if not opts.dry:
        try:
            lock.mkdir()
        except FileExistsError:
            holder = (lock / "pid").read_text().strip() if (lock / "pid").exists() else "?"
            alive = holder.isdigit() and _alive(int(holder))
            if alive:
                print(f"REFUSED: another live run (pid {holder}) holds {lock}")
                return 2
            shutil.rmtree(lock, ignore_errors=True)
            lock.mkdir()
        (lock / "pid").write_text(str(os.getpid()))
    try:
        return _run(a, opts, d, ctx, run_dir, stamp, run_id, seed)
    finally:
        if not opts.dry:
            shutil.rmtree(lock, ignore_errors=True)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _run(a, opts, d, ctx, run_dir, stamp, run_id, seed) -> int:
    reasons = preflight(d, ctx, opts)
    header = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": ("quick" if opts.quick else "full") + (" · dry run" if opts.dry else ""),
              "run id": run_id, "seed": seed, "commit": _git("rev-parse", "--short", "HEAD"),
              "app": d.app_pids() and _app_path(d.app_pids()[0]) or (opts.launch or "—"),
              "language": d.language, "flags": " ".join(f for f, on in (("--hid-hotkey", opts.hid_hotkey), ("--no-pasteboard", opts.no_pasteboard), ("--foreground", opts.foreground)) if on) or "none"}
    if reasons:
        print("REFUSED:\n  " + "\n  ".join(reasons))
        if not opts.dry:
            header["refused"] = "; ".join(reasons)
            write_report(run_dir / "report.md", header, [], [])
            return 2
        header["would refuse"] = "; ".join(reasons)

    chosen = [s for s in sc.SCENARIOS if (s[2] or not opts.quick) and (not a.only or s[0] in a.only.split(","))]
    ctx.swap_start_mb = swap_used_mb()
    ctx.swap.append(("start", ctx.swap_start_mb))
    results: list[Result] = []
    steps = [(n, t, f) for n, t, _, f in chosen] + [("sweep", "Cleanup: no «[prova]» session left", sc.sweep),
                                                    ("memory", "Memory: no swap growth during the suite", sc.memory)]
    stopped = ""
    for name, title, fn in steps:
        if stopped and name not in ("sweep", "memory"):
            results.append(Result(name=name, title=title, status="SKIP", reason=f"not run: {stopped}"))
            continue
        ctx.result = Result(name=name, title=title)
        d.reset()
        print(f"▶ {title}", flush=True)
        t0 = time.monotonic()
        try:
            _settle(ctx)
            fn(ctx)
        except PersonBack as e:
            # Foreground part over: the person is back. Cleanup and memory still run, background only.
            stopped = f"stopped at {time.strftime('%H:%M:%S')}: {e}"
            d.foreground = False
            ctx.result.status, ctx.result.reason = "STOPPED", stopped
        except Skipped as e:
            ctx.result.status, ctx.result.reason = "SKIP", str(e)
        except Unseen as e:
            # The host has the request and its end: the app answered, the suite's reading missed it.
            ctx.result.status = "UNSEEN" if ctx.result.status != "FAIL" else "FAIL"
            ctx.result.reason = str(e)
        except Blocked as e:
            ctx.result.status = "BLOCKED" if ctx.result.status != "FAIL" else "FAIL"
            ctx.result.reason = f"could not drive the app: {e}"
            _capture(ctx)
        except Exception as e:  # a scenario bug is a failure of the suite, shown as such
            ctx.result.status, ctx.result.reason = "FAIL", f"suite error: {e!r}"
            ctx.evidence("traceback.txt", traceback.format_exc())
        else:
            if opts.dry and ctx.result.status == "PASS":
                ctx.result.status = "DRY"
            if ctx.result.status == "FAIL":
                _capture(ctx)
        ctx.result.seconds = time.monotonic() - t0
        if d.lookups:
            ctx.evidence("lookups.txt", "".join(f"{ms:9.1f} ms  exit {code}  {cmd}\n" for cmd, ms, code in d.lookups))
            slowest = max(d.lookups, key=lambda l: l[1])
            total = sum(ms for _, ms, _ in d.lookups)
            ctx.note("accessibility lookups", f"{len(d.lookups)}, {total / 1000:.1f} s in all, slowest {slowest[1]:.0f} ms: {slowest[0][:90]}")
        ctx.swap.append((name, swap_used_mb()))
        print(f"  {ctx.result.status} {ctx.result.seconds:.1f} s {ctx.result.reason}", flush=True)
        for c in ctx.result.checks:
            print(f"    {c.status} {c.label}{': ' + c.detail if c.detail and c.status != 'PASS' else ''}")
        results.append(ctx.result)

    d.close()
    if opts.dry:
        (run_dir / "actions.txt").write_text("\n".join(d.trace) + "\n")
    report = run_dir / "report.md"
    write_report(report, header, results, ctx.swap)
    print(f"report: {report}")
    if any(r.status == "FAIL" for r in results):
        return 1
    if stopped:
        return 4
    if any(r.status in ("BLOCKED", "UNSEEN") for r in results):
        return 3
    return 0


def _settle(ctx, limit_s: float = 600) -> None:
    """A step starts only once the host has ended every request of the last minutes: a step that
    gave up early leaves its answer running, and the next step would type into a busy app and
    read its events as its own (live run rd213: terminal ran while the long document answered)."""
    if ctx.d.dry:
        return
    busy = open_requests(ctx.events, 900, ctx.started_at)
    if not busy:
        return
    t0 = time.monotonic()
    done = ctx.d.wait(lambda: not open_requests(ctx.events, 900, ctx.started_at), limit_s)
    ids = ", ".join(r[:8] for r in busy)
    if done:
        ctx.note("waited for the previous request", f"{ids} ended after {time.monotonic() - t0:.0f} s")
    else:
        ctx.note("previous request still running", f"{ids} after {limit_s:.0f} s")
    ctx.claimed.update(busy)


def _capture(ctx: sc.Ctx) -> None:
    """On a failure: the app's windows as pictures, and the chat's accessibility text (not the sidebar).
    When the app does not answer accessibility at all, a `sample` of it says where it is stuck.
    Never raises: a capture that cannot be made is said in the reason, and the report still gets written."""
    if not ctx.d.dry and len(ctx.d.app_pids()) != 1:
        ctx.result.reason += f" — nothing captured: Earendel is not running as one copy (pids {ctx.d.app_pids()})"
        return
    try:
        _capture_app(ctx)
    except Blocked as e:
        ctx.result.reason += f" — capture incomplete: {e}"


def _capture_app(ctx: sc.Ctx) -> None:
    if not ctx.d.dry:
        alive, took = ctx.d.responsive()
        if not alive:
            path = ctx.run_dir / f"{ctx.result.name}-sample.txt"
            sampled = ctx.d.sample(path)
            if sampled:
                ctx.result.evidence.append(path.name)
            ctx.result.reason += (f" — Earendel is not answering accessibility (window list {took:.1f} s, empty or slow)"
                                  + ("; see the sample of its threads" if sampled else ""))
    shot = ctx.run_dir / f"{ctx.result.name}-window.png"
    if ctx.d.screenshot(shot):
        ctx.result.evidence.append(shot.name.replace(".png", "-*.png"))
    if not ctx.d.dry:
        chat = ctx.d.tree(window=sc.WORK, web=True, within="#messages-container") or ctx.d.tree(window=sc.WORK, web=True)
        ctx.evidence("chat-ax.txt", chat + "\n" + ctx.d.tree(window=sc.WORK, sheet=True))


def _git(*args: str) -> str:
    import subprocess
    p = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return p.stdout.strip() or "—"


def _app_path(pid: int) -> str:
    import subprocess
    out = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return out.split("/Contents/MacOS/")[0] if out else "—"


if __name__ == "__main__":
    sys.exit(main())
