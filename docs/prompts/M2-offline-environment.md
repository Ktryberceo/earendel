# M2 — Offline environment

Use with [continue.md](continue.md). Target 2027-01-31. Refine this prompt into numbered
tasks in ROADMAP when the milestone becomes active.

<context>
Generated programs are restricted to standard libraries because there is no way to install
dependencies offline. Real software, ML and hardware work needs crates, Python packages,
npm modules, toolchains and documentation. The product principle "Domani sparisce internet"
requires all of it locally, prepared while online and verified while offline.
</context>

<objective>
Arc installs dependencies from local mirrors, uses local toolchains and looks things up in
local documentation; the bench scores the same with the network blocked as with it open.
</objective>

<tasks>
1. **Dependency mirrors.** Choose mature open-source mirrors (candidates: Panamax or `cargo
   vendor` for crates, devpi or a wheelhouse for PyPI, Verdaccio for npm). Verify license and
   version on the official repository before adopting. Curate an initial set from what bench
   tasks and common requests need; record sizes. Configure the sandbox so jobs resolve only
   from the mirrors.
2. **Toolchain pack.** Rust (stable + needed targets), Python, Node, clang/cmake, ffmpeg, QEMU;
   pinned versions, checksums, a manifest; a readiness check visible in the app.
3. **Offline documentation and `search_docs`.** Local docs for Rust std and major crates,
   Python stdlib and chosen packages, Node/MDN subset, man pages, Linux kernel docs (for M3).
   Candidates: DevDocs data, Zeal/Dash docsets. Give the agent a `search_docs` tool; prefer
   lookup over longer prompts (see LEARNINGS on context budgets).
4. **Lift the stdlib-only rule** in the developer instructions once mirrors work.
5. **Offline proof.** Run the bench with the network blocked at the sandbox and system level;
   record both runs.
6. **Bench growth.** Add ≥ 5 tasks that require dependencies from the mirror.
</tasks>

<done_criteria>
Offline bench pass rate within 2 points of online for Medium and Heavy; dependency tasks
pass; mirror and toolchain manifests committed; storage cost documented; release 0.3.0.
</done_criteria>
