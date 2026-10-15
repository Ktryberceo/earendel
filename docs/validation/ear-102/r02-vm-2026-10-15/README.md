# EAR-102-R02 — preparazione temporanea chiusa, prova sul secondo Mac

2026-10-15. **R02 rimane aperto.** L’utente ha scelto il proprio secondo Mac, sul quale Earendel era già installato, e ha poi confermato «installato e partito» dopo il collegamento allo ZIP candidato. Questa è una conferma dell’utente dell’avvio, non la prova di tutti i flussi o dell’identità del backend. Il prossimo riscontro richiesto è il report esportato della verifica Rapida avviata dalla UI nativa.

## Artefatto e destinazione

È stato fornito per **prova privata**, senza ricostruirlo, lo stesso `Earendel-0.1.22.zip` di P1: 26.069.421 byte, SHA-256 `de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83`, sorgente `b14f73e16096223b533f2a6b4015310b6fd1594a`. Firma/notarizzazione e prove P1 restano nel [dossier originale](../r02-preparation-2026-10-15/README.md). Nessuna nuova build o modifica al bundle. La baseline **distribuita resta 0.1.21**: l’accesso al candidato per collaudo non è una consegna qualificata o un aggiornamento automatico.

L’utente riferisce secondo Mac Apple Silicon M4 Pro, 128 GB RAM, macOS aggiornato e Earendel già funzionante; hardware/versioni non ispezionati direttamente. [Handoff e conferma](second-mac-handoff.json). Riutilizzare l’installazione e i modelli presenti. Non richiedere VM, reinstallazioni globali o nuovi download per il solo avvio. Gli eventuali prerequisiti Rust/Node/SDK per le specifiche prove sviluppatore vanno controllati sul Mac effettivo e installati solo se mancanti.

Prima indicazione inviata: chiudere normalmente la copia già aperta, estrarre il candidato in cartella separata senza sostituire Applications e aprire quell’app. Dopo la conferma di avvio, istruzione: **Earendel → Verifica Earendel… → Rapido → Avvia verifica**, nessuna generazione concorrente, poi **Esporta report…**. Il report contiene identificatori app/build/runtime, confronto ambiente/modelli ed esiti per caso; atteso 15/15 con cleanup completato. Non è stato ancora ricevuto o interpretato alcun report da questo Mac.

## Preparazione svolta prima della scelta del secondo Mac

L’utente aveva esplicitamente autorizzato VM Parallels per risolvere l’isolamento. La preparazione locale seguente è stata eseguita, poi fermata quando l’utente ha indicato il Mac già disponibile. Non serve alla ripresa sul secondo Mac e **tutte le risorse temporanee sono state rimosse**.

| Criterio | Prova | Esito e limite |
|---|---|---|
| Parallels disponibile | [Ambiente](environment.json) | Versione effettiva27.0.3, licenza Pro esistente attivata con credenziali già predisposte; nessun acquisto o segreto nei report |
| Fonte modelli propria | [Provenienza](private-model-provenance.json) | Quattro required clonati con APFS in radice propria e digest dei blob verificati; nessun Heavy/pull/modifica allo store originale |
| Provider proprio | [Identità](private-provider.json), [canary](private-provider-capability.json), [runtime](private-provider-runtime.log) | Solo127.0.0.1:11435, Ollama0.40.3/MetalM2Max, contesto richiesto32768; generazione Light canary terminale~12s. Non è una prova del workflow Earendel e non riusa falsamente il vecchio runtime0.35.1 |
| Restrizioni provider | [Preflight fallito](private-provider-preflight-failed.json), [profilo corretto](private-provider.json) | Primo profilo non accettato prima dell’esecuzione; corretto `remote ip localhost:*`. Scritture solo root propria, uscita rete limitata al loopback. Nessun segnale/configurazione/comando al servizio condiviso11434 |
| Linux propria | [Identità immagine](linux/image-identity.json), [boot/SSH](linux/ssh-first-probe.json), [stato guest](linux/guest-before-shutdown.json) | UbuntuARM64 verificata, VM4GB/2CPU, disco24GiB sparse, condivisioni spente; SSH reale e Docker guest attivo. Nessun container o inferenza nel guest |
| Preparazione disco Linux | [Errori](linux/disk-import-failure-checkpoint.json), [correzione formato](linux/native-disk-proof.json) | Due import VMDK falliti conservati; disco nativo Plain popolato con raw Canonical ha avviato al primo boot. Nessuna modifica al prodotto |
| macOS temporanea | [Stop/ownership](macos-vm-stop.json), [stato successivo](macos-vm-process-stop.json) | Download ufficiale26.637.307.067B; VM generata dall’assistente entrata in starting. Stop CLI prima fallito/transitorio; poi arresto osservato e delete riuscito. Nessun avvio di Earendel o test nel guest macOS |
| Tool per guest | [Preparazione](guest-preparation.json), [provenienza compilatori](guest-compiler-provenance.json) | CLI Docker reale/Node ufficiale e archivi di Rust/SDK Apple preparati soltanto in temporanei, poi rimossi. Nessuna installazione aggiuntiva sul Mac principale |
| Pulizia | [Linux](linux/cleanup.json), [complessiva](cleanup.json) | Entrambe le VM eliminate per UUID/proprietà dopo stop, registry vuoto, provider chiuso, nessun file aperto prima delle rimozioni; root propria, installer, modelli clonati, tool, credenziali sintetiche e app espansa rimossi |

Gli archivi sparse e i cloni APFS hanno dimensione logica diversa dallo spazio fisico recuperabile: non attribuire tutto il delta disco alla pulizia. Parallels preesistente e licenza/account rimangono; nessun comando del task ha modificato o riavviato i servizi condivisi; dati, modelli originali, worktree e versioni precedenti non sono stati rimossi. Il confronto finale rileva però nuovi timestamp di avvio dei quattro container alle08:26:47UTC, prima del boot Linux e della VM macOS: stessi ID, tutti running/healthy. Il [log Docker](docker-lifecycle-observation.json) registra un aggiornamento4.94.0 alle08:26:08UTC, coerente temporalmente con i nuovi avvii; chi ha attivato l’aggiornamento non è stabilito e nessun comando del task lo ha richiesto. Non dichiarare metadati invariati. Vedi [confronto completo](shared-metadata-after.json). Restano il solo candidato richiesto con SHA e prove compatte.

## Prove da completare

Il report Rapido servirà anche a legare versione/build/backend e ambiente effettivamente in uso. La conferma di avvio non chiude automaticamente G06. Restano, secondo il [contratto](../../../planning/ear-102-r01-candidate-contract.md), i flussi sviluppatore/frontend/backend, regressioni native, quick/extended, offline preparato e firma/integrità dopo uso completo. Riutilizzare le prove P1 e le evidenze storiche solo nel loro perimetro; nessun conteggio della preparazione VM sostituisce questi gate.

Nessuna qualificazione completa o consegna viene dichiarata. **Unica prossima azione: EAR-102-R02, acquisire il report Rapido e proseguire i gate nativi sul secondo Mac. REA dopo.** Priorità, proprietario e stato restano in [ROADMAP.md](../../../../ROADMAP.md).
