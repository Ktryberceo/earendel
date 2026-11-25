description: Libraries available offline (Rust crates, Python wheels, npm packages) and the exact Cargo.toml, requirements.txt and package.json lines that build without internet.

# Offline libraries

There is no internet. A local mirror holds a fixed set of libraries; nothing else can be installed.
The full list, with versions and licences, is in `MANIFEST.md` of the offline packages folder
(its path is in the environment variable `EARENDEL_OFFLINE_PACKAGES`). A name not listed fails to install:
write the code with the standard library instead, or with a library from this list.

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

## Python: requirements.txt

One name per line, no versions: `numpy`, `pandas`, `matplotlib`, `pillow`, `flask`, `requests`,
`pytest`, `pygame` (on Python 3.15 write `pygame-ce`; the import is still `import pygame`).
Install offline into a virtual environment in the build folder (pip already knows where the
wheels are): `python3 -m venv build/venv && build/venv/bin/pip install -r requirements.txt`,
then run the program with `build/venv/bin/python`.
matplotlib in a program without a window: `matplotlib.use("Agg")` before `import matplotlib.pyplot`.

## Node: package.json

`"express": "^5.3.0"` in dependencies; `"vitest": "^5.1.1"` or `"jest": "^30.5.2"` in
devDependencies. Install with `npm install --offline`. Package install scripts do not run.
Only these packages and their dependencies are there: no React, no TypeScript compiler.
