# EAR-102-R02 — Verifica dell'ambiente prima del candidato

Sessione: 2026-10-15. R02 attivato esplicitamente dall'utente; owner Codex/session 01a13c43-2fe7-7983-8143-233c22077159, branch codex/ear-102-r02-candidate nel worktree già allegato /Users/user/.codex/worktrees/ear-102-r01-contract/earendel. Fonte iniziale ccebdeb3264d17a88564a6f15a263cdf6bc2c671, pulita prima della registrazione del task. Il worktree storico developer resta in sola lettura. Priorità e prossima azione sono in [ROADMAP.md](../../../ROADMAP.md).

**Esito: prerequisito ambiente non soddisfatto; candidato non costruito e non qualificato.** La disponibilità di un Mac/VM separato resta un'informazione essenziale da fornire. L'autorizzazione R02 è valida e conservata; non serve riattivare lo stesso task. Distribuzione esclusa.

## Vincolo applicato

Il [contratto R01](../../planning/ear-102-r01-candidate-contract.md), Dipendenze5, richiede: “Serve un ambiente di qualifica isolato già predisposto che permetta i flussi con il bundle finale intatto e credenziali sintetiche.” La scheda R02 richiede di risolvere questo prerequisito prima di build/inferenze, senza installare una VM o interrompere servizi condivisi implicitamente.

Sul Mac corrente avviare l'app finale non equivale a una prova in sola lettura. Non è stato tentato per dimostrare il problema: l'effetto è rilevato nel codice di avvio, evitando la mutazione dello stack.

## Osservazioni attuali

| Criterio | Prova raccolta | Esito |
|---|---|---|
| G02 ambiente locale | Listener Ollama PID1089 su127.0.0.1:11434; Docker PID1103 su127.0.0.1:47322. Nessun listener osservato sulle47321/47421/47422/47521/47522. Il risultato lsof include exit1 per la selezione di porte assenti, non implica assenza dei listener elencati | Stack condiviso presente; nessun ambiente nativo isolato identificato |
| Stato Docker | I quattro container Earendel condivisi sono running/healthy secondo Docker, con ID/StartedAt/restart-count registrati. Non è un nuovo controllo funzionale HTTP né una prova di qualifica | Metadati osservati, servizi preservati |
| Vecchie fixture | Nessun container earendel-ear102-offline/relay o earendel-ear101-fixture nell'inventario corrente. Restano volume earendel-ear102-linux-data e reti offline; la radice /private/tmp/earendel-ear102-developer-20261010 è assente | Resti persistenti non equivalgono a una fixture/macOS nativa pronta; non riavviati né cancellati |
| VM locali note | Parallels26.4.0 installato; query registri VM riuscita e lista vuota. Nessun bundle VM nelle directory standard Parallels controllate; UTM/Tart/Lima/Colima/VMware non individuati nei percorsi/comandi verificati | Nessun ambiente macOS già predisposto verificato da questi inventari. Non si afferma che un Mac remoto o un percorso non indicato non possa esistere |
| G06 avvio bundle finale | Analisi avvio/setup, chiave nativa e controlli configurativi riportata sotto; confronto specialistico indipendente in sola lettura concorde | BLOCKED prima di build/app launch/inferenza |
| Preservazione | Tutti37 ZIP/DMG del precedente inventario ancora presenti con SHA-256 identico, inclusa stabile0.1.21 SHA0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24 | Sottocontrollo preservazione riuscito; non è un PASS complessivo G16 o una nuova release |

Il [record macchina](r02-environment-2026-10-15.json) conserva timestamp UTC, comandi selettivi, inventari, hash del codice rilevante e dei37 archivi, limiti dell'ispezione e stati dei gate. Nessun dump .env o credenziale è incluso. La prima query Parallels aveva il campo non supportato os; la query corretta uuid,name,status ha restituito lista vuota. Questo errore diagnostico non ha modificato VM o servizi.

## Perché i controlli disponibili non bastano

- [EarendelWindow.swift](../../../packaging/EarendelWindow.swift),229–236: ogni apertura avvia prepare/runSetup prima della chat. Le richieste native chat/login/progetti usano127.0.0.1:47321; non è stato individuato un override delle porte nel client di produzione.
- [mac-setup.sh](../../../scripts/mac-setup.sh),351–364 e617–626: anche con stack pronto vengono eseguiti prepare_models, installazione script/loader, controllo listener/resident e configurazione chat. prepare_models termina i processi Python corrispondenti a resident_model.py hold senza filtro di appartenenza a questa fixture; poi la preparazione può scaricare/caricare modelli. Non basta che oggi non esista un monitor di quel tipo: il percorso resta mutante e raggiunge il motore condiviso.
- [mac-setup.sh](../../../scripts/mac-setup.sh),453–475: gli altri percorsi di avvio possono avviare Compose o container Earendel con nomi condivisi. Non sono stati eseguiti.
- [task_loop.py](../../../scripts/task_loop.py),42,87–93 e [mac-setup.sh](../../../scripts/mac-setup.sh),113–118,134: il backend dispone di EARENDEL_CHAT_UPSTREAM e può riusare un listener già della revisione corretta. Perciò il solo47322 occupato non dimostra impossibilità. Tuttavia setup può forzare47322 e continua la preparazione mutante; questi controlli parziali non rendono il bundle finale isolato.
- [DeveloperWindow.swift](../../../packaging/DeveloperWindow.swift),490–501 e [developer_sessions.py](../../../scripts/developer_sessions.py),279–284: il backend può isolare progetti/chiave tramite variabili; il client nativo legge la chiave dalla home effettiva. EARENDEL_ROOT cambia alcune radici/account, senza isolare automaticamente porte, chiave e preparazione globale.
- La DEV storica usava trasformazioni porte/auth/key e prepared_setup registrate nel provenance già verificato da R01. Ricostruirla come DEV non soddisfa la prova del bundle finale intatto; patchare il binario firmato o saltare setup altererebbe l'oggetto del gate.

## Stato della qualifica

G02/G06 sono **BLOCKED** per il prerequisito ambiente. G01 è soltanto identificazione della fonte iniziale; manca ancora il congelamento del candidato. Tutti gli altri gate finali G01/G03–G05/G07–G16 restano **NOT RUN**, con la preservazione archivi registrata separatamente. Nessun test HOST/bundled, flusso nativo, inferenza, build, firma, invio Apple o controllo post-use è stato eseguito in questa sessione. Nessun candidato fallito viene inventato: non esiste un nuovo ZIP R02.

La scelta più piccola per riprendere è un Mac Apple Silicon o una VM macOS già preparata, con home/porte/stack/toolchain/modelli e credenziali sintetiche propri, accessibile per prove native e senza collegamenti mutanti alle risorse condivise. È stata chiesta all'utente l'identità dell'ambiente disponibile e la modalità di accesso; non è stata richiesta una riconferma dell'autorizzazione R02. Se l'ambiente non esiste ancora, la sua preparazione/installazione richiede una decisione di perimetro distinta, come previsto dal contratto.

Prossima azione: mantenere EAR-102-R02 e verificare l'ambiente indicato prima di qualsiasi build/inferenza. Nessuna sostituzione Applications, modifica di servizi/modelli condivisi o consegna. Baseline distribuita invariata0.1.21; criteri R01 e requisiti futuri conservati.
