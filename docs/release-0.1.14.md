# Earendel 0.1.14 — PDF available on the first action turn

EAR-001 fixes the false file-completion path. Explicit file requests now require a real write_file receipt and an authorized downloadable artifact with matching metadata and SHA-256. Unverified model prose stays hidden. A missing tool gets one recovery inside the same turn; otherwise the user sees an honest error. Duplicate calls and completed-message replays reuse the file. Scarica still opens a destination chooser; chat creation never claims automatic Desktop saving.

## Validation

60 tests passed on the host and with bundled CPython outside the repository, with bytecode disabled. Live synthetic first-action creation, stream suppression, byte-level downloads, content parsing and replay/idempotency passed. In the extracted native app, one request produced a PDF attachment, the PDF opened, save cancellation created no local file, and a second save wrote matching bytes to Desktop. Arithmetic, Stop, subsequent chat and PDF creation passed. Native discussion about PDFs created no file; model explanation quality remains a limitation. Strict signature, stapled ticket and Gatekeeper passed after use.

Detailed evidence, raw results and harness limitations: [EAR-001 validation](validation/ear-001/observations.md).

## Distribution

- Artifact: `dist/ear-001-final/Earendel-0.1.14.zip`
- Source: `cbf532dc1b2a12d244b06df28bf5cfeb96c8f57a`
- SHA-256: `24945f76f62205f4673673722eaa38424b46bfceb789f9d3ba76902d47e7f00e`
- Apple notarization: `eee9444f-5df8-4bb5-9110-9c96fd3bdfdb`, Accepted.

Quit Earendel and replace the app in Applications with the app from this ZIP. Preserve Application Support and installed models. The previous 0.1.13 ZIP is retained. Receiving-Mac verification of 0.1.14 is pending; its successful 0.1.13 installation/first answer is separate evidence. Manual replacement remains the update policy.
