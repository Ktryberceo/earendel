# Claude inside Earendel — what the environment lacks (2026-10-25)

## Question

When Arc fails a task, is the model (local Qwen) too weak, or does Earendel's environment lack
something: a tool, documentation, an example, a clear error, a host rule that blocks without reason?
The founder asked for a true experiment: a capable outside agent leaves its own world, enters
Earendel, works only with what Arc has, and reports what was missing.

## Method

- **Bridge** (`bench/tools/earendel_bridge.py`, tests `tests/test_earendel_bridge.py`): the app's own
  developer job (`developer_runtime.developer_job_class` through `bench/run.py`'s routing: tool loop,
  brief first, acceptance by execution, reviewer v2, real workspace and sandbox). Only the actor's model
  call is replaced: the job writes what the model would receive (system prompt and opening on the
  first turn, then only the new messages, plus the tool schemas) to `exchange/request-N.json`; the agent
  answers `exchange/reply-N.json` in the model's shape. Every host step (brief, acceptance spec,
  review) still runs on the local Heavy model, as in the app.
- **Agent**: a fresh Claude subagent per task. Its prompt states only its situation: it is the
  developer inside this job, it acts only through the bridge's `show`/`reply` commands, it has no web,
  no other tools, no knowledge of the bench, verifier, reference or Arc's earlier runs. At the end it
  lists everything it needed and did not have, with the moment it happened.
- **Audit**: the subagent's transcript is scanned; any command other than the bridge's and writing
  its own reply files, any read of the task folder, `bench/gate/`, verifiers or earlier evidence, or
  any help from the experimenter invalidates the run (recorded, not counted).

## Pre-registration (written before any run)

| Task | Kind | Why | Arc (Heavy) so far |
|---|---|---|---|
| `sw-csv-group-report-rust` | command-line, L2 | Heavy's code failed the hidden verifier on its merits | verifier FAIL 3/3 (2026-10-24, 2026-10-25 ×2) |
| `ml-kohonen-screen-colors-v2` | Rust window app reading the screen, L4 | the founder's own flagship request: a Kohonen network, the host's macOS kit, observe_app | u04 (same request) failed 2/3 since 2026-10-18; v2 never passed |

- **Success**: the task's hidden verifier PASS on the delivered project, after the job's own finish
  pipeline accepted it (job ok).
- **Budget**: the actor's turn limit is the same as Arc's (`MAX_TURNS` 80). The wall-clock limit is
  raised to 6 h (the agent thinks between turns far longer than the local model; recorded, not hidden).
  The per-turn limit is 1 h.
- **Gap**: anything the agent reports needing and not having, checked afterwards against the code
  (real or already available) and classified: tool, documentation, example, error message, host rule,
  or model-only (a gap a better model fills by itself).
- **Order**: the CSV task first, then the window app. Runs start only when no other model job runs.

## Runs

### Run 1 — `sw-csv-group-report-rust` (2026-10-25, 17:48–18:27)

- **Audit: valid.** 20 shell commands: the bridge's `show`/`reply`, writing its own reply files and
  `gaps.md`, and reading the output of its own backgrounded `show`. No access to the task folder,
  verifiers, `bench/gate/`, earlier evidence or the experimenter.
- **Job: failed, by the host.** 10 turns, 4 finishes, 38.2 min. `main.rs` passed `rust_build`,
  `rust_test` (9 tests of its own) and acceptance; the static review then aborted inside Ollama
  (`prediction aborted, token repeat limit reached`, now recorded as `upstream_error`) and the host
  failed the whole job (`local_model_failed`). By the pre-registered criterion: **not a success**.
- **Contamination, disclosed by the Rust session afterwards:** its own Heavy run (hw-cobs-rust,
  Python host) started at 18:17:54 and overlapped this run's last 9 minutes, exactly when the review
  aborted. A repetition abort is about generated content rather than memory, so the overlap is an
  unlikely cause, but it cannot be excluded; this run's timings and its review failure are reported
  as affected. Run 1b repeats the task on a quiet GPU with the review breakdown handled.
- **Hidden verifier on the delivered source: PASS** ("7 CSV files compared with an exact RFC 4180
  report, 8 malformed inputs with the stated error"). Arc (Heavy) failed this verifier 3/3.
- **Gaps the agent reported** (full text: `output/claude-in-earendel/run1/gaps.md`; each to be checked
  against the code):
  1. The reviewer's own failure ended the job, with no retry, and reads as the developer's failure.
  2. Host guidance and the reviewer contradict each other: the system prompt says to accept a blank
     last line and column names differing in case or spacing; the reviewer rejected both (2 finish
     rounds, about 15–20 min of host time).
  3. The first acceptance run reported every case as "printed '' with exit code None" with no reason;
     the same source passed on resubmission (2 turns).
  4. The limit of 4 calls per turn (none after finish) is enforced but never stated; the prompt says
     "a few" (1 turn).
  5. The brief contradicts the request on record numbering, has a typo in the output header, and its
     acceptance commands use `cargo run` although there is no Cargo here.


### Run 1b — `sw-csv-group-report-rust` again (2026-10-25, 19:19–19:43, quiet GPU)

Repeated after run 1's host failure and overlap, with the review breakdown handled (`b91da971`); a
fresh agent with no memory of run 1.

- **Audit: valid.** 12 shell commands, all the bridge's or in its own folder.
- **Job: delivered** (ok, no concerns), 9 turns, 4 finishes, 23.3 min.
- **Hidden verifier: PASS.** By the pre-registered criterion: **success**, on a task Arc (Heavy)
  failed 3/3.
- **Gaps reported again in both runs** (each still to be checked against the code):
  1. The first acceptance run reports every case as "printed '' with exit code None" with no cause;
     the unchanged source passes the next time (runs 1 and 1b). A local model would likely break
     correct code chasing it.
  2. Host rules contradict each other: the system prompt and `try_input_variants` ask for column
     names matched regardless of case and spacing and call other separators "a defect"; the static
     review rejected exactly that as unrequested (runs 1 and 1b).
  3. The brief contradicts the request on exact output rules and its checks use `cargo run` though
     there is no Cargo (runs 1 and 1b).
- **New in 1b:** `run_command` says `/bin/sh` but runs zsh and `sh` is missing; `try_input_variants`
  takes only project files, so a sample file ended up in the delivered zip with no tool to remove
  it; `rust_test` does not rebuild `build/app`, so a check ran an old binary; the final build was not
  observed by the host after the last edit (review says `execution_observed: False`).

### Run 2 — `ml-kohonen-screen-colors-v2` (2026-10-25, 19:44–19:58)

- **Audit: valid.** 11 shell commands, all the bridge's or in its own folder.
- **Job: delivered** (ok, no concerns), 6 turns, 2 finishes (one refused: summary 32 characters over
  the 2000 limit), 13.2 min; two `observe_app` runs on a known screen found and fixed a real bug the
  unit tests missed (neighbours dragged towards dominant colours).
- **Hidden verifier: FAIL.** Every swatch is drawn on a grey 24×24 square (a border); the verifier
  counts those squares as swatches whose colour is not on the screen. The recorded frames show the
  colours themselves were learned (`(230,58,70)`, `(38,70,83)`, `(42,157,143)`…, "Colori percepiti: 5"
  for a truth of 5–6). The verifier is sound on this Mac (the task's reference passes, 24 frames).
  By the pre-registered criterion: **not a success.** The verifier's rule (every square of swatch
  size is a swatch) is left as it is: changing it after seeing a result would be tuning the measure;
  whether a border should count is a decision for the founder, recorded here.
- **Gaps reported:** the brief contradicted the request (random initial weights against "weights
  return to their initial values after reset"; a 4×4 grid against "two neighbours"; constraints cut
  mid-word; `cargo test` mentioned though Cargo is not available); `observe_app` said nothing else was
  on the screen while the capture held the app's own window and probably the menu bar and Dock;
  no way to run a new regression test against the old code (no snapshot or undo); `rust_build`
  returns no compiler output (warnings unseen); no guidance on Kohonen pitfalls; the finish length
  error gives the limit, not the actual length. Helped most: the host API block (compiled first
  time) and `observe_app` with a known screen.

## Result

| Run | Task | Arc (Heavy) before | Claude inside Earendel |
|---|---|---|---|
| 1 | CSV report (Rust, L2) | verifier FAIL 3/3 | verifier PASS; job lost by the host's review breakdown (overlap disclosed) |
| 1b | same | | **PASS**, delivered in 9 turns, 23 min |
| 2 | Kohonen window app (Rust, L4) | failed since 2026-10-18 | delivered in 6 turns; verifier FAIL on grey swatch borders; **PASS** after the founder ruled borders are not swatches |

**Model or environment?** Both, and now separable. The environment let a capable model build the
CSV task Heavy never solved, in 9 turns, and build and visually debug the founder's hardest task in
6: the tools, sandbox and host API are sufficient for real work, so Heavy's failures there are
largely the model. But the environment also costs every model turns and correct results, and these
gaps hit a weaker model harder:

1. **Host gates that fail on their own** — the review model's breakdown discarded a correct program
   (fixed, `b91da971`); oracle cases the host could not run counted against the program, every run
   (fixed on a branch after run 2, see below).
2. **The brief contradicts the request** in all three runs (record numbering, output header, initial
   weights, neighbourhood, `cargo` commands that do not exist). A weaker model follows the brief.
3. **Host guidance contradicts the review** (column names matched loosely vs "unrequested").
4. **Missing feedback**: no compiler output from `rust_build`, no screenshot behind `observe_app`'s
   colour reading, finish errors without the measured value.
5. **Missing tools**: no way to delete a file or to run a test against the previous source.

**Verifier rule changed after the result, by the founder (2026-10-25):** a swatch's decorative border
is not a swatch. The rule now ignores a rectangle with a smaller one drawn over it covering most of it.
Checked after the change: reference `good` PASS, reference `broken` FAIL, run 2 PASS (27 frames). Both
verdicts are kept here, in this order, because the change came after seeing the result.

## Environment fixes and their measurement (2026-10-26, session A)

Every gap the three runs reported was checked against the code. Fixed with tests
(`tests/test_environment_gaps.py`, commits `aeadca0b`..`a0d1b4c1`): the brief (no cargo, no cut
items, exact texts copied back, a structured check that drops an item only when it quotes the
request and flags at most 3); one voice between prompt, `try_input_variants` and review on formats
the request fixes; the shell (globs never expanded: `-f` after `--emulate sh` is `noglob`; `sh`
missing); `rust_build` states "no errors and no warnings" and counts warnings; `observe_app` reports
the window size and what the app's own capture received, and ignores swatch borders; `delete_file`;
`run_check`/`run_command` `on=previous`; `build/app` rebuilt before it runs when the source changed
(run 1b's stale binary and its `repeated_call`); the measured length in `summary_too_long`;
`try_input_variants` accepts a sample under `build/`. Not real: "the final build was never run by
the host" (1b's acceptance ran on it; `execution_observed: false` describes only the static review).
Not fixed, by rule: Kohonen pitfalls in a skill (bench task content, AGENTS.md §4).

Bench on `43eb3289`, one run per task and model (`bench/results.jsonl`):

| Task | Heavy before (recent) | Heavy now | Medium now |
|---|---|---|---|
| `sw-csv-group-report-rust` | 0/4 | fail (turn limit; UTF-8 bytes printed as Latin-1) | fail (60-min deadline; panic on a missing final newline) |
| `ml-kohonen-screen-colors-v2` | failing since 10-18 | fail (one swatch colour not on screen) | fail (counted 2-3 of 7-8 colours) |
| `hw-sensor-frames-python` | 1/4 | **pass** | **pass** |
| `ml-kmeans-python` | 0/4 | **pass** | fail (60-min deadline; the kept source passes the verifier) |

Heavy 2/4 against 1/16 on the same tasks since 2026-10-24: suggestive, one run each. Medium has no
earlier tool-loop runs on these tasks to compare; its binding limit is time (two correct or nearly
correct programs lost to the 60-minute deadline; the brief alone timed out at 240 s once). The
replay of the brief check (Heavy, 3 replays) caught the reworded record numbering every time; in the
bench it caught the 4x4-grid default and, once, misread 5 items, hence the cap. Claude solved the
CSV task Heavy still fails: the remaining gap there is the model's.
