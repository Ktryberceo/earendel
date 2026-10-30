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

## Heavy and Light together

In 0.3.1 rc1 every chat message runs Light (routing) and then Heavy. Ollama 0.40.13 cannot keep
both at 262144: its scheduler predicts Light 30.5 GiB + Heavy 37.2 GiB = 67.7 GiB, whatever the
KV type, against about 34.6 GB really used (session C, `ctx-256k-step3.md`). It evicts one for
the other, and the first word arrives after 25–62 s. The host's own diagnostics on the founder's
Mac show 0 of 19 requests in the last six hours with the first word under 10 s, and routing alone
took 7–26 s.

The router decides differently. Each model runs in its own `llama-server` child process.
`--models-max` caps how many are loaded, and `--models-memory-margin` enables memory accounting
(`server-models-sched.cpp`). The router measures each model at its real arguments (context, KV
type, MTP) in a measure child, then evicts least-recently-used models only while the new one does
not fit in Metal's working set minus the margin. On the M2 Max that working set is 53084 MiB, so
49.8 GiB after the 2 GiB margin.

Footprint before compute buffers (`earendel-engine models`; weights plus KV at each model's context):

| Model | Weights | KV f16 | KV q8_0 |
|---|---|---|---|
| Heavy qwen3.6:35b-coding, 262144 | 21.1 GiB | 5.0 GiB | 2.7 GiB |
| Light qwen3.5:9b, 262144 | 6.1 GiB | 8.0 GiB | 4.2 GiB |
| Embedding qwen3-embedding:4b, 40960 | 2.3 GiB | 5.6 GiB | 3.0 GiB |

Heavy and Light together need 40.2 GiB in f16 and 34.1 GiB in q8_0. Both fit in 49.8 GiB.
Adding the embedding model (used only by Open WebUI's document search) fits only with q8_0, at
42.1 GiB. `model-engine.json` sets the KV type: `"kv_cache": "q8_0"` for every chat model, or
`{"*": "q8_0", "qwen3.6:35b-coding": "f16"}` per model.

Models folder: `EARENDEL_MODELS_DIR`, else `"models_dir"` in `model-engine.json`, else
`~/Library/Application Support/Earendel/models`. Ollama's `~/.ollama/models` is no longer read
by default. `"ollama_models": true` (or a path, or `OLLAMA_MODELS`) reuses it read-only. First
start downloads 55.6 GB (Light 6.55, Heavy 22.62, embedding 2.50, Vision 6.19, Medium 17.74);
each model needs its size plus 5 GB free when its turn comes, so about 61 GB in all.

**Progressive start (EAR-132, decided 2026-10-16, built 2026-10-30).** Startup downloads and loads
only Light, then the window opens. `earendel-engine serve` downloads the rest in the background,
in the order Heavy, embedding, Vision, Medium, with the same pinned manifests and checksums. A
failed download is retried every minute. Heavy is loaded as soon as it is on disk.

While a model downloads:
- `/api/tags` lists it with `details.format = "pending"`, so the chat can choose Heavy and setup
  still knows it is not there.
- A chat or project request for a chat model still downloading is answered by Medium if it is
  on disk, else Light. Non-JSON answers start with
  "_Arc Heavy si sta ancora scaricando (45 %, circa 12 min): rispondo con Arc Light._". When
  Heavy is on disk, the next request goes to it.
- An image sent to Vision gets a plain answer that images are not available yet.
- `/api/embed` answers 503 with the reason. Attached documents do not need it: Open WebUI runs
  with `RAG_FULL_CONTEXT` and `BYPASS_EMBEDDING_AND_RETRIEVAL`, so documents go in as full text.

The app's Quit stops the engine: mac-setup starts it with `EARENDEL_ENGINE_FOLLOW=Earendel`, and
it shuts down once the app has been gone for two checks 5 s apart. That covers Quit, a crash and
Force Quit. The running download pauses at its next chunk, keeps its partial file and resumes at
the next start. A project card done while its model was still downloading ends with
"_Arc Heavy si stava ancora scaricando: questo progetto l'ha fatto Arc Light._", or "…la prima
parte l'ha fatta Arc Light." when Heavy arrived during the job.

`GET /earendel/downloads` on the engine gives every model's `state` (missing, queued,
downloading, failed, downloaded, loaded), `usable`, `done_bytes`, `total_bytes`, `percent`,
`speed_bps`, `eta_s` and `error`, plus `active`. The host's `GET /earendel/status` passes it on as
`downloads` and says in `activity` what downloads and who answers meanwhile.

Defaults with no `model-engine.json`: KV `q8_0` for the chat models, `--models-max 3`, and
keep_alive forever (the router still evicts by count and measured memory). Downloads are on
(`"allow_pull": false` turns them off). With the embedded engine, `earendel-setup prepare-models
startup` downloads every model of the menu that is not on disk, in this order: Light, Heavy,
embedding, Vision (weights and mmproj), Medium. Each download uses the manifest pinned by
SHA-256 in `catalog.rs` from registry.ollama.ai and checks every file's SHA-256 before it is
used. An interrupted download resumes with `Range`. Then startup warms Heavy and then Light. The
setup window shows "Scarico <model>…" with "<model>: <done> / <total> MB" and the percentage for
the whole model; the engine announces every layer's size right after the manifest. If the
network is unreachable, a file fails its checksum or the registry's manifest has changed, the
setup window says so and offers Retry. Vision at 262144 with q8_0 KV needs about 25 GiB, so
loading it evicts the least recently used of Heavy and Light.

`scripts/engine-residency-probe.py engine` loads both, records each child's footprint, the
router's measured memory and swap, then times 5 Light+Heavy turns and flags any reload.
`… app --since <epoch>` reads the `route` and `first_content` events of messages typed in the
real app. The goal is the first word in under 10 s on 5 new messages.

## Not done here

- No GPU run, no real-app run (chat, project request, image with Ollama quit).
- No Swift change: the setup window still says "Motore AI" for both engines.
