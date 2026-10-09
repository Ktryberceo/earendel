# Earendel — Piano delle capacità creative

**Documento di specifica subordinato a [ROADMAP.md](../ROADMAP.md), unica fonte per priorità, stato e prossima sessione.** La sequenza creativa qui descritta è interna al lavoro futuro: non precede i task di affidabilità e non autorizza implementazioni.

Data: 24 settembre 2026. Stato: proposta di prodotto. La verifica sullo stesso giorno è in [capability-audit.md](capability-audit.md).

Questo documento definisce le otto capacità creative per Earendel, ordinate per utilità generale e per progressione delle dipendenze tecniche. Sono risultati di prodotto, non un obbligo di costruire ogni componente. Gli esempi illustrano i flussi e non ne limitano il perimetro. L'audit ha trovato gli strumenti di montaggio già installati su questo Mac e ha trovato, nell'app in esecuzione, nessun progetto multimediale. Non ha acceso funzioni, scaricato modelli né sostituito l'app. Le specifiche delle skill di montaggio e generazione restano documenti del repository: la tabella `skill` di Open WebUI è vuota.

## Obiettivo

Permettere agli utenti di passare da una richiesta e dai propri materiali a un contenuto finito: anteprima, correzioni, esportazione e progetto riapribile. L'esperienza deve restare comprensibile e reattiva anche quando un'elaborazione richiede tempo.

Il primo risultato utile è un video montato da fotografie, testo, logo e musica. Non richiede un modello generativo video. Generare nuove scene è una capacità successiva, che riutilizza lo stesso sistema di progetti e montaggio.

## Sequenza delle capacità

| Priorità | Capacità | Richiesta di esempio | Risultato |
|---|---|---|---|
| 1 | Montaggio video | «Da queste foto crea un reel con testo e musica» | MP4 e progetto modificabile |
| 2 | Kit del brand | «Usa il logo, i colori, i font e il tono approvati» | Materiali coerenti con un profilo del brand riutilizzabile |
| 3 | Preparazione immagini | «Prepara la copertina e un carosello con queste foto» | Immagini esportate nei formati scelti e composizione modificabile |
| 4 | Trascrizione e sottotitoli | «Trascrivi questo parlato e aggiungi sottotitoli correggibili» | Trascrizione, sottotitoli temporizzati e video sottotitolato |
| 5 | Lavorazione audio | «Abbassa la musica quando parlo e sfumala alla fine» | Traccia audio elaborata e mix nel video |
| 6 | Adattamento dei contenuti | «Da questo progetto ricava reel, storia, copertina e didascalia» | Varianti collegate allo stesso progetto |
| 7 | Voce narrante | «Leggi questo testo con una voce italiana naturale» | Traccia vocale generata e montabile |
| 8 | Generazione di nuove scene | «Crea la ripresa che manca partendo da questa immagine» | Clip sintetica da inserire nel montaggio |

L'ordine riguarda la consegna di capacità complete. Il montaggio iniziale include già inserimento di logo, testo e musica con regolazioni semplici. Il kit del brand aggiunge riuso e versioni; la lavorazione audio aggiunge controllo e automazioni più avanzati.

## Primo ciclo consigliato

La prima consegna deve completare un solo percorso: **foto + testo + logo + musica → anteprima → correzione → MP4**. Costruire insieme a questo percorso solo le fondamenta necessarie; non rimandare il primo risultato per realizzare un sistema generale di plugin.

1. **Montaggio video e base comune minima.** Usare materiali forniti, un formato verticale iniziale, transizioni semplici e un solo lavoro alla volta. Verificare prima esportazione, riapertura e Stop. Logo e stile possono essere scelti nel singolo progetto.
2. **Kit del brand.** Rendere riutilizzabili quelle scelte: logo, palette, font e tono. È il passo successivo perché migliora ogni nuova produzione senza introdurre un altro modello di inferenza.
3. **Preparazione immagini.** Riutilizzare materiali e kit per copertina e carosello, completando un piccolo pacchetto social coerente.

Il risultato del primo ciclo è un reel con copertina e carosello, tutti modificabili e coerenti con il brand. La trascrizione occupa il quarto posto perché aggiunge il riconoscimento del parlato a una base di gestione, composizione ed esportazione dei materiali già verificata. È una capacità generale prevista dal piano, non subordinata alla richiesta di una persona. Restano successive voce sintetica e generazione di scene, che richiedono motori e collaudi aggiuntivi.

## Fondamenta comuni, prima della prima consegna

Queste sono parti dell'applicazione, infrastrutture condivise a supporto di tutte le capacità creative.

- **Progetto persistente:** materiali originali, piano delle scene, testi, riferimenti del brand, impostazioni, revisioni e risultati. I file temporanei non possono essere l'unica copia di un materiale necessario.
- **Catalogo delle capacità:** Earendel distingue strumenti installati, funzionanti, mancanti o incompatibili. Carica le istruzioni e gli schemi degli strumenti pertinenti alla richiesta.
- **Gestore dei lavori:** coda, identificativo, avanzamento reale, timeout, stato conclusivo e recupero dopo un riavvio. Un errore deve lasciare recuperabili progetto e risultati già validi.
- **Gestione delle risorse:** processi di elaborazione separati dall'interfaccia, limiti di concorrenza e controllo di memoria e spazio. Inizialmente un lavoro multimediale pesante alla volta; la separazione dei processi non elimina la competizione per GPU e RAM.
- **Stop verificabile:** interrompe il lavoro posseduto e i suoi processi figli; una richiesta successiva deve poter partire senza restare dietro a un'elaborazione abbandonata.
- **Anteprima e revisioni:** feedback riferibile a una scena, una frase o una traccia, senza perdere i contenuti già approvati.
- **Verifica della consegna:** file esistente e apribile, controlli tecnici, ispezione visiva e ascolto quando pertinenti. Un messaggio di Arc che dice «fatto» non basta.

## 1. Montaggio video

**Perché viene prima.** Produce subito un contenuto utilizzabile a partire da materiali esistenti e costituisce la base delle capacità successive.

**Prima versione.** Importazione di foto e clip, ordinamento, durata delle scene, adattamento dell'inquadratura, zoom e panoramiche, transizioni semplici, testi esatti, logo e musica fornita. Anteprima ed esportazione MP4 nel formato richiesto; il verticale è un caso d'uso, non un vincolo universale.

**Strumenti.** Sul Mac di questa verifica: Homebrew FFmpeg 9.0.2, con `zoompan`, `overlay` e `h264_videotoolbox`, senza `drawtext` né filtro sottotitoli; il testo passa da `rsvg-convert` 2.63.2. Il FFmpeg nel container di Open WebUI è un'altra build e non è il percorso di prodotto. Non occorre un modello generativo video. Il movimento applicato a una foto è un effetto di montaggio: non fa camminare la persona raffigurata. Un grafo unico `zoompan` + `concat` ha tenuto solo la prima scena; le scene vanno renderizzate e poi unite, e un file che si apre dopo Stop può essere un export interrotto.

**Skill.** [video-editing](skills/video-editing/SKILL.md), già specificata nel repository, ancora da collegare ad Arc. Open WebUI 0.11.4 sa caricare una skill solo se è nel suo archivio e la richiesta ne porta l'id.

**Criterio di completamento.** Da cinque foto, logo, testo italiano e musica si ottiene un reel di esempio di 20 secondi, con testi leggibili, audio ascoltato e nessun ritaglio involontario dei soggetti. L’utente può modificare la seconda scena, riaprire il progetto ed esportare il file dall'app installata. Anche Stop e il lavoro successivo devono funzionare.

## 2. Kit del brand

**Perché è fondamentale.** Riduce le istruzioni ripetute e impedisce che ogni contenuto riparta da scelte diverse di logo, colori, font e tono.

**Prima versione.** Profilo selezionabile per brand o progetto con logo originale, varianti ammesse, palette, font, posizionamenti, tono dei testi ed esempi approvati. Un progetto salva la versione del kit utilizzata; un aggiornamento del kit non modifica retroattivamente le esportazioni approvate.

**Strumenti.** I file di `assets/brand/final/` sono il kit di identità già consegnato, non un profilo selezionabile nella chat. Il renderer di testo già presente è `rsvg-convert`. Non serve addestrare un modello. Gli asset di un brand non devono essere confusi con quelli di un altro. Nell'audit il simbolo chiaro sul fotogramma scuro diventa quasi invisibile: la regola del kit notturno va applicata dal profilo, non riscoperta a ogni export.

**Skill da scrivere.** `brand-kit`: seleziona i materiali approvati, applica regole e registra eventuali eccezioni richieste dall'utente.

**Dipendenze.** Archivio dei progetti; collegamento ai renderer di video e immagini.

**Criterio di completamento.** Due contenuti distinti riusano correttamente lo stesso kit. Loghi e colori restano quelli forniti; l'assenza di un font viene segnalata senza sostituzione silenziosa. Il cambio di brand e la riapertura di un progetto mantengono i materiali corretti.

## 3. Preparazione immagini

**Perché serve.** Completa il lavoro social con copertine, slide e caroselli, utilizzando gli stessi materiali del video.

**Prima versione.** Ridimensionamento, ritaglio controllabile, orientamento, composizione di immagini e testo, numerazione delle slide e applicazione del kit del brand. Esportazione PNG/JPEG e conservazione della composizione modificabile.

**Strumenti.** `rsvg-convert` e la scala di FFmpeg sul Mac coprono composizione e dimensioni. Pillow è nel container e in Pyodide, non nel Python del Mac, e il code interpreter non è assegnato ai modelli. La generazione immagini di Open WebUI (`openai`, `gemini`, `comfyui`, `automatic1111`) è spenta: una richiesta API ha ricevuto 403 e non ha prodotto un file. Quei motori dipingono pixel nuovi; non impaginano un carosello. Rimozione dello sfondo e generazione restano estensioni distinte.

**Skill da scrivere.** `image-preparation`: prepara i formati richiesti, preserva i soggetti e verifica leggibilità e coerenza tra le slide.

**Dipendenze.** Archivio dei materiali e, quando richiesto, kit del brand.

**Criterio di completamento.** Copertina e carosello di esempio rispettano dimensioni, ordine, testi e margini concordati. Nessuna immagine viene deformata e nessun testo esce dal riquadro. Si può modificare una slide conservando le altre.

## 4. Trascrizione e sottotitoli

**Perché è quarta.** Dopo aver completato il percorso basato sulle immagini, estende il montaggio a video parlati, interviste e messaggi vocali; evita la trascrizione manuale e rende il contenuto fruibile senza audio.

**Prima versione.** Estrazione del parlato, trascrizione correggibile, segmenti con tempi, esportazione SRT/VTT e sottotitoli impressi nel video quando richiesti. Le correzioni editoriali devono aggiornare l'anteprima senza alterare l'audio originale.

**Strumenti.** Open WebUI 0.11.4 include già `faster-whisper` e, con il motore vuoto, lo userebbe in locale. Il modello configurato si chiama `base`, i file non sono nella cache, il device nel container è `cpu` e la risposta installata tiene solo il testo, senza i tempi dei segmenti. Accendere quel motore non produce SRT. Il FFmpeg Homebrew non ha il filtro `subtitles`; quello nel container sì, con i soli font DejaVu. whisper.cpp resta un candidato solo se un adattatore che conserva i tempi non basta. La prova di trascrizione non è stata eseguita: scaricare il modello nel container da 2 GiB non faceva parte dell'inventario.

**Skill da scrivere.** `transcription-subtitles`: distingue la trascrizione fedele dalla riscrittura, conserva i tempi e segnala i passaggi incerti. La separazione automatica dei parlanti non è inclusa nella prima versione.

**Dipendenze.** Gestione degli allegati e dei lavori; montaggio per la versione con sottotitoli impressi.

**Criterio di completamento.** Su un campione italiano rappresentativo si confrontano testo e tempi con una trascrizione corretta manualmente, registrando errori su nomi, numeri e negazioni. Le soglie vengono fissate prima del collaudo. Una correzione deve comparire sia nel file dei sottotitoli sia nel video, senza testo tagliato o segmenti fuori tempo.

## 5. Lavorazione audio

**Perché viene qui.** Porta il controllo audio oltre il semplice inserimento di una traccia musicale già previsto nel montaggio.

**Prima versione.** Taglio, volume, normalizzazione, dissolvenze e abbassamento della musica durante il parlato. Riduzione del rumore solo quando migliora il campione senza deteriorare sensibilmente la voce; mantenere sempre l'originale.

**Strumenti.** `afade`, `loudnorm` e `sidechaincompress` sono compilati sia nel FFmpeg del Mac sia in quello del container. La dissolvenza è stata usata sul tono di prova; loudnorm e il ducking non sono stati applicati a una voce. Queste operazioni non richiedono un modello generativo; restauro avanzato e separazione di voce/strumenti vanno valutati separatamente.

**Skill da scrivere.** `audio-processing`: sceglie le regolazioni rispetto all'obiettivo, confronta prima/dopo e controlla il mix mediante misure e ascolto.

**Dipendenze.** Motore di montaggio e gestione delle tracce. I tempi della trascrizione possono aiutare a individuare il parlato, ma non sono indispensabili per ogni metodo di abbassamento automatico.

**Criterio di completamento.** Voce comprensibile sopra la musica, nessuna distorsione introdotta o interruzione inattesa e sincronizzazione mantenuta. Registrare livelli e picchi rispetto al profilo di esportazione scelto; non applicare un unico valore a tutti i canali.

## 6. Adattamento dei contenuti

**Perché segue le altre.** Riutilizza il lavoro già approvato per ottenere più formati senza ricostruire ogni contenuto.

**Prima versione.** Varianti di durata, proporzioni, inquadratura, titoli e didascalie; copertina e selezione di fotogrammi. Ogni variante resta collegata al progetto e mantiene le proprie revisioni.

**Strumenti.** Renderer video/immagini e modello della chat per le proposte di testo. Le specifiche delle piattaforme vanno verificate quando si implementano i profili di esportazione e aggiornate nel tempo.

**Skill da scrivere.** `content-adaptation`: conserva fatti, tono e messaggio del contenuto approvato, adattandone la presentazione al formato scelto.

**Dipendenze.** Montaggio, kit del brand e preparazione immagini; sottotitoli e audio quando presenti.

**Criterio di completamento.** Dallo stesso progetto si producono reel, storia, copertina e didascalia coerenti, controllando ogni variante. I soggetti restano visibili, il testo non invade le aree riservate dall'interfaccia della piattaforma e nessuna variante inventa nuove affermazioni. La consegna dei file non comprende la pubblicazione automatica.

## 7. Voce narrante

**Perché è successiva.** Introduce un nuovo modello e una valutazione della qualità vocale, mentre le capacità precedenti possono già usare audio registrato o fornito.

**Prima versione.** Sintesi di un testo approvato con una voce disponibile, anteprima, correzioni di pronuncia e rigenerazione dei segmenti modificati. Montaggio della traccia con musica e immagini.

**Strumenti.** `say` di macOS ha voci `it_IT`, tra cui Alice. Una prova diretta ha scritto un WAV non silenzioso; la pronuncia non è stata ascoltata, quindi il criterio di qualità resta aperto. Il TTS di Open WebUI ha il motore vuoto e l'API ha risposto 404. I motori cloud e `transformers` non vanno accesi per completare l'inventario.

**Skill da scrivere.** `voiceover`: conserva il testo approvato, prepara segmenti e pronunce e verifica il risultato mediante ascolto. Non include clonazione della voce nella prima versione.

**Dipendenze.** Gestione dei modelli/lavori, montaggio e lavorazione audio; trascrizione o allineamento verificato quando servono sottotitoli sincronizzati.

**Criterio di completamento.** Un copione italiano rappresentativo viene letto senza omissioni o parole aggiunte; nomi e numeri vengono controllati. Una frase può essere corretta senza cambiare il resto del copione e la voce si inserisce nel mix senza tagli o sovrapposizioni indesiderate.

## 8. Generazione di nuove scene

**Perché è l'ultima.** È utile quando mancano riprese, ma aggiunge costi di calcolo e variabilità del risultato. Deve utilizzare la base di montaggio e gestione dei lavori già verificata.

**Prima versione.** Generazione di una breve clip da testo o immagine di riferimento, anteprima e inserimento nella sequenza. L'esempio iniziale è una scena di circa cinque secondi, se supportata dal motore scelto; la durata non è una promessa di tempo di elaborazione.

**Strumenti.** Nessun generatore video è installato. Ollama su questa macchina non ha un modello video. La generazione immagini di Open WebUI è un'API di immagini ferme ed è spenta. La famiglia LTX resta un candidato locale da misurare, non una dipendenza. Eventuale servizio cloud come opzione esplicita. Hugging Face può fornire i pesi; un runtime compatibile deve caricarli ed eseguirli. La scelta non si deduce dal nome del modello o dalla presenza di Ollama.

**Skill.** [video-generation](skills/video-generation/SKILL.md), già specificata nel repository, ancora da integrare.

**Dipendenze.** Gestione delle risorse e dei lavori, montaggio, archivio di prompt/riferimenti/impostazioni e gestione dei modelli. Testo e loghi esatti vengono aggiunti nel montaggio.

**Criterio di completamento.** Prove da testo e da immagine producono clip esaminate per movimento, coerenza del soggetto e aderenza al brief. Si registrano versione del modello, hardware, tempi a freddo/a caldo e memoria. Stop libera il lavoro e una richiesta successiva riesce; l'interfaccia resta utilizzabile. I dettagli di collaudo sono nel [documento video](video-capabilities.md).

## Indipendenza da Light, Medium e Heavy

Light, Medium e Heavy sono ruoli selezionabili della chat. Le capacità creative appartengono a Earendel e devono essere esposte attraverso contratti stabili: parametri validati, identificativo del progetto/lavoro, stato, errori e riferimenti ai file prodotti.

| Livello | Responsabilità | Effetto del cambio del modello della chat |
|---|---|---|
| Skill | Procedura, vincoli e criteri di verifica | Conservare il contenuto; adattare il formato di istruzione solo se necessario |
| Adattatore del modello | Tradurre le chiamate agli strumenti e le risposte | Può richiedere modifiche per un nuovo provider o formato |
| Gestore dei lavori | Validazione, esecuzione, risorse e risultati | Deve mantenere gli stessi contratti |
| Motori multimediali | Render, trascrizione, sintesi vocale o video | Non devono cambiare solo perché cambia Light, Medium o Heavy |

Indipendenza non significa compatibilità automatica. Prima di abilitare un nuovo modello, verificare che scelga lo strumento corretto, rispetti testo/durata/brand, gestisca errori, modifichi una sola scena e riconosca il completamento esclusivamente dai risultati verificati. Un progetto esistente deve restare riapribile anche dopo il cambio del modello.

## Ordine di consegna e condizioni di avanzamento

1. **Base comune e montaggio:** completare un primo flusso utile con i materiali esistenti.
2. **Kit del brand:** rendere coerente e riutilizzabile il lavoro.
3. **Preparazione immagini:** aggiungere copertine e caroselli.
4. **Trascrizione e sottotitoli:** estendere il flusso al parlato.
5. **Audio:** migliorare controllo e resa del mix.
6. **Adattamento:** produrre varianti senza perdere le revisioni approvate.
7. **Voce narrante:** integrare un motore vocale dopo le prove di qualità.
8. **Nuove scene:** introdurre il generatore video dopo il collaudo delle risorse.

Per ogni consegna sono richiesti il percorso completo nell'app installata, file verificati, progetto riapribile e controlli di errore/cancellazione pertinenti. Le soglie prestazionali vanno concordate sulla base di misure rappresentative prima del collaudo, non scelte dopo aver visto i risultati. Questo piano non modifica i criteri della stabilizzazione e della release in corso.

Le capacità 2–7 non hanno ancora un file `SKILL.md`: i nomi riportati sono proposte. Scrivere una skill, installare uno strumento e consegnare una funzione nell'app sono tre stati distinti. L'[audit](capability-audit.md) è la prova di quei tre stati su questa macchina.

## Riferimenti

- [Audit delle capacità già presenti](capability-audit.md)
- [Roadmap del progetto](../ROADMAP.md)
- [Architettura e criteri video dettagliati](video-capabilities.md)
- [FFmpeg: filtri audio e video](https://ffmpeg.org/ffmpeg-filters.html)
- [whisper.cpp: trascrizione e supporto Apple Silicon](https://github.com/ggml-org/whisper.cpp)
- [LTX: supporto nativo e requisiti da riverificare in fase di integrazione](https://github.com/Lightricks/LTX-Desktop)
