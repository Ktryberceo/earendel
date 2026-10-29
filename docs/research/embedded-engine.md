# Embedded model engine (llama.cpp in the app)

Status 2026-10-29: built and unit-tested; **not yet run on the GPU or in the real app** (waits
for the coordinator's GPU slot). Ollama stays the default and the fallback.

## Why

Earendel needs the Ollama app only to run llama.cpp: Ollama 0.40.13 already runs llama.cpp's
`llama-server` (0.8.0-dev, commit 39febd2ad) as its runner, with a Go wrapper that renders
prompts, keeps models alive and serves the API. Bundling llama.cpp removes one separately
installed program.

## What

| Piece | Where |
|---|---|
| llama.cpp release **b11960** (commit `8642541b2`, MIT), macOS arm64 Metal archive, SHA-256 `58e5a5e1…1e3c` (= GitHub's digest) | `scripts/bundle-llama-cpp.sh` → `Contents/Resources/llama.cpp/` (llama-server plus the 10 dylibs it loads, signed with hardened runtime), `licenses/llama.cpp-MIT.txt`, `llama.cpp/PROVENANCE.txt` |
| `earendel-engine` (Rust, `host/crates/engine`) | `Contents/Resources/earendel-engine`, started by `mac-setup.sh` `ensure_engine` |
| Selection | `~/Library/Application Support/Earendel/model-engine.json` `{"engine": "embedded"}`; `EARENDEL_MODEL_ENGINE=ollama|embedded` for one launch. Anything else: Ollama. |

b11960 is the build Homebrew ships as `llama.cpp 0.8.0` on this Mac, so ctx-measure's numbers
with Homebrew's `llama-server` apply to the bundled one.

`earendel-engine serve`:

1. Resolves the pinned models (`catalog.rs`) by manifest digest: Earendel's own store
   (`<support>/models`) first, then `~/.ollama/models` read-only (both of Ollama's layouts:
   `manifests-v2` symlinks to manifest blobs, older `manifests/registry.ollama.ai` files). A
   model is used only if a manifest with the pinned SHA-256 exists and every layer is a blob of
   the stated size; in the background every reused file is hashed once in full (cached in
   `engine/verified.json`) and a mismatch removes it from the router.
2. Writes `engine/models.ini` (router presets) and starts `llama-server` in **router mode**
   (`--models-preset`, `--models-max` = `EARENDEL_MODEL_SLOTS`, `--models-memory-margin 2048`,
   `--no-webui --offline`, loopback port 47323), supervised: `/health` readiness, restart with
   backoff after a crash or three failed health checks, TERM then KILL on shutdown, pidfile with
   start time so an orphan from a killed engine is stopped and an unrelated pid never is.
3. Serves Ollama's API on 127.0.0.1:11434 (`facade.rs`): `/api/chat|generate|embed|embeddings|
   tags|ps|show|pull|copy|delete|version`, `/v1/*` passed through, `/earendel/engine` status.
   If 11434 is taken (Ollama open), it exits before starting llama-server.

Router mode covers everything needed (per-model presets, LRU eviction, load/unload API), so
there is no process per role.

## What stays as with Ollama

- **Interface**: every caller keeps Ollama's endpoints and frames (`message.thinking`,
  `tool_calls` with object arguments sent once complete, `done` frame with
  `prompt_eval_count`/`eval_count`/durations in ns, `details.format = gguf`).
- **Sampling**: the Modelfile params blob of each model is read and used as the defaults the
  request's `options` override, as Ollama does (Heavy temperature 0.6/top_k 20/top_p 0.95,
  Light presence_penalty 1.5, …).
- **MTP**: Heavy runs `spec-type draft-mtp`, `spec-draft-n-max` from its params
  (`draft_num_predict` 2), `spec-draft-backend-sampling`, as Ollama passes them today. Medium has
  an MTP head but no draft setting in its Modelfile, so none here either.
- **Runner flags** as Ollama's: `parallel 1`, `batch/ubatch 512`, `flash-attn auto`,
  `context-shift`, `keep 4`.
- **Keep-alive**: per request (`keep_alive`, default 5m / `OLLAMA_KEEP_ALIVE`, negative forever,
  0 unload now), enforced by the facade's reaper through `/models/unload`.

## What differs (to check in the GPU run)

- **Prompt rendering**: Ollama renders Qwen prompts with its Go renderer (`renderer qwen3.5`,
  `--no-jinja --chat-template chatml`); here the GGUF's own Jinja template renders and
  llama-server's `reasoning-format deepseek` parser splits the reasoning. Tool-call and thinking
  parsing are therefore llama.cpp's, not Ollama's.
- **Context**: fixed per model at load (262144 for Light, Medium, Heavy and Vision; 40960 for
  embeddings), not per request. `num_ctx` in a request is not used: the loaded context is at least
  as large as any value Earendel sends, so a prompt Ollama would have truncated at `num_ctx` is
  kept whole.
- **KV memory at 262144, f16** (from the GGUF attention shape; hybrid models count only their
  full-attention layers): Heavy 5 GiB, Light 8 GiB, Medium 16 GiB, **Vision 36 GiB** (36 full
  layers × 8 KV heads × 128 × 2). Vision at full context needs ≈ 42 GiB with its weights, so
  the router evicts the other models to load it. If that is too slow for photos, set
  `"ctx": {"qwen3-vl:8b": 32768}` in `model-engine.json` (Ollama loads it at 8192 today).
- **Vision weights**: the local `qwen3-vl:8b` (manifest `901cae73…`) has the vision tensors
  inside the weights file, which llama.cpp cannot use as a projector; the registry's current
  manifest (`9cf69da2…`) has a separate projector. The embedded engine downloads that one
  (≈ 6.2 GB) through `/api/pull` the first time `prepare_models` runs. Light, Medium and Heavy
  carry their own projectors and can read images without it.
- `/api/version` answers `0.40.13` (the API level emulated) plus `"engine": "llama.cpp b11960"`;
  `mac-setup.sh` uses that field to tell the engine from Ollama.

## Not done here

- No GPU run, no real-app run (chat, project request, image with Ollama quit).
- No Swift change: the setup window still says "Motore AI" for both engines.
