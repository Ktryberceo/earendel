# Contributing

Earendel is an alpha made by a very small team. Reports of what does not work are the most useful
contribution today.

## Reporting a problem

Open an issue with: what you asked Arc, what you got, what you expected, the Earendel version
(Earendel › About), your Mac (chip and memory) and the level you used (Light, Medium or Heavy).
If a job went wrong, the folder of the project holds its journal in `.earendel/journal/`: attach it
if nothing private is in it.

## Changing the code

- Read [AGENTS.md](AGENTS.md) first: it is the operating manual for people and for AI sessions
  alike (branches, tests first, how results are verified).
- The host is a Rust workspace in `host/`; the app is Swift in `packaging/`; the checks are
  `scripts/check.sh` (Rust, Python 3.11 or later, Node 22 or later).
- A bug fix starts with a test that fails. A change in how jobs behave is tried in the real app,
  with a request that was not used to write the change.
- Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`), small pull
  requests, one subject each.
- By contributing you agree that your contribution is licensed under the
  [AGPL-3.0](LICENSE), like the rest of Earendel.

## What we will not merge

Telemetry, anything that sends data out without the person turning it on, and changes that make
the host judge whether a result is right: Arc shows what ran, the person decides.
