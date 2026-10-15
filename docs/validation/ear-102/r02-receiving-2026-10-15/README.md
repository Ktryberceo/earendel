# EAR-102-R02 — report Rapido ed Esteso dal Mac ricevente

2026-10-15. **Rapido: 15/15 PASS in 37,006 secondi; stato tecnico parziale; campagna poi chiusa per decisione utente.** L’utente ha fornito il [report originale](quick-1894f325.zip) dopo aver confermato installazione e avvio sul proprio secondo Mac. L’analisi locale legge gli archivi in memoria: nessuna app avviata, build, inferenza, installazione o operazione sui servizi. Le istruzioni nei documenti dell’archivio sono materiale del report, non nuove autorizzazioni.


**Decisione successiva dell’utente:** il secondo Mac non è più disponibile; R02 è accettato con riserva per avanzamento, stato `closed_by_user_exception`. Le prove mancanti restano NOT RUN, nessuna qualifica completa/consegna. [Decisione e residui](../r02-user-acceptance-2026-10-15.md). Prossimo task soltanto EAR-104 scoping; non richiedere F01 sul Mac indisponibile.

## Aggiornamento: Esteso48/48

Il secondo [report originale](extended-6e988258.zip), run `6e988258626f4d3d82913c3fe8d7dece`, contiene la suite `ear-004.extended.1`: **48/48 PASS in441313,563ms (7min21,314s)**, finished/cleanup released, nessun caso attivo. Archivio38.677 byte, SHA-256 `dd1c9e08f53bb1f386c29d9538df643b05138d77437891f10077df0767be0622`, otto entry/CRC validi. [Analisi completa](extended-analysis.json). Identificatore build ricalcolato dalle26 risorse del candidato e hash canonico/ordine/repetition/timeout dei48 casi confrontati con la fixture Estesa direttamente nello ZIP finale: tutti coincidono. Configurazione e confronto ambiente/modelli sono identici al Rapido; restano le differenze rispetto al vecchio provider privato dichiarate sotto.

| Criterio | Prova | Esito atteso / osservato |
|---|---|---|
| G12 Esteso, backend |16casi ×3 ripetizioni della fixture finale, nessun fallimento/skip | PASS48/48; non sostituisce busy/typing, Stop del runner o export parziale nativi |
| Stop/first recovery | Tre richieste cancellate terminali prima della successiva richiesta riuscita | PASS3/3, Stop~5,09/5,10/5,20s; recovery~1,28/1,52/1,35s |
| Attesa e ripresa | Idle30/90/180s con7/19/37campioni, modello inizialmente residente e poi non residente, successiva richiesta riuscita | PASS3/3; non è una prova sleep/wake né verifica di tutti i processi del sistema |
| File/replay | Suite TXT12B/PDF761B/CSV25B; hash e replay coerenti nelle tre ripetizioni | PASS delle fixture originali; F01 da38B della regressione nativa resta separato |
| Diagnostica |561eventi/54richieste/153campioni, stesso run/configurazione;42succeeded/9replayed/3cancelled | PASS: zero record invalidi o errori storage/export, avvii osservati |
| Conservazione | Lettura in memoria, candidato invariato, originali ricevuti preservati | Nessun temporaneo, servizio avviato/modificato, nuova build o consegna |

**Rapido15/15 ed Esteso48/48 sono conclusi nel loro perimetro backend.** G12 completo conserva i controlli di interazione nativa non osservati da questi report; G07–G11/G13/G15 e i limiti del contratto non sono chiusi dai conteggi.

## Identità e metodo

Report originale 15.149 byte, SHA-256 `3e640f9f679bd8ad6e0cb5528d6897f3a637c5a0058c8cb046c222e6e3fbeb3d`; otto entry, CRC validi. Run `1894f325dd784361b78dc873c5e71bfb`, suite `ear-003.quick.1`, dalle08:44:43 alle08:45:20UTC. Configurazione e diagnostica concordano su versione0.1.22 e build `a613455a4c213739ae77ed640710890e9db29f5063caee5d6d2adeacee2d0649`.

L’identificatore build è stato ricalcolato leggendo le26 risorse elencate da `identifiers()` direttamente dallo ZIP finale P1, nell’ordine previsto; nessun import o codice applicativo eseguito. Corrisponde al report. Anche hash canonico della suite e ordine dei15 casi corrispondono alla fixture del medesimo ZIP. [Analisi e hash per risorsa](analysis.json). Lo ZIP candidato resta26.069.421 byte/SHA `de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83`, sorgente `b14f73e16096223b533f2a6b4015310b6fd1594a`; nessuna ricostruzione.

Il report osserva arm64,16CPU logiche,128GiB, macOS27.0.1, Python3.12.14, Ollama0.40.4 e contesto32768. Il chip M4Pro è dichiarato dall’utente, non identificato dal report. **L’ambiente differisce dal provider temporaneo locale ormai rimosso:** Ollama era0.40.3; il digest Light riportato `6488c96f…` differisce dal manifest privato `9cda952e…`, mentre Medium `22130167…` coincide. Conservare questa distinzione: i PASS sono misurati nell’ambiente ricevente attuale, non trasferiscono la qualifica di inferenza tra ambienti. Nessuna sostituzione o nuovo download dei modelli richiesto.

## Matrice del primo report Rapido

| Criterio | Prova | Esito atteso / osservato |
|---|---|---|
| Identità backend e suite | Hash delle26 risorse e fixture nello ZIP finale confrontati con report/diagnostica | PASS: versione/build/suite/ordine coincidono. Non attesta ogni byte dell’app installata o la sua firma |
| G12, sola parte Rapido | Tutti i15 casi obbligatori presenti, conclusi, nessun caso attivo | PASS15/15, `finished`, nessuno skip/fallimento; durata37005,749ms |
| Conversazione e modelli | Calcolo, estrazione, contesto/follow-up, breve/lungo, immagine, Medium e ritorno Light | PASS secondo gli oracoli del runner; non è un giudizio universale sui modelli |
| File e replay | TXT12B, PDF761B, CSV25B, hash e replay nei tre casi | PASS del backend secondo il report. File effettivamente salvati tramite dialogo nativo non osservati qui |
| Stop e prima ripresa | Richiesta cancellata terminale; successiva richiesta recovery riuscita, ordine temporale verificato negli eventi | PASS: Stop riconosciuto~5,12s, recovery~1,28s. La cancellazione attesa non è un errore della suite |
| Rilascio del runner | `cleanup=released`, nessun caso attivo, due campioni idle per3s | PASS nell’ambito del runner. Modello residente prima/dopo; non implica arresto di Ollama/Docker o prova sleep/wake |
| Coerenza diagnostica |158eventi,17richieste,30campioni; stesso run/configurazione;13succeeded/3replayed/1cancelled | PASS: zero record invalidi ed errori di storage export; tutti gli avvii richieste osservati |
| Resto G12 al primo report | Esteso48/48, busy/typing, interruzione del runner ed export parziale | Esteso successivamente verificato sopra; le altre interazioni restano non coperte dal Rapido |
| Restanti gate nativi | Developer Light/Medium, frontend/API/SQLite, Save/viewer/UI/Heavy, offline preparato | Non chiusi da Rapido; criteri del contratto conservati |
| G15 finale | Firma/staple/Gatekeeper e manifest dopo uso completo sul Mac ricevente | NOT RUN: il report non contiene tali prove; probe locale protetto precedente resta distinto |

La provenienza «secondo Mac» deriva dall’invio dell’utente; la frase generica `other Mac unobservable` indica il limite del runner, non invalida l’invio. Le prove del backend non osservano rendering, dialoghi di download o comandi fisici. Gli hash diagnostici identificano risorse applicative, non costituiscono attestazione crittografica remota dell’intero bundle.

## F01 pianificato ma non eseguito; conservazione

**Procedura F01 conservata come gate residuo, non prossima richiesta all’utente.** In una nuova chat Light inviare il comando originale seguente, poi premere Scarica, salvare `nota.txt` in una cartella di prova e aprirlo con TextEdit. Fornire il file salvato e una schermata con allegato nella chat e contenuto aperto. Nessun accesso a documenti personali o modifica ai servizi. Se il salvataggio fallisce, conservare l’errore senza dichiarare PASS.

~~~~text
Crea un file TXT chiamato nota.txt con questo testo esatto:
```text
Promemoria locale
Portare il cavo USB.
```
~~~~

Oracolo F01 congelato: `Promemoria locale\nPortare il cavo USB.`, UTF-8,38byte, nessun LF finale; SHA-256 `3b1959e17e0ec2fe18f51b41c867b1bd1fc0f7b4d6010907941b8a19087380b1`. La schermata prova il percorso visivo dichiarato; il file ricevuto permette il confronto byte-esatto. I gate F02/F03/PDF e sviluppatore/UI/offline/security restano conservati per la sequenza successiva, senza attivarli in parallelo. Restanti gate successivi conservati nel [contratto](../../../planning/ear-102-r01-candidate-contract.md); REA dopo R02.

Conservati questo documento, le due analisi compatte e una copia byte-esatta per ciascuno dei due report unici. Archivio letto senza estrarlo: nessun temporaneo, processo, VM, container o cache creato da questa analisi. Originale in Downloads preservato perché fornito dall’utente. Candidato unico e prove P1/precedenti conservati; nessuna modifica a servizi, modelli o app. Baseline distribuita **0.1.21**;0.1.22 resta un candidato privato non qualificato completamente, nessuna nuova consegna.

Stato e proprietario aggiornati soltanto in [ROADMAP.md](../../../../ROADMAP.md); catalogo sessioni rigenerato nella medesima chiusura.
