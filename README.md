# Earendel

Earendel is a workshop for your Mac. Its assistant, **Arc**, runs open-weight models on the Mac
itself: it answers in the chat, reads your documents and builds or changes programs in your
projects. Before it calls a project done, an independent checker runs the program the way you
would. Cloud models are there when you want them, off until you turn them on, under a daily budget.

Once its models are downloaded, Earendel keeps working without a network.

## Quick start

You need a Mac with Apple Silicon, macOS 14 or later and about 70 GB of free disk. 64 GB of memory
keeps Arc Light and Arc Heavy loaded together; with 32 GB, Arc Light answers for Heavy.

1. Download `Earendel-<version>.zip`, a signed and notarized build, and check its SHA-256.
2. Drag `Earendel.app` to Applications and open it.
3. The first start downloads the models (about 56 GB in all). The window opens as soon as Arc Light
   is ready; the rest continues in the background.
4. Write to Arc. Attach a file with + or by dragging it on the chat. Ask for a program and Arc makes
   a project for it.

Nothing else to install: the chat, the model engine (llama.cpp) and web search are inside the app.
Projects need the tools of their language on the Mac (Apple's Command Line Tools; Rust or Node for
those projects).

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

No LICENSE file yet; the Formray default is AGPL-3.0. Third-party components keep their own licenses.
