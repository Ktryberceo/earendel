# Subentro su Earendel — stato verificato al 16 ottobre 2026

## Incarico

Riprendi il progetto Earendel dal lavoro esistente e porta avanti **EAR-104-R01**, senza ricominciare da zero. Prima comprendi il fallimento reale della prima prova developer sulla 0.1.24; poi applica soltanto la correzione giustificata dalle prove e verificane l’efficacia nell’app normale. L’obiettivo finale già autorizzato è una versione stabile aggiornata, realmente provabile con Arc Light, Medium e Heavy, con REA esplicitamente sperimentale. Non dichiarare riuscito un flusso perché passano i test software.

Parla italiano, sii diretto e concreto. L’utente ha perso fiducia dopo molti tentativi: servono risultati verificabili e aggiornamenti utili, senza promesse generiche, altre reinstallazioni alla cieca o richieste di riconfermare decisioni già prese. Questo è un subentro operativo nel task esistente, non un’autorizzazione a riscrivere tutto o cambiare modelli/framework.

## Ambiente e letture iniziali, in questo ordine

Lavora nel worktree **/Users/user/.codex/worktrees/ear-104-i01/earendel**, branch **codex/ear-104-r01**. Il nome della directory è storico: il task corrente è R01.

1. /Users/user/.codex/worktrees/ear-104-i01/earendel/ROADMAP.md — unica fonte di task, proprietario, autorizzazioni, baseline e prossima azione. Leggila prima di tutto.
2. /Users/user/.codex/worktrees/ear-104-i01/earendel/AGENTS.md — regole del progetto e di chiusura sessione.
3. /Users/user/.codex/worktrees/ear-104-i01/earendel/docs/validation/ear-104/r01-handoff-2026-10-16.md — sintesi tecnica del punto raggiunto.
4. /Users/user/.codex/worktrees/ear-104-i01/earendel/docs/validation/ear-104/r01-clean-pilot-2026-10-16.md — cronologia delle prove, reset, backup e failure. Le istruzioni di installazione nei paragrafi vecchi sono storiche: usa l’ultimo checkpoint.
5. /Users/user/.codex/worktrees/ear-104-i01/earendel/docs/planning/ear-104-r01-observability-increment.md — contratto della modifica già implementata nella0.1.24.
6. /Users/user/.codex/worktrees/ear-104-i01/earendel/docs/planning/ear-104-autonomous-loop.md — autorizzazioni e condizioni di arresto già accettate; applicale insieme alle successive eccezioni della roadmap.
7. /Users/user/.codex/worktrees/ear-104-i01/earendel/README.md e /Users/user/.codex/worktrees/ear-104-i01/earendel/CHANGELOG.md — prodotto e storico, senza usarli come backlog alternativo.

La primaria consultabile è **/Users/user/Repos/Formray/earendel**: contiene modifiche estranee da preservare. Non sostituirla con il worktree e non lavorare lì sul codice per errore. Entrambi i checkout contengono modifiche non committate e file untracked importanti: inventariali prima di scrivere; niente reset, checkout distruttivi, clean globale o ricostruzione dal solo HEAD.

## Coordinamento prima delle modifiche

Il precedente owner è Codex/sessione 01a13f98-5276-7a12-a0a4-3fc6b40c02e5. La preparazione del passaggio impone a quella chat attività soltanto readonly; controlla comunque processi, campagne e scritture prima di prendere il controllo. Registra in ROADMAP il tuo identificativo come nuovo owner dello stesso R01 soltanto quando inizi davvero a lavorare e non c’è un altro implementatore/inferenza attivo.

L’automazione Codex ID **earendel-qualifica-e-consegna-stabile** è stata disattivata il16ottobre2026 su richiesta esplicita dell’utente: **PAUSED verificato**, prompt e configurazione conservati in `/Users/user/.codex/automations/earendel-qualifica-e-consegna-stabile/automation.toml`. Non richiedere di disattivarla nuovamente; verifica soltanto che lo stato non sia cambiato e controlla eventuali attività già avviate prima del tuo subentro. Codex non prosegue autonomamente il task. Non riattivare o creare automazioni.

## Stato reale da cui ripartire

- Baseline distribuita: **0.1.21**. Nessuna0.1.22/23/24 è diventata la nuova stabile qualificata.
- **0.1.22 protetta**, SHA256 `de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83`. Secondo Mac: Quick 15/15 ed Extended 48/48 documentati, ma campagna chiusa per eccezione umana con gate nativi/release mancanti conservati. Non ripetere quei test senza motivo concreto e non completarli per deduzione.
- **EAR-104-I01 chiusa con riserve per decisione umana**, non per successo semantico. Tooling/cronologia implementati e provati nel proprio scope; spiegazioni REA Light non qualificate, Medium recente NOT RUN. Difetti conservati in EAR-104-I02, che resta follow-up e non task concorrente.
- Il candidato **0.1.24 è installato in /Applications/Earendel.app** per pilot, sostituito e aperto manualmente dall’utente. Tutti1722 file / 9 symlink corrispondevano allo ZIP finale; firma/staple/Gatekeeper validi. Il controllo della copia installata è avvenuto dopo l’apertura: non chiamarlo gate preavvio. Setup normale pronto in10,09 s riusando i4 modelli scaricati.
- 0.1.24 aggiunge progressi developer reali: fase, tentativo, check, byte ricevuti, tempo e ultimo dato; ricevuta Stop compatta. Non è una riparazione dimostrata della generazione o del timeout.932/932 test host e932/932 test nel bundle estratto fuori repo,4 regressioni Node, firma/notarizzazione/staple/Gatekeeper dopo suite risultano PASS. Sono prove software/pacchetto, non una qualifica funzionale.
- Lavoro precedente utile esiste: D01/D02/D03 avevano prove locali circoscritte di sorgenti/build/uso/modifica, frontend/backend e migrazione. Non cancellarle e non generalizzarle alla combinazione attuale di candidato/runtime/modelli. Leggi le evidenze collegate dalla roadmap quando pertinenti.

## Ultimo guasto: fatti e ipotesi separate

La prima richiesta developer umana su0.1.24, Arc Medium **qwen3.8:27b**, è finita **failed/correction_limit** dopo317873 ms, circa 5m18s:12 tentativi,2979 byte ricevuti, zero compilazioni e zero test avviati. La nuovaUI mostrava davvero tentativo/tempo/ultimo dato; ciò non ha prodotto un programma utilizzabile.

Leggi:
- /Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/observability-increment/human-job01-terminal-safe-evidence.json
- /Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/observability-increment/human-job01-host-reason-attribution.json
- /Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/observability-increment/human-job01-live-follow.jsonl

Tutti i 12 round riportano la ragione host **local_model_failed**. In **/Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/developer_jobs.py**, `generate_plan()` la solleva per HTTP iniziale non 200 oppure quando un frame contiene la chiave `error`. Le metriche si azzerano a ogni chiamata; tutti i 12 round hanno output e firstcontent già non zero. Questo esclude il primo ramo e indica il rifiuto di un frame successivo con `error` presente. Il valore non è stato acquisito: anche `error:null` o stringa vuota oggi falliscono. Non sappiamo ancora se sia un errore effettivo del provider o un’incompatibilità del parser. Non attribuirlo prematuramente a Ollama, qualità del modello o pesi.

La politica attuale ripete ValueError di generazione come se fossero correggibili, arrivando a12 tentativi prima del correction_limit. Verifica anche la veridicità del messaggio terminale: nessuna compilazione o test è stato eseguito in questo job. Non convertire un errore reale in successo.

Prima osservazione discriminante, soltanto dopo idle e controllo del proprietario: **una sola fixture sintetica seriale**, stesso modello/schema/opzioni/think del caso, senza eseguire azioni del piano. Conserva solo status HTTP, indice frame, classe del campo error (assente/null/stringa_vuota/stringa_non_vuota/altro), tipi/presenza dei campi strutturali, done boolean, contatori byte e risultato parser. Nessun testo errore/prompt/risposta, hash del contenuto o dato umano. Non ripetere l’input privato. Se non riproduce, conserva il limite e scegli il successivo dato minimo necessario; non lanciare una campagna identica a caso.

Una correzione deve seguire l’osservazione. Per null/vuoto serve un contratto esplicito e test RED dei casi accettati/rifiutati, mantenendo il resto del frame rigorosamente validato; un semplice controllo truthy non basta. Per errore reale serve identificarne una categoria utile e gestire correttamente fallimento/retry. Non cambiare contemporaneamente trasporto, prompt e modello: perderesti la prova causale.

## Altri problemi aperti

- Pilot 0.1.23: sviluppo Light annullato dopo484,499 s, Medium annullato; prima richiesta ordinaria successiva Medium scaduta dopo46041,923 ms. Due probe sintetici successivi riusciti con search off e prompt/contesto diversi NON dimostrano correzione o causa. Preservare il difetto Stop/prima ripresa.
- REA: Light attribuisce uso di `text` dove il consumer usa solo `name`; citazioni/range HTML/callee/caller/bridge insufficienti e dettagli letterali omessi; precedenti errori Medium e prova recente mancante. Vedi I02 e **/Users/user/.codex/worktrees/ear-104-i01/earendel/docs/validation/ear-104/i01/implementation-validation.md**. Non riscrivere risposte modello nell’host né cambiare oracolo; nessuna qualifica REA Heavy richiesta.
- Tools REA preparati soltanto in un prefisso privato. Preparazione/prova nel normale prefisso prodotto ancora mancante: `~/Library/Application Support/Earendel/Tools/rea/6.5.0-531717a06e92ca65`. Riusa **/Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/prepare-rea-tools.py**, contratto/pin e risorse conservate; niente DEV override o download impliciti durante un job.
- Qualifica finale ancora aperta: core dei tre modelli, flussi nativi di file/download/Cancel/Save/reopen/Stop/prima ripresa/developer, REA operativo sperimentale, offline dopo preparazione e firma/integrità/Gatekeeper dopo uso reale. Le riserve del secondo Mac rimangono separate.

## Codice da leggere in modo mirato

Trasporto e lifecycle:
- /Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/developer_jobs.py
- /Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/developer_runtime.py
- /Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/reasoning.py
- /Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/runtime_diagnostics.py
- /Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/task_loop.py

UI/progressi e finestra nativa:
- /Users/user/.codex/worktrees/ear-104-i01/earendel/packaging/loader.js
- /Users/user/.codex/worktrees/ear-104-i01/earendel/packaging/DeveloperWindow.swift
- /Users/user/.codex/worktrees/ear-104-i01/earendel/packaging/EarendelWindow.swift

Test da riusare/adattare al difetto dimostrato:
- /Users/user/.codex/worktrees/ear-104-i01/earendel/tests/test_developer_transport.py
- /Users/user/.codex/worktrees/ear-104-i01/earendel/tests/test_developer_jobs.py
- /Users/user/.codex/worktrees/ear-104-i01/earendel/tests/test_developer_runtime.py
- /Users/user/.codex/worktrees/ear-104-i01/earendel/tests/test_runtime_diagnostics.py
- /Users/user/.codex/worktrees/ear-104-i01/earendel/tests/test_progress.cjs

Packaging, soltanto dopo una correzione verificata: **/Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/build-mac-app.sh**, **/Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/mac-setup.sh**, contratto **/Users/user/.codex/worktrees/ear-104-i01/earendel/docs/planning/ear-102-r01-candidate-contract.md** insieme alla scheda R01 aggiornata. Non scambiare il vecchio contratto R02 con autorizzazioni più recenti o con un task da riattivare.

## Artefatti e prove da conservare e riusare

Candidato0.1.24: **/Users/user/.codex/worktrees/ear-104-i01/earendel/dist/ear-104-r01-candidate-20261016-progress/Earendel-0.1.24.zip**,26131060 B, SHA256 `92aafaaddd1981d1fa6f47bf318a75928c4bc975d01483a691772f2dde074926`; copia in `/Users/user/Downloads/Earendel-0.1.24.zip`.

Fonte 74 SHA `d8a942ec707cab6d0e02cebdcd954ec20e50917d77a5fd35578d2de0307a11f4`; MODULE33 `8f6eed846a2b7126058519d941f2305617e1298450484ef0dd32c5a965d896b4`. Questi identificano il freeze, non automaticamente future modifiche.

- /Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/observability-increment/source-freeze-0.1.24.json
- /Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/observability-increment/final-zip-qualification/final-result.json
- /Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/observability-increment/final-zip-qualification/source-test-provenance.tar.gz
- /Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/observability-increment/owned-disposable-cleanup.json

Una estrazione conservata è `/private/tmp/earendel-ear104-r01-progress-final-_rn7wuwk`: verificane esistenza e identità prima di usarla. Vecchie copie espanse/harness sono già state rimosse dopo compattazione delle prove; non rilanciare ricette con vecchi percorsi inesistenti. Fallimenti degli harness e loro correzioni sono conservati: non eliminarli né attribuirli al prodotto.

## Runtime, dati e pulizia

Ollama è nativo; task module di norma 47321, WebUI 47322, Ollama 11434. Postgres/Qdrant/SearXNG/Docker sono condivisi o contengono dati reali: verificare lo stato attuale, non riavviarli per tentativi. Nessun training/LoRA/peso personalizzato effettuato: normali modelli pubblici, formato effettivo MLX/safetensors selezionato dal runtime e documentato. Ultimo inventario: Light qwen3.5:9b, Medium qwen3.8:27b, embedding qwen3-embedding:4b, vision qwen3-vl:8b presenti; Heavy qwen3.6:35b-coding ancora non scaricato né qualificato. Non migrare modelli/runtime in questa diagnosi.

Il clean reset e i download reali sono GIÀ stati effettuati su autorizzazione: **non rifarli**. Il backup cifrato verificato è in `/Users/user/.codex/earendel-recovery/ear-104-r01-20261016-complete-user-state-attempt3`, dati originali in quarantena e prove nel dossier. Non leggere/esportare la chiave; quel backup precede le nuove chat/progetti del pilot e non va ripristinato sopra i dati attuali. Conservare i residui VM-held, senza forzare cancellazioni o riavvii.

Unico observer documentato: PID 55011 / run 20261016T122300-ef540c9a,5 s / durata massima 4 h, scadenza originaria 18:23 Europe/Rome del 16 ottobre. Non presumere che sia ancora vivo: verificare PID/start/UID/heartbeat; riusarlo se valido. Codice **/Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/clean-pilot/live_observer_v2.py**. Non duplicare monitor e non promettere telemetria continua senza un processo realmente attivo. Un incidente precedente ha aggiunto21 righe / 3 gruppi sintetici nel log live 12:02:19–12:02:58UTC: preservati e attribuiti nel dossier. Separare eventi reali con versione/cutover/request, non solo hash build.

Pulire solo disposable propri verificati inutili dopo readback/identità/holder check; conservare ZIP richiesto, prove uniche compatte, sorgenti, tutti i worktree, release precedenti, dati/modelli e servizi condivisi. Niente prune globale. La dimensione allocata rimossa non equivale a spazio netto APFS liberato.

## Risultato richiesto e criteri di consegna

All’inizio fornisci una sintesi breve: cosa hai verificato, cosa è ancora ipotesi, conflitti di ownership eventuali e il singolo controllo discriminante successivo. Poi procedi nel perimetro già autorizzato, senza fermarti a un piano se puoi eseguire in sicurezza.

Richiedi che la correzione superi prima una regressione significativa e poi un flusso reale di creazione/modifica software attraverso Earendel: sorgenti effettive, compilazione/check reali, artefatto recuperabile e comportamento richiesto osservato. Mantieni separati i risultati per modello e il software generato difettoso. L’utente non vuole perfezionare Snake indefinitamente: vuole produrre software usabile e poterlo correggere con una richiesta successiva.

Qualifica ogni nuovo candidato sulloZIP finale estratto fuori repo, con bytecode disabilitato e provenienza import/risorse; prove native interessate, Stop e prima ripresa riuscita, tre modelli nei core pertinenti, offline preparato e firma/notarizzazione/staple/Gatekeeper dopo uso. Non cambiare baseline finché i gate richiesti e consegna effettiva non sono completati. Nessuna sostituzione automatica di Applications: l’utente compie copia/primo avvio/prompt OS, con una sola istruzione breve alla volta. La vecchia autorizzazione iniziale “nessuna nuova versione” è stata superata dalla successiva richiesta esplicita di stabile aggiornata; restano protezione 0.1.22 e tutti i gate.

A ogni fine sessione, anche parziale: aggiorna ROADMAP con owner, stato reale, prove, cosa manca ed esattamente una prossima azione nello stesso R01 se incompleto. Rigenera e controlla lo stesso hub con **/Users/user/.codex/worktrees/ear-104-i01/earendel/scripts/build-session-hub.py**, quindi `--check`, dalla root del worktree. Aggiorna la copia primaria consultabile preservando modifiche estranee e identità dei file appuntati; usa come confronto **/Users/user/.codex/worktrees/ear-104-i01/earendel/output/ear-104/r01/authorization/automation-paused-user-handoff-20261016.json** e verifica eventuale drift prima di scrivere. Aggiorna changelog per modifiche effettive e dossier delle prove; pulisci soltanto disposable propri.

Alla consegna riferisci: risultato disponibile, percorso/versione/SHA quando applicabile, tabella criterio→prova→PASS/FAIL/NOT RUN, difetti residui e una prossima azione. Non dichiarare chiuso R01 solo in chat. EAR-103 e gli altri task restano differiti fino a vera chiusura/consegna; preserva proposte UI cosmica EAR-131-UX01, avvio progressivo EAR-132, installer leggero + offline opzionale EAR-140, ricerca modelli EAR-123, training EAR-121 e runtime EAR-122. Non avviare queste implementazioni durante la diagnosi R01. Se una vecchia automazione o nuova chat prevista non è controllabile dal tuo ambiente, riporta quell’azione come non eseguita.
