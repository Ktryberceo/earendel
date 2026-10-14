# EAR-102-R01 — Contratto di preparazione del candidato distribuibile

Data: 2026-10-14. Documento tecnico di preparazione; priorità, stato, proprietario e autorizzazioni restano in [ROADMAP.md](../../ROADMAP.md). Il contratto è congelato con questa sessione. Un cambiamento successivo richiede un delta motivato e la ripetizione dei gate interessati.

## Risultato e perimetro

Preparare una singola qualificazione ripetibile del workflow EAR-102 già implementato: prototipo HTML, workspace sviluppatore, sorgenti/build/artefatti Rust, frontend con API e migrazione su copia SQLite. Il risultato futuro è un candidato firmato e notarizzato con dossier completo, oppure un candidato non distribuibile con il gate fallito documentato. La pianificazione si chiude quando identità, dipendenze, prove, limiti e condizioni di arresto sono verificabili; non certifica oggi un'applicazione distribuibile.

Questa sessione autorizza esclusivamente lettura di sorgenti, prove e risorse, documentazione e generazione dell'indice HTML. Nessuna build, test applicativo, inferenza, installazione, modifica di servizi, firma, notarizzazione o consegna viene eseguita. La successiva proposta EAR-102-R02 deve essere attivata dall'utente prima di eseguire il contratto. La consegna di una nuova versione resta una decisione distinta dalla qualifica del candidato.

Sono esclusi nuove funzionalità o ruoli, perfezionamento Snake/timer, training Tinker, variazioni a modelli/parametri/budget, migrazione del runtime, aggiornamenti automatici, sostituzione di Applications e riavvio di servizi condivisi. UI/UX, media e gli altri requisiti accettati conservano ID e specifiche nella roadmap.

## Identità e osservazioni attuali

Il [rapporto di ispezione](../validation/ear-102/r01-readiness-2026-10-14.json) registra confronti attuali di file/hash, separati dalle qualificazioni storiche. Le radici esterne seguenti sono riferimenti locali espliciti, non contenuti implicitamente inclusi in questo nuovo worktree.

| Elemento | Identità e disponibilità osservata |
|---|---|
| Sorgente conservato | Worktree /Users/user/.codex/worktrees/ear-102-frontend-prototype/earendel; branch codex/ear-102-developer-roles; HEAD c9c9cd631e7c422e29113f4d38f4dd818c5b18a0, pulito all'ispezione |
| Sessione documentale | Nuovo worktree /Users/user/.codex/worktrees/ear-102-r01-contract/earendel, branch codex/ear-102-r01-contract, derivato da c9c9cd6; il worktree storico appartiene a un'altra chat e resta in sola lettura |
| Sorgente DEV qualificato storico | 12e5927dd029d7d1276d6b48c68df5887cba090b. Le 68 risorse mappate e i cinque sorgenti Swift corrispondono ancora ai relativi hash di provenienza; nel perimetro scripts/packaging/tests/assets/searxng/compose/VERSION il solo delta fino a c9c9cd6 è il generatore documentale build-session-hub.py |
| Qualifica storica | 759 test HOST in 118.529 s e 759 con interprete bundled fuori repo in 132.622 s, JS3, policy Swift e shell14; 1.740 file sigillati. Firma ad hoc, senza notarizzazione. Questi numeri non sono risultati di questa sessione |
| DEV e fixture storici | /private/tmp/earendel-ear102-developer-20261010/Earendel EAR102 D01 Unfinished Verification Dev.app e la sua radice temporanea sono oggi assenti. Report, manifest, log, progetti campione e prove conservate restano nel worktree storico; non presumere che gli altri percorsi temporanei nei vecchi log esistano |
| Provenienza disponibile | Sotto la radice storica: output/ear-102/validation-d01-unfinished-verification-qualified-dev/{summary.json,harness-provenance.json,sealed-manifest.json,tests-host.log,tests-bundled.log}. Summary SHA-256 3da29267e4c6e21de22270b0e4e959ceba1ef25c16beb25989e4a6308a4b206f; seal SHA-256 7be3bba54fc9308690df086dabaecc6adf9e3fc412d0a66902e2357a04de9cf6 |
| Baseline distribuita | Solo 0.1.21, consegnata 2026-10-09. ZIP /Users/user/Repos/Formray/earendel/dist/ear-101-release/Earendel-0.1.21.zip, SHA-256 0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24; [record](../release-0.1.21.md) |
| Preservazione verificata ora | Tutti i 37 ZIP/DMG dell'inventario cleanup sono presenti con hash identico. Repository primario ancora su d9a92db06a1247259ce7e9cfbd0237b0eedc0ada con modifiche pregresse; non è il sorgente da usare per costruire EAR-102 |
| Preparazione Python | Cache CPython 3.12.14 presente con SHA-256 81a359f1cfadd4da11766534c5913791cea55f26e1bb902cacd2a531bb1e4b2b, corrispondente a scripts/bundle-python.sh; nessun download eseguito |

Il candidato deve partire da questa linea conservata, con commit finale e manifest degli eventuali delta congelati prima dei test. La versione resta oggi 0.1.21 nel sorgente: durante l'eventuale task di esecuzione usare un nuovo identificativo non collidente, previsto 0.1.22 se ancora libero; non generare un nuovo ZIP etichettato 0.1.21. Percorso separato previsto: dist/ear-102-r02-candidate-<run-id>/, mai il percorso stabile o uno dei candidati già conservati.

## Dipendenze e preparazione necessaria

1. **Fonte completa:** ricostruire da Git il sorgente e l'harness storico quando serve; gli archivi espansi e il qualifier finale nella vecchia radice temporanea non sono disponibili. Usare mapping/provenienza e fixture del repository; non avviare alla cieca vecchi qualifier con percorsi hardcoded. Conservare i report originali, senza riscriverli come nuovi risultati.
2. **Toolchain:** Mac Apple Silicon; script di compilazione target arm64 macOS 13, istruzioni di supporto attuali macOS 14 o successivo e compatibilità Docker da verificare sul Mac scelto. Python è bundled. Rust/Cargo, Node, toolchain Apple e sandbox macOS sono prerequisiti locali delle specifiche attività sviluppatore, non dipendenze garantite incluse nello ZIP. Registrare versioni, percorsi e disponibilità prima di eseguire. Se manca un componente, riportare il prerequisito; installarlo richiede un perimetro autorizzato.
3. **Risorse locali:** modelli Light/Medium, stack locale e immagini/container devono essere già preparati. Registrare digest/versioni e configurazione reale; non scaricare modelli, non cancellarli per simulare un Mac nuovo, non introdurre fallback cloud. Cache Python verificata oggi; disponibilità futura da ricontrollare. Download di dipendenze e notarizzazione Apple sono dipendenze di preparazione online, distinte dall'uso offline preparato.
4. **Fixture:** nuovi progetti e database sintetici, storage e credenziali isolati, archivio sorgente iniziale, dati/versioni e oracoli congelati; nessuna copia di cronologie personali nel pacchetto. Ricostruire i servizi di test soltanto nel task attivato, con proprietà di processi/porte/risorse e procedura di chiusura esplicite. Non assumere sopravvivenza della precedente fixture.
5. **Ambiente nativo finale:** il DEV storico aveva porte 47521/47522, credenziali e access path di fixture, setup bypassato e identificativo app diverso. Il bundle di produzione usa 47321/47322. Al controllo attuale Ollama ascolta su 11434 e Docker su 47322; 47321 e le vecchie porte fixture non risultano in ascolto. Non è un controllo HTTP di salute. Serve un ambiente di qualifica isolato già predisposto che permetta i flussi con il bundle finale intatto e credenziali sintetiche. Se le porte condivise impediscono questa prova, registrare il blocco e concordare l'ambiente disponibile; non liberarle interrompendo servizi, non patchare il binario firmato. Una variante DEV resta solo una prova diagnostica.
6. **Materiali per distribuzione:** scripts/build-mac-app.sh, scripts/bundle-python.sh e scripts/notarize-mac-app.sh sono il flusso esistente. Verificare identità Developer ID e accesso al profilo notarile senza esporre credenziali; disponibilità non verificata da R01. L'invio ad Apple appartiene solo al task di esecuzione esplicitamente attivato. Aggiornare VERSION, README/release notes e packaging/ISTRUZIONI.txt nel candidato: quest'ultimo riporta ancora 0.1.19 e non dichiara i prerequisiti sviluppatore. Non promettere che per compilare Rust/Node basti il solo Python incluso.

## Riutilizzo delle prove

| Prova conservata | Utilizzo nel candidato | Da ripetere |
|---|---|---|
| [Audit D01/D02/D03](../validation/ear-102/developer-loop/completion-audit-2026-10-11.md), qualifica 759 e mapping 68 | Baseline dei componenti e scelta delle regressioni; solo dopo equivalenza hash del componente, SDK, fixture, richiesta, oracolo e configurazione. Ogni riuso deve elencare identità e differenze, senza trasferire automaticamente un PASS | Tutta la suite sul codice finale; i conteggi storici non sostituiscono discovery/import reali |
| [D01 usabilità](../validation/ear-102/developer-loop/completion-audit-2026-10-11.md): sorgenti/build Light e Medium, cambio successivo, native Save e avvio di copie salvate | Campioni utili già prodotti, richieste e limiti congelati; nessuna nuova calibrazione Snake | Su bundle finale: creazione/build/salvataggio/apertura di un campione utile per Light e Medium e una modifica successiva con ricompilazione; usare i brief di usabilità conservati, con difetti dichiarati |
| [D02 finale](../validation/ear-102/frontend-workflow/resume-2026-10-11.md#bounded-d02-local-closure): Node15/15, 14 test/25 assertion conservati; F03 indipendente3/3 e Node13/13 | Conservare sorgenti, oracoli e casi UI/API. Sorgenti degli oracoli e report restano nell'output del worktree storico | Preview nativa, loading/empty/validazione/pending, 503 con valori conservati, FIRST retry, nome/email visibili, doppio invio con una riga, tastiera/390×844, Stop e FIRST restart, ZIP4803B storico come riferimento |
| [D03 finale](../validation/ear-102/backend-workflow/source-preservation-dev-2026-10-11.md#bounded-d03-closure--actual-native-success-and-source-save), [riuso B01/B02/B04](../validation/ear-102/backend-workflow/d03-evidence-reuse-2026-10-11.md) | Casi endpoint/normalizzazione/errore, SQLite su copia e oracoli fisici. Il ZIP6814B SHA178c9fe09695e46a24a0551de31bb6a8532f3356da9d9d3caaaff8486d158209 conserva 7 sorgenti/20.098B | Native import/autorizzazione, controllo sorgenti, stage/promozione, rollback Cancel/confirm, FIRST retry, replay senza doppia promozione e Save byte-esatto su nuova copia sintetica |
| [0.1.21](../release-0.1.21.md) e HTML iniziale EAR-102 | Oracoli TXT/PDF, regressioni chat, UI e capacità HTML già accettata | TXT/PDF/download/Stop/recovery nativi; HTML self-contained salvato e interazioni desktop/mobile; quick/extended e offline preparato sul candidato |

D02/D03 furono conclusi su revisioni precedenti, poi coperti dalla suite 759; non risulta una nuova campagna nativa completa D02/D03 su 12e5927. Questo è un motivo ulteriore per rifare i flussi interessati, senza riaprire l'intera ricerca sui giochi o pretendere di riprodurre ogni campagna storica.

## Procedura futura di qualifica

### A. Congelamento prima della build

Registrare commit sorgente, branch, eventuale manifest dirty con path/mode/link/hash, manifest test/oracoli, versioni toolchain/modelli/stack, inventario dei vecchi ZIP, snapshot dei soli dati sintetici e risorse proprie. Risolvere l'ambiente nativo prima di iniziare campagne di inferenza. Correzioni consentite nel task proposto: soli problemi di packaging, istruzioni, provenienza o integrazione indispensabili a esercitare il workflow esistente; un nuovo difetto funzionale fuori perimetro ferma il candidato e resta in roadmap.

### B. Build e ZIP definitivo

Usare il flusso esistente in directory di run nuova, aggiornando la versione del candidato e le istruzioni; includere DeveloperWindow.swift, tutti i moduli developer, SDK immutabile, frontend e risorse correnti. Confrontare ogni risorsa attesa con il sorgente congelato. I 68 mapping sono una base storica, non la promessa che il pacchetto finale contenga esattamente quel numero di file.

Verificare firma Developer ID con hardened runtime/timestamp, ottenere Accepted da Apple, staple e validazione ticket; lo script notarile rigenera lo ZIP. **Solo dopo tale rigenerazione** congelare hash ZIP e manifest del bundle estratto fuori da tutti i repository/worktree. Conservare anche candidati falliti e log. Ogni successiva modifica a bundle/ZIP o istruzioni impone un nuovo hash e la ripetizione dei gate finali interessati; nessuna ricompressione dopo la qualifica senza nuova verifica.

### C. Test esterni sul codice distribuito

Preparare fuori repository un harness dal commit congelato. Conservare fixture/test e sostituire i moduli applicativi di HARNESS/scripts con quelli estratti da FINAL_APP/Contents/Resources, con manifest byte-esatto sorgente→risorsa→harness. I moduli applicativi devono essere caricati da Resources oppure dalla sua copia verificata, mai dalla working copy. All'avvio registrare sys.executable, sys.path e __file__ dei moduli effettivamente importati; percorsi non previsti o moduli mancanti fanno fallire la prova. Controllare anche i riferimenti a packaging/loader/Swift/SDK delle suite: esercitare le risorse finali; eventuali test statici sul solo sorgente vanno indicati separatamente.

Invocazione prevista dal CWD dell'harness: PYTHONDONTWRITEBYTECODE=1 FINAL_APP/Contents/Resources/python/bin/python3 -B -m unittest discover -s tests -v, con FINAL_APP risolto come percorso e argomenti correttamente quotati. Ereditare la variabile nei subprocessi. Raccogliere discovery, pass/fail/skip/error e cleanup: 759 è il riferimento minimo corrente, qualunque differenza richiede motivazione prima di accettare; zero errori/import mancanti, zero fallimenti e nessuno skip di requisiti obbligatori. Eseguire anche le tre suite JS, policy Swift e shell checks già esistenti, distinguendo controllo sorgente da controllo risorsa bundled.

Eseguire inoltre la suite HOST completa sul sorgente congelato, con -B e PYTHONDONTWRITEBYTECODE=1, conservando interprete/versione, discovery e risultati separati dal run bundled; stessi criteri su fallimenti, import e skip obbligatori. I controlli HOST non sostituiscono la prova del codice distribuito.

Non introdurre un nuovo entry point di produzione per i test. Il vecchio risultato 759 usava l'interprete bundled su un harness Git con equivalenza di risorse: resta valido per il suo perimetro storico, ma da solo non dimostra l'import del codice estratto dal nuovo ZIP.

### D. Flussi nativi e regressioni

Avviare la copia dell'app estratta dal medesimo ZIP senza trasformazioni DEV, setup bypass o eccezioni alla sicurezza di Earendel. Verificare preparazione già completata, accesso/login, binding alla versione backend effettiva, import selezionato e controllo dei progetti. Identificare ogni prova con SHA ZIP, path app, chat/job/receipt, modello, richiesta e artefatto. API/check/compiler e rendering visibile sono evidenze distinte.

Esercitare i flussi della matrice seguente. Gli output generati devono essere realmente salvati e verificati per hash/sorgenti/flag eseguibile; un messaggio in chat non basta. Nei casi di errore e Stop controllare terminalità, assenza di artefatti promossi falsamente, gruppi di processo/listener propri chiusi e prima richiesta valida successiva riuscita. Nessuna inferenza concorrente. Eseguire quick/extended dai controlli nativi, esaminando report e cleanup, non soltanto il conteggio visibile.

Per offline preparato usare l'isolamento già adottato: negare le rotte esterne della fixture mantenendo accessibili stack locale e modelli. Registrare contemporaneamente campioni rete, richiesta, build/check, uso/Save. Precaricare solo risorse già autorizzate; non usare download o cloud durante la prova. Prima del dispatch congelare due canary esterne indipendenti, le canary locali WebUI/task/Ollama, configurazione di isolamento e timeout: campioni ogni 5 secondi, gap massimo ammesso 15 secondi, da almeno un campione pre-dispatch fino a 30 secondi dopo Save e terminalità/cleanup. Conservare timestamp UTC, destinazione, esito e prova della negazione esterna; un errore DNS isolato non prova il blocco di rete. Campioni mancanti oltre soglia o assenza di copertura della review/build/Save rendono la prova offline incompleta, mai PASS; nessuna modifica ai budget applicativi. Un host online con fixture isolata non equivale a tutto il Mac offline.

### E. Controlli dopo uso e dossier

Dopo l'uso e la normale chiusura dell'app: codesign --verify --deep --strict, xcrun stapler validate e spctl --assess --type execute --verbose=2 devono riuscire sulla copia estratta usata. Gatekeeper deve riportare accepted / Notarized Developer ID. Confrontare l'insieme completo di file, modalità e link col manifest iniziale: zero aggiunte/modifiche/rimozioni, zero nuovo bytecode; hash dello ZIP definitivo invariato. Riconfrontare i 37 archivi conservati e risorse protette. Chiudere solo risorse proprie; non includere token, chiavi, cronologie personali, fixture private o assoluti percorsi di test nel pacchetto.

Dossier richiesto nel futuro task: source-identity e delta, manifest risorse/bundle/ZIP, ambiente e versioni, log host/bundled/JS/policy/shell, import-provenance, risultati nativi con screenshot/receipt/file hash, offline, quick/extended, submission notarile e ticket, controlli post-use, preservazione, limiti e release notes. Ogni criterio porta evidenza e stato PASS/FAIL/NOT RUN/BLOCKED motivato. Un solo FAIL, BLOCKED o NOT RUN obbligatorio impedisce di qualificare/consegnare il candidato; la baseline 0.1.21 rimane disponibile.

## Matrice criterio / prova / esito atteso

Questa tabella definisce gate futuri; nessuna riga applicativa è un PASS odierno.

| Criterio | Prova richiesta | Esito atteso |
|---|---|---|
| G01 Fonte univoca | Commit, manifest delta e confronto risorse/Swift, versione libera, firma e ZIP legati al run | Provenienza completa; nessun sorgente prelevato dal primario dirty |
| G02 Ambiente e dipendenze | Inventario toolchain/modelli/cache/stack; fixture sintetica, porte e proprietà; eventuali prerequisiti assenti dichiarati | Nessun conflitto condiviso, installazione implicita o dipendenza cloud nascosta |
| G03 Packaging completo | Mapping tutte le risorse finali, SDK, Python, native DeveloperWindow; verifica istruzioni/versione; scan privacy e percorsi fixture | Nessun modulo mancante, segreto, setup bypass o build di sviluppo nel pacchetto |
| G04 Test codice finale | Harness esterno, overlay/hash/import-provenance e interprete finale -B/env ereditata; discovery corrente, JS/policy/shell | Tutti i requisiti coperti senza fail/import error/skip obbligatori; nessun fallback a codice repo |
| G05 Confini e lifecycle | Fixture esistenti per autorità/path/symlink/hardlink/SDK, input invalido, timeout/Stop/replay, errori prima dell'inferenza | Rifiuti veritieri, dati originali intatti, nessun doppio artefatto/processo residuo; FIRST success |
| G06 Avvio nativo finale | Bundle intatto estratto, accesso/login e versione backend; finestra realmente visibile/usabile | Flusso completato con stack isolato, senza resize obbligatorio nascosto o variante DEV |
| G07 D01 Rust | Un brief utile per Light e Medium, sorgenti reali, compiler/test, Save/apertura programma, modifica successiva/rebuild | Programma utilizzabile nelle interazioni richieste e risultati verificati; difetti generati dichiarati, nessuna garanzia universale |
| G08 D02/HTML | Casi frontend della tabella di riuso; API reali; artefatto HTML senza rete, desktop/mobile e tastiera | Loading/empty/error/retry e valori corretti, nessun duplicato/overflow; Stop/FIRST restart e Save exact |
| G09 D03 | Endpoint/defect/errore e migrazione fisica su copia; versione/schema/backfill/constraints, compatibilità e rollback Cancel/confirm/FIRST retry | Originali e sorgenti preservati; promozione/replay una volta sola; errore/Stop senza corruzione; ZIP esatto |
| G10 Regressioni stabili | TXT F01/F02/F03 e byte viewer, PDF primo turno/preview/Cancel/Save, Markdown/source-only, reopen/replay, Light/Medium, typing/Stop/FIRST recovery | Allegati realmente salvati con hash atteso; testo/pixel visibili e failure/recovery veritieri |
| G11 Heavy e diagnostica | Layout sidebar aperta/chiusa, pannello Heavy apri/chiudi; report diagnostico e export parziale/finale | Usabile, nessuna selezione/download/inferenza Heavy; ZIP diagnostico reale e privato |
| G12 Quick/extended | Avvio nativo e report: suite quick-v1 15/15, extended-v1 48/48, stato risorse dopo run | Tutti i casi obbligatori passano; Stop/export/busy/typing e prima ripresa verificati |
| G13 Offline preparato | Denied external/local allowed, Light/Medium developer e artefatti/Save con campioni rete contemporanei | Workflow preparato completato senza fetch/cloud; limiti del perimetro rete espliciti |
| G14 Firma e notarizzazione | Developer ID/hardened runtime, submission Accepted, ticket stapled sul bundle da cui deriva lo ZIP | Identità distribuibile verificabile, nessuna firma ad hoc o bypass per Earendel |
| G15 Post-use finale | Deep/strict codesign, staple validate, Gatekeeper, manifest prima/dopo e SHA ZIP | Tutti accettati dopo uso; zero mutazioni/bytecode; ZIP invariato |
| G16 Preservazione/consegna | Hash vecchi archivi/dati protetti, chiusura risorse proprie, dossier e istruzioni manuali | Stabile/prior intatti. Qualifica e consegna distinte; nuova baseline solo dopo consegna autorizzata effettiva |

## Limiti da accompagnare al candidato

- **Software generato:** timer con unità/mm:ss, stato alla scadenza e clipping delle istruzioni; Snake con difetti storici record/reset/full-board. Il miglioramento timer 4a27ceee è fallito/correction_limit: ZIP sorgenti incompleti conservato, nessun nuovo eseguibile riuscito. Campioni riusciti, modello review e test generati non certificano ogni futuro programma. L'accettazione resta usabilità e correzione successiva con difetti dichiarati, senza nuova calibrazione del gioco.
- **Workflow:** selezione conservativa dell'intento può richiedere identificatori di codice quotati; i timeout restano possibili e devono terminare onestamente. La API dimostrativa contatti è memory-only, con durata controllata di cinque minuti e reset al riavvio; la copia SQLite è un percorso separato. Vecchio reader compatibile e vecchio writer esplicitamente incompatibile non equivalgono a migrazione trasparente di una DB di produzione.
- **UI/artefatti:** preview Markdown No content/blank, storico compositing PDF/avvio vuoto e attese residue Scarica restano limiti documentati. Le nuove prove devono descrivere l'effetto concreto e gli eventuali workaround; una nuova regressione che impedisca un gate non si converte automaticamente in limite accettato.
- **Sicurezza dei programmi prodotti:** la firma/notarizzazione di Earendel non firma o notarizza automaticamente gli eseguibili generati. La precedente eccezione Open Anyway per il singolo campione Medium fu autorizzata per quella prova: non è autorizzazione generale per futuri bypass. Prima di un gate che richieda una nuova eccezione fermare quel flusso e richiedere la decisione specifica; non ridurre la policy globale.
- **Offline e dispositivi:** solo uso dopo preparazione e risorse già presenti. Nessuna fresh install offline, trasferibilità completa, login/reboot/sleep-wake universali o accettazione su un altro Mac è dimostrata da queste prove. Receiving-Mac 0.1.21 resta pendente e distinto dal candidato locale.

## Decisioni essenziali ancora aperte

Per completare R01 non manca una decisione di prodotto. Per eseguire il contratto servono l'attivazione esplicita di EAR-102-R02 e un ambiente di qualifica nativa disponibile con bundle finale intatto, senza toccare i servizi condivisi. Se non reperibile nel perimetro già disponibile, la scelta del Mac/ambiente è una dipendenza da concordare prima di build e inferenze. Nessuna nuova VM, installazione o sostituzione di Applications è implicitamente autorizzata.

L'eventuale consegna richiede una decisione distinta dopo il dossier; fino ad allora nessuna nuova versione è dichiarata distribuita. Aggiornamento manuale: l'utente sostituisce l'app soltanto dopo la consegna verificata, conserva ZIP precedente e dati/modelli. Un rollback dell'app non annulla una migrazione: preservare copie/versioni e seguire compatibilità/rollback dati documentati. EAR-130 resta rinviato.

Il prompt futuro resta ordinario, con obiettivo/contesto/vincoli/output separati secondo le [indicazioni OpenAI](https://help.openai.com/en/articles/6654000-best-practices-for-prompt-engineering-with-the-openai-api) e la [guida ufficiale](https://developers.openai.com/api/docs/guides/prompt-engineering). Nessun cambio di modello, impostazioni o aggiunta automatica di loop/graph. La sola prossima azione e lo stato del task proposto sono nella roadmap.
