# Fattibilità Tinker per Earendel

Studio EAR-121-A, 11 ottobre 2026. Autore: chat `01a1280b-cc68-7ce1-bcb4-00788d42a57b`. Fonti e identità raccolte in [sources.md](sources.md); proposta per il proprietario della roadmap in [roadmap-proposal.md](roadmap-proposal.md).

## Decisione

**Fattibile con condizioni per Light; training da rinviare finché il percorso EAR-102 scelto non è stabile e misurato.** Tinker documenta SFT con LoRA sui due modelli proposti ed esportazione/fusione; llama.cpp riconosce la loro famiglia architetturale. Questo rende plausibile un candidato locale, ma non dimostra la catena completa né un beneficio per Earendel. Mancano identità della base remota, prova reale di export/conversione/import e valutazione sul Mac. Nessun training, export, download di modelli o inferenza è stato eseguito in questo studio.

La scelta minima consigliata è: completare il gate del percorso EAR-102, classificare i fallimenti del modello originale, poi autorizzare separatamente una prova di portabilità Light con 16 traiettorie sintetiche. Solo se questa passa, valutare un pilota da 256 esempi. Le stime sotto danno **circa 13 USD** per quel pilota ridotto, **51,41 USD** per il piano Light 1.000/200/500 con extra e riserva, **128,70 USD** per Medium. Sono ipotesi ricalcolabili, prima di imposte e lavoro umano; non sono spese autorizzate o consumi.

Medium non è escluso dalla ricerca: il modello quantizzato è già presente sul Mac. Tuttavia preparare il nuovo modello a piena precisione e quantizzarlo è un carico diverso dall'eseguire quello quantizzato. Con 64 GiB RAM e circa 169 GiB liberi, il percorso conservativo Medium richiede spazio aggiuntivo e una prova di picco memoria; non lo consigliamo come primo esperimento. EAR-121 e le opzioni LoRA/QLoRA restano conservati; EAR-122 resta distinto, senza migrazione del runtime.

## Matrice dei requisiti

Legenda: D = documentato da fonte ufficiale; V = osservato in questa sessione in sola lettura; P = proposta; G = futura prova, non eseguita.

| Requisito | Evidenza | Rischio o limite | Gate prima di proseguire |
|---|---|---|---|
| Modello Light | D: Tinker ID `Qwen/Qwen3.5-9B`, 64K; V: Ollama `qwen3.5:9b`, Q4_K_M, famiglia qwen35 | Nome, base instruction e base pretrained sono distinti; digest locale non prova pesi remoti | Identificare base remota e snapshot HF corrispondente; mai sostituire con `Qwen3.5-9B-Base` |
| Modello Medium | D: `Qwen/Qwen3.8-27B`, 64K e variante 256K; V: tag locale e qwen35 | Supporto famiglia non identifica revisioni né costo 256K | Stesso gate identità; usare prezzi del contesto realmente selezionato |
| Tokenizer e template | D: tokenizer/renderers Tinker e file HF; V: SHA dei piccoli file e template Ollama `{{ .Prompt }}` | Il template breve non rappresenta necessariamente il formato chat effettivo gestito dal backend | Confronto token per token su messaggi sintetici, tool/results, thinking e stop; nessuna equiparazione tramite stringa del template |
| SFT/LoRA | D: `forward_backward`, `optim_step`, rank e maschere di loss | Scelta rank e learning rate non validata per Earendel; QLoRA non è promessa dal servizio | Piccolo SFT con un rank ammesso, seed e flag registrati; loss sugli output corretti dell'assistente |
| Checkpoint | D: training state e sampler weights distinti, download adapter | Solo checkpoint sampler è il punto di partenza documentato per export; un riferimento remoto non è backup locale | Salvare entrambi, scaricare sampler, verificare checksum e ripresa; fissare retention |
| Fusione HF | D: matrice cookbook include Qwen3.5 e Qwen3.8 dense | La base locale fissata deve essere quella usata da Tinker | Merge su snapshot locale identificato; controllo tensori/rank/config e prova caricamento |
| GGUF e quantizzazione | D: converter QWEN35, quantizer llama.cpp; V: modelli locali GGUF | Mai applicare delta su un GGUF con base ignota; qualità può degradare | HF fuso → GGUF F16/BF16 supportato → Q4_K_M e confronto col controllo di pari quantizzazione |
| Import Ollama | D: import intero modello Safetensors/GGUF con `FROM` | La pagina corrente non certifica direttamente l'adapter Qwen3.5/3.8 | Preferire modello fuso GGUF; alias separato, template/stop corretti, avvio e output strutturati reali |
| Hardware | V: M2 Max, 64 GiB, 169,46 GiB liberi circa, Ollama 0.40.2 | Picchi merge/quantizzazione, cache e stack condiviso; nessun tempo misurato | Riserva disco e memory pressure controllati in finestra dedicata; arresto prima di esaurire risorse |
| Strumenti Earendel | V: stabile `write_file`; candidato EAR-102 piani JSON, checks, review, copie SQLite | Dataset genericamente basato su function calling non riproduce il planner EAR-102 | Congelare un solo protocollo e snapshot degli strumenti; non unire implicitamente stabile e candidato |
| Miglioramento | G: nessuna misura nuova dell'originale o candidato | Loss inferiore o review del modello non provano artefatti utilizzabili | Oracle esterno, test tenuti da parte e confronto appaiato; distinguere errore infrastruttura da modello |
| Offline e rollback | D/V: policy e precedente evidenza EAR-101; G: candidato non provato | Inferenza locale non prova workflow completo offline | Rete esterna indisponibile in fixture autorizzata, strumenti locali operativi; Stop/primo recupero e rollback osservati |
| Licenze e dati | D: Qwen Apache-2.0; SDK/cookbook Apache-2.0, llama.cpp/Ollama MIT; termini TML distinti | Licenza toolchain non sostituisce licenza pesi/dati; token non anonimizzano | Dataset sintetico con provenienza, licenze/notice conservate; autorizzazione separata per account/upload/spesa |
| Budget | D: tariffe e billing ritardato; P: formule sotto | 50 USD non sono un blocco di fatturazione; retry possono duplicare lavoro | Ledger preventivo, output massimo e lavoro in volo limitati; nessun retry cieco |

Le fonti puntuali di ogni riga sono in [sources.md](sources.md). La documentazione prova disponibilità pubblicizzata, non l'accesso effettivo di un account futuro né l'esecuzione della catena.

## Stato Earendel e problema apprendibile

La roadmap primaria letta indica baseline distribuita **0.1.21**, unico task di implementazione e prossimo task **EAR-102-D03**, owner `01a120b7-a9d4-7cf2-8abc-335cdfee6e4e`. Il repository primario è a HEAD `d9a92db`, branch `codex/ear-101-document-scope`, con modifiche preesistenti. Il worktree EAR-102 letto è a HEAD `0623968`, branch `codex/ear-102-developer-roles`: sono identità del momento, non un congelamento dell'intero contenuto dirty. Nessun file di implementazione/runtime è stato modificato; le sole scritture sono i tre documenti di studio.

L'app in `/Applications/Earendel.app` dichiara 0.1.21 e contiene `task_loop.py` e `pin-chat-models.py`, senza `developer_jobs.py` trovato nella ricerca per quel nome. Non è stata avviata o qualificata qui. La presenza dei file e della versione non certifica che la configurazione effettiva di Open WebUI sia identica al sorgente; nessun database/chat personale è stato interrogato.

Nel codice primario `pin-chat-models.py` associa Light/Medium ai nomi proposti, richiede `write_file` per gli allegati e passa 32.768 di contesto tramite `chat_context.py`. `file_contract.py` lega le ricevute alla chiamata reale; `write_file_tool.py` controlla identità, contenuto, storage, hash e replay. L'esportazione TXT letterale EAR-101 è deliberatamente vincolata dall'host. I limiti temporali in `reasoning.py` dipendono dal tipo di richiesta, non da una conoscenza acquisita con training.

Nel worktree nuovo `developer_jobs.py` invia all'Ollama locale `format` con schema JSON, `temperature: 0`, `num_ctx: 32768`, thinking disabilitato salvo il profilo esplicito previsto. **Rifiuta una risposta contenente `tool_calls`**: il modello deve produrre piani con `files`, `checks`, `finish`, `summary`. L'host esegue i profili consentiti e restituisce feedback. Sono presenti 12 round massimi, 420 secondi per generazione e limite totale fino a 900 secondi; il contesto operativo viene ammesso entro 27.648 byte, una stima conservativa distinta dai token del tokenizer. Non bisogna addestrare a superare questi limiti o a saltare review/promotion.

`developer_workspace.py` controlla percorsi, file, programmi e sandbox; `developer_data.py` mantiene copie SQLite, fingerprint e promozione/rollback; `developer_review.py` separa review statica dal comportamento reale. La fixture sintetica `backend-project-v1` mantiene un difetto noto (normalizzazione email senza lowercase), un endpoint inizialmente 501 e oracle esterni esclusi dall'import del modello. Il manifest è stato letto, senza eseguire né riqualificare i suoi test. La roadmap riporta inoltre fallimenti di contesto e review, successivi incrementi e acceptance native ancora aperte: non li trasformiamo in un tasso corrente del modello.

| Potenzialmente apprendibile | Deve restare controllato dall'orchestrazione |
|---|---|
| Produrre un piano JSON valido, una patch utile, test significativi e una correzione dal feedback | Parser/schema, permessi, selezione progetto, sandbox e profili eseguibili |
| Interpretare compiler/test errors, preservare requisiti e distinguere sorgenti da eseguibile verificato | Compilatore disponibile, timeout/contesto, output completo e processi realmente terminati |
| Evitare promesse premature e leggere correttamente una ricevuta | Hash, download nativo, idempotenza, identità richiesta/artefatto e salvataggio |
| Ridurre falsi allarmi della review o risolvere un difetto concreto | Review non equivalente a oracle; controlli immutabili, stage/promotion/rollback |
| Continuare da un errore o da un nuovo stato osservabile dopo interruzione | Stop, revoca/cleanup, preservazione dati e prima richiesta successiva |

Nessun modello può apprendere un compilatore assente, autorizzare percorsi negati, aumentare la memoria o garantire il click Salva. La tassonomia di baseline deve riportare separatamente: infrastruttura, protocollo/parsing, generazione/repair, review, verifica esterna, consegna nativa. Il pilota si giustifica soltanto se rimane un gruppo ripetuto di errori apprendibili dopo le correzioni agli strumenti.

## Architettura proposta

Flusso proposto, fuori dall'app stabile: traiettorie sintetiche eseguite localmente → controllo indipendente e split → tokenizer/renderer della base esatta → SFT remoto Tinker → checkpoint sampler → adapter locale verificato → fusione su snapshot HF identico → conversione GGUF → quantizzazione → import con alias candidato → confronto locale → eventuale integrazione di sviluppo. Tinker è necessario nella preparazione, non nel workflow finale offline.

Preferire il **modello instruction `Qwen/Qwen3.5-9B`**, SFT LoRA ordinario, un rank iniziale piccolo ammesso dal servizio, una sola configurazione e loss sui turni dell'assistente. Non assumere che mask zero su prompt/tool result renda gratuiti quei token. Non aggiungere RL, QLoRA locale o distillazione per poter completare questa prova. Il supporto documentato di LoRA non prova che Tinker esegua QLoRA; questa opzione rimane conservata in EAR-121 per un futuro studio.

La firma ufficiale usa rank32 come default ed espone `train_mlp`, `train_attn`, `train_unembed`; i limiti minimi/massimi per modello non sono pubblicati nella firma. Rank16 è presente negli esempi, quindi è una **proposta iniziale da verificare**, non un limite garantito. Registrare tutti i flag senza modificarli automaticamente; fissare il learning rate solo dalla ricetta pertinente e dal dev. Le matrici LoRA riguardano i target effettivamente selezionati, non automaticamente encoder vision o ogni componente del modello.

Tinker distingue stato del trainer (ripresa con optimizer) e pesi sampler (export/inferenza). Il cookbook può generare un modello HF fuso oppure un adapter PEFT. Per questa catena preferiamo il modello fuso: la pagina Ollama corrente documenta import dell'intero modello Safetensors/GGUF, senza certificare direttamente l'adapter Qwen3.5/3.8. Il supporto di conversione dell'intero modello e quello di adapter non sono intercambiabili. Quantizzare dopo la fusione, mantenendo la base e il suo GGUF di controllo; non fondere sul modello già Q4 locale con provenienza incompleta.

Controllare inoltre renderer/parser del nuovo import. Nel codice Ollama0.40.2 il renderer gestisce la variante Qwen3.8 e il parser Qwen3.5 interpreta il protocollo XML. Una lettura finale del Modelfile locale ha confermato Light `RENDERER qwen3.5`/`PARSER qwen3.5` e Medium `RENDERER qwen3.8`/`PARSER qwen3.5`, coerenti con il riferimento del collaboratore Ollama. Il candidato importato richiede comunque una verifica propria. L'issue citata è chiusa, quindi non è prova di un bug corrente. Thinking/effort, system vuoto, cronologia e stop vanno confrontati, senza cambiare i parametri della sessione. Il pilota è testuale: conservare encoder/projector e risorse vision necessarie, verificando la relativa regressione se si propone la sostituzione del modello generale. Un GGUF solo testo non è automaticamente equivalente al Light originale con vision; eventuale `mmproj` va esportato/importato e conteggiato separatamente.

La firma pubblica di Tinker identifica `base_model`, non una revisione immutabile. Gli snapshot HF raccolti e i digest Ollama sono utili per ripetibilità, ma **non dimostrano corrispondenza con il checkpoint Tinker**. Prima di addestrare serve una conferma della base effettiva attraverso metadati del servizio/checkpoint o una fonte del fornitore. Se indisponibile, fermarsi: comportamento simile o logprob simili non sono una prova di identità. Conservare un eventuale risultato come esplorativo, senza chiamarlo adattamento degli stessi pesi Earendel.

Per distinguere training da effetti di portabilità confrontare almeno: A) modello locale attuale; B) base HF esatta convertita con la stessa toolchain/quantizzazione del candidato; C) base/candidato remoti sulla stessa base; D) candidato locale Q4_K_M contro B e contro A. Se B cambia rispetto ad A, dichiarare quel delta separatamente. Se il beneficio appare solo remoto e scompare in D, l'esperimento non soddisfa l'obiettivo dell'app.

## Risorse locali e tempi

Osservazione del 11 ottobre 2026, circa 01:02 CEST: MacBook Pro Mac14,6, Apple M2 Max, 12 core CPU, **68.719.476.736 byte = 64 GiB** RAM. `df` ha riportato 177.690.172 KiB disponibili = **169,46 GiB / 181,95 GB decimali**; è un campione transitorio. Ollama client/server 0.40.2. Listener osservati: Ollama 11434, Open WebUI 47322, fixture 47522 e modulo Python 47521; 47321 assente nel campione. `/api/ps` era vuoto. Questa osservazione non garantisce una futura finestra libera: nessun processo è stato fermato o modello caricato.

Le schede HF pubbliche riportano circa 9,653 miliardi di parametri totali per Light e 27,781 per Medium, includendo componenti oltre al solo text model. I metadati Ollama `general.parameter_count` riportano rispettivamente 9.197.093.888 e 27.320.697.856: non dedurre da questa differenza una causa o identità. Light locale occupa 6.603.314.868 byte complessivi, Medium 17.741.872.154 byte.

Stima, con P = parametri totali, S16 ≈ 2P byte, Q = file quantizzato e T = temporanei/adapter:

| Voce | Light | Medium |
|---|---:|---:|
| Pesi BF16 nominali S16 | 19,31 GB / 17,98 GiB | 55,56 GB / 51,75 GiB |
| Disco conservativo `3×S16 + 2×Q + T` (base, HF fuso, GGUF pieno, Q candidato e copia import) | circa 71 GB + T | circa 202 GB + T |
| Riserva di lavoro proposta | 80–100 GB aggiuntivi | 220–250 GB aggiuntivi |
| Valutazione memoria | Plausibile in finestra dedicata; non provata | Quantizzazione piena molto vicina alla RAM totale; non garantita con OS/stack/buffer |

Il merge a shard riduce il picco rispetto al caricamento di due modelli interi. Non dimostra che la fase successiva di quantizzazione sia altrettanto parsimoniosa: il README del quantizer dice che carica il modello intero. Un merge eager con base e copia piena richiederebbe circa `2×S16 + buffer`, già oltre 64 GiB per Medium. Per Light riservare almeno 24–32 GiB disponibili durante il percorso a shard, come soglia prudenziale da misurare; il merge eager può superarla. Per Medium servono percorso a shard, misura del picco e verosimilmente conversione su macchina più capiente/disco esterno. Non approvare cloud di conversione senza tariffa separata.

RAM di inferenza = pesi residenti + cache/stato ricorrente + buffer/vision + OS/stack. Le architetture Qwen3.5/3.8 sono ibride: una formula KV da Transformer denso non è una previsione affidabile dell'intero modello. Il limite nominale 256K non autorizza cambiarlo: le prove Earendel partono da 32K, un solo modello residente, stessa concorrenza. Misurare RSS, memoria Metal/processo, pressure, swap e `/api/ps`, non soltanto dimensione file.

Non abbiamo misurato throughput remoto o locale. Formule per pianificare: download `byte/R_rete`; conversione `byte_letti_scritti/R_effettivo + CPU`; generazione locale `token_output/v_token + prefill + avvio + checks`. A titolo di sensibilità, scaricare 19,31/55,56 GB a 100 Mbit/s richiede almeno 26/74 minuti, a 1 Gbit/s almeno 3/8 minuti, senza overhead. Un confronto locale 500×2×2.000 token produce 2 milioni di token: a 10/30/60 token/s sono **55,6/18,5/9,3 ore** di sola generazione; round e review aggiungono lavoro. Il campione pilota 100×2 riduce a 400.000 token: 11,1/3,7/1,9 ore. Sono scenari, non prestazioni del M2 Max. Non promettere pochi minuti per i 500 test.

## Costi ricalcolabili

Prezzi ufficiali consultati l'11 ottobre 2026, USD per milione di token, senza sconti cache. Tariffe dei modelli nel contesto standard 64K: [Tinker Models & Pricing](https://tinker-docs.thinkingmachines.ai/tinker/models/models_and_pricing/).

| Modello Tinker | Input | Output | Training |
|---|---:|---:|---:|
| Qwen/Qwen3.5-9B | 0,3000 | 0,8070 | 1,4630 |
| Qwen/Qwen3.8-27B | 0,6975 | 5,5950 | 4,1030 |

Medium 256K usa training 7,46 USD/M, non 4,103. Storage checkpoint 0,10 USD/GB-mese. Questi prezzi 64K coincidono con il Word; il totale cambia aggiungendo le voci escluse. I forward-only del training client sono fatturati alla tariffa training, quindi non usarli come valutazione gratuita. La tabella qui prevede valutazione tramite sampling, senza forward extra.

Formule:

```text
C_training = somma(token sequenze elaborate in tutti i passaggi) / 1e6 × p_train
C_sampling = (somma input effettivi × p_input + somma output effettivi × p_output) / 1e6
C_storage  = somma(GB checkpoint × mesi conservati) × 0,10
C_locale   = ore × kW_medi × prezzo_kWh + storage aggiuntivo + ore_persona × tariffa
C_totale   = training + sampling + storage + conversione esterna eventuale + riserva
```

Per riconciliare lo storage usare la formula ufficiale più precisa `0,10 × GB-hours / 720`; il mese illustrativo della tabella vale 720 ore. Impostare TTL per checkpoint temporanei e registrare quelli da conservare: senza scadenza/cancellazione il costo non termina con il run. Il conteggio training proposto è prudenziale `epoche × Σ len(Datum.model_input)` effettivamente renderizzate; riconciliarlo nel micro-smoke con gli eventi di billing, distinti dai soli token con loss positiva.

I 4.000 token di training includono istruzioni, formato chat, sorgenti e risultati degli strumenti. Nei turni di inferenza **input/output sono somme su tutte le chiamate della traiettoria**, compresi prefissi ripetuti, critic, thinking e retry, non dimensione della sola richiesta iniziale. Il tokenizer esatto deve misurarle prima della spesa; se una traiettoria viene espansa in più esempi di training, contare anche le ripetizioni del prefisso. La maschera loss protegge l'obiettivo didattico, non giustifica sconti non verificati.

Scenario esteso: 1.000 esempi × 4.000 token × 3 epoche = 12M token training; teacher Medium 2M input + 2M output; confronto test 500 richieste × 2 modelli = 1.000 traiettorie con 4.000 input + 2.000 output ciascuna. Dev: 200 casi × (base + 2 checkpoint) = 600 traiettorie. Smoke: 16×4.000 token, 1 epoca, più 32 campioni con lo stesso budget input/output. Extra: generazioni scartate pari al 25% del teacher, training scartato/extra pari al 10%, una ripetizione dell'intero test appaiato. Tre GB di checkpoint per un mese sono una **ipotesi**, non una misura del rank o della fattura.

| Voce USD | Formula in milioni di token | Light esteso | Medium esteso |
|---|---|---:|---:|
| Generazione con Medium | `2×0,6975 + 2×5,595` | 12,5850 | 12,5850 |
| Training | `12×p_train` | 17,5560 | 49,2360 |
| Test base/candidato | `4×p_input + 2×p_output` | 2,8140 | 13,9800 |
| Smoke ed export | `0,064×p_train + 0,128×p_input + 0,064×p_output` | 0,1837 | 0,7100 |
| Sviluppo | `2,4×p_input + 1,2×p_output` | 1,6884 | 8,3880 |
| Generazioni scartate | `25%×12,585` | 3,1463 | 3,1463 |
| Training extra/scartato | `1,2×p_train` | 1,7556 | 4,9236 |
| Una ripetizione test | come test appaiato | 2,8140 | 13,9800 |
| Storage | `3×1×0,10` | 0,3000 | 0,3000 |
| Subtotale | somma senza arrotondamenti intermedi | **42,8429** | **107,2488** |
| Riserva 20% | `0,20×subtotale` | 8,5686 | 21,4498 |
| Totale pianificato | `1,20×subtotale` | **51,4115** | **128,6986** |

I totali iniziali del Word erano 32,955 USD Light e 75,801 USD Medium: tornano aritmeticamente per le tre voci originarie. Con gli extra proposti, 50 USD non coprono interamente Light; 100–150 USD sono plausibili per Medium **soltanto con queste lunghezze e senza macchina cloud di conversione**. Un ulteriore run completo aggiunge almeno 17,556/49,236 USD di training, oltre alle valutazioni. Raddoppiare le lunghezze di tutte le sequenze e generazioni porta gli scenari estesi a circa 102,46/257,04 USD con la stessa riserva e storage invariato. Non trasformare margini percentuali in garanzia di costo massimo.

Pilota Light ridotto: 256 esempi da 4.000 token × 3 epoche; teacher 0,512M input + 0,512M output; sviluppo 40×3 (base e due checkpoint), test tenuto da parte 100×2 e una ripetizione. Stesso smoke, scarti 25%, extra training 10%, storage 3GB-mese e riserva 20%:

```text
3,221760 teacher + 4,494336 training + 0,562800 test
+ 0,183680 smoke + 0,337680 dev + 0,805440 scarti
+ 0,449434 training extra + 0,562800 ripetizione + 0,300000 storage
= 10,917930; con riserva20% = 13,101516 USD.
```

Nessun costo aggiuntivo cloud è attribuito al merge/conversione previsto sul Mac esistente, ma energia, tempo e spazio hanno costo. Esempio energetico puramente ipotetico: 24 ore × 0,06 kW × 0,30 EUR/kWh = 0,432 EUR; lavoro `H×tariffa` rimane da quotare. Un disco da acquistare o una GPU cloud devono essere preventivati a parte. Dopo la preparazione le inferenze locali non pagano token Tinker; checkpoint remoti conservati possono continuare a pagare storage.

### Controllo di 50 USD

Non è stato consultato alcun account/fattura, né sostenuto consumo Tinker. Il billing ufficiale può aggiornarsi con ore di ritardo. Per un eventuale limite operativo B, il programma deve autorizzare ogni dispatch soltanto se:

```text
ledger_conservativo_consumato + massimo_lavoro_in_volo
+ massimo_nuova_richiesta + storage_reservato + margine <= B
```

Una sola richiesta in volo nel primo smoke, batch con lunghezze note, `max_tokens` esplicito e registrazione del costo massimo **prima** dell'invio. In caso di timeout dall'esito remoto ignoto, mantenere la prenotazione di costo e riconciliare job/consumo; non ritentare automaticamente. Il margine del 20% è capacità riservata per errore di previsione/lavoro già inviato, non una voce necessariamente fatturata. Fermare nuove richieste non annulla automaticamente quelle avviate né lo storage. Con limite50, un esempio di separazione è ≤40 per dispatch complessivi e ≥10 riservati; l'intero piano Light va ridotto prima dell'avvio. Non promettere una soglia bancaria automatica o assumere che crediti prepagati equivalgano al cap.

## Esperimento minimo proposto e condizioni di arresto

È una procedura per una **futura sessione autorizzata**, non istruzioni già eseguite. Account/chiave/spesa/upload, installazione dipendenze, download dei pesi, conversione, inferenze e import richiedono quel nuovo perimetro. La stabile e le risorse EAR-102 restano preservate. Usare ambienti dedicati e i percorsi fixture/test già presenti, estendendoli solo quando necessario.

1. **Congelare il problema.** Il proprietario conclude il gate EAR-102 del protocollo scelto o identifica un snapshot isolato stabile. Su 30–50 casi sintetici di sviluppo misura fallimenti dell'originale, categoria e riproducibilità. Non toccare i 100/500 test finali. Se i fallimenti sono principalmente strumenti/contesto/dipendenze, interrompere la proposta training e correggere nel task proprietario; EAR-121 resta differito.
2. **Identità e base locale prima del training.** Fissare HF revision, hash pesi/config/tokenizer/template, Tinker model ID e corrispondenza upstream, commit SDK/cookbook/converter, Ollama e parametri. Preparare la base senza adapter, convertirla e importarla con alias separato. Registrare download/config/notice. Eseguire 8 casi brevissimi con testo, piano JSON, un errore recuperabile e una vera ricevuta file; controllare serializer/tools/thinking/stop. Se la base non parte o il protocollo diverge, fermarsi prima del SFT.
3. **Smoke adapter minimo.** Raccogliere **16 traiettorie realmente eseguite e verificate** di un solo percorso, per esempio repair Node del difetto sintetico con successivo artifact ZIP. Usare 1 epoca, un rank piccolo supportato, token contati e microbudget complessivo proposto ≤5 USD. Salvare training state e sampler weights; scaricare, fondere su base identica e convertire/quantizzare. Il costo illustrativo dello smoke Light è 0,18368 USD di token, cui si aggiungono teacher/storage se usati: il cap5 dà spazio alla diagnosi, non autorizza retry illimitati. Fermarsi se impossibile confermare l'identità, un tensor mapping fallisce, l'export è incompleto, il merge richiede fallback non previsto o memoria/disco eccedono riserva.
4. **Avvio locale dopo export.** Ripetere almeno 16 scenari sintetici non tenuti come test finale: chiamata/piano valido, schema invalido e recupero, tool error e repair, prerequisito assente, errore storage controllato, successo con hash/byte verificati, replay, Stop durante generazione e durante check, **prima richiesta successiva** senza restart/manual workaround, migrazione solo se nel percorso scelto con rollback su copia. Per protocolli non inclusi nel training usare regressioni separate. Nessuna prova nativa sostituita da HTTP. Bloccare il passaggio al dataset ampio se conversione, chiamate o lifecycle falliscono; non promuovere per un testo convincente.
5. **Pilota ridotto dopo portabilità.** Solo con nuova decisione e budget, 256 training/40 dev/100 test tenuti da parte. Un solo rank, learning rate scelto da cookbook e registrato, al massimo due checkpoint valutati sul dev; passaggi ulteriori si budgettano prima. Il test100 è filtro di fattibilità e analisi qualitativa, non autorizza dichiarare robusto il +10 punti generale. Conservare run rifiutati.
6. **Conferma quantitativa se il pilota giustifica il costo.** Il piano 1.000/200/500 rimane una possibile fase successiva. Congelare prima soglia, famiglie e limiti di regressione; usare 500 richieste appaiate, stessa toolchain/schema/context/temperature/seed/limiti. Riportare differenza in punti percentuali, successi/fallimenti discordanti e intervallo di confidenza appaiato; per dipendenze tra casi usare anche aggregazione/bootstrap per progetto. Una differenza osservata +10 è una proposta di prodotto, non garanzia statistica: richiedere limite inferiore del CI95% >0 e assenza di regressioni critiche, salvo diversa scelta esplicita. Se i test guidano una correzione, ritirarli come test finale e prepararne un nuovo insieme indipendente.
7. **App, offline e rollback.** In copia di sviluppo, stessa identità richiesta/artefatto, veri Save/Cancel/reopen/viewer e funzionalità richiesta, Stop e prima richiesta dopo Stop. In fixture di rete autorizzata verificare workflow completo offline dopo preparazione, senza Tinker/fallback cloud; fresh install offline rimane gate distinto EAR-140. Ripristinare alias/base originale e ripetere una richiesta riuscita, verificando anche integrità dati. Integrare solo dopo queste prove e autorizzazione distinta; eventuale release richiede tutti i final-ZIP gate della roadmap.

### Traccia ripetibile per il gate di export

I comandi seguenti **non sono stati eseguiti**. Sono una traccia per l'ambiente isolato futuro, dopo autorizzazione, installazioni separate e gate identità chiuso. Sostituire i percorsi di esempio e il sampler path con quelli del manifest di prova; gli output devono essere nuovi. La chiave viene configurata fuori dai documenti e non viene stampata. Usare il cookbook e llama.cpp alle revisioni riportate in sources.md, verificando la loro interfaccia prima della prova.

```python
from tinker_cookbook import weights

adapter = weights.download(
    tinker_path="tinker://RUN_ID/sampler_weights/SMOKE_NAME",
    output_dir="/ISOLATED_EXPERIMENT/adapter",
)
weights.build_hf_model(
    base_model="/ISOLATED_EXPERIMENT/base-hf-pinned",
    adapter_path=adapter,
    output_path="/ISOLATED_EXPERIMENT/merged-hf",
    merge_strategy="shard",
    trust_remote_code=False,
)
```

Se la versione delle dipendenze richiede remote code, fermarsi e revisionare/fissare quel codice nel futuro perimetro; non abilitarlo implicitamente. La strategia shard conserva il dtype originale. Verificare manifest e mapping adapter/tensori prima della conversione.

```sh
python /PINNED_LLAMA_CPP/convert_hf_to_gguf.py /ISOLATED_EXPERIMENT/merged-hf --outfile /ISOLATED_EXPERIMENT/merged-f16.gguf --outtype f16
/PINNED_LLAMA_CPP/build/bin/llama-quantize /ISOLATED_EXPERIMENT/merged-f16.gguf /ISOLATED_EXPERIMENT/candidate-q4km.gguf Q4_K_M
```

Questa traccia copre il componente testuale: se converter/architettura richiedono un projector separato, produrlo secondo il percorso multimodale ufficiale e registrare hash/risorse; arrestarsi se l'output incompleto viene presentato come sostituto della capacità vision. Nel Modelfile candidato Light usare `FROM /ISOLATED_EXPERIMENT/candidate-q4km.gguf`, `RENDERER qwen3.5`, `PARSER qwen3.5`, conservando i parametri e lo schema del controllo. Eseguire `ollama create earendel-ear121-light-smoke -f /ISOLATED_EXPERIMENT/Modelfile` solo sulla istanza/sede concordata, senza sostituire il tag originale; poi `/api/show` e avvio locale con gli otto casi fissati. Ripetere la stessa conversione della base senza adapter per il controllo B. Non aggiungere un comando `ollama run` generico al posto del percorso strumenti Earendel; usare le fixture autorizzate per protocollo, hash, errori e Stop. Gli esiti attesi sono output presenti, loader riuscito e traiettorie verificate, non il solo exit0 del converter.

### Traiettorie e valutazione indipendente

Ogni record conserva: scenario/progetto/famiglia/split, stato iniziale sintetico con hash, richiesta, schema/istruzioni effettive, sequenza assistant-output/host-check/tool-result, tempi e token, source diff, stato finale, artefatto/hash/byte, exit code, risultati dell'oracle e classe di errore. Nel percorso EAR-102 i turni assistant sono **piani JSON e review**, i risultati sono feedback host; nel percorso stabile sono vere chiamate `write_file` e ricevute. Non convertire un piano in una finta function call per uniformare il dataset.

Gli esempi teacher vengono eseguiti in workspace confinati e verificati da controlli esterni prima di essere inclusi. Un errore intermedio seguito da repair valido è un buon esempio; una traiettoria fallita conserva `failed`, e può insegnare una risposta finale onesta, senza etichetta di successo. I check generati dal candidato sono utili ma non oracle di promozione. Per una API usare unit test esterni + HTTP/errori; per frontend interazioni/loading/error/accessibilità e osservazione; per Rust avvio e funzione richiesta oltre a build; per file download e contenuto oltre al receipt.

Separare train/dev/test per **progetto e famiglia di difetto**, prima di generare varianti; deduplicare sorgenti, prompt e template quasi identici. Tutte le varianti di uno stesso progetto/seed restano nello stesso split. Conservare famiglie interamente non viste per trasferimento, oltre ai nuovi progetti delle famiglie viste. Il difetto della fixture EAR-102 già studiato appartiene a sviluppo/training, non può essere venduto come test nuovo cambiando nomi. Nessuna chat personale usata. Test/oracle restano fuori dall'input del modello.

Metriche: successo del lavoro richiesto e artefatto reale; schema/call validi; recovery dopo errore; falsi successi; qualità per famiglia; round e tempo end-to-end p50/p95, cold/warm e time-to-first-content; picco RAM/swap; correttezza dopo quantizzazione; Stop/cleanup/primo recupero; offline; rollback. Proposte da concordare prima delle prove: +10 punti sul test500, zero nuovi falsi successi nel set, p95 non oltre +20% rispetto al controllo locale, picco RAM non oltre +10%, nessuna nuova violazione di integrità/lifecycle. Sono soglie proposte: non sono già approvate, né provate raggiungibili. Un set senza incidenti non prova che la probabilità sia zero.

## Confronto delle scelte e decisioni ancora necessarie

| Scelta | Quando ha senso | Esito consigliato oggi |
|---|---|---|
| Rinviare training | Strumenti/schema/contesto ancora in correzione e acceptance native aperte | **Scelta attuale**: finire EAR-102-D03, senza secondo task di implementazione |
| Smoke Light, poi pilota ridotto | Errori apprendibili misurati su un protocollo congelato | **Prima scelta sperimentale futura**, circa13 USD nelle ipotesi; export provato prima del dataset completo |
| Light 1.000/200/500 | Portabilità e segnale pilota positivi, valutazione adeguatamente finanziata | Possibile fase successiva; piano completo circa51,41 USD,50 richiede riduzione |
| Medium | Light portabile ma insufficiente, un bisogno misurato giustifica più costo/risorse | Successivo; circa128,70 USD più eventuale spazio/conversione esterna, nessuna superiorità dimostrata |
| RL o distillazione | SFT utile ma limitato, oracle indipendente affidabile e costo giustificato | Opzioni conservate; nessun requisito automatico per questo studio |

Decisioni da prendere **prima di una futura esecuzione**, senza interrompere la consegna di questo studio: quale solo percorso EAR-102 congelare; come confermare base Tinker esatta; autorizzazione account/upload dei soli dati sintetici e budget per fase; risorse/finestra dedicata; soglie prodotto e trattamento statistico; eventuale macchina/disco per Medium; chi autorizza integrazione e release. Nessuna richiesta di approvazione è necessaria per leggere il rapporto.

Lo studio documentale è consegnato e integrato in ROADMAP.md: EAR-121-A completato l’11 ottobre 2026; il pilota resta differito con le condizioni sopra. La baseline resta 0.1.21 e nessuna nuova versione è stata consegnata. Priorità, proprietà e prossimo task sono definiti esclusivamente in ROADMAP.md.

## Specializzazione e dataset prima dell’esperimento

Decisione dell’utente nella chat dello studio,11 ottobre2026: training in attesa della stabilità EAR-102, poi prova minima Light. La specializzazione va scelta prima del dataset. Proposta iniziale: uso affidabile degli strumenti Earendel, recupero dagli errori e consegna di risultati verificati; una piccola API Node offre un primo caso controllabile, senza dimostrare da sola trasferimento generale. Nessuna professione fissa assegnata a Light o Medium.

Misurare prima gli errori dell’originale; preparare richieste/progetti sintetici con verifiche indipendenti; eseguire realmente ogni soluzione proposta da un autore o teacher; conservare azioni, risultati, errori, riparazioni e artefatti. Scegliere per la loss solo i passaggi corretti da apprendere: azioni fallite possono restare nel contesto del recupero, senza diventare comportamenti desiderati. Separare training/sviluppo/test per progetto e famiglia prima delle varianti. Conservare regressioni di conversazione generale, italiano, documenti e capacità visive; il miglioramento tecnico non garantisce queste capacità. Questo resta un piano: nessun dataset/training avviato. La roadmap conserva priorità e stato correnti.
