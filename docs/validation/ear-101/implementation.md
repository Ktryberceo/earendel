# EAR-101 implementation observations — 2026-09-29

Candidate 8 has now passed the bounded local implementation acceptance, including the [prepared-offline N07 run](n07-candidate8-2026-10-09.md); it is **not delivered**. The original native literal-input failures have been corrected. The user-operated offline sequence on candidate 7 remains [recorded separately](offline-observation-2026-10-09.md); after its intermittent F01-recovery failures, candidate 8 changed only the skill's model instruction. [ROADMAP](../../../ROADMAP.md) owns status and the single next action. The [contract](../../skills/document-text-export/contract.md) and [acceptance card](../../skills/document-text-export/acceptance.md) keep their original byte oracles. Distributed Earendel remains **0.1.20**.

## Candidate 8 prompt correction — 2026-10-09

The user's offline screenshot showed two failed F01-recovery turns before a correct 38-byte card. Authenticated fixture history identifies one completion without a tool result, followed by one `input_mismatch` where the model supplied altered `content`; the third explicit F01 request succeeded. Candidate 7's generic instruction asked for complete content while its skill instruction asked for no arguments and also displayed a `path` argument. Candidate 8 gives this skill one unambiguous `write_file`-without-arguments instruction, including its one corrective continuation. The ordinary file-action instruction is unchanged. The four-file diff and the installed candidate-7 snapshot are preserved in `output/ear-101/candidate-7-installed-before-prompt-fix/`; current installed hashes are in `candidate-8-prompt-source-sha256.json`.

| Current check | Result / evidence |
|---|---|
| Host and external bundled Python | 130/130 each; bundled run outside the repository with `-B`, `PYTHONDONTWRITEBYTECODE=1`, zero bytecode. `output/ear-101/bundled-prompt-fix-tests.json` and `.log` |
| Composer and link JavaScript | Literal F01–F07/editor checks and message-specific Scarica link checks pass; `node --test tests/test_literal_input.cjs tests/test_download_links.cjs` |
| Targeted real F01 | 6/6, three new requests each on Light and Medium, cleanup released; `output/ear-101/prompt-fix-F01-1/` |
| Full real backend | 42/42 F01–F07, three repetitions each on installed Light/Medium; no skipped/failed case, cleanup released. Installed writer/filter match candidate-8 source; Ollama 0.40.1. `output/ear-101/prompt-fix-full-1/{report,configuration,synthetic-observations}.json` |
| Native F01, fixture owner | First submission created one visible `nota.txt` card without a retry; Scarica saved 38 bytes matching both the authenticated file and frozen F01. The chosen save-dialog filename accidentally appended to `nota.txt`; the isolated saved file is retained unchanged. `output/ear-101/native-candidate8-F01.json` |
| Native Stop/recovery, fixture owner | Medium F07 was visibly cancelled without a card; `/api/tasks` later returned zero. The **first** subsequent F01 in the same chat created one correct 38-byte card. `output/ear-101/native-candidate8-stop-recovery.json` |
| Permission-negative native check | An ordinary synthetic fixture account with model-read access but without writer/filter access received a visible prerequisite error before storage and no card. The temporary model grants were restored to the original empty state. This is an A08 refusal, not a successful skill invocation. `output/ear-101/native-candidate8-permission-refusal.json` |
| Prepared-offline N07 | Nineteen consecutive samples showed both host and fixture external TCP down with local Ollama/task/WebUI up. Light F01 and the first Medium F01 after Stop each produced exact 38-byte artifacts; the Medium recovery attachment was saved to the Mac with exact bytes while offline. The initial Light artifact had a successful attachment GET but no separately evidenced new Mac copy. [N07 observations](n07-candidate8-2026-10-09.md), `output/ear-101/n07-candidate8-observations.json` |

The isolated fixture was updated from the candidate-7 snapshot only after its task registry was idle. Its task listener was restarted on 47421 with upstream 47422; the shared 47322 service, native Ollama, personal app/data and previous release ZIPs were not changed. A synthetic owner account was used for the current native check; no product role pack or release was activated. Candidate 7's N07 observation cannot be labelled a candidate-8 offline pass: its direct external TCP logger had ended before the manual test and the source differs at the instruction boundary. Candidate 8 has its own contemporaneous connectivity and byte evidence above.

## Native input continuation — 2026-09-29

The native composer boundary is now corrected without changing F01–F07 oracles. `literal_input.py` adapts only the audited Open WebUI 0.11.4 RichTextInput chunk (SHA-256 `9cda4840053aa3c7284725f4b18dcbe6b07bc22bce16d376d6534961dfa21696`). Literal candidates use current editor JSON and plain-text insertion, with no saved clipboard/request override. Unknown upstream bytes are refused. The local proxy versions the module graph and loader URL; the native entry request bypasses an old cached page without clearing cookies or chat storage. Ordinary Markdown serialization remains unchanged.

| Current check | Result / evidence |
|---|---|
| Host suite | 129 passed; `output/ear-101/unit-tests-input-final.log` |
| External bundled Python | 129 passed, zero bytecode; `bundled-input-final-tests.json` and `.log` |
| Composer behavior | Frozen F01–F07, edits, clear/new turn, rich/plain nodes and non-skill paths pass: `tests/test_literal_input.cjs`, `input-js-tests.log` |
| Current real backend | 42/42 F01–F07 checks, three repetitions on each installed Light/Medium model; cleanup released. `output/ear-101/current-full-2/report.json`, `configuration.json`, `synthetic-observations.json`; candidate 6 backend identical to candidate 7 |
| Native request and stored bytes | F01 38/38, F02 45/45 including final LF, F03 27/27 including TAB and blank line; exact submitted requests also match: `native-candidate5-bytes.json`, synthetic chat `c2160f96-81f1-45ab-964e-73f7490a4744` |
| Native save/cancel/reopen | Cancel destination absent; reopened F02/F03 saved exact bytes, read in TextEdit with Unicode/TAB/line breaks: `native-input-saved.json`, `native-saved/F02-input-fixed.txt`, `F03-input-fixed.txt` |
| Native download failure | Fixture-only 503 on one synthetic attachment URL displayed “Download non riuscito”; no Save panel. Removing the fault allowed a 27-byte matching save from the same file ID, without generation: `native-download-error-observed.json`, `native-saved/F03-after-error.txt` |
| Native Stop and invalid input | Medium request visibly cancelled with no card; subsequent F01 saved exact 38 bytes in chat. Malformed block showed guidance before a subsequent valid request succeeded: `native-lifecycle-input-final.json`. The first Light Stop attempt finished too early and is not cancellation evidence |
| Native ordinary PDF | Preview visibly rendered without resizing; Cancel then Save exercised. Saved 695 bytes equal authenticated content, SHA-256 `6f21634fe4330e55ff90decc5c4e02f67099eead1c2431552e44fcd7a07eeffd`: `native-pdf-input-final.json`, `native-saved/PDF-input-regression.pdf` |
| Native ordinary replies | Both installed Light and Medium visibly replied `PRONTO`; no attachment or skill routing: `native-ordinary-replies-input-final.json` |
| Native portable-run interruption | Typing in chat stopped the owned quick run with `user_activity`: 5 passed, 10 cancelled, cleanup released. `native-typing-input.json`; cancelled cases are not counted as passing regressions |
| Native-started quick regression | 15/15 passed in 64.846 seconds, cleanup released; `native-quick-input-final.json`, run `44703de75eb04f7c847592c0c5e26d53` |
| Native-started extended regression | 48/48 passed in 556.977 seconds, cleanup released, original 30/90/180-second idle intervals retained; `native-extended-input-final.json`, run `60f8aad9600246f88cbf34f3b661aa25` |

[Compact native/source evidence](native-input-continuation.json) maps N01–N07 to these observations and records installed writer/filter and model identities. Evidence filenames without a prefix in this section are relative to `output/ear-101/`.

`EarendelWindow.swift` now refuses non-success download responses before offering a destination and reports transport failure; save-panel cancellation remains silent. Candidate 7 records this Swift source and candidate 6 backend files **identical byte for byte** in their source manifests. Native fixture compilation remains an ad-hoc development build, never a release.

The first adapter attempt still used a cached old entry page and failed F02 at 44 bytes; `native-input-adapter-attempt1.json` is retained. The initial fixture rebuild used the production navigation policy instead of its isolated-port copy and could not navigate; the second build corrected only fixture source selection. On container restart, upstream reset its unmounted fixture loader to an empty file; it was restored from the repository. The production compose already mounts that file read-only. No personal cache was cleared in this continuation.

A full campaign admission was refused before inference with `memory_unavailable`, pressure level 2; `current-full-1/admission.json` and `memory-admission-input.json` remain recorded. After normal pressure returned without terminating unrelated processes, `current-full-2` completed with 42/42 passing and cleanup released. The admission refusal remains separate and is not a test pass.

At this earlier preparation point, N07 was **unverified**. An owned Docker internal-network probe denied external `1.1.1.1:443`, but also denied the existing host-native Ollama endpoint at `host.docker.internal:11434`, including with an explicit host-gateway mapping. `offline-container-probe.json` and `offline-container-host-probe.json` preserve these observations. They did not establish an end-to-end offline request/save/Stop/recovery. Shared host networking, Docker services and native Ollama were not reconfigured to bypass this environment limitation. The earlier process-sandbox loopback probe is likewise not N07 evidence; the later user-operated candidate-8 N07 is recorded above.

## Earlier implementation checkpoint (preserved)

The sections below record the previous candidate and its failures, before this native correction. Their older counts are not current aggregate acceptance.

### Historical implementation and preservation

After the completed [scoping](scoping.md), the user authorized the proposed implementation with “procedi pure allora”. Work remains on `codex/ear-101-document-scope`, based on `d9a92db`; no commit or release was produced. Original modified documents, untracked work, personal data/models, Applications and previous release artifacts were retained.

The candidate reuses file-contract selection, reasoning/filter metadata, `write_file`, authenticated metadata/content retrieval, existing turn ownership/cancellation/replay and diagnostics. The skill has fixed identity/version and validates filename, UTF-8 payload, permissions and installed writer/filter/model support. The writer binds omitted/null arguments to authenticated original input; explicit substitutions fail. Downloaded bytes must match both the receipt and frozen expected input. A verified attachment is published through the existing authenticated event endpoint. No general skill loader, role system, new production endpoint, dependency/model installation or release was added.

`packaging/loader.js` additionally associates Scarica links with the owning message: filename-only matching was ambiguous when multiple turns/branches used `nota.txt`. This is part of the same artifact-identity outcome.

### Historical evidence boundaries

| Check | Observation | Evidence |
|---|---|---|
| Existing baseline tests | 103 passed before implementation | Earlier turn execution record |
| Current candidate host tests | 127 passed | `output/ear-101/unit-tests-current.log` |
| Current candidate with bundled Python outside repository | 127 passed; zero `.pyc` files | `output/ear-101/bundled-tests-final.log`, `bundled-tests-final.json` |
| Download-link identity regression | Same filenames in separate messages, hidden branch and repeated refresh passed | `tests/test_download_links.cjs`, `output/ear-101/download-links-test.log` |
| Full real-backend F01–F07 campaign | 42/42 byte/content checks on installed Light and Medium, three repetitions each; owned cleanup released | `output/ear-101/full-1/report.json`, `configuration.json`, `synthetic-observations.json`; **candidate-2 source**, before later publication/name-binding changes |
| Final candidate targeted real checks | 4/4 F01/F07 on Light/Medium; exact bytes and one persisted card per request; cleanup released | `output/ear-101/post-publication-1/report.json`, `configuration.json`; candidate-4 source |
| Initial native download | Cancel observed, then Save produced 38 bytes equal to F01 and authenticated content | `output/ear-101/native-download-F01-initial.json`, `native-saved/F01.txt`; earlier candidate, not acceptance of all native gates |
| Current native reopen/download | Correct message-specific Scarica links after refreshing the owned fixture cache; reopened F01 saved 38 exact bytes | `output/ear-101/native-download-F01-final.json`, `native-saved/F01-final.txt` |
| Current native Stop and invalid-input recovery | Visible cancellation, zero late card; subsequent 38-byte exact file. Malformed block showed guidance; next request succeeded | [Lifecycle evidence](native-lifecycle.json); invalid input was not present in subsequently saved history |
| Current native input fidelity | F01 matches; F02 loses its intentional final LF, F03's TAB becomes a space before dispatch. Original fixture bytes fail | [Exact synthetic input/artifact evidence](native-input-boundary.json) |
| Offline setup probe | macOS process sandbox allowed loopback HTTP and denied a direct external socket. No end-to-end offline skill run established | `output/ear-101/local-only.sb`; **not N07 PASS** |

The 42/42 result covers backend bytes, not the whole acceptance card. Do not promote it to native acceptance or silently attribute it to a later source snapshot. Frozen source manifests are `output/ear-101/candidate-{2,3,4}-source-sha256.json`; installed writer/filter fingerprints and model parameters are captured by the driver. Historical EAR-006 corpora were not changed.

### Isolated environment and historical native limitations

Validation used only synthetic chats in the owned `earendel-ear101-fixture` container at 47422, from the already installed Open WebUI v0.11.4 image. It has separate storage/account. The existing native Ollama and already downloaded Light/Medium models were used sequentially; the driver checks the original 47322 task registry for idle before dispatch. Shared services were not restarted or reconfigured.

The native development fixture is an APFS copy of 0.1.20 with candidate resources, the same Swift source with 47321 replaced by isolated 47421, a distinct bundle ID, fixture-only setup/readiness and residency paths, and an ad-hoc development signature. No distributable ZIP or notarization was made. This is **not a final-ZIP gate**. The backend fixture initially lacked Earendel's existing loader asset; it was then supplied. The fixture's own cache was retained in `output/ear-101/native-cache-before-final-assets` when refreshing changed assets. No personal cache was cleared.

The native UI showed one final verified card and rendered success text without a resize for F01. The subsequent F02/F03 attempts showed why API tests are insufficient: a self-consistent attachment can still differ from the intended literal fixture when the composer changes text before the backend receives it. The backend oracle correctly checks its authenticated request, but cannot recover characters already lost by the input serializer. Rich and plain input source inspection also shows whitespace conversion in the existing WebUI serializer. No claim is made that this defect is fixed, nor that switching input modes proves preservation.

### Failed attempts and refinements retained

- Initial 4096-byte F07 model-copy attempts failed with provider `token repeat limit reached`; F02/F03 passed in the same runs. `boundaries-1` and `boundaries-2` remain failed 2/3 reports. This was a provider error, not evidence of altered stored bytes. Binding original text and projecting only the bounded action made `boundaries-3` pass 3/3 without changing the fixture, byte cap, model parameters or deadline.
- The first native turn omitted chat ID. The candidate now provisions that chat through the existing authenticated API under the same turn owner before inference/write; unsupported missing-identity shapes still fail.
- Suppressing the writer's early event initially left no visible card. Sending `files` after saving then caused duplicate persisted cards because that event appends server-side. The candidate uses `chat:message:files`, which replaces the UI field without a second append; cancellation clears it through the same channel.
- A native Light call supplied `path: null`; its explicit rejection is preserved in `output/ear-101/native-chat-final-inspection.json`. Omitted/null filename now binds to the validated name, as omitted content binds to validated text; explicit wrong values still fail.
- A new deadline test initially expected `scaduta`; the existing file-action policy reports `fallita` with the truthful file failure notice on expiry. The corrected test asserts that policy **and zero further dispatch**, preserving the initial test log `unit-timeout-oracle-initial.log`. The 90-second deadline did not change.
- Native F02/F03 remain failed against their frozen fixture oracles. No input or expected value was edited to turn those observations into a pass.

### Acceptance work remaining at the earlier checkpoint

The concrete blocker is lossless literal input through the actual native composer. Resolve it within this same EAR-101 outcome, then repeat F02/F03 and verify saved Unicode/tab/newline bytes. Do not replace TAB with spaces or remove F02's final LF from the oracle.

At this earlier candidate point, native Stop/recovery, malformed-input recovery and reopened F01 download were evidenced above, while negative storage/download error rendering, F02/F03 native saved-byte fidelity, full native regressions and prepared offline N07 still needed evidence. Those checks were performed in the later candidate sections. Deterministic fault tests do not establish native behavior. No receiving-Mac claim is made.

### Earlier session closure

Only the owned fixture app, listener on 47421 and `earendel-ear101-fixture` container were stopped after their task registry was idle. Container/storage, synthetic records, caches, failed candidates and reports remain available for follow-up. The original 0.1.20 app/listener, Docker stack and native Ollama were not stopped. Preexisting modified documents plus AGENTS/skill-system hashes match the initial inventory (`output/ear-101/preservation-final.json`). Source snapshot hashes match the final candidate; documentation paths and `git diff --check` pass. No completion/release claim is made.

Files changed for this implementation continuation: `scripts/file_contract.py`, `scripts/reasoning.py`, `scripts/context_budget.py`, `scripts/write_file_tool.py`, `scripts/task_loop.py`, `scripts/runtime_diagnostics.py`, `scripts/pin-chat-models.py`, `scripts/mac-setup.sh`, `scripts/portable_verification.py`, `packaging/loader.js`, `tests/behavior_evaluation.py`; new `tests/test_text_export.py`, `tests/test_download_links.cjs`, `tests/behavior-fixtures/text-export-v1.json`. Documentation: ROADMAP, CHANGELOG, README, contract/acceptance refinements, this report and the two native evidence JSON files. The earlier scoping files and unrelated preexisting modifications remain preserved.

## Current continuation closure — 2026-09-29

The native literal-input boundary and download-error behavior were corrected before the candidate-8 prompt change. That candidate-7 stage had 129 host and 129 external bundled-Python tests, composer/download-link JavaScript checks, 42/42 real skill byte checks, native N01–N06 observations, and native-started quick 15/15 plus extended 48/48 with cleanup released. Those counts alone did not certify N07, a final ZIP or another Mac. Candidate 8 adds the separate evidence above; no release or receiving-Mac claim follows from it.

At that point N07 remained the environment gate: a prepared isolated environment had to deny external networking while preserving the complete native app, local provider, task, storage and save path. The earlier internal-network probe did not meet that condition; the later user-operated candidate-8 run did. No fresh offline installation, crash-safe exactly-once behavior, or resolution of historical startup/layout limitations is claimed.

Before shutdown, both owned and original task registries were idle. Only the owned native app, listeners and `earendel-ear101-fixture` container were stopped; synthetic storage, reports, source snapshots, caches and failed attempts remain. `output/ear-101/input-final-shutdown.json` confirms original app/listener/residency/Ollama processes remain running and the baseline listener returns HTTP 200. The internal probe network remains an unused fixture; shared networking was not altered. The download fault is disabled.

`preservation-input-final.json` verifies the initial AGENTS, skill-system and three unrelated modified document hashes; all match. Candidate 7 source hashes match the repository. `baseline-input-final.json` verifies the unchanged distributed 0.1.20 ZIP SHA-256 `de4286e78a4bc46a577d2841d88fc94ad6208a33e288b9dc2e1c2275331e7fa6`. Documentation paths and `git diff --check` pass. No commit, installation, model download, new release or shared-service restart was performed.

Files changed in this native continuation, in addition to the earlier implementation inventory above:

- New `scripts/literal_input.py`, `tests/test_literal_input.py`, `tests/test_literal_input.cjs`.
- `scripts/task_loop.py`, `scripts/runtime_diagnostics.py`, `scripts/mac-setup.sh`, `scripts/build-mac-app.sh` for the pinned input adapter and source/packaging identity.
- `packaging/EarendelWindow.swift` for fresh entry requests and download-failure presentation.
- `README.md`, `CHANGELOG.md`, `ROADMAP.md`, `docs/skills/document-text-export/contract.md`, this report and `native-input-continuation.json` for behavior, evidence and handoff. The acceptance byte oracles are unchanged.
- Synthetic continuation evidence and saved artifacts under `output/ear-101/`; no release artifacts replaced.
