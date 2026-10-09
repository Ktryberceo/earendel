# EAR-101 — distribution qualification, 2026-10-09

**Decision: NOT DELIVERED.** The signed/notarized candidate is preserved as test evidence, not a released replacement. **Earendel 0.1.20 remains the distributed baseline.** Owner: Codex, session `01a12011-fb9b-7a62-866e-a9a448689317`, branch `codex/ear-101-document-scope`, source HEAD `d9a92db06a1247259ce7e9cfbd0237b0eedc0ada` plus existing dirty EAR-101 work and the two packaging fixes below. No source commit or clean-checkout identity is claimed; the frozen source manifest records the actual inputs.

## Scope and identity

The user authorized qualification of candidate 8 only and delivery conditional on every gate passing. AGENTS/ROADMAP and the EAR-101 contract/acceptance/evidence were read; the existing branch, modifications, processes and prior ZIPs were recorded before changes. No other task was activated. Version `0.1.21` is reserved in VERSION for this **unshipped candidate**.

Two necessary packaging omissions were repaired in `scripts/mac-setup.sh`: include `literal_input.py` when copying support scripts, and install the current loader/assets on the already-running-stack setup path. An isolated support-directory check confirms the task module imports successfully, literal_input is present, the loader equals the bundle and no bytecode was generated. No dependencies or models were installed.

Candidate 8's flow sources remain unchanged. Its [N07 evidence](n07-candidate8-2026-10-09.md) is reused with its stated limits; external networking was not disconnected again. The old fixture resident-model module redirected its support directory for isolation; the final bundle uses the unchanged production source and an isolated HOME/root. This is a fixture-path difference, not a claimed new offline experiment.

Evidence root: `output/ear-101/release-qualification-2026-10-09/`. Identity: `identity.json`; source: `source-sha256.json`; preflight: `git-before.txt`, `before-sha256.json`. Exact final extracted app:

`/Users/user/Library/Application Support/Earendel/validation-ear-101-final-20261009/Earendel-0.1.21/Earendel.app`

The native app and exact bundled task module used isolated HOME/root and upstream fixture 47422; writer/filter source equality was confirmed in `installed-bundle-source.json`. The final listener used previously free port 47321. The preexisting fixture app/listener on 47421, container, shared services, personal app/data/models and prior work were preserved. Only this session's app/listener were closed after confirmed idle; the observer was stopped. See `owned-cleanup.json`.

## Observed gates

| Gate | Result / evidence |
|---|---|
| Host tests | 130 passed, `host-tests.log`; JavaScript literal-input/download tests passed, `js-tests.log` |
| Final ZIP bundled tests | 130 passed in 5.605 s outside repository using its bundled Python, `PYTHONDONTWRITEBYTECODE=1` and `-B`; harness scripts resolve to final Resources, `bundled-tests.log` |
| Setup support copy | Isolated import exit 0, literal_input and loader correct; `support-copy-check.json` |
| Native F01/F02/F03 | Visible cards, Scarica and actual isolated Mac saves; 38/45/27 bytes respectively equal independent fixtures and authenticated downloads; Unicode, final LF, TAB and whitespace byte equality in `native-saved-bytes.json` |
| Native Cancel | F01 destination `F01-cancel.txt` remained absent; subsequent Scarica/Save succeeded |
| Native Stop / first recovery | Cancelled Medium turn visibly `Richiesta annullata.`, no files/card; owned registries empty before first F01 recovery, one visible attachment and exact 38-byte Mac save; `native-stop-recovery.json` |
| Reopen / repeat download | Original artifact `baed555b-7514-413b-bdba-2c21c22382a1` survives reopen; native repeat save `F01-reopened.txt` equals F01, no regeneration; `post-use-checks.json`. Continued native control after Save is incomplete below |
| Prepared offline | Reused candidate-8 N07; initial offline Light's separate new save remains unevidenced, Medium first recovery's exact Mac save evidenced. No fresh offline installation claim |
| Apple signing/notarization | Accepted submission and stapled ticket, `notarization.log`; strict/deep codesign, stapler validation and Gatekeeper accepted after use, `post-use-checks.json` |
| Integrity | All 1,711 bundle files unchanged, no added/removed files; three cached encodings pycs existed before use and remain unchanged, no added/changed bytecode. Candidate ZIP unchanged; `bundle-before-sha256.json`, `bundle-after-sha256.json`, `post-use-checks.json` |
| Preservation | All 28 prior ZIPs exist and have unchanged hashes, `previous-zips-preserved.json`; no Applications replacement |
| Final native continuity / remaining regressions | **Incomplete: release gate not passed.** Repeated CUA timeouts after successful saves. Remaining final-bundle native viewer, invalid/fault recovery, PDF, ordinary Light/Medium replies, portable typing recovery and quick/extended runs were not completed. Historical candidate-7 passes remain evidence, not final-ZIP passes |

The fresh 42/42 backend campaign and candidate-7 quick 15/15 / extended 48/48 remain in [implementation evidence](implementation.md). They are not rerun counts for this final ZIP. Receiving-Mac validation is pending.

## Scarica timing

Synthetic native chat: `6504af94-d49f-4cca-bf3b-69dfb86e40b5`. A 250 ms backend observer recorded idle plus matching final artifact. Native accessibility observations establish coarse intervals, not continuous frame timestamps. `native-timing-ui.json` and `native-timing-backend.jsonl` preserve times.

| Case | Backend complete/idle observed after submit | Last native observation without Scarica | First native observation with Scarica | Demonstrated additional UI delay |
|---|---:|---:|---:|---:|
| F02 Unicode | 6.058 s | 20.013 s | 39.170 s | At least 13.955 s after completed processing |
| F03 TAB/whitespace | 6.083 s | 37.188 s | 51.052 s | At least 31.105 s after completed processing |

The card and success text were already visible at the no-link observations. Thus the wait contains a demonstrated post-processing UI delay, not inference time alone. Appearance lies in `(20.013, 39.170]` s for F02 and `(37.188, 51.052]` s for F03. F01 processing took 8.666 s but its UI polling failed, so no Scarica interval is claimed. Medium first recovery completed in 8.120 s and Scarica was observed at 32.028 s without an earlier absence sample. Root cause and an exact continuous latency are unestablished; no loader timing change was made.

## Native control blocker

After saving `F01-Medium-recovery.txt`, CUA repeatedly returned `Computer Use server error -10005: timeoutReached`. Independent byte checks prove the save succeeded. After confirmed idle, only the owned app was restarted; native access/reopen worked. Saving the reopened attachment reproduced the same repeated timeout, again with exact saved bytes. Earlier F01 polling also produced a native-pipe closure.

Both retained process samples show the main thread waiting in the AppKit event loop. Logs contain sandbox-extension warnings; no causal link is established. This does **not** prove an application deadlock or diagnose the automation service. It prevents a supported PASS for native post-save continuity and the remaining mandatory native regressions. See `native-control-failure.json`, `native-timeout-sample.txt`, `native-timeout-repeat-sample.txt`, `final-native.log`, `native-timeout-recovery.json`.

## Official icons in the screenshot

The screenshot showed the isolated fixture's stock Open WebUI OI artwork. Before alignment, production 47322 already served all five official bundle assets while fixture 47422 differed. Only fixture static branding was aligned to the exact official bundle, preserving its prior files in `fixture-brand-before/`. Native observation then showed Earendel icons; all five served hashes now match. See `branding-observation.json`, `branding-after.json`. No production service restart or app replacement was needed.

## Handoff

Keep the unshipped candidate and failed/incomplete evidence. Resume **EAR-101 distribution qualification**: resolve or bound native post-save control, then complete the remaining final-bundle regressions and repeat post-use integrity/signing checks. If source changes, rebuild and rerun affected gates; repeat N07 only if its flow source changes. No ZIP is delivered by this qualification record. ROADMAP is authoritative for ownership and the one next task.


## Subsequent verified delivery — 2026-10-09

This failed/incomplete earlier candidate remains preserved. The user-authorized persistent repair loop subsequently completed all final gates on a newly built r8 candidate and delivered 0.1.21. See [final qualification](repair-loop-2026-10-09.md) and [release record](../../release-0.1.21.md). Earlier timeouts/timing/failures are not relabelled PASS. ROADMAP now records the new actually delivered baseline and EAR-102 scoping only as the sole next task.
