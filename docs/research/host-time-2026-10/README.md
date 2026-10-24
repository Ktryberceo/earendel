# Host time per developer job (2026-10-24)

Question: after 0.2.12 a Python job takes about 8 minutes and a Rust one 10–15. How much of that
is the host (builds, checks, sandbox start-up, export) rather than model generation?

No model, developer job or bench was run for this note. Sources: the engine runs of the night
round (`history.json` and `live.md` of `r11/heavy2/*`, Heavy on 0.2.11 plus fixes) and the 0.2.12
clustering run (`r13/clienti`), in the 0.2.12 session's scratchpad; per-step times measured with
the real `Workspace` on copies of the delivered projects.

## Where a job's time goes

Model time is the sum of the recorded turn, brief and acceptance-spec durations plus the review
phase (from the "controllo i requisiti" marker to the next marker). Host time is the rest.

| Job (Heavy) | Total | Actor turns | Review | Brief + spec | Host (rest) |
|---|---:|---:|---:|---:|---:|
| 0.2.12 customer clustering (Python) | 486 s | 172 s | 282 s | 25 s | 7 s (1 %) |
| CRLF → LF tree (Rust) | 648 s | 173 s | 414 s | 52 s | 9 s (1 %) |
| Times tables window app (Rust) | 654 s | 320 s | 288 s | 19 s | 27 s (4 %) |
| Hours per job order (Node) | 690 s | 435 s | 222 s | 23 s | 10 s (1 %) |
| Customer clustering (Python, 0.2.11) | 1560 s | 1212 s | 312 s | 19 s | 16 s (1 %) |

The subscriptions run (660 s) spent 240 s in a brief that timed out on a model load (0.2.11);
it is model time without a recorded duration, so it is left out. The window app's extra host time
is `observe_app`: the requested seconds plus 1.5 s for the screen fixture and the app start, which
is the observation itself.

## Host steps, one at a time

Real `Workspace` on copies of the delivered projects, M2 Max, a quiet machine:

| Step | Time |
|---|---:|
| `Workspace()` (xcrun ×2, `node --help`) | 0.09–0.17 s |
| `rust_build` / `rust_test` (12 KB main.rs) | 0.15–0.40 s / 0.20–0.59 s |
| `python_check`, `node_check` | 0.05–0.12 s |
| `run_command` (`node -e 1`, the built program, a Python script) | 0.37–0.48 s |
| of which the leftover sweep (`lsof` over all the user's processes) | 0.38 s |
| `export_zip`, `package_app` | ≤ 0.05 s |
| Test suites at finish (runner's own timings, every recorded job) | median 0.00 s, max 2.2 s |

`run_command` is the most frequent host step (8–18 per job). Its cost was almost entirely the
sweep that finds sandboxed processes left behind in the project folder.

## Change and result

The sweep now reads each process's working directory from libproc (`proc_pidinfo`,
`PROC_PIDVNODEPATHINFO`), the same data lsof reads, in about 4 ms; the three facts that identify
a leftover are unchanged and lsof stays as the fallback. Same Workspace, old and new code
alternating 20 times each on the same projects (load average 18–27 from other work, so absolute
times are higher than above):

| Command | Before | After | Saved |
|---|---:|---:|---:|
| `python3 cluster_clienti.py test_clienti.csv` | 0.83 s | 0.17 s | 0.66 s |
| `node -e 1` | 0.61 s | 0.10 s | 0.51 s |
| `build/app --dry-run build` (Rust) | 0.50 s | 0.04 s | 0.46 s |

The same sweep runs after `python_test`, `node_test`, `launch_cli`, acceptance runs, the oracle
and the rerun on the person's file. Per job, with 1–19 such runs: 0–13 s saved, about half of
the host time, about 1 % of the job.

## Not changed, and why

- Reusing a mandatory check at finish when the source is unchanged since the actor's own check:
  at most 0.5–1 s per finish for Rust (build + test) and 0.05 s for Python/Node; the test suites
  recorded so far finish in under 2.2 s. Not worth a new reuse path in the check that decides
  delivery.
- One compile for `rust_build` and `rust_test`: 0.2–0.4 s per pair.
- Sandbox probes: already cached per Workspace (≈ 0.1 s once).

The time is in the model: actor turns and the review are 95–99 % of every job measured here.
