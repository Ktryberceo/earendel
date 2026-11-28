# Progress — registro delle sessioni

Una voce per sessione, la più recente in alto, al massimo dieci righe: data, task, cosa è
cambiato, risultato misurato, prossimo passo.

## 2026-11-25 — Python e Node offline nei lavori (Claude, claude/librerie-offline-4ec1d6)
- Causa di ensurepip: pip legge `/etc/apache2/mime.types`; il sandbox ne permette lo stat ma non la lettura, e l'OSError fermava ogni installazione. Ora quel solo file è leggibile.
- Wheelhouse a 49 wheel per 3.12 e 3.15 (+ fastapi, uvicorn, pydantic, httpx, rich, beautifulsoup4, PyYAML); cache npm con ws, commander, chalk, yargs, typescript 7, lodash, dayjs, csv-parse (431 pacchetti). better-sqlite3 escluso: il binario arriva da GitHub.
- Nei lavori: venv in build/venv e pip solo dal wheelhouse; npm --offline su un clone della cache, pacchetti in build/node_modules. install_package installa dal mirror o elenca i nomi vicini.
- Test nel sandbox vero, verdi: venv con pip, pandas importato (Homebrew 3.15 e Python 3.12 dell'app), express richiesto da server.js. Test di sandbox e job verdi.
- Set completo (1,45 GB) su `/Volumes/M2 990 PRO/Earendel-offline-packages-2026-11-25`. Prossimo: riempire la cartella dell'app con lo script, poi una prova con un modello nell'app.
## 2026-11-25 — Prima parola in chat e cicli sui propri test (Claude, claude/velocita-3cba10)
- Prima parola su Light (build finale, events.jsonl): instradamento 0,2 s (regola) o 1,7 s (classificatore), poi 3,0 s di ragionamento nascosto «minimo» (128 token spesi tutti), non avvio del modello: Light era carico e rileggeva 4–20 token.
- Ora una domanda breve e semplice, senza allegati né progetto, risponde senza ragionamento (stima, non misurata: ≈ 0,9 s con la regola, ≈ 2,5 s col classificatore). Con allegati resta «minimo». Medium e Inkling: il primo turno senza ragionamento rilegge il prompt (fino a ~45 s una volta), da misurare.
- Provata e tolta una regola per le domande senza parola interrogativa: mandava in chat «uno snake in Rust, ci pensi tu?»; bench/routing non copre questi casi.
- Server 915 s: node_test fallito 3 volte con lo stesso output (50 s l'uno, 10 test fermi al proprio timeout di 5 s), il modello correggeva il test. Ora la stessa uscita (numeri volatili esclusi) lo dice con il turno e cosa è scaduto; un repeated_call mostra l'uscita precedente. Recupera ~150 s di 915.
- Test: job 264 e host 621 verdi. Prossimo: misura dal vivo; 222 s di chiamate rifiutate dopo una generazione intera; listen EPERM fuori da EARENDEL_TEST_PORTS.

## 2026-11-25 (notte) — Librerie offline per i lavori (Claude, ai/offline-packages)
- `scripts/offline-packages.sh` prepara in Application Support un mirror di 828 crate, le wheel per Python 3.12 e 3.15 e una cache npm. Tutto è fissato con checksum e le licenze sono controllate (0 problemi; LGPL/MPL/CC-BY rivisti e annotati).
- Provato senza rete (sandbox-exec), da copie nuove senza lock. Bevy apre la finestra: 348 s a freddo con tutte le feature, 135 s con «2d», 10 s con un target clonato. eframe 103 s, macroquad 7 s, minifb 4 s, pixels 32 s. Tutte le finestre risultano a schermo.
- Python: pygame apre la finestra su 3.12 e su 3.15 (pygame-ce); numpy, pandas, matplotlib, flask, requests e pytest sono usati davvero. npm: express+vitest+jest offline in 3 s.
- Errori trovati e corretti: PIP_FIND_LINKS si spezza sullo spazio di «Application Support» (serve un URL file://), npm ci da solo non basta offline, rand 0.10 ed eframe 0.37 hanno API nuove.
- Skill `offline-packages` con le righe esatte da scrivere. Prossimo: il sandbox (lavori-veloci) apre cargo con dipendenze dal mirror, pip e npm; poi una prova nell'app.

## 2026-11-25 — Niente verdetto: solo i fatti di cosa è stato eseguito (Claude)
- Decisione di Giuseppe: l'host non giudica più se il lavoro è giusto. Spenti contratto iniziale, esempi di accettazione, checker, revisione ed etichette «verificato / con riserve».
- `finish` esegue solo build, sintassi, test del progetto e pagina; al massimo una correzione per un errore vero; poi consegna subito. La chat elenca cosa è stato eseguito (comando, codice d'uscita, estratto) o dice «Non l'ho eseguito».
- Un'iterazione sullo stesso progetto modifica i file esistenti con apply_edit invece di riscriverli.
- Prima, sullo stesso ramo: dati del programma fuori da build/, check_web passo per passo, visione non riattesa (cbaecad6, 6ea2a94e).
- Test Rust di job, host, core e i18n verdi; controlli Swift verdi. Build 21 in attesa di spazio su disco.
- Build 21 (f6920b7a) sul disco esterno per il collaudo. Poi 69bca320: i controlli che indovinano diventano note, il lavoro fermato consegna progetto.zip con i soli fatti; cargo sicuro offline per pacchetti senza dipendenze né build.rs (provato con cargo vero).
- Build 22 (19ad1510). Poi: il brief non inventa nomi quando il progetto ha già file e ne cita le firme; un file già presente non si riscrive intero (6619dcd8); cancellato il giudice, circa 5.000 righe (73a0bd7d). Resta developer_review_v2 per il motore precedente.
- Build 23 (540446f9): smistamento per regola (le richieste di fare qualcosa vanno al progetto, una correzione riapre il progetto), pagina HTML offline quando non si nomina una tecnologia, cargo con le librerie del mirror offline, cargo in run_command, src/main.rs; uniti motore-difetti, miglioramento e ambiente-offline.
- Build finale (261bcf02, dist-lavori-veloci-final): lo Stop arriva all'host e ferma anche il turno in corso, check_web capisce i passi scritti dai modelli e dice quali numeri cambiano da soli, Cargo.toml decide la build, gli errori prima degli avvisi.
- final2 (33a62f20): ARC.md ricorda il file che la persona apre e la correzione resta lì; una seconda versione in un'altra tecnologia è rifiutata una volta; un file lungo non si riscrive intero senza un motivo; l'app carica l'interfaccia di ogni build; Heavy non si ricarica a ogni lavoro. check.sh verde.
- Fuori: Python e Node dal mirror (nel sandbox `venv` si ferma a ensurepip), install_package, lo Stop non provato dal vivo, un lavoro in corso che blocca le altre chat.

## 2026-11-24 (sera) — lavori-veloci: regola di fine lavoro e collaudo nell'app (Claude)
- Il browser dell'host non eseguiva frame di animazione: ogni pagina 3D passava. Ora i frame girano anche a schermo bloccato; tasti tenuti, trascinamento e verso dei valori sono confrontati.
- Regola di fine lavoro: si rifà solo per un difetto osservato, una volta, con una modifica; altrimenti «non verificato» con il motivo. Trottola: 10,5 min di lavoro diventati 57 per un «topo» inventato dal contratto.
- Dal collaudo (build 6–14): comando segnaposto `<file>.py`, file dati preso per output, revisione senza citazioni, server HTTP mai avviato. Tutti corretti con test, anche nel sandbox vero.
- Uniti i fix del motore: memoria davvero libera, niente ricarica di Heavy a ogni lavoro, Light mai caricato in «one», ragionamento sul codice.
- Build finale 18 (a34ada70): test node che non restano appesi a un server aperto; «1» non è nominato da «16 carte». Difetto 5 (cache) affrontato dal motore con una cache per variante del template. Prossimo: check.sh alle 00:40, poi decisione su main.

## 2026-11-24 — Trottole esportate offline e replica delle eclissi
- Il binario del ramo `ai/lavori-veloci` ha esportato le prime pagine di Inkling 2 Mini Q8_0 e Qwen3.6 35B-A3B Q8_0 mantenendo identico il JavaScript delle scene.
- In Chromium offline entrambe si avviano e si fermano al clic e rispondono al trascinamento. Zero richieste esterne e zero errori. La riscrittura terminale di Qwen conserva l’errore `mat4RotateZ`.
- Replica eclissi a 32K: Inkling 74,97 s / 1.711 token, Qwen con MTP 15,68 s / 1.054. A seed fisso entrambi riproducono il proprio SVG byte per byte. [Ricevute e prossima verifica](prompts/consegna-claude-pagine-statiche-2026-11-24.md).

## 2026-11-24 — Primo HTML di un progetto vuoto
- Inkling 2 Mini Q8_0 a 32K ha scritto una pagina di 24.484 byte dopo 1.767,1 s sul candidato 6251e771. La pagina risponde a clic, trascinamento e replay. Prova interrotta prima dello ZIP.
- Sul ramo `ai/lavori-veloci`, 90322ae5 evita il brief preliminare per una singola pagina nuova senza input. 1ee87019 chiede direttamente il documento, lo scrive con i controlli ordinari e avvia la verifica del browser.
- Le due regressioni sono state riprodotte prima della correzione. 85/85 test del modulo di lavoro superati. Rapporto e percorsi nel [passaggio di consegne](prompts/consegna-claude-pagine-statiche-2026-11-24.md).

## 2026-11-24 — Consegna delle pagine statiche e revisione nel lavoro nativo
- Ramo separato `ai/lavori-veloci`. Il controllo apre il file richiesto e il verificatore esercita i suoi controlli nello stesso WebKit dell’app.
- Baseline con Qwen3.6 35B coding Q4: 377,1 s di lavoro, 239,5 s di revisione e zero verifiche comportamentali eseguite.
- Due pagine create dal primo candidato superano 7/7 interazioni nel browser indipendente, ma il limite della revisione interrompe entrambe le consegne.
- Dopo la revisione a chiamata singola, la richiesta inedita arriva in chat con riserva in 166,9 s. Nel replay il file corretto resta fuori dalla chat per una riga assistant mancante nella cronologia.
- Sul candidato 8d05e182 Scarica funziona per entrambi i progetti. I file salvati dalla chat superano 7/7 prove offline; sosta 145,7 s e banco 123,3 s. La chat conserva una riserva. Corretta in seguito la frase per aprire la pagina.

- Qwen3.5 9B Q4 ha prodotto tre programmi corretti in due casi CLI ma zero ZIP. La turbina con Qwen3.6 35B coding Q4 resta senza consegna dopo 23 tentativi di chiusura; il file locale risponde ai controlli, ma la figura è irriconoscibile.
- Riprodotto il controllo desktop Rust imposto alla pagina HTML e corretto il contratto in 4b21910c (88/88 test core). Restano il replay in chat e la consegna dei CLI dopo un giudizio inconcludente.

## 2026-11-24 — motore-difetti 2: in «one» Qwen3.6 rispondeva al posto del 27B chiesto (Claude)
- Ramo `ai/motore-difetti-memoria-slot`. Trottola con Qwen3.8 27B Q8: Qwen3.6 35B (residente, 3 slot, 32,6 GB) ha
  risposto ai turni 1-8. Causa letta nel log: non il residente (contava già come uscente) ma la lettura di macOS,
  10,3 + 32,6 − 5 = 37,9 GB contro i 38,0 del 27B. Ogni risposta però portava il nome chiesto: il giornale del
  lavoro registrava il 27B.
- Ora: la risposta di un sostituto porta il nome del modello che risponde; in «one» il livello chiesto sostituisce
  quello inattivo (anche se tenuto); un sostituto con più slot esce appena libero e torna con uno.
- Quattro test che fallivano prima, ora verdi; tutti i test del motore verdi. Prova dal vivo: vedi ROADMAP/report.
- Prossimo: il job deve leggere `model` dalla risposta (sessione lavori-veloci); decidere cosa fare in «one» quando
  il livello chiesto non entra nemmeno da solo.

## 2026-11-24 — motore-difetti: attesa infinita di Heavy in «one» e «Unable to restore slot» (Claude)
- Ramo `ai/motore-difetti-memoria-slot`. Difetto 3: gli slot di Heavy erano scelti con le misure del Heavy di Arc
  (2 slot), poi il file Inkling Q8 a 2 slot (43,5 GB) superava il budget di 41,2: attesa senza fine. Ora le misure
  sono quelle del file; se la memoria manca davvero, la preparazione dice il motivo.
- Difetto 4: i file di slot di Qwen3.6 venivano ripristinati in Inkling (stesso nome del router). Ora le marks
  registrano file, contesto e cache KV; un file di un altro modello non viene più provato.
- Test che fallivano prima e passano ora (engine + setup). Dal vivo, «one» + Inkling Q8 su porte di prova: il
  motore di final29 con 22 GB letti carica, con 40-41 GB letti rimanda («48,5 … 46,2»: più memoria libera, peggio)
  e ripristina un'ancora di Qwen in Inkling con HTTP 400; il motore del ramo carica (1 slot) e non prova il file.
  Evidenze: `output/motore-difetti/` nel worktree laughing-bhabha-ec4ae4.
- Poi: «Usa per», l'ispezione di un file e il controllo all'avvio usavano il budget predefinito (41,2 GB), non
  quello di `memory_reserve_gb` (45 GB su questo Mac): un Heavy da 42,1 GB era rifiutato. Ora tutti lo stesso.
- Prossimo: integrazione nella build e check.sh completo dal coordinatore.
## 2026-11-24 — Classifiche pubbliche: dove può entrare Earendel (sessione classifiche-pubbliche)
- Ricerca in `docs/leaderboards.md`: Terminal-Bench 2.0/2.1 chiusi agli invii della comunità, 4.1 gestito dai
  maintainer; SWE-bench Verified solo con articolo e autore accademico, Lite fermo (nessun merge dal 2025-09-11).
- Limite del prodotto letto nel codice: lo spazio di lavoro accetta al massimo 128 file e 1 MB di sorgenti, quindi
  niente SWE-bench; nessun contenitore Linux, quindi niente Terminal-Bench.
- Scelta: Aider polyglot (225 esercizi piccoli; Earendel ne affronta 113 in Python, JS e Rust; tetto 50,2 %).
  Stima a priori del 20–38 %, non misurata.
- Nuovo adattatore `bench/leaderboards/aider_polyglot.py` con prova a secco (8 test, nessuna GPU). La prova ha
  trovato un errore: un test fallito senza output contava come superato (lo fa anche l'harness di aider).
- Prossimo: dopo le 00:40, con il lucchetto GPU, prova con Qwen3.6 35B Q8 + MTP entro 3 ore (4–6 esercizi); nessuna
  classifica unisce oggi PR come la nostra (aider ferma dal 2025): riga pubblicata da noi, PR solo col sì di Giuseppe.

## 2026-11-24 — Notte e mattina con Codex: classifica Heavy e consegna veloce delle pagine HTML
- final29 notarizzata e su main (3398f6c2). Consegna di Codex in `docs/prompts/handoff-codex-2026-11-24.md`.
- Candidati Heavy a 256K (8 compiti): Inkling 2 Mini Q8 7/8 (~13 min a compito), Qwen3.6 35B Q8 + MTP 6/8
  (3 min 45 s, al limite di RAM), Gemma 4 26B Q8 6/8 (4 min 24 s), Flint 40B Q6 5/8.
- Turbina 3D con Inkling 2 Mini Q8 nell'app: funziona offline, ma 47 minuti; metà persi da Earendel (generatore
  `main.js`, revisione lunga). Ramo `ai/lavori-veloci`: trottola, primo HTML a 32 s (Qwen3.6 35B Q8 + MTP) e 263 s
  (Inkling Q8), nessuna consegna autonoma verificata ancora.
- Decisioni di Giuseppe: livelli ≠ modelli; contesti 256K / 32K / prompt dello smistatore; Q8 e MTP dove ci sono;
  budget di RAM adattivo alla macchina; esercizi bonus Franzon in ogni confronto.
- Prossimo: verificare e unire `ai/lavori-veloci`, finire Medium e Light, proporre i predefiniti
  (`docs/prompts/next-session-2026-11-24b.md`).

## 2026-11-24 — Integrazione final29 e cinque richieste nella chat nativa
- Build 0.3.1-rc1 firmata e notarizzata da Apple, ticket convalidato, Gatekeeper accepted. Check.sh completo verde a 282f6df0, tutti i 1.732 test dell’host passati al primo giro.
- Qwen3.6 35B coding Q4: cinque richieste nuove dall’app, cinque risposte corrette in 2,02–13,18 s, inclusi un CSV e un verbale allegati.
- Evidenze nel worktree laughing-bhabha-ec4ae4: `output/integrazione-29-logs/`. Inventario storico 600/817 su final28r/s.
- Prossime misure: classifica Heavy a 256K e lavori di sviluppo completi nella chat.

## 2026-11-23 — final28-difetti: correzioni dei FAIL di final28r (Claude, sessione laterale)
- Ramo `ai/final28-difetti`; build final28s (cf4cd591). Ogni correzione con un test che prima falliva.
- Corretti: Concisa (al massimo 40 parole), Ferma di un aiutante col suo obiettivo (B-006: lo stop funzionava,
  la prova confondeva due pulsanti uguali), nota della sandbox per i file binari e verificatore che inventava un
  programma (H-046), tre regole d'instradamento generiche (H-070…072), Memoria piena detta in chat (H-082).
- Dal vivo su final28s (14:01-14:34, poi una persona al Mac): PASS F-015, H-070, H-071, H-072, B-006. Inventario
  PASS 595 → 600 su 817 (72,8 % → 73,4 %). Su modello (L2): Concisa 36-41 parole contro 48-58; verificatore 0/2
  programmi inventati contro 2/2.
- Prossimo: su final29 rifare H-076, A-106, H-046, H-060, H-082/G-143 (dopo il sì diretto di Giuseppe per le 10
  proposte di prova), Concisa in chat e le 5+2 richieste nuove; poi le altre FAIL/BLOCKED.

## 2026-11-23 — Fornitori, Modelli e selettore ispirati a t3code (ramo ai/t3code-fornitori)
- Proposta approvata da Giuseppe; studio di t3code (MIT) e delle regole dei marchi: nessun fornitore permette il logo senza chiedere, quindi monogrammi generici.
- Fornitori diventa una pagina a schede (Questo Mac, ChatGPT, Anthropic, OpenAI, xAI, endpoint) con cloud e budget; Modelli ha Sul Mac, Nel cloud, Sotto-agenti, Riserva.
- Selettore: nomi corti, icona per fornitore con nuvoletta per il cloud, tag del fornitore; barra dei fornitori, ⌘1…⌘9 e spesa di oggi attorno al menu di Open WebUI, che resta il suo.
- Test: Rust (provider_icons, selector, pin_chat_models), SettingsCheck con rendering chiaro/scuro, test_model_picker.cjs, i18n, suite dal vivo (dry). Righe I-001…I-008 nuove, non ancora eseguite dal vivo.
- Prossimo: prova dal vivo quando Giuseppe dà l'app, poi merge.

## 2026-11-23 — Inkling 2 Mini e llama.cpp b12649 (Claude, sessione laterale, ai/inkling-2-mini)

- llama.cpp b11960 → b12649 (SHA-256 fissato): Light, Medium, Heavy danno le stesse risposte e la stessa velocità (Heavy 65,8 → 67,3 tok/s, Mac quieto).
- Inkling 2 Mini (ggml-org IQ4_NL; il UD-Q4_K_M di Unsloth gira sulla CPU per gli esperti NVFP4): 26 tok/s, lettura 190 tok/s; 49 GB a 256K, 96K al massimo accanto a Light.
- Arc Bench a colpo singolo, 8 compiti con verificatori nascosti: Inkling 7/8, Heavy 3/8, ma 2,5–4 volte più lento.
- Motore: «Usa per» misura il file con llama-server (la stima ignorava 27 GB di buffer); `reasoning_effort` al template; Inkling nel catalogo di Heavy, non consigliato.
- Non fatto: lavoro di sviluppo completo (manca un runner Rust di Arc Bench) e le 5 richieste in chat (testo non arriva in background, Mac mai inattivo 10 min).
- Prossimo: runner Rust di Arc Bench, poi quick tier Heavy contro Inkling; decide Giuseppe. Rapporto: `output/inkling-2-mini/RAPPORTO.md`.

## 2026-11-23 — Schede di scelta e approvazione nella chat (Claude, sessione laterale, ai/chat-schede)

- Proposta con disegni (output/chat-schede/) approvata da Giuseppe: «Nega» solo per questa volta, campo libero sì, riga «Apri» senza cambio automatico di chat.
- Causa di H-047: il giornale teneva del risultato solo ok/reason/exit_code/output, quindi la risposta ad ask_person non c'era mai. Ora la tiene (52fcac74), e l'host accetta anche `{"text"}`.
- Il foglio nativo NSAlert è sparito: ChatCards.swift con chat-cards.js (mondo JS isolato, shadow root chiuso, solo clic veri) disegnano la scheda sotto l'ultimo turno, con la riga di chiusura e la riga «Apri» per le altre chat (2b4def94).
- Verificato: test Rust job e host, 161 test Swift, test JS, i18n, inventario H. NON provato dal vivo: si prova su final29 (H-047, H-094, F-070, G-093, G-096…G-098).
- Prossimo: prova dal vivo su final29; da confermare la posizione sotto l'ultimo messaggio e che l'AXPress del driver conti come clic vero.

## 2026-11-02 — Suite dal vivo ripetibile (Claude, sessione laterale, claude/live-e2e-suite-e79bb2)

- `tests/live/`: driver Swift (`tools/live.swift`, dagli strumenti del coordinatore senza quelli del puntatore), scenari Python e `run.sh [--quick]`; rapporto datato in `output/live/` con tempi e prove, uscita ≠ 0 a ogni FAIL o BLOCKED.
- 11 scenari + pulizia e swap; rifiuta di partire con un altro lavoro di modello, Arc al lavoro o richieste aperte; tocca solo sessioni «[prova]» (il foglio di Elimina deve nominarle).
- Risposte attese generate a ogni giro (CSV, documento lungo, prodotti), mai mostrate al modello. Quick Entry solo con `--hid-hotkey`.
- Verificato: compilazione del driver, `--dry-run` completo e rapido, `tests/test_live_suite.py` (14 test). NON eseguita contro l'app (il coordinatore la prova sulla prossima build).
- Prossimo: primo giro reale; da confermare dal vivo l'allegato dal pannello Apri in background e il menu del selettore via AXPress.

## 2026-11-01 — final26, interfaccia: 41, 42, 45 (Claude, sessione laterale, ai/final26-ui)

- Zoom legato alla voce, non al tasto; Rinomina ed Elimina della sessione (barra laterale, schede, Vista; Elimina chiede).
- Tasti disegnati nella barra laterale aggiornati alle scorciatoie; Ferma chiede conferma in Agenti e Attività.
- Pillola «Progetto» per sessione; timer di Verifica fermo a finestra chiusa; shell chiuse all'uscita; menu Finestra e Aiuto (finestra Aiuto di Earendel).
- «Apri la chat» per il lavoro giusto: lato app pronto e testato, manca il chat_id dal host (chiesto alla coordinatrice).
- Check: ArcSettingsCheck, SidebarCheck, AgentsPanelCheck, WorkspaceExtrasCheck, WebConsoleCheck, ProjectPanelCheck, HelpCheck (nuovo), test_project_mode.cjs.

## 2026-11-01 — final26, interfaccia: 14, 15, 16, 18–22 (Claude, sessione laterale, ai/final26-ui)

- Sviluppo: terminale in basso a tutta larghezza (altezza trascinabile e salvata, ⌃`, schede e Comandi di Arc); pannello a 280 pt di default.
- Schede del terminale ricostruite (niente sovrapposizioni); font Nerd incluso (JetBrains Mono, OFL) + scelta con anteprima.
- Prodotto con nomi umani degli strumenti; menu Ragionamento opaco, sopra tutto, sopra il composer, nomi in parole; menu «+» ripulito.
- 15 verificato nel codice (le Impostazioni applicano subito; la presentazione solo a Salva: punto 3, altra sessione).
- Check: WindowLimitsCheck (terminale in basso, layout), ProjectPanelCheck (schede, font), WorkspaceCheck, 3 test Node nuovi o estesi.
## 2026-11-01 — «Continua con ChatGPT» (Claude, sessione laterale, ai/chatgpt-signin)

- Letti termini SIWC (29/09/2026), documentazione per sviluppatori, cookbook, guida e licenza del DevKit: Earendel rientra (open source, locale, gratuito); niente client secret né registrazione da parte di Formray. Il codice del DevKit non è usato (licenza non commerciale).
- Motore: `cloud/chatgpt.rs` con PKCE su 127.0.0.1, registrazione dinamica, ID token verificato (RS256), token nel Portachiavi, rinnovo, revoca, `/v1/models`, Responses API; stesso gate, registro di uscita e ripiego locale, senza budget in $.
- App: riga «ChatGPT (Plus/Pro)» con Continua/Scollega, righe Anthropic e xAI, modelli sotto «Nel cloud · ChatGPT», chip «Usa il tuo piano» e «Gestisci l’utilizzo».
- Test: 8 test end-to-end con OpenAI finto, 5 dell'host, CloudCheck e compilazione dell'app verdi. Unito l'ultimo ai/031-integration (abf30856): passa anche `runaway::a_model_whose_server_died…`, che falliva su 9a6dce0f.
- Prossimo: prova dal vivo di Giuseppe con il suo account; strumenti (namespace) e marca delle richieste dell'host sono aperti (docs/chatgpt-sign-in.md).

## 2026-11-01 — La presentazione: il primo incontro con Arc (Claude, sessione laterale, ai/onboarding)
- Vista nativa sopra la chat, in forma di conversazione: nome e come ti chiama Arc, colore (i pallini di Aspetto, applicati subito), tema, lingua, di cosa ti occupi, cartella dei progetti, voce (solo con il pacchetto voce). Continua a ogni passo, Salta sempre visibile, riepilogo modificabile.
- Domande fisse scritte dall'app; il modello saluta con una riga solo se Light è già caricato, altrimenti resta la riga fissa.
- Salva scrive impostazioni e memoria (voci confermate); Rifai da Impostazioni › Generale modifica le stesse voci. Salta non salva niente.
- Verificato: OnboardingCheck.swift (primo/secondo avvio, Salta, memoria, Rifai, voce, chiavi di Aspetto) e 132 test correlati verdi; l'app compila. Non provato dal vivo (nessun avvio, nessuna inferenza).
- Aggiunte di Giuseppe: dopo il tema la disposizione della finestra (Semplice, Sviluppo, Concentrato, disegnate; anche in Aspetto › Finestra) e «Collega le tue app» (solo dopo un sì legge i nomi delle app e di git/gh/docker; griglia dei soli connettori del host; un clic apre la pagina Connettori). 134 test correlati verdi.
- Prossimo: prova dal vivo su installazione nuova (elenco in docs/onboarding.md).

## 2026-11-01 — Una scheda per file cambiato nella chat (Claude, sessione laterale, ai/diff-cards)

- Strada scelta: l'host scrive un blocco ```diff per file (`files_block` in live.rs: ultimo diff della modifica mentre Arc lavora, diff dell'intero lavoro dal journal alla fine); `loader.js` lo trasforma nella scheda. Senza l'app resta un diff evidenziato.
- Scheda: nome, +N −M colorati, apri/chiudi, righe tolte su rosso e aggiunte su verde, numeri di riga, «Mostra tutto» oltre 14 righe; massimo 12 schede e 40.000 caratteri per messaggio.
- Test: 2 Rust sul formato (446 verdi), `test_diff_cards.cjs` su lettura, nodi, contrasto AA e pagina simulata. Il verde chiaro era 4,44:1 sul suo fondo: scurito.
- Da vedere dal vivo: la scheda durante lo streaming e in un messaggio vecchio.

## 2026-11-01 — Difetti di interfaccia di final22 (Claude, sessione laterale, ai/ui-final23)

- Barra di stato: il nome c'era ma largo 4 px, schiacciato dal pulsante trasparente sopra (stessa priorità); ora il pulsante non lo stringe più e il progetto viene anche da `/earendel/chat-files`. Il clic apre «Annulla questo lavoro…».
- Menu Ragionamento: posizione calcolata dentro la finestra (sopra, sotto o con scorrimento), test Node con 200 finestre casuali.
- Riaprire la sidebar ridistribuisce lo spazio col pannello; titoli su una riga con i puntini anche se contengono a capo.
- Check: WindowChromeCheck, SidebarCheck, WorkspaceCheck, WindowLimitsCheck, test_composer_thinking.cjs. Niente app né build.

## 2026-11-01 — La finestra di lavoro sta nello schermo (Claude, sessione laterale, ai/window-frame-fix)

- Difetto dal vivo su final22: finestra riaperta a 1646 px su uno schermo da 1280, non scendeva sotto 1459.
- Cause: larghezze delle colonne obbligatorie, pagine sopra la chat (Artefatti 636, Routine 632, Connettori 386) legate ai due bordi, cornice salvata ripristinata così com'era.
- Ora: colonne a priorità 495, pagine che cedono (494), cornice riportata nello schermo visibile, pannello che si fa da parte se i minimi non entrano.
- Check `WindowLimitsCheck`: finestra intera ricostruita e compressa, 1816 px prima, al massimo 760 dopo.

## 2026-11-01 — Quick Entry (Claude, sessione laterale, ai/quick-entry)
- Pannello `NSPanel` non attivante con scorciatoia globale (⌃⌥Spazio, Carbon `RegisterEventHotKey`): campo, sessione (nuova o una delle 8 recenti), Invio; Esc chiude.
- L'invio passa dalla finestra della chat come farebbe una persona: apre la sessione e usa il riquadro e il pulsante d'invio della pagina. Una bozza già presente non viene toccata; un errore riapre il pannello con il testo.
- Impostazioni › Generale: una riga (on/off, nuova combinazione, Ripristina); rifiuta le combinazioni di macOS, dei menu di Earendel o già registrate da un'altra app, dicendo perché.
- Microfono predisposto (`dictate`, nascosto): lo collega la sessione voce.
- Verifica: `tests/test_quick_entry.py` (QuickEntryCheck senza app) e i test Swift toccati; build firmata non avviata. Da provare dal vivo: la scorciatoia sopra un'altra app e l'invio in una sessione nuova e in una recente.

## 2026-11-01 — Impostazioni ridisegnate (Claude, sessione laterale, ai/settings-design)

- Regole scritte in `docs/ui-settings.md` e realizzate in `SettingsKit.swift`: riga standard, gruppi in schede, interruttori, stati vuoti ed errori, azioni pericolose in rosso con conferma.
- Sidebar con sottosezioni, breadcrumb, ricerca ⌘F/⌘K su ogni voce (porta alla riga e la evidenzia).
- In fondo alla sidebar: esporta, importa (con conferma), ripristina i predefiniti (rosso, con conferma); mai chiavi nel file.
- Modelli cloud rifatto con le stesse righe. SettingsCheck verde: righe misurate, contrasto AA chiaro e scuro, ricerca, export/import/ripristino.
- Prossimo: guardarla dal vivo; Connettori, App collegate e Memoria hanno ancora il loro disegno.

## 2026-11-01 — Ragionamento nel composer e requisito doppio (Claude, sessione laterale, ai/composer)

- Composer: accanto al modello, interruttore «Ragionamento» e livelli Minimo, Basso, Medio, Alto (128, 384, 768, 1536 token), salvati per chat. Il livello arriva al motore come `thinking_budget_tokens`; «Spento» manda `think=false`.
- Livelli derivati dalla velocità misurata di Heavy con documento lungo (~16 tok/s): 8, 24, 48, 96 s al primo token. Alto = tetto attuale 1.536 e default: per chi non tocca nulla non cambia niente.
- Card OBIETTIVO/REQUISITI: due prove con la stessa frase ora sono una riga. Test scritto prima, visto fallire.
- Test mirati verdi (Rust host, filtro chat, Node). Nessuna inferenza.
- Prossimo, al via: misurare dal vivo i quattro livelli su Light e Heavy (token di ragionamento, primo token, risposta giusta).

## 2026-11-01 — Finestra di lavoro: tab, colonne ridimensionabili, file e terminale (Claude, sessione laterale, ai/ui-layout)

- Tab delle sessioni nella barra del titolo (+, chiudi, ⌘W, ⌃⇥); la tab segue l'indirizzo della chat.
- Sidebar, chat e pannello si allargano trascinando i bordi; larghezze salvate, minimi 200/380/260.
- Pannello progetto (⌥⌘B, ora anche in Semplice): albero dei file della sessione in sola lettura; sotto, «Comandi di Arc» della sessione e shell vere nella cartella del progetto (con +), con Stop.
- «Terminale» della sidebar diventa «Attività di Arc»: cronologia per progetto, passi in parole («Ha eseguito i test: 22 passati»), comando grezzo a richiesta, filtri, lavoro in corso in alto con Ferma.
- Menu filtri delle sessioni: raggruppa, ordina, stato, archiviate, comprimi tutto, segna come lette; clic destro per fissare e archiviare. Fissate verificate nel codice di host e Open WebUI.
- Check Swift verdi, compresa una shell vera in un pty. SwiftTerm non compilato: serve il permesso di Giuseppe.
- Prossimo: prova dal vivo con Giuseppe sulla build firmata.

## 2026-10-30 — Modelli cloud, spenti finché non li accendi (Claude, sessione laterale, ai/cloud-models)

- Il gate cloud è nel motore dei modelli (porta 11434). I nomi `cloud/anthropic/…` e `cloud/openai/…` sono modelli come gli altri; le chiavi stanno nel Portachiavi; c'è un budget giornaliero in dollari.
- Ogni risposta cloud dice che è uscita dal Mac. Se il cloud è spento, senza chiave, oltre il budget o in errore, risponde Arc sul Mac e dice perché.
- Il registro `cloud-egress.jsonl` tiene byte, token, costo e id, mai il contenuto. I progetti restano sempre locali.
- Le Impostazioni hanno la voce «Modelli cloud…». La barra di stato ha un chip per chat («Sul Mac» o il modello cloud) e mostra «Dati in uscita dal Mac».
- Test scritti con fornitori finti: 12 di integrazione, più unitari e logica Swift. Non ancora compilati né eseguiti: il Mac era occupato.
- Prossimo, al via: `cargo test -p earendel-engine -p earendel-host`, poi verificare che Open WebUI accetti il modello `cloud/…` e infine la prova nell'app con la chiave di Giuseppe.

## 2026-10-30 — CSV senza errori nudi, budget di ragionamento in chat (Claude, sessione laterale, ai/fix-chat-live3)

- CSV: gli `inputs` che copiano l'allegato non bloccano più la lettura in chat; un comando che fallisce riprova su una copia semplice della tabella, poi risponde il modello dal testo del file.
- Ragionamento: Heavy può andare in loop dopo aver deciso la risposta (riprodotto: 7.000 token). Misurati 24 turni: mediana 837, p90 1.423. Tetto chat 1.536 token.
- Web 59,8 s: 40,7 s erano ragionamento dopo la ricerca (2.209 token), ora limitato dal tetto.
- I turni falliti o scaduti salvano il ragionamento in RuntimeDiagnostics/failed-reasoning.
- Prossimo: verificare dal vivo su final8 primo token e assenza di scadenze.

## 2026-10-30 — Router dei follow-up e fonti web ufficiali (Claude, sessione laterale, ai/fix-chat-live2)

- Web: il sito ufficiale del progetto nominato va in testa ai risultati ed è marcato; chat e job lo preferiscono per date e versioni (caso Node 24 LTS). Test su pagina DuckDuckGo registrata.
- Router: nuovo set bench/routing/followups-f1 (32 follow-up). Light con ragionamento 96,9 % (mediana 4,0 s), senza 93,8 % (1,7 s): sbaglia una correzione di progetto consegnato.
- Ora senza ragionamento solo i follow-up di chat senza progetto: 96,9 % sulle stesse righe. Stima per il follow-up sul documento lungo: da 17,5 s a circa 10 s (non misurato dal vivo).
- Prossimo: misura dal vivo del primo token su final7.

## 2026-10-30 — Chat dal vivo: data, CSV, follow-up lento (Claude, sessione laterale, ai/fix-chat-live)

- Causa del follow-up lento: Open WebUI toglie il prompt di sistema del modello dalla chiamata dopo uno strumento; le due chiamate del turno divergevano al token 2003 e il motore teneva due cache. Ora le istruzioni di Arc e la data stanno nella richiesta (filtro di contesto).
- Misura su Light, stesso documento: chiamata dopo lo strumento 13.342 → 34 token ricalcolati, 28,8 → 0,19 s al primo output.
- Data: senza riga il modello dice 12/05/2024, con la riga «venerdì 30 ottobre 2026». I job dell'app hanno una riga `<today>` con data, ora e fuso.
- CSV piccolo: con la nota «la risposta in chat legge il testo completo» il router sceglie reply 3/3 (prima run_command 3/3), ma il tempo resta ~12 s (ragionamento più lungo).
- Prossimo: misura di Heavy e del primo token (<15 s) nel retest dal vivo di final6.

## 2026-10-30 — Pannello Agenti (Claude, sessione laterale, ai/agents-panel)

- Host Rust: board per job (`agent_board.rs`), `GET /earendel/agents`, `POST /earendel/agents/{id}/stop`; lo stop di un subagente lascia lavorare Arc, che legge "fermato dalla persona".
- App: pannello "Agenti" (`AgentsPanel.swift`) dalla barra laterale e dallo status stack; render chiaro/scuro di vuoto, due subagenti al lavoro, uno fermato.
- Test mirati verdi: crate job 152 (stop durante la chiamata al modello finto, stop in coda), route host, AgentsPanelCheck, sidebar, stack. Nessun modello, nessuna build dell'app.
- Prossimo: prova dal vivo con `delegate` acceso (subagenti spenti di default) su final6.

## 2026-10-30 — M1.30: routine, richieste ripetute per progetto (Claude, sessione laterale)

- Host Rust: routine in `.earendel/routines.json` del progetto, scheduler dentro `earendel-host` ogni 15 s; frequenze
  lette senza modello (ogni giorno, feriali, settimanale, ogni N ore), ora locale anche al cambio d'ora.
- Una esecuzione alla volta dietro ogni lavoro; persa col Mac spento parte una volta sola, «in ritardo».
- L'host non tiene il login: l'app firmata prende l'esecuzione pronta e la invia in una pagina chat non visibile, come una
  richiesta della persona (stesse verifiche, etichette, notifica). Endpoint solo Bearer, niente origini del browser.
- App: pagina «Routine» (elenco, editor, stato vuoto) e riga nella barra laterale. Corretto il 404 di Progetti → Ricetta.
- Test: 26 host con orologio e runner finti, 66 task_loop, controllo Swift con contrasto AA e render; nessun modello, nessuna build.
- Prossimo: prova nell'app (build final6): creare, «esegui ora», un'esecuzione all'orario e una in ritardo.

## 2026-10-30 — 0.3.1 su main: 256K ovunque, build final4 (Claude, sessione laterale)

- `ai/031-integration` fino a c98d9d7e, poi su `main` con fast-forward (approvato da Giuseppe prima della prova dal vivo).
- Bug trovato: a ogni avvio la chat nativa riscriveva 32768 nei modelli (percorso SQLite); ora 262144, Python e Rust allineati.
- 256K minimo per ogni servizio, fallback compresi; budget di piano e revisione 257.024 byte (prima 27.648), test `test_context_budget_256k`.
- Motore, host, chat e monitor del modello residente si fermano con l'app (~10 s dopo Esci); Heavy predefinito in chat.
- Test mirati verdi sui file cambiati; build firmata `output/dist-031-final4` (non notarizzata), nessun riferimento a Ollama.app, Docker solo con `EARENDEL_CHAT=docker`.
- Prossimo: prova dal vivo delle 10 richieste su final4, **ancora da fare**.

## 2026-10-30 — Integrazione 0.3.1 in un'unica build (Claude, sessione laterale)

- `ai/031-integration` (764b0dda): motore integrato fino a 076f2a52, notifica e Mac sveglio con le correzioni di sicurezza (b53cfb8d), journal J1, finestra di lavoro, documenti, diagnostica, ricette, check_web, toolchain offline, subagenti in Rust (4e70442e), schermata di avvio, contesto della chat (f79c7a13), runtime offline (df326e83), correzioni rc1 (5a1ebcc1).
- Conflitti risolti tenendo entrambi i comportamenti; corretti tre difetti nati dall'unione (campo `chat_db` in un test, sorgenti Swift del controllo di tipo, testi del tool solo-Rust in texts_diff).
- Test mirati verdi sui crate e i file toccati (job 143, host 241, verify, Python 200, differenziali checker, chat_context, texts, delivery: 0 differenze). check.sh completo non ripetuto sul commit finale, per scelta del founder.
- App firmata in `output/dist-031-final` (2,6 GB): motore integrato e chat nativa di default; Docker e Ollama.app solo se scelti esplicitamente.
- Prossimo: prova dal vivo nell'app; chat_agent_diff ha 105/1980 differenze note (rescue dei comandi solo in Rust, già in a16b040e).

## 2026-10-29 sera — Prova dal vivo senza Docker né Ollama (Claude, kind-pike)

- Build dist-e1 (a16b040e: chat nativa, motore llama.cpp, ricerca web, correzioni rc1), Heavy.
- Primo avvio fallito in 3,6 s (router non ancora in ascolto, corretto nel motore 6ce7b913); dopo Riprova chat pronta in 40 s, Heavy+Light residenti a 262144.
- PASS: chat 13,1 s, documento 7,6 s, progetto voti verificato e provato, riga 39, cronologia dopo riavvio, righe 44 (264 s) e 45 (386 s) con Docker attivo.
- FAIL: riga 33 (virgola decimale letta come intero), riga 42 (comando cieco, KeyError); 43 parziale; 38 non eseguita.
- Bug trovato e corretto: con Docker riacceso il setup passava a docker e spegneva la chat nativa (e804f5de, con test).
- Prossimo: check.sh e nuova build con 6ce7b913 per un primo avvio pulito.
## 2026-10-30 — Schermata di primo avvio EAR-131-UX01 (Claude, sessione laterale workspace-ui, ai/setup-screen)

- La schermata segue il design approvato il 16/10 (snapshot 30d14543…): Nebulosa predefinita e Polvere stellare in basso, dissolvenza di 0,9 s e scelta ricordata, pausa e movimento ridotto, cinque passi (Questo Mac, Motore AI, Modelli, La tua chat, Ricerca web).
- Lo sfondo è lo shader del prototipo portato in Metal e compilato a runtime; senza Metal resta statico. È separato dallo stato del setup. Contratto: docs/design/setup-screen.md.
- Il download mostra nome, MB, la percentuale dai byte del motore (embedded-engine 076f2a52), e velocità e tempo rimasto misurati dai byte. Gli errori mostrano Riprova; la ricerca web si prova con una query vuota, senza richieste in rete.
- Test: tests/test_setup_screen.py (9), tra cui SetupViewCheck: memoria della scelta, pausa, movimento ridotto, tastiera e VoiceOver, switch che non tocca progresso ed errori. Non provata nell'app: è per la prova di stasera.

## 2026-10-29 — Chat senza Docker (Claude, sessione laterale kind-pike)

- Open WebUI 0.11.4 nel pacchetto (241 dipendenze con hash, 617 binari firmati, 2,3 GB); `earendel-host` lo avvia e lo sorveglia su 47322 (riavvio con attesa crescente, log, arresto con l'host, watchdog nel figlio).
- SQLite e Chroma in Application Support; `pin-chat-models.py` e `chat_context.py` scrivono SQLite con `EARENDEL_CHAT_DB` (prima passavano sempre da `docker exec`, anche contro un'istanza di prova: LEARNINGS).
- `mac-setup.sh`: modalità native/docker automatica; ricerca web: motore external (endpoint della sessione web-search), SearXNG o spenta.
- Misure su porte di prova: 15,6 s al primo avvio, 8,1 s a caldo, crash recuperato in 10,4 s, ~750 MB; provisioning identico a Docker per id.
- Aperto: prova nell'app con Docker Desktop chiuso (slot GPU e schermo del coordinatore); decisione sul nome "earendel (Open WebUI)" riscritto dal task module.

## 2026-10-29 sera — prova di 0.3.1-rc1 nella finestra vera e correzioni (ai/031-rc1-fixes)

- 20 richieste nuove nella finestra (righe 26–45 di output/S4-registro.md): 13 PASS, 6 FAIL, 1 non eseguita; copia di sicurezza prima su M2 990 PRO.
- Corretti: comando sui CSV scritto conoscendo le prime righe (33, 42); quadre e $ non più formule (42); tempo di lettura degli allegati lunghi (44); il controllo d'accettazione lancia il file consegnato (37); id di progetto scritto in chat = quel progetto (38); comandi rifiutati → progetto o risposta in chat (39, 43).
- Note: titoli delle chat dei progetti, Scarica della sua misura, comando e "Cosa ho fatto" nella consegna, leggi_dati usato o tolto, niente commenti in cinese.
- Velocità: ogni messaggio scambia Heavy e Light (25–62 s alla prima parola). Heavy in chat a 131072 provato e tolto: decisione di Giuseppe, 256K minimo per ogni servizio (ora un test); router su Heavy scartato (97/104). La convivenza passa alla sessione del motore incorporato.
- check.sh verde; build in output/dist-031-rc1-fixes. Prova dal vivo rinviata alla prova senza Docker. Aperto: doppia data se lo script si rilancia (37).

## 2026-10-29 — Ricerca web nell'host Rust, senza Docker (Claude, sessione laterale)

- Nuovo crate `earendel-web`: DuckDuckGo (html, poi lite) senza chiave, SearXNG se configurato, Brave/Tavily solo con chiave della persona; ogni errore o limite passa al provider successivo e la risposta dice chi ha risposto.
- Lettura pagine: testo leggibile limitato con URL di origine, redirect controllati hop per hop, mai indirizzi locali; PDF e immagini descritti. Cache SQLite: ripetizioni istantanee, senza rete risposta dalla cache con data, altrimenti «No internet connection».
- Job di sviluppo dell'app: strumenti `web_search` e `read_web_page`, pagine lette aggiunte al riepilogo come «Fonti web»; il bench resta offline. Chat: `/earendel/web/search` in formato SearXNG.
- Uso reale: 9 ricerche su 10 riuscite (~0,66 s), risultati verificati sulle pagine vere; la decima bloccata dal controllo anti-bot di DuckDuckGo. Rete negata con `sandbox-exec`: messaggi chiari in 2–107 ms; trovati e corretti due difetti (DNS assente, timeout del corpo).
- Prossimo: collegare Open WebUI nativo all'endpoint; lettura del testo dei PDF (datasheet); prova con un modello quando c'è lo slot GPU.
## 2026-10-29 — Notifica dell'esito e Mac sveglio durante un lavoro di Arc (Claude, sessione laterale)

- Parità con Hermes (inventario righe 29-30). L'host Rust segna su ogni turno di progetto l'esito della consegna (stessa regola del titolo «Progetto verificato») e tiene gli ultimi 20 lavori finiti su `GET /earendel/jobs`, con login.
- L'app interroga ogni 5 s `GET /earendel/task-loop` (già esistente): con turni attivi tiene il Mac sveglio (`PreventUserIdleSystemSleep "Arc sta lavorando"`, visto in `pmset`); a fine lavoro notifica l'esito, il clic apre quella chat.
- Due voci nel menu Earendel, attive di default. Con l'host Python di riserva: Mac sveglio sì, notifica no.
- Test: 3 Rust (esito, elenco limitato e senza doppioni, endpoint 200/403), controlli Swift compilati da `tests/test_arc_activity.py`.
- Non provato nell'app reale (GPU e schermo riservati alla misura): resta la prova con un lavoro breve, notifica e `pmset` durante e dopo.
## 2026-10-29 — J1: giornale delle azioni e «annulla l'ultimo lavoro» (Claude, sessione laterale)

- Host Rust: ogni lavoro scrive `.earendel/journal/<job>.jsonl` nel progetto; l'intento di ogni strumento con effetti è salvato (fsync) prima di eseguirlo, l'esito subito dopo; impronte dei file, comandi con cartella, codice d'uscita e output, verifiche con le prove. Nomi, schemi e risultati degli strumenti invariati.
- All'avvio del lavoro i file del progetto sono copiati per impronta: `POST /earendel/projects/review` mostra i file cambiati dall'ultimo lavoro con le differenze, `/review/restore` riporta il progetto a prima di quel lavoro e rifiuta se un file è stato cambiato fuori da Arc.
- Test: SIGKILL tra intento ed esito (intento aperto, giornale leggibile), sonda 200 intenti con SIGKILL, ripristino dopo uno e due lavori, rifiuto per modifica esterna, isolamento tra account.
- Misura: append con fsync 6,2 ms di mediana, ma con load ≈ 330 (altre sessioni): da rimisurare a Mac scarico.
- Prossimo: prova L3 nell'app con una richiesta CSV reale quando la GPU è libera; poi la finestra Revisione (U3).
## 2026-10-29 — U1/U2/U5: area di lavoro attorno alla chat (Claude, sessione laterale)

- Ramo `ai/workspace-ui`. Host: `/earendel/status`, `/earendel/sessions` (stati calcolati dall'host: lavora, aspetta te, non riuscito, da leggere, consegnato), `.../seen`, `.../stack`.
- App: barra laterale delle conversazioni con pallini, barra di stato «Arc pronto · Heavy» (sostituisce il segno Heavy, difetto S4 n. 3), riquadro sopra il campo di scrittura solo mentre Arc lavora (obiettivo, requisiti con spunta dal verificatore, passo attuale), «Pensiero» scorrevole (difetto 4), modalità Semplice/Avanzata, colonna destra segnaposto, Aspetto chiaro/scuro.
- Test: 11 Rust, 2 Node, controllo Swift; check.sh verde (1465 Python, 622 Rust, differenziali).
- Prossimo: build con `EARENDEL_DIST_DIR` nuovo, una richiesta breve e una di progetto nell'app vera, screenshot chiaro/scuro (attende il via: GPU occupata). Poi collegare File/Revisione/Terminale al giornale (interfaccia in docs/architecture.md).
## 2026-10-29 — M1.29: errori del compilatore a ogni scrittura (Claude, sessione laterale)

- Dopo ogni `write_file`/`apply_edit` l'host Rust controlla il file con il compilatore già sul Mac (profilo sandbox `diagnose`,
  offline, solo la cartella privata) e allega `diagnostics` al risultato: al massimo 6 errori con riga, o il motivo del salto.
- Strumenti: Rust `rustc --test --emit=metadata` (via `main.rs`), Python `compile()` (solo sintassi), C/C++ `clang -fsyntax-only`,
  Swift `swiftc -typecheck` con cache dei moduli persistente. Niente rust-analyzer/clangd/pyright (vedi LEARNINGS).
- Tempi nel sandbox con il bench GPU in corso: Rust 0,1-0,8 s, Python 0,2-0,8 s, C 0,2-1 s, C++ 4-14 s, Swift 1,7-4 s; limite 15 s.
- Test: fixture con errori noti e file puliti per i cinque compilatori, parser, tool loop; rossi prima, verdi dopo. Nessun modello eseguito.
- Prossimo: confronto bench con e senza (`EARENDEL_WRITE_DIAGNOSTICS=off`) quando il coordinatore libera la GPU.
## 2026-10-29 — M1.29: ricette dei progetti importati (Claude, sessione laterale)

- All'importazione l'host Rust ricava senza modello come si compila, si prova e si avvia la copia (Cargo, pyproject/requirements,
  package.json, Makefile, CMake, SwiftPM, go.mod, `scripts/check.sh`, README/AGENTS/CLAUDE) e scrive `.earendel/recipe.json` e `RECIPE.md`.
- Uno strumento mancante è nominato («non è installato su questo Mac»), mai sostituito; Progetti → «Ricetta…» la mostra e la modifica.
- I controlli obbligatori del lavoro sono build e test della ricetta, eseguiti offline nella sandbox su una copia in `build/recipe-src`.
- Test: 19 di rilevazione su fixture per ecosistema, esecuzioni reali in sandbox (cargo, go, python), job e sessioni; nessuna corsa di modelli.
- Prossimo: con la GPU libera, due progetti open source reali importati nell'app, una piccola modifica chiesta ad Arc in ciascuno.
## 2026-10-29 — M1.29: verifica delle pagine web con il browser dell'host (Claude, sessione laterale)

- Motore: WebKit di sistema tramite un piccolo helper Swift (`web_check.swift`), nessun Chromium da scaricare; finestra mai mostrata, dati non persistenti.
- L'host serve i sorgenti del progetto su una porta privata di 127.0.0.1; ogni altra origine è bloccata (regole di contenuto, link e moduli fermati nella pagina, navigazioni e popup rifiutati).
- Passi: clic per nome accessibile, scrittura in un campo per etichetta, tasto; risultato: testo, controlli, errori di console, file mancanti, screenshot.
- Arc ha `check_web` solo nei progetti web; il verificatore di accettazione ha il tipo `web` (errore in pagina = programma fallito).
- Test: 7 sandbox (pulsante funzionante e rotto, trappola di rete: 0 connessioni), 5 checker, 1 tool loop. Nessun modello eseguito.
- Prossimo: una richiesta reale di pagina web, verificata da capo a fondo, quando GPU e schermo sono liberi.
## 2026-10-29 — M2.0: dipendenze esterne e pacchetto di strumenti offline (Claude, sessione laterale)

- Inventario verificato (codice, `otool -L`, `which`, processi): 27 risorse esterne; i binari dell'app usano solo librerie di macOS.
- Le build di Arc prendevano Node e ffmpeg da Homebrew e Rust da rustup: ora l'host Rust usa prima un pacchetto fissato
  (Node 24.19.0, Rust 1.97.1, ffmpeg 9.0.2) preparato da `scripts/prepare_toolchains.py`, anche offline da un kit.
- Test: 11 Python (archivi finti, nessuna rete) e Rust (risoluzione, link e percorsi rifiutati, policy invariata per Homebrew).
- Progetto dell'installatore offline in `docs/offline/installer.md`.
- Prossimo: preparare il pacchetto su questo Mac e provare job Rust, Node e ffmpeg dal pacchetto; poi mirror dei crate.

## 2026-10-28 — M1.27: contratto di accettazione e verificatore indipendente (Claude, sessione laterale)

- Causa: «Progetto verificato» voleva dire solo «nessuna riserva della revisione»; un programma che ignorava i dati è stato consegnato così.
- Ora, prima del codice, 2-4 prove «dato questo, vedi questo» dalla sola richiesta, mostrate con «Ecco cosa preparo».
- A fine lavoro un verificatore che non vede né codice né test di Arc esegue il programma come la persona, più controlli universali (uscita non vuota, segue i dati, regge un piccolo cambiamento).
- La parola la scrive l'host: «verificato» solo se le prove sono passate, altrimenti «Consegnato con riserve» con il motivo. Python e Rust, differenziale 0 differenze.
- Bench: `labelled_verified`, tasso di falsi accettati, task `sw-timesheet-hours-python`.
- Prossimo: misura su GPU (giro rapido con e senza `--no-contract`).

## 2026-10-29 — M1.28: programmi che non dipendono dalla cartella di lavoro (Claude, sessione laterale)

- Causa del fallimento S4 delle spese (`progetto-fdbb519e1aa1`): app e test salvavano con nomi relativi; i test giravano
  nella cartella del progetto e si sovrascrivevano a vicenda, l'app aperta dal Finder parte da `/` e non salva nulla.
- Host Rust: test Rust, `launch_gui` e `observe_app` partono da una cartella vuota propria; ciò che vi resta fa fallire il
  check o rifiuta il finish (al massimo due volte). Modulo `earendel_macos`: `data_dir` e `test_dir`, documentati nell'API.
- Test: sandbox, job e SDK, rossi prima e verdi dopo; nessuna corsa di modelli (GPU riservata).
- Prossimo: misura sul bench quick e un'app a finestra reale riaperta dal Finder; poi decidere per i test Python e Node.
## 2026-10-29 — M1.27: i job di progetto leggono PDF, Office e notebook allegati (Claude, ramo ai/031-document-reading)

- Prima il job vedeva un PDF allegato solo come "binary": `read_file` leggeva i sorgenti UTF-8, non `build/in/`; l'estrattore della chat è quello di Open WebUI nel container, non riusabile dal job.
- Nuovo crate `earendel-documents` (pdf-extract 0.12.1, calamine 0.36.1, zip 8.6.0, quick-xml 0.41.0, flate2; tutte MIT/Apache, checksum in `docs/third-party/documents.md`): PDF per pagina con le righe delle tabelle, .docx, .xlsx per foglio (valori delle formule, date ISO), .pptx per slide, .ipynb celle e output.
- Limiti: 12.000 caratteri per lettura (20–80 s di prompt su Medium), pagine da 4.000, 16 MiB, 64 MiB decompressi contati davvero, processo separato con limite CPU ucciso a 30 s (due review di sicurezza recepite).
- Il PDF/Word/PowerPoint allegato è materiale da leggere: niente obbligo di eseguire il programma su di esso; l'.xlsx resta un dato.
- Test: 13 del crate e 6 del job, falliti prima; `scripts/check.sh` verde.
- Prossimo, con la GPU libera: nell'app vera una richiesta che usa un valore del datasheet PDF e uno dell'.xlsx allegati, controllando il programma consegnato.

## 2026-10-29 — 0.3.1: calcoli, allegati, risposta dei comandi, backup (Claude, ramo ai/031-chat-attachments)

- Cause: il calcolo a parole con "fammi vedere i passaggi" veniva rifiutato dall'elenco di parole ammesse; il router non sapeva che la chat legge PDF e vede le immagini; il comando riuscito mostrava prima il comando; `backup.sh` cercava gli allegati in `$EARENDEL_ROOT` invece che dove il container li monta, e senza `VERSION` si fermava.
- Router: set nuovo `attachments-r1` 7/14 → 14/14; a1 8/8, c1 30/30, h1 52/52 invariati (Light).
- `scripts/check.sh` verde (1413 + 33 Python, Node, rust-host 582, differenziali). App in `output/dist-031-chat-attachments/`.
- Prova reale su stack isolato (host della build, Open WebUI separato, HOME di prova), richieste nuove: calcolo 116,5 con passaggi PASS; ricevuta PDF PASS; disegno PASS (vista diretta del modello); lettera PDF in inglese PASS; conteggio righe CSV PASS con il comando come dettaglio; totale bollette FAIL: il comando indovina la colonna senza vedere il file (nuova causa, LEARNINGS).
- Backup dal repo con HOME di prova: 61 chat, 70 allegati = 70 reali. Dati di Giuseppe invariati.
- Prossimo: mostrare le prime righe degli allegati di testo a chi scrive il comando, misurato sui set di routing.
## 2026-10-29 — 0.3.1: le correzioni modificano il progetto giusto (Claude, sessione laterale)

- Causa (righe S4 20, 23–25, lette dalle chat salvate e dai job): l'host cercava il progetto solo se
  ogni messaggio in mezzo era di sviluppo; una domanda o un comando in mezzo faceva partire un progetto
  nuovo da zero. Il nome copiato da Progetti locali non era riconosciuto, e Arc non vi compariva.
- Corretto in Rust: conta la ricevuta più vicina, si ferma solo un annullamento esplicito; lingua dai
  sorgenti; nome `progetto-…` riconosciuto; Progetti locali elenca i progetti di Arc; un comando in
  chat riceve il programma consegnato in `progetto/`.
- Test nuovi che falliscono senza la correzione: intent, runtime, sessioni, comandi; check.sh verde.
- Prova isolata sui modelli veri (Open WebUI e HOME di prova, `isolated_stack.py`): 5 correzioni nuove, una dopo il riavvio dell'host e una da chat nuova col nome incollato, tutte sullo stesso progetto e senza perdere niente; il comando esegue `progetto/main.py` (6, l'allegato dà 7). Dati di Giuseppe invariati.
- Prossimo: la parte nella finestra Swift (chat, Progetti locali, «Copia nome»), che richiede l'app sulla 47321.

## 2026-10-29 — Passaggio al motore Rust, release 0.3.0 (Claude, sessione laterale R1)

- S1 rimisurato sul commit del passaggio (rust/migration `dd79c4e4`): 1.276 su 1.415 = 90,2 % con la
  regola del 26/10; senza credito alle prove native 87,9 %; solo test con Rust raggiunto 81,3 %.
  Il 90,2 % del 27/10 era un conteggio della mappa, non di una prova: corretto con la sessione Rust.
- Unione di `rust/migration` in `main` con commit di merge `2d49fa64`, 0 conflitti (provata 4 volte, rc1–rc4).
- `scripts/check.sh` verde sul commit del passaggio (1.406 + 33 Python, 6 Node, 578 Rust); il file
  delle diagnostiche di Giuseppe non è cambiato (righe, ultimo evento e SHA-256 uguali).
- 0.3.0: firmata e notarizzata, controlli isolati 10/10, 3/3 lavori verificati; `/Users/user/Repos/Formray/earendel/output/dist-0.3.0/Earendel.app`
  (zip SHA-256 `835101eb22000a4b…`).
- Non ancora in Rust (solo Python, spenti di base): sotto-agenti e Docker. Ritorno a Python:
  `open --env EARENDEL_HOST=python Earendel.app`.
- Prossimo: Giuseppe copia l'app in /Applicazioni; poi i rami 0.3.1 dopo revisione e la Fase 3 (disco).

## 2026-10-29 — Hermes: analisi approfondita e prove dei contratti (Codex)

- Report: `docs/research/hermes-agent/deep-review-2026-10-29.md`; script/log/hash e ledger REA esportato in `deep-2026-10-29/` (analisi semantica parziale).
- Suite Hermes selezionate: 333 PASS e 6 skip; un primo guard FAIL sul percorso installato è conservato e passa su copia dei sorgenti non modificata.
- DB reale e SIGKILL: 221 append recuperate, 50 rotazioni coerenti; effetto simulato senza risultato → UNKNOWN; dedup admission e coda fermata provati.
- Loop/HTTP/strumenti reali con peer pilotato: feedback e correzione guidata funzionano; anche due solleciti ignorati possono terminare con codice errato. Nessun modello reale.
- Discovery rimandata (13 tool Arc: circa 1791 token stimati); promozione skill da conteggi caller riprodotta; Docker/delegate Python non ancora portati nel Rust esaminato.
- Prodotto/modelli/configurazioni invariati; baseline `scripts/check.sh` verde già registrata (1401+33, 6 skip, 6 suite Node, SDK), nessun sottoinsieme bench di modello interessato.
- Prossimo operativo invariato: S4 Rust e accettazione già assegnata; poi journal, ambiente offline e provenienza skill proposti, da qualificare separatamente.

## 2026-10-26 — M1.26: Claude dentro Earendel come misura permanente (Claude, sessione laterale B)

- `bench/tools/claude_actor.py`: un agente Claude headless al posto dell'attore, tramite il bridge; nessuno strumento proprio
  (`--tools ""`), solo `show`/`reply`/`write_gaps` via MCP; poi il verificatore nascosto e una riga in `bench/results.jsonl`.
- Audit automatico della sessione: altri strumenti offerti o usati → esito `invalid`. Verificato sulla CLI 2.1.283; le sole
  regole Bash non bastano (Claude Code lascia passare `echo` e redirezioni), `--safe-mode` scarta il server MCP.
- `bench/tools/claude_matrix.py` e `docs/research/claude-in-earendel/matrix.md` (righe in attesa della GPU).
- Prossimo: le 45 esecuzioni (Claude, Heavy, Medium sui 15 rapidi) sul main di quel momento, quando la GPU è di B.

## 2026-10-26 — Hermes Agent: ecosistema, corse misurate, integrazione (Claude, sessione laterale E)

- Ecosistema da fonti primarie: 257.048 stelle, 101.955 skill nell'indice, 211 skill nel repository (202 MIT); `docs/research/hermes-agent/ecosystem.md`.
- Hermes v0.22.5 installato e isolato (sandbox, offline, contesto 64K) sulle due richieste del bench: 1 PASS su 4 (Medium k-means). CSV con Heavy e Medium FAIL su un solo caso (7/7 report, 7/8 errori); k-means con Heavy si blocca con k = n dopo aver detto «verificato». Arc Heavy: CSV 0/6, k-means 3/4.
- Nuovi moduli (con test): `earendel_mcp.py` (Earendel come strumento MCP, provato con Hermes reale), `skill_candidates.py` (0/18 skill di programmazione di Hermes ammissibili così come sono), `skill_usage.py` (letture e verdetto dell'host per skill).
- Decisioni: Hermes non sostituisce il motore di Arc; MCP adottato; skill della comunità solo riscritte e misurate; lista di adozione di 18 voci con responsabili A, C, F, E.
- Prossimo: una build reale via MCP su GPU libero; A collega `skill_usage`.

## 2026-10-26 — M1.25 e M1.24: tempi per Medium, skill apprese da lavori verificati (Claude, sessione laterale A)

- M1.25: limiti del brief (435 s) e del suo controllo (247 s) derivati da 8 token/s; un lavoro con turni misurati tutti sotto 15 token/s ha la scadenza allungata una volta da 60 a 90 minuti; ogni lavoro riporta `phase_seconds`. Rifiuti dell'accettazione con il comando eseguito e lo stderr.
- M1.24: dopo un lavoro nativo verificato dall'host una chiamata può proporre una skill (regole di Hermes Agent, MIT); l'host rifiuta percorsi, testo della richiesta o del bench, patch di skill non lette; promozione solo se il bench non peggiora; archivio, mai cancellazione; spento per il gate umano.
- Test: `tests/test_skill_learning.py`, `tests/test_environment_gaps.py`; `scripts/check.sh` verde (1364 + 33).
- Non misurato: lo scrittore di skill e la scadenza allungata su Heavy e Medium (serve uno slot GPU).

## 2026-10-26 — M1.23: le lacune dell'ambiente trovate da Claude dentro Earendel (Claude, sessione laterale A)

- Corrette con test (`tests/test_environment_gaps.py`): brief che contraddiceva la richiesta (cargo inesistente, voci tagliate a 400 caratteri, testi esatti, controllo che toglie solo voci con citazione letterale della richiesta, al massimo 3); prompt e review ora concordi sui formati fissati dalla richiesta; shell senza glob (`-f` dopo `--emulate sh` è noglob) e senza `sh`; `rust_build` dice "nessun avviso"; `observe_app` riporta finestra e ciò che la cattura dell'app ha visto; `delete_file`, `on=previous`, ricompilazione di `build/app` prima dell'uso; lunghezza misurata nel rifiuto del riepilogo.
- Non reale: "build finale mai eseguita" in 1b (l'accettazione è girata).
- Bench su 43eb3289, una prova per compito: Heavy 2/4 (sensori e k-means passano; k-means 0/4 e sensori 1/4 prima), Medium 1/4 (csv e k-means al limite di 60 minuti, il sorgente di k-means passa il verificatore).
- Corretti anche: argomenti fissi persi dall'accettazione (`./app --fast`), test della pulizia dei processi che vedeva `sleep 60` di altri programmi.
- Prossimo: skill apprese da lavori verificati (P1/P2 Hermes); per Medium il limite è il tempo.

## 2026-10-25 — R0.1: bytecode precompilato nell'app, verificato (Claude, sessione laterale)

- Il passo `compileall` c'era già da 0.2.22, ma senza controllo: ora `scripts/bundle_bytecode.py` compila host e libreria standard (senza test, interfacce grafiche e pip) e ferma il build se un `.pyc` manca, è a timestamp o non corrisponde al sorgente.
- Misura sull'app costruita (firmata, sigillo intatto dopo gli avvii): avvio vero di `task_loop.py` 0,068–0,100 s di CPU e 86–94 ms alla prima risposta, contro 0,36–0,39 s e 389–402 ms di 0.2.19. Il "0,17 s" scritto prima era sbagliato.
- Dimensioni: app 70.208 → 83.228 KiB, ZIP 26,3 → 31,7 MB (pip escluso: −5,8 MiB rispetto a 0.2.22).
- Prossimo: fase 0.2 del piano Rust (togliere il motore plan dopo la parità sul bench), o il task successivo di Now.

## 2026-10-25 — M1.20: una shell per Arc nei progetti (Claude, sessione laterale)

- `run_command` passa ogni riga che non è un solo programma ammesso a una shell (zsh in modalità sh) nella stessa sandbox: niente rete, legge solo progetto e cartelle di sistema, scrive solo in `build/`; PATH con i programmi di sempre e 76 strumenti Unix; pbcopy, osascript, open, curl assenti.
- Test dei confini nella sandbox vera (pipe, scritture e letture fuori, rete, programmi che agiscono sul Mac, processi rimasti); `scripts/check.sh` verde.
- Bench, Heavy, 4 compiti con e senza shell: comandi rifiutati 0 contro 18, superati 2/4 contro 0/4 (una prova per braccio), turni 233 contro 294, 139,6 contro 157,3 minuti.
- Trovati durante la misura: `/bin/sh` di macOS scrive gli here-document in `/tmp` (corretto con zsh); il comando registrato nella memoria del progetto si rieseguiva diviso in parole (corretto).
- Prossimo: provare dalla chat nativa richieste nuove in cui Arc usa la shell.

## 2026-10-25 — Analisi della migrazione dell'host a Rust (Claude, sessione laterale)

- Scritta `docs/research/rust-migration/README.md`: inventario dei 55 moduli (24.287 righe, solo stdlib), grafo delle dipendenze, crate con licenza e data, parti difficili con riferimenti al codice, stime per modulo, test, rischi, criteri di stabilità, piano in fasi.
- Stima: 55–80 giornate-agente (±35 %), più 6–9 di preparazione in Python; ordine: test e replay dei job, poi strangler S1 nucleo PyO3 → S2 sandbox → S3 job runner → S4 modulo su 47321.
- Misure (nessun modello, Mac carico 270–500): avvio del modulo 1,44 s (0,5 s CPU) perché l'app non ha bytecode, 0,25 s con cache, 8–21 ms in Rust; RSS 34–45 MiB; comando nel sandbox 95 ms di cui ≈ 38 di host; app 69 MiB, 96 % Python.
- Trovati: sette moduli dell'host girano anche dentro Open WebUI (filtri concatenati); un socket Rust ha `SO_REUSEADDR` e romperebbe il lease delle porte; i programmi Python di Arc usano l'interprete dell'host.
- `check.sh`: un test a tempo fallisce col Mac saturo, passa da solo (LEARNINGS).
- Prossimo: fase 0.1, bytecode precompilato nell'app (una riga nel build, −0,4 s di CPU a ogni avvio).

## 2026-10-25 — Avvio con Light sfrattato e risposte lunghe in chat (Claude, sessione laterale)

- Avvio 21:35 del 24/10: Light caricato (200 alle 21:35:17.33), sfrattato 50 ms dopo da una richiesta Heavy del bench (num_ctx 65536); `prepare()` rileggeva `/api/ps` e falliva. Ora un precaricamento riuscito vale "pronto" e il testo dice chi occupa la memoria; errore di caricamento, modello assente, Ollama irraggiungibile restano errori, con il motivo di Ollama.
- Chat 16:02: risposta estrazione in streaming da 51 s, sostituita a 77 s (limite fisso 45 s). Chat 17:01: Heavy ha ragionato 7458 token per 120 s senza testo visibile.
- Ora una risposta che cresce riceve di nuovo il suo limite, fino a 600 s (4800 token a 8 token/s, Medium); alla scadenza resta il testo mostrato con "Risposta incompleta"; ragionamento senza risposta: messaggio con la durata.
- Test che falliscono prima e passano dopo: `test_model_preparation` (Ollama finto, chunked), `test_reasoning` (repliche dei due turni). Nessuna prova dal vivo: un bench Heavy girava.
- Prossimo: prova nell'app nativa di una risposta lunga e di un avvio con un altro client Ollama attivo.

## 2026-10-25 — M1.18 notte: la correzione degli invitati regge, 0.2.19 → 0.2.21 (Claude)

- 0.2.19: Arc vede l'output di prima sul file della persona; l'host confronta le righe dopo ogni modifica.
- 0.2.20: confronto anche parola per parola (le righe cambiano tutte quando si chiede un nuovo formato).
- 0.2.21: il revisore prende i requisiti dalla richiesta, non dal brief (il brief aveva inventato "ogni altro valore = non risposto").
- Risultato in app su 0.2.21: correzione giusta in 10 min (conteggi, nomi sotto, solo Martina Costa senza risposta, totale 21).
- Router italiano contro inglese: 52/52 in entrambe le lingue, stessi tempi; il brief in inglese resta da misurare.
- Sessioni: analisi migrazione Rust (55-80 giornate-agente, guadagno < 0,1 % per job), Muse Glimmer (da misurare, non adottare), avvio e chat più robusti.
- Prossimo: 0.2.22 con bytecode (avvio del modulo 0,5 → 0,17 s CPU), brief in inglese sul bench.

## 2026-10-24 — M1.18: prova dalla chat nativa con allegati e correzioni, 0.2.13 → 0.2.18 (Claude)

- Cinque cause trovate nei log reali e corrette con test: il router non sapeva che la chat aveva già un progetto; la nota degli allegati nominava `run_command`; nell'app la cronologia si leggeva solo dopo "ok/correggi…"; le rotte si perdevano al riavvio; un percorso citato bloccava il progetto.
- Nuovo set `bench/routing/attachments-a1.json`: 7/8 → 8/8; `commands-c1` resta 30/30.
- Invitati (Node, CSV allegato, 0.2.15): consegnato in 16 min, corretto a mano; la correzione partì da zero e fallì (errore Ollama a metà flusso, ora registrato).
- Righe di codice (Rust, 0.2.18): consegnato in 7 min, corretto; correzione dopo riavvio completo del modulo: stesso progetto, 5 min, corretta (file per linguaggio, cartelle saltate).
- Invitati su 0.2.18: la correzione continua lo stesso progetto (20 min) e sistema i conteggi, ma rompe due cose giuste ("non risposto" include chi ha detto no, nomi spariti); la revisione non se ne accorge.
- Prossimo: dopo una modifica a un progetto continuato, l'host rilancia il comando precedente sul file della persona e mostra ad Arc cosa è cambiato rispetto all'output di prima.

## 2026-10-24 — M1.16: memoria del progetto e preferenze (Claude, sessione laterale)

- Ogni progetto ha `.earendel/ARC.md` (max 2 KB, cartella dell'host: mai sorgente, mai revisionato, mai esportato, mai dato al brief, nessun link seguito).
- Alla consegna lo scrive l'host con i fatti che ha: riassunto di finish, ultimo comando sul file della persona e prime righe dell'output, verdetto della revisione; Arc può aggiungere una nota di ≤ 300 caratteri (argomento `memory` di finish).
- Ogni turno successivo lo legge prima della lista dei file; l'host aggiunge la risposta della persona in "Corrections so far" anche se il job fallisce.
- Preferenze per account (lingua; per l'italiano virgola decimale e gg/mm/aaaa) ricavate senza modello, una riga nell'apertura.
- Test: `tests/test_developer_memory.py` (22), `scripts/check.sh` verde. Nessuna inferenza (GPU occupata).
- Prossimo: cinque correzioni dalla chat nativa per misurare se Arc usa il comando registrato per riprodurre il difetto.

## 2026-10-24 — Tempo dell'host per job (Claude, sessione laterale)

- Misurato su sei job veri di Heavy (8–26 min) e con il `Workspace` reale su copie dei progetti: l'host è l'1–4 % (7–27 s); turni del modello e revisione sono il 95–99 %.
- Unico costo vero: dopo ogni comando in sandbox la ricerca dei processi rimasti usava `lsof` su tutti i processi (0,38 s su 0,47 s). Ora legge le cartelle da libproc in ~4 ms, stessi tre criteri, `lsof` di riserva.
- Misura A/B alternata: 0,46–0,66 s risparmiati per comando, 0–13 s per job. Riuso dei check a fine lavoro non fatto: varrebbe ≤ 1 s.
- Nota: `docs/research/host-time-2026-10/`. Prossimo: invariato (M1.11); la velocità si guadagna sul modello, non sull'host.

## 2026-10-24 — Notte: 0.2.11/0.2.12, Heavy contro Qwen3-Coder-Next (Claude)

- 0.2.10–0.2.11: allegati dalla chat (mancava il selettore file nella finestra nativa), niente test scritti da Arc per gli script, ripresa dopo un riavvio di Ollama, programma legato alla copia del file rifiutato, domande tecniche vietate al brief.
- Claude Code sullo stesso modello: 0/3 contro Earendel 1/3 (+1 giusto perso per il riavvio di Ollama); più veloce 3–7×.
- Giro notturno, 5 richieste nuove: Heavy 3 + ½ in 67 min, Qwen3-Coder-Next 1 + ½ in 169 min. Heavy resta; Coder-Next rimosso.
- Velocità: il revisore buttava 5 minuti di ragionamento oltre il limite; il modello veniva ricaricato a ogni cambio di contesto. Corretti in 0.2.12. Guida sul clustering (riavvii).
- Errore mio: la sessione di pulizia, con un'istruzione mia sbagliata, ha perso tre scratchpad di Discman (~5 GB). Regola salvata.
- Prossimo: misura dei tempi della 0.2.12 e prova dalla chat con il fondatore.

## 2026-10-23 — Prova 0.2.8 dalla chat e correzioni (Claude)

- 5 richieste nuove dalla chat nativa (Heavy), programmi usati a mano: 0 funzionanti su 5, 1 a metà. Corse (Python): durate `1:07:05` lette come numeri. Duplicati (Rust): parola "mostri" presa per finestra, 30 rifiuti di finish (difetto host). Spese coinquilini (Node) e disdette palestra (Python): logica giusta (3 bonifici; regressione logistica vera, 86% su clienti mai visti) ma intestazioni esatte inventate. Simon (Rust): funziona, ma "Invio" impossibile nel kit, sequenza sempre uguale.
- Analisi di 29 richieste (sessione laterale): la verifica finale non convalidata bloccava programmi giusti 8 volte su 8.
- Corretti con test: durate nel lettore; oracolo blocca solo se convalidato; il modello decide la finestra; vista live chiusa a fine lavoro (il messaggio di errore veniva coperto); al limite dei turni l'host verifica e consegna; kit con Invio, Tab, Backspace, numeri e `random_seed()`. Uniti: `try_input_variants`, file allegati nei progetti (M1.13), lettore Node `leggi_dati.js`.
- Prossimo: 0.2.9 e prova dalla chat con file veri allegati.

## 2026-10-23 — M1.13: il file vero nel progetto (Claude, sessione laterale)

- Il file allegato al messaggio che chiede un programma arriva nel progetto (`build/in/`, max 4 file da 1 MB, nomi puliti, link mai seguiti); Arc ne vede le prime righe.
- `finish` è rifiutato finché il codice attuale non è stato eseguito su quel file; poi l'host lo riesegue su una copia intatta e rifiuta crash, tempo scaduto o nessun output.
- Il brief descrive le colonne per significato, mai come intestazioni esatte indovinate.
- Test: uno script scritto per l'intestazione `date,revenue` viene rifiutato sull'export vero `Data;Incasso (€)` nella sandbox reale. Nessuna inferenza (GPU occupata).
- Non fatto: chiedere righe di esempio quando nulla è allegato (i job del bench non possono rispondere). Ramo non unito.
- Prossimo: prova dalla chat con cinque richieste di dati e un export vero allegato.

## 2026-10-23 — M1.12: varianti dell'input (Claude, sessione laterale)

- Nuovo strumento di Arc `try_input_variants`: riscrive un campione che il programma già legge come lo scrivono gli export veri (separatore, virgola decimale, migliaia, date in tre formati con e senza ora, durate h:mm:ss e mm:ss, BOM, CRLF, righe vuote, intestazioni, ordine colonne, colonna in più) e mostra dove l'output cambia.
- Test: il caso del 23/10 ("33:42" letto come 3342) viene mostrato come `6:29/km → 642:42/km`; un programma robusto passa tutte e 15 le varianti; scritture solo in `build/`.
- Nessuna inferenza (GPU occupata dalla sessione principale). Ramo `ai/m1-12-input-variants`, non unito.
- Prossimo: misurarlo nella chat dell'app (Arc lo usa? corregge ciò che vede?), poi decidere se renderlo obbligatorio prima di finish.

## 2026-10-23 — Notte autonoma: 0.2.7 e 0.2.8 (Claude)

- `main` unito e pulito (rami miei rimossi). 0.2.7: avviso ad Arc a 10 e 3 turni dalla fine. Prova di 5 richieste nuove dal motore dell'app (il fondatore dormiva, niente controllo schermo): 3/5 (quiz Node, k-NN, Pong); falliti i dati della cantina (file reale) e la tabella Markdown.
- 0.2.8: `leggi_dati.py`, lettore collaudato dei file reali, messo nei progetti Python di dati. Due richieste nuove (contatore luce, ordini e-commerce): entrambe giuste sui file reali.
- Prossimo: prova dalla chat della 0.2.8 con il fondatore al Mac; mesi in italiano; poi il gate sigillato.

## 2026-10-21 — Terza prova dalla chat, 0.2.4/0.2.5 (Claude)

- 5 richieste nuove: 3 funzionano (antispam naive Bayes, prenotazione sale Node, timer pomodoro), 2 fallite per difetti dell'host poi corretti: il segnaposto "[N bytes elided]" copiato in un file (0.2.5) e l'oracolo di accettazione che bloccava un programma giusto (0.2.6).
- Bilancio delle tre prove dalla chat: 4/5, 2/5 (richieste più difficili), 3/5. Prima di questa sessione: 0/5.
- Prossimo: provare la 0.2.6 dalla chat; poi il gate sigillato.

## 2026-10-20 — Seconda prova dalla chat, 0.2.3 (Claude)

- 5 richieste nuove e più difficili: 2 funzionano (parole più usate in Rust, contatore visite Node), 1 a metà (orologio in UTC), 2 fallite (previsione incassi: tempo scaduto; doppioni rubrica: turni esauriti).
- Nuovi difetti: un turno di ragionamento da 15 minuti, intestazioni ancora lette alla lettera, finestra che diventa vuota dopo ~40 minuti, ora locale ignorata.
- Prossimo: tetto per turno diverso per Heavy e Medium, lettura colonne verificata sui file veri, ricarica automatica della pagina.

## 2026-10-20 — Prova dalla chat vera, 0.2.2 (Claude)

- Prova nell'app con il fondatore al Mac: 5 richieste nuove da chat (Arc Heavy), programmi usati a mano: 4 funzionano (rinomina foto, lista spesa Node, confronto cartelle Rust, gioco con finestra), 1 no (previsione temperatura: media mobile, non impara).
- Trovati solo provando l'app: modulo `developer_acceptance.py` non incluso nel pacchetto (ogni progetto moriva alla fine) e chat ferma su "in corso" per errori imprevisti. Corretti, con test.
- Nuovo: la chat mostra il ragionamento di Arc in diretta ("Sto pensando…") e ogni azione.
- 0.2.2 notarizzata in Scarica. Prossimo: lingua delle risposte, fedeltà al senso della richiesta, intestazioni reali.

## 2026-10-20 — Svolta: il ciclo di Arc frenava i modelli (Claude, sessione principale)

- Causa letta nelle tracce: ragionamento spento, temperatura 0, memoria di 2 scambi, nessun freno ai cicli ripetuti, programma mai eseguibile, errori dei test nascosti.
- Corretto in `developer_tools.py`: ragionamento acceso, campionamento del modello, contesto 64k, blocco ripetizioni, `build/app` con input, piano, skill (8), riflessione, `observe_app` per vedere la finestra.
- Host: canale da 48 MB per il ragionamento, stop chiaro se manca uno strumento, pulizia di `build/` annidate, cattura schermo nella sandbox (replayd + IOSurface).
- Prova con richieste nuove usate a mano (Heavy): log web Rust, estratti conto Python, rete neurale XOR/cerchio, du in Rust giusti; accorciatore di link in Node rotto (server mai avviato nei test).
- Prossimo: unire revisore (`ai/m1-9-review-loop-breakers`) e porte di test (`ai/m1-9-test-ports`), poi 5 richieste nuove dalla chat dell'app.
## 2026-10-20 — M1.9: il revisore non blocca più su requisiti mai tracciati (Claude)

- Caso registrato u05 Heavy: traccia su 1 requisito su 23, 22 "non soddisfatti" mai esaminati, giudice che li conferma spiegando che il codice li soddisfa, 60 finish su codice corretto.
- Traccia sotto la metà dei requisiti: ripetuta una volta; i requisiti non tracciati passano dalla ricerca di differenze e non diventano mai rifiuti da soli.
- Il giudice dichiara `code_meets_request` dopo la spiegazione: se è vero il punto non blocca.
- Terzo finish sullo stesso sorgente: stop chiaro (`review_no_progress`) invece del rifiuto in cache.
- Test dai dati registrati, rossi prima e verdi dopo; nessuna inferenza. Da misurare nelle interazioni reali.
## 2026-10-20 — M1.9: i test di Arc avviano il server vero (Claude)

- Ogni `python_test`, `node_test` e `run_command` riceve 3 porte di loopback in `EARENDEL_TEST_PORTS`; prima ogni `listen()` falliva con EPERM e il server consegnato non veniva mai avviato.
- Il sandbox permette solo quelle porte su 127.0.0.1: l'host tiene occupati gli altri indirizzi (LAN, wildcard, IPv6), perché la regola del sandbox da sola apriva la porta anche verso la rete.
- Un test può fermare i processi che ha avviato (segnali solo ai figli).
- Skill node-http-server, sandbox-rules, debugging e verify-like-the-user aggiornate con esempi verificati nel sandbox da test automatici.
- Aperto: le porte di anteprima/API proteggono solo 127.0.0.1 e ::1 (stesso problema, segnalato).

## 2026-10-19 — M1.9: causa dei 4 falsi accept della serie Medium (Claude)

- Causa comune: il programma consegnato non veniva mai eseguito indipendentemente dal modello che lo ha scritto (solo i suoi test, lettura statica del revisore).
- kv-http: `node_test` accettato con exit 0 e output vuoto; ora un test passa solo con il riepilogo del runner (test eseguiti, zero falliti).
- Nuovo passo di accettazione prima della revisione: esegue gli esempi letterali della richiesta e i casi di un oracolo indipendente (valido solo se riproduce gli esempi).
- Test di regressione sui programmi registrati (modbus, cobs, page replacement, kv): rossi senza il passo, verdi con. Nessuna inferenza durante la serie di base.
- Non misurato: qualità delle specifiche sui modelli reali, falsi rifiuti, latenza; branch non unito a `main` finché la serie non finisce.
- Prossimo: rilancio dei 4 task e del sottoinsieme quick con e senza `--no-acceptance` a GPU libera.

## 2026-10-19 — M1.8: prima il brief, poi il codice (Claude)

- Per ogni richiesta di progetto il modello prepara un brief strutturato (obiettivo, requisiti numerati, interfacce, vincoli, verifiche, domande aperte); la chat mostra "Ho capito così: …".
- Chiede solo se una domanda cambia il risultato; la risposta riprende dalla richiesta originale, riconosciuta dalla ricevuta del lavoro (non da un modello o da parole chiave).
- Il tool loop e il revisore v2 leggono il brief dopo la richiesta originale, che resta l'autorità; nessuna chiamata in più nei turni di chat.
- Non misurato: completezza dei brief, falsi accept del revisore, latenza (dopo la serie di base; `bench/run.py --no-brief` per il confronto).
- Prossimo: misure di M1.0 (4 strumenti), M1.4 e M1.8 quando la GPU è libera.

## 2026-10-19 — M1.3: il tool loop diventa il motore predefinito (Claude)

- Le richieste di progetto usano per impostazione il tool loop con revisione v2 (Heavy revisore se installato); il motore precedente resta dietro la voce di menu "Usa il motore di sviluppo precedente", senza più "sperimentale".
- File di impostazioni mancante o rovinato = motore nuovo; solo `{"engine": "plan"}` sceglie il precedente. Migrazioni e verifiche senza modifiche restano sul precedente.
- Corretti due punti segnalati dalla revisione di sicurezza nella cartella della chat (FIFO, limite totale dei file).
- Non verificato nell'app nativa: resta per il gate di test umano.
- Prossimo: M1.8 (brief strutturato prima del progetto).

## 2026-10-19 — M1.4: strumenti nel sandbox, primo compito video (Claude)

- Nuovo `run_command`: il lavoro può eseguire python3, node, rustc, ffmpeg e ffprobe (se installati) nel sandbox, senza rete, scrivendo solo in `build/`; `install_package` resta un segnaposto fino a M2.
- I test e i programmi possono avviare processi figli (serve per chi usa ffmpeg); i figli rimasti vengono uccisi a fine esecuzione, solo se sono nel sandbox (dopo la revisione di sicurezza).
- Compito nuovo `sys-video-clips-python`: verifica reale con ffprobe e fotogrammi decodificati; soluzione buona passa, rotta fallisce, un taglio in ritardo di 0,08 s viene scoperto.
- Non misurato con i modelli: la GPU è occupata dalla serie di base M1.1.
- Lato chat (decisione della sessione principale): quarto strumento `run_command` in una cartella privata per ogni chat; gli allegati vengono copiati, i risultati tornano come allegati verificati, la risposta la scrive l'host dai fatti.
- Due compiti di bench lato chat (video ridotto e muto, conteggi da CSV) e 30 richieste nuove per la misura dell'instradamento.
- Prossimo: dopo la serie di base, misurare l'instradamento con 4 strumenti (v2, h1, c1) e i compiti media e CLI.

## 2026-10-19 — M1.7: Heavy passa a GGUF (Claude)

- Confronto con gli stessi prompt: a contesto breve GGUF e MLX si equivalgono; a ~20k token GGUF è circa 2,5 volte più lento (generazione 18–24 contro 54–62 token/s).
- Stabilità: 8 lavori reali di Heavy GGUF (tool loop + revisore v2, GGUF anche come revisore), 120 minuti, 555 chiamate, nessun errore del motore; u05 superato 7 volte su 7.
- Correzione: u04 è fallito una volta per un difetto del codice del modello (neuroni iniziali su una diagonale stretta, colore inventato), non per la cattura dello schermo: M1.6 è stata smentita. Riga di audit 34 in `bench/results.jsonl`.
- Dal secondo giro solo u05, senza verifica a schermo (il founder usava il Mac).
- Decisione: Heavy come GGUF tramite `prepare_models.SOURCES`; il cambio avviene al prossimo avvio dell'app, i pesi MLX non sono stati cancellati.
- Prossimo: M1.2 (in corso in un'altra sessione), poi M1.3 con Heavy revisore stabile.

## 2026-10-18 — M1.2: Arc Bench v1, 30 compiti con verificatori provati (Claude)

- 30 compiti: software 8, ML 8, sistemi 7, hardware 7; livelli L1:1 L2:4 L3:13 L4:12; 15 nel giro rapido.
  27 scritti da quattro agenti in parallelo e rivisti qui; ognuno ha una soluzione buona (passa) e una
  rotta con un difetto realistico (fallisce), riprovate in `check.sh` (`tests/test_bench_tasks.py`).
- Verità esterne: xxd, tar, patch, otool e binari Mach-O veri, dispositivi simulati (pty, bus I2C, CAN,
  Modbus), dati generati e valutati su parti nascoste. Libreria comune `bench/tools/verify_lib.py`.
- Kohonen v2 sostituisce U04: boccia anche i colori mostrati che non sono sullo schermo; provato a mano.
- Sicurezza: tre falle chiuse (loopback troppo largo, `patch` e `screen_truth` fuori dalla gabbia).
- Prossimo: misura di base del giro rapido su Medium e Heavy quando la GPU è libera (M1.7 in corso).

## 2026-10-18 — M1.6: ipotesi smentita, U04 è un fallimento vero (Claude)

- Misurato nella stessa scena di U04 (strisce dietro, app davanti): la cattura dell'SDK vede la
  propria finestra (8,7 % contro 8,5 % di ScreenCaptureKit). Nessun difetto dell'host.
- Riscritta la cattura su ScreenCaptureKit (blocchi Objective-C a mano, ~200 ms): funziona ma non
  misura meglio (7,5 %), quindi annullata; codice e misure in `output/bench/2026-10-18/m1.6-capture-experiment/`.
- U04 Medium + tool loop torna `fail` L3 (riga 24 corregge l'audit sbagliato della riga 17): la rete di
  Kohonen del modello non separa il colore scuro della finestra (neuroni morti). Falso accept della revisione.
- Report: ML, Medium, tool loop 1/2 a L4, nessuna frontiera; 1 falso accept della revisione.
- Prossimo: M1.2 (30 compiti).

## 2026-10-18 — M1.0 fatto (prova nativa in attesa): la chat decide con il modello e con gli strumenti (Claude)

- Niente più parole chiave né selettore davanti: il modello scelto riceve la conversazione e tre strumenti (`start_project`, `create_file`, `reply`) e decide la prima azione; con Heavy decide Light (Heavy da solo sbagliava 4–7 %).
- Pulsante "Progetto" nella casella del messaggio; riga di avanzamento sopra la casella, con fase, tempo e percorso scelto.
- Misura (prima azione corretta), set nuovo h1 (52): Light 100 %, Medium 100 %, Heavy 96,2 % da solo e 100 % con Light che decide; set v2 (105, seconda passata): 100 / 99,0 / 93,3 %; parole chiave 74 %.
- La richiesta del founder ora avvia il progetto (rust, finestra, Desktop) con Medium e con Heavy→Light, verificato dal vivo.
- Corretti: test che leggevano le impostazioni reali dell'app; nessun test chiama più un modello vero; nessuna inferenza senza autenticazione.
- Non verificato: prova nell'app nativa (accesso negato); pronte 50 richieste mai viste in `bench/routing/native-app-sample.json` per il gate di rilascio.
- Prossimo: M1.2.
## 2026-10-18 — M1.1: runner di Arc Bench (Claude)

- `bench/run.py`: la richiesta passa per lo stesso job dell'app (classe scelta da `developer_runtime`,
  revisore v2 con Heavy, sandbox, 3600 s), poi il verificatore nascosto; una riga JSONL per run,
  evidenze in `output/bench/<data>/` della cartella principale. `bench/report.py`: tasso e frontiera.
- U05 ha un verificatore L3 (script da terminale senza librerie esterne, test propri), provato su
  soluzione buona e rotta; sandbox stretta (solo Python, niente Apple Events) dopo una revisione di sicurezza.
- Misura, Medium + tool loop: U05 **pass** L3 (26 min, accuratezza 94 %; verificatore 8d259581). U04 accettato dal job ma l'L3
  non vede il colore della finestra dell'app (difetto host M1.6): `error` per audit, non colpa del modello.
- `check.sh` era rosso su `main`: 9 test leggevano l'impostazione reale dell'app (motore "tools"). Corretto.
- Prossimo: M1.2 (30 compiti); M1.6 rende U04 di nuovo misurabile.

## 2026-10-18 — Confronto dei loop chiuso, consolidamento, build 0.1.26 di prova (Claude)

- M0.1: tool loop + revisore v2 (Heavy revisore) certificano U04 corretto su Medium e Heavy e U05
  su Medium; il loop attuale dà un falso PASS (U04 Medium) e un `correction_limit` (U05 Medium).
  Benchmark finale del revisore v2 sul codice committato: 17/21 ma 2 falsi accept, e un verdetto
  si ribalta ripetendo (v1 8/17): la revisione filtra, non certifica. U05 Goose Medium: non
  certificato (difetto reale trovato). Dettagli in `docs/research/ear-104-developer-actor-2026-10/`.
- Fermo per crash del motore Heavy MLX (prompt Goose da 83k token; `cache: offset`): LEARNINGS.
- Correzioni: dove vanno i test nel messaggio `missing_tests`; contesto degli agenti esterni a 32k.
- M0.2: ramo unito in `main` (`8b2740f9`), `scripts/check.sh` verde (954 + 33 Python, 4 Node, SDK).
- Nell'app: voce di menu "Sviluppo sperimentale: strumenti e revisione v2", spenta di default.
- Build 0.1.26 firmata e notarizzata in `~/Downloads` (SHA-256 `0cf679a7…a528`).
- Prossimo: prova del founder sulla 0.1.26; M1.1 (runner del bench).

## 2026-10-18 — Verifica nel mondo reale, check unico (Claude)

- Livelli di verifica L0–L3 in bench/README.md: un PASS richiede l'uso reale dell'artefatto.
- SDK: modalità sonda (`EARENDEL_PROBE*`); `bench/tools/screen_truth.swift` (pattern sullo schermo
  reale + misura con ScreenCaptureKit); verificatore reale di U04.
- Primo giro L3 su U04 Medium: tempo reale e reset corretti; conta 4 colori su 5 perché la cattura
  dell'SDK non vede la finestra dell'app (difetto dell'host, task M1.6).
- `scripts/check.sh`: 903 + 33 test Python, 4 Node, SDK Rust, tutti verdi; Python e Node scelti
  esplicitamente (prima giravano versioni vecchie a seconda della shell).
- ROADMAP: domini come asse principale, livelli 1–5 come attributo, giri rapido/completo.
- Prossimo: M0.2 (spostare la cartella principale su `main`), richiede conferma del founder.

## 2026-10-17 — Riorganizzazione del progetto (Claude)

- Nuovo sistema di lavoro per qualunque AI: AGENTS.md (manuale), ROADMAP per capacità misurate
  (M0–M9, obiettivo 2027-10), LEARNINGS (memoria), Arc Bench (banco di prova), prompt per fase.
- Archiviati in `docs/archive/codex-2026/` roadmap, AGENTS, pianificazione, validazioni e hub
  delle sessioni dell'era Codex; note di rilascio in `docs/releases/`.
- Pulizia disco: da 87 a 140 GB liberi (pesi MLX duplicati, immagini e cache Docker vecchie).
- Prossimo: M0.1 (confronto dei loop, sessione in corso), poi M0.2 consolidamento su `main`.

## 2026-10-16 — Subentro a Codex, release 0.1.25 (Claude)

- Trovate le cause reali del mese perso: crash MLX su M2, SDK senza accesso allo schermo,
  classificatore di intenti, limiti di tempo impossibili, nessuna copia sul Desktop.
- 0.1.25 firmata e notarizzata. Medium GGUF costruisce un'app Rust che conta i colori dello
  schermo (2423 osservati); la rete neurale resta assente nel vecchio loop.
- Avviata la sessione del tool loop: U04 (Kohonen) e U05 (MLP) corretti su Heavy e Medium.

## 2026-10-29 — M1.29 motore integrato llama.cpp (Claude, sessione laterale)

- Nuovo crate `earendel-engine`: serve l'API di Ollama su 11434 e sorveglia `llama-server` b11960
  (router: Light, Medium, Heavy e visione a 262144, Heavy con draft-mtp, keep-alive, riavvio, arresto pulito).
- Modelli: i blob di Ollama per digest, in sola lettura; i mancanti dal registro fissato con SHA-256.
- L'app include llama.cpp b11960 (MIT, sha256 verificato, firmato). Scelta in `model-engine.json`;
  Ollama resta il predefinito.
- Misurato: 37 test del motore verdi; il router reale accetta il preset generato (nessun modello caricato).
- Prossimo: turno GPU (carico di ogni ruolo, tool call, thinking, immagine), poi l'app con Ollama chiuso.


## 2026-10-30 — 0.3.1: l'app senza Docker, Ollama né gpg a runtime (Claude, sessione laterale)

- Ramo `ai/031-offline-runtime` da `ai/chat-without-docker` (a16b040e).
- La chat è sempre nativa, senza chiedere a Docker. Il setup non installa più Docker Desktop né Ollama.
- La porta 47322 occupata da un altro programma viene riconosciuta e segnalata, mai usata.
- Il backup dal menu è nativo: snapshot SQLite e Chroma, progetti e impostazioni, AES-256-GCM. Provato con il binario vero e `PATH` vuoto.
- Il pannello Heavy con il motore integrato non contatta il registro di Ollama.
- pin-chat-models in Rust scrive sul SQLite.
- La condivisione community è spenta.
- Whisper: c'è il modello fissato, ma il PyAV 19 del pacchetto rompe faster-whisper. Microfono nascosto finché non si fissa `av==18.1.0`.
- Prossimo: verificare `av==18.1.0` (eseguire la wheel richiede l'ok), poi la prova nell'app costruita.

## 2026-11-01 — 0.3.1: una sola finestra Impostazioni (Claude, sessione laterale)

- Ramo `ai/settings-window` da `ai/031-integration`. ⌘, e «Impostazioni» nella barra laterale aprono una finestra con sette sezioni: Generale, Modelli, Progetti, Connessioni, Memoria e copia, Diagnostica, Avanzate.
- Il menu Earendel tiene le sue voci; ognuna apre la sua sezione (e la scheda giusta). Le finestre separate Modelli cloud e App collegate diventano sezioni.
- «Usa il motore di sviluppo precedente» resta: l'host Rust esegue ancora il motore "plan". Ora è «Sviluppo con un piano per giro» in Avanzate e salva senza perdere le altre chiavi del file.
- Misurato: SettingsCheck verde (ogni voce di menu → sezione, impostazioni salvate, file del motore, pulsanti); 22 test Swift/sorgente mirati verdi. Non provato dal vivo.
- Prossimo: aprire la finestra nell'app costruita e provare ogni sezione con la chat pronta.

## 2026-11-01 — Il lavoro si vede in chat: piano, diff, durate, file cambiati (Claude, sessione laterale)

- Ramo `ai/visible-work`, punti 1-3 dello studio di Hermes. Il piano ha tre stati e una sola voce in corso; resta nel contesto anche quando gli scambi vecchi vengono tolti (nella nota di accorciamento).
- In chat: il piano in testa al messaggio, il diff di ogni modifica nel suo passaggio con +/−, inizio e fine di ogni riga, una frase per categoria («Legge 3 file, esegue 5 comandi (1 fallito)», al passato con la durata alla fine).
- Sotto la risposta una card «N file cambiati · +X −Y · Rivedi o annulla» apre il flusso esistente di Annulla questo lavoro.
- Il journal ora salva anche la versione «dopo» di ogni file cambiato (blob), senza cambiare i record.
- Misurato: test Rust nuovi e del crate verdi, ChatPolicyCheck verde, typecheck Swift dell'app verde. Non provato dal vivo (niente inferenza).
- Prossimo: nella grande prova, controllare che Open WebUI mostri la checklist, il `<details>` del piano e il diff nel risultato del passaggio, e che il clic sulla card apra Annulla.

## 2026-11-01 — Strumenti dei connettori dietro una ricerca (Claude, sessione laterale)

- Ramo `ai/deferred-tools`. La chat riceve solo i nomi dei servizi collegati, più due strumenti: `cerca_strumenti` (restituisce gli schemi adatti, al massimo 5) e `usa_strumento`. Carte di conferma e sandbox sono invariate.
- Pagina Connettori: una spunta per ogni strumento, lettura accesa e scrittura spenta di default. Uno strumento spento non si cerca e non si esegue, né in chat né nei lavori.
- Misurato senza inferenza, con il tokenizer e il template di Qwen3.8-27B e il server GitHub 2.0.3 (46 strumenti): +14.727 token per turno prima, +447 dopo (−97%). Una ricerca costa 180–1.730 token, solo nel turno in cui serve.
- Test: 36 test Rust dei connettori verdi; ConnectorsCheck Swift verde.
- Prossimo: nella prova dal vivo, contare le chiamate corrette passando da `cerca_strumenti` a `usa_strumento`.

## 2026-11-01 — Ricerca nelle sessioni passate, senza modello (Claude, sessione laterale)

- Ramo `ai/session-search`, punto 5 dello studio su Hermes. Indice FTS5 (BM25) delle chat e dei journal dei lavori in `session-index.sqlite3`, aggiornato in modo incrementale; `webui.db` aperto in sola lettura.
- Arc ha lo strumento `cerca_sessioni` (server MCP dell'host): al massimo tre sessioni con brevi estratti, routine in fondo, una sessione intera solo se chiesta per id.
- La ricerca della barra laterale trova anche il contenuto delle chat, non solo i titoli.
- Misurato in release su 3001 chat (60 000 messaggi) e 300 lavori: ricerca 38 ms di mediana, 68 ms la più lenta; aggiornamento senza novità 6 ms; prima costruzione 2,6 s.
- Su un database di Open WebUI esistente `tool_server.connections` salvato vinceva sull'ambiente: né lo strumento né i connettori arrivavano alla chat. Ora l'host unisce le voci di Earendel a quelle salvate a ogni avvio (via libera della coordinatrice). Non provato dal vivo.

## 2026-11-01 — Voce: dettatura e conversazione (Claude, sessione laterale)

- Rami `ai/voice` e `ai/voice-quick-entry` (da `ai/quick-entry`). Decisione di Giuseppe: whisper.cpp per trascrivere, Kokoro per parlare, su Mac e poi Windows.
- Il motore serve `/v1/audio/transcriptions` e `/v1/audio/speech`: avvia i server vocali alla prima richiesta, li spegne dopo 5 minuti, non li avvia senza memoria. Open WebUI li usa; l'interruzione parlando è accesa di default.
- L'app concede il microfono solo alla chat; la Quick Entry ha la dettatura (primo clic registra, secondo trascrive, niente invio).
- Misurato: whisper q5_0 con encoder Core ML 0,62 s a frase, WER italiano 1,9 % (solo CPU: 6,1 s); Kokoro fp32 0,9 s alla prima frase, riletto WER 2,1 %. Cartella vocale firmata 2,1 GB, verificata end-to-end.
- Prossimo: prova dal vivo (dettatura, conversazione con interruzione, permesso microfono, pronuncia di "Arc").


## 2026-11-01 — Impostazioni › Aspetto (Claude, sessione laterale)

- Ramo `ai/appearance` da `ai/031-integration` (021953a6). Nuova sezione Aspetto con anteprima dal vivo: tema, accento (5, tutti AA in chiaro e scuro), carattere, scala dell'interfaccia 90–175 % (⌘+ ⌘− ⌘0, zoom della pagina) e testo della chat in percentuale, interlinea, carattere e dimensione del codice, densità, larghezza dei messaggi, ragionamento aperto, riduci animazioni.
- Ogni scelta vale subito: app nativa (accento, barra laterale, animazioni) e chat (stile iniettato dall'app, senza ricaricare e senza toccare il bundle di Open WebUI). Esporta/Importa/Ripristina includono le chiavi; tutte le voci sono nella ricerca.
- Verificato da AppearanceCheck in una WKWebView vera con chat.css: dimensioni, caratteri, interlinea, larghezza, accento chiaro/scuro, passaggio a scuro senza ricaricare. Non provato nell'app avviata (il Mac era occupato).
- Prossimo: prova dal vivo nella build di oggi, in particolare il ragionamento aperto (impostazione di Open WebUI, ricarica una volta) e i selettori sul DOM reale.

## 2026-11-01 — Aspetto: strumenti, diff, galleria dei temi (Claude, sessione laterale)

- Ramo `ai/appearance-tools` da `ai/031-integration` (daff7b61, con le schede del diff) più `ai/appearance`.
- Chiamate degli strumenti Prodotto/Tecnica e diff Aperti/Chiusi/Nascosti, letti davvero da loader.js (attributi su `<html>` ed evento `earendel-appearance`); tema come galleria di tre schede con anteprima.
- Verificato in una WKWebView con i template reali di Open WebUI 0.11.4 e loader.js. Non provato nell'app avviata.
- Prossimo: prova dal vivo su una chat con strumenti e file cambiati.

## 2026-11-01 — Impostazioni complete (Claude, sessione laterale)

- Ramo `ai/settings-complete` da `ai/031-integration`, con l'ultimo `ai/031-integration` (Aspetto) già dentro. Sezioni nuove: Notifiche, Scorciatoie, Chat, Sessioni, Spazio di lavoro, Sicurezza, Voce; Modelli › Riserva e aiutanti; Avanzate › Limiti di Arc.
- L'host legge `arc-settings.json` (nuovo `arc_settings.rs`): personalità e fuso in chat e nei lavori, passi, tentativi, letture, uscita dei comandi, aiutanti; attesa delle approvazioni dei connettori (mai oltre 30 min); il motore oscura i segreti prima del cloud. Senza file, tutto come prima.
- L'app: notifiche per tipo con «Prova notifica», scorciatoie dei menu rimappabili con conflitti, archiviazione automatica, variabili del terminale (mai da Importa, mai quelle che eseguono codice), repository git da importare, lingua e durata della dettatura, voce di Kokoro.
- Verificato: test Rust (job 223, host 449, motore), ArcSettingsCheck e SettingsCheck (effetto di ogni impostazione), test Python della chat. Non provato nell'app avviata (il Mac era occupato).
- Resta: approvazione dei comandi di Arc (Sempre/Solo rischiosi/Mai) e allowlist: oggi non esistono carte di conferma per i comandi, solo la sandbox; modello di riserva quando un modello locale non risponde.

## 2026-11-01 — Approvazione dei comandi di Arc (Claude, sessione laterale)

- Ramo `ai/command-approval` da `ai/settings-complete` (b5424b2b), su richiesta della coordinatrice.
- Classificatore deterministico in `earendel-sandbox` (`command_risk.rs`): sicuro, rischioso (rm, mv, find -delete, xargs rm, sed -i, chmod, ln -f, tar x, unzip, gzip, patch, tee, `>` su file, codice python/node che cancella), bloccato (programmi che la sandbox non ha: sudo, curl, git…).
- L'host tiene le richieste (`command_approval.rs`, `/earendel/commands`); il job e la chat si fermano finché la persona risponde; Nega, scaduto o lavoro annullato = non eseguito, e il modello legge il motivo. «Consenti sempre» salva il comando esatto (mai con redirezioni) in `arc-settings.json`, mai esportato né importato.
- Impostazioni › Sicurezza: Mai (come oggi), Solo rischiosi (consigliato), Sempre; elenco dei comandi permessi con Togli. Carta nativa sulla finestra di lavoro (Nega con Invio) più notifica.
- Verificato: test Rust per classificatore, pausa, Nega, scaduto, Consenti sempre; ArcSettingsCheck e SettingsCheck. Non provato dal vivo. Dopo: la carta dentro Open WebUI.


## 2026-11-01 — Connettori per le app sul Mac: Blender (Claude, sessione laterale)

- Ramo `ai/desktop-connectors` da `ai/031-integration`. Ricerca in docs/research/desktop-connectors.md: per Blender il server MCP ufficiale di Blender Lab v1.0.3 (GPL-3.0-or-later, add-on + server, strumenti con annotazioni di lettura/scrittura).
- Rilevamento di Blender, Unity e Unreal da Info.plist; `GET /earendel/connectors/apps` per la presentazione; sezione «App sul Mac» nella pagina Connettori.
- Installazione solo dopo il piano confermato (token), tre download con SHA-256 fissato, add-on installato da Blender stesso (`extension install-file`); disinstallazione reversibile.
- Server in sandbox: Python di Earendel, scrittura solo nella sua cartella, rete solo verso 127.0.0.1:9876. Ogni modifica e ogni codice passa dalla carta di conferma.
- Test: 457 test Rust dell'host verdi (nuovi: rilevamento su cartella finta, checksum, piano, sandbox vera con server finto, conferme), ConnectorsCheck verde. Il server vero non è stato eseguito in questa sessione.
- Unity (CoplayDev, MIT) e Unreal (nessun plugin accettabile; serve un client Rust per Python Remote Execution) rimandati con motivo.
- Prossimo: prova dal vivo con Blender 5.2.1.


## 2026-11-01 — Connettore Unity, piano Unreal (Claude, sessione laterale)

- Ramo `ai/desktop-unity` da `ai/031-integration` cb5d3a60, con dentro `ai/desktop-connectors` (Blender). MCP for Unity 10.3.0 (CoplayDev, MIT): pacchetto Unity dall'archivio del tag, server da PyPI, 71 pacchetti Python fissati con hash dal suo uv.lock (script `scripts/pin_unity_mcp_server.py`).
- Scelta del progetto (progetti di Unity Hub o cartella), piano per progetto con token, una riga in Packages/manifest.json con copia di sicurezza; disinstallazione che la toglie.
- Server in sandbox: HOME nella sua cartella, rete solo verso 127.0.0.1:6400–6499, telemetria spenta (variabili) e comunque senza uscita. Strumenti cloud nascosti; ogni modifica e ogni codice C# passa dalla carta.
- Test: 61 test Rust dei connettori verdi (nuovi: progetti, manifest, piano per progetto, download verificato, sandbox vera con server finto), ConnectorsCheck verde. Il server vero non è stato eseguito.
- Unreal: piano scritto in docs/design/unreal-remote-execution.md (client Rust per Python Remote Execution, nessun codice di terzi).
- Prossimo: prova dal vivo con un progetto Unity 6.


## 2026-11-01 — final26: Impostazioni e carta di conferma (Claude, sessione laterale)

- Ramo `ai/final26-settings` da `ai/031-integration` (51d9b41a). Punti 10, 11, 12, 25, 26 e la parte app di 33 e 40.
- Modelli di Arc con i dati veri del motore; tolta la finestra «Arc Heavy…». Pagina Aiutanti (paralleli, passi, minuti, ragionamento) letta dal job.
- Cloud: «Collega» chiede al fornitore l'elenco dei modelli; prezzi da una tabella verificata oggi sulle pagine ufficiali, mai scritti a mano. Selettore della chat con i gruppi «Sul Mac» e «Nel cloud».
- Carta unica per comandi e connettori nella chat che chiede, letta a ogni controllo; testo dell'host filtrato. «Prova notifica» legge il permesso vero di macOS.
- Verificato con test Rust (motore, host, job, setup) e Swift. Non provato dal vivo. Restano: «Usa questo modello» (serve il motore), il nuovo fissaggio dei modelli dopo «Collega», chat_id dall'host.



## 2026-11-01 — Impostazioni versione 2 e temi (Claude, sessione laterale)

- Ramo `ai/settings-v2` da `ai/031-integration` (51d9b41a): punti 5, 6, 7, 8, 9, 13, 37, 38, 39 di final26.
- Finestra fissa 920×640, una pagina per sottosezione, controlli propri (interruttore, pillole, menu, campo, campo numerico, pulsanti) e colonna fissa per i controlli; Quick Entry in due righe.
- Galleria di 11 temi (4 di Earendel, 7 palette libere con licenza nel repository; Gruvbox escluso), chiaro e scuro, tutti AA; la chat e le pagine native seguono il tema.
- Un solo «Ingrandisci», ⌘W chiude la finestra davanti, fuoco sulla ricerca, Esporta e Importa separati. Non provato nell'app avviata.

## 2026-11-01 — final26: Fornitori e modelli locali come Hermes (Claude, sessione laterale)

- Su `ai/final26-settings`: sezione Fornitori (Account con ProviderAccountsView di ai/chatgpt-signin, Chiavi API, Endpoint personalizzati, Arc).
- Fornitori › Arc: «Questo Mac» (GET /earendel/machine), catalogo di 10 equivalenti verificati sull'API di Hugging Face (offers.rs), badge dal budget di memoria, Scarica con ripresa e SHA-256 (offer_downloads.rs), «Usa per» nel motore (role_files.rs: GGUF letto, memoria e contesto dal file, applicato al prossimo avvio), Trova altri modelli e file GGUF propri (model_search.rs, ModelSearch.swift).
- Classificatore dei comandi fail-closed (sicuro solo per elenco). Test Rust e Swift verdi; runaway.rs fallisce per un difetto di ai/chatgpt-signin. Non provato dal vivo.

## 2026-11-01 — final26: «Usa per» vale subito (Claude, sessione laterale)

- Fuso ai/chatgpt-signin c10b7925 (con ai/031-integration abf30856) al posto di 6435e0ab: runaway.rs verde.
- Il motore tiene un catalogo vivo: «Usa per» e «Torna al modello di Arc» cambiano il livello subito se nessun lavoro o turno è in corso su di esso (modello scaricato, slot salvati di quel modello cancellati, preset riscritto, ricarica con lo stesso controllo di memoria); altrimenti «si applica appena finisce il lavoro in corso» e il reaper lo applica alla fine. La scelta resta salvata per il prossimo avvio.
- Test: motore (facade.rs, lavoro aperto → cambio in attesa → applicato alla chiusura), Swift (testi). Non provato dal vivo.

## 2026-11-02 — final26 correttiva: Impostazioni più grande, Fornitori come un catalogo (Claude, sessione laterale)

- Ramo `ai/final26-settings-hermes` da `ai/031-integration` 78a4c109.
- Finestra grande quanto la finestra principale meno 50 pt per lato (minimo 1100×760, mai oltre lo schermo), ✕ in alto a destra, colonna centrata fino a 860 pt; non ridimensionabile a mano.
- Fornitori › Arc: Motore locale (llama.cpp incluso, versione dal motore), Questo Mac su una riga, Arc Light/Medium/Heavy con «Torna al modello di Arc», Modelli con badge colorati e un solo pulsante (Scarica · GB, Annulla · %, Usa per… con il livello), Trova altri modelli con Aggiungi file modello.
- Account: Esegui i modelli in locale, Collegati, «Collega un altro fornitore», «Hai una chiave API?». Chiavi API ora usa il campo sicuro dell'app (il controllo esteso a tutte le pagine l'ha trovato).
- Rimuovi: cestino accanto ai modelli scaricati (mai sui modelli di Arc), conferma con nome e GB; un livello che lo usa torna prima al modello di Arc (dopo il lavoro in corso); il motore cancella solo ciò che ha scaricato; un file aggiunto dal Mac esce solo dall'elenco. Questo Mac mostra il disco libero.
- Prova: viste disegnate in SettingsCheck con dati finti (EARENDEL_SETTINGS_HERMES), chiaro e scuro, accanto a quelle di riferimento. Una prima prova con una finestra vera sullo schermo è stata chiusa: copriva la prova dal vivo di owui-native.

## 2026-11-02/03 — final27: prova dal vivo dalla A alla Z, notte di correzioni (Claude, coordinatore)

- Build da final27d a final28a su `ai/final27`, ognuna provata dal vivo; esiti, tempi e prove in `output/final27-esiti.md` (oltre 240 righe).
- Corretti dal vivo: totali dei CSV giusti (prima numeri sbagliati «verificati»), documenti lunghi interi, memoria senza swap con Heavy prioritario, Medium su richiesta, «Riavvia ora», modelli cloud con strumenti (Haiku, Grok, ChatGPT), consenso cloud per progetto, sola lettura nei progetti, Quick Entry, inglese di app e host.
- Nuovi: strumenti alla pari con Claude Code e Codex (cerca nei file, lettura per righe, immagini, comandi in background, domande, notebook, connettori), suite dal vivo `tests/live/`, simulatore della memoria, revisione di sicurezza, guida e note di rilascio.
- Misure: chat 1–8 s al primo testo; CSV 1–3 s; lavoro CSV→JSON da 47 min a 7 min 39 s; speculazione MTP senza differenza misurabile (riscaldamento).
- Aperto: lettura anticipata dei documenti (oggi peggiora: da correggere o spegnere), test instabili sotto carico, voce, Blender/Unity e chiavi con Giuseppe.
- Prossimo: un solo `check.sh` sull'albero finale, notarizzazione, Gatekeeper, consegna a Giuseppe.

## 2026-11-03/05 — final28: inventario dal vivo di 817 controlli (Claude, coordinatore)

- `tests/live/inventory.py` prova dal vivo ogni riga dell'inventario (A–G di final26 più H, gli strumenti nuovi); sessioni per parte, correzioni dell'app tra un giro e l'altro (final28m → final28r).
- Cinque giri: PASS dal 36,6 % al 63,8 % (521/817). 22 difetti veri corretti, tra cui comandi «/» come primo messaggio, personalità che conta, menu Finestra, ⇧⌘/ su tastiera italiana, scorciatoia globale durante la registrazione, microfono che resta aperto, xlsx rotto, video non letto.
- 81 righe «cambiate» (l'app è cambiata apposta) riscritte il 5/11 per controllare il comportamento di oggi; nessun difetto nascosto. Rigiro su final28r: **PASS 595/817 (72,8 %)**, FAIL 33, BLOCKED 20.
- Il pulsante rosso sospeso «Arresta il lavoro di Arc» è sostituito dallo Stop del composer (richiesta di Giuseppe).
- Massimo raggiungibile senza Giuseppe ≈ 80 %: 165 righe hanno bisogno di lui, di account, chiavi o download.
- Prossimo: percentuale vera dopo il rigiro, triage dei 31 FAIL e 19 BLOCKED, poi `check.sh`, notarizzazione, consegna.

## 2026-11-25 mattina — build unica f72833bb (Claude, coordinatore)

- In main: modelli predefiniti Qwen3.5 4B / Gemma 4 26B / Qwen3.6 35B (Q8+MTP); loghi ufficiali centrati; pulsanti dei pannelli come t3code; Stop della chat e «■ Stop» del pannello che fermano Arc; librerie Python e Node offline con npm nel sandbox; lavori shell; comando di consegna che funziona fuori dal venv; chat mentre gira un lavoro; correzioni dentro il lavoro in corso; guardia contro i cicli; rewrite solo su richiesta.
- Collaudo dal vivo di d3769b0d (`output/collaudo-unica/NOTE-lavoro.md`): bash no (diventato Python), pandas e Express in parte, progetto Python sì ma 36 min, Rust in parte, calcio no (un quarto di campo, possesso bloccato, gol contati a ogni fotogramma); correzione nel lavoro in corso sì in 0,25 s; chat in un'altra chat 83 s.
- Build `dist-unica-f72833bb` pronta, non provata dal vivo. Test Rust verdi tranne l'OCR sotto carico.
- Prossimo: collaudo in inglese su f72833bb, poi i punti aperti in `docs/prompts/next-session-2026-11-25.md` (fine pagina).

## 2026-11-26 — Collaudo dal vivo, 30 correzioni, installazione da zero (Claude, coordinatore con sessioni Opus)

- Collaudo in inglese di f72833bb (app vera, richieste nuove): 1 consegna giusta su 6; ogni fallimento con la causa nell'host (`output/collaudo-f72833bb/RISULTATI.md`).
- Correzioni con test sul ramo `ai/fix-collaudo-f728`: 2a (check_web dice cosa disegna il canvas), 2b (la domanda aspetta in coda nel motore, il lavoro non rilegge), 2c (aiutanti solo se conviene), 2d (esempio della consegna ripetibile), 2e (OCR a freddo), più: strumenti di shell, rifiuti con un limite, test shell e pytest contati, jest/vitest, porte, «solo esegui», pagina HTML, testi inglesi, primo avvio col livello che entra, consegna al limite di turni.
- Seconda serie sulla build corretta (Qwen3.6 35B Q8): 3 giuste, 1 in parte, 1 non consegnata (causa corretta). Test completi verdi: 1.909 Rust, 1.956 + 33 Python, 21 serie Node.
- Primo avvio: librerie offline e aiutante delle pagine ora dentro l'app (prima un Mac nuovo non aveva pandas, Express né il controllo delle pagine); Node e Rust mancanti vengono detti con il modo di installarli.
- Reset completo e installazione da zero della build finale a04c2a1c: chat utilizzabile su Light in 2 min 32 s, download degli altri livelli in sottofondo; Stop, domanda da un'altra chat (17 s, era 83) e correzione in corsa provati (`output/collaudo-finale/RISULTATI.md`).
- Aperto: Heavy (42 GB) non si carica con il Mac occupato; nessuno Stop nella chat; un gioco senza la parola «game» va a Python; snellimento (app 6 GB scompattata) e refactoring (R0: −9.441 righe) su rami separati.
- Prossimo: serie su Heavy e in italiano sull'installazione pulita, notarizzazione, unione in main.

## 2026-11-26 sera — Installazione da zero della build finale, inglese poi italiano su Medium (Claude)

- Tre reset completi e tre primi avvii (ce4ad10e, 89a50780, 363f683f): chat su Light in 3 min, librerie Python, Node e Rust in 5 min, Medium (Gemma 4 26B-A4B Q8) in 16-17 min; benvenuto, pannelli, fornitori, Stop della chat e del pannello provati.
- Richieste nuove nell'app vera, giudicate usandole (`output/collaudo-finale/RISULTATI.md`): 17 correzioni con test, tutte cause dell'host (instradamento a parole, contratto «pagina» o «file JSON» sbagliato, guardia delle ripetizioni, modifiche mancate, pip, porta della chat, strumenti del sandbox).
- Richieste nuove su Medium: su f4be57f1 tre riuscite su quattro (pandas 131 s, timer in una pagina 247 s, Rust con clap 103 s) e una fallita in 9,7 s per l'instradamento; su 6ff8eb92, cambiata la regola, quella è riuscita (Express + jest 108 s, riprova) e quattro messaggi mai usati sono stati instradati bene. In italiano (riprove): gioco con correzione 219 s (era 654), progetto Python 258 s (era 769); domanda da un'altra chat durante un lavoro 17-28 s.
- Build finale 363f683f (in più: un messaggio arrivato mentre il lavoro chiude viene applicato prima della consegna): primo avvio da zero a Mac libero, chat pronta in 2 min 13 s.
- Heavy (Qwen3.6 35B-A3B Q8) si carica sul Mac da 64 GB dopo un riavvio: programma Rust giusto ma in 17 minuti.
- Aperto: il motore resta vivo alla chiusura dell'app; la chat nuova propone «Arc Heavy» anche dove il livello di lavoro è Medium; rumore nel testo della consegna; cambio lingua dal menu non cliccato; snellimento della chat e refactoring R0 fermi sui loro rami; strumenti di sviluppo (Node, Rust, Apple CLT) su un Mac che non li ha.
- Non provati: voce, menu della lingua nelle Impostazioni, gran parte delle pagine delle Impostazioni. Prossimo: strumenti di sviluppo scaricati su richiesta e prova su un utente macOS pulito.



## 2026-11-27 notte — Livelli del terminale di Arc: Protetto, Chiedi, Aperto (Claude)

- Decisione del 26/11 (ROADMAP Now 9) costruita sul ramo `claude/livelli-terminale-6290db`, non unito: in Impostazioni › Sicurezza › «Terminale di Arc» la persona sceglie Protetto (default), Chiedi o Aperto (con un avviso), in italiano e in inglese.
- Protetto: terminale normale nella cartella del progetto (scrive ovunque nel progetto, `cargo`, `pip`, `pytest`, `npm`, `git`, un solo Python in `build/venv`), chiuso fuori dallo stesso sandbox di prima: dodici modi di uscire provati per davvero falliscono.
- «Rivedi o annulla» segue anche i file scritti dai comandi (immagini comprese); gli elenchi dei file non falliscono più su `node_modules`, `target`, file non di testo.
- Dal vivo su Medium (Gemma 4 26B-A4B Q8), sette richieste nuove in Protetto: 55 comandi, 22 falliti, zero per programma non trovato, scrittura rifiutata o Python sbagliato (il 26/11, contati allo stesso modo: 239, 85, 54 nostri). Due in Aperto (122 s e 96 s) e una in Chiedi (carta in chat, «Allow once», comando ripartito aperto).
- Risultati sbagliati: l3 consegnata vuota (contratto «sola esecuzione»), l2 con le frazioni sbagliate (codice del modello), l4 senza supertest (non è tra le librerie offline); righe in `output/collaudo-livelli/RISULTATI.md`.
- Corretti strada facendo: diagnosi con il solo rustc su un pacchetto con crate (5 minuti persi), nomi di strumenti scritti come comandi, jest non trovato dal controllo, Homebrew sul PATH protetto (watchman copriva l'uscita di jest).
- Non provati dal vivo: il selettore in italiano, «Deny» e «Always allow» della carta, l'annullamento di file scritti da un comando, la bench. Prossimo: revisione e unione del ramo; poi l3 e il campo della chat che cambia `--` in `—`.

## 2026-11-27 — Difetti della prova guidata dell'alpha (Claude, ai/fix-prova-guidata-2026-11-27)

- Dettatura: il 415 veniva dal motore, che non riconosceva il WebM/Opus registrato da WebKit su macOS 27. Ora i pacchetti Opus passano in un CAF che macOS decodifica; la registrazione vera di Giuseppe diventa 8,6 s di WAV 16 kHz mono.
- Voce: la predefinita segue la lingua dell'app (Heart in inglese, Sara in italiano); la voce scelta in Impostazioni ora vale davvero (mancava `defaultVoice`) e resta col cambio di lingua.
- Chat nuova: propone il livello di lavoro del motore (Medium su 64 GB), non più Arc Heavy.
- «Read aloud» muto: causa non provata. Replica in WKWebView: la coda di Open WebUI suona ogni frase, l'etichetta mp3 non c'entra. Ipotesi: dopo l'uso del microfono l'elaborazione voce di macOS abbassa l'audio. Aggiunte righe `out` in `voice.log` per la prossima prova.
- Poi, chiesti durante la prova: consegna persa dopo una correzione (scritture dell'intera chat senza lock: corretto), ✕ delle Impostazioni (la striscia di trascinamento prendeva il clic), browser nella chat che apre e fa girare la pagina consegnata, messaggio del lavoro in ordine cronologico, piano ricordato al modello, righe in inglese, lavoro fermato elencato come fermato.
- Prossimo: prova sulla build `dist-fix-prova-*` sul SSD; il «Read aloud» muto resta da provare a orecchio.

## 2026-11-28 — Dopo la prova guidata: modelli, consegna, animazioni (Claude, ai/fix-prova-guidata-2026-11-27)

- Browser della chat diventato un browser vero (indirizzo, ←→↻, cookie da Chrome/Brave) con un globo nella barra; provato dal vivo su `dist-fix-prova-4a13adee`.
- Difetto 9, Impostazioni › Modelli: tre blocchi separati, ogni modello sotto il livello del catalogo (la pagina lo indovinava da dimensione ed «esperti misti»: Gemma finiva sotto Heavy), tutto in inglese; provato in inglese e in italiano su `dist-fix-prova-09b73d75`/`cb6b2612`.
- Consegna: una pagina web è detta pagina web (non «programma da riga di comando» con il Terminale), il resoconto di Arc tiene titoli ed elenchi, un comando fallito dice il suo errore una volta, «What I planned» in inglese; comparsa animata dei passi. Solo test, nessuna build: il Mac è in uso per la seconda prova guidata.


## 2026-11-28 (sera) — Difetti 10-13 della seconda prova guidata (Claude, ai/fix-prova-guidata-2026-11-27)
- 12 a la chat segue il lavoro in fondo finché la persona non sale; d intestazione col titolo; b, c, e; 13 il microfono della conversazione a voce restava chiuso dopo la prima risposta in una chat nuova (causa: il passaggio «/» → «/c/<id>» preso per un cambio di chat).
- Test mirati verdi; build `dist-fix-prova-29d2acfc` fatta (firmata, non notarizzata), mai avviata. check.sh verde su 29d2acfc (Python 1969, Rust 1987).
- Non provati dal vivo: 8 (testo di consegna, animazioni), 10, 11, 12, 13. Non fatto: 14 (vista della conversazione).
- Prossimo: avviare la build 29d2acfc, provare 10-13 in inglese e italiano, poi il 14.
