# Earendel 0.2.x — Arc works like an engineer (0.2.2, 2026-10-20)

Status: 0.2.2 notarized, `~/Downloads/Earendel-0.2.2.zip` SHA-256
`d5a8c3da4ad896065d0360125833ab0d3d50614061a222319934803cd372c23f`. Applications is not replaced.

0.2.1 adds the live view: the chat shows Arc's reasoning streaming ("Sto pensando…") and one line
per action. 0.2.2 bundles `developer_acceptance.py`, whose absence killed every project at finish
inside the app (found only through the native chat), and any unexpected error now ends the turn
with a message instead of leaving it "in corso".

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

Not done: the sealed human test gate.

## Native chat test (0.2.2, Arc Heavy, founder at the Mac, 2026-10-20)

Five new requests typed into the app's chat; every program used by hand on prepared inputs.

| Request | Route | Result |
|---|---|---|
| Python: rename photos by modification date, dry-run option, never overwrite | project (model's choice) | works: dry run touches nothing, duplicates get `_1`, other files untouched, idempotent |
| Node: shopping-list JSON API persisted to a file | project | works: add, mark bought (`purchased`), delete, list, 400/404, survives restart |
| Rust: compare two folders recursively | project | exact on a prepared pair; English messages |
| Python: predict tomorrow's temperature from the last 7 days, error on unseen days | project | **fails**: a moving average, no learning, worse than "tomorrow = today"; insists on an exact header |
| Rust window game: square, arrow keys, coins, score, Esc | project | works: moves, score 0 → 1 on a coin, Esc quits |

4/5 working. Open defects: output and brief sometimes in English for Italian requests; the
reviewer accepts a reading that drops what the request means ("learn"); headers matched literally.

## Native chat test (0.2.3, Arc Heavy, 2026-10-20 evening), five new requests

| Request | Job | Result by hand |
|---|---|---|
| Python: forecast shop takings for 7 days, "learn from the trend", reliability | **failed** (60-min deadline: one 15-min turn, a spurious reviewer concern) | does not read `Incasso (€)` |
| Rust: top 20 words in .txt files, accents are letters | delivered | exact on prepared texts; Italian usage, one English error |
| Node: page visit counter, stats sorted, survives restart | delivered | works, Italian messages |
| Python: merge duplicate phone contacts | **failed** (80 turns) | finds 3 of 4 (misses `0039`); saves only with `-o` |
| Rust window: big clock and stopwatch (Space, R) | delivered | stopwatch right; the clock shows UTC, two hours off |

2 fully working, 1 half, 2 failed. Worse than 0.2.2 (4/5) on harder requests. New defects seen:
a 15-minute reasoning turn is allowed (the per-turn cap raised for Medium also lets Heavy run
away); header matching still literal despite the new rule; the WebView goes blank after ~40 min
and needs the app reopened; local time ignored in favour of UTC.

## Native chat test (0.2.4 → 0.2.5, Arc Heavy, night of 2026-10-20/21), five new requests

| Request | Job | Result by hand |
|---|---|---|
| Python: card spending per category and month, biggest growth | **failed** (80 turns) | the file held the history placeholder "[10264 bytes elided]" → fixed in 0.2.5 |
| Python: naive Bayes spam filter from scratch, held-out accuracy, try a message | delivered (0.2.5) | real NB with Laplace, 80/20 split, classifies typed messages; traceback on Ctrl-D |
| Rust: alarm for >10 errors in any 5 minutes of a log | **failed** (80 turns) | the code is correct on a prepared log; the acceptance oracle blocked finish three times → fixed in 0.2.6 |
| Node: meeting-room booking, overlap refused, per-day list, file storage | delivered | overlaps, touching slots, bad order, delete and restart all right; Italian |
| Rust window: pomodoro 25/5, Space, R | delivered | start, pause, resume, reset right; 25/5 cycle in code; Italian |

3/5 working. 0.2.6 (notarized, `~/Downloads/Earendel-0.2.6.zip`, SHA-256
`a36951882e7be8ccc0708c0551e400b8a60c61724674cf4ba2734d413972b490`) contains both fixes and has
not yet been tried through the chat.

## 0.2.7 and 0.2.8 (2026-10-23, autonomous night; app's developer engine, not the chat window)

The founder was away, so the screen-control card could not be approved; requests went through
the app's own job class (same code as the bundle), every program used by hand.

0.2.7 (turn reminder at 10 and 3 turns left), five new requests: cellar sensor anomalies in
Python **failed** on a real export (Timestamp header, dd/mm/yyyy HH:MM); CSV to Markdown in Rust
**failed** (turn limit, columns not padded); Node quiz server for several players works; k-NN
from scratch with cross-validation works; Pong in Rust works (lives, game over, R; scoring in code).
3/5.

0.2.8 adds `leggi_dati.py`, seeded into Python projects that read the person's files: delimiter
and header detection, columns by meaning, dates, times and numbers as people write them. Two new
data requests: an electricity meter report (Data lettura;Lettura contatore (kWh), dd/mm/yyyy,
decimal commas) and an e-commerce orders report (Order Date,Customer,Total (€)). Both scripts used
the helper and are right on the files (spikes on 10 Aug and 3 Sep; top customers and monthly
takings to the cent) after one fix in the helper's column matching. Month names still in English.
0.2.8 notarized: `~/Downloads/Earendel-0.2.8.zip`, SHA-256
`a00367442b952f92408094076d0459d7cac1355966af4ac42e0a731524174931`.

## Native chat test (0.2.8, Arc Heavy, 2026-10-23), five new requests

| Request | Job | Result by hand |
|---|---|---|
| Python: monthly running pace, longest run, improving? | delivered | **fails**: durations `33:42`/`1:07:05` read as 3342/10705, paces ~800 min/km; tested only on its own minutes-only CSV |
| Rust: duplicate files by content, space freed, delete nothing | **failed** (turn limit) | groups right (same-size different files kept apart); counts a symlink as a copy (6.20 MB instead of 4.29); "me li mostri" made it a window app, finish refused 30 times (host) |
| Node: flatmates' expenses, who pays whom, fewest transfers | delivered | **fails** on `Pagato da`: wants the header "chi ha pagato"; logic right (3 transfers), euros to one decimal |
| Python: gym churn, logistic regression from scratch, held-out accuracy, new member | delivered | **fails** on the real file (fixed name, exact headers, 0/1 target); with renamed columns a real model, 86 % on 80 unseen (baseline 69 %) |
| Rust window: Simon with arrows, Enter restarts, Esc quits | delivered | half: sequence grows, game over with score, restart; Enter impossible in the kit (says "Premi Invio", needs Space), same sequence every game, repeated squares merge |

0/5 fully working, 1 half. Three of the four data failures are the same cause: the program is
tied to a file Arc invented. Fixed after the round (on `main`, not in 0.2.8): duration reading,
unvalidated oracle never blocks, the model's route decides windows, live view no longer hides the
final message, host verification at the turn limit, kit keys Enter/Tab/Backspace/digits and
`random_seed()`, attached files reach project jobs (M1.13), `try_input_variants` (M1.12), Node
reader `leggi_dati.js`. Failure analysis: `docs/research/m1-11-failure-clusters/README.md`.

## Night round 2026-10-24: Heavy vs Qwen3-Coder-Next, five new requests (app engine, 0.2.11 + fixes)

Same code (main after 0.2.11 plus the capability fix), same requests, the person's file attached
where the request mentions one; every program used by hand on prepared files, the window app
driven in probe mode (keys and drawn text recorded from the real window).

| Request | Heavy `qwen3.6:35b-coding` | Qwen3-Coder-Next q4_K_M (80B, 3B active, no reasoning) |
|---|---|---|
| Card statement subscriptions (attached) | ✗ misses Amazon Prime, gym not marked interrupted, totals wrong; 10 min | ½ all 5 and €800.28 right, interruption missed; 37 min |
| Node: hours per job order per week (attached timesheet) | ✓ every week and total exact; 11 min | ✗ `7:30` read as minutes:seconds (0:05 for 5 h); 12 min |
| Rust: CRLF → LF tree, binaries untouched, dry run | ✓ dry run inert, binaries byte-identical, link kept, idempotent; 10 min | ✗ converts to CR (Mac OS 9), no dry run; 38 min |
| Customer clustering from scratch (attached) | ½ 10 restarts find the 4 real groups (59/59/63/59); descriptions confused; 26 min | ✗ turn limit, nothing delivered; 51 min |
| Rust window: times tables with digits, Backspace, Enter | ✓ input, correction, 10 questions, score, restart; 10 min | ✓ same (one extra Enter before the score); 31 min |

Heavy 3 + ½ working in 67 min; Coder-Next 1 + ½ in 169 min (plus ~4 min to load 51 GB).
Decision: Heavy stays the developer model; Coder-Next removed (re-downloadable, digest
`ca06e9e4087c…`). Same model, run to run: Heavy's subscriptions script was right on 0.2.10 and
wrong tonight, so one run per request is a noisy measure.

## 0.2.12 (2026-10-24 morning): speed measured on a real request

Customer clustering, same request and attached file, Heavy, app engine: 0.2.10 32 min (failed),
0.2.11 25–26 min (delivered), **0.2.12 8 min** (delivered; reviewer 4.7 min with no discarded
reasoning, one 11 s model load in the whole job). Used by hand: k chosen by the elbow (3), loyal
59 / recent low spenders 66 / inactive 115, descriptions right. Notarized:
`~/Downloads/Earendel-0.2.12.zip`, SHA-256 `9e3f19ee02c216914eccb8ed99bdf435c515ef28ab2277bc12a1d46ddea9f60f`.

## First real repair turns (2026-10-24, app engine, Heavy)

Last night's wrong subscriptions script (misses Amazon Prime, gym not interrupted, totals wrong),
continued with the person's own wording: "Non funziona: manca l'abbonamento di Amazon Prime e la
palestra si è interrotta a luglio, ma il programma la dà attiva. Anche il totale non torna."

| Run | Change in the app | Result by hand |
|---|---|---|
| 1 | follow-up continues the project (same folder, original request + reply, attachment kept, reproduce first) | program fixed; reviewer rejected it 6 times ("must read build/in/…", "must use ;"); deadline, not delivered (60 min) |
| 2 | brief sees file names only, host paths and guessed layouts never requirements | 5 rejections for other readings; turn limit; program half right (42 min) |
| 3 | static review blocks at most twice, then delivers with concerns | **delivered, correct**: 5 subscriptions, gym interrupted, €58.92/month, €800.28 total (17.6 min, 30 turns, review passed) |

## Native chat round 0.2.13 → 0.2.18 (2026-10-24, Arc Heavy, attachments and corrections)

| Request | Version | Result by hand |
|---|---|---|
| Fuel log (Python, CSV attached) | 0.2.13 | delivered in 8 min, numbers correct; English months and "consumo basso" wording |
| Its correction | 0.2.13 | answered as chat, timed out (router reasoned past its cap) → fixed in 0.2.14 |
| Wedding guests (Node, CSV attached) | 0.2.14 | answered as chat, timed out (attachment note) → fixed in 0.2.15 |
| Same, reworded | 0.2.15 | delivered in 16 min, counts correct; showed names where the number was asked |
| Its correction | 0.2.15 | new empty project (saved branch not read), then a mid-stream model error → fixed in 0.2.16–0.2.17 |
| Lines of code (Rust, folder path named) | 0.2.17 | refused with the project help (path rule) → fixed in 0.2.18 |
| Same, reworded | 0.2.18 | delivered in 7 min, correct (JS 2, Python 5, Rust 4) |
| Its correction after a full restart | 0.2.18 | same project, 5 min, correct (files per language, `node_modules`/`target`/`.git` skipped) |
| Wedding guests again (same wording) | 0.2.18 | delivered in 20 min, same output as 0.2.15 (names, no counts) |
| Its correction (same wording) | 0.2.18 | same project, 20 min, counts and total right (4/5/5/5/2, 21); **regressed**: "non risposto" now lists people who said no, confirmed names dropped; review passed it |

0.2.18: `output/dist-0.2.18/Earendel-0.2.18.zip`, SHA-256
`5a1327089dbc1837ba2805a05b35d88ab9112f89ffc5399edf46443f8319f0d0`, notarized, copied to Downloads.

## Guest-list correction until it held (2026-10-25, Arc Heavy, same request and correction each time)

| Version | First delivery | Correction ("Tavolo 1: 4 confermati", names below, total) |
|---|---|---|
| 0.2.18 | names only, right | same project; counts right; "non risposto" listed people who said no; confirmed names dropped |
| 0.2.19 (earlier output shown, lines compared) | counts and names, right | check fired once on lines; Arc finished again; confirmed names replaced by people who said no |
| 0.2.20 (words compared) | counts and names, right | names kept; review enforced a rule the brief invented ("any other value is non risposto") and Arc complied |
| 0.2.21 (review requirements from the request only) | names only, right (20 min) | **right**: counts, confirmed names below, only Martina Costa without reply, total 21, menus 3/3/4 (10 min, 7 turns, review passed first time) |

0.2.21: `output/dist-0.2.21/Earendel-0.2.21.zip`, SHA-256
`33feb82266de12e16b5a52fa826bf7b5f331128d578b445d18d47f56b756aada`, notarized, in Downloads.

Router, Italian vs English (Light, held-out set h1, 52 requests, 43 translated): 52/52 in both
languages, median 7.2 s both. The language does not change the first action.
