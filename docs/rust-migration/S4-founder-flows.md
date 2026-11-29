# S4 · the founder's trial of the native app on the Rust host

This is the script for the day of the switch. It closes item S4 of the
"Rust switch checklist" in `ROADMAP.md`: the signed app, on the Rust host, must pass
5 trials with 5 new requests each (25 requests in all).

## Before you start

- **You write the requests yourself, on that day.** Nobody may have seen them before: not the
  sessions that tuned Earendel, not this document. There is deliberately no example here.
  Make them different from each other, as you would really write them.
- One thing at a time: during the trial no bench, no other session with models and no other
  program using Ollama may run. If you see one, wait for it to finish.
- Model: choose **Arc Heavy** in the chat's model picker, for every trial.
- Keep a notes sheet open (a text file is enough). For each request write: trial (1–5), request
  number, time sent, time of the result, PASS or FAIL, and one line on what you saw.
- Prepare beforehand:
  - a file of your own to attach (a document, a table, a PDF: something whose content you know,
    so you see at once whether the answer is right);
  - an image of your own (a photo or a screenshot whose content you know);
  - five different files and five different images, if you want to change at every request
    (recommended).

## Backup, first of all

The trials use your real data: chats, projects and settings are the same for both hosts. Before
the first trial make two copies, with the installed Earendel still open for the first one:

1. Chats, documents and database: in Terminal, from the Earendel folder, `./scripts/backup.sh`,
   then `./scripts/check-backup.sh` to check that the archive opens again.
2. Projects and settings, which `backup.sh` does not copy: quit Earendel (Earendel menu → Quit
   Earendel), then copy the projects folder and the state files to the external backup disk:
   `ditto ~/Library/Application\ Support/Earendel/Projects "<disk>/earendel-prima-di-S4/Projects"`
   and `cp -p ~/Library/Application\ Support/Earendel/developer-settings.json "<disk>/earendel-prima-di-S4/"`.
   Open the copy on the disk and check that the projects are there.

If something is wrong after the trials, with the Python host or with the installed Earendel, these
two copies bring everything back to how it was that morning.

## Starting the app on the right host

The app to try is the signed build the Rust session names (not the one in Applications).
Call its path `<app>`, for example `.../dist/Earendel.app`.

1. Quit the installed Earendel (Earendel menu → Quit Earendel), if it is open.
2. **Rust host** (normal): double-click `<app>`, or in Terminal:
   `open "<app>"`
3. **Python host** (for comparison only): quit the app, then in Terminal:
   `open --env EARENDEL_HOST=python "<app>"`
   The next normal start goes back to the Rust host by itself: the choice is not saved.

Quitting the app does not stop the host: it stays on in the background. The switch happens at the
next start, during setup.

### Which host is running

In Terminal, once setup has finished:

```
ps -p "$(lsof -nP -t -iTCP:47321 -sTCP:LISTEN)" -o args=
```

- ends with `earendel-host` → **Rust** host;
- contains `task_loop.py` → **Python** host.

Check it at the start of every trial and after every restart, and write it in the notes.
If the host is not the expected one, the trial does not count: stop and tell the Rust session.

## The five trials

Indicative times with Heavy on this Mac. The first message after a start is slower, because
Heavy has to be loaded into memory (one or two minutes more).

### Trial 1 · Answer in the chat (about 1–3 minutes per request)

- **Prepare:** a new chat, Arc Heavy selected.
- **Write:** an ordinary question, with no attachments and no request for a program. Change the
  subject at every request; at least one with a calculation or a fact you can check.
- **What you see, in order:** your message; the sign that Arc is working; the answer appearing
  bit by bit; at the end the chat is free again.
- **PASS:** the answer arrives, is relevant and, where you can check it, right; no error
  message; the text is not repeated twice.
- **FAIL:** no answer, an error, a cut answer, the chat stays blocked, or a project build starts
  by mistake.
- **Note:** time to the first word and to the end.

### Trial 2 · New project, built and delivered (about 10–60 minutes, usually 30)

- **Prepare:** a new chat. Think of a small program you can judge by using it. Vary the kind
  across the five requests (for example an app with a window, a program that works on files, a
  calculation).
- **Write:** the description of the program you want, with the things it must do.
- **What you see, in order:**
  1. Arc recognizes a development job and shows «Ecco cosa preparo: …» ("Here is what I will
     prepare: …"), that is, how it understood the request. If it needs an answer from you, it
     asks: answer and go on.
  2. The progress box: phases (writing, build and tests, review, verification), attempt,
     elapsed time and last data received. It must move; a wait alone does not mean the program
     is ready.
  3. «Salvo e verifico il progetto.» ("Saving and verifying the project.")
  4. The final message: «Progetto verificato: …» ("Project verified") or «Consegnato con
     riserve: …» ("Delivered with reservations"), with the Download button and, for apps with a
     window, «App salvata sulla Scrivania: …» ("App saved on the Desktop").
  5. The project appears under Earendel menu → Local projects….
- **PASS:** the delivery arrives and the program, **tried by you** (double-click the app on the
  Desktop, or Download and run), does what you asked. Arc's message alone is not enough.
- **FAIL:** the job stops with an error, time runs out, the delivery is missing, the program
  does not start or does not do what you asked, or the progress stays still for long without
  an explanation.
- **Note:** total time, "verified" or "with reservations" (and the reservation), project name,
  what you tried of the program and how it went.

### Trial 3 · Attachments: first a file, then an image (about 1–5 minutes per request)

- **Prepare:** a new chat, the file and the image ready.
- **Write:** attach the file (paper clip or drag) and ask a question about its content. Then, in
  the same chat or a new one, attach the image and ask something about what it shows. Alternate
  across the five requests, but use at least two files and at least two images.
- **What you see, in order:** the attachment appears in your message; Arc works (for images it
  may load the image model, so a little more waiting); the answer.
- **PASS:** the answer really uses the content of the file or the image, and describes it rightly
  against what you know.
- **FAIL:** Arc says it does not see the attachment, invents a different content, an error, or
  the attachment disappears from the message.
- **Note:** type and size of the attachment, time, whether the answer was right.

### Trial 4 · Correcting an existing project (about 10–40 minutes per request)

- **Prepare:** a project delivered in trial 2 (or one already in Local projects). Try it and
  find something to change or a defect.
- **Write:** in the **same chat** as the project, what is wrong or what you want different.
  At least once do it from a new chat: in Local projects choose the project, press "Copy name for
  the chat" and paste the name into the request.
- **What you see, in order:** as in trial 2 (understanding, progress, saving, delivery), but Arc
  starts from the existing project: it does not create a new one with another name.
- **PASS:** the new delivery contains the correction, **tried by you**, and what worked before
  still works.
- **FAIL:** Arc starts from scratch, creates a different project, the correction is missing,
  something that worked breaks, or an error or timeout.
- **Note:** project, what you asked to change (in your own short words), time, outcome.

### Trial 5 · Restart: projects and settings stay (about 5–10 minutes per request)

- **Prepare:** before quitting, write down: how many projects there are in Local projects, the
  language chosen, the model selected, whether "Use the previous development engine" is ticked,
  the latest chats.
- **Do:** Earendel menu → Quit Earendel; open `<app>` normally; wait for setup to finish; check
  the host (it must still be Rust).
- **Write:** a new request that uses something from before (an earlier chat or a project).
- **What you see, in order:** setup (phases and elapsed time), then the chat; the history is
  still there; Local projects shows the same projects; language and settings are the ones from
  before; Arc answers the new request.
- **PASS:** everything you wrote down is the same, the host is Rust and the new request gets an
  answer.
- **FAIL:** a project or a chat is missing, a setting went back, setup stops with an error, the
  host changed, or the new request gets no answer.
- **Note:** setup time, what was the same and what was not.

## Comparison with the Python host (optional, recommended if a trial fails)

1. Quit the app and open it with `open --env EARENDEL_HOST=python "<app>"`; check that the host is
   Python.
2. Repeat the same request that failed on Rust (here you may reuse it: it serves to compare).
   The data are the same: projects and chats are shared between the two hosts.
3. Write down whether on Python it works or fails the same way. If it fails on Python too, the
   problem is not the switch to Rust, but it is still written down.
4. Open the app normally again and check that it is back on Rust.

## If something goes wrong

- Do not retry the same request several times in a row: mark FAIL with what you saw.
- If an error appears, Earendel menu → Export runtime diagnostics (24 hours)… and keep the file.
- To go back to the Python host at once and use Earendel as always: quit the app and open it with
  `open --env EARENDEL_HOST=python "<app>"`, or open the installed Earendel in Applications again.

## How long it takes in all

With Heavy, for the 25 requests on the Rust host: trial 1 about 15 minutes, trial 2 about
2–4 hours, trial 3 about 20 minutes, trial 4 about 1–3 hours, trial 5 about 45 minutes.
Counting the pauses to try the programs, it is worth a whole day; trials 2 and 4 can run while
you do something else, checking the progress now and then.

## Outcome

S4 is passed when each of the five trials has 5 PASS out of 5 on the Rust host.
Hand the notes to the Rust session: it records them in `ROADMAP.md` (item S4) and in
`docs/rust-migration/STATE.md`.
