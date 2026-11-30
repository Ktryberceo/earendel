description: Libraries available offline in a job: Rust crates, Python wheels and npm packages from a local mirror, with the exact lines and commands that work without internet.

# Offline libraries

Where the instructions say the job's terminal reaches the official registries, pip, npm and cargo
download any published package from them, and this mirror is used beside them. Otherwise (no
network) a local mirror holds a fixed set of Rust crates, Python wheels and npm packages; nothing else can be installed.
The full list, with versions and licences, is `manifest.json` in the offline packages folder
(its path is in the environment variable `EARENDEL_OFFLINE_PACKAGES`): keys `npm` and `crates` are lists of
`{name, version, license}`, `python` holds one such list per Python (`cp312`). The job's opening already
names the packages of the request that are there. A crate not listed fails with
«no matching package», a wheel or npm package not listed fails to install: use a listed one or the standard library.
`install_package` (name, ecosystem pip, npm or cargo) installs a listed package and names the close ones when it is not there.

## Rust: Cargo.toml lines that build with `cargo build --offline`

Copy the line as it is. Each one was built and run on this Mac without network.

```toml
anyhow = "1.0.105"
bevy = { version = "0.20.1", default-features = false, features = ["2d"] }
chrono = { version = "0.4.45", features = ["serde"] }
clap = { version = "4.6.10", features = ["derive"] }
csv = "1.4.0"
eframe = "0.37.0"
egui = "0.37.0"
image = "0.25.10"
macroquad = "0.4.16"
minifb = "0.29.0"
pixels = "0.17.2"
pollster = "0.4"
rand = "0.8"            # or "0.10.4"; see the API note below
rayon = "1.12.0"
regex = "1.13.2"
reqwest = { version = "0.13.5", features = ["json", "blocking"] }
serde = { version = "1.0.229", features = ["derive"] }
serde_json = "1.0.154"
tokio = { version = "1.54.1", features = ["full"] }
winit = "0.30"
```

Choosing:
- A 2D game or animation in a window: `macroquad` (stable API: `#[macroquad::main("Title")]`,
  `clear_background`, `draw_rectangle`, `draw_circle`, `draw_text`, `is_key_down`, `next_frame().await`).
  It builds in about ten seconds. `minifb` is a plain pixel buffer in a window, the smallest option.
- `bevy` 0.20 is a full engine. With the `2d` line above the first build takes about two minutes
  and 5 GB (`bevy = "0.20.1"` with all features: six minutes); a rebuild after an edit takes seconds.
  Its API is newer than most tutorials: events are messages
  (`MessageWriter<AppExit>`, `exit.write(AppExit::Success)`), sprites are `Sprite::from_color(color, size)`,
  the camera is `commands.spawn(Camera2d)`.
- A window with buttons and text fields: `eframe` 0.37. Implement `fn ui(&mut self, ui: &mut egui::Ui,
  frame: &mut eframe::Frame)`; older versions used `update(&Context, ..)`, which no longer exists.
- rand 0.8: `use rand::Rng; rand::thread_rng().gen_range(0..10)`. rand 0.10: `use rand::RngExt;
  rand::rng().random_range(0..10)`.
- `reqwest` and `tokio` networking work only with servers on 127.0.0.1.
- To look up an API, read the crate's own source:
  `$EARENDEL_OFFLINE_PACKAGES/cargo/vendor/<name>-<version>/` (src/, README.md).

## Python: pip from the local wheelhouse, into build/venv

Libraries (with their dependencies): numpy, pandas, matplotlib, pillow, requests, httpx, flask, fastapi,
uvicorn, pydantic, pytest, rich, click, beautifulsoup4, pyyaml, pygame (on Python 3.15: pygame-ce, same
`import pygame`).

```sh
python3 -m venv build/venv && pip install pandas matplotlib   # or install_package
python3 main.py            # build/venv/bin is first on the PATH once it exists
```

The project's Python environment is build/venv. Write the names in
requirements.txt (one per line, no versions). run_check python_test uses build/venv. uvicorn and flask
serve only on 127.0.0.1 and the ports in $EARENDEL_TEST_PORTS. For matplotlib in a test, `matplotlib.use("Agg")`.

## Node: npm install, into the project's node_modules

Packages: express, ws, commander, chalk, yargs, lodash, dayjs, csv-parse, typescript (tsc), jest, vitest.

```sh
npm install express ws      # node_modules/ and package.json at the project root, as usual (or install_package)
npm install --save-dev jest # then run_check node_test runs jest; `npx jest` runs it by hand
node server.js
```

Where the terminal has no network, add `--offline`: the mirror's cache answers. node, jest and vitest find
`node_modules/` from the project root. A package installed with `--prefix build` (build/node_modules) is
found by `require` and by node_test too, but ES `import` does not look there. For SQLite use the built-in
`node:sqlite`.
