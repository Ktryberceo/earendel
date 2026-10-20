# Earendel 0.2.0 — Arc works like an engineer (candidate, 2026-10-20)

Status: release candidate. Not yet tried through the native chat with new requests; that test
needs the founder at the Mac to approve screen control. Applications is not replaced.

## What changed

The developer loop was crippling the models it drove: reasoning off, temperature 0 (the Qwen
cards warn it loops), two exchanges of memory, no repeat breaker, no way to run the built
program, test failures hidden by head+tail excerpts. Fixed, and Arc gained the working habits
of current coding agents:

- **Thinks**: reasoning on, the model card's sampling, 64k context, its own earlier reasoning
  sent back; a turn that reasons to the token cap is followed by one that acts.
- **Plans and consults**: `update_plan`; eight skills (`read_skill`): Rust CLI, Rust tests,
  Python CLI, Node HTTP server, debugging, verify like the user, ML from scratch, sandbox rules.
- **Does not loop**: an identical call on unchanged code is not run; an edit back to an earlier
  state is named; no-op edits are refused; after three failing checks it is asked to list causes.
- **Tries what it builds**: runs `build/app` with input; test failures show the assertion
  messages; servers start on host-leased loopback ports inside tests; window apps are watched
  with `observe_app` (texts and swatches over time, keys, an optional known screen of colour
  stripes) and cannot be delivered before being seen on the final code.
- **Reviewer**: no longer rejects on requirements it did not trace; a third finish on the
  same code stops instead of looping.
- **Host**: 48 MB stream cap for long reasoning; a missing tool stops the job at once with a
  clear reason; stray `build/` folders from tests are removed (listing stays fail-closed);
  screen capture is granted only while observing (replayd + IOSurface, private writes only);
  the brief knows what can be built here; per-turn limit follows Medium's speed.

## Evidence (live interactions, programs used by hand)

New requests, written as a person would, run through the app's developer job on Heavy:

| Request | Result |
|---|---|
| Rust web log analyzer (CLF) | correct on 2013 real lines (counts, top 5, 4xx/5xx, MB, malformed) |
| Python bank statements (CSV, decimal commas) | monthly totals and top 10 exact to the cent |
| Python neural network (XOR, circle) from scratch | 97.5 % on 200 unseen points each |
| Rust `du` (symlinks, unreadable folders) | correct sizes and warnings; lists all depths |
| Node URL shortener | first attempt correct by hand; later attempt crashed on redirect (fixed host-side: servers are now testable) |
| Rust window app, screen colours with a Kohonen map | improves each attempt; not yet right (count unstable) |

Not done: the native-chat test with five unseen requests; the sealed human test gate.
