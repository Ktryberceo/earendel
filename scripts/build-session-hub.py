#!/usr/bin/env python3
"""Build the offline session/prompt HTML from the authoritative ROADMAP.md."""
import argparse
import hashlib
import html
import re
from pathlib import Path

PRIMARY = Path('/Users/user/Repos/Formray/earendel')
OUTPUT = Path('docs/planning/sessioni-earendel.html')
GUIDE = 'https://help.openai.com/en/articles/6654000-best-practices-for-prompt-engineering-with-the-openai-api'
TITLES = {
    'EAR-102': 'Ruoli UI/UX e media ancora da completare',
    'EAR-102-R02': 'Qualifica del candidato',
    'EAR-104-I01': 'REA statico · implementazione e qualifica',
    'EAR-103': 'Hardware e ingegneria', 'EAR-104': 'REA · skill fondamentale di analisi software', 'EAR-110': 'Progetti e lavori media',
    'EAR-111': 'Montaggio foto e clip in MP4', 'EAR-112': 'Brand kit riutilizzabili',
    'EAR-113': 'Immagini, copertine e caroselli', 'EAR-114': 'Trascrizioni e sottotitoli',
    'EAR-115': 'Editing e mix audio', 'EAR-116': 'Adattamento dei contenuti',
    'EAR-117': 'Voiceover generato', 'EAR-118': 'Scene video generate',
    'EAR-120': 'RAG per raccolte di documenti', 'EAR-121': 'Tinker · pilota Light',
    'EAR-122': 'Esperimenti sui runtime locali', 'EAR-130': 'Aggiornamenti firmati',
    'EAR-140': 'Pacchetti per preparazione offline',
}


def text(value):
    return html.escape(value, quote=True)


def plain(value):
    return re.sub(r'[`*]', '', re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', value)).strip()


def linked(value):
    """Render Markdown links as escaped local links; never render source HTML."""
    out, start = [], 0
    for m in re.finditer(r'\[([^]]+)\]\(([^)]+)\)', value):
        out.append(text(plain(value[start:m.start()])))
        target = m[2]
        if target.startswith('docs/') or target == 'ROADMAP.md':
            url = (PRIMARY / target.split('#')[0]).as_uri()
            if '#' in target:
                url += '#' + target.split('#', 1)[1]
            out.append(f'<a href="{text(url)}">{text(m[1])}</a>')
        elif target.startswith('/'):
            url = Path(target.split('#')[0]).as_uri()
            if '#' in target:
                url += '#' + target.split('#', 1)[1]
            out.append(f'<a href="{text(url)}">{text(m[1])}</a>')
        else:
            out.append(text(m[1]))
        start = m.end()
    out.append(text(plain(value[start:])))
    return ''.join(out)


def table(section):
    result = []
    for line in section.splitlines():
        if line.startswith('|') and 'EAR-' in line:
            cells = [x.strip() for x in line.strip('|').split('|')]
            task = re.search(r'EAR-\d+(?:-[A-Z]\d+)?', cells[0])
            if task:
                result.append((task[0], cells))
    return result


def section(source, heading):
    pattern = r'^' + re.escape(heading) + r'\n(.*?)(?=^## |\Z)'
    match = re.search(pattern, source, re.M | re.S)
    if not match:
        raise ValueError(f'Missing roadmap section: {heading}')
    return match[1]


def card(source, task):
    match = re.search(r'^### [^\n]*\b' + re.escape(task) + r'(?![\w-])[^\n]*\n(.*?)(?=^#{2,3} |\Z)', source, re.M | re.S)
    return match[1].strip() if match else ''


def prompt(task, scope, mode, checkpoint, source_card=''):
    candidate = task == 'EAR-102-R02'
    release = task == 'EAR-104-R01'
    rea_active = task == 'EAR-104-I01' and 'in_progress' in source_card
    state_owner = re.search(r'^- \*\*State/owner:\*\* (.+)$', source_card, re.M)
    rea_reserved = task == 'EAR-104-I01' and bool(state_owner and state_owner[1].startswith('closed_by_user_exception'))
    rea_closed = task == 'EAR-104-I01' and bool(state_owner and state_owner[1].startswith(('verified', 'closed_by_user_exception')))
    planning = not source_card or task == 'EAR-102-R01' or (task == 'EAR-104-I01' and not rea_active) or 'scoping only' in source_card
    opening = (f'Avvia soltanto {task}: consegna il contratto di preparazione del candidato distribuibile.'
               if task == 'EAR-102-R01' else
               f'Prepara lo scoping di {task}; consegna un singolo incremento con esito osservabile prima della sua implementazione.'
               if planning else f'Riprendi soltanto {task}, entro il perimetro e le autorizzazioni della sua scheda corrente. Completa il lavoro autorizzato e le verifiche pertinenti.')
    activity = ('Per questa sessione prepara documentazione e criteri: l’esecuzione di build, inferenze, installazioni o cambi ai servizi richiede un task di esecuzione attivato con il suo perimetro.' if planning else
                'Esegui il lavoro autorizzato nella scheda e dimostrane l’esito con verifiche proporzionate. Se una prova fallisce, conserva l’evidenza e correggi entro il perimetro; se manca un prerequisito essenziale, registra il blocco e lo stesso task come prossimo. Per flussi interattivi usa la verifica nativa pertinente, inclusi Stop e la prima richiesta successiva quando cambia il ciclo della richiesta.')
    if candidate:
        opening = 'Avvia soltanto EAR-102-R02: prepara e qualifica un candidato del workflow esistente secondo il contratto EAR-102-R01, senza consegnare una nuova versione.'
        activity = ('Questa richiesta di avvio autorizza, dopo la verifica della roadmap, la build del candidato, i test, le inferenze di verifica previste e la firma/notarizzazione Apple nel perimetro del contratto docs/planning/ear-102-r01-candidate-contract.md. Prima di build o inferenze verifica un ambiente nativo isolato per il bundle finale intatto senza modificare servizi condivisi; se manca, documenta il blocco e mantieni R02 come prossimo. Usa una versione/directory nuova, preserva sorgenti, oracoli, dati e ZIP precedenti. Installa risorse o amplia correzioni funzionali solo dopo una decisione specifica. Esegui i gate applicabili G01–G16; un FAIL, NOT RUN o BLOCKED obbligatorio impedisce la qualifica. La consegna richiede una decisione distinta dopo il dossier; nessuna sostituzione automatica di Applications.')
    if candidate and 'queued proposal' not in source_card:
        opening = 'Riprendi soltanto EAR-102-R02 dalla fase registrata nella roadmap. Conserva lo ZIP candidato e distingui preparazione P1, verifica nativa P2 e consegna.'
        activity = ('Riusa le autorizzazioni già date e leggi la revisione5 del contratto docs/planning/ear-102-r01-candidate-contract.md e docs/validation/ear-102/r02-vm-2026-10-15/README.md. P1 è completata: conserva lo ZIP/hash e le prove, senza ricostruire o ripetere controlli senza motivo. L’utente usa il secondo Mac già predisposto con Earendel e modelli e ha confermato installazione/avvio del candidato. Il report Rapido è già verificato15/15 in37s, con build/suite corrispondenti allo ZIP finale e cleanup released: leggi docs/validation/ear-102/r02-receiving-2026-10-15/README.md. Anche Esteso è verificato48/48 in441s, stesso build/ambiente, cleanup released e tre Stop/first recovery. Prossima azione: G10/F01 nativo sullo stesso Mac/candidato, nuova chat Light con il comando letterale di nota.txt dal dossier, Scarica/Save e apertura in TextEdit; ispeziona file38B/SHA3b1959e1 e schermata sintetica. Non ripetere le suite già superate senza motivo. Conserva le differenze runtime/digest Light registrate, senza sostituire modelli; poi completa i gate sviluppatore/UI/offline/dopo uso ancora aperti. Distingui conferme dell’utente da osservazioni locali e risultati completi; non trasformare l’avvio in qualifica. Non creare altre VM o reinstallare risorse senza un prerequisito effettivamente mancante. Le VM/provider/copiedi modelli/tool temporanei locali sono già stati rimossi; non riaprire quella preparazione. Nessuna modifica ai servizi condivisi del Mac principale, nuova funzionalità, training, calibrazione del gioco, consegna qualificata o sostituzione automatica di Applications. REA resta dopo R02. A fine sessione pulisci solo risorse temporanee proprie verificate non necessarie, conserva un solo ZIP candidato, sorgenti/provenienza/prove uniche, dati/modelli e versioni stabili/prior. Nessun prune globale; conserva questo task come prossimo se resta incompleto.')
    if task == 'EAR-104-I01' and not rea_active and not rea_closed:
        opening = 'Prepara soltanto l’attivazione di EAR-104-I01, usando il contratto REA già completo. Questa proposta non attiva installazione o implementazione.'
        activity = 'Leggi il contratto docs/planning/ear-104-static-contract.md e svolgi solo preflight in lettura. Verifica se esiste una successiva istruzione esplicita dell’utente che attiva questo incremento; in sua assenza conserva la proposta e indica la sola decisione di attivazione necessaria, senza rifare lo scoping. Nessuna installazione, inferenza, build, modifica runtime o servizio è autorizzata dal solo documento.'
    if rea_active:
        opening = 'Riprendi soltanto EAR-104-I01: completa l’implementazione e la qualifica REA già autorizzate, senza una nuova attivazione.'
        activity = 'Riusa il contratto completato e il worktree codex/ear-104-i01. Conserva ogni prova, compresi i fallimenti, e completa le verifiche ancora aperte. Non modificare il candidato0.1.22 né i servizi condivisi. Non eseguire il target né cambiare i modelli o sostituire Applications. Segui il loop correzione→freeze→verifica→pulizia già autorizzato e la prossima azione corrente della roadmap; conserva ogni FAIL e non ripetere una prova fallita a fonte invariata. Chiudi I01 sui suoi gate prima di attivare EAR-104-R01 per la nuova stabile autorizzata e i controlli core sui tre modelli. Se I01 resta aperto, mantiene la precedenza.'
    if rea_closed:
        opening = ('Consulta EAR-104-I01: chiuso con riserve per decisione esplicita dell’utente; REA resta sperimentale e i difetti semantici aperti in I02. Nessuna qualifica completa dedotta.' if rea_reserved else
                   'Consulta EAR-104-I01: l’incremento statico è qualificato localmente e chiuso; conserva le prove senza ripeterne l’attivazione.')
        activity = 'Leggi il dossier di chiusura e la roadmap corrente. Questo promemoria non autorizza nuove inferenze, installazioni, packaging o distribuzione. Gli incrementi REA successivi restano nel backlog; il candidato0.1.22 e la baseline0.1.21 restano separati dalla qualifica locale.'
    if release:
        opening = 'Riprendi soltanto EAR-104-R01 dalla prossima azione corrente: qualifica core Light/Medium/Heavy e prova guidata già autorizzate, senza una nuova attivazione.'
        activity = 'Lavora nel worktree e branch proprietari indicati nella scheda. Riusa ZIP, freeze, prove e backup già verificati; conserva ogni fallimento e non ripetere input falliti senza una correzione concreta. Non ripetere il reset clean: conserva account, chat, progetti e modelli già scaricati. Prima di attività native controlla richieste e osservatore esistenti, senza duplicare inferenze o monitor. Segui il punto attuale della prova guidata: quando attende un’azione umana, non avviare app, download o inferenze autonomamente; la sostituzione in Applications è manuale. Osserva telemetria live allowlisted prima dell’avvio, distinguendo dati reali, attesa, eventi sintetici, salute dei servizi e risultato visibile. Completa i gate della scheda sullo ZIP finale estratto fuori repo, con bytecode disabilitato/import provenance, core tre modelli, native Save/Cancel/reopen/Stop/prima ripresa, developer, REA sperimentale, offline preparato e firma/notarizzazione/Gatekeeper dopo uso. REA semantica resta aperta in I02; nessuna qualifica REA Heavy inventata. Un candidato per il pilot non è una stabile consegnata. Solo dopo vera consegna, documentazione e pulizia apri la singola chat successiva prevista dalla roadmap e termina l’automazione esistente.'
    extra = ''
    if task == 'EAR-102':
        extra = '\nD01/D02/D03 e la pulizia hanno già una chiusura locale. Riusa quelle prove senza riaprire la calibrazione del gioco. Per i ruoli ancora rinviati seleziona un solo risultato UI/UX o media e conserva gli altri requisiti. Il contratto del candidato EAR-102-R01 è completo; per lo stato e le autorizzazioni della qualifica EAR-102-R02 consulta il checkpoint corrente, separato da questo scoping futuro.'
    elif task == 'EAR-104':
        opening = 'Consulta EAR-104: lo scoping del primo incremento statico è completo; conserva il requisito comune e lo stato corrente di EAR-104-I01 senza riaprire il contratto.'
        extra = '\nLeggi docs/planning/ear-104-static-contract.md, fixture e source audit collegati. Per stato di EAR-104-I01 e prossima azione usa soltanto il checkpoint e la scheda aggiornati della roadmap. Nessuna implementazione, installazione o inferenza è autorizzata da questo promemoria. Heavy, formati nativi, dinamica e ricostruzione restano requisiti successivi. R02 conserva i PASS effettivi e i NOT RUN accettati con riserva; baseline0.1.21, nessuna consegna.'
    elif task == 'EAR-104-I01' and not rea_closed:
        extra = '\nLo scoping EAR-104 è completo: non produrre un secondo contratto. Riusa gli strumenti privati REA6.5.0/Node24.19.0 già preparati con digest e prerequisiti Swift/SDK macOS, workspace/job/Stop/export esistenti e fixture/oracolo congelati. Il worktree codex/ear-102-r02-candidate è riferimento protetto da non modificare; il branch di esecuzione è codex/ear-104-i01 nel worktree isolato, da riusare preservando il riferimento. Light/Medium reali, confinement, Stop/prima ripresa, originali invariati, report salvato/hash e offline preparato richiedono prove reali: leggi il dossier corrente e completa soltanto i gate ancora aperti, senza trasferire PASS fra modelli o artefatti. Mantieni modelli e limiti congelati; riusa soltanto le modifiche ai parametri esplicitamente autorizzate nella roadmap. Il loop autonomo e la successiva consegna stabile sono autorizzati: applica in sequenza i gate I01 e R01, senza dedurre un PASS dalla sola riuscita tecnica.'
    elif task == 'EAR-121':
        extra = '\nPer Tinker usa lo studio EAR-121-A già completato, senza ripeterlo integralmente. Verifica prima che la stabilità EAR-102 richiesta dalla roadmap sia stata raggiunta. Proponi la minima prova Light di identità dei pesi ed export → merge → GGUF → Ollama prima del dataset completo. Verifica fonti ufficiali, costi e licenze correnti. Training a pagamento, upload, account e cambio modello/runtime richiedono un’autorizzazione specifica; fino ad allora consegna il piano ripetibile e le decisioni necessarie.'
    elif task == 'EAR-122':
        extra = '\nDistingui studio comparativo, esperimento isolato e migrazione del runtime. Verifica le fonti ufficiali attuali; conserva il runtime distribuito fino a un’eventuale migrazione autorizzata.'
    elif task == 'EAR-140':
        extra = '\nDistingui utilizzo offline dopo preparazione, trasferimento dei pacchetti e installazione su un Mac nuovo senza rete. Individua dipendenze mancanti e una prova osservabile per ciascun caso.'
    expected_output = ('Consegna il candidato ZIP/hash e il dossier di qualifica con fonte, ambiente, log/provenienza degli import, prove native, offline, firma/notarizzazione e controlli post-use. Usa una tabella criterio / evidenza / stato PASS, FAIL, NOT RUN o BLOCKED. Se un gate obbligatorio manca, conserva il candidato non qualificato e indica il prerequisito esatto; se il blocco precede la build, consegna solo il preflight senza inventare un ZIP. Nessuna nuova baseline distribuita senza decisione distinta di consegna.' if candidate else
                       'Riporta ZIP/hash, fonte, ambiente, gate effettivi e difetti aperti. Consegna la stabile soltanto dopo tutti i gate richiesti; fino ad allora mantieni R01 in corso e il candidato distinto dalla baseline. Se la prova attende l’utente, indica una sola azione umana concreta e mantieni in attesa le attività dipendenti.' if release else
                       ('Riporta la chiusura con riserve, gli esiti FAIL/NOTRUN e i difetti aperti in I02; per nuove azioni segui il solo task corrente.' if rea_reserved else
                        'Riporta la qualifica locale chiusa, le prove e i limiti di disponibilità/distribuzione; per ogni nuova azione segui soltanto il prossimo task corrente.') if rea_closed else
                       'Consegna l’implementazione e il dossier delle verifiche effettive, con tabella criterio / evidenza / PASS, FAIL, NOT RUN o BLOCKED. Se incompleto mantieni I01 come unico prossimo task. Dopo la sua chiusura segui EAR-104-R01 per la nuova consegna autorizzata; riporta una nuova baseline soltanto dopo verifica e consegna effettive.' if rea_active else
                       'Consegna un preflight conciso del contratto già concluso e dello stato di attivazione. Se manca l’attivazione, mantieni EAR-104-I01 proposta; non installare o implementare. Non duplicare il contratto o inventare PASS runtime.' if task == 'EAR-104-I01' else
                       'Consegna un documento tecnico con risultato atteso, identità del sorgente quando pertinente, prerequisiti, procedura di verifica, prove riutilizzabili, prove da rifare e limiti. Usa una tabella criterio / prova / esito atteso. Evidenzia soltanto le decisioni essenziali ancora mancanti.')
    context_card = ('Scheda del task dalla roadmap:\n' + source_card if source_card else
                    'Leggi soltanto le specifiche e le prove collegate a questo task; i documenti di design sono requisiti, non una seconda coda.')
    priority_instruction = ('Questo è un riferimento di archivio: per nuove attività segui il prossimo task della roadmap, senza riattivare questo incremento chiuso.' if rea_closed else
                            f'Se {task} non è il prossimo task, mantienilo come proposta e non attivarlo senza una nuova decisione esplicita dell’utente.')
    return f'''### Istruzioni e obiettivo
{opening}
Comunica in italiano. Leggi prima ROADMAP.md e AGENTS.md nel repository {PRIMARY}. Verifica lo stato corrente: questo prompt è una fotografia, la roadmap aggiornata determina priorità e autorizzazioni. {priority_instruction}

### Contesto
Perimetro: {scope}
Stato registrato: {mode}
Baseline al momento della preparazione: {plain(checkpoint.get('Distributed baseline', 'vedi roadmap'))}
{context_card}

### Attività e limiti
Ispeziona Git, proprietari e risorse pertinenti in sola lettura prima di intervenire. Preserva modifiche preesistenti, dati, modelli, prove e versioni distribuite. Preferisci strumenti e flussi locali; esplicita le dipendenze di preparazione.
Definisci un esito, perimetro, dipendenze, esclusioni e criteri misurabili. Riduci un’attività troppo ampia a un solo incremento, mantenendo gli altri requisiti in roadmap. Distingui pianificazione, implementazione, verifica locale e rilascio.
{activity} Per un rilascio applica le prove del ZIP finale, codice bundled fuori repository con bytecode disabilitato, flussi nativi interessati e firma/notarizzazione/Gatekeeper dopo uso. Conserva la stabile fino a consegna effettivamente verificata.
Mantieni modello e impostazioni della sessione; usa un normale prompt, senza aggiungere automaticamente loop o graph. A fine sessione pulisci le sole risorse temporanee Earendel proprie e verificate inutili, preservando prove uniche, candidato, dati, modelli e versioni distribuite; nessun prune globale.{extra}

### Output e completamento
{expected_output}
Aggiorna ROADMAP.md: stato e proprietario del solo task selezionato, evidenza, baseline realmente distribuita e una sola prossima azione. Se il task è ancora aperto, mantieni lo stesso ID come prossimo. Rigenera docs/planning/sessioni-earendel.html con python3 scripts/build-session-hub.py e verifica con --check; mantieni aggiornata la copia consultabile nel repository primario preservando il lavoro estraneo.
Concludi con esito, link ai file, verifica svolta, limiti e prossimo task. La pianificazione è completa quando il contratto è concreto e verificabile; implementazione e rilascio sono completi soltanto con le rispettive prove della scheda, mai sulla sola base del piano.'''


PAGE = r'''<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Earendel · Sessioni e prompt</title>
<style>
:root{color-scheme:dark;--bg:#111414;--panel:#181d1c;--ink:#edf1eb;--muted:#a3aea6;--line:#313a34;--accent:#c1f183;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-size:15px;line-height:1.6}a{color:var(--accent);text-underline-offset:4px}button,input{font:inherit}button{cursor:pointer}button:focus-visible,a:focus-visible,summary:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:4px}
header{position:sticky;top:0;z-index:3;display:flex;align-items:center;justify-content:space-between;gap:20px;padding:16px 4vw;background:var(--bg);border-bottom:1px solid var(--line)}.brand{font-size:20px;font-weight:650;letter-spacing:-.5px}.brand small{font-size:12px;font-weight:400;color:var(--muted);margin-left:14px}nav{display:flex;gap:22px}nav a{color:var(--ink);font-size:13px;text-decoration:none}
main{max-width:1200px;margin:auto;padding:50px 4vw 70px}section{scroll-margin-top:90px;margin-bottom:52px}.eyebrow{color:var(--accent);font:12px ui-monospace,monospace;letter-spacing:1.1px;text-transform:uppercase}h1{font-size:clamp(30px,4vw,48px);letter-spacing:-1.7px;line-height:1.12;margin:12px 0 16px}h2{font-size:23px;letter-spacing:-.5px;margin:0 0 15px}p{margin:10px 0}.muted{color:var(--muted)}.intro{max-width:740px}.facts{display:grid;grid-template-columns:repeat(3,1fr);gap:24px;border-block:1px solid var(--line);margin-top:28px;padding:20px 0}.facts small{display:block;color:var(--muted);font-size:12px}.facts strong{font-size:20px;font-weight:550}.next-head{display:flex;justify-content:space-between;gap:25px;align-items:center;margin:10px 0}.button{border:1px solid var(--line);background:var(--panel);border-radius:6px;color:var(--ink);padding:9px 15px;transition:background .15s,border-color .15s}.button:hover{background:#263125;border-color:var(--accent)}.primary{background:var(--accent);border-color:var(--accent);color:#17230f;font-weight:600}.primary:hover{background:#d0faa0}.tag{display:inline-block;color:var(--accent);font:12px ui-monospace,monospace}.prompt{background:var(--panel);border-left:3px solid var(--accent);padding:22px;max-height:450px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.75 ui-monospace,SFMono-Regular,Consolas,monospace}.notice{border-left:2px solid var(--line);padding-left:16px;color:var(--muted);max-width:850px}.tools{display:flex;gap:12px;margin:16px 0;align-items:center;flex-wrap:wrap}input{background:var(--panel);border:1px solid var(--line);color:var(--ink);padding:10px 12px;border-radius:6px;flex:1;min-width:200px}input::placeholder{color:var(--muted)}details{border-top:1px solid var(--line)}details:last-child{border-bottom:1px solid var(--line)}summary{cursor:pointer;padding:18px 4px;display:flex;justify-content:space-between;gap:20px;list-style:none}summary::-webkit-details-marker{display:none}.row-title{font-weight:550}.row-id{font:12px ui-monospace,monospace;color:var(--muted);min-width:110px;display:inline-block}summary::after{content:'+';color:var(--accent);font-size:20px}details[open]>summary::after{content:'−'}details[open] .detail{animation:appear .18s ease-out}.detail{padding:0 4px 24px}.detail>p{max-width:950px}.copyline{display:flex;align-items:center;justify-content:space-between;gap:14px;margin:16px 0 8px}.copyline span{font-size:12px;color:var(--muted)}.table-wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px}th{text-align:left;color:var(--muted);font-weight:450;padding:12px 16px 12px 0;border-bottom:1px solid var(--line)}td{padding:15px 16px 15px 0;vertical-align:top;border-bottom:1px solid var(--line)}td:first-child{white-space:nowrap;font:12px/1.7 ui-monospace,monospace;color:var(--accent)}.compact{max-width:850px}footer{border-top:1px solid var(--line);padding-top:25px;font-size:12px;color:var(--muted)}#message{position:fixed;bottom:22px;left:50%;transform:translateX(-50%);background:var(--accent);color:#17230f;border-radius:6px;padding:11px 18px;z-index:5;max-width:90vw}#message:empty{display:none}[hidden]{display:none!important}.code{font:12px/1.8 ui-monospace,monospace;overflow-wrap:anywhere}@keyframes appear{from{opacity:.3;transform:translateY(-3px)}to{opacity:1;transform:none}}@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}@media(max-width:650px){header{align-items:flex-start;gap:14px}.brand small{display:block;margin:0}nav{gap:12px;flex-wrap:wrap;justify-content:flex-end}.facts{grid-template-columns:1fr;gap:14px}.next-head{align-items:flex-start}.prompt{padding:15px;font-size:12px}.row-id{display:block;margin-bottom:4px}.copyline{align-items:flex-start}main{padding-top:30px}}@media print{header{position:static}body{background:white;color:black}nav,.button,input,#message{display:none}.prompt{max-height:none;overflow:visible;background:#f4f4f4;color:black}.muted,.tag,.eyebrow,td:first-child{color:#333}details{break-inside:avoid}a{color:#222}}
</style></head><body>
<header><div class="brand">earendel <small>Sessioni e prompt</small></div><nav aria-label="Sezioni"><a href="#prossimo">Prossima sessione</a><a href="#catalogo">Tutti i prompt</a><a href="#progressi">Progressi</a></nav></header>
<main><section class="intro"><div class="eyebrow">Aggiornato @@DATE@@ · consultabile offline</div><h1>Da dove ripartiamo.</h1><p class="muted">Un unico file con il prossimo prompt, le attività future e il progresso verificato. Si aggiorna dalla roadmap a ogni chiusura di sessione.</p></section>
<section aria-label="Stato attuale"><div class="facts"><div><small>Versione distribuita</small><strong>@@VERSION@@</strong></div><div><small>Prossimo task</small><strong>@@NEXT@@</strong></div><div><small>Prompt nel catalogo</small><strong>@@COUNT@@</strong></div></div><p class="muted">@@STATE@@</p></section>
<section aria-label="Chiusure e attività corrente"><h2>Cosa è chiuso e cosa viene dopo.</h2><div class="table-wrap"><table><thead><tr><th scope="col">Task</th><th scope="col">Stato</th><th scope="col">Risultato e limiti</th></tr></thead><tbody>@@RECENT@@</tbody></table></div><p class="notice">La prossima azione è soltanto quella indicata sotto. Gli ulteriori task si selezionano alla chiusura, senza avvio automatico.</p></section>
<section id="prossimo"><div class="eyebrow">Pronto da copiare · @@NEXT@@</div><div class="next-head"><h2>@@NEXTTITLE@@</h2><button class="button primary" type="button" data-copy="next-prompt">Copia prompt</button></div><p>@@NEXTSCOPE@@</p><pre class="prompt" id="next-prompt">@@NEXTPROMPT@@</pre><p class="notice">Copialo in una nuova sessione Codex. @@NEXTNOTICE@@ Questo file non avvia task o programmi.</p></section>
<section id="catalogo"><h2>Tutti i prossimi prompt</h2><p class="muted">Le attività rinviate hanno un prompt di scoping: serve a definire il primo incremento quando sarà il loro turno. L’ordine qui segue il registro della roadmap, senza attivare una coda parallela.</p><div class="tools"><label for="search">Cerca</label><input id="search" type="search" placeholder="ID, argomento o parola nel prompt" autocomplete="off"><button class="button" id="expand" type="button">Apri tutti</button><button class="button" id="collapse" type="button">Chiudi tutti</button></div><p class="muted" id="search-count" aria-live="polite"></p><div id="task-list">@@TASKS@@</div><p hidden id="empty">Nessun prompt corrisponde alla ricerca.</p></section>
<section id="progressi"><h2>Progresso e prove</h2><p class="muted">La verifica locale e una versione consegnata sono stati distinti. I difetti dichiarati restano nei documenti di evidenza.</p><div class="table-wrap"><table><thead><tr><th scope="col">Task</th><th scope="col">Stato</th><th scope="col">Esito e prove</th></tr></thead><tbody>@@HISTORY@@</tbody></table></div><p class="notice">@@BASELINE@@</p></section>
<section id="uso" class="compact"><h2>Come resta aggiornato</h2><p>A fine sessione si aggiorna prima <a href="@@ROADMAPURL@@">ROADMAP.md</a>, poi si rigenera questo stesso HTML. Mantieni questo percorso nei preferiti o nei pinned e ricarica il file per leggere l’ultimo aggiornamento.</p><p class="code">@@PATH@@</p><p class="code">python3 scripts/build-session-hub.py<br>python3 scripts/build-session-hub.py --check</p><p class="muted">Il generatore funziona senza rete e senza librerie aggiuntive. Le prove collegate restano file separati; questo HTML contiene tutti i prompt. Durante il lavoro in un worktree, la chiusura aggiorna anche la copia consultabile nel repository primario dopo aver verificato lo stato dei file.</p><p>I prompt hanno istruzioni iniziali, contesto separato, perimetro, output e criteri verificabili, secondo le <a href="@@GUIDE@@">best practice OpenAI</a>. Nessun cambio automatico di modello o modalità.</p></section>
<footer>Fonte: ROADMAP.md · aggiornamento @@DATE@@ · impronta @@HASH@@.<br>Fotografia consultabile: una nuova istruzione dell’utente o una roadmap più recente prevale sul testo qui salvato.</footer></main><div id="message" role="status" aria-live="polite"></div>
<script>
const rows=[...document.querySelectorAll('#task-list details')],search=document.getElementById('search'),count=document.getElementById('search-count');
function filter(){const q=search.value.trim().toLocaleLowerCase('it');let n=0;for(const r of rows){r.hidden=!r.textContent.toLocaleLowerCase('it').includes(q);if(!r.hidden)n++}count.textContent=n+' di '+rows.length+' prompt futuri visibili';document.getElementById('empty').hidden=n!==0}search.addEventListener('input',filter);filter();
document.getElementById('expand').addEventListener('click',()=>rows.filter(r=>!r.hidden).forEach(r=>r.open=true));document.getElementById('collapse').addEventListener('click',()=>rows.forEach(r=>r.open=false));
let timer;function announce(s){const box=document.getElementById('message');box.textContent=s;clearTimeout(timer);timer=setTimeout(()=>box.textContent='',3500)}
document.querySelectorAll('[data-copy]').forEach(b=>b.addEventListener('click',async()=>{const el=document.getElementById(b.dataset.copy),value=el.textContent;try{try{if(!navigator.clipboard)throw new Error('clipboard unavailable');await navigator.clipboard.writeText(value)}catch(e){const t=document.createElement('textarea');t.value=value;t.style.position='fixed';t.style.opacity='0';document.body.append(t);t.focus();t.select();const ok=document.execCommand('copy');t.remove();b.focus();if(!ok)throw new Error('copy unavailable')}announce('Prompt copiato')}catch(e){const range=document.createRange();range.selectNodeContents(el);const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);announce('Testo selezionato: usa ⌘C o Ctrl+C per copiarlo')}}));
</script></body></html>'''


def milestone_rows(source):
    rows = []
    for task in ('EAR-102-R01', 'EAR-102-R02', 'EAR-104', 'EAR-104-I01', 'EAR-104-R01'):
        body = card(source, task)
        fields = dict(re.findall(r'^- \*\*([^*]+):\*\* (.+)$', body, re.M))
        state = fields.get('State/owner', '')
        label = ('Chiuso con riserva · decisione utente' if 'closed_by_user_exception' in state else
                 'In corso · implementazione e qualifica' if 'in_progress' in state else
                 'Chiuso · qualifica locale REA' if task == 'EAR-104-I01' and state.startswith('verified') else
                 'Chiuso · contratto REA' if 'scoping_complete' in state else
                 'Chiuso · contratto candidato' if task == 'EAR-102-R01' and 'verified' in state else plain(state))
        evidence = fields.get('Catalog summary', fields.get('Result/evidence', fields.get('Outcome/scope', fields.get('Outcome', ''))))
        rows.append(f'<tr><td>{text(task)}</td><td>{text(label)}</td><td>{linked(evidence)}</td></tr>')
    return rows


def build(root):
    source = (root / 'ROADMAP.md').read_text()
    checkpoint = {cells[0]: cells[1] for line in section(source, '## Current checkpoint').splitlines()
                  if line.startswith('|') and len(cells := [x.strip() for x in line.strip('|').split('|')]) == 2}
    next_task = re.search(r'EAR-\d+(?:-[A-Z]\d+)?', checkpoint['Next task'])[0]
    future = table(section(source, '## Deferred backlog — not concurrent work'))
    next_card = card(source, next_task)
    if not next_card:
        raise ValueError(f'Next task has no bounded card: {next_task}')
    next_scope = plain(checkpoint['Next task'])
    next_prompt = prompt(next_task, next_scope, 'Prossimo task della roadmap', checkpoint, next_card)
    tasks = []
    for task, cells in future:
        scope = plain(cells[2])
        body = prompt(task, scope, plain(cells[1]), checkpoint)
        task_id = 'prompt-' + task.lower()
        tasks.append(f'<details id="{text(task.lower())}"><summary><span><span class="row-id">{text(task)}</span><span class="row-title">{text(TITLES.get(task, task))}</span></span></summary><div class="detail"><span class="tag">SCOPING · attività futura</span><p>{linked(cells[2])}</p><p class="muted">{text(plain(cells[1]))}</p><div class="copyline"><span>Un esito per sessione · attivazione secondo roadmap</span><button class="button" type="button" data-copy="{task_id}">Copia prompt</button></div><pre class="prompt" id="{task_id}">{text(body)}</pre></div></details>')
    history = []
    for task, cells in table(section(source, '## Ordered implementation queue')):
        history.append(f'<tr><td>{text(task)}</td><td>{text(plain(cells[1]))}</td><td>{linked(cells[2])}<br>{linked(cells[3])}</td></tr>')
    # Read the latest compact checkpoint, avoiding stale historical acceptance notes.
    handoff = {cells[0]: cells[1] for line in section(source, '## Session handoff').splitlines()
               if line.startswith('|') and len(cells := [x.strip() for x in line.strip('|').split('|')]) == 2}
    history.append(f'<tr><td>Checkpoint corrente</td><td>{text(plain(checkpoint["Active implementation task"]))}</td><td>{linked(handoff["Result"])}<br>{linked(handoff["Last verified runtime / current scope"])}</td></tr>')
    history.extend(milestone_rows(source))
    cleanup = card(source, 'EAR-102-CLEAN')
    cleanup_state = plain(re.search(r'State/owner:\*\* (.+)', cleanup)[1])
    cleanup_result = re.search(r'Result/evidence:\*\* (.+)', cleanup)[1]
    history.append(f'<tr><td>EAR-102-CLEAN</td><td>{text(cleanup_state)}</td><td>{linked(cleanup_result)}</td></tr>')
    date = re.search(r'^Updated: ([0-9-]+)', source, re.M)[1]
    version = re.search(r'\d+\.\d+\.\d+', checkpoint['Distributed baseline'])[0]
    values = {'DATE': date, 'VERSION': version, 'NEXT': next_task,
              'COUNT': str(len(future) + 1), 'STATE': text(plain(checkpoint['Active implementation task'])),
              'NEXTTITLE': ('Rapido ed Esteso superati · prossimo salvataggio nativo' if next_task == 'EAR-102-R02' and 'queued proposal' not in next_card else 'Preparazione del candidato distribuibile' if next_task == 'EAR-102-R01' else text(TITLES.get(next_task, next_task))),
              'NEXTNOTICE': ('EAR-104-I01 è già in corso: seguire la prossima azione della roadmap nel loop autonomo autorizzato. Dopo i suoi gate, EAR-104-R01 qualificherà la nuova stabile autorizzata sui tre modelli core. Baseline0.1.21 e candidato0.1.22 preservati fino alla consegna effettiva; nessuna sostituzione automatica di Applications.' if next_task == 'EAR-104-I01' and 'in_progress' in next_card else 'Contratto EAR-104 completo. EAR-104-I01 è una proposta di esecuzione da attivare esplicitamente: nessuna installazione, inferenza o modifica runtime autorizzata dal documento. Baseline0.1.21;0.1.22 privato e invariato.' if next_task == 'EAR-104-I01' else 'REA: prossimo il contratto del primo incremento statico JavaScript/Electron. R02 accettato con riserva per decisione utente; Rapido15/15 ed Esteso48/48 PASS, altri gate non eseguiti conservati. Baseline0.1.21, nessuna installazione o consegna in questo scoping.' if next_task == 'EAR-104' else 'P1 completata; Rapido15/15 ed Esteso48/48 sul secondo Mac, build e suite verificati sullo ZIP finale. Prossimo: nota.txt salvato dalla UI e aperto; restano sviluppatore/UI/offline/integrità dopo uso. VM e temporanei locali rimossi. R02 aperto, REA dopo, nessuna consegna qualificata.' if next_task == 'EAR-102-R02' and 'queued proposal' not in next_card else 'Il contratto R01 è completo. R02 è una proposta da attivare con una richiesta esplicita: copiare o leggere il prompt non avvia la qualifica. La consegna richiede una decisione distinta dopo le prove finali.' if next_task == 'EAR-102-R02' else 'Il prossimo task prepara il contratto; la nuova versione sarà distribuita soltanto dopo le prove previste.'),
              'NEXTSCOPE': text(next_scope), 'NEXTPROMPT': text(next_prompt), 'TASKS': '\n'.join(tasks),
              'HISTORY': '\n'.join(history), 'RECENT': '\n'.join(milestone_rows(source)), 'BASELINE': linked(checkpoint['Distributed baseline'] + '; ' + checkpoint['Receiving Mac']),
              'ROADMAPURL': text((PRIMARY / 'ROADMAP.md').as_uri()), 'PATH': text(str(PRIMARY / OUTPUT)),
              'GUIDE': GUIDE, 'HASH': hashlib.sha256(source.encode()).hexdigest()[:16]}
    if next_task == 'EAR-104-R01':
        values['NEXTTITLE'] = 'Qualifica sui tre modelli · prova guidata in corso'
        values['NEXTNOTICE'] = 'EAR-104-R01 è già attivo e autorizzato. Segui il checkpoint corrente e riusa le prove valide; quando il pilot attende l’utente, non avviare attività dipendenti. Nessuna sostituzione automatica di Applications e nessuna stabile senza i gate effettivi.'
    return re.sub(r'@@([A-Z]+)@@', lambda m: values[m[1]], PAGE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument('--check', action='store_true', help='Fail if HTML differs from current roadmap rendering')
    args = parser.parse_args()
    output = args.root / OUTPUT
    content = build(args.root)
    if args.check:
        if not output.exists() or output.read_text() != content:
            parser.exit(1, 'Session HTML is stale or absent; run scripts/build-session-hub.py\n')
        print('Session HTML matches ROADMAP.md')
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content)
        print(output)


if __name__ == '__main__':
    main()
