# REA — capacità fondamentale di Earendel

Requisito esplicito dell’utente, 2026-10-15: integrare [morluto/rea](https://github.com/morluto/rea) come skill fondamentale di Earendel e dei suoi motori. È un requisito di prodotto accettato, non un suggerimento facoltativo. Stato, proprietario, attivazione e ordine sono soltanto in [ROADMAP.md](../../ROADMAP.md), ID **EAR-104**. Questo documento definisce il requisito tecnico; non certifica un’integrazione già disponibile.

## Risultato atteso

Earendel deve poter usare REA per comprendere software e artefatti esistenti, spiegare come funziona una caratteristica con prove verificabili e usare quelle prove nel successivo lavoro di sviluppo. La capacità deve appartenere al sistema comune di strumenti/skill, accessibile ai motori Light, Medium e Heavy secondo capacità e risorse realmente verificate; non dipendere dall’installazione personale di REA in Codex o da un provider cloud. Il requisito non implica training o modifica dei pesi.

## Base tecnica osservata

Fonti upstream consultate il 2026-10-15; riferimento ripetibile: commit [`c1fd496e6a1d3a08b30ee0f2157e827bb1049b58`](https://github.com/morluto/rea/commit/c1fd496e6a1d3a08b30ee0f2157e827bb1049b58). Versione dichiarata nel package: `rea-agents` 6.5.0; non verificata l’equivalenza tra questo commit e il pacchetto pubblicato. La versione d’integrazione andrà congelata con digest prima dell’esecuzione.

- [README](https://github.com/morluto/rea/blob/c1fd496e6a1d3a08b30ee0f2157e827bb1049b58/README.md): REA espone strumenti locali attraverso MCP/CLI; istruzioni della skill e strumenti eseguibili sono componenti distinti. Analisi statica JavaScript/Electron e analisi nativa hanno prerequisiti diversi; la seconda può richiedere Hopper, Ghidra o IDA. Le operazioni dinamiche possono eseguire il target.
- [Installazione](https://github.com/morluto/rea/blob/c1fd496e6a1d3a08b30ee0f2157e827bb1049b58/docs/installation.md): setup registra client e istruzioni; ciò non integra automaticamente un nuovo client Earendel. Preferire un adattatore locale sotto il controllo del prodotto, senza riscrivere configurazioni personali degli altri client.
- [Contratti MCP](https://github.com/morluto/rea/blob/c1fd496e6a1d3a08b30ee0f2157e827bb1049b58/docs/mcp-contracts.md): base da verificare per schemi, disponibilità, sessioni e risultati. La scelta trasporto/adattatore rimane da provare sul runtime Earendel.
- [Package](https://github.com/morluto/rea/blob/c1fd496e6a1d3a08b30ee0f2157e827bb1049b58/package.json): Node `^22.19.0 || ^24.11.0 || >=26.0.0`; SHA-256 del file letto `b478c433bee137d37e3f66a809fa76b82fcdea88bc37b8ee3bec996cd27acd72`.
- [Licenza MIT](https://github.com/morluto/rea/blob/c1fd496e6a1d3a08b30ee0f2157e827bb1049b58/LICENSE) per il codice REA; dipendenze e strumenti esterni mantengono termini propri. Verificare inventario e notices prima del bundling, senza presumere licenze dei provider incluse.

Non è stato eseguito setup, installazione, analisi di target o inferenza. La presenza di REA negli strumenti di questa chat non prova che Earendel lo sappia usare.

## Integrazione da progettare

1. **Skill e routing:** istruzioni versionate per selezione del target, domanda concreta, ricerca mirata, raccolta di prove e limiti. Caricare solo gli schemi necessari; integrare la selezione nella richiesta normale, senza imporre una nuova chat o un motore separato.
2. **Strumenti locali:** adattatore verso REA con versione fissata, controlli degli argomenti e dei percorsi, timeout e proprietà dei processi. Valutare MCP locale oppure CLI con output strutturato; non fissare oggi un’interfaccia che il runtime non ha dimostrato.
3. **Accesso ai materiali:** usare selezione/import del progetto e confini di autorizzazione Earendel; preservare originali e analizzare copie quando necessario. Lettura statica e avvio/debug del programma sono operazioni distinte. La disponibilità di una skill non autorizza esecuzioni o accessi ulteriori.
4. **Risultati:** riportare identità/hash del target e degli strumenti, operazioni, Evidence ID/riferimenti, osservazioni, inferenze e punti sconosciuti; permettere consultazione/esportazione delle prove. Una decompilazione non è il sorgente originale né prova di equivalenza funzionale.
5. **Lifecycle comune:** progresso, Stop, chiusura delle sole sessioni/processi propri, errore di prerequisito veritiero, prima richiesta successiva riuscita e riuso delle prove corrispondenti. Nessun riavvio di servizi condivisi o download implicito di provider/modelli.
6. **Offline e packaging:** funzionamento locale dopo preparazione da verificare; inventariare Node, pacchetto, provider, licenze e cache. Evitare `npx @latest` durante il normale uso offline. Preparazione iniziale e trasferibilità restano distinte e collegate a EAR-140.

## Primo incremento contrattualizzato

Il [contratto statico EAR-104](ear-104-static-contract.md) fissa interfacce CLI, pin npm/Node distinti dal commit sorgente, file runtime, fixture/oracolo e prove future. È documentazione pronta per implementazione, non integrazione eseguita; attivazione soltanto in roadmap.

**Una domanda su un’app JavaScript/Electron sintetica o autorizzata, analizzata staticamente senza avviarla:** importazione → inventario → individuazione di una caratteristica → spiegazione con riferimenti verificati → esportazione del rapporto.

Questo riduce le dipendenze del primo adattatore; non riduce l’obiettivo fondamentale. Binari nativi, ricostruzione e verifica del comportamento, altri formati, osservazione dinamica e uso da tutti i motori restano requisiti successivi da qualificare. Heavy non va scaricato o avviato per questa sola registrazione; una capacità non provata rimane esplicitamente da verificare.

| Criterio | Prova richiesta | Esito atteso |
|---|---|---|
| Identità ripetibile | Versione/digest REA, Node, istruzioni, fixture e target | Stessa provenienza nei job e nel rapporto; nessun aggiornamento implicito |
| Uso reale dal motore | Richiesta Light e Medium con log delle chiamate effettive all’adattatore | Strumenti realmente invocati e risultato legato al target, senza risposta inventata; Heavy separato se non disponibile |
| Analisi corretta | Fixture nota con entry point, modulo e caratteristica scelti prima del test | Riferimenti e catena individuati corrispondono ai file reali; incognite esplicite |
| Confini | Percorso fuori progetto, symlink, dipendenza mancante, target non supportato | Rifiuto/prerequisito concreto, originali invariati, nessun fallback cloud o esecuzione del target |
| Stop e ripresa | Cancellazione durante analisi, inventario processi/sessioni, successiva domanda | Risorse proprie chiuse, nessun servizio condiviso toccato, prima ripresa riuscita |
| Output e offline preparato | Rapporto esportato e riaperto con hash; prova con rete negata e risorse locali pronte | Prove consultabili e workflow concluso senza fetch; installazione offline da zero non dichiarata |
| Qualifica/distribuzione | Test final-bundle e prove native, firma/notarizzazione/Gatekeeper dopo uso | Capacità dichiarata disponibile solo dopo verifica; rilascio e consegna separati |

## Dipendenze ed esclusioni

Riutilizzare workspace/accesso controllato e lifecycle EAR-102; verificare l’effettivo supporto degli strumenti strutturati nel runtime, non presumere un client MCP già implementato. Non cambiare il candidato EAR-102-R02 per aggiungere REA. Nessun nuovo modello, training, servizio remoto, installazione globale, analisi di software personale, esecuzione dinamica o release è attivato da questa registrazione. L’implementazione richiede una scheda delimitata dopo il task corrente, secondo la roadmap aggiornata.
