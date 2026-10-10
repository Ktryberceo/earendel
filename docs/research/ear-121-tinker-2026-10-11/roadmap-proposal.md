# Proposta di integrazione roadmap EAR-121-A

11 ottobre 2026. Destinatario: proprietario della roadmap e della chat EAR-102 `01a120b7-a9d4-7cf2-8abc-335cdfee6e4e`. **Proposta non applicata:** questa sessione scrive soltanto nella cartella di ricerca, come da perimetro assegnato. Nessun messaggio è stato inviato ad altre chat/persone. Il proprietario integra senza sovrascrivere i progressi concorrenti di EAR-102.

## Stato da registrare

EAR-121-A ha consegnato uno studio documentale valutabile: decisione **fattibile con condizioni per Light**, rinvio del training fino a stabilità/misura del percorso EAR-102 selezionato, prova di portabilità prima del dataset completo, costi ricalcolabili e gate espliciti. L'integrazione di questa proposta nella roadmap è il passaggio di chiusura formale; non presentare già EAR-121 o un modello nuovo come implementato/verificato/distribuito.

Testo suggerito per la riga EAR-121, adattando solo i link relativi dalla radice repository:

> EAR-121 — pilot deferred; EAR-121-A document research completed 2026-10-11 after roadmap-owner integration. Study owner chat01a1280b-cc68-7ce1-bcb4-00788d42a57b. Decision: conditionally feasible Light SFT/LoRA; train only after a measured stable EAR-102 tool protocol. Exact Tinker/HF base identity, sampler export→HF merge→GGUF→Ollama renderer/parser, quality after quantization, native/lifecycle/offline/rollback and budget remain experimental gates. Reduced Light256/40/100≈13.10USD; full1000/200/500≈51.41USD Light or128.70USD Medium under explicit token/extra/reserve assumptions; no spending/upload/training authorized. Keep LoRA/QLoRA pilot ID, RL/distillation as subsequent options and EAR-122 separate. Evidence: docs/research/ear-121-tinker-2026-10-11/feasibility.md and sources.md. Main implementation and sole next task remain EAR-102-D03.

Conservare i link esistenti all'ambito e al documento ricevuto. Le quantità e il +10 punti percentuali restano proposte, non nuovo contratto approvato. Nessuna cancellazione di requisiti di EAR-121, EAR-122 o dei ruoli/media futuri.

## Invarianti e handoff

- Baseline distribuita **0.1.21**, hashZIP `0100a96584a63fe39799cafb049b9584d4c8481b4f3fb2208e3fc5b56060ef24`; si conserva il valore di roadmap, senza nuova qualificazione del ZIP da parte dello studio. Receiving-Mac e gate aperti restano separati.
- Unico task di implementazione attivo: **EAR-102-D03**, owner/branch/worktree esistenti. Non liberare l'owner EAR-102 né sostituire il suo handoff con quello dello studio. D02/D01/Rust/Snake, failure e acceptance restano aperti secondo roadmap aggiornata dall'owner.
- **EAR-122 deferred**: confronto Ollama/llmster/MLX conservato, nessuna installazione o migrazione del runtime implicita dal rapporto Tinker.
- Nessun branch/commit/release/app replacement o modifica ai servizi da EAR-121-A. Documentazione disponibile, nessun beneficio del training misurato. L'integrazione in roadmap non attiva un esperimento né autorizza account/upload/spesa.

Handoff compatto proposto per la sola nota di studio:

> Studio EAR-121-A consegnato11ottobre2026: Light plausibile con gate identità/export e verifica indipendente; pilot training ancora differito. Finire il percorso EAR-102 e classificarne i fallimenti prima di decidere una prova separata. Risorse locali64GiB/169GiB liberi osservati, non garanzia futura; Medium conversione richiede spazio/picco memoria aggiuntivi. Nessuna nuova versione, baseline0.1.21 invariata.

**Esattamente un prossimo task: EAR-102-D03**, con la sua prossima azione concreta più recente nella roadmap proprietaria. Non creare EAR-121 come secondo next e non riportare la fotografia iniziale dei listener come stato finale di EAR-102.

## Eventuale attivazione successiva

Quando EAR-102 ha un protocollo congelabile e un problema del modello misurato, una decisione esplicita può attivare un esperimento EAR-121 separato: prima identificazione base e baseGGUF locale, poi micro-SFT/export (proposta cap≤5USD), poi eventuale pilotLight (stima≈13USD inclusa riserva). Autorizzare scope, dati sintetici, costo e risorse per fase. Medium e piano1000/200/500 richiedono decisione successiva; nessuna soglia o spesa nasce automaticamente dalla chiusura dello studio.
