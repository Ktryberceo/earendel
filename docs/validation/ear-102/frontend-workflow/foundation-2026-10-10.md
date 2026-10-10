# EAR-102 D02 — selected project and preview foundation

User reprioritized frontend/backend progress on2026-10-10. Existing D01 sources,
model failures and Snake requirements remain retained and open. No additional
Snake inference was run after that direction. This change is Earendel tooling,
not model training, a model migration or distributed-release evidence.

## Implemented

Native Progetti locali panel selects one directory with NSOpenPanel and imports
an atomic bounded copy. Source import opens directory ancestry and files through
no-follow descriptors; excludes sensitive/internal names before content reads,
rejects races/aliases/symlinks/hardlinks/nonregular files and cleans abandoned
stages. Limits:128 UTF-8 files,128KiB per file,1MiB total. Known binary assets are
excluded explicitly and counts represent pruned entries rather than unread
children. Original-source identity/bytes are checked at snapshot boundaries.

The authenticated local host requires a separate native-only0600 key, current
account and UUID window for selection/control. It never sends this key to the
chat or preview renderer. Imported receipts and project roots remain host-owned;
caller/model roots and ports confer no authority. Native controls expose the
copied project ID for an explicit frontend Node request in chat.

FrontendPreview serves admitted snapshot HTML/CSS/JS on retained paired IPv4/
IPv6 listener descriptors, checks complete source identity on requests and stops
before source edits/checks, window Stop and host shutdown. Optional /api proxy
accepts only a live capability owned by the SAME Workspace; no serialized URL or
port grant, no credentials/cookies/redirect headers forwarded. Real owned API
fixtures exercise HTTP success/error, truncation/limits/deadline/rebind denial.
Native preview uses a nonpersistent cookie store, no chat script/bridge and exact
owned-origin navigation policy. The product currently starts a static preview;
it reports api_connected:false truthfully. A produced backend's owned session
attachment remains a required subsequent integration, not a claimed result.

Imported Node projects check their actual .js/.mjs/.cjs sources, including nested
modules, rather than requiring a synthetic main.js. Actual Node syntax checks
and exported-function tests verify a valid project and reject a malformed module.

## Verification and retained corrections

- Import specialist:26/26 actual filesystem/FD tests PASS.
- Preview specialist:17/17 actual HTTP/capability/lifecycle tests PASS,7.416s.
- Native controller:5/5 account/key/import/real preview/Stop/recovery tests PASS;
  final api_connected:false status asserted in the follow-up targeted run.
- Source regression suite:494/494 PASS60.179s on r2; first run494 tests FAIL with
  one newly named test fixture accidentally using the excluded discussion word
  example, one missing diagnostics module fingerprint, and an actual Stop race.
  All retained in /tmp/ear102-d02-foundation-source-tests.log. The Stop repair
  marks/cancels turns BEFORE yielding to preview shutdown, so a late provider
  acknowledgement cannot escape cancellation. Existing8 lifecycle tests PASS.
- Full Swift typecheck (ChatPolicy,SetupView,VerificationWindow,DeveloperWindow,
  EarendelWindow) PASS. Build/setup shell syntax and3 JavaScript regressions PASS.
- r2 log /tmp/ear102-d02-foundation-source-tests-r2.log; final controller log
  /tmp/ear102-d02-final-session-checks.log. No inference or shared-service mutation.

## Boundaries

This is development implementation and source-level verification. No native
picker/visual/keyboard workflow, final external-bundle qualification or completed
F01–F03 role is claimed. Native pane proof, original selected frontend request,
actual loading/empty/success/error API integration and subsequent edit/Stop/
recovery still require observed evidence. D03 backend endpoints/defect/migration
remain queued. Distributed0.1.21, Applications, personal data/models and all
previous DEV copies/ZIPs remain preserved; no new version delivered. ROADMAP is
sole authority for task state and the next action.
