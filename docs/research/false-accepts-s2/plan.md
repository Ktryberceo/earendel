# Plan: F2–F6, acceptance that catches what the request states (for the Rust host, after the switch)

Design and failing tests only; no code. Decided with the Rust lead (2026-10-27): F1 (`b55c24ad`) is
on both hosts; F2–F6 are written directly in the Rust host after the switch, in
`host/crates/job/src/developer_acceptance.rs` (spec runner, `program_argv`, `check`),
`host/crates/job/src/developer_brief.rs` plus `host/crates/job/texts/` (spec schema and prompt, through
the text extractors) and `developer_review_v2.rs` (review inputs). The Python host stays frozen as the
rollback. F2 changes the acceptance spec's schema and Ollama body, so it lands only after the switch.
Tests are Rust unit tests next to the code, plus the Python tests through the shim where they apply.
Measurement: the S2 task list on the Rust host, compared with S2 (see README).

Every test below is built from a real S2 run (README table). None puts bench task text into a prompt:
the fixtures are the recorded specs and retained programs, used only in tests.

## F2 — partial expectations

**Why.** The request often states part of the output ("the first line is…, the three final lines
are…"). The spec model then wrote a full expected output it partly invented; a correct program fails
it, and the failure is noise (page-replacement ×2; the oracle was also judged against the invented
output).

**Design.** Each example gets `expect`, one of:
- `exact`: the whole stdout, as today, only when the request shows the whole output;
- `lines`: lines that must appear, in this order, each exactly (`[{"text": "...", "at": 1}]`, `at`
  optional: 1-based line number, or negative from the end);
- `last_lines`: the final lines, exactly;
- `contains`: fragments that must appear.
Exit code stays exact. `check` compares by kind; the oracle is validated only on what is stated
(an oracle whose output satisfies the partial expectation passes). The prompt says: state only what
the request states; never complete an output the request shows in part.

**Failing tests.**
1. `partial_expectation_refuses_the_s2_page_replacement_program`: retained `main.rs` of the Rust
   page-replacement run, built; example `3 --trace` on `7 0 1 2 0` with `lines` (1: `FIFO 1 7 F 7 - -`,
   4: `FIFO 4 2 F 2 0 1`) and `last_lines` (`FIFO 4`, `LRU 4`, `OPT 4`) → refused at `last_lines`
   (its last lines are `OPT 5 0 H 2 0 1`, `OPT 4`).
2. `partial_expectation_passes_a_correct_program`: a reference-like program that prints all traces,
   then the three totals → passes the same example.
3. `oracle_validated_on_partial_expectations`: an oracle whose full output contains those lines and
   ends with those totals is `used`, not `rejected`.
4. `schema_round_trip`: the spec validator accepts each kind and refuses an example with none.

## F3 — no delivery past a stated-example failure

**Why.** `ACCEPTANCE_BLOCKS_PER_JOB = 3` then delivery: 7 of the 14 false accepts. Across all runs
2026-10-25..27 the cap delivered 10 jobs: 6 correct, all of them refused only by host bugs (doubled
argument, hex input), and 4 wrong. With F1, F2 and F4 those false refusals are gone.

**Design.** Split the cap. Oracle disagreements keep the current rule (block once per job, then
information). A stated example that still fails after `ACCEPTANCE_BLOCKS_PER_JOB` refusals ends the job
as failed (`reason: acceptance_examples_failed`), sources kept and offered like other failures, with the
example, the command run, stdout and stderr in the message. The actor's last turns get the same
evidence it already gets.

**Failing tests.**
1. `stated_example_failing_at_the_cap_ends_the_job`: a program that prints a wrong value on the stated
   example (can-dbc style: one signal off by its offset) through 4 finishes → job `ok: false`,
   `reason: acceptance_examples_failed`, sources kept.
2. `oracle_disagreement_still_waived_after_one_block`: unchanged behaviour (existing test kept).
3. `cap_never_reached_by_host_noise`: the S2 k-means and sensor programs (retained, correct) pass
   their stated examples with F1 and F4: no refusal at all.

## F4 — binary standard input given as hex

**Why.** Sensor frames: the example's input was hex text, the program reads bytes, it printed zero
frames; two correct programs refused (and delivered only by the cap).

**Design.** When an example's stdin is only hex digits and spaces (at least 8 digits, even count) and
the run does not match, the host runs it again with the decoded bytes; either matching passes. The
same for the oracle. No new spec field.

**Failing tests.**
1. `hex_stdin_is_also_tried_as_bytes`: retained S2 sensor-frames program, example input
   `aa550301021efb9902…` → passes with the bytes.
2. `hex_text_program_unaffected`: the cobs program (reads hex text) passes on the first run; the
   second is never tried.
3. `non_hex_stdin_never_decoded`.

## F5 — run what the person will run when there is no example

**Why.** u05 ×2 and kv-http had no executable check: one delivered no runnable script at all (no
`__main__`), one printed the loss at the wrong epochs, a server answered 404 where 400 was asked.

**Design.** Before the review, when the spec is not applicable or has no runnable example, the host
runs the delivered entry point once as the person would: a Python or Node script with a main block
(the one the brief or finish summary names, else the single candidate), `build/app` with no arguments
for a compiled program, a server on a leased port with one `GET /` (the leased-port pattern of the
sandbox-rules skill). Refuse when there is nothing to run, or when it crashes or times out before
printing anything. Give the first 3 KB of what it printed to the review as `observed_output`, so a
stated format ("every 100 epochs") is compared with what really appeared.

**Failing tests.**
1. `no_runnable_entry_point_is_refused`: the S2 Python u05 re-run project (tests only, no `__main__`)
   → finish refused, `stage: no_entry_point`.
2. `observed_output_reaches_the_review`: a script that prints `epoch 1 …` then every 100 → the review
   context contains those lines under `observed_output`.
3. `server_answers_one_request`: a minimal server on the leased port → one request, any HTTP status,
   pass; a server that never listens → refused.

## F6 — the oracle judged fairly

**Why.** The oracle was rejected in 6 of the 14 runs, so no case beyond the stated examples ran.
Replaying the recorded oracles (`recordings/*.jsonl.gz`, through `run_oracle`) gives the causes:
- **host side:** k-means-2: the oracle got `['kmeans.py', 'points.csv', '2']` with the data on stdin
  and no file, and exited 2; wordfreq: it was judged on a `<cartella>` placeholder example that the
  program run already skips;
- **the oracle's own bugs:** cobs (wrong encoding at a boundary), modbus (no `build`), page-replacement
  (`IndexError`), ustar (did not run).

**Design.** (a) The oracle gets the same argument normalisation as the program (F1: drop a leading
script name) and the same named-file materialisation (the example's data written to the named file).
(b) Non-literal examples are left out of oracle validation, as they are out of the program's run.
(c) A rejected oracle is regenerated once (one more spec call, same prompt), and the rejection reason is
recorded (done in F1).

**Failing tests.**
1. `oracle_gets_the_named_file`: the recorded k-means-2 oracle validates on its example.
2. `placeholder_example_not_used_to_judge_the_oracle`: the recorded wordfreq oracle becomes
   `unvalidated` (information), not `rejected`.
3. `rejected_oracle_regenerated_once`: a fake spec model that returns a wrong oracle then a right one
   → `used`.

## Order and measurement

F2 and F3 go together (F3 alone would fail correct programs on invented outputs), then F4, F5, F6.
After each, the S2 task list on the Rust host with Heavy; the result is compared per task with S2 (both
hosts' 30 first-pass runs and re-runs): false accepts and PASS count. A fix that lowers the PASS count
is reverted, per the ratchet.
