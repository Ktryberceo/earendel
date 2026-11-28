<p align="center">
  <img src="assets/readme/hero.svg" alt="Earendel. A workshop for your Mac. The models run here." width="100%">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/guide/en.md">User guide</a> ·
  <a href="docs/guide/it.md">Guida in italiano</a> ·
  <a href="ROADMAP.md">Roadmap</a> ·
  <a href="docs/LEARNINGS.md">What we learned</a>
</p>

Earendel is a workshop for your Mac. Its assistant, **Arc**, runs open-weight models on the Mac
itself: it answers in the chat, reads your documents, and builds or changes programs in your
projects. Once the models are downloaded, it keeps working without a network.

The name is the one given to the most distant single star ever seen. A small light, a long way
from the data centres.

```text
                  .                                  *
        *                    .           your Mac
             ┌────────────────────────────────────────────────────┐
   .         │  Earendel.app                                      │        .
             │                                                    │
             │   you ── chat ──▶ Arc ──▶ a model, on this Mac     │
             │                    │       Light · Medium · Heavy  │    *
     *       │                    ▼                               │
             │              your project folder                   │
             │       write · build · test · run · deliver         │
             │                                                    │
             └───────────────┬────────────────────────────────────┘
        .                    │  off until you turn it on            .
                             ▼
                  cloud models, under a daily budget
```

## Status: alpha

It works and it is rough. We write down what was tried by hand, what failed and why:
[ROADMAP.md](ROADMAP.md) (section Now) holds the open defects, and
[docs/LEARNINGS.md](docs/LEARNINGS.md) holds every cause we paid to find. Nothing here was
tidied up for the occasion.

## How a job goes

<p align="center">
  <img src="assets/readme/job.svg" alt="A person asks Arc for a small tool. Arc plans, writes, runs the tests and the tool, and delivers what ran and what came out. The person asks for a change and Arc makes it." width="100%">
</p>

You ask in plain words. Arc makes a project, writes the files, builds and runs them, and delivers
with the facts: which commands ran and what came out of them. Arc does not grade its own work.
You look at the result, and if something is off you say so in the same chat and Arc changes it.

<!-- screenshot: added with the alpha build -->

## What is inside

| | |
|---|---|
| **Arc, three sizes** | Light for quick answers, Medium for everyday work, Heavy for larger Macs. Open-weight models at full Q8 quality, run by llama.cpp inside the app. You choose the size; the name of the model is always shown. |
| **Projects** | A folder per job, with its files, a real terminal, and a journal of every step Arc took. |
| **Documents** | Drop a PDF, a spreadsheet or a Word file on the chat and ask about it. |
| **Voice** | Dictation, reading aloud and a spoken conversation, all on the Mac. |
| **Web search** | Built in, for when the answer is out there. Building and running never need it. |
| **Offline libraries** | Python, Node and Rust packages that projects use most, mirrored on the Mac at first start. |
| **A closed terminal by default** | Inside a project Arc's terminal works like any terminal. It reaches neither the network nor the rest of the Mac, unless you open it in Settings › Security. |
| **Cloud models, if you want them** | Off until you turn them on, with a daily budget, and a per-project consent before anything leaves the Mac. |

## Quick start

You need a Mac with Apple Silicon and macOS 14 or later.

1. Download `Earendel-<version>.zip` from the [releases](../../releases), a signed and notarized
   build, and check its SHA-256.
2. Open the zip and start `Earendel.app`.
3. The first start downloads what Arc needs, in the background: the Light model first (the chat is
   ready in two or three minutes), then the libraries projects use offline, the voice, and the
   larger models. The bar at the bottom shows the progress.
4. Write to Arc. Attach a file with + or by dragging it on the chat. Ask for a program, a page or
   an analysis, and Arc makes a project for it.

```text
   memory        works on         model
  ─────────────────────────────────────────────────────────
   any           Light            Qwen3.5 4B         Q8
   64 GB         Medium           Gemma 4 26B-A4B    Q8
   more          Heavy            Qwen3.6 35B-A3B    Q8
```

Nothing else to install for the chat, Python projects and web pages: the model engine, a Python
and web search are inside the app. Projects in Node, Rust or a compiled language need that
language's tools on the Mac (Apple's Command Line Tools; Node; Rust).

## Developing Earendel

```text
   packaging/   the macOS app (Swift) and the chat page
   host/        the Rust workspace: earendel-host, earendel-engine, earendel-setup
   bench/       Arc Bench: tasks with hidden verifiers, and their results
   docs/        architecture, the guide, release notes, what we learned
   scripts/     build, notarize, check
```

- People and AI sessions start with [AGENTS.md](AGENTS.md), the operating manual, then
  [ROADMAP.md](ROADMAP.md). An AI session can begin from
  [docs/prompts/continue.md](docs/prompts/continue.md).
- How it works: [docs/architecture.md](docs/architecture.md). How progress is measured:
  [bench/](bench/).
- Build: `bash scripts/build-mac-app.sh`, then `bash scripts/notarize-mac-app.sh <dist-dir>`.
  Checks: `scripts/check.sh` (Rust, Python 3.11 or later, Node 22 or later).
- Most of this code was written by AI sessions under one person's direction. The manual, the
  prompts and the session log are in the repository because that is how the work is done.

To contribute, see [CONTRIBUTING.md](CONTRIBUTING.md). To report a security problem, see
[SECURITY.md](SECURITY.md).

## License

Earendel is free software under the [GNU Affero General Public License, version 3](LICENSE).
Third-party components keep their own licenses: the app carries them in its `licenses` folder and
next to each bundled component, and [docs/third-party/](docs/third-party/) lists the Rust crates
added for documents and tables. The chat inside the app is
[Open WebUI](https://github.com/open-webui/open-webui), under the Open WebUI License. The models
Arc downloads are open-weight models under their authors' licenses.

<p align="center">
  <sub>Made by <a href="https://formray.io">Formray</a>. Technology, thoughtfully.</sub>
</p>
