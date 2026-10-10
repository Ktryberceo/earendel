# EAR-102 D02 — owned API integration

This increment connects the native frontend preview controller to an actual
Node backend in the selected copied project. It does not train or replace a
model and does not close the generated frontend/backend or Snake acceptance.

## Actual implementation

An admitted server.mjs exports handleRequest(req,res). A fixed host runner
imports it under macOS confinement and inherits the retained paired loopback
listener FD; no application ports, shell commands or socket close/rebind are
accepted. The same Workspace capability connects FrontendPreview to /api.
Readiness requires the real owned HTTP listener and a private host nonce, not
application prose or a READY string alone. Sources and host metadata cannot be
written by the runtime. Its private HOME/TMP is writable; external/unrelated
loopback, external files, internal/build data and process-fork are denied.

API startup is bounded at10s and lifetime at300s. Request/response limits are
64KiB/1MiB with a2s response deadline. Static preview remains available when the
API lifetime expires; README/native status disclose the five-minute bound and
restarting the preview creates a fresh API session. Missing Node/handler/local
dependency and startup failure are product errors, not placeholder responses.

Stop/source identity change/capability revocation kills and reaps the owned
child/process group before releasing the port reservation and removing policy/
temporary files. Startup allocation/thread/callback faults clean up and permit a
first recovery. The product controller stops both resources on window/project
Stop and source-edit admission, preserving cleanup authority after a failure.
Shutdown attempts every session and retains failed sessions for explicit retry.
The native quit request allows bounded API startup/cleanup acknowledgment.

The integration review identified a preview-start/developer-edit race. Preview
startup now holds the existing ADMISSION lock; a later developer request stops
the completed session before editing the same copied root. A real delayed
preview startup and subsequent source edit exercise this ordering.

## Evidence

- Final API specialist:12/12 actual Node+sandbox tests PASS10.851s. Covers actual
  HTTP200/422, paired preview, confinement canaries, same-byte inode replacement,
  allocation/thread failure, noisy child callback errors, Stop during startup,
  bounded request/response/hung handler/lifetime and first recovery.
- Independent review repeats allocation and spawn-callback faults, observing
  actual child/group absence and no remaining descriptors/temp resources.
- Controller tests exercise selected/copied actual API empty GET, valid POST201,
  invalid POST422, Stop, first fresh restart and unchanged originals; admission
  ordering and attempt-all shutdown with an injected cleanup failure are included.
- Prospective F01 fixture is frozen before inference in
  [manifest](f01-prospective-fixture.json), with existing source in
  tests/behavior-fixtures/frontend-project-v1. It is a synthetic EXISTING backend,
  not backend output produced by Earendel or B01 completion. Baseline Node checks
  and its name-normalization test pass.
- Root runs the actual fixture through ProjectSessions import/preview/owned API:
  GET200 empty1.210s; invalid POST422; fixture unavailable POST5031.204s; valid
  POST2011.205s; subsequent GET200 stored row1.205s. Original hashes unchanged,
  Stop completes; no model or shared service contacted. Ignored proof
  output/ear-102/developer-loop/d02-f01-api-fixture-proof.json SHA-256
  ab94a57adc4fd4898e9fed473cbf7e2d4c909afbd512d8a0ee03c32208c19246.
- Final API log /tmp/ear102-api-tests-python312-final-r3.log SHA-256
  57ed5613a63992756510355ddb4e08abb049977cc8c13aa8502ff9fead1d7091.
- Full Swift typecheck, build/setup shell syntax and JavaScript3 regressions PASS.
- Final full source suite509/509 PASS86.039s, including controller8/8 and API12/12
  on the current integration. Log /tmp/ear102-d02-api-full-source-tests-r2.log
  SHA-256 348369bca4c9cb3355af23e9f53827794b4d48ef3d5c7ced5461a99641734cdf.
- First full source run509 tests in76.041s retained one context-floor error:
  globally adding Node-preview guidance increased Rust context beyond the existing
  guard. The guidance now belongs only in Node prerequisites; Rust instructions,
  complete source/repair action and27648B guard remain unchanged. Targeted review
  flow21/21 PASS1.102s. Retained failed log
  /tmp/ear102-d02-api-full-source-tests.log SHA-256
  c60820f879cb9166a3dba48edf7fe64aa58a6b41101f2a53835c36a127ab6385.
- Stable0.1.21 ZIP rehashed unchanged at this increment:
  0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24.

## Remaining observable gates

New clean native/external-bundle qualification, actual folder-picker/preview/
keyboard proof, the generated F01 screen/form/loading/empty/success/error flow,
responsive desktop/mobile inspection, and F03 second-turn edit/test/Stop/recovery
remain open. D03 produced endpoint/defect/migration proof remains queued; D01
original Light/Medium/Snake/native acceptance remains retained. Stable0.1.21,
Applications, personal models/data/shared services and all old DEV/ZIP evidence
remain preserved; no new release or role completion is claimed. ROADMAP owns the
current task and exactly one next action.
