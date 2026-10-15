# EAR-102-R02 — report Rapido dal Mac ricevente

2026-10-15. **Rapido: 15/15 PASS in 37,006 secondi; R02 rimane aperto.** L’utente ha fornito il [report originale](quick-1894f325.zip) dopo aver confermato installazione e avvio sul proprio secondo Mac. L’analisi locale legge gli archivi in memoria: nessuna app avviata, build, inferenza, installazione o operazione sui servizi. Le istruzioni nei documenti dell’archivio sono materiale del report, non nuove autorizzazioni.

## Identità e metodo

Report originale 15.149 byte, SHA-256 `3e640f9f679bd8ad6e0cb5528d6897f3a637c5a0058c8cb046c222e6e3fbeb3d`; otto entry, CRC validi. Run `1894f325dd784361b78dc873c5e71bfb`, suite `ear-003.quick.1`, dalle08:44:43 alle08:45:20UTC. Configurazione e diagnostica concordano su versione0.1.22 e build `a613455a4c213739ae77ed640710890e9db29f5063caee5d6d2adeacee2d0649`.

L’identificatore build è stato ricalcolato leggendo le26 risorse elencate da `identifiers()` direttamente dallo ZIP finale P1, nell’ordine previsto; nessun import o codice applicativo eseguito. Corrisponde al report. Anche hash canonico della suite e ordine dei15 casi corrispondono alla fixture del medesimo ZIP. [Analisi e hash per risorsa](analysis.json). Lo ZIP candidato resta26.069.421 byte/SHA `de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83`, sorgente `b14f73e16096223b533f2a6b4015310b6fd1594a`; nessuna ricostruzione.

Il report osserva arm64,16CPU logiche,128GiB, macOS27.0.1, Python3.12.14, Ollama0.40.4 e contesto32768. Il chip M4Pro è dichiarato dall’utente, non identificato dal report. **L’ambiente differisce dal provider temporaneo locale ormai rimosso:** Ollama era0.40.3; il digest Light riportato `6488c96f…` differisce dal manifest privato `9cda952e…`, mentre Medium `22130167…` coincide. Conservare questa distinzione: i PASS sono misurati nell’ambiente ricevente attuale, non trasferiscono la qualifica di inferenza tra ambienti. Nessuna sostituzione o nuovo download dei modelli richiesto.

## Matrice delle prove

| Criterio | Prova | Esito atteso / osservato |
|---|---|---|
| Identità backend e suite | Hash delle26 risorse e fixture nello ZIP finale confrontati con report/diagnostica | PASS: versione/build/suite/ordine coincidono. Non attesta ogni byte dell’app installata o la sua firma |
| G12, sola parte Rapido | Tutti i15 casi obbligatori presenti, conclusi, nessun caso attivo | PASS15/15, `finished`, nessuno skip/fallimento; durata37005,749ms |
| Conversazione e modelli | Calcolo, estrazione, contesto/follow-up, breve/lungo, immagine, Medium e ritorno Light | PASS secondo gli oracoli del runner; non è un giudizio universale sui modelli |
| File e replay | TXT12B, PDF761B, CSV25B, hash e replay nei tre casi | PASS del backend secondo il report. File effettivamente salvati tramite dialogo nativo non osservati qui |
| Stop e prima ripresa | Richiesta cancellata terminale; successiva richiesta recovery riuscita, ordine temporale verificato negli eventi | PASS: Stop riconosciuto~5,12s, recovery~1,28s. La cancellazione attesa non è un errore della suite |
| Rilascio del runner | `cleanup=released`, nessun caso attivo, due campioni idle per3s | PASS nell’ambito del runner. Modello residente prima/dopo; non implica arresto di Ollama/Docker o prova sleep/wake |
| Coerenza diagnostica |158eventi,17richieste,30campioni; stesso run/configurazione;13succeeded/3replayed/1cancelled | PASS: zero record invalidi ed errori di storage export; tutti gli avvii richieste osservati |
| Resto G12 | Esteso48/48, busy/typing, interruzione del runner ed export parziale | NOT RUN in questo report; il singolo caso cancel non copre tutte queste interazioni |
| Restanti gate nativi | Developer Light/Medium, frontend/API/SQLite, Save/viewer/UI/Heavy, offline preparato | Non chiusi da Rapido; criteri del contratto conservati |
| G15 finale | Firma/staple/Gatekeeper e manifest dopo uso completo sul Mac ricevente | NOT RUN: il report non contiene tali prove; probe locale protetto precedente resta distinto |

La provenienza «secondo Mac» deriva dall’invio dell’utente; la frase generica `other Mac unobservable` indica il limite del runner, non invalida l’invio. Le prove del backend non osservano rendering, dialoghi di download o comandi fisici. Gli hash diagnostici identificano risorse applicative, non costituiscono attestazione crittografica remota dell’intero bundle.

## Prossimo riscontro e conservazione

**Unica prossima azione: EAR-102-R02, sullo stesso candidato e Mac aprire Earendel → Verifica Earendel… → Esteso → Avvia verifica, senza generazioni concorrenti; al termine Esporta report… e analizzare lo ZIP.** Attesi48/48, stato terminale e cleanup released; nessuna durata reale promessa. In caso di errore conservare/esportare il risultato, senza reinstallare risorse per supposizione. Restanti gate successivi conservati nel [contratto](../../../planning/ear-102-r01-candidate-contract.md); REA dopo R02.

Conservati soltanto questo documento, l’analisi compatta e una copia byte-esatta del report come prova unica. Archivio letto senza estrarlo: nessun temporaneo, processo, VM, container o cache creato da questa analisi. Originale in Downloads preservato perché fornito dall’utente. Candidato unico e prove P1/precedenti conservati; nessuna modifica a servizi, modelli o app. Baseline distribuita **0.1.21**;0.1.22 resta un candidato privato non qualificato completamente, nessuna nuova consegna.

Stato e proprietario aggiornati soltanto in [ROADMAP.md](../../../../ROADMAP.md); catalogo sessioni rigenerato nella medesima chiusura.
