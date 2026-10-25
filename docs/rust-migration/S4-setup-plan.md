# S4 · setup and operations in Rust (`earendel-setup`)

Status 2026-10-25: crate `host/crates/setup` (library + binary `earendel-setup`), every shipped
setup/operations script ported, differentials at 0 differences under CPython 3.12.14 (STATE D6).
`scripts/mac-setup.sh` is unchanged (main owns it); the replacement lines it needs are below.
The Open WebUI plug-ins stay Python (D5, D7): Rust only builds their source text, byte for byte.

## 1. Subcommands (each replaces one script, same arguments, outputs, exit codes)

| Python today | `earendel-setup …` | Module |
|---|---|---|
| `python3 pin-chat-models.py` (env `CHAT_URL`, `OLLAMA_URL`, `EARENDEL_EMAIL`, `EARENDEL_PASSWORD`, `EARENDEL_NUM_CTX`) | `pin-chat-models` (same env; plug-in sources read from `EARENDEL_SCRIPTS_DIR`, else the binary's folder, else `../Resources`) | `pin_chat_models.rs` |
| `pin.budget_source()`, `pin.file_tool_source()`, `pin.model_body()` | `plugin-source budget\|file-tool [--num-ctx N]`, `plugin-source model-body ID ACTIVE FILES` | `pin_chat_models.rs` |
| `python3 -B prepare_models.py startup\|heavy` | `prepare-models startup\|heavy` | `prepare_models.rs` (uses `earendel-host` resident_model/heavy_model) |
| `python3 -I -B setup-runner.py SCRIPT` (Swift: `EarendelWindow.swift:334`, `SetupPreview.swift:33`) | `setup-runner SCRIPT [ARGS]` | `setup_runner.rs`, `setup_diagnostics.rs`, `zipfile.rs`, `spawn.rs` |
| `python3 -B installer_io.py download URL DEST` / `mount DMG` | `installer-io download URL DEST` / `mount DMG` (`mount-point` reads a plist on stdin) | `installer_io.rs`, `plist.rs`, `http.rs` |
| `python3 backup-extract.py check\|extract ARCHIVE [DEST] [--outer]\|self-check` | `backup-extract …` | `backup.rs`, `tar.rs`, `zlib.rs` |
| `python3 backup-state.py --output … --files-root …` | `backup-state …` (argparse texts and exit 2 reproduced) | `backup.rs`, `argparse.rs` |
| `python3 check-backup.py --manifest … --chats … --restored … [--live …]` | `check-backup …` | `backup.rs`, `argparse.rs` |
| — | `redact` (JSON list of lines → redacted list; the runner's redaction, for checks) | `setup_diagnostics.rs` |

Operational overrides added (unset in production): `EARENDEL_HEAVY_MANIFEST_URL` (Heavy's size
manifest, for offline checks), `EARENDEL_DIAGNOSTIC_SERVICES_OFF=1` (the runner's service
snapshot, as the Python tests' `patch(service_snapshot)`), `EARENDEL_SCRIPTS_DIR`.

## 2. The `python3` programs inside `scripts/mac-setup.sh`

| Line | What it is | Logic? | Replacement line |
|---|---|---|---|
| 12-14 | puts the bundled `python/bin` on PATH | no (shell) | keep while Python is the toolchain for Arc's programs (analysis §3.3) |
| 60 | `python3 -B -c 'import asyncio, ssl; …>= (3, 10)'` toolchain probe | no | `"$EARENDEL_SETUP" mac-setup python-ok` (same probe; drop it when the host no longer needs Python) |
| 93-98 | `stack_ready`: status JSON on stdin, `upstream is True` | yes | `printf '%s' "$body" \| "$EARENDEL_SETUP" mac-setup stack-ready \|\| return 1` |
| 112 | `ensure_task_loop` revision: sha256 of 39 files | yes | `expected="$("$EARENDEL_SETUP" mac-setup revision "$script")"` |
| 114-117 | live revision equals expected | yes | `if printf '%s' "$live" \| "$EARENDEL_SETUP" mac-setup revision-matches "$expected"; then` |
| 131-139 PYLAUNCH | start `python3 task_loop.py` detached, `EARENDEL_CHAT_UPSTREAM`, log, pid file | yes | `"$EARENDEL_SETUP" mac-setup launch-task-loop "$script" "$support"` (at S4 end: launch the Rust host instead) |
| 168-173 PYRESIDENT | start `python3 resident_model.py hold` detached | yes | `"$EARENDEL_SETUP" mac-setup spawn-resident "$script" "$log"` |
| 202 | `installer_io.py download` | — | `"$EARENDEL_SETUP" installer-io download "$1" "$2"` |
| 214 | `installer_io.py mount` | — | `"$EARENDEL_SETUP" installer-io mount "$1"` |
| 355-362 PYMONITOR | SIGTERM old Python resident monitors from `ps` | yes | `"$EARENDEL_SETUP" mac-setup retire-monitors` |
| 363 / 619 | `prepare_models.py startup` / `heavy` | — | `"$EARENDEL_SETUP" prepare-models startup` / `heavy` |
| 558 | `pin-chat-models.py` | — | `CHAT_URL="$CHAT_URL" EARENDEL_EMAIL="$email" EARENDEL_PASSWORD="$admin" "$EARENDEL_SETUP" pin-chat-models` |
| 587 | copies `backup-state.py`, `backup-extract.py`, `prepare_models.py`, `pin-chat-models.py` … to Application Support | — | also copy `earendel-setup`; `backup.sh`, `restore.sh`, `check-backup.sh` call `earendel-setup backup-state\|backup-extract\|check-backup` (their own `python3` heredoc at `backup.sh:123` is outside this task) |

with `EARENDEL_SETUP="${SCRIPT_DIR}/earendel-setup"` defined next to `SCRIPT_DIR` (the binary is
signed and placed beside the scripts in `Contents/Resources`). The Swift launch sites
(`EarendelWindow.swift:334`, `SetupPreview.swift:33`) run `earendel-setup setup-runner <script>`
instead of `python3 -I -B setup-runner.py <script>`.

## 3. Decision S4-TLS (HTTPS for setup downloads and the Heavy manifest)

Setup is the one networked step. **rustls 0.23.43 with the ring 0.17.14 provider**, no default
features (no aws-lc-rs, no extra C toolchain), TLS 1.2 and 1.3, hostname verification. Trust
roots: the PEM bundle CPython's `ssl` default context loads in the app's interpreter,
`$SSL_CERT_FILE`, else `/private/etc/ssl/cert.pem` (`ssl.get_default_verify_paths()` of the
bundled 3.12.14: 128 roots), read with `rustls-pki-types` 1.15.1 — so Python and Rust trust the
same certificates. `heavy_model.download_metadata` can use it through
`prepare_models::SetupSystem` (an `earendel_host::resident_model::System` whose `urlopen` is this
client); the host crate's own `native_urlopen` still refuses HTTPS.

| Crate | Version | License |
|---|---|---|
| rustls | 0.23.43 | Apache-2.0 OR ISC OR MIT |
| ring | 0.17.14 | Apache-2.0 AND ISC |
| rustls-webpki | 0.103.15 | ISC |
| rustls-pki-types | 1.15.1 | MIT OR Apache-2.0 |
| untrusted 0.9.0, subtle 2.6.1, zeroize 1.9.1, once_cell 1.21.4, getrandom 0.2.17 | | ISC; BSD-3-Clause; MIT/Apache |

All AGPL-3.0-compatible. Size: a stripped release probe with only rustls+ring is 1.56 MB against
0.34 MB for hello-world (≈ 1.2 MB for TLS). `earendel-setup` release: 5.5 MB, 4.4 MB stripped
(it links earendel-host and its SQLite). Verified offline: a local TLS server with a
self-signed certificate (trusted through `SSL_CERT_FILE` on both sides, refused with another
trust file) downloads identically (`installer_diff.py`, https cases). Not reproduced: urllib's
proxy environment variables (`https_proxy`), `ftp://` and `file://` URLs.

## 4. Proof

Differentials (`tests/rust_port/setup/*_diff.py`, run with
`HOME=<scratch>/home EARENDEL_SETUP=<target>/release/earendel-setup <app python3.12> -B …`;
only loopback fakes, fake `docker`/`sysctl`/`vm_stat`/`ps` executables; never 11434/47322, Docker
or the internet):

| Differential | Cases | Differences |
|---|---:|---:|
| plug-in sources byte for byte (repo + 10 mutated script sets × 2 contexts) | 44 | 0 |
| Open WebUI admin requests vs a fake Open WebUI (42 scenarios: method, path, header lines, body, docker SQL, stderr, exit) | 893 | 0 |
| first-launch pulls vs a fake Ollama (44 scenarios: progress lines, requests, Heavy state, exit) | 438 | 0 |
| installer downloads (ranges, 206/200/416, truncation, chunked, redirects, validators, damaged metadata, HTTPS) | 141 | 0 |
| DMG plists (`mount_point` on 4,805 XML/binary/mutated inputs; 829 expat errors compared by status) | 4,805 | 0 |
| backup-extract check/extract on 129 archives (formats, links, pax, gzip, damage, mutations) | 392 | 0 |
| backup-state with fake docker / check-backup variants and argparse | 21 / 33 | 0 / 0 |
| setup-runner (15 scripts + cancel) / redaction (6,006 strings) | 92 / 6,006 | 0 / 0 |
| mac-setup.sh heredocs (status, revision, launchers, monitors) | 102 | 0 |

Unchanged Python tests through Rust (`tests/rust_port/setup/shim_setup.py`: every executed
`pin-chat-models.py` module gets Rust `budget_source`/`file_tool_source`/`model_body`): 148 tests
of test_first_launch, test_reasoning, test_chat_agent, test_developer_intent,
test_frontend_integration, test_text_export, test_developer_routing pass on 3.15 and on 3.12.14
(budget_source 14 calls, file_tool_source 10, model_body 4).

Python test → Rust test (`cargo test -p earendel-setup`: 46 tests, clippy clean):

| Python test | Rust |
|---|---|
| test_model_preparation: installed_models_not_pulled_again, download_does_not_start_without_disk_space, dual_readiness…, evicted_medium…, failed_medium…, small_memory…, light_evicted…, light_load_error…, missing_light_model…, unreachable_ollama…, heavy_download_never_preloads, stream_failure_then_retry…, mlx_weights…, startup_replaces_installed_mlx_heavy…, failed_heavy_replacement…, gguf_under_pinned_name… | same names in `prepare_models/tests.rs` |
| test_model_preparation: memory_policy ×2, chat_selection…, monitor_never_reloads… | resident_model (host-leaves port, `specs/resident_model.py`) |
| test_heavy_discovery: installed_path_is_offline…, duplicate_and_low_space…, success_event_without_inventory…, process_interruption_releases_lock… (real binaries) | same names in `prepare_models/tests.rs` |
| test_installer_diagnostics: binary_and_xml_plists_from_pipe, mount_parse_failure_detaches_only_owned_mount, download_resumes_partial_file_with_range | same names in `installer_io.rs` |
| test_installer_diagnostics: export_is_local_redacted…, each_retry_has_a_distinct_report | same names in `setup_diagnostics.rs` |
| test_installer_diagnostics: runner_failure_exports_and_streams_heartbeat; test_first_launch: cancel_setup_stops_its_child_processes | `tests/runner.rs` (real binary) |
| test_first_launch: only_installed_chat_models_are_enabled | `pin_chat_models.rs` (fake Open WebUI) |
| test_first_launch: small_context_rejects…, filter_never_prefills…; the pin users above | shim_setup.py (unchanged tests) |
| `backup-extract.py self-check` | `backup.rs::self_check_passes` |

## 5. Findings

- **Python's setup redaction is quadratic on long word runs.** `setup_diagnostics.redact` on
  5,000 `x` takes 13.8 s, 10,000 → 66 s, 20,000 → 140 s (CPython 3.12.14): one long token in
  setup output stalls `setup-runner.py`. pycompat's fancy-regex instead panics at its backtrack
  limit (`pycompat/re.rs:739`), which would kill the runner. `earendel-setup` implements the two
  keyed-value substitutions as an exact linear scan (same leftmost-first result, verified on 6,006
  strings); 200,000 characters take milliseconds. `pycompat::re` panicking on
  `BacktrackLimitExceeded` is worth a shared fix (owner: pycompat).
- **http.client sends `Content-Length: 0`** on a body-less POST (pin-chat-models' toggles); the
  host crate's `native_urlopen` does not (harmless for Ollama, a request difference for a strict
  server).
- `backup-state.py` joins `files_root / path[len(prefix):]`; a database path
  `/app/backend/data//etc/x` makes pathlib replace the root, so the helper hashes `/etc/x`. Kept
  for parity (it only hashes); worth fixing on main.
- The host crate's JSON errors carry no position (`io::loads_*` say "Expecting value"); the setup
  crate has its own exact `pyjson` (messages with line/column, recursion messages).

## 6. Known differences (outside what the scripts do in Earendel)

bzip2/xz tar archives (CPython reads them; backups are plain tar) are refused; where a corrupted
gzip stream fails is reproduced at the decompressed offset, not CPython's buffer position; expat's
error wording is not reproduced (status and stdout are); the diagnostics summary's `python` field
names `earendel-setup`; `json.loads` of strings with lone surrogates fails (STATE D4).

## 7. Shared changes needed (lead)

- Bridge: optional `earendel_setup::…` dispatch if the setup functions should run through
  `shim.py` too (today `shim_setup.py` calls the binary directly).
- `scripts/check.sh`: `cargo test -p earendel-setup` and the six differentials.
- Swift launch sites and `mac-setup.sh` lines as in §2, on the S4 switch.
