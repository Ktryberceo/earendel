# Earendel

Development starts at **[ROADMAP.md](ROADMAP.md)**: the only source for priorities, active task, delivered baseline and session handoff. [AGENTS.md](AGENTS.md) defines working rules.

Product direction: a dependable local workshop for everyday, technical and creative work that remains useful when internet is unavailable. This is a development objective, not a claim that every planned capability or a fresh offline installation is supported today. See [product purpose and roadmap](ROADMAP.md#product-purpose--autonomy-when-the-network-disappears).

Local chat on one Mac. The assistant is Arc. Ollama runs on the Mac, outside Docker, so it can use the GPU. Postgres, Qdrant, Open WebUI, and SearXNG run in Docker.

This copy runs on a MacBook Pro with an M2 Max and 64 GB of memory. What you keep when you move machines is `data/` and the Docker volume `earendel_qdrant`, not the inference runtime.

Versioning is local git. There is no GitHub remote. The source version is in `VERSION`; the distributed baseline is recorded only in ROADMAP.md.

## EAR-102 candidate preparation

The source version0.1.24 is undergoing continued qualification after the clean installation pilot0.1.23, not yet a delivered update; distributed0.1.21 remains current. The protected0.1.22 candidate remains byte-for-byte preserved. The candidate includes the bounded developer workspace/source/build/artifact, frontend/API and copied-SQLite workflows already verified locally. Python is bundled; Rust/Cargo with Apple tools and Node are separate prerequisites for the corresponding developer projects. Generated-program defects and timeouts remain declared, not a universal correctness guarantee. Docker-isolated portable tests and ZIP preparation do not prove the native app flow: final Mac UI/use and post-use integrity gates remain separate For the explicitly authorized clean pilot, manual replacement in Applications follows verified backup/reset and live-monitor coordination; this is qualification, not stable delivery. [Candidate contract](docs/planning/ear-102-r01-candidate-contract.md).

## Analisi statica REA — sperimentale

La capacità `rea.static.feature/1.0.0` è implementata nel sorgente e provata in un ambiente DEV isolato: analizza staticamente una caratteristica di una piccola cartella JavaScript/Electron importata e prepara un rapporto esportabile. Non è ancora distribuita nella stabile **0.1.21**; il candidato privato **0.1.22** resta invariato.

La qualifica Light/Medium è aperta perché alcune spiegazioni contengono ancora errori di significato o conclusioni oltre le fonti citate. Gli intervalli sono scelti dal modello e materializzati dai byte originali: l’host non corregge il testo e l’integrità del rapporto non ne garantisce la correttezza. Il difetto di cronologia dopo input rifiutato è corretto e verificato localmente; Stop, prima ripresa, Cancel/Save e riapertura hanno prove operative separate. Il percorso REA usa `presence_penalty:0` senza modificare i parametri degli altri flussi. Il [dossier I01](docs/validation/ear-104/i01/implementation-validation.md) conserva campagne e limiti, la [roadmap](ROADMAP.md) è la fonte dello stato corrente e il [contratto](docs/planning/ear-104-static-contract.md) definisce i criteri. L’utente ha autorizzato la qualifica di una versione core sui tre modelli con REA dichiarata sperimentale; i difetti delle spiegazioni restano aperti in EAR-104-I02 e non sono PASS. La consegna resta subordinata ai gate del pacchetto EAR-104-R01.

Con strumenti e modelli già preparati:

1. Apri **Earendel → Progetti locali… → Importa cartella…** e seleziona una cartella sorgente sintetica o che sei autorizzato ad analizzare. Earendel crea una copia; conserva l’originale.
2. Seleziona la copia e premi **Analizza staticamente…**. Descrivi una sola caratteristica nel campo domanda, poi premi **Copia richiesta**.
3. Incolla la richiesta nella chat **Arc Light** o **Arc Medium** e inviala. La forma è `Analizza staticamente il progetto progetto-<id>: <domanda>`; usa l’identificativo copiato dal pannello.
4. La chat mostra le fasi del lavoro. **Stop** annulla la richiesta; una chiusura dei processi non confermata impedisce di iniziare un’altra analisi.
5. Se il rapporto viene verificato e allegato, usa **Scarica** per scegliere dove salvare `analisi-rea-<job_id>.zip`. L’archivio contiene `rapporto.md`, manifest, record Evidence e soli estratti citati. Il rapporto distingue osservazioni del codice, inferenze e incognite; non certifica il comportamento dell’app eseguita. Una caratteristica non individuata produce un esito esplicitamente parziale.

L’azione nel pannello prepara soltanto il testo da inviare. L’analisi non avvia il target, la sua anteprima, script npm o build; README, AGENTS, commenti e stringhe del progetto restano dati inerti. Sono ammesse cartelle estratte, entro 128 file, 128 KiB per file e 1 MiB complessivo; la domanda ha un limite di 4096 byte UTF-8 e il job di 900 secondi. I percorsi sensibili riconosciuti, dipendenze e build sono esclusi dall’importazione. Heavy, formati nativi/archivi, analisi dinamica e ricostruzione restano incrementi successivi.

### Preparazione privata esplicita

Dal sorgente su macOS Apple Silicon, il preparatore richiede Python 3.12 o successivo, `gpgv` e strumenti Apple Swift/SDK già disponibili. Acquisisce **Node 24.19.0** e **REA 6.5.0** con versioni/digest fissati, verifica la firma del checksum Node, prepara dipendenze con lifecycle script e optional disabilitati e conserva lock, manifest, licenze e notices. Non richiede un’installazione Node globale né nuovi pesi; le istruzioni della skill sono separate dagli strumenti eseguibili e dai modelli locali.

La preparazione usa la rete e un percorso di output nuovo. Questo è il percorso predefinito cercato dal runtime:

```bash
python3 scripts/prepare-rea-tools.py \
  --output "$HOME/Library/Application Support/Earendel/Tools/rea/6.5.0-531717a06e92ca65" \
  --skill docs/skills/rea-static/SKILL.md
```

Se il pacchetto è già preparato, riusalo: il comando rifiuta un output esistente. Per una fixture isolata si può scegliere un altro `--output` e passare lo stesso percorso al backend con `EARENDEL_REA_TOOLS_DIR`; `--gpgv` accetta il percorso dell’eseguibile se non è nel PATH. Durante un job, prerequisiti mancanti o digest diversi producono un errore: nessun download, installazione automatica di Swift/SDK o fallback cloud. Il funzionamento offline dopo preparazione richiede la propria prova end-to-end; un’installazione fresca senza rete non è garantita.

## First-launch delivery, 0.1.13

The native preparation screen uses the Earendel Night/Ice palette and five explicit phases. Download percentages and transfer rates come from actual bytes; unknown-duration work uses an animated indicator and elapsed time. Technical output is expandable. Failed setup automatically exports a redacted diagnostic ZIP to Downloads (with a private Application Support fallback), with Retry and Show report actions. Diagnostics stay local and are never transmitted automatically. The binary-plist DMG mounting failure reported on the receiving Mac is fixed and the downloaded installer is retained on mount failure.

The Apple Silicon app includes a pinned, signed CPython 3.12.14 runtime from [Astral python-build-standalone](https://github.com/astral-sh/python-build-standalone/releases/tag/20260901), including its licenses. The receiving Mac does not need Python, Homebrew, Xcode, or this repository. The archive is checked against a pinned SHA-256 before packaging.

Setup checks and downloads Light, Medium, embedding and vision on every launch, including when the local services already respond. The four current weights total approximately 33 GB, excluding Docker images and data. Heavy is optional: **Arc Heavy** beside the chat model selector always shows its observed availability and opens the optional download panel. **Earendel → Scarica Arc Heavy…** opens the same panel. Installed and ready in memory are distinct; an unavailable inventory is explicitly unverified. The panel uses the Ollama manifest size plus an explicit 5 GB Earendel disk margin, real per-part progress, interruption and retry. A process lock prevents duplicate Earendel pulls; interrupted partial files stay with Ollama. If size cannot be verified, no download starts. Inventory refreshes every three seconds while visible; completed installation does not select or load Heavy. Choose **Apri chat Heavy** explicitly to open a new Heavy chat. It is not preloaded by installation. Existing model files are reused. [Heavy availability and recovery details](docs/heavy-discovery.md).

The preparation window distinguishes downloading, loading into memory, readiness and failure, with a retry button. Light and Medium are preloaded before chat on Macs with at least 64 GiB RAM and an estimated 34 GiB reusable for models; actual Ollama residency is checked before reporting both ready. Otherwise Light is kept ready and Medium loads when chosen. Below 32 GiB RAM, setup requests an 8192-token context and one model slot; otherwise 32768 tokens and two slots. These are conservative policies, not performance certification on every Mac. Ollama may evict a model for an image, Heavy, or other applications. No background timer reloads it during chat; the next explicit request can load it. An already running Ollama retains its startup limits until restarted.

The app finishes setup before exposing the chat and reports failed configuration. Closing the window terminates the setup process group; completed components and Ollama's partial model downloads remain reusable. Docker authorization or installation already in progress may still require attention in macOS. Docker terms are accepted by the recipient in Docker's own window.

Exact-calculation results update both saved content and the structured output displayed by the native window. The filter no longer prefills the answer while model tokens are still arriving. Calculations bypass web search, memory retrieval and tools; provider shutdown precedes the final saved and visible result. Titles use the question without an additional model generation. Automatic follow-up suggestions, tags and background memory review are disabled so they cannot occupy Ollama after the visible answer. Existing memories remain stored and readable; chat history is unchanged. Release evidence and remaining second-Mac checks are in [the delivery record](docs/release-0.1.13.md).

Next task and scope: [ROADMAP.md](ROADMAP.md). Supporting technical requirements: [Reliability specification](docs/reliability-plan.md). Runtime diagnostics and first-action PDF verification are implemented; current delivery evidence is linked from the roadmap. Updates remain manual ZIP replacement.

## File attachments in 0.1.20

Explicit document content can mention PDF, CSV or JSON without changing the requested output format. Valid Markdown attachments are accepted even when the runtime has no MIME entry for the extension. The app verifies the actual attachment before reporting success; **Scarica** opens a destination chooser, and saving to the Mac remains your explicit action. [Measured results and release limits](docs/release-0.1.20.md).

## Progressi dei progetti — incremento R01 in qualifica

Il nuovo incremento sorgente distingue generazione, build/test, review statica e verifica degli artefatti. Mostra tentativo, verifiche totali riuscite/fallite, tempo trascorso e quanto tempo è passato dall'ultimo dato ricevuto dal modello. Il tempo che scorre e i byte ricevuti non certificano un risultato utile. Stop conserva una ricevuta compatta dei progressi osservati; la telemetria non registra codice o contenuti della chat. Questa correzione non è ancora nell'app0.1.23 installata per il pilot: prove native e qualifica della nuova build restano aperte, insieme al timeout segnalato nella prima ripresa Medium.

## Portable verification

Choose **Earendel → Verifica Earendel…**, select **Rapido** or **Esteso**, then **Avvia verifica**. The native panel shows the active case, progress, elapsed time and **Stop**. **Mostra report** and **Esporta report…** work for final and partial results. The quick suite has a ten-minute maximum dispatch budget; the extended suite repeats the cases three times with 30/90/180-second idle periods and recovery, within a sixty-minute maximum. Each run uses synthetic fixtures and its own archived test chat/workspace, and compares actual structured results and file bytes. No Accessibility permission or automatic remote upload is needed.

Verification refuses to start while the local runtime is busy or memory conditions are unsafe/unobservable. Typing or submitting a chat request interrupts the runner. Missing capabilities are skipped, never counted as passed. The report separates backend coverage from native rendering/download dialogs and other-Mac evidence. Read the [verification guide](docs/portable-verification.md) for cases, outcomes, local storage and limits. Delivery status remains in [ROADMAP.md](ROADMAP.md).

## Earendel identity

Earendel's final logo is the **asymmetric wave**, with a lowercase `earendel` wordmark and a Night/Ice/Paper palette. The [final identity kit](assets/brand/final/README.md), revision `final-1`, contains SVG masters, transparent PNGs, one-color alternatives, app-icon artwork and usage guidance. The [initial pre-beta kit](assets/brand/pre-beta/README.md) records the earlier app integration. The final kit is delivered separately; `packaging/brand/` has not been regenerated from it yet. Formray's company identity remains distinct from Earendel's product identity.

## Historical behavior in 0.1.9

The chat models are Arc Light (`qwen3.5:9b`), Arc Medium (`qwen3.8:27b`), and Arc Heavy (`qwen3.6:35b-coding`). `qwen3.5:4b` is not in the menu. Arc Light answers without a thinking trace, so a short reply stays quick. Medium and Heavy keep the trace: on Light, `(8 + 14) * 5 / 2` came back wrong, and the same question was `55` only after the trace. An attached document is read as the extracted text. The sample PDF answered `48291`. A request that still does not fit is refused in words. The saved chat is not cut.

## What 0.1.7 does

The window talks to a module on this Mac, at [http://127.0.0.1:47321](http://127.0.0.1:47321). Port 3000 stays free. The module talks to the local chat. It recalls the model until the reply has a visible answer and no tool call left open. A stop inside the thought, or after a tool with nothing shown yet, is not the end of the turn. Wording is not treated as proof that a tool succeeded. Stop cancels the recall on this Mac as well as the chat task. Each step is written to `~/Library/Application Support/Earendel/task-loop.log`. The page does not click Continue while the module is running.

Inference, embeddings, documents, and chat history stay on this Mac. Web search is different: SearXNG runs locally and has no API key, but the query itself is sent to external search engines.

## What 0.1.6 does

One admin can sign in and keep that history across a restart. The chat models are `qwen3.5:4b` (quick), `qwen3.8:27b` (everyday), and `qwen3.6:35b-coding` (code). The quick one opens by itself. A file attached in the chat is embedded with `qwen3-embedding:4b` into Qdrant. Web search runs through SearXNG on this Mac, with no external API key. Chats, documents, and the database can be backed up and restored on this Mac. Double-click opens an Earendel window. The window is the chat. It signs in with the account stored on this Mac and keeps that session. The menu switches the interface between English and Italiano; Arc answers in the language you write. The three suggestions under the greeting follow that language. Backup, in the menu, copies the chat on this Mac. An attached photo is read by `qwen3-vl:8b` on this Mac, then the selected chat model answers. The vision model is not in the menu. Arc can remember a few things in Postgres. For an explicit file request, Earendel verifies the created attachment and its download before confirming success. If verification fails after bounded recovery, it shows an error. Scarica asks where to save it; creation in chat does not automatically save to Desktop. Opening a PDF only shows it. Text, Markdown, PDF, Word, spreadsheets, CSV, HTML, code, and JSON all work that way.

## First start

Build the file you send:

```bash
./scripts/build-mac-app.sh
```

That writes `dist/Earendel-<VERSION>.zip`. The app uses Developer ID signing; the build refuses to create a distributable package without that identity. Building alone does not notarize it: run `bash scripts/notarize-mac-app.sh dist` before distribution. On the other Mac, open the final ZIP, move Earendel to Applications, and double-click it. `ISTRUZIONI.txt` contains the first test in Italian. This build requires Apple Silicon and macOS 14 or later; Docker must also support that macOS version.

The double-click installs Docker and Ollama if they are missing, downloads Arc Light, Arc Medium, `qwen3-embedding:4b` and `qwen3-vl:8b`, starts the chat, and opens it in the Earendel window. macOS asks for the computer password once, because Docker needs an administrator. A new install asks for a name, then shows the email and password. That copy keeps its data in `~/Library/Application Support/Earendel`. Ollama stays on the Mac, outside Docker.

On this Mac, double-click also runs preparation checks even when the chat is already running; it can install support resources or change model residency. Do not use an unqualified candidate against the shared stack for isolated testing.

From this folder, the same installer is:

```bash
./scripts/first-run.sh
```

Later starts are `docker compose up -d`. Stop with `docker compose down`.

Chat: [http://127.0.0.1:47321](http://127.0.0.1:47321)

The first account comes from `.env` (`WEBUI_ADMIN_EMAIL` / `WEBUI_ADMIN_PASSWORD`). Signup then closes. Utente's account is `utente@earendel.local`; the password is in `utente-accesso.txt`, mode `600`, and is not in git.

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

## Not in this version

The [creative capability plan](docs/creative-capabilities.md) defines eight future capabilities in delivery order, from editing existing materials to generating new scenes, with shared infrastructure and compatibility checks when replacing Arc's chat models.

Video creation is planned in two stages: local editing and animation of existing photos/clips with text and music, then optional generation of new scenes with a dedicated video model. Editing does not require a generative video model. A 24 September 2026 audit found FFmpeg and `rsvg-convert` already on this Mac, and found no media project in the running chat. See the [capability audit](docs/capability-audit.md), the [video capability design](docs/video-capabilities.md) and the [roadmap](ROADMAP.md). These documents do not enable video creation in Arc.

Jev (TypeSafe, September 2026) is a cloud classifier. Revisit it only if a short piece of text is allowed to leave the machine.

Remote access comes in a later version.

### Diagnostica runtime locale

Disponibile nella **0.1.20**: diagnostica EAR-002 e profili rapido/esteso **Verifica Earendel**. L’esteso ripete i casi tre volte, osserva inattività/ripresa e produce tempi e campioni confrontabili per caso/modello, entro un budget massimo di 60 minuti senza riempirlo artificialmente. Controlli backend con fixture sintetiche, Stop e report locale anche parziale; chat, PDF alla prima richiesta e download verificati separatamente nel pacchetto finale. Apertura e anteprima verificate localmente senza ridimensionamento; la precedente anomalia sporadica non è dichiarata risolta e la verifica su un altro Mac resta separata. Prove: [release 0.1.20](docs/release-0.1.20.md), [ROADMAP.md](ROADMAP.md).

Dal menu **Earendel → Esporta diagnostica runtime (24 ore)…** scegli dove salvare un archivio ZIP, anche durante una richiesta o quando la chat non è disponibile. Annullare la finestra non crea file. Il salvataggio riuscito è confermato dall'app; in caso di errore scegli una cartella scrivibile e riprova.

L'archivio contiene eventi JSON/CSV, richieste correlate e un riepilogo leggibile. Conserva al massimo 24 ore e 4 MiB di eventi locali; la rotazione può rendere parziali le richieste. Non include prompt, risposte, documenti, percorsi personali, account, credenziali o vecchi log. Non viene inviato automaticamente. I file esportati sono tuoi e restano finché non li rimuovi.

Disponibilità di Ollama, modello scaricato/residente e risposta verificata sono osservazioni distinte. Il primo contenuto è misurato al polling del backend, non al rendering della finestra. Conteggi dei token, tempo di rendering e correttezza semantica generale non sono misurati. Esportare non esegue una suite di verifica. Dettagli: [diagnostica runtime](docs/runtime-diagnostics.md).

## Literal TXT export — 0.1.21

EAR-101 `document.text.export@1.0.0` is delivered in **0.1.21** after final-bundle/native/regression and signing gates. Prepared isolated offline operation is verified; fresh offline installation and another-Mac verification remain pending. [Release and limitations](docs/release-0.1.21.md). Use:

~~~~text
Crea un file TXT chiamato nota.txt con questo testo esatto:
```text
Promemoria locale
Portare il cavo USB.
```
~~~~

The app accepts one literal UTF-8 block up to 4096 bytes, preserving spaces and newlines (CRLF becomes LF). The filename is optional and defaults to `nota.txt`. It uses the already prepared local stack and creates one verified chat attachment; **Scarica** asks where to save it. Clicking a TXT card reads its real bytes in the local viewer. Attachment discovery may still add a visible wait after processing; measured timing is recorded in the release evidence. Missing prerequisites or invalid input produce an error. A failed download reports that saving did not complete; retry Scarica on the existing attachment. Other document requests keep their existing behavior. See the [contract](docs/skills/document-text-export/contract.md), [acceptance card](docs/skills/document-text-export/acceptance.md), and [current status](ROADMAP.md).

## Prototipi frontend locali — sviluppo EAR-102

La nuova capacità in sviluppo crea un solo HTML autonomo: catalogo filtrabile, modulo con validazione e conferma soltanto locali, oppure FAQ espandibili. Usa un modello locale già installato; nessun servizio, invio o autenticazione reale viene creato. La versione distribuita resta 0.1.21 finché una nuova consegna non è registrata nella roadmap.

```text
Crea un prototipo frontend chiamato biblioteca.html con questo brief:
```

Aggiungi subito dopo un solo blocco di codice `text` con il brief (1–4096 byte UTF-8). Per esempio: `Crea una FAQ intitolata Biblioteca di quartiere con tre domande: Orari (9–18), Prestito (14 giorni), Iscrizione (gratuita). Mantieni esattamente questi testi.`

Il nome predefinito è `prototipo.html`. Usa **Scarica** per scegliere la destinazione sul Mac, poi apri l'HTML nel browser. Il file contiene CSS e interazioni locali; non richiede font, immagini o librerie da internet. Le prove offline e i limiti effettivamente verificati sono registrati nella roadmap. I nomi di ruolo frontend/UI-UX non implicano accesso ai progetti o esecuzione arbitraria di codice.

Il percorso per progetti Rust, Frontend e Backend è in sviluppo EAR-102 nel worktree separato. Le richieste esplicite usano sorgenti locali, build/test e correzione sugli errori reali; prima di allegare un ZIP con build verificata, una revisione separata del modello controlla il comportamento sul codice corrente. Questa revisione non prova l'esecuzione del programma. La generazione di un sorgente `.rs` da sola non prova che sia compilato o giocabile. Cargo è attualmente escluso e i test non possono creare processi figli; gli strumenti necessari devono essere già presenti. Apertura grafica, salvataggio sulla Scrivania e completamento dei ruoli restano soggetti alle prove della [roadmap](ROADMAP.md). Questo percorso non è incluso nella distribuzione stabile 0.1.21.

Se un lavoro di sviluppo fallisce o scade dopo aver prodotto sorgenti, il candidato D02 può allegare **sorgenti-incompleti.zip**. La risposta dichiara il fallimento: l’archivio contiene i sorgenti conservati e un rapporto che li indica come incompleti, senza eseguibili o build. Puoi scaricarlo e continuare il progetto; i byte verificati non significano che i test passino. Un progetto vuoto o contenente soltanto il supporto host non produce questo allegato. Stop annulla anche questa consegna. Ripetere lo stesso turno recupera lo stesso archivio, senza rilanciare il modello. Il salvataggio sulla Scrivania richiede il normale dialogo Scarica.

Nel candidato di sviluppo D02, il menu **Progetti locali…** permette di selezionare una cartella e crearne una copia di lavoro. Usa **Copia nome per la chat** per indirizzare una richiesta frontend Node alla copia; **Avvia anteprima** apre il suo `index.html` in una vista separata. Se la copia contiene `server.mjs` con un handler `handleRequest`, l’anteprima avvia l’API Node locale e inoltra le richieste `/api/`; il pannello conferma il collegamento solo dopo l’avvio reale. La sessione API dura al massimo cinque minuti; riavvia l’anteprima per continuarla. Stop arresta sia l’anteprima sia l’API prima di ulteriori modifiche. La copia importa sorgenti UTF-8 entro i limiti indicati nella specifica; segreti, dipendenze, build e asset binari sono esclusi e conteggiati. L’originale non viene modificato. Il collegamento alla API prodotta è stato verificato localmente nel candidato D03, con stato in memoria e recupero dell’anteprima. L’accettazione completa del frontend è indicata nella roadmap; il menu non è presente nella stabile 0.1.21.

Nel candidato D01, i tentativi incompleti che ripetono gli stessi controlli già superati senza cambiare i sorgenti ricevono una richiesta di progresso: modifica reale, verifica aggiuntiva oppure verifica finale. La verifica finale esegue controlli freschi e review. Un limite dei tentativi conserva i risultati reali senza dichiarare falliti build e test superati. Questa correzione ha prove locali; efficacia nel percorso nativo ancora da verificare.

Nel candidato D01 in sviluppo, puoi importare anche un progetto grafico Rust. La libreria `earendel_macos.rs` viene riconosciuta come supporto immutabile solo se coincide esattamente con la versione fornita da Earendel; altre versioni restano sorgenti del progetto e non vengono sostituite. La richiesta e i sorgenti applicativi restano completi. Se il progetto supera ancora il contesto disponibile, la risposta indica il limite e conserva i file. Ammissione della copia, errore di contesto e consegna dei sorgenti incompleti sono verificati nella UI nativa. Le prove Light successive hanno eseguito build e test, ma non hanno implementato la modifica richiesta: la review ha rifiutato i risultati. L’accettazione completa resta aperta; il percorso non è incluso nella stabile 0.1.21.

Nel flusso D03 in sviluppo, **Copia database…** seleziona un solo file SQLite chiuso (massimo 8 MiB) e chiede conferma che tutte le app lo abbiano chiuso. Earendel conserva una copia privata, separata dai sorgenti e dagli ZIP. **Stato dati** mostra versione, tabelle e conteggi; **Ripristina versione precedente** richiede conferma e conserva entrambe le versioni. Dopo la selezione, **Copia nome per la chat** propone una richiesta backend Node con migrazione SQLite: specifica quali modifiche vuoi eseguire. Una semplice modifica del progetto o un successivo “procedi” non autorizzano automaticamente una nuova migrazione.

La chat riceve schema e conteggi, senza valori delle righe o percorsi del database. La migrazione SQL viene provata su una copia fisica; l’aggiornamento finale della copia selezionata avviene dopo controlli, review statica e recupero verificato dello ZIP. Un errore o Stop precedente lascia la versione corrente invariata; se avviene dopo l’aggiornamento, il messaggio dichiara lo stato dei dati. Selezione, migrazione e ripristino sono verificati localmente su una copia di dati sintetici nel candidato D03, con prove di annullamento e recupero. La API HTTP in memoria resta separata dalla copia SQLite. Questo flusso non è nella stabile 0.1.21; evidenze e limiti sono nella roadmap.

Per verificare un progetto Node/Python esistente senza riscriverlo, chiedi esplicitamente i controlli e di conservare tutti i sorgenti byte per byte. Per esempio: «Verifica il backend Node del progetto chiamato NOME. Conserva invariati tutti i sorgenti». La migrazione richiede anche una richiesta esplicita sulla copia SQLite e un `migration.sql` già presente. Questo percorso esegue i controlli e riporta gli eventuali difetti; una correzione dei sorgenti richiede una nuova richiesta che la autorizzi. Se mancano i sorgenti o l’SQL esistente, Earendel indica il prerequisito senza crearli. Disponibile nel candidato di sviluppo; il percorso Node è verificato nativamente con sorgenti invariati, controlli reali e salvataggio dello ZIP. Il messaggio di completamento descrive i controlli osservati e dichiara una build solo se è stata effettivamente eseguita. Distribuzione e limiti restano nella roadmap.
