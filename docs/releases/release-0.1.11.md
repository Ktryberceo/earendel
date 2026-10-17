# Earendel 0.1.11 — first-launch delivery

Date: 24 September 2026. Scope: open the app, obtain a correct first answer, stop an active response, retain history, and reopen three times. Receiving-Mac acceptance remains pending.

## Changes

- Ship a signed, relocatable CPython 3.12.14 runtime. The app no longer relies on developer Python, Homebrew or Xcode on the receiving Mac.
- Download Light, embedding and vision initially, approximately 15.2 GB of measured model weights. Medium and Heavy are optional. Container images and application data require additional space.
- Finish configuration before displaying the chat; propagate configuration failures, own and cancel the setup process group, and reuse completed downloads on reopening.
- Use an 8192-token/one-model profile below 32 GiB RAM, otherwise 32768 tokens/two model slots. The final prompt budget follows the same ceiling. Lower-memory hardware has not been physically validated.
- Exact calculations skip web search, automatic memory retrieval and tool selection. The authoritative result is published after provider shutdown, with matching stored text and structured output. No answer is prefilled into a still-running stream.
- Disable automatic follow-up, tag and title generations and background memory review. Existing memories remain stored and readable, but are not automatically rewritten after turns. Titles use the question.
- Require Developer ID signing, notarization, stapling and verification of the regenerated delivery ZIP.

## Validation

The development Mac is an M2 Max with 64 GB RAM and an existing Docker/Ollama installation and existing user data. This is not a clean-machine installation test.

- Unit/integration suite: 29 tests passed, including structured completion events, failed saves, late-cancellation isolation, setup child-process termination, installed-model menus and the smaller context budget.
- Final source API acceptance: 12/12 correct, median 1.915 seconds. The harness covers short answers, exact arithmetic, code reading and instruction following. It is not a universal latency guarantee or a full quality benchmark.
- Native source verification: chat `295c585c-c022-42c8-9a81-2f2e2261dcf7` displayed 391 and 55 once each. Stored content and structured output remained correct after a follow-up. Stop was clicked during an active long analysis; the task log recorded cancellation at 587 ms and the upstream chat had no remaining task IDs. A subsequent request displayed RIPARTITO.
- Superseded ZIP native verification, retained as diagnosis evidence: chat `f658bdd9-beb5-48df-90bc-5d7f03978e9a` displayed 391 and 55 once each, stopped an active analysis (835 ms in the module log), then displayed RIPARTITO. Read-back confirmed 391, 55 and RIPARTITO in stored history.
- Bundled Python: all 29 tests also passed under CPython 3.12.14. Imports and calculation succeeded outside the repository with a system-only PATH. The running task-loop process uses the extracted app's Python and scripts; bundled sources match the final source.
- Delivery ZIP integrity and credential/data exclusions passed. Python includes three upstream encoding bytecode files sealed at build time; no runtime writes are needed in the app. Run developer checks with PYTHONDONTWRITEBYTECODE=1 as well as -B so child Python processes also preserve the bundle seal. A test-only extraction was discarded after the harness omitted that environment variable; the final acceptance uses a fresh extraction.
- Final artifact initial native checks: chat `8645ca6c-5eb8-41f7-9c94-e783d9b264e9` displayed 391, 55 and RIPARTITO; active Stop was observed and recorded at 857 ms. No task IDs remained after Stop or after the next answer. See [native observations](validation/0.1.11/native-observations.md).
- Three native quit/reopen cycles passed on the final extracted artifact: history retained, new replies CICLO1/CICLO2/CICLO3 visible, and no upstream task IDs remaining after each response. The signature, stapled ticket and Gatekeeper assessment still passed after the full sequence.

## Final artifact

`dist/first-launch/Earendel-0.1.11.zip`

SHA-256: `1e6203eb70c86923e85743c2fc35b83d209973794ee172d3ba02db9c0c883288`

Apple notarization: Accepted, submission `f8c1adff-acf1-4a1a-a2fc-e97a27f42593`. Stapling and Gatekeeper assessment succeeded. Evidence: [validation files](validation/0.1.11/).

A superseded native reopening run failed its third short request at the 45-second deadline. Ollama logs showed an auxiliary generation running for 2m54s after the preceding visible answer, blocking the next request. After disabling auxiliary generations and automatic memory review, the same chat displayed LIBERO and its upstream task list was empty. Final-package reopenings are repeated after this correction; the earlier run is not counted as a pass.

During validation, an earlier candidate exhibited a premature cancellation failure and a late write that could replace a corrected answer with model output. That candidate is superseded. Open WebUI was restarted once during diagnosis; the final acceptance must not rely on that candidate's results. The final policy waits for completion or its deadline before replacing calculation output and serializes shutdown before publishing even an already-correct stored number.

## Distribution boundary

This build targets Apple Silicon and macOS 14 or later, with a Docker Desktop version compatible with the receiving macOS. Docker terms and any operating-system authorization are completed by the recipient. The app does not bypass Gatekeeper.

The Python archive comes from [Astral python-build-standalone, 20260901](https://github.com/astral-sh/python-build-standalone/releases/tag/20260901). Its pinned SHA-256 is `81a359f1cfadd4da11766534c5913791cea55f26e1bb902cacd2a531bb1e4b2b`; upstream licenses and PROVENANCE.txt are included in the app. Models, Docker and Ollama are installed separately on first launch.

The existing 0.1.10 application in /Applications is preserved. Test artifacts are extracted outside the repository. No account credentials, chat database or backups belong in the delivery ZIP.

## Receiving-Mac task

1. Transfer the final ZIP, extract it, move Earendel.app into Applications and open it.
2. Complete Docker/macOS prompts and the initial model downloads.
3. Verify 17 × 23 → 391 and (8 + 14) * 5 / 2 → 55, without duplication or later replacement.
4. Start a long answer, stop it while active, then request a short answer.
5. Quit and reopen three times; check saved history and a new response each time.
6. Record the macOS version, errors and waiting times. Do not classify this gate as passed before it is performed on the receiving Mac.

The next bounded task is PDF reading, image interpretation and real file download on that Mac. Backup still requires GnuPG and is outside this first-launch gate.
