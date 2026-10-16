# Ciclo autonomo Earendel — autorizzazione2026-10-16

Obiettivo: completare il task attivo e fornire una versione stabile aggiornata per
il check dell’utente con Light, Medium e Heavy. Stato, priorità, owner e prossima
azione restano esclusivamente in [ROADMAP.md](../../ROADMAP.md). Questo documento
descrive il metodo operativo, non una seconda coda.

## Autorizzazioni e confini

L’utente chiede esplicitamente indipendenza, loop, documentazione, pulizia,
nuova sessione della roadmap e consegna stabile. Il precedente divieto di nuova
versione è superato per la nuova consegna qualificata. Il candidato0.1.22 resta
immutabile: SHA256 `de25de9ca03fe58cc1de095a96e762641fc84833efd767a79bba92df168c9d83`.
Baseline0.1.21 finché una nuova versione non supera i gate ed è realmente consegnata.

È autorizzato l’override host `presence_penalty:0` nel solo REA già revisionato;
nessun cambio globale, nuovo peso/tag, training o aumento dei limiti. Medium ha
già default0: non si presume che questa scelta risolva il suo errore semantico.
La policy REA corrente e i suoi freeze sono nel contratto tecnico e nel dossier
collegati dalla roadmap: Light usa selezioneFalse e un’unica risposta aggregataFalse
con tutte le otto relazioni; Medium conserva le richieste indipendentiFalse.
Il parsed aggregato completo e i controlli per chiamata sono conservati prima
await; nessun prefisso parziale è accettato né presentato come otto risposte
indipendenti. Gli esperimenti thinking35/36 e i loro timeout restano nel dossier.
Nessuna istruzione specifica sul flag viene attribuita all’utente. Chat ordinaria
e default mantengono i propri byte. Fixture/oracolo, Skill/tool, massimo nove call,
deadline900s, timeout420s e gli altri cap restano quelli del contratto. Heavy viene
verificato nei flussi core pertinenti; REA Heavy resta differita.

## Ciclo eseguibile

1. **Riprendi:** leggi roadmap e handoff, controlla hash/fonti e attività proprie.
   Riusa prove solo per byte e condizioni identici; non duplicare un processo,
   una sessione di inferenza o una build già in corso.
2. **Correggi:** parti dal failure concreto, applica il più piccolo cambiamento
   entro lo scope autorizzato. Conserva il failure originale e una motivazione
   verificabile. Nessuna risposta attesa della fixture o prosa corretta dall’host.
3. **Congela e verifica:** controlli mirati, review indipendente, manifest sorgenti,
   protocollo prospettico e ammissione contesto prima della build/inferenza.
   Solo un proprietario della UI e una inferenza per volta. Le prime riprese dopo
   Stop e dopo input rifiutato devono riuscire al primo tentativo previsto.
4. **Valuta:** separa integrità/operatività da correttezza semantica. Se il gate
   fallisce, torna al punto2 con evidenza nuova; non ripetere la stessa richiesta
   immutata per cercare un PASS. L’orario non consente eccezioni alla qualifica.
5. **Consolida:** aggiorna roadmap, dossier e changelog pertinenti; rigenera e
   verifica lo stesso hub anche nella copia primaria, preservando file estranei.
   Pulisci solo risorse proprie divenute inutili dopo readback/identity/holder
   checks. Una nuova campagna conserva solo i runtime necessari e prove compatte.
6. **Avanza:** I01 è chiusa con riserve per scelta esplicita dell’utente: REA
   sperimentale e difetti ancora aperti in I02. R01 è attiva. Qualifica il ZIP
   effettivo estratto fuori repository senza
   bytecode, flussi nativi dei tre modelli, offline preparato, firma,
   notarizzazione/staple/Gatekeeper dopo uso. Consegna solo il pacchetto verificato;
   nessuna sostituzione automatica di Applications.
7. **Concludi:** dopo consegna/documentazione/pulizia apri una sola nuova chat per
   il prossimo task bounded della roadmap, usando list_projects e il normale
   prompt della fase prevista. Elimina il richiamo automatico quando il suo
   obiettivo è raggiunto.

## Continuità e arresto

Heartbeat `earendel-qualifica-e-consegna-stabile`, ogni30min nella stessa chat,
creato attraverso il tool nativo. I richiami controllano il lavoro esistente e
non avviano campagne parallele. Nessuna sincronizzazione documentale di background
viene presunta: rigenerazione/check sono azioni esplicite di chiusura.

Prosegui senza riconferme per decisioni routine già autorizzate. Fermati alla
consegna verificata e al passaggio di sessione, oppure alla sola dipendenza esterna
essenziale non risolvibile entro i confini autorizzati; registra evidenza e ciò
che manca, senza chiamare il task completato. Stato invariato/non azionabile:
nessuna notifica; notifiche solo per completamento, failure significativo o input
essenziale. Mac acceso, app aperta e workspace disponibile sono prerequisiti
dell’esecuzione locale schedulata.

La scelta di qualifica ha ora risposta esplicita: release core3modelli con REA
sperimentale. Questo non trasforma i FAIL semantici in PASS; I02 li conserva.
Il pilot pulito è richiesto su questo Mac, con rimozione dei soli modelli Earendel
esclusivi e nuovo download. Il candidato ha926testPASS, backup recuperabile con restore reale e reset
sono completati; vedere il dossierR01/ROADMAP. MonitorPID21708 già collegato,
run20261016T085438-2785afa5,4ore bounded: verificare heartbeat/liveness e non
duplicarlo. Attendere la copia manuale umana inApplications senza avvio; root
verifica app installata prima del doppio clic. Seguire il primo avvio
normale con telemetria live e passi utente coordinati; il richiamo automatico
non sostituisce l’utente nei prompt OS né avvia prove concorrenti.

Le risorse Docker r2/DEV29, r3/DEV30, r4/DEV31, r5/DEV32, r6/DEV33, r7/DEV34, r8/DEV35, r9/DEV36, r10/DEV37 e r11/DEV38 sono state rimosse; restano soltanto le foglie private ancora aperte dalla VM e le prove compatte. Durante il pilotR01 non ricostruire DEV concorrenti. Per futuri task usare
capsule/ricetta fresh, senza riavviare bundle residui o riciclare credenziali. Conservare i residui effettivamente aperti dalla VM condivisa;
nessun restart condiviso o prune globale. I soli modelli esclusivi Earendel
sono stati rimossi per il reset umanoR01 autorizzato; nessuna ulteriore
cancellazione/download automatico mentre si attende il primo passo umano.
