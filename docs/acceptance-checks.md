# Acceptance contract and independent checker (0.3.1)

Status: code and tests done 2026-10-28 on branch `claude/acceptance-checks-077d48` (cut from
`rust/migration`), both hosts. Not yet measured with a model (GPU held by the S4 chat tests).

## Why

On 2026-10-28 a native chat test delivered a program as "Progetto verificato" whose output never
changed with its input. The receipt said `verified_build`, reviewer v2 found no material problem,
`model_review.acceptance_verified` and `execution_observed` were false, and the only executed proof
was tests Arc wrote itself (L1). The word "verificato" came from `delivery_headline(verification,
concerns)`: it meant "no review concern is open", nothing a person had seen. Acceptance by example
(`developer_acceptance`, 2026-10-19) applies only when the request states exact examples, which chat
requests rarely do (M1.11: 10 of 10 recorded chat specs had none).

## What the host does now

```
request ──► brief ──► contract (2-4 checks, from the request alone) ──► "Ecco cosa preparo … Lo considero riuscito se: 1. … 2. …"
                                                                          │
Arc writes code, runs its checks ──► finish ──► host checks ──► acceptance by example ──► CHECKER ──► review v2 ──► deliver
                                                                                            │
                                     verdict {state: observed_pass | reserved, reason} ─────┴──► headline (host-written)
```

1. **Contract** (`developer_checker.contract_messages`, one structured call on the reviewer's model,
   before any code). It reads only the request (and the attachments' names and first lines), never
   the code. It returns the artifact kind (`cli`, `file`, `image`, `window`, `none`), how a person runs
   it, the output file for `file`/`image`, and 2-4 checks: `given` (arguments, standard input, small
   files the check creates, keys for a window), `sees` (one sentence), `shows` (exact short texts,
   only when they follow with certainty from the request). The instruction asks for inputs whose
   correct results differ, so a program that ignores its input cannot pass them all. The host drops
   checks it cannot run as given (unsafe file names, keys outside `observe_app`'s syntax) and never
   repairs them. The chat shows the checks after the brief's "Ecco cosa preparo", with "Se ho capito
   male, dimmelo qui". The actor never sees the contract: the checks stay an independent reading,
   and prompts stay byte-identical.
2. **Checker** (`developer_checker.check`, at finish after the host's checks and acceptance by example,
   before the review). It sees neither the code nor Arc's tests. Per kind:
   - `cli`: run the command on each check's input in the project sandbox (`build/app` for a compiled
     program); the person's attachment is copied fresh to `build/checker-in/` when a check names it;
     observed = standard output, or standard error when there is none.
   - `file`: same run, then the named file under `build/` is read and parsed as text.
   - `image`: the written image goes to the vision model (`qwen3-vl:8b`), which answers whether it
     shows what `sees` says, with a description.
   - `web` (Rust host only, 2026-10-29): `check_web` with the check's `steps` (click a control by its
     accessible name, type into a labelled field, press a key); observed = the text the page shows
     afterwards. A console error, a missing file, a step that cannot be done or a page that does not
     load is `program_failed` with what happened (sanity, before any comparison). No perturbations.
     The Python host has no browser: its contract schema has no `web` kind, and
     `extract_job_texts.py --check` reports the two checker texts as different on purpose.
   - `window`: `observe_app` with the check's keys; observed = every text the window's last frame drew
     (the SDK probe records them, which is more exact than reading a screenshot).
   - `none`: nothing to run; the delivery is always reserved.
3. **Universal sanity checks** (`developer_checker.sanity`, no model): the output exists and is not
   empty; two checks with different inputs and different expectations never give the same output;
   one check's input is changed slightly twice (one number moved by one in the last line that has
   one, the last line dropped) and the program must still finish and print something; identical
   output on three or more different inputs means the input is ignored, whatever the contract says.
4. **Comparison.** `shows` fragments are checked by the host (whitespace- and case-insensitive; a number
   must stand alone, `12` is not in `120` or `3.12`). Checks without `shows` go to one judge call on the
   reviewer's model that sees the expected sentence and the observed output only; a "matches" counts
   only with a quote the host finds in the observed output (host-checkable evidence, LEARNINGS
   2026-10-25). Without a judge such checks stay `not_judged`.
5. **Verdict and wording.** `observed_pass` only when every check ran, was observed and matched, and every
   sanity check passed; otherwise `reserved` with a reason code (`no_contract`, `not_runnable`,
   `not_executed`, `stale`, `program_failed`, `no_output`, `input_ignored`, `not_coherent`,
   `missing_text`, `not_matched`, `not_judged`). A verdict holds only for the source state it ran on;
   delivered code that changed afterwards is `stale`. `developer_checker.headline` writes the first
   sentence: "Progetto verificato: …" only for `observed_pass` with no review concern, otherwise
   "Consegnato con riserve: …, ma <reason>." The model's summary, review verdict or any text it writes
   never reaches this decision. `labelled_verified(result)` is the one test, used by the chat, the
   receipt and the bench.
6. **Feedback to Arc.** A deterministic or contract failure (`program_failed`, `no_output`,
   `input_ignored`, `not_coherent`, `missing_text`, `not_matched`) refuses the finish with what the
   checker saw, at most `CHECKER_BLOCKS_PER_JOB = 2` times per job; then the program is delivered with
   the reservation (no single host gate may spend the turn budget, LEARNINGS 2026-10-25). Arc thus
   spends its turns running what it built against what the person expects instead of writing more tests
   about itself.

The receipt keeps `state: verified_build` (a delivered build; the owned-project logic depends on it) plus
`labelled_verified` and `acceptance: {state, reason, checks, ran}`.

## The metric

False-accept rate = deliveries labelled verified (`labelled_verified`) that the hidden verifier rejects,
over deliveries labelled verified. `bench/run.py` records `labelled_verified` and `acceptance` per row;
`bench/report.py` computes `false_accepts` and `false_accept_rate` per model and overall. Rows written
before this change have no label and are excluded, never guessed. `--no-contract` turns the step off for
A/B runs. Regression task: `bench/tasks/sw-timesheet-hours-python` (its verifier rejects a program that
ignores its input or only reproduces the request's example).

## Learning loop

Each future false accept becomes an Arc Bench task with a hidden verifier, as the regression task above.
Trajectories where the checker refused a finish and Arc then delivered `observed_pass` (history rows
`phase: checker` with a reserved state followed by a pass on a later source) are the fine-tuning
examples to keep; collecting them is left to the training dataset work (`training/`).

## Where the code is

| Python | Rust |
|---|---|
| `scripts/developer_checker.py` (removed 2026-11-29) | `host/crates/job/src/developer_checker.rs` (texts in `host/crates/job/texts/checker_*`, from `tests/rust_port/extract_job_texts.py`) |
| `ToolLoopJob.make_contract`, `run_checker`, `acceptance_verdict` (`scripts/developer_tools.py`) | same names in `host/crates/job/src/tool_loop.rs` |
| `developer_runtime.delivery_headline`, `acceptance_receipt` | `host/crates/host/src/developer_runtime.rs` |
| `contract_first` on the app's job class | `developer_runtime/jobs.rs`, `job_runner.rs` |

Tests: `tests/test_acceptance_checker.py` (real sandbox and tool loop), `developer_checker::tests` and
`developer_runtime::tests` in Rust, differential `tests/rust_port/developer_checker_diff.py` (in the fast
differentials).

## Known limits (to measure)

- A contract written without stated examples can expect the wrong exact text (the oracle lesson of
  2026-10-23). The cost is a wrongly reserved label and at most two refusals, never a lost delivery.
  The bench will show how often a correct program is reserved; that rate must stay low.
- The contract call adds one structured call before code and the judge one at finish (Heavy: expected
  tens of seconds each, unmeasured). The plan engine and migrations get no contract, so they are
  always "con riserve".
- The vision path has no recorded run yet.
