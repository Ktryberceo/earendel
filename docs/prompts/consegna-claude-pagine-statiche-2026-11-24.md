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

## Criteri per dichiarare riuscita la consegna

Misurare separatamente tempo al primo HTML, alla fine del lavoro e alla verifica. Aprire il file offline. Verificare il clic sul gomitolo, la reazione e il salto del gatto, l’orbita con trascinamento e il replay. Registrare il video dalle pagine originali e riportare limiti o errori di ciascun modello. Un piano o un file che si apre ma non risponde alle azioni non prova il completamento. Prima di qualificare la chat nativa serve inoltre un invio e un download nell’app candidata.
