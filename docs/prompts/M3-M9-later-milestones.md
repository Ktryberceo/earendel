# M3–M9 — later milestones

Use with [continue.md](continue.md). Each section is a starting brief. The session that
activates a milestone first turns its section into numbered tasks in ROADMAP "Now" and, if
useful, into its own prompt file — after re-reading LEARNINGS and the latest bench report,
because what was learned by then matters more than what is written here.

## M3 — ML and systems domains (target 2027-03-31)

<objective>Arc writes real ML pipelines and systems code, verified by execution.</objective>
<tasks>
- ML stack offline: numpy, PyTorch with CPU/MPS, small datasets bundled; bench tasks whose
  verifiers check learning (loss bound, held-out accuracy), not just that code runs.
- Systems harness: build a Linux kernel module against pinned headers and boot it in QEMU,
  checking `dmesg`/sysfs output; C and Rust systems tasks with sanitizers.
- +20 bench tasks across ML and systems.
</tasks>
<done_criteria>Medium ≥ 70 % ML and ≥ 50 % systems on the bench; release 0.4.0.</done_criteria>

## M4 — Hardware interfaces (target 2027-05-31) — former EAR-103

<objective>Arc writes drivers, firmware and protocol code that work against simulated hardware.</objective>
<tasks>
- Simulators: virtual serial ports, I2C/SPI device models, Renode or QEMU MCU targets; adopt
  open source, verify licenses.
- Toolchains: PlatformIO and/or ESP-IDF offline; KiCad and ngspice for circuit checks.
- +15 bench tasks: sensor drivers, firmware state machines, protocol stacks, a circuit whose
  simulated output must meet a bound.
</tasks>
<done_criteria>Medium ≥ 50 % hardware on the bench; release 0.5.0.</done_criteria>

## M5 — Data flywheel (logging from M1, complete by 2027-05-31)

<objective>A dataset of verified trajectories that later training can use.</objective>
<tasks>
- Store each bench run and each opt-in user job: request, tool calls, outputs, check results,
  verifier outcome. Default for user jobs is off; personal content is never stored without
  opt-in; enforce this in code with tests.
- Deduplicate, split by task (never train and evaluate on the same task), document the schema.
- Generate extra training tasks from templates that are disjoint from bench tasks.
</tasks>
<done_criteria>≥ 2,000 verified trajectories with a held-out split; privacy tests green.</done_criteria>

## M6 — Specialization with Tinker (target 2027-07-31) — former EAR-121

<objective>A LoRA-specialized Medium that beats the base model on held-out bench tasks.</objective>
<context>Research and cost estimates: docs/research/ear-121-tinker-2026-10-11/. Needs a budget
line in ROADMAP "Authorizations" before any paid run; ask for it when M5 has data.</context>
<tasks>
- Minimal portability proof first: tiny adapter on Light → export → merge → GGUF → Ollama,
  runs offline, outputs match expectations.
- Distillation: supervised fine-tuning on verified trajectories (strong-model and Arc
  successes), Medium base pinned by exact weights.
- Evaluate on held-out bench tasks and on an Italian chat/document regression suite.
- Keep data and training scripts so adapters can be retrained for a new base model.
</tasks>
<done_criteria>+10 points on held-out bench tasks, no regression on the general suite;
adapter served offline by Ollama; release 0.6.0.</done_criteria>

## M7 — Model refresh and hardware (quarterly from M1) — former EAR-122

<objective>Switch to a better open model within days of its release, with evidence.</objective>
<tasks>
- `bench/evaluate_model.py <ollama-tag>`: pull, run the bench, compare with current models.
- Policy: swap when the candidate is better on the bench and not worse on the general suite;
  retrain adapters from the dataset; record the decision in ROADMAP.
- Each quarter, record whether a hardware upgrade (more unified memory) would unlock a
  better model class, with the measured gap.
</tasks>

## M8 — Reinforcement with verifiable rewards (target 2027-09-30)

<objective>Use test-verified outcomes as a training signal.</objective>
<tasks>
- RL on generated bench-style tasks (disjoint from the bench) with hidden tests as reward,
  through Tinker or an equivalent service; budget line required.
- Guard against reward hacking: verifiers the model cannot see or edit; audit samples of
  rewarded trajectories for façade solutions (see LEARNINGS on sham networks).
</tasks>
<done_criteria>Measured gain on held-out bench tasks over M6; no new false PASS.</done_criteria>

## M9 — Product 1.0 (target 2027-10-31) — former EAR-140, EAR-130, EAR-132, EAR-131

<objective>A fresh Mac without network becomes a working Earendel from an offline pack.</objective>
<tasks>
- Offline install pack: app, models, toolchains, mirrors, docs; integrity-checked, portable on
  a disk; prove it on a clean macOS user or machine with the network off by running the bench.
- Signed updater; progressive startup (chat usable after Light, the rest in background);
  UI refresh from the EAR-131-UX01 proposal; user guide in Italian.
</tasks>
<done_criteria>Fresh offline install passes the bench at the M8 level; release 1.0.0.</done_criteria>
