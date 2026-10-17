# Earendel

A local, offline-first workshop for macOS. Its assistant, **Arc**, runs open-weight models on
your Mac through Ollama and turns requests into working, verified results: documents today,
and increasingly software, neural networks, systems code and hardware interfaces.
Principle: *"Domani sparisce internet"* — once prepared, Earendel keeps working without a
network.

- **Using the app:** [docs/user-guide.md](docs/user-guide.md)
- **Developing Earendel (humans and AIs):** start with [AGENTS.md](AGENTS.md), then
  [ROADMAP.md](ROADMAP.md). Any AI session can begin with
  [docs/prompts/continue.md](docs/prompts/continue.md).
- **How it works:** [docs/architecture.md](docs/architecture.md)
- **How progress is measured:** [bench/](bench/) (Arc Bench)
- **What changed:** [CHANGELOG.md](CHANGELOG.md), [docs/releases/](docs/releases/)

## Install and run

Releases are signed, notarized ZIPs (`Earendel-<version>.zip`). Unzip, drag `Earendel.app` to
Applications, open it. The first start installs Ollama models and the Docker services
(Open WebUI, Postgres, Qdrant, SearXNG); it needs internet once. Developer projects also need
Apple's command-line tools, and Rust or Node for those project types.

Development machine: MacBook Pro M2 Max, 64 GB. Versioning is local git (no remote); the
source version is in `VERSION`.

## License

No LICENSE file yet; the Formray default is AGPL-3.0. Third-party components keep their own licenses.
