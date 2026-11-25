# Earendel · consegna a Claude, 24 novembre 2026

## Dove riprendere

La release final29 e il lavoro sulle consegne HTML sono due stati diversi. La release integrata è descritta in [next-session-2026-11-24.md](next-session-2026-11-24.md). Le modifiche alla consegna sono nel ramo locale `ai/lavori-veloci`. Il candidato prima della prova del gattino è `6251e771`. Non installare in /Applications e non cambiare modelli predefiniti o memory_mode.

## Evidenza riproducibile sul Mac

L’SSD contiene un’unica cartella di campagna: `/Volumes/M2 990 PRO/Earendel-bench-2026-11-24`.

- `gattino-3d/request.txt` è la richiesta identica per Inkling 2 Mini Q8_0 e Qwen3.6 35B-A3B Q8_0 con MTP. Finestra 32.768, un solo server alla volta, MacBook Pro M2 Max da 64 GB. Il percorso usa il job runner Rust con traduzione locale in streaming. Questo giro non misura invio e download dalla chat Swift.
- Per ogni modello, `profile.json` identifica il GGUF e il suo hash, `calls/` registra le richieste, `tokens.jsonl` le chiamate completate, `host-events.jsonl` i progressi e `pressure.jsonl` la pressione di memoria. `project/` contiene i file davvero scritti. Le richieste interrotte non hanno necessariamente un totale token finale.
- Baseline Inkling 2 Mini Q8_0 su `6251e771`. Prima scrittura a **1.767,1 s** (stima da mtime), una pagina di **24.484 byte** in `gattino-3d/inkling/project/index.html`. La prova è stata interrotta su richiesta di Giuseppe dopo la scrittura, prima del risultato terminale. Nessuna prova Qwen sulla vecchia versione. Il browser offline ha verificato gomitolo che rotola, risveglio, accovacciamento e salto, orbita e replay. Nel salto le zampe anteriori si allungano visibilmente. Clip H.264 da 19 s in `gattino-3d/video/baseline-inkling/Inkling-2-Mini-kitten-3D.mp4`, con ricevuta `results.json`.
- I primi tre passaggi hanno consumato 88,1 + 81,5 + 65,0 s. Due turni hanno raggiunto il limite di ragionamento prima di emettere la chiamata. Il turno che ha scritto il file ha impiegato **815,25 s** per 15.283 token. L’host ha ricevuto la chiamata a write_file completa alla fine del turno. Ricevuta del tentativo in `gattino-3d/inkling/receipt.json`.
- Sul ramo `ai/lavori-veloci`, commit `90322ae5`, il nuovo progetto con richiesta esplicita di singola pagina HTML senza allegati procede direttamente al contratto di accettazione. I progetti esistenti e i programmi che leggono HTML conservano il brief. Il test di regressione prima falliva sul costo di preparazione e poi è passato. Log sotto `gattino-3d/brief-red-release.log` e `brief-green.log`; compilazione a nice 15 con due job, load medio iniziale 6,09.
- Il registro mostra 67,1 s per leggere 7.567 token e 63,1 s per leggerne 10.469, in due chiamate diverse con zero token riutilizzati riportati. Il payload del server abilitava cache_prompt. Questo dato non stabilisce la causa del mancato riutilizzo.
- La ricerca già pubblicata con i benchmark separati e il materiale per X è in `pubblicazione/research-EN/LEGGIMI.md` sull’SSD. Le tre schede per X sono nell’ordine `Post-this-on-X.png`, `Post-this-on-X-tasks.png`, `Post-this-on-X-decoder.png`.

## Prova finale richiesta da Giuseppe: trottola 3D

La prova scelta per il confronto è la trottola. Il primo gatto resta una misura diagnostica storica. Le due prove non hanno difficoltà equivalente.

- Campagna: `trottola-3d/` sotto la stessa radice SSD. Il file `request.txt` è identico per entrambi (SHA-256 `c330a7b5f56fa006f3ecc8bc9ae40f6c20b5c8aa4d2b42fb2597ff01acbbd98e`). Inkling 2 Mini Q8_0 e Qwen3.6 35B-A3B Q8_0 + MTP a 32K, uno per volta. Runner e traduttore sono del commit `581854b6`.
- Il giro diagnostico del gatto a `1ee87019` dopo 307,93 s non aveva prodotto alcun file. Nel turno diretto, 16.386 byte di ragionamento e zero byte di sorgente. A `581854b6` il limite di ragionamento per la generazione diretta è passato al sampler di llama.cpp. La regressione copre attore, richiesta sul socket e traduzione del motore. Il primo stream diretto della trottola ha emesso sorgente fin dai primi frammenti.
- Il pilota con il verbo inglese “Build” è stato archiviato in `trottola-3d/pilot-build-run-only`. Il parser lo interpretava come ordine di compilare un progetto preesistente e impediva ogni scrittura. Il confronto usa “Create” per entrambi. Il commit successivo `11b5c6ba` corregge il parser generale. Nove test del modulo verdi; il binario misurato non include questa ultima modifica.
- Per verificare la trottola, aprire la pagina originale offline. Osservare la striscia asimmetrica, cliccare due volte per confrontare rotazione e arresto, trascinare per cambiare prospettiva. Ricevute, sorgenti e acquisizioni sono sotto `trottola-3d/`.

### Consegna effettiva

| Modello | Primo HTML | Originale offline entro 720 s | Esito del confezionamento assistito |
|---|---:|---|---|
| Inkling 2 Mini Q8_0 | 262,53 s | Dipendenza CDN, THREE assente; nessuno ZIP | Rotazione, arresto e orbita verificati |
| Qwen3.6 35B-A3B Q8_0 + MTP | 32,22 s | Ha rimosso le CDN. L’ultima pagina fallisce nel primo frame, mat4RotateZ non definita; nessuno ZIP | Prima versione con rotazione, arresto e orbita verificati |

Il tempo è dall’invio al job Rust, dopo il caricamento del GGUF. Una prova per configurazione. Il tetto operativo di 720 s è stato introdotto durante la prima esecuzione e applicato a entrambe. Sul giro Qwen, due richieste multimodali sono fallite nel driver di prova; il suo esito finale non è interamente attribuibile al modello. Evidenza completa in `trottola-3d/RAPPORTO.md`.

- Il filmato affiancato, due clip individuali e il testo inglese per X si trovano sotto `trottola-3d/video/assisted/`. Sono registrazioni reali del primo HTML di ciascun modello. L’unico intervento sulle pagine mostrate è incorporare le esatte librerie che referenziavano. I file originali e le ricevute restano separati. Tutti i video sono H.264, 24 fps, 12 s.
- Due problemi da riprodurre nel prodotto: una pagina dichiarata autonoma che importa script da CDN; un controllo WebKit senza azioni che può passare prima di un errore nel ciclo di animazione. La verifica indipendente deve esercitare il clic sull’oggetto, l’arresto e il trascinamento.
- Non esiste un tempo di consegna autonoma verificata per la trottola. I dati del gattino e quelli della trottola non consentono di attribuire una percentuale di accelerazione alla sola modifica dell’host.
- GPU rilasciata e assenza di llama-server verificata al termine. `ai/lavori-veloci` resta separato da main; installazione e pubblicazione di questa versione non effettuate.

## Criteri di verifica del precedente tentativo con il gattino

Misurare separatamente tempo al primo HTML, alla fine del lavoro e alla verifica. Aprire il file offline. Verificare il clic sul gomitolo, la reazione e il salto del gatto, l’orbita con trascinamento e il replay. Registrare il video dalle pagine originali e riportare limiti o errori di ciascun modello. Un piano o un file che si apre ma non risponde alle azioni non prova il completamento. Prima di qualificare la chat nativa serve inoltre un invio e un download nell’app candidata.

## Esportazione offline e replica delle eclissi

Il binario Rust di sviluppo esporta le pagine con Three.js r128 e, quando richiesto, OrbitControls della stessa versione. Riproduzione senza inferenza: `earendel-job-runner --export-html < originale.html > pagina.html`. I due HTML verificati sono sotto `trottola-3d/export-earendel/{inkling,qwen}/index.html` sulla cartella SSD sopra indicata. Usare la prima scrittura di Qwen (SHA iniziale `145aa4ce`); la riscrittura terminale chiama una funzione assente. La ricevuta `native-export.json` confronta gli hash del sorgente e degli script incorporati. Il rapporto `trottola-3d/export-earendel/RAPPORTO.md` riporta la prova file:// con rete bloccata, clic, arresto e orbita, con video sincronizzato. Resta da collaudare il gesto Salva dalla chat Swift in una build candidata.

Per le eclissi la replica è in `eclissi-3d-confronto/replica-produzione/RAPPORTO.md`. Il formato SVG era prescritto. La differenza osservata riguarda l’allineamento di Luna e corona al culmine. Nel video `video/Earendel-solar-eclipse-replica.mp4` il confronto usa i tempi a caldo della replica; seed e prompt coincidono con la prima prova.

## Ultima prova da zero e priorità per Claude

Con il runner di ai/lavori-veloci (0dd16cc6), stesso prompt, Q8_0 e contesto 32K, entrambe le nuove pagine superano clic sul corpo, arresto e orbita in Chromium offline. Qwen3.6 35B-A3B con MTP scrive a 120,78 s / 5.767 token e consegna autonomamente lo ZIP a 514,25 s / 13.501 token. Inkling 2 Mini scrive a 288,22 s / 5.466 token; l’host cerca «the top» nel DOM e la sessione raggiunge il limite di 720 s senza ZIP. La sua pagina è stata recuperata con l’esportatore. Il totale di generazione Inkling è incompleto. Prova tramite developer job Rust, non tramite chat Swift.

Evidenze sull’SSD sotto trottola-3d/rigenerazione-offline: confronto-misure.md, video/RAPPORTO.md, video/prova/Earendel-spinning-top-comparison.mp4. Prossimo lavoro: permettere al verificatore di interagire con un bersaglio visibile su canvas e verificare l’effetto. Conservare la prima versione verificata durante ulteriori revisioni. Qualificare la consegna di un nuovo HTML dalla chat Swift fino al clic Salva e alla riapertura senza rete; registrare tempo fino all’artefatto utilizzabile, token e risultato terminale separatamente.
