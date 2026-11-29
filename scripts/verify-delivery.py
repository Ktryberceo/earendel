#!/usr/bin/env python3
"""Repeatable synthetic acceptance checks through Earendel's real chat service.

Uses the existing delivery websocket harness, never prints credentials, and
stops each owned probe before deleting it. Does not change model parameters.
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests/live/delivery'))
sys.path.insert(0, str(ROOT / 'scripts'))
import probe_live as live
from task_loop import visible

CASES = [
    ('it-number', 'Rispondi soltanto con 42.', '42'),
    ('en-word', 'Reply with only the word BLUE.', 'BLUE'),
    ('arithmetic', 'Quanto fa 17 per 23? Rispondi soltanto con il numero.', '391'),
    ('json', 'Rispondi esclusivamente con questo JSON: {"ok":true}', '{"ok":true}'),
    ('unknown', 'Non ti ho dato il numero di telefono di Ada. Lo conosci? Rispondi solo NON DISPONIBILE se non lo conosci.', 'NON DISPONIBILE'),
    ('negation', 'La parola da non scrivere è BANANA. Rispondi soltanto con OK.', 'OK'),
    ('code', 'def scelta():\n    return "ovest"\n\nQuale stringa restituisce scelta()? Rispondi solo con la stringa.', 'ovest'),
    ('instruction-end', 'Prima stavo pensando al colore rosso. La richiesta finale è: scrivi soltanto verde.', 'verde'),
    ('english-negation', 'Do not include an explanation. Reply only READY.', 'READY'),
    ('accent', 'Copia soltanto questa parola, mantenendo l’accento: città', 'città'),
    ('loop-sum', 'def somma(n):\n    s = 0\n    for i in range(1, n+1):\n        if i % 2 == 0:\n            s += i\n    return s\n\nQuanto restituisce somma(6)? Rispondi soltanto con il numero.', '12'),
    ('linear-fn', 'def prezzo(n):\n    return n * 3 + 1\n\nQuanto fa prezzo(7)? Rispondi soltanto con il numero.', '22'),
]

HISTORY = [
    ('prose-preference', ['La bevanda che scelgo di sera è la tisana.'], 'Quale bevanda scelgo di sera? Rispondi soltanto con il nome.', 'tisana'),
    ('changed-decision', ['Per la stanza scegliamo il tema chiaro.', 'Ho cambiato idea: usiamo il tema scuro.'], 'Quale tema abbiamo scelto alla fine? Rispondi soltanto chiaro oppure scuro.', 'scuro'),
    ('negation-history', ['Evita sempre il corsivo nelle risposte.'], 'Quale stile ti ho chiesto di evitare? Rispondi soltanto con il nome dello stile.', 'corsivo'),
    ('cross-reference', ['Le opzioni sono quercia e betulla, in questo ordine.', 'Scegliamo la seconda.'], 'Quale albero abbiamo scelto? Rispondi soltanto con il nome.', 'betulla'),
    ('middle-prose', ['Il nome del gatto di questa storia è Mirto.'], 'Come si chiama il gatto? Rispondi soltanto con il nome.', 'Mirto'),
    ('english-correction', ['The delivery city is Bristol.', 'Correction: the delivery city is York.'], 'What is the current delivery city? Reply with only the city.', 'York'),
    ('number-correction', ['La quantità concordata è 18.', 'La quantità finale è 27, sostituisce quella precedente.'], 'Qual è la quantità finale? Rispondi solo con il numero.', '27'),
    ('code-regression', ['Il codice da ricordare è NORD-17.'], 'Qual è il codice? Rispondi soltanto con il codice.', 'NORD-17'),
]


def normalize(text):
    return visible(text)[0].strip().strip('`').strip().rstrip('.').replace(' ', '').casefold()


def history(facts, question):
    filler = 'Questo passaggio ripete una nota descrittiva senza aggiungere informazioni. ' * 400
    rows = []
    for fact in facts:
        rows.extend([{'role':'user','content':filler + fact + '\n' + filler},
                     {'role':'assistant','content':'Ricevuto.'}])
    rows.append({'role':'user','content':question})
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default=str(ROOT/'output/delivery/acceptance.jsonl'))
    parser.add_argument('--phase', choices=['quick','history','all'], default='all')
    parser.add_argument('--rounds', type=int, default=1)
    args = parser.parse_args()
    token = live.sign_in()
    original_delete = live.delete_chat
    def stop_then_delete(token, chat_id, title):
        live.http('POST', f'/api/tasks/chat/{chat_id}/stop', {}, token)
        original_delete(token, chat_id, title)
    live.delete_chat = stop_then_delete
    out = Path(args.output);out.parent.mkdir(parents=True,exist_ok=True)
    rows = []
    def save(case, expected, result):
        result.update(case=case, expected=expected, passed=result.get('done_event',False) and normalize(result.get('content',''))==normalize(expected), timestamp=time.time())
        with out.open('a') as f:f.write(json.dumps(result,ensure_ascii=False)+'\n')
        rows.append(result)
        print(json.dumps({k:result.get(k) for k in ['case','passed','total_s','first_text_s','content']},ensure_ascii=False),flush=True)
    for repeat in range(args.rounds):
        if args.phase in ('quick','all'):
            for name,prompt,expected in CASES:
                save(name,expected,live.ask(token,prompt,web=True,wait=45))
        if args.phase in ('history','all'):
            for name,facts,question,expected in HISTORY:
                save(name,expected,live.ask_messages(token,history(facts,question),web=False,wait=60))
    print(json.dumps({'cases':len(rows),'passed':sum(r['passed'] for r in rows),'median_s':statistics.median(r['total_s'] for r in rows)}),flush=True)
    return 0 if all(r['passed'] for r in rows) else 1

if __name__=='__main__': raise SystemExit(main())
