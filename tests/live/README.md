# Live suite

Drives a running **Earendel.app** the way a person would and checks what really happened: the
answer on the page, the host's own events, the engine's log, the processes left. It turns the
checks of 2026-11-02 (`output/final27-esiti.md`) into something any session can repeat on a new
build. Most real defects that day showed up only here, never in unit tests.

It works **in the background, behind the person's windows**: accessibility actions (AXPress,
AXValue, AXFocused, AXRaise) and key events posted to Earendel's pid only (`CGEvent.postToPid`).
It never moves the pointer and never types on the person's keyboard. It does not run inside
`scripts/check.sh`; its own logic (known answers, number reading, the delete guard, the dry run)
is tested by `tests/test_live_suite.py`, which does.

## Run

```bash
tests/live/run.sh --quick            # about 5 minutes: no attachments, no restart
tests/live/run.sh                    # everything except Quick Entry (see below)
tests/live/run.sh --dry-run          # prints every action, touches nothing
tests/live/run.sh --only chat,terminal
tests/live/run.sh --list
tests/live/run.sh --foreground       # unattended (night): Earendel may come to the front
tests/live/run.sh --launch output/dist-…/Earendel.app --relaunch   # quit, open in the background, time the start
```

The flags: `--foreground` is for runs with nobody at the Mac: it is refused unless the last real
keyboard or mouse event is at least 10 minutes old (`LIVE_IDLE_MIN_S`), it activates Earendel
before each step so menu-opened windows and the open panel show, and it drives the way a person
would, which is what works reliably there: real pointer clicks on the composer, the terminal and
Open WebUI's «+» menu, keys as HID events (Return, ⌘N, ⌘⇧G), text pasted with a HID ⌘V (the
pasteboard put back), attachments through «Allega un file dal Mac» and the open panel; and it stops at the first input
the suite did not send (exit 4, the rest marked «not run»; cleanup and the swap check still run,
background only). Its own key and text events come from a private event source, so they do not
touch the HID idle time; anything else it does that may count as input (a key, an activation, a
launch, a restart) is timestamped, and an input within 3 s after one of those is taken as its
echo. Without it the suite never brings Earendel to the front. `--hid-hotkey` allows Quick Entry's one HID key event; `--no-pasteboard` forbids every
use of the pasteboard (then attachments and the text fallback are BLOCKED).

`run.sh` builds the Swift driver (`tools/live.swift` → `.build/live`, ignored by git) when its
source changed, then runs `suite.py`. The terminal that runs it needs the Accessibility
permission (System Settings › Privacy & Security › Accessibility).

Report: `output/live/<date>_<time>/report.md` — a table (scenario, result, time, key evidence),
the swap after each scenario, then every check with its detail. Next to it: the generated files,
each turn's question, timings and answer, the engine log of the long-document follow-up, and on a
failure pictures of Earendel's own windows (`screencapture -l`) plus the chat's accessibility text.

Every accessibility lookup is timed: each scenario has a `lookups.txt` (milliseconds, exit code,
command) and a note with the count, the total and the slowest. One `live serve` process serves the
whole run and caches the web area, every `--within` root and every action target, re-checked before
use and forgotten at each scenario; lookups never walk the whole tree (windows come from AXWindows,
native lookups skip the web area, chat text is read from `#messages-container`, existence checks
stop at the first match). On 2026-11-03 full walks of a long day's web view took 4–11 s each.

Exit code: `0` all passed or skipped, `1` a check failed, `2` refused to start, `3` the suite
could not drive something (BLOCKED: no verdict on the app, read the reason) or the app answered
but the suite did not see it (UNSEEN: the host's events.jsonl has the step's request and its end;
a fault of the suite's reading), `4` a `--foreground` run stopped because someone came back.

Each message is matched to its own request by request id in events.jsonl: the first request
after the mark that no earlier step claimed. The host rewrites events.jsonl every 60 s once it
holds events older than 24 h (a new file renamed over the old one), so after a rewrite the suite
reads the whole file again and keeps the records timed from its mark on. A step starts only when
every request this run made has ended (at most 10 minutes, noted in the report), so an answer a
step gave up on never runs under the next step. When a step is BLOCKED and Earendel does not answer
accessibility at all (an empty or slow window list), the report says so and holds a `sample` of
the app's threads: that is a hang of the app, not of the suite.

Limits come from the environment: `LIVE_FIRST_TEXT_LIMIT_S` (10), `LIVE_START_LIMIT_S` (60),
`LIVE_SWAP_TOLERANCE_MB` (512), `LIVE_LONGDOC_KB` (120), `LIVE_SEED` (random; set it to repeat a
run's files and questions).

## It refuses to start when

- another model job runs (`bench/run`, `developer_evaluation`, `review_evaluation`, AGENTS.md §1.4);
- Arc is working (status bar «Arc al lavoro») or a chat request of the last 3 minutes has not ended;
- Earendel is not running (without `--launch`), or more than one copy runs;
- the `--launch` path holds no app (checked before `--relaunch` quits anything);
- the terminal lacks the Accessibility permission, or another live run holds `output/live/.lock`.

## Scenarios

| Name | Set | What it does | Passes when |
|---|---|---|---|
| `start` | quick | waits for readiness; with `--launch` opens the app with `open -g` and times it | host on 47321, chat `/health` 200, status bar «Arc pronto»; no Ollama process; one Earendel, one serving host, at most one `resident hold`; start ≤ 60 s when timed |
| `chat` | quick | ⌘N, a product of two random numbers | first text (host event `first_content`) ≤ 10 s; the exact product in the answer; turn `succeeded` |
| `new-session` | quick | ⌘N to the pid | the selected tab is «Nuova sessione» with an empty composer |
| `model-selector` | quick | opens «Modello scelto», switches, switches back; full set: one cloud question | Arc Light, Medium, Heavy and the cloud models turned on in `cloud.json` are listed, no Ollama download row; the choice changes; full: a new `ok` line in `cloud-egress.jsonl` and the exact answer (skipped under 0.10 USD of budget left) |
| `csv` | full | attaches a generated CSV (3 years × 10 months × 4 bills, `;` and decimal comma) | each yearly total exact |
| `long-document` | full | attaches ~120 KB of generated chronicle with 7 planted facts; 3 questions, then a follow-up on 2 others | every fact right; the follow-up has no `cache miss` of ≥ 4096 tokens and no failed slot restore in `engine.log`, and its first text comes in at most half the time of the first |
| `terminal` | quick | Nuovo terminale; `echo` of an arithmetic expansion; `sleep 100` + Stop; `exit`; closes the tab | the computed value appears; the shell answers again after Stop; «[Shell terminata.» and a «terminata» tab; the tab closes |
| `rename-delete` | quick | one short question, Vista › Rinomina la sessione…, Elimina la sessione… | the new name in the sidebar and the tab; the sheet names it; it leaves the sidebar |
| `quick-entry` | full, `--hid-hotkey` | the stored shortcut (default ⌃⌥Space) as one HID key event, a product question, Invia | the panel opens, the host answers, the exact product is on the page |
| `settings` | quick | Impostazioni…; every section (full set: every page); the Earendel menu items that open a page; Chiudi. Pages, names and menu items are read from `packaging/SettingsSections.swift` at each run (`settings_pages.py`) | each page's «Percorso» is the expected breadcrumb; the window closes |
| `language` | full | Lingua › English › «Riavvia ora», then Italiano › «Restart now» | the old copy quits and one new copy runs (one host, one hold) for 10 s; ready again; menus in the new language |
| sweep | always | deletes any «[prova]» session still in the sidebar | none left |
| memory | always | swap at the start and the end (`sysctl vm.swapusage`) | growth ≤ 512 MB |

## Safety rules (built in)

- **Only its own sessions.** Every message starts with «[prova]»; at the end of a scenario the
  shown session is renamed «[prova] <scenario> <run id>» and deleted, but only after the page
  shows the exact message this run wrote, and the delete goes ahead only when Earendel's own
  confirmation sheet names a «[prova]» session; otherwise the suite presses Annulla and reports
  a failure. The person's chats are never opened, renamed or deleted.
- **Known answers are made by the scripts**, fresh each run from a seed (`known_answers.py`):
  the model sees only the file or the question; totals, facts and products stay in the report.
- **No real input devices.** Keys and text go to Earendel's pid only, never through System Events
  (a ⌘W through System Events once closed another app's window). The menu bar's first menu (Apple:
  Log Out, Restart, Shut Down) is never searched.
- **Quick Entry is opt-in.** A global hot key is reachable only through the HID event stream, which
  is what the keyboard feeds. `--hid-hotkey` allows that one synthetic event; Carbon consumes it,
  but if the shortcut is not registered it reaches the frontmost app, and the panel activates
  Earendel. Use it when the person is away.
- **Text entry**: Unicode key events to the pid, checked on the screen (the composer's value, the
  terminal's command line) before Return. When they do not land (live run 2026-11-03: after
  `open -a` or «Riavvia ora» they reach neither the composer nor the terminal, while key codes
  like ⌘N and Return always do), the suite clears what may have arrived and pastes instead: ⌘V to
  the pid. Once typing failed in a run, it pastes from then on.
- **Sending** is proved by the host's own `request` event, never assumed: Return once the text has
  settled (longer after a paste), then Return again with the composer focused, then the page's send
  button (`#send-message-button`), 10 s each. A composer that emptied means the page took the
  message: the request may come later (an attachment is processed first), so it gets 60 s.
- **Menu items** are pressed by the title the menu shows now (with or without «…»); the language
  item is the one the source sends to Generale › Lingua. A settings window that a menu item opened
  must appear in the accessibility tree (AXRaise is tried); if macOS made it but keeps it out of
  order while Earendel is behind, the step is BLOCKED with «run with --foreground».
- **The pasteboard** is used for that paste and for attachments. Before each use every item and
  type on it is saved; after the ⌘V it is put back exactly, unless its change count moved, which
  means the person copied something meanwhile, and their copy wins. `--no-pasteboard` turns it off.
- **Attachments** are proved twice: the composer's chip with the file name, and Open WebUI's
  `POST /api/v1/files` in `open-webui.log`. In the background they go as a pasted file URL into the composer (a chip with the
  file's name must appear). The open panel («+» › «Allega un file dal Mac», ⌘⇧G, the path, Return)
  is tried only when Earendel is in front, since it does not show otherwise, and it opens a file
  only when the panel shows this run's file name. The «+» trigger («Altro») is pressed through
  accessibility: its frame is a 10-pt strip across the whole toolbar, so a click on its middle
  misses it. A large file's chip may show only «… KB Rimuovi il file» while it is processed; it
  counts once the upload is logged, and the panel path waits up to 20 s for it. The panel's file is
  looked for in its rows' text, opened with «Apri», and the panel is always closed (Annulla) when
  the step ends: left open, its sheet made the window modal and blocked every later step (run on
  final27y). In `--foreground` every click is checked: the point must lie on a display (accessibility
  and CGEvent share global points, top-left of the main display, y negative on a display above it),
  and the field must report AXFocused before anything is pasted.
- **Pointer actions** (`--foreground` only): `drag`, `double_click`, `right_click`, `middle_click`
  and `click(x, y, modifiers="shift|cmd|alt")` on `livekit.Driver`, each with an `*_element`
  variant aimed at a point of the element's AXPosition/AXSize frame (its middle by default). They
  are real HID events: the person is checked away before each one and again after it (an input the
  suite did not send stops the run), every point must lie on a display (`displays`), and a drag is
  sent as small steps (at most 8 pt) so a view tracking `leftMouseDragged` (a pane edge, the title
  bar) follows it. Inventory rows that need them are NOT_RUN without `--foreground`.
- **Cloud spend**: one Haiku-sized question in the full set, skipped when today's budget left in
  `cloud-usage.json` is under 0.10 USD (and never counted against more than the 20 USD test line).

## Not covered (yet)

- Whether the chosen Arc model is the one that answered (the host's events say `model: other`);
  only a cloud switch is proven, through `cloud-egress.jsonl`.
- Open WebUI's pop-up menus that open only on a real pointer event (menus under an answer, «Info»),
  drag and drop of files from the Finder, and in the background (without `--foreground`) right-click
  menus on sidebar rows (AXShowMenu is unsupported there), Verifica Earendel (its window is not ordered in while the app is inactive).
- Developer jobs, routines, web search and memory proposals: long or networked, measured by the
  bench and by hand.
- Paint: the web view does not draw while occluded, so a window picture can be blank; assertions
  read the accessibility tree instead.

## Files

| File | What it is |
|---|---|
| `run.sh` | entry point: picks Python ≥ 3.11, builds the driver, runs the suite |
| `suite.py` | preflight, lock, the scenario loop, the report, exit code |
| `scenarios.py` | the scenarios and the session helpers (send, attach, rename, delete, sweep) |
| `livekit.py` | the driver wrapper, the log tails (`events.jsonl`, `engine.log`, `cloud-egress.jsonl`), the report writer |
| `settings_pages.py` | the settings pages and the menu items that open them, parsed from `packaging/SettingsSections.swift` |
| `known_answers.py` | generated inputs with their answers, and number reading («2.064,54» = 2064.54) |
| `tools/live.swift` | the driver: `windows tree frames frame find press focus raise set value center click dclick rclick mclick drag displays texts menu menuitems key type cgwindows frontmost hidkey pasteboard-*` (`LIVE_PASTEBOARD=<name>` makes the pasteboard commands use a private pasteboard, for tests); element match syntax at the top of the file |

The driver comes from the coordinator's tools of 2026-11-02 (`ax`, `key`, `typeto`, `winid`,
`hidkey`). Its pointer commands (`click`, `dclick`, `rclick`, `mclick`, `drag`) post HID events and
are used only through the guarded `Driver` methods above.

## Files editor operator inventory

Use a disposable project with two text files. Give the first a long line and a unique word on line 12.
Run in both interface languages. Record the file contents and a screenshot of each sheet.

| Control | Action | Expected result |
|---|---|---|
| Save | Edit the first file, press Save, edit again and press ⌘S. | Each edit appears on disk and clears the unsaved dot. |
| Wrap | Toggle the toolbar button and ⌥⌘Z (View › Wrap lines) on the long line. | The line wraps and unwraps. Its bytes on disk stay identical. |
| Find and go to line | ⌘F, search for the unique word, Escape, ⌘L, enter 12. | The match is highlighted and the cursor reaches line 12. |
| Edit › Find…, Find Next, Find Previous, Go to Line…; View › Wrap lines | Open each from the menu bar with the focus in the editor, then in the file tree, then in the chat. Press ⌘G and ⇧⌘G with a word in the find bar. | Editor or tree: each acts on the editor (find bar, next and previous match, go-to-line bar, wrap), with the shortcut shown in the menu. Chat: the five items are greyed out and the chat keeps its own keys. No key types a character into the file. |
| Switch chat with an edit | With the dot on Files, switch chat by the sidebar, a session tab, ⌃Tab, ⌘N, Quick Entry and a link in the chat. Try Cancel, Don’t Save and Save. | One sheet on the work window each time. Cancel keeps the chat, the tab and the draft (Quick Entry says the text is still there). Don’t Save and Save change chat; Files then shows that chat’s project or its empty state, never the other file. Save wrote the file. |
| Leave an edited file | Select the second file or close the Files tab. Try Cancel, Don’t Save and Save with different edits. | Cancel keeps the selection and draft. Don’t Save preserves disk bytes. Save writes the edit before leaving. |
| Quit or restart | With an edit, try ⌘Q, the red window button and Settings › Restart. Exercise all three answers. | One sheet on the work window. Escape keeps the window and draft. Save writes before exit. Don’t Save preserves disk bytes. A cancelled restart opens no successor. |
| Quit during work | Repeat with Arc working in another project, then in the edited project. | The same sheet also explains that quitting stops work. Cancel leaves Arc running. For the edited project, Save waits for Stop confirmation, then writes. If Stop fails the edit stays open and the file stays untouched. |
| Editor process recovery | Make two edits and reload only the editor’s web page via Web Inspector. | Both edits and the dot return. Save writes exactly what is on screen. |
| Deleted file | Delete the edited file from the disposable project in Finder. Wait for the tree to refresh, then Save. | The file reappears at its original path with the draft and original line endings. |
