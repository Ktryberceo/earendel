# Earendel

Earendel is a workshop for your Mac. Its assistant, **Arc**, runs open-weight models on the Mac
itself: it answers in the chat, reads your documents and builds or changes programs in your
projects. When Arc delivers, it shows what it ran and what came out, and you decide whether it is
right and tell it what to change. Cloud models are there when you want them, off until you turn
them on, under a daily budget.

Once its models are downloaded, Earendel keeps working without a network.

**Status: alpha.** It works and it is rough. What was tried by hand, what failed and why is written
down in [ROADMAP.md](ROADMAP.md) (section Now) and [docs/LEARNINGS.md](docs/LEARNINGS.md).

## Quick start

You need a Mac with Apple Silicon and macOS 14 or later. The download is about 860 MB; with every
model downloaded Earendel takes about 85 GB of disk. With 64 GB of memory Arc works on its Medium
level (Gemma 4 26B-A4B, Q8); the Heavy level (Qwen3.6 35B-A3B, Q8) is for Macs with more memory.

1. Download `Earendel-<version>.zip`, a signed and notarized build, and check its SHA-256.
2. Open the zip and start `Earendel.app`.
3. The first start downloads what Arc needs, in the background and in this order: the Light model
   (the chat is ready in two or three minutes), the Python, Node and Rust libraries projects can
   use offline, the voice, then Medium and Heavy. The bar at the bottom shows the progress.
4. Write to Arc. Attach a file with + or by dragging it on the chat. Ask for a program, a page or
   an analysis and Arc makes a project for it.

Nothing else to install for the chat, Python projects and web pages: the model engine (llama.cpp),
a Python and web search are inside the app. Projects in Node, Rust or a compiled language need the
tools of that language on the Mac (Apple's Command Line Tools; Node; Rust).

Arc's terminal is closed towards the outside by default: inside a project it works like any
terminal, and it reaches neither the network nor the rest of the Mac. You can open it, at your own
risk, in Settings › Security.

- **User guide:** [English](docs/guide/en.md) · [Italiano](docs/guide/it.md)
- **What changed:** [0.3.1 release notes](docs/releases/0.3.1.md), [CHANGELOG.md](CHANGELOG.md)

## Developing Earendel

- Humans and AIs start with [AGENTS.md](AGENTS.md), then [ROADMAP.md](ROADMAP.md). Any AI session
  can begin with [docs/prompts/continue.md](docs/prompts/continue.md).
- How it works: [docs/architecture.md](docs/architecture.md). How progress is measured:
  [bench/](bench/) (Arc Bench).
- Build: `bash scripts/build-mac-app.sh`, then `bash scripts/notarize-mac-app.sh <dist-dir>`.
  Checks: `scripts/check.sh` (needs Rust, Python 3.11 or later and Node 22 or later).
- Development machine: MacBook Pro M2 Max, 64 GB. The source version is in `VERSION`.

## License

Earendel is free software under the [GNU Affero General Public License, version 3](LICENSE).
Third-party components keep their own licenses: the app carries them in its `licenses` folder, and
[docs/third-party/](docs/third-party/) lists the Rust crates added for documents and tables. The
models Arc downloads are open-weight models under their authors' licenses.

To report a security problem, see [SECURITY.md](SECURITY.md). To contribute, see
[CONTRIBUTING.md](CONTRIBUTING.md).
