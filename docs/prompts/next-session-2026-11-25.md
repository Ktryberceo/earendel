# Next session after the night of 2026-11-25

Paste into an AI coding agent opened in the Earendel repository, after AGENTS.md §1.

---

<context>
On 2026-11-25 (~02:00) the founder decided that the host no longer judges whether a delivery is
right. A job delivers the facts of what ran (the host's build, syntax, test and page checks, and
the model's last run per file, with exit code and an output excerpt); the person tries it and
iterates in the chat. The acceptance contract, the checker, the acceptance examples and their
oracle, and the «verificato / con riserve» labels were deleted (73a0bd7d). The work of that night
is on branch `ai/lavori-veloci`, merged into main once the final build was tried live.
</context>

<what_is_in>
- Facts instead of a verdict at the end of a job; one edit for a real error message; checks that
  only guess a form are notes «Da guardare quando lo provi» (69bca320).
- Routing by rule: a request to make a program, game, app, page, tool or script goes to the
  project path whatever the verb; a correction in a chat with a project reopens that project;
  questions, explanations, snippets, documents and requests with attachments do not (31ca3525,
  59301516).
- No language named: something visual or interactive becomes one offline HTML page; data work a
  script (d86e4d93).
- Edits instead of rewrites: a file the project had, or a long file written earlier in the same job,
  is refused a whole rewrite once (6619dcd8, d86e4d93). The brief quotes existing signatures and
  names nothing the request and the files lack (6619dcd8).
- Rust: cargo offline in the sandbox, dependencies only from the curated mirror (source
  replacement, read-only); `cargo build|test|run` in run_command run as the cargo checks;
  src/main.rs found (19ad1510, the mirror commit, 540446f9).
- Merged: motore-difetti up to edaed610 plus f86f0617, 644d23fd, 6a55f57e; miglioramento f5c74391;
  ai/offline-packages 2fd95467.
- final2 (33a62f20, the commit merged into main): ARC.md keeps the file the person opens and a
  follow-up stays on it; a second implementation in another language is refused once; a long existing
  file is never rewritten whole without rewrite_reason; each build serves its UI under its own prefix
  (aa40ae40); a loaded Heavy is never unloaded by a job only for room (87da19ca).
</what_is_in>

<what_is_left_out>
- Python and Node libraries from the mirror (P2/P3 of ambiente-offline): in the job sandbox
  `python3 -m venv build/venv` fails at ensurepip even without the PIP_* variables. Find which
  sandbox rule blocks pip's subprocess (read the real error: run ensurepip's inner command with
  output shown), then add the PIP_* variables, a venv in build/ run without -S, and the npm cache
  clone. Test in `Workspace::run_shell`, the sandbox the app uses.
- `install_package` still answers «arrives with M2».
- `developer_review_v2` stays: the previous engine (migrations, read-only sources) reads its code
  with it, and it holds shared types (Fut, PyFail, pyv). Port that engine to the facts model first.
- A job the person stops is not built at the stop; only the turn cap runs the final checks.
- The Stop is untested live: the night's tests pressed it through accessibility, which did not fire
  the page's handler (no POST /stop in open-webui.log). In place: the front end always sends the stop
  for a saved chat (e5c21d9e), the host logs «stop <kind> <id>: N running job(s) matched» (96a6d3c4)
  and the model turn in progress ends on it (0d29d8e6). Press Stop with a real click and read that line.
  On final2 (07:19 at 5 s, 07:22 at 30 s) the tester's driver reached only a native «Ferma» button,
  outside the web view, and the web «Arresta il lavoro di Arc» (#earendel-arc-stop) was not reachable
  by accessibility: (a) find what the native «Ferma» calls, since it sent no POST /stop and produced no
  «matched» line, and make it stop a project job; (b) after the Stop at 5 s the correction in the same
  chat did not reach the host in 60 s, while after the Stop at 30 s it went to the same project and was
  delivered in 34.2 s.
- A running job blocks a request in another chat («Una richiesta è già in corso», now naming the other
  chat), and a follow-up in the same chat waits in the queue until the job ends.
- `rewrite_reason` is too easy to give: on final2 (progetto-465069ed0c5c) a whole write_file was refused
  after 228 s of generation, and the next turn rewrote it whole again with a reason, accepted (237 s).
  Accept it only when the person asked for a rewrite (the request or the follow-up says so).
- `view_image` is still offered when no vision model is there (2 calls on final2): offer it only when
  the vision model is installed, or say so in the tool's description.
- `check_web` still answered `invalid_steps` twice on final2: read those steps in the journal and accept
  what the model wrote, or make the accepted list part of the tool description.
- The `draft` key for role files (MTP heads for Light/Medium from role files).
- Learned skills (`developer_skill_learning`) queue only «verified» jobs, which no longer exist:
  decide with miglioramento's outcomes (the person's next message) what replaces that signal.
</what_is_left_out>

<task>
Take the first item of <what_is_left_out> that the latest live test shows blocking a person's
request, and finish it with a test in the real sandbox and a live run in the app. Then the next.
</task>

<rules>
- Never reintroduce a verdict on correctness: facts only, the person decides.
- Every change is tried live in the app with unseen requests (AGENTS.md §4) before it counts.
- Builds go to the external SSD (`EARENDEL_DIST_DIR=/Volumes/M2 990 PRO/Earendel-builds/…`); keep
  the internal disk above 60 GB. Compile with `nice -n 15` and `-j 4` while live tests run.
</rules>

<done_when>
The item works in the app on a request nobody used to tune it, its test runs in check.sh, and
ROADMAP Now, PROGRESS and LEARNINGS say what changed and what is next.
</done_when>

## Update 2026-11-25 12:10 (coordinator, end of session)

Main f72833bb + merges is built as `/Volumes/M2 990 PRO/Earendel-builds/dist-unica-f72833bb/Earendel.app`
(not tried live yet). It holds: new default models (Qwen3.5 4B, Gemma 4 26B-A4B, Qwen3.6 35B-A3B, Q8+MTP),
official centred provider logos, t3code-style panel toggles, the chat/panel Stop fixes (5be009fb), offline
Python/Node libraries with npm in the sandbox, a shell runtime, delivery commands that work outside the venv,
chat while a job runs, corrections into a running job, loop guard. Live results of the previous build
d3769b0d: `output/collaudo-unica/NOTE-lavoro.md`.

Open, in order:
1. Try f72833bb live in ENGLISH first (founder: the launch is in English), then Italian; any Italian left in
   the English UI or answers is a defect.
2. Visual output is never seen by the model in one-model mode (view_image unavailable): the football game drew
   a quarter of the pitch unnoticed. Make check_web report what is drawn (blank canvas share, drawn bounds).
3. Chat in another chat waits ~83 s while a job runs (one model, one slot).
4. A small Python project was split into three sequential sub-agents: 36 min.
5. Rust word count: hyphenated words merged; the delivered example file was deleted by the job.
6. `crates/documents/tests/scanned.rs` fails under load in the full run, passes alone.
