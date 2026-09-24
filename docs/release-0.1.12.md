# Earendel 0.1.12 — model preparation

## Scope

Prepare a transferable Apple Silicon app whose first launch downloads Light and Medium automatically, reports real download/loading/readiness states, and leaves Heavy optional. This supersedes the 0.1.11 initial-download policy; earlier release evidence remains historical.

- Required models: qwen3.5:9b, qwen3.8:27b, qwen3-embedding:4b, qwen3-vl:8b (approximately 33 GB of current weights).
- Optional Heavy: native Earendel menu, explicit download, progress, interruption/retry, then an explicit chat refresh. Installation does not preload Heavy.
- Downloads resume through Ollama, skip installed models, verify completion through `/api/tags`, and check disk headroom for each missing model.
- On at least 64 GiB RAM with an estimated 34 GiB reusable memory, attempt to preload Medium then Light; verify `/api/ps`. Otherwise preload Light only and explain that Medium is downloaded and loads when selected. Ollama makes the final admission decision.
- Existing services do not bypass model preparation. Setup must succeed before displaying chat. Errors expose a retry button.
- Chat requests keep their model resident. Model selection only records the selection; it sends no auxiliary inference. The lifecycle monitor only releases loaded models after window close, never reloads from a timer.
- Vision, Heavy, memory pressure or other Ollama clients can evict a chat model; its next explicit request may need to reload it. No promise of permanent simultaneous residency.

## Verification

- 42 automated tests pass, including streamed download failure/retry against a local test server, insufficient disk, small-memory fallback, memory-pressure admission, false-readiness prevention, Heavy without preload, and no periodic preload during chat. Existing arithmetic/cancellation/context checks remain included.
- 12/12 local API response cases pass; median completion 1.435 seconds in this run, not a performance guarantee.
- Native candidate: preparation correctly displayed Light ready / Medium downloaded, then opened chat. Heavy menu reused the installed model and displayed its completed state; `/api/ps` still contained only Light afterwards.
- Live memory admission evidence: on the loaded M2 Max 64 GiB host, the initial dual-load experiment caused Ollama to evict Medium when loading Light (`system_limited=true`, 5.9 GiB system free vs 7.1 GiB predicted). The final policy checks available memory first to avoid this repeated work. It did not close other applications or force a simultaneous residency claim.

## Verification boundaries

A full fresh download, fresh Docker/Ollama installation and simultaneous real Light+Medium residency remain to be tested on the receiving Mac. Download recovery is covered by a local streamed HTTP fixture; no existing user model was deleted merely to simulate a fresh machine. This Mac already had all required models and Heavy installed. The 128 GB receiving Mac has not been accessed.

## Final artifact

`dist/model-readiness/Earendel-0.1.12.zip`

SHA-256: `6436821f215cb89ff4d4a6e16fed9c48464a78546e8c662235f43b2e31dde6bd`

Apple notarization Accepted: `ad0398a2-30a0-462e-a79e-0920325d4282`. Stapling and Gatekeeper assessment succeeded. Strict signature verification and Gatekeeper still passed after native use. The 0.1.11 ZIP and `/Applications/Earendel.app` were preserved.

The final ZIP was extracted to `~/Library/Application Support/Earendel/validation-models-0.1.12/`, outside the repository. All 42 tests passed using the included Python and the actual bundled scripts. Native chat `124cf20e-f1b7-4b9f-8b16-61cb5788dc93` displayed 391 once, Stop interrupted active analysis, and the next reply was PRONTO. Three real quits/reopens retained history and completed AVVIO1, AVVIO2 and AVVIO3 with no remaining upstream task IDs. The first reopening also recovered an intentionally stopped Earendel task module, starting it from the extracted bundle.

A separate real Medium request completed MEDIUMPRONTO in 12.991 seconds including cold loading on this busy host; the native Light chat subsequently completed LIGHTPRONTO. This confirms both models can answer here, not simultaneous residency or cold-start performance on the receiving Mac.

Evidence: [validation directory](validation/0.1.12/), including the earlier dual-load experiment, final native observations, API results, extracted-bundle tests, signature and notarization records.
