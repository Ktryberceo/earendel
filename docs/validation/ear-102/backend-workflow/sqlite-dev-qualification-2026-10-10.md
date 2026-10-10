# EAR-102-D03 — qualificazione DEV SQLite, 2026-10-10

La nuova app **Earendel EAR102 D03 SQLite Dev.app** è stata ricompilata e qualificata sul commit pulito `8996f3edf8b344a0f21445803ef6ad8b5f7bc98e`. È una copia DEV separata con firma ad hoc: questa evidenza copre compilazione, test e integrità, senza attestare selezione nativa del database, SQL prodotto dal modello o accettazione B03/D03. La distribuzione resta **0.1.21**; nessuna nuova release o notarizzazione.

## Copia congelata e compilazione

- App: `/private/tmp/earendel-ear102-developer-20261010/Earendel EAR102 D03 SQLite Dev.app`; bundle ID unico `com.formray.earendel.ear102d03sqlitedev`.
- Due estrazioni indipendenti dello stesso `git archive`: `frozen-source` per HOST e `test-harness` per bundled, entrambe fuori dal repository. Tutti i **608 file tracciati** coincidono prima/dopo con il checkout pulito.
- Clone APFS della precedente D02 Partial Sources, con **66 Resources** sostituite dai byte correnti, incluso `developer_data.py`. Ogni risorsa coincide con sorgente e harness.
- Compilazione effettiva dei cinque Swift correnti: ChatPolicy, SetupView, VerificationWindow, DeveloperWindow e EarendelWindow. Il nuovo binario differisce da quello del clone; non è stato ereditato.
- Trasformazioni limitate alla directory di compilazione nativa: porte fixture 47521/47522, percorsi privati separati e setup preparato che restituisce 0. La preview continua a negare entrambe le coppie di porte di controllo, produzione e fixture. Sorgenti congelati e harness rimangono identici al commit.
- Nessuna credenziale creata dal qualificatore. Nessun avvio di UI, listener, setup o inferenza durante la qualificazione.

## Risultati osservati

| Controllo | Risultato |
|---|---|
| Suite completa HOST, Python `-B` | **640/640 PASS**, 106,083 s; PID 43740 |
| Suite completa con il Python del nuovo bundle, `-B` | **640/640 PASS**, 118,835 s; PID 48955 |
| JavaScript download links / literal input / window identity | **3/3 PASS** |
| Compilazione Swift nativa corrente | PASS, 7,449 s |
| Compilazione ed esecuzione ChatPolicyCheck | PASS |
| Sintassi shell | **14/14 PASS**; nessuno script di setup/installazione eseguito |
| Firma ad hoc `codesign --verify --deep --strict` | PASS prima e dopo i test |
| Manifest del bundle | **1738 file** identici al sigillo prima/dopo |
| Copie DEV precedenti | **14 qualificate + 1 Selector con firma già fallita**, tutte preservate byte per byte; la copia fallita non è stata rifirmata |
| Cleanup | Tutti i **29 gruppi** dei comandi propri ripuliti; controllo indipendente finale senza gruppi osservabili |

`PYTHONDONTWRITEBYTECODE=1` e `PYTHONNOUSERSITE=1` sono ereditati dai subprocess. Nessun timeout, fallimento o retry nel qualificatore. I test includono le fixture SQLite fisiche e il sandbox host; queste verifiche restano distinte dalla campagna nativa e dal modello.

## Hash e preservazione

| Elemento | SHA-256 |
|---|---|
| Binario Swift sigillato | `12c7fe525a75da4083145acc9762b7ee7c11f7410daaecb993ae58fbd0b36111` |
| Manifest sigillato | `edaba1bae3beb7d1be493a9c3f826408cd3320234d8fdb20ce766c7ff807677f` |
| Archivio sorgenti congelato | `1f35481d24ef6ebe67134b85b7d6a3d8fd4690a52fbaf22b2b150d42ae4e5e47` |
| Helper eseguito | `a15839763117b2831fc40245871c04a71e0ea19b1ad5ec41e4cab0479d1e03d5` |
| Summary originale esterno | `76e6459c0ede15556c6a58b4c2b3fa45dea3a4417eab6d839322e33ca4a5574a` |
| Fixture nativa precedente, invariata | `20cdc534b12963f055df22a31b6e372f70ac78dced7cc227570d26e260f2151d` |

## Evidenza conservata e limiti

[Summary](../../../../output/ear-102/sqlite-dev-qualification-2026-10-10/summary.json), [provenienza della copia](../../../../output/ear-102/sqlite-dev-qualification-2026-10-10/copy-provenance.json) e [controllo igiene](../../../../output/ear-102/sqlite-dev-qualification-2026-10-10/evidence-hygiene.json) accompagnano manifest prima/dopo, provenienza delle Resources/Swift e log dei 29 comandi completati.

Sono stati copiati solo 45 file statici con allowlist esplicita; indice e controllo igiene portano il totale a 47. Tre JSON omettono i campi dei percorsi di credenziali private: l'indice conserva SHA originale e SHA copiato. Nessun file della fixture privata, credenziale, chiave, sorgente generato dal modello o contenuto del progetto attivo è stato letto o copiato. Il controllo non trova percorsi della fixture privata, valori Bearer o JWT.

L'attivazione successiva dell'app, la selezione/copia nativa, la migrazione effettiva prodotta da Medium e rollback/primo retry appartengono a evidenza distinta gestita dal root. Questo documento non attribuisce a quei flussi un PASS né chiude EAR-102-D03.
