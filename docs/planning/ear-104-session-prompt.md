> Fotografia storica dello scoping, concluso2026-10-15. EAR-104-I01 è già attivo e il loop autonomo con successiva consegna qualificata è autorizzato2026-10-16; valgono stato e confini correnti di [ROADMAP.md](../../ROADMAP.md). Questo testo conserva il prompt originale e le restrizioni dell’epoca: non usarlo per riattivare I01, ripetere lo scoping o negare autorizzazioni successive.

Avvia soltanto EAR-104: definisci il primo incremento concreto per integrare REA come capacità fondamentale comune di Earendel e dei suoi motori. Questa sessione consegna il contratto tecnico pronto per implementazione.

### Istruzioni

Comunica in italiano, in modo concreto. Leggi prima ROADMAP.md e AGENTS.md in `/Users/user/Repos/Formray/earendel`: priorità e autorizzazioni correnti prevalgono su questa fotografia. Se EAR-104 non è più il prossimo task, mantienilo come proposta senza attivarlo. Usa un prompt normale; conserva modello e impostazioni, senza aggiungere automaticamente loop o graph.

Ispeziona in sola lettura Git, proprietari, modifiche esistenti, strumenti e risorse pertinenti prima degli interventi documentali. Assumi la proprietà del solo scoping EAR-104 nella roadmap. Preserva lavoro estraneo, servizi condivisi, dati, modelli, worktree protetti, prove e ZIP. Il sorgente del candidato è congelato nel worktree `/Users/user/.codex/worktrees/ear-102-r01-contract/earendel`, branch `codex/ear-102-r02-candidate`: è un riferimento da leggere, non un checkout da cambiare per questa integrazione.

### Contesto verificato e decisioni dell’utente

- REA upstream: https://github.com/morluto/rea. Requisito fondamentale accettato, condiviso da Light/Medium/Heavy; non una skill esclusiva di Codex. Leggi `docs/planning/rea-core-skill.md` e le sezioni pertinenti di `docs/skill-system.md`.
- EAR-102-R02 è `closed_by_user_exception`: il secondo Mac non è ora disponibile e l’utente ha scelto di avanzare. Quick15/15 ed Extended48/48 sono PASS reali; controlli nativi/developer/offline/post-use non svolti restano NOT RUN e accettati con riserva per avanzamento. Leggi `docs/validation/ear-102/r02-user-acceptance-2026-10-15.md`. Non chiedere di ripetere quelle prove per poter fare questo scoping e non inventare una qualifica completa.
- Baseline realmente distribuita0.1.21;0.1.22 resta candidato privato, SHA-256 `de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83`. Nessuna nuova consegna autorizzata.

### Unico risultato e perimetro

Consegna il contratto del percorso: importazione controllata di un’app JavaScript/Electron sintetica o autorizzata → analisi statica locale di una caratteristica → spiegazione con riferimenti verificabili → rapporto esportabile. Senza avviare il target.

Verifica le fonti upstream primarie e congela la versione proposta con commit/digest. Ispeziona il runtime Earendel effettivo e riusa accesso al workspace, job, lifecycle ed export già disponibili. Individua file e punti d’integrazione concreti; scegli e motiva l’adattatore MCP locale o CLI sulla base delle interfacce osservate. Non presumere che un client MCP, Node o i provider necessari siano già inclusi. Distingui istruzioni della skill, strumenti eseguibili e pesi dei modelli.

Definisci prerequisiti, preparazione offline, limiti, licenze/notices e dipendenze da installare nel successivo task di esecuzione. Predisponi una fixture/oracolo descritta con risultati attesi, confini dei percorsi e trattamento inerte delle istruzioni nel target. Specifica le future prove reali Light/Medium, Stop e prima ripresa, errori/prerequisiti, originali invariati e rapporto salvato con hash. Mantieni Heavy, formati nativi, analisi dinamica e ricostruzione come requisiti successivi senza eliminarli.

### Confini di questa sessione

Sono autorizzati ispezione e documentazione. Nessuna installazione/setup globale, nuova VM, download di modelli, inferenza, esecuzione di target, build di prodotto, modifica ai servizi condivisi o al candidato0.1.22, training, sostituzione di Applications o consegna. Gli strumenti REA disponibili in Codex non provano un’integrazione funzionante in Earendel. Evidenzia solo decisioni essenziali mancanti; risolvi autonomamente le scelte ordinarie documentabili.

### Output, verifica e chiusura

Salva un documento tecnico nel repository, collegato dalla scheda EAR-104, con esito atteso, perimetro/esclusioni, interfacce e file interessati, dipendenze/versioni, procedura di qualifica, limiti e tabella **criterio / prova futura / esito atteso**. La pianificazione è completa quando il contratto è concreto e verificabile; implementazione e rilascio rimangono distinti e non sono attivati dalla sola stesura.

Aggiorna ROADMAP.md con stato/proprietario/evidenza, baseline reale e una sola prossima azione. Chiudi soltanto lo scoping se completo; conserva EAR-104 come prossimo se aperto. Rigenera `docs/planning/sessioni-earendel.html` con `python3 scripts/build-session-hub.py`, verifica con `--check` e aggiorna la copia consultabile primaria preservando lavoro estraneo. A fine sessione inventaria e rimuovi solo temporanei propri non necessari, senza prune globale; conserva prove uniche e artefatti. Concludi in italiano con esito, link ai file, verifiche, limiti e prossimo passo.
