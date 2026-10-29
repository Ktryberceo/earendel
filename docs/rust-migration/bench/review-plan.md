# Review benchmark parity: measurement plan

Exit criterion of S3 still open: *review benchmark verdicts within the repeat variance of the
Python reviewer*. This page fixes how it is measured before the GPU run, so the result cannot
shape the rule.

## What runs

`tests/review_evaluation.py` (main's static reviewer benchmark) runs **unchanged**, through
`tests/rust_port/review_bench/run_rust_review.py`:

- the 22 labelled items of `tests/review-benchmark/labels.json` (21 scored: 9 reject, 12 accept;
  1 borderline), each with the request, the frozen final source, the host support definition and
  the executed host checks of its original run, all committed under `output/ear-104/`;
- `--host python`: the committed Python reviewer v2 and transport;
- `--host rust`: `run_review_v2`, `ollama_generate` and `developer_tools.chat_turn` replaced by the
  Rust functions (`host/crates/job/src/developer_review_v2.rs`, `ollama.rs`) through the shim;
- the same `review_one`, scoring and summary; per item, host and repeat one JSON file
  (`<out>/<host>-r<K>/<item>.json`), plus `verdicts.json` with the frozen input's fingerprint per
  item (both hosts must review the same bytes) and one line per complete repeat in
  `docs/rust-migration/bench/review-results.jsonl`.

The harness refuses uncommitted code (LEARNINGS 2026-10-18: a benchmark must run the committed
code) and another inference run, and carries `--marker review_evaluation.py` so every other
session's wait sees it.

## Proof without the GPU (done)

`tests/rust_port/review_bench/compare_review.py` drives both hosts with one scripted fake Ollama
(`fake_review_ollama.py`) on every item, 3 repeats, reviewers `v2` (thinking) and `v2-nothink`.
Answers are seeded by the request bytes and their occurrence count, so equal requests get equal
answers and a repeat gets new ones. The fake draws every reviewer path: accept and reject, partial
traces and the retry, quotes in and out of the source, defects, judged / unjudged /
judge-says-met claims, claims naming a passing test, `done_reason: length`, invalid JSON,
schema-invalid answers, upstream errors and the thinking fallback. Compared: every request
(method, path, head, body) byte for byte, every item row without timing fields, every summary and
`verdicts.json`. Result: see "Results" below.

## Model and reviewer

- Model: **Heavy `qwen3.6:35b-coding`** (GGUF q4_K_M), the app's reviewer
  (`developer_runtime.review_model`: Heavy reviews whenever it is installed; LEARNINGS 2026-10-18:
  Medium reviewing is too slow). Medium is not measured: the job never asks it to review when
  Heavy is installed.
- Reviewer: **`v2`** (thinking on trace and judge), as `ToolLoopJobReviewV2` runs it
  (`review_v2_thinking = True`).

## Repeats and order

- Stage A: every item, repeats 1 and 2 on **both** hosts: 22 × 2 × 2 = 88 reviews. Two Python
  repeats are the minimum that gives a yardstick at all.
- Stage B: every *disputed* item (its verdicts so far are not all equal) gets repeats 3, 4 and 5
  on both hosts (LEARNINGS 2026-10-18: repeat disputed items). Undisputed items are not repeated:
  four equal verdicts already show both hosts agree there.
- Interleaving: per item, the two hosts run back to back; the order alternates with item and
  repeat (Python first when repeat + index is even), so engine or load drift favours neither host.
- Errors (`ValueError`/`TimeoutError` out of the review) count as a third verdict, `error`.

## Variance measure

Per item, all verdicts of all repeats are pooled (`tests/rust_port/review_bench/analyze.py`):

- `D_pp`: share of disagreeing pairs among Python–Python repeat pairs of the same item, over all
  items. **This is the yardstick**: how often the Python reviewer disagrees with itself.
- `D_rr`: the same for Rust–Rust (reported, not used in the rule).
- `D_rp`: share of disagreeing pairs among Python–Rust pairs of the same item.
- `p`: permutation test of `T = D_rp − D_pp`, host labels shuffled within each item, 10,000
  shuffles, fixed seed. If the two hosts are the same reviewer, the labels are exchangeable and `T`
  is near 0; a Rust reviewer that disagrees with Python more than Python disagrees with itself
  gives a small `p`. `D_rr` is deliberately left out of `T`: a noisier Rust reviewer must not
  offset its own cross-host disagreement.

## Pass rule

All three must hold:

1. **No consistent flip**: no item where every Python verdict is V and every Rust verdict is W ≠ V
   (after stage B such an item has 5 verdicts per host).
2. **`p ≥ 0.05`**.
3. **Score within the Python spread**: mean Rust `correct` over the complete repeats (1 and 2) ≥
   mean Python `correct` − max(1, range of the Python repeats' `correct`), and mean Rust false
   accepts ≤ mean Python false accepts + max(1, range of the Python repeats' false accepts).

`analyze.py` prints all numbers and `pass`; exit 0 only on pass. A fail is recorded as a fail
with its items, then root-caused (the fake proof says the requests are byte-identical, so a
consistent flip would point at the engine run, the frozen input or a transport path the fake
did not draw).

## Expected GPU time (from recorded durations)

| Source | Reviews | Median | p90 | Max |
|---|---|---|---|---|
| In-job review v2, Heavy GGUF, `output/bench/2026-10-23..25/*qwen3.6_35b-coding*/history.json` | 12 | 447 s | 575 s | 591 s |
| `output/ear-104/review-benchmark/heavy-v2` (Heavy MLX, 2026-10-18) | 18 | 442 s | — | 808 s |

- Stage A: 88 reviews × 447 s ≈ **10.9 h** (p90: 14.1 h).
- Stage B: 3 extra repeats × 2 hosts per disputed item. The 2026-10-18 runs had 1–2 disputed
  items of 18; for 2–4 disputed items: 12–24 reviews ≈ **1.5–3 h**.
- Gaps: at least 3 quiet minutes before each item block (44 in stage A), ≈ 2.2 h of idle GPU.
- **Total ≈ 12.5–17 h of GPU, 15–20 h wall clock.** The run resumes where it stopped (finished
  item files are kept), so it can span several nights.

## Commands (the lead, after the bench parity run)

Preconditions: the branch committed (the harness refuses dirty code), `curl -s
localhost:11434/api/ps` idle, `/api/tags` lists `qwen3.6:35b-coding`. Then, from the checkout to
measure:

    nohup bash tests/rust_port/review_bench/run.sh qwen3.6:35b-coding > /dev/null 2>&1 &

`run.sh` builds `earendel-core-bridge` (`host/target/release`), then for each item block waits
until `pgrep -f '^/opt/homebrew.*(bench/run\.py|developer_evaluation\.py|review_evaluation\.py|earendel_bridge\.py)'`
has been empty for three consecutive minutes (as `tests/rust_port/bench/parity.sh`), re-checks
before every single review, runs stage A, stage B and finally `analyze.py`. Output and log:
`output/rust-migration/review-bench/qwen3.6_35b-coding/` (`run-*.log`, `<host>-r<K>/`,
`verdicts.json`, `analysis.json`); summary lines in `docs/rust-migration/bench/review-results.jsonl`.
Resume after an interruption with the same command. Watch with
`tail -f output/rust-migration/review-bench/qwen3.6_35b-coding/run-*.log`.

The GPU run uses `/opt/homebrew/bin/python3` (3.15), like `parity.sh`, so that the interpreter-path
wait of every session sees it; both hosts use the same interpreter, and the fake proof was run
under 3.15 as well as under CPython 3.12.14 (D6; the build copy
`output/dist-0.2.23/Earendel.app/Contents/Resources/python/bin/python3`, never the installed app).

One review by hand (e.g. to repeat a disputed item):

    /opt/homebrew/bin/python3 -B tests/rust_port/review_bench/run_rust_review.py --marker review_evaluation.py \
      --host rust --model qwen3.6:35b-coding --reviewer v2 --output output/rust-migration/review-bench/qwen3.6_35b-coding \
      --repeat 3 --only output/ear-104/review-v2-runs/u04-tools-heavy/project

## Rust host path: callbacks from big-stack threads (fixed)

`ollama.rs`'s bridge entry runs in `pyobj::with_big_stack`'s own thread. Before 510aac53 the bridge
request id did not reach that thread: an rpc callback from Rust `chat_turn` (the shim's `_cancelled`
probe, polled while an answer is pending) went out without an id, `tests/rust_port/bridge.py`
dropped it, and the call waited forever (the first fake proof hung 4.5 h). 510aac53 (in
rust/migration, merged here) carries the id; the harness keeps the cancel probe, so it measures
the real path. `tests/rust_port/review_bench/callback_regression.py` holds it: the fake waits
0.3 s before every streamed frame, so Rust polls the cancel probe and calls the progress observer
mid-stream; Python and Rust `run_review_v2` must finish and match. `compare_review.py` runs each
repeat under a watchdog (`REVIEW_BENCH_WATCHDOG_S`, 900 s) that dumps every thread's stack and exits.

## Results

### Fake Ollama (no GPU), 2026-10-26, commit 97fc1cb6 (rust/migration c7c2c82e merged, cancel probe on)

    HOME=<scratch>/home EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge PYTHONDONTWRITEBYTECODE=1 \
      <earendel>/output/dist-0.2.23/Earendel.app/Contents/Resources/python/bin/python3 -B \
      tests/rust_port/review_bench/compare_review.py --scratch <dir> --repeats 3

| Interpreter | Reviewer | Reviews per host | Requests per host | Verdicts (accept / reject / error) | Thinking fallbacks | Trace retries | Judged | Differences |
|---|---|---|---|---|---|---|---|---|
| 3.12.14 | v2 | 66 | 392 | 37 / 25 / 4 | 36 | 5 | 46 | **0** |
| 3.12.14 | v2-nothink | 66 | 341 | 35 / 20 / 11 | 0 | 3 | 42 | **0** |
| 3.15.1 | v2 | 66 | 392 | 37 / 25 / 4 | 36 | 5 | 46 | **0** |
| 3.15.1 | v2-nothink | 66 | 341 | 35 / 20 / 11 | 0 | 3 | 42 | **0** |

Errors drawn: `review_invalid_answer`, `review_output_limit`, `local_model_failed`. Requests by
step (v2): extract 66, trace 91, difference search 173, judge 62. On the Rust host every review
went through Rust `run_review_v2` and Rust `chat_turn` (shim call counts, checked by the harness).
`analyze.py` on the merged fake verdicts: no consistent flip, `p = 1.0`, pass.

Callback regression (3 items, 0.3 s per frame):

| Bridge | Interpreter | Result |
|---|---|---|
| before the fix (`d2390a05`) | 3.12.14 | **fails**: hang detected after 60 s |
| with 510aac53 | 3.12.14 | passes: 15 requests, 852 cancel-probe polls, 35 observer calls mid-stream, 0 differences |
| with 510aac53 | 3.15.1 | passes: 15 requests, 837 cancel-probe polls, 35 observer calls, 0 differences |

### GPU (Heavy)

Not run yet: the lead schedules it after the bench parity run (the GPU is reserved for main's
sessions until then).

## S3 result (2026-10-27, `qwen3.6:35b-coding`, reviewer v2, parity worktree at `ab945ce8`)

- **Stage A:** 22 items × repeats 1–2 × both hosts, 88 reviews, 06:43–19:01, all exit 0.
- **Stage B**, cut by founder decision ("si 1 e poi chat"): only u04-tools-medium, the one item that
  flipped the same way on both stage-A repeats, got repeats 3–5 on both hosts (6 reviews, 19:01–19:52).
  Four disputed items stay unresolved: u04-codex-heavy-20261016, u04-goose-heavy-20261016,
  u04-plan-medium-20261016, u05-opencode-medium-20261016.

| Measure | Value |
|---|---|
| D_pp, Python against Python (the yardstick) | 0.258 (31 pairs) |
| D_rr, Rust against Rust | 0.258 (31 pairs) |
| D_rp, Python against Rust | 0.147 (109 pairs) |
| permutation p | 0.96 |
| consistent flips | none: u04-tools-medium no longer flips after repeats 3–5 |
| correct on 21 scored items, repeats 1 / 2 | Python 15 / 16, Rust 16 / 15 |
| false accepts per repeat | 3 on both hosts |

**S3 passed** on the pre-registered rule. The Rust reviewer disagrees with Python less than Python
disagrees with itself, with the same score. Analysis: `docs/rust-migration/bench/s3-analysis.json`.

Conditions:
- From about 18:00 the Mac's load was about 445 (ffmpeg and Blender from another project); stage B
  ran under it, CPU-contended. No review hit a timeout or an error.
- Homebrew Python, which runs the harness and the Python reviewer, moved from 3.15.1 to 3.15.2
  between stages A and B. Within each pair both hosts ran on the same interpreter.
