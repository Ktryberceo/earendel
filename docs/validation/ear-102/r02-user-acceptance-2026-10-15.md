# EAR-102-R02 — accettazione con riserva e passaggio a REA

2026-10-15. L’utente comunica che non può più eseguire prove sul secondo Mac e chiede: «consideriamo per ora tutto passato e andiamo avanti. fai partire nuova sessione con nuovo prompt strutturato».

Questa decisione chiude **la campagna R02 per avanzamento della roadmap**, stato `closed_by_user_exception`. Le prove non eseguite rimangono **NOT RUN / accettate con riserva per avanzamento**, non diventano PASS tecnici. Non è una qualifica completa, una consegna o un’autorizzazione a distribuire. Nessun requisito accettato è cancellato: i gate residui restano necessari prima di una futura qualifica/consegna e si rivalutano sul relativo artefatto finale. Non chiedere altre prove sul Mac ora indisponibile e non riaprire la campagna per il solo scoping REA.

## Prove conservate e limiti

| Criterio | Prova conservata | Stato tecnico / decisione |
|---|---|---|
| P1 preparazione | [Dossier](r02-preparation-2026-10-15/README.md): Docker452PASS/64skip, host759/759, bundled759/759, provenienza risorse/import | PASS nei perimetri registrati; gli skip macOS non sono PASS |
| Avvio G06 | Conferma dell’utente e build backend legata a26 risorse del candidato | Evidenza parziale, nessuna osservazione locale del normale flusso nativo completo |
| Quick/Extended G12 backend | [Report riceventi](r02-receiving-2026-10-15/README.md),15/15 e48/48, cleanup released; Stop/first recovery e idle/recovery | PASS,37.006s e441.314s, identità/build/fixture verificate |
| G07–G09 finali | Rust Light/Medium con modifica successiva, frontend/API e SQLite sul candidato finale | NOT RUN completo; prove DEV storiche conservate, nessun trasferimento automatico di qualifica |
| G10/G11 e G12 interazioni | Save/viewer TXT F01/F02/F03/PDF, UI/Heavy, busy/typing, Stop runner ed export parziale | NOT RUN completo; F01 richiesto ma nessun file/screenshot ricevuto |
| G13 offline | Workflow preparato del candidato finale con confine rete verificato | NOT RUN; nessuna promessa di installazione/utilizzo offline completo |
| G14 firma/notarizzazione P1 | Developer ID, Apple Accepted e ticket | PASS prima dell’uso nel dossier P1 |
| G15 dopo uso completo | [Apertura protetta locale](r02-native-2026-10-15/README.md) con firma/manifest invariati | Solo probe limitato PASS; controlli dopo uso completo sul secondo Mac NOT RUN |
| G16 preservazione | [Pulizia precedente](r02-vm-2026-10-15/cleanup.json), candidato e prove mantenuti | Risorse proprie temporanee eliminate; nessuna nuova consegna |
| Decisione di avanzamento | Istruzione esplicita dell’utente sopra | Accettato con riserva; R02 non rimane l’attività attiva. Prossimo: EAR-104 scoping REA |

Il candidato0.1.22 resta sorgente `b14f73e16096223b533f2a6b4015310b6fd1594a`, ZIP26.069.421 byte/SHA-256 `de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83`. Unica copia richiesta in `dist/ear-102-r02-candidate-20261015-p1/` del worktree protetto, con sidecar SHA. Baseline distribuita **0.1.21**, artefatti precedenti invariati; aggiornamento manuale fino a EAR-130. La nuova sessione non deve alterare questo candidato per integrare REA.

## Chiusura della sessione

Modifiche soltanto a documentazione e generatore del catalogo. Nessuna inferenza, build, installazione, app avviata, VM o servizio modificato. Nessun temporaneo creato; mantenuti candidato unico, prove compatte e originali inviati dall’utente. La copia consultabile primaria viene aggiornata dopo verifica d’identità, preservando il lavoro estraneo. ROADMAP e HTML costituiscono lo stato corrente; questo documento conserva la decisione e i limiti.
