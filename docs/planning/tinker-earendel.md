# Tinker per Earendel — ambito dello studio

Fonte ricevuta dall’utente l’11 ottobre 2026: [documento originale conservato](sources/tinker-earendel-2026-10-11.docx), SHA-256 `721c7966f59a4bce576422d13391b424508cdcdaad1edcc7b2b44f4cfb069ec0`. [Estrazione del contenuto](sources/tinker-earendel-2026-10-11.txt). Il documento contiene proposte da verificare, non autorizzazioni a spese o training.

Il riferimento di roadmap è **EAR-121-A**, studio di fattibilità del pilota LoRA/QLoRA EAR-121. Conservare EAR-121, EAR-122 e tutti i requisiti futuri; lo studio non attiva un secondo compito di implementazione. ROADMAP.md mantiene priorità, ownership e stato autorevoli.

Esito richiesto: decidere se un pilota Tinker può migliorare l’uso degli strumenti e il recupero dagli errori, quindi esportare un candidato eseguibile localmente nel runtime di Earendel. Verificare modello/base revision/tokenizer/chat template/licenza, adapter e conversione/quantizzazione, requisiti Mac, qualità e latenza dopo conversione, valutazione indipendente e offline dopo preparazione. Distinguere problemi del modello da problemi degli strumenti.

La proposta Light con tetto50USD, dataset1000/200/500 e soglia+10punti percentuali è materia di analisi: ricalcolare con prezzi correnti, costo delle prove extra e margine per lavoro in volo; non costituisce budget autorizzato né risultato atteso garantito. Individuare prima il collo di bottiglia della portabilità sul Mac.

La sessione separata può leggere codice/documentazione e fonti ufficiali, scrivendo soltanto in `docs/research/ear-121-tinker-2026-10-11/` nel repository primario. Non modifica ROADMAP, runtime, modelli, dataset di utenti, servizi o checkout; consegna una proposta di aggiornamento al proprietario della roadmap. Analisi senza inferenze condivise, installazioni, upload, pagamenti o training. Il proprietario EAR-102 integra lo stato per evitare modifiche concorrenti.

Deliverable: fattibilità con fonti datate, matrice requisito/evidenza/rischio/gate, calcolo costi con formule e ipotesi, percorso minimo di prova/export locale e decisioni ancora necessarie. Una fattibilità documentale non prova training, esportazione o miglioramento sull’app.

Fonti iniziali da aggiornare:
- https://tinker-docs.thinkingmachines.ai/tinker/
- https://tinker-docs.thinkingmachines.ai/tinker/lora-primer/
- https://tinker-docs.thinkingmachines.ai/tinker/quickstart/
- https://tinker-docs.thinkingmachines.ai/cookbook/supervised-learning/
- https://tinker-docs.thinkingmachines.ai/cookbook/recipes/code-rl/
- https://tinker-docs.thinkingmachines.ai/cookbook/deployment/basics/
- https://tinker-docs.thinkingmachines.ai/tinker/models/models_and_pricing/
- https://docs.ollama.com/import
- https://tinker-docs.thinkingmachines.ai/cookbook/recipes/prompt-distillation/
