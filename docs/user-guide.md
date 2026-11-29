# Earendel — user guide (history)

The current guide for people using Earendel is [docs/guide/](guide/en.md) ([italiano](guide/it.md)).
This page is kept as history: it describes earlier builds (Docker, Ollama, candidate features).

Practical use of the app. Labels in bold are the ones the app showed in Italian at the time; some carry the English in brackets. Release history: [docs/releases/](releases/) and [CHANGELOG.md](../CHANGELOG.md).

## REA static analysis — experimental

The capability `rea.static.feature/1.0.0` is implemented in the source and tried in an isolated DEV environment: it statically analyses one feature of a small imported JavaScript/Electron folder and prepares an exportable report. It is not yet shipped in the stable **0.1.21**; the private candidate **0.1.22** stays unchanged.

The Light/Medium qualification is open because some explanations still contain errors of meaning or conclusions beyond the cited sources. The ranges are chosen by the model and materialized from the original bytes: the host does not correct the text, and the report's integrity does not guarantee its correctness. The history defect after rejected input is fixed and verified locally; Stop, first resume, Cancel/Save and reopening have separate operational evidence. The REA path uses `presence_penalty:0` without changing the parameters of the other flows. The I01 dossier (2026-10) kept campaigns and limits, the [roadmap](../ROADMAP.md) is the source of the current state and the EAR-104 static contract defined the criteria. The user authorized qualifying a core version on the three models with REA declared experimental; the explanation defects stay open in EAR-104-I02 and are not PASS. Delivery stays subject to the gates of the EAR-104-R01 package.

With tools and models already prepared:

1. Open **Earendel → Progetti locali… → Importa cartella…** (Local projects… → Import folder…) and select a synthetic source folder or one you are authorized to analyse. Earendel makes a copy; it keeps the original.
2. Select the copy and press **Analizza staticamente…** (Analyse statically…). Describe a single feature in the question field, then press **Copia richiesta** (Copy request).
3. Paste the request into the **Arc Light** or **Arc Medium** chat and send it. The form is `Analizza staticamente il progetto progetto-<id>: <question>`; use the identifier copied from the panel.
4. The chat shows the job's phases. **Stop** cancels the request; an unconfirmed shutdown of the processes prevents starting another analysis.
5. If the report is verified and attached, use **Scarica** (Download) to choose where to save `analisi-rea-<job_id>.zip`. The archive contains `rapporto.md`, a manifest, Evidence records and only the cited excerpts. The report tells code observations, inferences and unknowns apart; it does not certify how the running app behaves. A feature not found produces an explicitly partial outcome.

The panel action only prepares the text to send. The analysis does not start the target, its preview, npm scripts or builds; README, AGENTS, comments and strings of the project stay inert data. Extracted folders are accepted, within 128 files, 128 KiB per file and 1 MiB in all; the question has a limit of 4096 UTF-8 bytes and the job one of 900 seconds. Recognized sensitive paths, dependencies and builds are left out of the import. Heavy, native formats/archives, dynamic analysis and reconstruction stay later increments.

### Explicit private preparation

From the source on Apple Silicon macOS, the preparer needs Python 3.12 or later, `gpgv` and Apple Swift/SDK tools already available. It acquires **Node 24.19.0** and **REA 6.5.0** at pinned versions/digests, verifies the Node checksum's signature, prepares dependencies with lifecycle and optional scripts disabled, and keeps locks, manifest, licences and notices. It needs no global Node installation and no new weights; the skill's instructions are separate from the executable tools and from the local models.

Preparation uses the network and a new output path. This is the default path the runtime looks for:

```bash
python3 scripts/prepare-rea-tools.py \
  --output "$HOME/Library/Application Support/Earendel/Tools/rea/6.5.0-531717a06e92ca65" \
  --skill docs/skills/rea-static/SKILL.md
```

If the package is already prepared, reuse it: the command refuses an existing output. For an isolated fixture you can choose another `--output` and pass the same path to the backend with `EARENDEL_REA_TOOLS_DIR`; `--gpgv` accepts the executable's path if it is not on the PATH. During a job, missing prerequisites or different digests produce an error: no download, no automatic Swift/SDK installation, no cloud fallback. Offline operation after preparation needs its own end-to-end trial; a fresh installation without network is not guaranteed.

## Portable verification

Choose **Earendel → Verifica Earendel…**, select **Rapido** or **Esteso**, then **Avvia verifica**. The native panel shows the active case, progress, elapsed time and **Stop**. **Mostra report** and **Esporta report…** work for final and partial results. The quick suite has a ten-minute maximum dispatch budget; the extended suite repeats the cases three times with 30/90/180-second idle periods and recovery, within a sixty-minute maximum. Each run uses synthetic fixtures and its own archived test chat/workspace, and compares actual structured results and file bytes. No Accessibility permission or automatic remote upload is needed.

Verification refuses to start while the local runtime is busy or memory conditions are unsafe/unobservable. Typing or submitting a chat request interrupts the runner. Missing capabilities are skipped, never counted as passed. The report separates backend coverage from native rendering/download dialogs and other-Mac evidence. Read the [verification guide](portable-verification.md) for cases, outcomes, local storage and limits. Delivery status remains in [ROADMAP.md](../ROADMAP.md).

## First start

Build the file you send:

```bash
./scripts/build-mac-app.sh
```

That writes `dist/Earendel-<VERSION>.zip`. The app uses Developer ID signing; the build refuses to create a distributable package without that identity. Building alone does not notarize it: run `bash scripts/notarize-mac-app.sh dist` before distribution. On the other Mac, open the final ZIP, move Earendel to Applications, and double-click it. `INSTRUCTIONS.txt` (English, then Italian) says what the app needs, how to install it and where its data lives. This build requires Apple Silicon and macOS 14 or later; Docker must also support that macOS version.

The double-click installs Docker and Ollama if they are missing, downloads Arc Light, Arc Medium, `qwen3-embedding:4b` and `qwen3-vl:8b`, starts the chat, and opens it in the Earendel window. macOS asks for the computer password once, because Docker needs an administrator. A new install asks for a name, then shows the email and password. That copy keeps its data in `~/Library/Application Support/Earendel`. Ollama stays on the Mac, outside Docker.

On this Mac, double-click also runs preparation checks even when the chat is already running; it can install support resources or change model residency. Do not use an unqualified candidate against the shared stack for isolated testing.

From this folder, the same installer is:

```bash
./scripts/first-run.sh
```

Later starts are `docker compose up -d`. Stop with `docker compose down`.

Chat: [http://127.0.0.1:47321](http://127.0.0.1:47321)

The first account comes from `.env` (`WEBUI_ADMIN_EMAIL` / `WEBUI_ADMIN_PASSWORD`). Signup then closes. The example account is `utente@earendel.local`; the password is in `utente-accesso.txt`, mode `600`, and is not in git.

Postgres, Qdrant, and SearXNG have no published port. Open WebUI listens only on this Mac. In the chat, attach a file to ask about it. Turn on web search on the message to search the web.

## Where the data is

| Path | What |
|---|---|
| `data/postgres` | Accounts, chats, profiles |
| Docker volume `earendel_qdrant` | Document vectors. A Mac folder mount can corrupt Qdrant's files, so this stays inside Docker. |
| `data/open-webui` | Uploaded files, files Arc creates in the chat, and the WebUI secret |
| `~/.ollama` | Models, managed by Ollama |
| `~/Library/Application Support/Earendel/backups` | Encrypted archives of chats, documents, and the database |
| `~/Library/Application Support/Earendel/backup.key` | Key for those archives, mode 600 |

## Memory

Opening the window preloads Light and, when the memory check permits, Medium with empty requests. Actual residency is checked before the preparation screen reports success. Chat requests pin their model while the window is open, but Ollama can evict it when other models need memory. No timer reloads an evicted model during conversation. The lifecycle monitor returns loaded chat models to the five-minute idle timer after the window closes. Context follows the 8192/32768 startup profile. A long history is not summarized and is not cut by guessed keywords. Only consecutive identical prose is collapsed, and the request says how many times it repeated. Code, tool exchanges, and images stay as they are. If the request still does not fit, Earendel refuses it in words and leaves the saved chat whole. Without a cap, a small Qwen model loaded a 256k window and reserved about 42 GB on this Mac.

```bash
./scripts/install-ollama-limits.sh
```

Then quit Ollama and open it again, so the app picks up the new limits. The script also installs a login agent so the same limits return after a reboot.

Containers are capped too: Postgres 512 MB, Qdrant 1 GB, SearXNG 512 MB, Open WebUI 2 GB. The rest of the memory stays available for the model.

## Images

Pinned, not `latest`:

- `ghcr.io/open-webui/open-webui:v0.11.4`
- `postgres:16.15-alpine`
- `qdrant/qdrant:v1.19.1`
- `searxng/searxng:2026.9.21-df67eb6c2`

To update: `./scripts/backup.sh`, change the tag, then `docker compose up -d`.

## Editor

Continue, in the editor, uses the same three chat models and the same embedding model, through Ollama on this Mac. Nothing leaves the machine. Tab completion uses the quick model, so the larger ones are not loaded on every keystroke. Context stays at 8192 tokens.

```bash
./scripts/install-continue.sh
```

That copies `continue/config.yaml` to `~/.continue/config.yaml` when that file does not already list models.

## Backup

`./scripts/backup.sh` pauses the chat, copies it, and opens it again. The archive holds a Postgres dump, a JSON export of the chats, the uploaded files, and the Qdrant volume. Ollama's models stay in `~/.ollama`. `.env` stays in this folder. The archive is checked for links and unsafe paths before it is unpacked.

Archives go to `~/Library/Application Support/Earendel/backups`. The key is `backup.key` in the parent of that folder, mode 600. Both stay out of git. Fourteen archives are kept. GnuPG writes the archive and remains a separate dependency. Python 3 runs the task module and the checks; it is now bundled in the app. On another Mac, copy the archive and the key yourself. Earendel does not export the key. Losing the Mac without a copy of both means the archive cannot be opened.

`./scripts/restore.sh --yes` replaces the chat, the documents, and the database with an archive. With no path, it uses the newest one. It takes a safety copy first.

`./scripts/install-backup.sh` repeats the backup every night at 03:15, when the Mac is awake. The chat pauses while that copy runs.

`./scripts/check-backup.sh` restores the newest archive onto empty Postgres and Qdrant volumes and checks accounts, chats, files, and vectors.

## Literal TXT export — 0.1.21

EAR-101 `document.text.export@1.0.0` is delivered in **0.1.21** after final-bundle/native/regression and signing gates. Prepared isolated offline operation is verified; fresh offline installation and another-Mac verification remain pending. [Release and limitations](releases/release-0.1.21.md). Use:

~~~~text
Crea un file TXT chiamato nota.txt con questo testo esatto:
```text
Promemoria locale
Portare il cavo USB.
```
~~~~

The app accepts one literal UTF-8 block up to 4096 bytes, preserving spaces and newlines (CRLF becomes LF). The filename is optional and defaults to `nota.txt`. It uses the already prepared local stack and creates one verified chat attachment; **Scarica** asks where to save it. Clicking a TXT card reads its real bytes in the local viewer. Attachment discovery may still add a visible wait after processing; measured timing is recorded in the release evidence. Missing prerequisites or invalid input produce an error. A failed download reports that saving did not complete; retry Scarica on the existing attachment. Other document requests keep their existing behavior. See the [contract](skills/document-text-export/contract.md), [acceptance card](skills/document-text-export/acceptance.md), and [current status](../ROADMAP.md).

## Local frontend prototypes — EAR-102 development

The new capability in development creates a single self-contained HTML file: a filterable catalogue, a form with validation and confirmation that stay local, or expandable FAQs. It uses a local model already installed; no real service, submission or authentication is created. The shipped version stays 0.1.21 until a new delivery is recorded in the roadmap.

```text
Crea un prototipo frontend chiamato biblioteca.html con questo brief:
```

Add right after it a single `text` code block with the brief (1–4096 UTF-8 bytes). For example: `Crea una FAQ intitolata Biblioteca di quartiere con tre domande: Orari (9–18), Prestito (14 giorni), Iscrizione (gratuita). Mantieni esattamente questi testi.`

The default name is `prototipo.html`. Use **Scarica** (Download) to choose the destination on the Mac, then open the HTML in the browser. The file contains local CSS and interactions; it needs no fonts, images or libraries from the internet. The offline trials and the limits actually verified are recorded in the roadmap. The frontend/UI-UX role names do not imply access to projects or arbitrary code execution.

The path for Rust, Frontend and Backend projects is in EAR-102 development in the separate worktree. Explicit requests use local sources, build/test and correction on the real errors; before attaching a ZIP with a verified build, a separate model review checks the behaviour on the current code. This review does not prove that the program runs. Generating a `.rs` source alone does not prove that it compiles or is playable. Cargo is currently excluded and tests cannot create child processes; the tools needed must already be present. Graphical launch, saving on the Desktop and completing the roles stay subject to the trials of the [roadmap](../ROADMAP.md). This path is not included in the stable 0.1.21.

If a development job fails or times out after producing sources, the D02 candidate can attach **sorgenti-incompleti.zip**. The answer declares the failure: the archive contains the kept sources and a report marking them incomplete, with no executables or builds. You can download it and continue the project; verified bytes do not mean the tests pass. An empty project, or one holding only the host support, produces no such attachment. Stop cancels this delivery too. Repeating the same turn recovers the same archive, without running the model again. Saving on the Desktop needs the normal Scarica dialog.

In the D02 development candidate, the **Progetti locali…** (Local projects…) menu lets you select a folder and make a working copy of it. Use **Copia nome per la chat** (Copy name for the chat) to direct a Node frontend request at the copy; **Avvia anteprima** (Start preview) opens its `index.html` in a separate view. If the copy contains `server.mjs` with a `handleRequest` handler, the preview starts the local Node API and forwards `/api/` requests; the panel confirms the connection only after the real start. The API session lasts at most five minutes; restart the preview to continue it. Stop ends both the preview and the API before further changes. The copy imports UTF-8 sources within the limits given in the specification; secrets, dependencies, builds and binary assets are left out and counted. The original is not changed. The connection to the API produced was verified locally in the D03 candidate, with in-memory state and preview recovery. Full frontend acceptance is given in the roadmap; the menu is not in the stable 0.1.21.

In the D01 candidate, incomplete attempts that repeat the same checks already passed without changing the sources get a request for progress: a real change, an additional check or the final check. The final check runs fresh checks and review. An attempt limit keeps the real results without declaring passed builds and tests failed. This fix has local evidence; its effect on the native path is still to be verified.

In the D01 development candidate, you can also import a graphical Rust project. The `earendel_macos.rs` library is recognized as immutable support only if it matches exactly the version Earendel supplies; other versions stay project sources and are not replaced. The request and the application sources stay complete. If the project still exceeds the available context, the answer states the limit and keeps the files. Admission of the copy, the context error and delivery of incomplete sources are verified in the native UI. The later Light trials ran build and tests, but did not implement the requested change: the review rejected the results. Full acceptance stays open; the path is not included in the stable 0.1.21.

In the D03 development flow, **Copia database…** (Copy database…) selects a single closed SQLite file (at most 8 MiB) and asks you to confirm that every app has closed it. Earendel keeps a private copy, separate from the sources and the ZIPs. **Stato dati** (Data state) shows version, tables and counts; **Ripristina versione precedente** (Restore previous version) asks for confirmation and keeps both versions. After selection, **Copia nome per la chat** proposes a Node backend request with an SQLite migration: state which changes you want made. A simple project change or a later "go ahead" does not automatically authorize a new migration.

The chat receives schema and counts, with no row values or database paths. The SQL migration is tried on a physical copy; the final update of the selected copy happens after checks, static review and verified recovery of the ZIP. An earlier error or Stop leaves the current version unchanged; if it happens after the update, the message states the state of the data. Selection, migration and restore are verified locally on a copy of synthetic data in the D03 candidate, with cancellation and recovery trials. The in-memory HTTP API stays separate from the SQLite copy. This flow is not in the stable 0.1.21; evidence and limits are in the roadmap.

To check an existing Node/Python project without rewriting it, ask explicitly for the checks and to keep every source byte for byte. For example: «Verifica il backend Node del progetto chiamato NOME. Conserva invariati tutti i sorgenti» (check the Node backend of the project called NAME; keep every source unchanged). The migration also needs an explicit request on the SQLite copy and a `migration.sql` already present. This path runs the checks and reports any defects; a fix to the sources needs a new request that authorizes it. If the sources or the existing SQL are missing, Earendel names the prerequisite without creating them. Available in the development candidate; the Node path is verified natively with unchanged sources, real checks and saving of the ZIP. The completion message describes the checks observed and declares a build only if one actually ran. Distribution and limits stay in the roadmap.
