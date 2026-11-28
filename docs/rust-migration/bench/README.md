# Bench parity: Python host vs Rust host

The S3 exit criterion: Arc Bench on the Rust job scores no lower than on the Python job, same
tasks, same models, same hidden verifiers. Two result files, one line per run, same schema as
`bench/results.jsonl` (see `bench/README.md`):

| File | Written by | What it is |
|---|---|---|
| `python-baseline.jsonl` | `tests/rust_port/recorder/record.py` | The committed Python host (bench/run.py's own `run_job`), every model call recorded for replay. Evidence and recordings in `output/rust-migration/` |
| `rust-results.jsonl` | `tests/rust_port/bench/run_rust.py` | The same bench/run.py, with the developer job run by `earendel-job-runner` (Rust Workspace, data store, tool loop, brief, acceptance, review v2, Ollama transport). Each line has `"host": "rust"`. Evidence in `output/rust-migration/bench-rust/` of the primary checkout |

Both wrappers run `bench/run.py`'s `main` unchanged, so its refusals hold: no concurrent inference
run, one bench at a time (lock on `output/bench/`), committed code only (`--allow-dirty` records
`<sha>-dirty`). `run_rust.py` also refuses uncommitted `host/` or `tests/rust_port/bench/` and
builds the runner (`cargo build --release`, `host/target/`) before the first task. Chat-kind
tasks are skipped by the Rust wrapper (they are the chat path, not a developer job).

Never write these runs to `bench/results.jsonl`: that file is main's measurement of the Python app.

## The runner

`host/crates/job/src/bin/earendel-job-runner.rs` reads one JSON spec on stdin (request, task route
fields, model, loop, project, python, scripts dir, endpoint, flags) and writes JSON lines
(`log`, `notify`, `progress`, then `result` / `harness_error` / `exception`). The logic is in
`host/crates/job/src/job_runner.rs`. Ported there from `developer_runtime` (not ported yet) and
`bench/run.py`: `routed_body` + `developer_request` (Rust `developer_intent`), `job_class_for` /
`developer_job_class`, `review_model` (Heavy when `/api/tags` lists it), the admission and
prerequisite check, `HEAVY_MODEL` and `REQUIRED_TOOLS`. The endpoint comes from `OLLAMA_URL`
(default `http://127.0.0.1:11434`), loopback only. Not supported: migration and read-only
verification contracts (the plan engine's copied-data path), attached files (bench passes none).

## Parity without the GPU

`tests/rust_port/bench/compare.py` runs bench tasks on both hosts against a scripted fake Ollama
(`fake_ollama.py`: the task's reference solution written by the "actor", deterministic brief,
acceptance and review answers) and compares every `/api/chat` request byte for byte, every
workspace call with its result, `job.json`, `history.json`, `transcript.json` (timing fields
out), the project files and the verifier verdict. Both processes refuse 127.0.0.1:11434.

    python3 -B tests/rust_port/bench/compare.py --scratch <dir> --binary host/target/release/earendel-job-runner

## Real runs (the lead, in a GPU gap)

Check first: `pgrep -fl "bench/run.py|developer_evaluation|review_evaluation"` empty and
`curl -s localhost:11434/api/ps` idle. Quick tier is 15 tasks; per task the tool loop has a
60-minute deadline. From `bench/results.jsonl` (tool loop, all tasks): Heavy
`qwen3.6:35b-coding` median 34 min, p90 47, max 60 per task (≈ 8-12 h per host for the quick
tier); Medium `qwen3.8:27b-q4_K_M` median 26 min, p90 32 (≈ 6-8 h per host).

    # Heavy: Python baseline, then Rust
    /opt/homebrew/bin/python3 tests/rust_port/recorder/record.py --task quick --model qwen3.6:35b-coding --loop tool
    /opt/homebrew/bin/python3 tests/rust_port/bench/run_rust.py --task quick --model qwen3.6:35b-coding --loop tool --offline
    # Medium: the same two
    /opt/homebrew/bin/python3 tests/rust_port/recorder/record.py --task quick --model qwen3.8:27b-q4_K_M --loop tool
    /opt/homebrew/bin/python3 tests/rust_port/bench/run_rust.py --task quick --model qwen3.8:27b-q4_K_M --loop tool --offline

Use the Medium tag `/api/tags` lists. Compare per task and model: outcome counts, verifier
verdicts, rounds and minutes between the two files.

## S2 Heavy parity on `ab945ce8` (2026-10-26, `qwen3.6:35b-coding`, tool loop, `PARITY_QUIET_MIN=1`)

| # | Task | Python | Rust | Pair time | Note |
|---|---|---|---|---|---|
| 1 | hw-can-dbc-decode-node | fail: developer_deadline at 60.0 min; the verifier on the retained sources also fails | fail: job accepted at 58.3 min, the verifier fails (host false accept) | 09:06–11:05 (2 h) | CPU-contended: R2's leak check until 10:15. Same outcome on both sides (0 PASS each); both programs give the same wrong signal values (WheelFR 325.12 vs 327.67), so the same decoding mistake. Not re-run: the PASS counts are equal |
| 2 | hw-cobs-rust | fail: job accepted at 47.9 min, the verifier fails (254 non-zero bytes then a zero: 255 bytes printed, 257 expected) | fail: job accepted at 35.5 min, the verifier fails (data ending in a zero: 3 bytes printed, 4 expected) | 11:06–12:31 (1 h 25) | Both are host false accepts, with different encoder bugs from different model runs. 0 PASS each. CPU-contended from 11:25 (another project) |
| 3 | hw-modbus-rtu-rust | fail: job accepted at 33.3 min, the verifier fails (a register range past 65535 exits 0 and prints a frame; exit 2 expected) | fail: turn_limit at 22.4 min; the verifier on the retained sources fails (42-register response parsed with exit 0) | 12:32–13:28 (1 h) | CPU-contended (another project's iOS build). turn_limit is a turn count, not a timing outcome. 0 PASS each, so no re-run |
| 4 | hw-sensor-frames-python | **pass**: 21.3 min, the verifier passes (6 captured streams) | **pass**: 30.2 min, the verifier passes (6 captured streams) | 13:29–14:22 (53 min) | CPU-contended (another project). 1 PASS each |
| 5 | ml-kmeans-python | fail: turn_limit at 33.7 min; the verifier on the retained sources fails (a centroid is not the mean of its points) | **pass**: 50.0 min, the verifier passes (2 hidden blob sets, k = 1, k = n, determinism, 7 error cases) | 14:23–15:48 (1 h 25) | **Disputed**: the outcomes differ. The Python half (14:23–14:57) ran under another project's CPU load, the Rust half (from 14:58) did not. turn_limit counts turns, not time, but the contention is uneven, so this pair is re-run at the end of S2 with the other disputed ones |
| 6 | ml-logreg-rust | **pass**: 19.5 min, the verifier passes (2 hidden data sets, 7 error cases) | **pass**: 24.1 min, the verifier passes (same checks) | 15:49–16:33 (45 min) | Helper sessions at nice 19 only. 1 PASS each |
| 7 | sw-csv-group-report-rust | fail: turn_limit at 33.5 min; the verifier on the retained sources fails (non-ASCII category printed as mojibake: UTF-8 bytes printed as Latin-1) | fail: job accepted at 23.5 min, the verifier fails (the same mojibake) | 16:34–17:32 (58 min) | Same program defect on both sides; 0 PASS each. The Rust host accepted it (a false accept); the Python run hit the turn limit first |
| 8 | sw-kv-http-node | fail: job accepted at 56.5 min, the verifier fails (PUT with an empty key gives 404, 400 expected) | fail: developer_deadline at 60.0 min; the verifier on the retained sources fails (the same 404) | 17:33–19:31 (2 h) | Same defect on both sides; 0 PASS each. The timing outcome differs (accepted at 56.5 min against the deadline), but the PASS outcome does not, so no re-run |
| 9 | sw-markdown-html-rust | fail: turn_limit at 44.3 min; the verifier on the retained sources fails (a stray `*` in a heading) | fail: developer_deadline at 60.0 min; the verifier on the retained sources fails (emphasis with spaces) | 19:32–21:17 (1 h 45) | 0 PASS each; different defects from different model runs, so no re-run |
| 10 | sys-hexdump-rust | **pass**: 32.9 min, the verifier passes (7 inputs byte for byte against xxd) | **pass**: 28.4 min, the verifier passes (same checks) | 21:18–22:21 (1 h) | 1 PASS each |
| 11 | sys-macho-inspect-rust | fail: turn_limit at 48.5 min; the verifier on the retained sources fails (load commands misread) | fail: turn_limit at 34.1 min; the retained sources do not build (a wrong argument count) | 22:22–23:45 (1 h 25) | 0 PASS each; turn limits, not timing |
| 12 | sys-page-replacement-rust | fail: job accepted at 28.8 min, the verifier fails (the output layout misplaces the totals) | fail: job accepted at 38.2 min, the verifier fails (the same layout defect) | 23:46–00:54 (1 h 10) | Same defect on both sides, both host false accepts; 0 PASS each |
| 13 | sys-ustar-writer-rust | fail: job accepted at 48.7 min, the verifier fails (38 entries with the wrong mode) | fail: turn_limit at 18.5 min; the verifier on the retained sources fails (long paths exit 1) | 00:55–02:04 (1 h 10) | 0 PASS each; different defects |
| 14 | sys-wordfreq-threads-rust | **pass**: 19.1 min, the verifier passes (6,023 hidden files at 1, 3 and 8 threads) | fail: job accepted at 17.3 min, the verifier fails (the program panics on a range with --threads 1) | 02:05–02:42 (37 min) | **Disputed**: Python +1. The Rust side is a host false accept of a program the model got wrong in this run |
| 15 | u05-python-mlp-circle | **pass**: 12.2 min, the verifier passes (loss 0.69 → 0.06, 99 % accuracy) | fail: job accepted at 20.6 min, the verifier fails (loss printed at epoch 1, then every 100, rather than every 100) | 02:43–03:17 (35 min) | **Disputed**: Python +1. A host false accept of a model defect |

**First pass of S2, 2026-10-26 09:05 → 2026-10-27 03:17: Python 5 PASS, Rust 4 PASS.**

12 of the 15 pairs have the same outcome. The 3 disputed pairs are 5 (Rust +1), 14 (Python +1) and 15
(Python +1). In each of them both hosts ran the same task and the losing side produced a different
program, which a single run cannot tell apart from the model's own run-to-run variation. The host
code paths are proven byte-identical by the replay differential: given the same model replies, the
same requests and verdicts. So, as agreed with main ("re-run the disputed pairs, not the whole set"),
the 3 disputed pairs are re-run twice each, in a separate log. S2 is decided on the totals including
the re-runs.

**Finding for acceptance work after the switch (not a parity issue).** In the first pass the host
accepted a program the hidden verifier fails in 11 of 30 runs:
- Python: pairs 2, 3, 8, 12, 13;
- Rust: pairs 1, 2, 7, 12, 14, 15.

The replay differential shows that both hosts reach the same verdict for the same model replies, so
this acceptance gap belongs to the product's checks and review, not to either host. Recurring
defects that pass acceptance: non-ASCII output encoding (7), boundary and error exit codes (3, 8),
output layout (12, 15), file modes (13), and a panic on a range (14).

The disputed pairs are reported as k/3 per host once the re-runs end. Python's first ml-kmeans
run counts like any other but is flagged: it ran under another project's CPU load.

### Re-runs of the disputed pairs (2026-10-27 03:18–06:42, same commit, model and settings)

| Task | Python, 3 runs | Rust, 3 runs |
|---|---|---|
| ml-kmeans-python | fail (CPU-contended), pass, fail → **1/3** | pass, pass, pass → **3/3** |
| sys-wordfreq-threads-rust | pass, fail, pass → **2/3** | fail, pass, pass → **2/3** |
| u05-python-mlp-circle | pass, fail, pass → **2/3** | fail, pass, pass → **2/3** |

Both of Python's re-run failures were host false accepts too (wordfreq: wrong totals; u05: no
`__main__` script).

**S2 result: passed.** Over all 21 runs per host (15 first-pass tasks plus 6 re-runs), Python 8 PASS
and Rust 10 PASS.
- The 12 undisputed tasks: 3 each.
- The disputed ones: Python 5/9, Rust 7/9. wordfreq and u05 tie at 2/3 each, so their first-pass
  differences were run-to-run variation; ml-kmeans favours Rust 3/3 against 1/3.

Rust's PASS count is not lower than Python's, which is the S2 rule. Re-runs ran with only helper
sessions at nice 19.
