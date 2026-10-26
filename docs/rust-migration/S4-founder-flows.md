# S4 · Prova di Giuseppe sull'app nativa con il motore Rust

Questo è il copione per il giorno del passaggio. Serve a chiudere la voce S4 della
"Rust switch checklist" in `ROADMAP.md`: l'app firmata, con il motore Rust, deve superare
5 prove con 5 richieste nuove ciascuna (25 richieste in tutto).

## Prima di cominciare

- **Le richieste le scrivi tu, quel giorno.** Nessuno le deve aver viste prima: né le sessioni
  che hanno messo a punto Earendel, né questo documento. Qui non c'è nessun esempio di proposito.
  Scrivile diverse tra loro, come le scriveresti davvero.
- Una cosa alla volta: durante la prova non devono girare bench, altre sessioni con i modelli
  o altri programmi che usano Ollama. Se ne vedi una, aspetta che finisca.
- Modello: scegli **Arc Heavy** nel selettore dei modelli della chat, per tutte le prove.
- Tieni aperto un foglio di appunti (anche un file di testo). Per ogni richiesta segna: prova
  (1–5), numero della richiesta, ora di invio, ora del risultato, PASS o FAIL, e una riga su cosa
  hai visto.
- Prepara prima:
  - un file tuo da allegare (un documento, una tabella, un PDF: qualcosa di cui conosci il
    contenuto, così capisci subito se la risposta è giusta);
  - un'immagine tua (una foto o uno screenshot di cui sai cosa mostra);
  - cinque file e cinque immagini diversi, se vuoi cambiare a ogni richiesta (consigliato).

## Copia di sicurezza, prima di tutto

Le prove usano i tuoi dati veri: le chat, i progetti e le impostazioni sono gli stessi per i due
motori. Prima della prima prova fai due copie, con l'Earendel installato ancora aperto per la prima:

1. Chat, documenti e database: nel Terminale, dalla cartella di Earendel, `./scripts/backup.sh`,
   poi `./scripts/check-backup.sh` per controllare che l'archivio si riapra.
2. Progetti e impostazioni, che `backup.sh` non copia: chiudi Earendel (menu Earendel → Esci da
   Earendel), poi copia sul disco esterno di backup la cartella dei progetti e i file di stato:
   `ditto ~/Library/Application\ Support/Earendel/Projects "<disco>/earendel-prima-di-S4/Projects"`
   e `cp -p ~/Library/Application\ Support/Earendel/developer-settings.json "<disco>/earendel-prima-di-S4/"`.
   Apri la copia sul disco e controlla che ci siano i progetti.

Se dopo le prove qualcosa non torna, con il motore Python o con l'Earendel installato, queste due
copie riportano tutto com'era stamattina.

## Avviare l'app sul motore giusto

L'app da provare è la build firmata che ti indica la sessione Rust (non quella in Applicazioni).
Chiamiamo `<app>` il suo percorso, per esempio `.../dist/Earendel.app`.

1. Chiudi l'Earendel installato (menu Earendel → Esci da Earendel), se è aperto.
2. **Motore Rust** (normale): fai doppio clic su `<app>`, oppure nel Terminale:
   `open "<app>"`
3. **Motore Python** (solo per confronto): chiudi l'app, poi nel Terminale:
   `open --env EARENDEL_HOST=python "<app>"`
   Alla prossima apertura normale torna da solo al motore Rust: la scelta non resta salvata.

Chiudere l'app non spegne il motore: resta acceso in sottofondo. Il cambio avviene all'apertura
successiva, durante la preparazione.

### Quale motore sta girando

Nel Terminale, a preparazione finita:

```
ps -p "$(lsof -nP -t -iTCP:47321 -sTCP:LISTEN)" -o args=
```

- finisce con `earendel-host` → motore **Rust**;
- contiene `task_loop.py` → motore **Python**.

Controllalo all'inizio di ogni prova e dopo ogni riapertura, e scrivilo negli appunti.
Se il motore non è quello atteso, la prova non conta: fermati e avvisa la sessione Rust.

## Le cinque prove

Tempi indicativi con Heavy su questo Mac. Il primo messaggio dopo l'apertura è più lento,
perché Heavy deve essere caricato in memoria (uno o due minuti in più).

### Prova 1 · Risposta in chat (circa 1–3 minuti a richiesta)

- **Prepara:** una chat nuova, Arc Heavy selezionato.
- **Scrivi:** una domanda normale, senza allegati e senza chiedere programmi. Cambia argomento
  a ogni richiesta; almeno una con un calcolo o un fatto che sai verificare.
- **Cosa vedi, in ordine:** il tuo messaggio; l'indicazione che Arc sta lavorando; la risposta
  che compare poco a poco; alla fine la chat è di nuovo libera.
- **PASS:** la risposta arriva, è pertinente e, dove puoi controllarla, è giusta; nessun
  messaggio di errore; il testo non è ripetuto due volte.
- **FAIL:** nessuna risposta, errore, risposta tagliata, la chat resta bloccata, oppure parte
  per sbaglio la costruzione di un progetto.
- **Annota:** tempo fino alla prima parola e fino alla fine.

### Prova 2 · Progetto nuovo, costruito e consegnato (circa 10–60 minuti, di solito 30)

- **Prepara:** una chat nuova. Pensa a un piccolo programma che sai giudicare usandolo.
  Varia il tipo tra le cinque richieste (per esempio un'app con finestra, un programma che
  lavora su file, un calcolo).
- **Scrivi:** la descrizione del programma che vuoi, con le cose che deve fare.
- **Cosa vedi, in ordine:**
  1. Arc riconosce che è un lavoro di sviluppo e mostra "Ecco cosa preparo: …", cioè come ha
     capito la richiesta. Se ha bisogno di una risposta da te, te la chiede: rispondi e continua.
  2. Il riquadro dei progressi: fasi (scrittura, build e test, revisione, verifica), tentativo,
     tempo trascorso e ultimo dato ricevuto. Deve muoversi; un'attesa da sola non vuol dire
     che il programma è pronto.
  3. "Salvo e verifico il progetto."
  4. Il messaggio finale: "Progetto verificato: …" oppure "Consegnato con riserve: …", con il
     pulsante Scarica e, per le app con finestra, "App salvata sulla Scrivania: …".
  5. Il progetto compare in menu Earendel → Progetti locali….
- **PASS:** arriva la consegna e il programma, **provato da te** (doppio clic sull'app della
  Scrivania, oppure Scarica e avvio), fa quello che hai chiesto. Il messaggio di Arc da solo
  non basta.
- **FAIL:** il lavoro si ferma con un errore, scade il tempo, la consegna manca, il programma
  non parte o non fa quello che hai chiesto, oppure i progressi restano fermi a lungo senza
  spiegazione.
- **Annota:** tempo totale, "verificato" o "con riserve" (e la riserva), nome del progetto,
  cosa hai provato del programma e com'è andata.

### Prova 3 · Allegati: prima un file, poi un'immagine (circa 1–5 minuti a richiesta)

- **Prepara:** una chat nuova, il file e l'immagine pronti.
- **Scrivi:** allega il file (graffetta o trascinamento) e fai una domanda sul suo contenuto.
  Poi, nella stessa chat o in una nuova, allega l'immagine e chiedi qualcosa su cosa mostra.
  Per le cinque richieste alterna, ma usa almeno due file e almeno due immagini.
- **Cosa vedi, in ordine:** l'allegato appare nel tuo messaggio; Arc lavora (per le immagini
  può caricare il modello per le immagini, quindi un po' di attesa in più); la risposta.
- **PASS:** la risposta usa davvero il contenuto del file o dell'immagine, e lo descrive in modo
  giusto rispetto a quello che sai.
- **FAIL:** Arc dice di non vedere l'allegato, inventa un contenuto diverso, errore, oppure
  l'allegato sparisce dal messaggio.
- **Annota:** tipo e dimensione dell'allegato, tempo, se la risposta era giusta.

### Prova 4 · Correzione di un progetto esistente (circa 10–40 minuti a richiesta)

- **Prepara:** un progetto consegnato nella prova 2 (o uno già presente in Progetti locali).
  Provalo e trova una cosa da cambiare o un difetto.
- **Scrivi:** nella **stessa chat** del progetto, cosa non va o cosa vuoi diverso.
  Almeno una volta fallo da una chat nuova: in Progetti locali scegli il progetto, premi
  "Copia nome per la chat" e incolla il nome nella richiesta.
- **Cosa vedi, in ordine:** come nella prova 2 (comprensione, progressi, salvataggio,
  consegna), ma Arc parte dal progetto esistente: non ne crea uno nuovo con un altro nome.
- **PASS:** la nuova consegna contiene la correzione, **provata da te**, e quello che prima
  funzionava funziona ancora.
- **FAIL:** Arc riparte da zero, crea un progetto diverso, la correzione manca, si rompe
  qualcosa che prima andava, oppure errore o tempo scaduto.
- **Annota:** progetto, cosa hai chiesto di cambiare (a parole tue, brevi), tempo, esito.

### Prova 5 · Riapertura: progetti e impostazioni restano (circa 5–10 minuti a richiesta)

- **Prepara:** prima di chiudere, segna: quanti progetti ci sono in Progetti locali, la lingua
  scelta, il modello selezionato, se "Usa il motore di sviluppo precedente" è spuntato, le
  ultime chat.
- **Fai:** menu Earendel → Esci da Earendel; riapri `<app>` normalmente; aspetta la fine della
  preparazione; controlla il motore (deve essere ancora Rust).
- **Scrivi:** una richiesta nuova che usa qualcosa di prima (una chat precedente o un progetto).
- **Cosa vedi, in ordine:** la preparazione (fasi e tempo trascorso), poi la chat; la cronologia
  c'è ancora; Progetti locali mostra gli stessi progetti; lingua e impostazioni sono quelle di
  prima; Arc risponde alla nuova richiesta.
- **PASS:** tutto quello che hai segnato è uguale, il motore è Rust e la nuova richiesta riceve
  risposta.
- **FAIL:** un progetto o una chat manca, un'impostazione è tornata indietro, la preparazione
  si ferma con un errore, il motore è cambiato, oppure la nuova richiesta non riceve risposta.
- **Annota:** tempo della preparazione, cosa era uguale e cosa no.

## Confronto con il motore Python (facoltativo, consigliato se una prova fallisce)

1. Chiudi l'app e aprila con `open --env EARENDEL_HOST=python "<app>"`; controlla che il motore
   sia Python.
2. Ripeti la stessa richiesta che è fallita su Rust (qui la puoi riusare: serve a confrontare).
   I dati sono gli stessi: progetti e chat sono condivisi tra i due motori.
3. Segna se su Python va bene o fallisce allo stesso modo. Se fallisce anche su Python, il
   problema non è del passaggio a Rust, ma va comunque scritto.
4. Riapri l'app normalmente e controlla che sia tornata su Rust.

## Se qualcosa va storto

- Non riprovare la stessa richiesta più volte di fila: segna FAIL con quello che hai visto.
- Se compare un errore, menu Earendel → Esporta diagnostica runtime (24 ore)… e conserva il file.
- Per tornare subito al motore Python e usare Earendel come sempre: chiudi l'app e aprila con
  `open --env EARENDEL_HOST=python "<app>"`, oppure riapri l'Earendel installato in Applicazioni.

## Quanto dura in tutto

Con Heavy, per le 25 richieste sul motore Rust: prova 1 circa 15 minuti, prova 2 circa
2–4 ore, prova 3 circa 20 minuti, prova 4 circa 1–3 ore, prova 5 circa 45 minuti.
Contando le pause per provare i programmi, conviene dedicarci una giornata intera; le prove 2 e 4
si possono lasciare andare mentre fai altro, controllando ogni tanto i progressi.

## Esito

S4 è superata quando ognuna delle cinque prove ha 5 PASS su 5 sul motore Rust.
Consegna gli appunti alla sessione Rust: li riporta in `ROADMAP.md` (voce S4) e in
`docs/rust-migration/STATE.md`.
