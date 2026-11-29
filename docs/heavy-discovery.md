# Finding the Heavy model

Heavy is a role. In the default embedded catalog it uses Inkling 2 Mini, with the stable API name `qwen3.6:35b-coding`. Use the title and installation state reported for the current Mac. The engine selects models for its memory budget and can skip a model that would not fit. A listed role can therefore be unavailable for chat. [Catalog](../host/crates/engine/src/catalog.rs) · [Download plan](../host/crates/engine/src/plan.rs)

The host's `/earendel/models/heavy` handler reads the engine's model inventory. It distinguishes a pending entry from installed weights and consults the running-model inventory for residency. An unavailable inventory cannot establish that the model is missing. When a model has been skipped, the host can name usable alternatives from the download status. [Heavy status](../host/crates/host/src/heavy_model.rs)

## Preparation and recovery

The default embedded engine owns its downloads. The catalog and offer-download code determine source files and integrity checks. The older, explicitly selected Ollama engine has a separate preparation path. It can consult an Ollama manifest for download size when Heavy is known to be missing and detailed status was requested. Its five-billion-byte storage reserve is a disk check for that path. The embedded engine's memory planning uses a separate budget.

[Startup and Heavy preparation](../scripts/mac-setup.sh) · [Rust setup](../host/crates/setup/src/prepare_models.rs) · [Engine downloads](../host/crates/engine/src/downloads.rs) · [Optional model offers](../host/crates/engine/src/offer_downloads.rs)
