# External dependencies of Earendel (inventory 2026-10-29)

**Summary for Giuseppe.** I counted 27 external resources Earendel 0.3.0 needs, checked by
reading the code and with `otool -L`, `which` and the process list on this Mac. The app's binaries
(`Earendel`, `earendel-host`, `earendel-migrate`, the bundled Python) use only macOS libraries: the
app itself is already self-contained. What depends on the network or on separately installed
programs is the installation (Docker Desktop, Ollama, four Docker images, about 56 GB of models), the
chat (Open WebUI, Postgres, Qdrant, SearXNG in Docker) and above all Arc's builds, which take Node and
ffmpeg from Homebrew, Rust from rustup and clang, the SDK and swiftc from Apple's tools.
Three sessions are already working on the engine, the chat and web search. In this one I removed the
builds' dependency on Homebrew and rustup: an offline tools package (Node 24.19.0, Rust 1.97.1,
ffmpeg 9.0.2, with pinned checksums, about 0.9 GB) that the host uses first. Still external: Apple's
tools (not redistributable: they go into the offline kit as a package you download), the crate,
wheel and npm mirrors (project ready below; `cargo` must be reopened in the sandbox) and what the
other three sessions cover. The offline installer's project is in [installer.md](installer.md).

## How this was checked

- **Code:** `scripts/mac-setup.sh`, `scripts/build-mac-app.sh`, `scripts/bundle-python.sh`,
  `scripts/prepare_models.py`, `scripts/prepare-rea-tools.py`, `docker-compose.yml`,
  `packaging/*.swift`, and the Rust host (`host/crates/sandbox/src/{workspace,policy,exec,observe,artifacts}.rs`,
  `host/crates/host/src/{heavy_model,task_loop/state}.rs`, `host/crates/job/src/developer_agents.rs`).
- **Binaries:** `otool -L` on `output/dist-0.3.0/Earendel.app`: `MacOS/Earendel` links only
  `/System/Library` frameworks and `/usr/lib/swift`; `earendel-host` and `earendel-migrate` link
  `libz`, `libiconv`, `libSystem` from `/usr/lib`; every Mach-O of the bundled Python links only
  `/usr/lib` and `/System/Library` (plus its own `@loader_path` Tcl/Tk). Homebrew's ffmpeg links 19
  Homebrew libraries, so it cannot simply be copied.
- **This Mac:** `which` with the host's search order (below), `ps -axo` (Docker Desktop running with
  `--analytics-enabled=true`; Ollama serving `qwen3.6:35b-coding`), `docker images`, `ollama /api/tags`.
- The installed `/Applications/Earendel.app` is 0.1.26; the inventory follows the code of `main`
  (0.3.0, Rust host) and the 0.3.0 build.

Owner column: **engine** = session embedded-engine (llama.cpp inside the app instead of Ollama),
**owui** = session owui-native (Open WebUI without Docker, SQLite + Chroma), **web** = session
web-search (search inside the Rust host), **this** = fixed or designed here, **apple** = needs
Apple's tools, which may not be redistributed.

2026-11-29: the Docker path left the repository (no `docker-compose.yml`, no Docker toolchain image,
no Docker backup scripts, no SearXNG settings). Rows 1-5, 9, 13 and 14 describe what an install
before 0.3.1 used; today only the one-time upgrade of such an install calls Docker
([../chat.md](../chat.md)).

## Install time (first launch of `mac-setup.sh`)

| # | Resource | Used by | How it arrives today | Make it local | Size | Owner |
|---|---|---|---|---|---|---|
| 1 | Docker Desktop (`desktop.docker.com/mac/main/arm64/Docker.dmg`) | chat stack | downloaded by `install_docker` | gone once Open WebUI, Postgres, Qdrant, SearXNG leave Docker | 2.1 GB installed | owui, web |
| 2 | Image `ghcr.io/open-webui/open-webui:v0.11.4` (digest-pinned) | chat | `docker compose up` pulls it | native Open WebUI with SQLite + Chroma, its wheels in the offline kit | 5.86 GB | owui |
| 3 | Image `postgres:16.15-alpine` | chat history | pulled | SQLite (owui) | 411 MB | owui |
| 4 | Image `qdrant/qdrant:v1.19.1` | chat documents (RAG) | pulled | Chroma in-process (owui) | 300 MB | owui |
| 5 | Image `searxng/searxng:2026.9.21` | web search | pulled | search in the Rust host; stays online by design, with a local cache | 376 MB | web |
| 6 | Ollama (`ollama.com/download/Ollama.dmg`) | every model call | downloaded by `install_ollama` | llama.cpp inside the app | 695 MB installed | engine |
| 7 | Models Light `qwen3.5:9b`, Medium `qwen3.8:27b`, embedding `qwen3-embedding:4b`, vision `qwen3-vl:8b` | chat, jobs, RAG, images | `prepare_models.py` pulls from `registry.ollama.ai` | GGUF files in the offline kit with SHA-256 ([installer.md](installer.md)) | 6.6 + 17.7 + 2.5 + 6.1 GB | engine (format), this (kit) |
| 8 | Model Heavy `qwen3.6:35b-coding` (optional) | jobs, review | pulled on request | same, optional part of the kit | 22.6 GB | engine, this |
| 9 | Image `earendel-toolchain:1` (Debian 13) | Docker backend of jobs, off by default | `scripts/setup-docker-toolchain.sh` builds it, pulling `debian` and apt packages | drop with Docker, or keep as an optional Linux pack | 601 MB | later |

## First launch and every start

| # | Resource | Used by | How | Make it local | Size | Owner |
|---|---|---|---|---|---|---|
| 10 | `prepare_models.py startup` | app start | asks Ollama for missing models and pulls them | the engine loads files already on disk; no pull when the kit installed them | — | engine |
| 11 | Heavy discovery `registry.ollama.ai/v2/library/qwen3.6/manifests/35b-coding` (`host/crates/host/src/heavy_model.rs`) | "Heavy" menu | network request for the size before downloading | read the size from the kit's manifest | — | engine |
| 12 | `/usr/local/bin`, `/opt/homebrew/bin` first on `PATH` (`mac-setup.sh` line 6, `EarendelWindow.swift` backup) | every child process | inherited by `earendel-host` | the host now resolves its build tools from the pack first (below); `PATH` stays for the person's own tools | — | this |
| 13 | `openssl` (`mac-setup.sh` `ensure_searxng_settings`) | SearXNG secret | first on `PATH` is Homebrew's; `/usr/bin/openssl` (LibreSSL) ships with macOS | none needed; disappears with SearXNG in Docker | — | web |
| 14 | Docker CLI (`docker exec earendel-postgres …`, backup/restore) | setup, backup | Docker Desktop | SQLite backup in the app | — | owui |

## Runtime: Arc's chat and the app

| # | Resource | Used by | How | Make it local | Size | Owner |
|---|---|---|---|---|---|---|
| 15 | Python 3.12.14 (python-build-standalone, `bundle-python.sh`, SHA-256 pinned) | host services, Arc's Python programs | **bundled** in the app | done | 77 MB | — |
| 16 | Open WebUI's own first-use downloads (Hugging Face models for local STT/reranking, `tiktoken` encodings) | chat features not used by default | inside the container; `OFFLINE_MODE` / `HF_HUB_OFFLINE` are not set in `docker-compose.yml` | set offline mode in the native Open WebUI and ship what a used feature needs; check its frontend for remote fonts | — | owui |
| 17 | Web search (SearXNG → search engines) | `web_search` tool, chat | online by nature | the founder's exception: stays online, with a local cache | — | web |
| 18 | Update checks and telemetry | — | Earendel has none (no updater, no analytics in `packaging/`, `host/`, `scripts/`); Open WebUI `ENABLE_VERSION_UPDATE_CHECK=false`; **Docker Desktop runs with `--analytics-enabled=true`**; Ollama.app checks for updates | both go away with their components; Earendel's signed updater is M9 | — | owui, engine |
| 19 | REA tools (Node 24.19.0 + npm `rea-agents` 6.5.0) | reverse-engineering jobs | `prepare-rea-tools.py`, explicit, online, never at runtime | the pack's archives can feed it; `rea-agents` tarball into the kit | 27 MB + npm tree | later |

## Runtime: Arc's builds (the sandbox)

The host's search order before this change (`host/crates/sandbox/src/workspace.rs` `tool`):
`PATH` (which starts with `/usr/local/bin:/opt/homebrew/bin`), then `~/.cargo/bin` for Rust, then
`/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin`, `/bin`. On this Mac that gives:

| # | Tool | Resolved on this Mac | Used by | Make it local | Size | Owner |
|---|---|---|---|---|---|---|
| 20 | `node` | Homebrew `node/26.13.0` | `node_check`, `node_test`, `run_command`, `run_shell` | **pack: Node 24.19.0 official, SHA-256 pinned** | 27 MB download, ~190 MB installed (estimate) | this |
| 21 | `rustc`, `cargo` | rustup proxies → `~/.rustup/toolchains/stable` (1.97.1) | `rust_build`, `rust_test`, `run_command` | **pack: Rust 1.97.1 standalone, only rustc + cargo + rust-std** | 205 MB download, ~0.6 GB installed (estimate; rustup's full stable here is 2.0 GB) | this |
| 22 | `ffmpeg`, `ffprobe` | Homebrew `ffmpeg/9.0.2_1` (19 Homebrew dylibs) | `run_command`, `run_shell`, media tasks | **pack: ffmpeg 9.0.2 static arm64 (martin-riedl.de, linked from ffmpeg.org), GPL-3.0** | 2 × 28 MB download, ~150 MB installed (estimate) | this |
| 23 | `clang`, `ld`, macOS SDK (`xcrun --find clang`, `--show-sdk-path`) | Xcode.app (also Command Line Tools 27.0) | linking every Rust program, C | **cannot be bundled** (Apple's licence). Kit: the founder's own CLT `.pkg`; the app's readiness check says when it is missing | CLT 1.6 GB | apple |
| 24 | `swiftc` | Xcode / CLT | screen-pattern fixture for GUI checks (`observe.rs`), REA helper | same as 23 | — | apple |
| 25 | `codesign`, `ditto`, `unzip`, `sandbox-exec`, `sqlite3`, `/bin` and `/usr/bin` shell tools | macOS | packaging, sandbox, shell | ship with macOS | — | — |
| 26 | Crates, Python wheels, npm packages | Arc's projects | **none**: `cargo_build`/`cargo_test` are closed (`cargo_disabled_untrusted_build_scripts`), Python runs `-E -s -S`, `install_package` answers `package_mirror_unavailable` | local mirrors, design below (M2 task 1) | curated set ~1–3 GB | this (design), M2 |
| 27 | Documentation for `search_docs` | Arc | none yet | M2 task 3 | — | M2 |

Tests and the bench (`tests/`, `bench/`) also look for `/opt/homebrew/bin/python3`; that is
development tooling, not something a person's Mac needs.

## What changed in this session

- `host/crates/sandbox/src/toolchains.rs`: the host reads
  `~/Library/Application Support/Earendel/toolchains/manifest.json` (or `$EARENDEL_TOOLCHAINS`)
  and takes `rustc`, `cargo`, `node`, `ffmpeg`, `ffprobe` from there before `PATH`. A listed tool
  counts only if its path is relative, stays inside the pack after resolving links, is executable
  and has the recorded size; otherwise the old search applies. `sandbox-exec`, `clang`, the SDK and
  Python never come from the pack.
- `host/crates/sandbox/src/policy.rs`: a node/ffmpeg/ffprobe inside the pack makes only its own
  pack folder readable in the sandbox (`<pack>/node`, `<pack>/ffmpeg`; rustc/cargo already were). A
  tool found on `PATH` widens nothing, and without a pack the policy text is unchanged, so the
  Python goldens still match.
- `scripts/prepare_toolchains.py`: builds the pack from pinned archives, online into
  `~/Library/Caches/Earendel/toolchains` or `--offline` from a kit folder; checks every SHA-256
  before extracting, never runs downloaded code (Rust components are copied by their
  `manifest.in`), builds beside the output and renames into place, never overwrites a pack.

Not yet done, in order of value:

1. **Run the pack on this Mac and build with it.** Preparing downloads ~260 MB and the first
   Rust/Node/ffmpeg runs from the pack must be checked in the real sandbox (an Arc job with
   `rust_test`, `node_test`, an ffmpeg command). Not run in this session: running downloaded
   binaries needs the founder's approval in this environment.
2. **Readiness check in the app** (M2 task 2): show which build tools come from the pack, from the
   system, or are missing (CLT included), from `Workspace::prerequisites`.
3. **Done 2026-11-25 as data, see [packages.md](packages.md)** (the sandbox side is still open). **Crate mirror** (M2 task 1): a `directory` source made with `cargo vendor` from a curated
   `Cargo.toml` (serde, serde_json, rand, regex, clap, anyhow, thiserror, chrono, image, …), stored
   in the pack as `crates/` with its `Cargo.lock` and checksums; the sandbox gives cargo a private
   `CARGO_HOME/config.toml` with `[source.crates-io] replace-with = "earendel"`, `--offline --locked`,
   no network, writes only `build/`. This needs `cargo_build`/`cargo_test` reopened: build scripts
   and proc macros run inside the existing sandbox with `children` and the sweep (which M1.4 added
   after the profiles were closed), and only crates from the mirror. That is a security change and
   gets its own review.
4. **Python wheelhouse** (`pip install --no-index --find-links <pack>/wheels` into the project's
   `build/venv`), then lift `-E -s -S` for projects that declare dependencies.
5. **npm cache** (`npm ci --offline --cache <pack>/npm`), Verdaccio only if a cache is not enough.
