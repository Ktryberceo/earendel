# EAR-102-R02 — P1: candidato preparato, app mai avviata

Sessione2026-10-15. Owner Codex/session01a13c43-2fe7-7983-8143-233c22077159, branch codex/ear-102-r02-candidate. Fonte congelata **b14f73e16096223b533f2a6b4015310b6fd1594a**, VERSION0.1.22. [Contratto revisione2](../../../planning/ear-102-r01-candidate-contract.md); stato e unica prossima azione in [ROADMAP.md](../../../../ROADMAP.md).

**P1 completata: ZIP candidato preparato e verificato senza avviare Earendel.app. Non distribuito e non qualificato completamente.** Baseline distribuita0.1.21 invariata. Il cambiamento di perimetro è stato esplicitamente autorizzato dall'utente: prove Docker isolate e preparazione del pacchetto non dipendono più dalla disponibilità preventiva di un secondo ambiente Mac. Tutti i gate nativi/dopo uso restano conservati per P2.

## Artefatto conservato

- Percorso locale interno: /Users/user/.codex/worktrees/ear-102-r01-contract/earendel/dist/ear-102-r02-candidate-20261015-p1/Earendel-0.1.22.zip
- Dimensione: 26,069,421 byte; SHA-256 **de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83**.
- Developer ID Application: Giuseppe Albrizio, team G82L8GHKMW; timestamp/hardened runtime e signature deep/strict verificati.
- Notarizzazione Apple **Accepted**, submission **5edd17a8-5daa-45ef-8f23-a426779bf375**, ticket stapled/validato e Gatekeeper accepted / Notarized Developer ID **prima dell'uso**.
- Nessun lancio del binario Contents/MacOS/Earendel, nessuna sostituzione Applications, nessuna consegna. Il pacchetto include un avviso candidato non distribuito e i prerequisiti Rust/Cargo/toolchain Apple/Node; Python è incluso. Il consenso di apertura/uso nativo non è implicito in questo risultato.

L'unico ZIP del run e il suo piccolo sidecar SHA restano nella directory candidata. I bundle assemblato/estratto, archivi e harness espansi sono stati eliminati dopo le verifiche; lo ZIP è sufficiente per ricostruire l'oggetto da provare in P2. [Identità artefatto](candidate-identity.json), [fonte e hash](source-identity.json).

## Prove eseguite

| Prova | Evidenza | Risultato e limite |
|---|---|---|
| Docker isolato, profilo Linux dichiarato | [report](docker/portable-report.json), [selezione/esclusioni](docker/excluded-tests.json), [config](docker/container-config.json), [immagine](docker/image-identity.json) | **452 PASS**,64 skip macOS originali,0FAIL/0ERROR su516;109 esclusioni motivate rispetto alla selezione ampia. Python3.11.16/Linux arm64, immagine OpenWebUI già presente. Nessuna rete, porta pubblicata, mount personale/modelli/socket Docker o provider reale. Non equivale a macOS/bundled3.12 |
| Confronto Docker→ZIP | [binding](docker/final-resource-binding.json) |41 file di codice presenti nello snapshot Docker corrispondono alle risorse finali. È equivalenza dei file, non prova che tutti41 siano stati esercitati |
| HOST fuori repository | [report](tests-host.json), [log](tests-host.log) |**759/759 PASS**,0skip/fail/error in117.466s, Python3.12.14; fixture sintetiche e subprocessi propri, nessuna interfaccia Earendel |
| Interprete e codice dello ZIP fuori repository | [report](tests-bundled.json), [log](tests-bundled.log), [overlay](resource-overlay.json) |**759/759 PASS**,0skip/fail/error in129.216s. Interprete bundled3.12.14,56 overlay byte-esatti; audit dei30 file Python applicativi realmente eseguiti conferma import da copie delle risorse finali, senza fallback alla working copy |
| JS3, policy Swift e shell14 | [passi](static-checks.json) e log non vuoti |Tutti passano. Download usa loader.js finale; literal input usa literal_input.py.JAVASCRIPT finale tramite overlay. Window identity/policy Swift sono controlli del sorgente congelato, non rendering o uso del binario nativo |
| Firma/notarizzazione/ticket/Gatekeeper | [esito Apple](notarization-result.json), [integrità pre-use](pre-use-integrity.json) e relativi log |PASS prima dell'uso e dopo i test del solo codice bundled; non sostituisce i controlli dopo uso P2 |
| Integrità pacchetto | [manifest prima](bundle-before-tests.json), [confronto dopo](bundle-comparison.json), [baseline bytecode](bundled-bytecode-baseline.json) |Tutte1725 voci identiche per hash/mode/link; ZIP hash invariato. I3pyc originari coincidono con l'archivio CPython fissato; nessuna aggiunta/modifica/rimozione di bytecode |
| Preservazione servizi e release | [integrità/preservazione](pre-use-integrity.json), [snapshot iniziale](preservation-before.json) |ID/StartedAt/restart-count/stato Docker dei4servizi condivisi identici prima/dopo, running/healthy secondo Docker. Tutti37 ZIP/DMG precedenti invariati. Non è una nuova prova funzionale HTTP del servizio |
| Pulizia propria | [cleanup generale](cleanup.json), [cleanup Docker](docker/cleanup.json) |Zero container task-label residui. Rimossi container propri, directory temporanee Docker/packaging,2harness, bundle duplicati,16log vuoti e duplicati ricostruibili. Restano ZIP24.86MiB+SHA, sorgenti e dossier compatto. Immagini/volumi/reti preesistenti, modelli, dati e worktree protetti conservati |

Il runner dei test ha impedito18tentativi di connessione alle porte condivise, prima dell'apertura della socket, mantenendo il guard attivo anche nel run riuscito. Non sono state eseguite inferenze/preload/pull o modifiche di servizi. I test macOS includono compilatori e sandbox/HTTP/SQLite su fixture proprie; non lanciano Earendel.app. Runner riproducibili: [HOST](test-runner.py), [bundled](bundled-test-runner.py); percorsi temporanei nei report documentano l'esecuzione e sono oggi intenzionalmente rimossi.

## Tentativi negativi e diagnosi conservati

- Docker r1:595 test,68 skip,21 failure entries e5 error. La selezione comprendeva integrazioni che richiedono sandbox/toolchain macOS e snapshot storici non copiati. Run fallito conservato nei file docker/r1-*, mai promosso a PASS. Profilo r2 esplicito limitato al portabile, senza cambiare sorgenti/test/assertion;162hash identici prima/dopo entrambi i run. I casi macOS sono stati poi coperti dalla suite completa759 sul Mac.
- HOST r1:726successi e1errore di import dell'harness (727esecuzioni): mancava la radice sorgente in sys.path, non il codice applicativo. [report](tests-host-r1.json) e [log](tests-host-r1.log) conservati. Aggiunta soltanto la radice all'harness esterno; nessun cambiamento a codice/test/oracoli. Il rerun completo759 passa con gli stessi guard.
- La prima verifica preparatoria aveva richiesto assenza assoluta di pyc; i3file trovati sono invece baseline dell'archivio CPython verificato, byte-esatti. Il criterio corretto resta nessun nuovo bytecode/mutazione, senza rimuovere o riscrivere file del bundle già firmato.

## Stato dei gate originali, senza perdere requisiti

| Criterio | Stato P1 | Rimanente P2 |
|---|---|---|
| G01 fonte/identità | PASS candidato/source/manifest/ZIP |Riutilizzare gli stessi hash; se cambia artefatto ripetere gate interessati |
| G02 ambiente/dipendenze |PASS per isolamento test P1, versioni e proprietà risorse |Ambiente sicuro per avvio nativo ancora da definire |
| G03 packaging |PASS risorse, versione/istruzioni/privacy/static source binding |L'uso nativo potrà rilevare gap non osservabili staticamente |
| G04 test codice finale |PASS HOST759+bundled759 e import-provenance, JS/policy/shell; Docker portabile separato |Non sostituisce campagne/native/qualità modello |
| G05 confini/lifecycle |PASS suite deterministica, sandbox e cleanup su fixture |Stop/FIRSTsuccess, timeout/replay nel flusso nativo finale NOT RUN |
| G06 avvio nativo |NOT RUN, esplicitamente escluso |Bundle finale intatto/login/setup/progetti e rendering |
| G07 Rust prodotto e uso |NOT RUN per richiesta reale/native; controlli deterministici inclusi in759 |Light/Medium, programma utile/salvataggio/apertura/modifica/rebuild con difetti dichiarati |
| G08 frontend/HTML |PASS controlli portabili/deterministici; native NOT RUN |Preview/valori/errori/keyboard/mobile/Stop/restart/Save reali |
| G09 backend/SQLite |PASS suite su copie fisiche e fixture, compresi rollback/recovery |Selezione nativa/migrazione/replay/Save finali NOT RUN |
| G10 regressioni stabili |PASS unità/contratti; native NOT RUN |TXT/PDF/Markdown/chat/Stop/typing/download visibili |
| G11 Heavy/diagnostica |PASS controlli deterministici; native NOT RUN |Layout/pannello/export nativi, senza inferenza/download Heavy |
| G12 quick/extended |NOT RUN in UI |15/15 e48/48 native-started, report e release risorse |
| G13 offline preparato |Container Docker senza rete, ma nessuna richiesta reale |Campagna offline completa/Save con monitoraggio: NOT RUN |
| G14 firma/notarizzazione |PASS pre-use |Ricontrollare identità/ticket quando si esercita P2 |
| G15 dopo uso |NOT RUN; sola integrità pre-use dopo test codice PASS |Firma/ticket/Gatekeeper/manifest dopo vero uso nativo |
| G16 preservazione/pulizia/consegna |PASS preservazione e cleanup propri |Consegna NOT RUN, non autorizzata; baseline resta0.1.21 |

Limiti del software generato, routing conservativo, API memory-only, compatibilità SQLite, preview Markdown/PDF e preparazione offline restano quelli dichiarati nel contratto. Nessun miglioramento del modello, fine-tuning o garanzia universale è dedotto dai test.

**Prossima azione unica:** EAR-102-R02 P2 resta separata. Prima di aprire l'app servono una decisione esplicita sul perimetro nativo e una modalità che preservi lo stack condiviso; fino ad allora non avviare il candidato, non consegnare e non ricostruire/ripetere P1 senza un nuovo motivo. Le autorizzazioni P1 e le prove restano valide.
