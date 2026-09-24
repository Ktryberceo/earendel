# Native and installer observations — 2026-09-24

- Reproduced the previous `plistlib.load(sys.stdin.buffer)` exception with a binary plist piped to bundled CPython 3.12.14. New tests exercise binary and XML bytes.
- Mounted a generated DMG with spaces in its volume name through the new helper and bundled Python, read its proof file, detached it and removed only its owned mount directory.
- Downloaded the official https://ollama.com/download/Ollama.dmg through the new helper, with measured byte/rate/percent events. Mounted it, found Ollama.app and verified its vendor signature with `codesign --verify --deep --strict`. Detached it; did not install or alter the existing Ollama service.
- Official DMG SHA-256: 3a32f8574920d432c39a480ab499d901c9a7c3ff0e823626d7bcf3632b1e3c4f.
- Development-only native preview ran an actual setup-runner child with a controlled exit 7. The phase, error, Retry, expandable details and Show report appeared. A diagnostic ZIP existed before Show report opened Finder with that ZIP selected. The fake password was redacted in both UI and archive. A retry produced a distinct attempt/archive. Preview numbers/scenarios are fixtures, not production throughput evidence.
- Final notarized ZIP extracted outside repository into Application Support/Earendel/validation-setup-0.1.13. All 48 tests passed with its bundled CPython and actual bundled scripts, with bytecode disabled.
- Launched that extracted 0.1.13. Native phase 4 displayed “Carico Arc Light in memoria…” with an active spinner and elapsed time. Setup completed with exit 0 (6.82 s on an already provisioned host). Chat then opened, preserving existing history.
- Native chat 74f62bd2-8a4c-4c8f-bb88-0132d33df866 answered PRONTO to the exact-response prompt and returned to idle controls.
- Strict signature verification and Gatekeeper passed after app use. /Applications/Earendel.app was not replaced.
- No fresh Docker installation, receiving-Mac rerun, login launch, sleep/wake or system restart was tested in this release. Simultaneous Light+Medium residency was not demonstrated; this busy host retained Light.
