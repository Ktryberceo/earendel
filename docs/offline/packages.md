# Offline packages for jobs (2026-11-25)

«Domani sparisce internet»: after installation, a developer job must still build software that
uses the libraries a person expects. This folder of pinned libraries is what makes that possible.
The model learns what is there from the skill `offline-packages`
([scripts/developer-skills/offline-packages.md](../../scripts/developer-skills/offline-packages.md)).

## Layout

`<support>/offline-packages/` (support = `~/Library/Application Support/Earendel`, or
`EARENDEL_SUPPORT_DIR`; the whole folder can live elsewhere with `EARENDEL_OFFLINE_PACKAGES_DIR`):

| Path | What | Pinned by |
|---|---|---|
| `cargo/vendor/` | 828 crates as a cargo `directory` source (1.1 GB), licence files inside each crate | `scripts/offline-packages/cargo/Cargo.lock` (checksums; cargo checks each file against `.cargo-checksum.json`) |
| `cargo/home/config.toml` | source replacement `crates-io -> earendel-offline` and `net.offline = true` | written by the script |
| `python/cp312/` | 29 wheels for the app's bundled Python 3.12 (macOS arm64) | `scripts/offline-packages/python/wheels-cp312.txt` (sha256, `--require-hashes`) |
| `python/cp315/` | 29 wheels for Homebrew's Python 3.15 | `wheels-cp315.txt` |
| `npm/cache/` | npm cacache with every tarball and the registry metadata of the set (231 MB) | `scripts/offline-packages/npm/package-lock.json` (integrity); re-resolved at fetch, a difference is reported |
| `MANIFEST.md` | short list for the model: exact lines to write | generated |
| `manifest.json` | every package, version, licence, policy result | generated |

Fill or refresh: `bash scripts/offline-packages.sh` (subcommands `cargo`, `python`, `npm`,
`manifest`). Sources: crates.io, PyPI, registry.npmjs.org only. The script refuses to run when the
disk would drop under 60 GB free. Then you can set `EARENDEL_OFFLINE_PACKAGES_DIR` to the SSD.

## The curated set

- Rust: bevy 0.20.1 (default features), macroquad 0.4.16, minifb 0.29.0, pixels 0.17.2 + winit
  0.30.13, egui/eframe 0.37.0, rand 0.8.8 and 0.10.4, serde 1.0.229 (derive), serde_json, clap 4.6
  (derive), anyhow, regex, chrono (serde), tokio (full), reqwest 0.13.5 (json, blocking; works
  only against localhost offline), rayon, image 0.25.10 (default formats), csv, pollster.
- Python (49 wheels per interpreter, `python/top-level.txt`, re-pinned by `python/pin.py`): numpy 2.5.5,
  pandas 3.1.1, matplotlib 3.11.2, pillow 13.0.0, requests 2.34.2, httpx 0.28.1, flask 3.1.3, fastapi
  0.165.0, uvicorn 0.54.0, pydantic 2.14.4, pytest 9.2.0, rich 15.0.0, click 8.5.1, beautifulsoup4 4.15.0,
  PyYAML 6.0.4; pygame 2.6.1 on 3.12, pygame-ce 2.5.8 on 3.15 (pygame has no 3.15 wheel; both `import pygame`).
- Node (431 packages installed on arm64 macOS): express 5.3.0, ws 8.23.0, commander 15.1.0, chalk 6.0.1,
  yargs 18.2.0, lodash 4.18.1, dayjs 1.11.23, csv-parse 7.0.3, typescript 7.0.2 (its darwin-arm64 binary
  package), jest 30.5.2, vitest 5.1.1. better-sqlite3 is left out: its binary comes from GitHub through an
  install script, which neither the sources rule nor `--offline` allows; Node 24 has `node:sqlite`.

To add a library, add it to a smoke project (Rust) or the pin file, then refresh and verify.
Optional dependencies are vendored only if a smoke project enables them. A feature that no smoke
project turns on can therefore fail offline.

## Licences

Policy (`manifest.py`): permissive and AGPL-3.0 compatible. Allowed: MIT, Apache-2.0, BSD, Zlib,
ISC, Unicode-3.0, BSL-1.0, CC0, Unlicense, MIT-0, 0BSD, NCSA, CDLA-Permissive-2.0, OFL/Ubuntu font,
MIT-CMU, PSF. Reviewed exceptions: pygame and pygame-ce (LGPL-2.1, used unmodified as a dynamic
library); certifi and lightningcss (MPL-2.0, file-level, unmodified); caniuse-lite (CC-BY-4.0,
data). A new package outside the policy makes `manifest` exit 1.

## Verification (2026-11-25, MacBook Pro M2 Max, nice 10)

`scripts/offline-packages/verify-cargo.sh <work>` copies each smoke project into a fresh folder
with no Cargo.lock. It builds with `CARGO_HOME=<support>/offline-packages/cargo/home
cargo build --offline` under `sandbox-exec`, with outbound network denied except localhost. Then
it runs the program. For a window program it checks with CGWindowList that a window of that pid
is on screen.

| Project | Cold debug build | Result |
|---|---|---|
| bevy (default features) | 348 s, target 7.4 GB | window 1280x720 on screen, 159 frames in 8 s |
| bevy, `default-features = false, features = ["2d"]` | 72–135 s (two runs), target 5.0 GB; 3 s after editing main.rs | window 1280x720 on screen, 449 frames in 8 s |
| bevy, same deps, target cloned from a built one (`cp -cR`, 2 s) | 10 s | builds |
| bevy, shared `CARGO_TARGET_DIR` | 19 s | builds |
| eframe 0.37 | 103 s, 1.3 GB | window on screen |
| pixels + winit | 32 s | window on screen |
| macroquad | 7 s | window on screen |
| minifb | 4 s | window on screen |
| tokio + reqwest | 39 s | JSON read from a localhost server |
| image | 22 s | PNG written and read back |
| clap, serde, serde_json, regex, chrono, rand 0.10, csv, rayon, anyhow | 9 s | ok |
| rand 0.8 | 3 s | ok |

Python: `verify-python.sh` makes a venv, installs the whole wheelhouse with `--no-index` while
network is denied, and uses every package. The install takes about 60 s. The pygame window was
on screen with both 3.12 (bundled) and 3.15 (Homebrew).
npm: `npm install --offline` of express, jest and vitest in a fresh project takes 7 s with the
network denied. vitest served express on localhost, and jest ran. A read-only cache fails with
ENOTCACHED; an APFS clone of the cache (`cp -cR`, 2.4 s, no extra disk) works.

## Registries first, the mirror without network (2026-11-29)

Founder, 2026-11-29: the model runs offline; tools may download what they need from official sources.
In a job's protected terminal pip, npm and cargo reach pypi.org, files.pythonhosted.org,
registry.npmjs.org, crates.io (index and static) and nodejs.org through the host's allow-listing HTTPS
proxy on loopback (`host/crates/sandbox/src/registry_proxy.rs`): the sandbox allows that one port, the
proxy relays only `CONNECT` to those hosts on 443, and a program's own socket to the internet is still
refused. A 3 s connect probe (kept 30 s) decides per command: online, the environment names the
registries and the proxy, with the wheelhouse still in `PIP_FIND_LINKS` and npm preferring the cache
clone; offline, everything below applies unchanged. The strict sandbox (chat, bench) never gets the
proxy. Tests: `host/crates/sandbox/tests/registry_access.rs`.

## How jobs use it (2026-11-25, branch claude/librerie-offline)

All of it runs in the job's sandbox (`Workspace::run_shell`): no network, the project read-only,
writes only in `build/`.

- ensurepip used to fail: pip runs `mimetypes.init()`, which sees `/etc/apache2/mime.types`
  (metadata is readable) and then may not read it; the `OSError` aborted every install, ensurepip
  included. That one file is now readable (`policy::read_additions`).
- Python: `PIP_NO_INDEX=1`, `PIP_ONLY_BINARY=:all:`, `PIP_FIND_LINKS=file:///...%20Support/.../python/cpXY`
  (tag from the resolved interpreter), `PIP_NO_CACHE_DIR`, `PIP_DISABLE_PIP_VERSION_CHECK`.
  `python3 -m venv build/venv && pip install pandas` works; `build/venv/bin` is first on the PATH.
  With a non-framework Python (the app's bundled 3.12) the venv records the run's private PATH
  folder as its home, which is removed after the run: the host repoints such venvs (one level under
  `build/`) at the real interpreter after each shell run. run_command and python_test use
  `build/venv` when it is a venv of the host's Python.
- Node: `npm` and `npx` (npm's own `npm-cli.js`/`npx-cli.js` beside node) are shell programs when
  the cache exists; the sandbox reads only npm's package folder. The cache is cloned into
  `build/.npm-cache` before a shell line that names npm (`cp -c`, plain copy across volumes).
  `npm install --prefix build express` puts packages in `build/node_modules`; `NODE_PATH` lets
  `require` find them from the project root. ES `import` does not use `NODE_PATH`: not solved.
- `install_package(name, ecosystem)`: a listed wheel into `build/venv` (made first), a listed npm
  package into `build/node_modules`, a crate answers its Cargo.toml line. A name not in
  `manifest.json` is `not_available_offline` with up to five close names (`pygame` on 3.15 lists
  `pygame-ce`).
- run_shell's zsh starts with `+o hashcmds`: without it `python3 -m venv build/venv && pip install x &&
  python3 main.py` ran the base python3 the second time (zsh cached the first lookup).
- Tests (real sandbox): `a_venv_with_pip_can_be_made_in_run_shell`,
  `pandas_installs_offline_into_a_venv_and_imports` (Homebrew 3.15 and the bundled 3.12),
  `express_installs_offline_and_requires` in `host/crates/sandbox/src/workspace_tests.rs`;
  `install_package_through_the_job_workspace_uses_the_offline_mirror` in `host/crates/job/src/job_runner.rs`
  (the runner's workspace a job in the app uses). `every_listed_library_works_offline` (ignored, about
  40 s; run with `--ignored` when the mirror changes) installs all 16 Python libraries on both
  interpreters and uses them (fastapi TestClient, bs4, yaml, a matplotlib chart, pytest, python_test, the
  venv kept by remove_stray_outputs), requires every npm package, compiles with tsc, runs a jest test
  (needs a package.json in the project) and a vitest test placed under build/ (`vitest run --root build`).

## Where the folder comes from

Since 2026-11-26 the app carries it: `bash scripts/offline-packages-bundle.sh <app>/Contents/Resources/offline-packages`
verifies every wheel (sha256 of `python/wheels-cp312.txt`), every crate (Cargo.lock checksum and each file of its
`.cargo-checksum.json`) and the npm cache (each file against its sha512 path, every integrity of
`npm/package-lock.json` except optional packages for other platforms) and copies them; anything missing or
different fails the build. 1.4 GB in the app (crates 1.1 GB, npm 239 MB, cp312 wheels 52 MB; cp315 is not
shipped). The host uses that copy when the support folder has none (`toolchains::bundled_offline_packages`).

The developer's folder is filled by `bash scripts/offline-packages.sh`
into the support folder; the full current set was fetched to
`/Volumes/M2 990 PRO/Earendel-offline-packages-2026-11-25/offline-packages` and the tests ran with
`EARENDEL_OFFLINE_PACKAGES` pointing there. The support folder still holds the earlier, smaller set until
the script is run again for it (`python npm manifest`).

## What the job sandbox had to do (the plan of the first session, kept as history)


1. Cargo: private CARGO_HOME as now, plus `--config source.crates-io.replace-with="earendel-offline"`
   and `--config source.earendel-offline.directory="<op>/cargo/vendor"`, `--offline`. The sandbox
   may read `<op>` and must not write to it.
2. Dependencies only as registry version requirements. No path, git or registry keys, no
   `[patch]`/`[replace]`/`[build-dependencies]`, and no build.rs or proc-macro in the project.
   Build scripts and proc macros then run only for vendored crates, which are checksummed against
   the pinned lock.
3. Build time limits must allow a cold bevy build (about 6 min). The best speed-up is a prebuilt
   target per heavy crate, cloned into the run's target dir: 348 s becomes 10 s. It only helps if
   the prebuilt target was compiled with the same rustc, profile and `--config` flags the job uses.
4. Python: `PIP_NO_INDEX=1`, `PIP_ONLY_BINARY=:all:`, `PIP_FIND_LINKS=file:///.../Application%20Support/.../python/cp312|cp315`
   by interpreter, a venv in `build/`. Use a percent-encoded file URL here: pip splits PIP_FIND_LINKS on whitespace, so a
   plain path with «Application Support» is read as two missing locations (tested). A project with requirements.txt cannot run under `-S`.
5. npm: clone `<op>/npm/cache` into the run's npm cache before the step; `npm_config_offline=true`.
6. Set `EARENDEL_OFFLINE_PACKAGES=<op>` in the job's environment: the skill refers to it, because
   the job's HOME is private and `~` does not point at the real folder.
7. `install_package` (stub `package_mirror_unavailable`) can now install from these folders.

State in build 23 (2026-11-25, reported by `ai/lavori-veloci`): point 1, 2 and 6 are in (Rust crates work in
jobs). Python is not: in the job sandbox (`Workspace::run_shell`) `python3 -m venv build/venv` fails at
`ensurepip`, even without the PIP_* variables, so the wheelhouse cannot be installed there yet. npm is not
wired either. Until both are, the skill tells the model Python and Node have the standard library only.
