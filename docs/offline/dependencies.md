# What needs to be present for offline use

Offline use starts after the required files are on the Mac. The standard app and a fully provisioned installation have different contents.

| Dependency | Where it comes from | When it is needed |
| --- | --- | --- |
| Chat server and its Python dependencies | [Bundle builder](../../scripts/bundle-open-webui.sh) and [hashed wheel requirements](../../packaging/open-webui/requirements.txt) | The host launches Open WebUI locally. A new installation does not need Docker, Postgres or an external vector service. |
| Inference engine | The app includes the Rust engine and [llama.cpp binaries](../../scripts/bundle-llama-cpp.sh). | Local inference needs model weights too. [Catalog](../../host/crates/engine/src/catalog.rs) and [downloads](../../host/crates/engine/src/downloads.rs) describe them. |
| Voice | [Voice bundling](../../scripts/bundle-voice.sh) and [downloadable pieces](../../host/crates/engine/src/pieces.rs) | Available operations depend on the corresponding executables and weights. |
| Project toolchains | [Tool discovery](../../host/crates/sandbox/src/toolchains.rs) and the engine's downloadable pieces | Generated projects need tools appropriate to their language. The capability service checks prerequisites, including Apple's developer tools where needed. |
| Project libraries | [Curated packages](packages.md) and the engine's [mirror](../../host/crates/engine/src/mirror.rs) | Available libraries can be reused offline once downloaded. The regular build leaves the mirror outside the app. |

Web search, remote connectors and cloud inference require access to their respective services. Availability of local chat does not imply that every optional feature is ready. See [startup](../../scripts/mac-setup.sh), the [capabilities service](../../host/crates/host/src/capabilities.rs) and the [offline installer design](installer.md).
