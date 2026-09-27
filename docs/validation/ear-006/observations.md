# EAR-006 observations — 2026-09-28

Owner Codex, session `01a0e505-1649-7011-85bc-d9a85995ad92`, branch `codex/ear-006-measured-behavior`. Distributed baseline stays 0.1.19. Protocol and 30/10 development/reserved split frozen in commit `4f3d553`.

## Inspection and preservation

Pre-existing modifications to creative/reliability/video specifications and untracked AGENTS/planning/skill/brand/prior evidence preserved. Shared Ollama PID 49368 and Docker are not restarted. Applications and older ZIPs untouched. Final 0.1.19 ZIP SHA-256 remains `467ea8b2887518b4789633a0d109999da2ce876d6afeff9d077f13d62172e6bd`.

The running native app was the repository dist copy. Its 47321 task module reported `2026-09-23.5`, revision `444e683e1ca8e3ba3d28b05d045372950acf471f6f88c9bf962587ec5a637fdb`, without the portable verification route. This is an observed source/runtime mismatch, not a diagnosis of the historical screenshot 500. The installed `write_file` and embedded context/behavior filter matched the 0.1.19 source byte-for-byte.

The development-only driver reuses production Runner, Backend and complete_traced directly against actual Open WebUI/native Ollama, without a replacement server or inference shortcut. All 19 shared Python source files in its baseline snapshot match the final 0.1.19 ZIP; see `output/ear-006/baseline-provenance.json`. Its automatic app_version lookup is 0.0 because it is a source snapshot; it is not evidence of the native app version. Model digests, saved parameters, instruction/tool/filter/source hashes and resource observations are recorded per campaign. No private chat/document is used as a fixture; synthetic responses are kept separately from privacy-safe diagnostics.

User feedback recorded verbatim: “ho visto funziona” (2026-09-28). General confirmation of use only; not all gates, another Mac, or root-cause confirmation.

## Automatic checks

101 existing host tests passed in 6.165 seconds with `PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v`; `output/ear-006/host-baseline-tests.log`. Protocol, driver and both fixture hashes matched the frozen manifest; 40 unique cases total.

## All backend attempts retained

| Attempt | Terminal counts | Wall time | Cleanup |
|---|---|---|---|
| baseline-development | {'failed': 1, 'unobservable': 89} | 3.888 s | resource_release_failed |
| quick-diagnostic | {'passed': 15} | 69.976 s | released |
| baseline-development-02 | {'passed': 81, 'failed': 9} | 533.226 s | released |
| candidate-1-development | {'passed': 84, 'failed': 6} | 449.833 s | released |
| candidate-2-development | {'passed': 84, 'failed': 6} | 524.225 s | released |

The first arithmetic response actually equalled 391, followed by resource_release_failed; it is not a behavioral PASS. Read-only inventory subsequently showed no provider tasks or resident models. Its exact cause is not established. A diagnostic run of the unchanged production quick suite passed 15/15 with transparent observation of the existing lease operation; it does not erase the failure or establish native-started acceptance.

The full baseline failed Markdown and PDF/TXT-with-format-words 3/3 each. Static inspection independently selected `.json` for the latter two despite their requested PDF/TXT format. [Hypothesis 1](hypothesis-1.md) changes only output-format selection before an explicit document-content clause. [Hypothesis 2](hypothesis-2.md) then adds one concise literal-content instruction. Frozen inputs, model digests, saved parameters, model system instructions, write_file tool and evaluation driver remain identical; only file_contract.py and its generated filter copy differ.

Both candidates improve the affected family from 0/6 to 3/6, a 50 percentage point gain, but **fail the fixed requirement that every affected case pass 3/3**. PDF improves 0/3 → 3/3, including actual PDF structure/text/bytes and duplicate replay. TXT now produces a verified .txt attachment, but omits the expected terminal period 3/3. Authenticated retrieval of those synthetic files confirms `PDF CSV JSON`, 12 bytes, SHA-256 `536810a2f38c560ca57ca58f344db33fdf65d5086e7bd807bf375e9b9ffe10ae`; the frozen oracle requires 13 bytes. Neither candidate regresses any of the 81 previously passing case repetitions. Markdown remains failed 3/3 and is not claimed fixed.

The second instruction provides no measured gain and has been removed from the working prototype; its exact source and outcomes remain preserved in commit `7d0a529` and `output/ear-006/candidate-2-source`. The remaining unshipped contract source is byte-identical to candidate 1, which passed all 102 host tests. Candidate 2 separately passed 102 tests in 4.753 seconds; unit success did not override failed backend gates.

## Fixed stopping condition and remaining work

The two-attempt limit established before inference is exhausted, with the development gate still failed. No criteria were loosened and no best responses selected. The terminal-period wording is ambiguous without an explicit literal boundary; do not add marker-specific heuristics or retrospectively declare the mismatch a PASS. A future protocol/corpus revision must clarify this prospectively and establish a new repeated baseline under the same strict correctness/no-regression thresholds.

The 10 reserved cases remain unexecuted and their frozen bytes unchanged. They have not been used to repair either candidate. Reserved comparison, native chat/Stop/PDF/open/save/cancel/duplicate/Heavy checks and final-package gates remain pending. No signed/notarized candidate was built or delivered. Final ZIP extraction/bundled tests, post-use integrity, notarization and Gatekeeper therefore do not have a new PASS. The quick 15/15 result is development/backend evidence only. When a candidate qualifies, repeat extended as well as quick because this session observed a transient resource-release failure; do not infer lifecycle safety from the content-only patch.

The shared context filter was restored to its exact pre-experiment baseline source and active/global flags. The original listener/application, shared Ollama/Docker, model files, Applications copy and older ZIPs were not replaced/restarted/deleted. The mismatch between the running older task listener and distributed 0.1.19 remains recorded; future native acceptance must establish the exact launched package and live module revision.

Local raw evidence is under `output/ear-006/`: per-attempt report.json, configuration.json, synthetic-observations.json, diagnostics, lease trace and independently retrieved synthetic artifact bytes/hashes. The versioned [comparison.json](comparison.json) retains every attempt and per-case outcome/error/time, including the initial failure and all 89 unobservable cases. `tests/summarize_behavior_evaluation.py` reproduces it from the raw terminal reports.

Final read-only check at 2026-09-27 23:15:17 UTC (2026-09-28 local): no provider tasks or evaluation processes; original Docker/Ollama/app PIDs still present; old listener revision unchanged; installed filter restored exactly; model/runtime comparison and all frozen inputs unchanged; original distributed ZIP hash unchanged. [Preservation record](final-preservation.json). An independent audit also verified exact JSON values and types (including boolean vs integer distinctions) for all 12 structured-response repetitions in each full campaign.

**Session outcome:** EAR-006 incomplete. Only its measured contract prototype and evaluation infrastructure are retained; 0.1.19 remains the distributed baseline. Known blank window/preview until resize and receiving-Mac limitations remain open. Next action/ownership is solely in ROADMAP.md.
