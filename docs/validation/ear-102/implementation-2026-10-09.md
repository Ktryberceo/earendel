# EAR-102 frontend implementation and correction loop — 2026-10-09

Status: in progress. ROADMAP.md owns state. Stable 0.1.21 preserved; no release or Applications replacement.

## Implemented

Explicit authenticated brief → bounded model design JSON → trusted autonomous HTML renderer → stored chat artifact → retrieved canonical byte/metadata verification. Filterable catalog, local form, keyboard FAQ. No arbitrary model code/assets/network. Literal title/category binding, server-owned filename, current-turn authority and idempotency enforced. Bundle/setup/fingerprint paths include the new module.

After stored frontend success, a server-owned turn marker removes tool schemas on the next provider request. Inlet clears forged/stale markers. Provider settlement and canonical retrieval remain required before publication. This repairs Medium repeated write_file calls without increasing the 90-second deadline or publishing early.

## Evidence and preserved failures

195/195 host tests (5.514 s) and external bundled-Python tests (6.141 s) passed with final boundary/category code. Node download/literal-input tests and shell syntax passed. Independent security review found no executable model data or authority downgrade. [Campaign history](campaign-history.json); full synthetic reports/bytes in isolated worktree output/ear-102.

r3 substring oracle missed extra catalog items; strict count/order/labels/types/category/FAQ oracle added without changing briefs. r4 semantic mismatches and r5–r8 tool-repeat/cleanup failures retained. r9 repaired tool repetition and released resources; category mismatch and readiness mismatch after source was changed during campaign prevent final qualification. r10 passed8/8, resources released. Exact-name regression found category substring binding; corrected to complete declared names, all9category tests pass. r11 is final frozen-source rerun in progress.

Corrected Light browser artifacts: catalog three items, category/search/no-results/select status; required fields/email validation/local-only confirmation; FAQ Enter expansion to exact 9–18; Unicode filter. Mobile measured viewport/document390/390; no overflow, CSP denies connections, no src/href/action elements. Screenshots retained in output/ear-102. Initial viewport attempts measured1280 and are not mobile proof. Preview serves actual bytes on fixed-route loopback HTTP. Tool policy rejected direct file:// navigation; saved-file opening is not claimed.

## Fixture boundary

Owned internal-network WebUI/allowlisted local Ollama relay on47522, own listener47521 and fixed-route preview47580. Continuous external IP probes1.1.1.1/8.8.8.8 denied; local chat/Ollama HTTP200. Shared services/models/EAR-101 fixture preserved. Host internet not disconnected; fresh offline installation unproven.

Native DEV copy extracted outside repo from stable ZIP: isolated bundle ID/ports/prepared setup/private fixture auth, ad-hoc signature. Product Python copied unchanged. Blank startup caused by omitted DEV ChatPolicy port adjustment; corrected harness-only; native chat now loads. No release signing/notarization claim.

## Remaining

Freeze source; full tests and strict8-case Light/Medium; native creation/Cancel/Save/replay/Stop/first recovery/errors and TXT/PDF/chat; prepared-offline native use; quick/extended profiles; post-use bundle integrity. Direct saved HTML browser-open unverified under tool policy. EAR-102 first increment remains active; other role packs deferred.
