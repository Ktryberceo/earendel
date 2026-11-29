# Offline installation

The current [macOS build](../../scripts/build-mac-app.sh) packages the app, its native helpers, the embedded inference engine and the chat. Model files and optional tools can be downloaded during preparation. Packaging can include the offline library mirror when explicitly enabled. A fresh Mac with just the standard app may therefore need a network connection before it can run its first local model or build a project.

## Design for a disconnected first installation

A complete offline distribution would need the signed app, the weights selected for the target Mac, required toolchains and libraries, and a verifiable manifest. Apple's developer tools would need to be available for jobs that require its SDK or linker. The [catalog](../../host/crates/engine/src/catalog.rs), [downloadable pieces](../../host/crates/engine/src/pieces.rs) and [offline package sources](../../scripts/offline-packages/) define inputs that such a distribution would have to account for.

A release claiming disconnected first installation needs a separate acceptance run. Start from a clean compatible Mac with network access disabled, check each required component, then run a real chat, document request and project using only the installed files. Record the observed outcomes and any unavailable optional capabilities. A test using previously cached weights demonstrates reuse of those weights.
