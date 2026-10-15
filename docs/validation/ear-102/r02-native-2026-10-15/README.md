# EAR-102-R02 — verifica nativa protetta, 2026-10-15

**Esito: verifica finale incompleta.** Il candidato si apre sul Mac e mostra un errore veritiero quando la protezione impedisce la preparazione. Firma, ticket, Gatekeeper e integrità passano dopo questa apertura limitata. I flussi reali della chat e dello sviluppatore restano **BLOCKED / NOT RUN**, quindi il candidato non è qualificato né consegnato. Baseline distribuita: **0.1.21**.

L'utente ha autorizzato P2 senza modificare i servizi condivisi e con pulizia finale. Questa autorizzazione è conservata: non occorre chiedere nuovamente il permesso per P2. Manca un ambiente che consenta tutti i flussi del bundle intatto entro quel vincolo; predisporre una VM o cambiare il prodotto richiede un perimetro concreto distinto. Priorità e unica prossima azione restano in [ROADMAP.md](../../../../ROADMAP.md).

## Artefatto e ambiente

- Riutilizzato, senza build o modifiche, lo ZIP P1 `dist/ear-102-r02-candidate-20261015-p1/Earendel-0.1.22.zip`, 26.069.421 byte, SHA-256 `de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83`.
- Sorgente candidato `b14f73e16096223b533f2a6b4015310b6fd1594a`; la successiva documentazione non modifica quel sorgente o lo ZIP. [Identità P2](candidate.json), [identità e prove P1](../r02-preparation-2026-10-15/README.md). Il campo P1 `native_app_started:false` descrive soltanto la fase precedente; P2 ha realmente eseguito il binario nativo in sandbox.
- Bundle estratto fuori repository in `/private/tmp/earendel-r02-native-20261015/extracted/Earendel-0.1.22/Earendel.app`, poi rimosso. macOS 27.0.1 arm64, Python bundled 3.12.14: [diagnostica effettiva](setup-diagnostics/summary.json).
- Nessun ambiente macOS separato già predisposto identificato; [inventario Parallels](mac-environment.json) senza VM registrate. Nessuna VM, account, immagine, modello o dipendenza installata.

## Dipendenza che impedisce il percorso completo

[Ispezione del sorgente legato al candidato](source-boundary.json), senza eseguire setup o inferenze:

| Percorso | Evidenza nel sorgente | Implicazione |
|---|---|---|
| Avvio nativo | `packaging/EarendelWindow.swift:5,231,269-270`, `scripts/setup-runner.py:33` | Porta backend 47321 fissa e setup automatico prima della chat; non basta cambiare `EARENDEL_ROOT` |
| Motore/setup | `scripts/mac-setup.sh:321-334`, `scripts/install-ollama-limits.sh:34-39` | Preparazione può modificare LaunchAgent/ambiente Ollama e avviarlo; un semplice controllo di salute non garantisce assenza di effetti |
| Modelli residenti | `scripts/mac-setup.sh:351-364,617-620` | Anche stack già pronto: scan dei monitor Python residenti, SIGTERM senza filtro di proprietà, poi preparazione modelli |
| Generazione/review | `scripts/developer_jobs.py:772,837,912`, chiamate `scripts/developer_runtime.py:441,865` | Attore e reviewer usano 11434; una fixture WebUI con porte diverse non separa il motore condiviso |
| Quick/extended | `scripts/portable_verification.py:583-591` | Accesso a 11434 e POST `/api/generate` per cambiare la residenza dei modelli |

Sul Mac corrente 11434 appartiene a Ollama condiviso, 47322 a Docker/WebUI. Eseguire i flussi finali senza protezione violerebbe il vincolo; negarli impedisce il completamento. Docker Linux resta adatto alle prove portabili P1, non esegue questo binario macOS. Non sono stati sostituiti il bundle con un DEV, i provider con risposte simulate o i programmi con shim di test.

Per sbloccare la qualifica occorre un ambiente macOS con stack, modelli, credenziali e porte 11434/47321/47322 propri, oppure una modifica di isolamento del prodotto qualificata con un nuovo candidato. Sono alternative di preparazione, nessuna è stata attivata implicitamente.

## Procedura realmente eseguita

1. Verificati hash ZIP, stato Git/ownership, servizi e risorse protette; conservato [snapshot iniziale](preservation-before.json).
2. Estratto il bundle esatto; applicato esternamente [profilo sandbox](native.sb): rete interamente negata, scritture solo nella directory temporanea propria e `/dev/null`, esecuzione solo del binario Earendel e Python bundled, segnali e accesso al servizio preferenze negati. Nessun file del bundle modificato.
3. [Controprova della protezione](protection-probe.json): scrittura propria riuscita; scrittura esterna, rete verso una porta non condivisa e `/bin/bash` negate. Nessuna richiesta di prova inviata al motore condiviso.
4. Primo avvio protetto: finestra reale, errore prima del setup perché il runner cercava la diagnostica nel percorso log dell'utente, negato dalla protezione. L'harness usava `EARENDEL_DIAGNOSTICS_DIR`, mentre setup richiede `EARENDEL_DIAGNOSTIC_ROOT`. [Log](native-launch.log), [UI/dettagli osservati](native-initial-details.png). Chiusura normale Cmd-Q.
5. Secondo avvio con la variabile corretta verso la directory propria, stesso bundle/profilo: UI «Preparazione interrotta», «Mostra rapporto», diagnostica locale salvata. Il rapporto registra **Operation not permitted: /bin/bash** e uscita 1 prima del setup. [Avvio](launch-correct-diagnostic-root.json), [UI osservata](native-protected-details.png), [eventi reali](setup-diagnostics/events.jsonl). Pannello dettagli aperto ma vuoto nello screenshot; non dichiarata verifica dell'esportazione/Mostra rapporto. Chiusura normale Cmd-Q.
Il log del secondo avvio registra anche `cancellation was not acknowledged on quit`: Cmd-Q ha chiuso il processo, ma non è una prova di ACK/Stop/FIRST recovery, che resta da eseguire nel flusso completo. Gli snapshot AX salvati erano soli messaggi «nessun cambiamento» e sono stati scartati; le immagini e l’output UI osservato in sessione sostengono la descrizione.

6. Dopo entrambe le chiusure: verifica deep/strict firma, staple, Gatekeeper, manifest file/mode/link e SHA ZIP. Poi confronto risorse protette e pulizia.

I due errori sono **provocati dalle restrizioni della prova**, non dimostrano un guasto spontaneo dell'app. Non sono una prova offline riuscita: anche i servizi locali erano negati. I campi `services.available:false` nel rapporto indicano il diniego della sandbox, non un'interruzione dei servizi reali.

## Criteri, prove e risultati

| Criterio | Prova | Esito osservato / atteso |
|---|---|---|
| Identità G01 | [candidate.json](candidate.json), [integrità](post-probe-integrity.json) | PASS: stesso ZIP/source P1; nessuna build |
| Protezione delle risorse | [profilo](native.sb), [probe](protection-probe.json), [eventi](setup-diagnostics/events.jsonl) | PASS per questo avvio: rete e setup mutante negati prima dell'esecuzione |
| Finestra/errore nativi | [Screenshot](native-protected-details.png), rapporto locale | OSSERVATO: finestra e preparazione interrotta veritiera; G06 completo richiede login/chat/backend usabili e resta BLOCKED |
| G07–G13 e parti native G05/G08/G09 | Contratto invariato e tabella precedente | NOT RUN/BLOCKED: nessun Rust/HTML/API/SQLite reale, inferenza, Stop/FIRST success, Save, quick/extended o offline completato sul candidato |
| Firma dopo apertura limitata | [codesign](post-probe-integrity.json), [stapler](post-probe-stapler.log), [Gatekeeper](post-probe-gatekeeper.log) | PASS: tutti exit 0, accepted / Notarized Developer ID |
| Integrità dopo apertura limitata | [confronto](post-probe-integrity.json) con manifest P1 | PASS: 1.725 voci identiche, zero aggiunte/rimozioni/modifiche; solo i 3 pyc originali, nessun bytecode nuovo; ZIP invariato |
| G15 dopo flussi completi | Prove native obbligatorie non disponibili | INCOMPLETO: la precedente riga non sostituisce i controlli da ripetere dopo uso completo |
| Preservazione G16 | [prima](preservation-before.json), [dopo](preservation-after.json) | PASS dei controlli: 4 container condivisi con identità/start/restart/state/health invariati, stesso processo Ollama; 37 archivi con hash invariati. Metadata non equivale a hash di ogni dato personale |
| Pulizia | [inventario](cleanup.json) | PASS: processi propri assenti, lsof senza file aperti, radice temporanea rimossa; nessun container/rete/volume P2 creato |
| Consegna | Baseline e roadmap | NON ESEGUITA: stabile 0.1.21, Applications non sostituita |

## Riuso, limiti e ripresa

Riutilizzare il dossier P1: Docker 452 PASS/64 skip macOS, HOST 759/759, bundle esterno 759/759, provenienza import/resource, notarizzazione e packaging. Riutilizzare le osservazioni negative P2 come evidenza del vincolo; non ripetere avvii protetti identici senza una nuova ipotesi. Restano obbligatorie le prove native previste dal contratto e la verifica d'integrità dopo quei flussi. Una modifica a sorgente/artefatto impone nuova identità e ricontrolli pertinenti.

Rimossi **67.178.850 byte logici** di estrazione e temporanei propri, senza attribuzione di spazio APFS recuperato. Conservati un solo ZIP candidato con SHA, sorgenti/provenienza, prove compatte, dati/modelli/worktree e tutte le versioni stabili/prior. Nessun processo di prova rimane in esecuzione. Gli artefatti storici non sono stati cancellati per simulare un ambiente nuovo.

La sola decisione tecnica essenziale ancora mancante è come fornire l'ambiente nativo separato; il permesso di eseguire P2 è già dato. Nessuna consegna è autorizzata da questa verifica. Il task EAR-102-R02 rimane aperto.
