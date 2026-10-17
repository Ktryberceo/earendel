# Earendel 0.1.13 — setup recovery and native preparation

## Problem and behavior

The receiving Mac failed before installing Ollama: Python plistlib tried to seek a pipe while decoding hdiutil output. The installer now parses captured bytes and mounts into its own temporary directory. Failed mounts retain the installer file. HTTP downloads preserve partial files and resume with Range/If-Range where supported.

Preparation now shows five phases in the Earendel Night/Ice identity. Percentages and transfer rates represent received bytes; loading and checks without a measurable total use a spinner. Elapsed time and a quiet-operation notice avoid a frozen-looking screen. Technical details are expandable; Retry starts a new attempt. Required/optional model policy is unchanged from 0.1.12.

Local telemetry writes one attempt directory under `~/Library/Logs/Earendel/Setup/`: structured events, elapsed times, failure stage, exit code, app/system versions and read-only service/residency snapshots. Setup failure exports a ZIP automatically to Downloads, falling back to `~/Library/Application Support/Earendel/Diagnostics`; Show report reveals it in Finder. Common credentials, emails and home paths are redacted. No environment, chat or document collection and no automatic upload. This covers setup failures, not arbitrary later app crashes.

## Verification

48 tests pass on host and with final bundled CPython 3.12.14 outside the repository. They include the binary/XML pipe regression, owned-mount cleanup, HTTP resume, diagnostic redaction/export, heartbeat/failure streaming and existing cancellation/model/readiness tests. The official Ollama DMG was downloaded, mounted and signature-verified without installing it. A controlled native failure generated a real ZIP, its Show report action selected it in Finder, and retry created a separate attempt.

The extracted app completed preparation and displayed a successful native PRONTO reply. Signature and Gatekeeper remained valid afterwards. Evidence and exact boundaries: [validation](validation/0.1.13/native-observations.md).

## Distribution

Artifact: `dist/setup-recovery/Earendel-0.1.13.zip`

SHA-256: `6aff00e4f6d71504d50e421213726b01dc8f78949cd19fa8fa977b653676ac25`

Apple notarization Accepted: `743a138f-c86b-4449-b09d-cab97b7ba3b8`. Stapling and Gatekeeper passed.

On the receiving Mac, quit Earendel and replace its app in Applications with the app from this ZIP. Keep Application Support and model data. Launch and allow setup to continue; if it fails, send the generated diagnostic ZIP. The previous screenshot's exact failure is reproduced and corrected locally, but a successful fresh installation on that Mac is not yet verified.

## Parallel runtime comparison

The isolated comparison was created in a separate worktree/task and did not change this application's runtime. Its first report has insufficient measured data to choose a performance winner: inference did not run because of the coordination gate, memory pressure and unverified llmster isolation. The user's subsequent Ollama/MLX question is handled in that task. There is no runtime migration in 0.1.13.
