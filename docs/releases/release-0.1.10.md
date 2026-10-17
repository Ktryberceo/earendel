# Earendel 0.1.10 — delivery record

Documentary close of the installed release. This note does not add a version. The creative capability plan is a later, separate change and is not part of this release.

Delivered baseline:

| Item | Value |
|---|---|
| Commit | `cc84d40` on `codex/earendel-stability-delivery` |
| App | `/Applications/Earendel.app` |
| Zip | `dist/Earendel-0.1.10.zip` |
| Notarization | `ae252680-84e5-4bff-a188-78d57da342f3`, keychain profile `aegis-notary`, status Accepted |
| Ticket | `xcrun stapler validate` succeeded on the installed app |

An independent check confirmed a valid signature, Gatekeeper `accepted` / `Notarized Developer ID`, a valid ticket, and that the 33 bundle files in the zip match the installed app. After the checks below, on 2026-09-24, `codesign --verify --deep --strict` was still valid, the staple still validated, and `spctl --assess --type execute --verbose=2` still reported `accepted` / `Notarized Developer ID`. No `__pycache__` was inside the bundle. Code and configuration were not changed, so the 45-minute session was not repeated.

## Checks run on 2026-09-24

These are the checks for this close. They are not the same records as the night of 23 September.

### API acceptance suite

`scripts/verify-delivery.py` talked to `http://127.0.0.1:47321`, the module used by the installed app. It did not type into the native window.

Register: [acceptance-0.1.10-2026-09-24-api.jsonl](../output/delivery/acceptance-0.1.10-2026-09-24-api.jsonl)

20 cases, 20 passed, median 1.3255 s. Header and footer in that file name version `0.1.10`, commit `cc84d40`, date `2026-09-24`, and mode `api`.

[acceptance-0.1.9.jsonl](../output/delivery/acceptance-0.1.9.jsonl) is an earlier API run, kept as-is. It is not a suite rerun of the installed 0.1.10 app.

### Native window, three close and reopen cycles

App: `/Applications/Earendel.app` only. Each cycle quit the installed app, opened it again, typed “Rispondi soltanto con 42.”, and waited for a new assistant message whose text was `42` and whose `done` flag was true.

Register: [reopen-0.1.10-2026-09-24.jsonl](../output/delivery/reopen-0.1.10-2026-09-24.jsonl)

| Cycle | Result |
|---|---|
| 1 | Failed. The window was already open, and no new `42` was saved. |
| 2 | Passed. Chat title `42`. |
| 3 | Passed. Chat title `Ciao`. |
| 4, 5, 6 | Three consecutive passes, each after a real quit. Titles `Ciao`, `Ciao`, `Rispondi a 42`. Timestamps 1790234557, 1790234577, 1790234596. |

Cycles 4–6 are the consecutive close/reopen proof. Cycle 1 stays in the register.

[reopen.jsonl](../output/delivery/reopen.jsonl) is older: one pass and two failures. It was not overwritten and it is not the 0.1.10 proof.

### Real file create and download

Mode: API, with `tool_ids: ["write_file"]`, so the tool runs. The model’s sentence is not the proof.

Register: [file-create-0.1.10-2026-09-24.json](../output/delivery/file-create-0.1.10-2026-09-24.json)

The assistant output contains `function_call` and `function_call_output`. File `verifica-chiusura-0.1.10.txt` (`b64d62e2-a111-4b3f-8104-1b6b51074569`) downloaded with HTTP 200 and body `VERIFICA-CHIUSURA-010`.

## Historical session, not repeated

[session-45.jsonl](../output/delivery/session-45.jsonl) contains more than one run. The last run, on the installed 0.1.10 app, lasts 2703.6 seconds and has 669 events, each marked `ok`. Those events are repeated steps inside one session (255 short replies, 85 corrections, 85 PDF asks, and so on). They are not 669 independent tests.

The harness marked a file step `ok` when the reply text contained the expected string, including a call that was only written out. That is not the file proof above. The harness is [session_45.py](../output/delivery/session_45.py).

Swap lines of `0.0` mean no measured increase on that step. The machine already had about 11818 MB of swap at the start of that run and about 11803 MB at the end. They do not mean the Mac had no swap.

## Measured results

These numbers come from recorded runs. They are not a rule for every future request.

| Case | Thinking off | Thinking on |
|---|---|---|
| Short reply `42`, search enabled, five API samples | First text 0.13–0.17 s, finished 0.19–0.24 s | One chat sample was still waiting at about 3 s. One direct Ollama sample for a single word took 16.3 s. |
| Expression `(8 + 14) * 5 / 2` | Wrong answer in 0.52 s (`105`) | `55` in 25.9 s |
| Attached sample PDF, asked for the code `48291` | Visible answer in about 0.3–1.7 s | The trace ran for minutes and the visible answer stayed empty on that run |

The PDF row is that one document and that one question. It does not show that every document should skip reasoning.

The API suite on 2026-09-24, thinking off on Arc Light, passed 20/20 with median 1.3255 s. That set includes the short reply, the history cases, and the two code cases `12` and `22`. It does not include the three-step expression above.

## Current configuration

Arc Light (`qwen3.5:9b`) sends `think: false`. Arc Medium and Arc Heavy do not set that flag, so they keep the model’s own thinking. An attached file is marked full context, and that request also sends `think: false`. This is a fixed setup, not a choice made per question.

## Known limits

- With thinking off, Arc Light gave the wrong value for `(8 + 14) * 5 / 2`. A fast wrong answer does not meet the quality bar.
- With thinking on, the same expression was right, and the sample PDF question produced no visible answer before the trace was stopped. Those are two different outcomes. Neither one is a policy for all documents or all calculations.
- The machine already had about 11818 MB of swap at the start of the 45-minute run. A recorded delta of `0.0` means no measured increase on that step.

## Not implemented

Dynamic reasoning is later work. It is not in 0.1.10.

1. Separate information extraction, analysis, calculation, and tool actions.
2. Exact calculation goes through a deterministic calculator that checks the expression. Arithmetic is not left only to the model.
3. Choose reasoning from a representative set of requests. Do not build rules around `42`, `48291`, or the single expression already tried.
4. Define a time limit, a visible progress state, and a cancellation that actually stops the work.
5. A failed or expired request must be reported as such. A fast wrong answer does not pass.

The creative capability documents are a plan and two skill specifications. They are not features of this release.
