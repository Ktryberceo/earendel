"""Follow-up questions on one long document, as Open WebUI sends them to the engine.

    python3 bench/tools/chat_followup_probe.py --file registro-condominio.txt \
        --question "Chi amministra il condominio adesso?" --question "E il tetto, a chi è andato?" --output <dir>

The chat path of the build without Docker: the document's full text in the system message
(RAG_SYSTEM_CONTEXT, Open WebUI's default RAG template), each earlier answer sent back with its
thinking, think on (the context filter's choice for questions on a document), through the engine's
Ollama API (at the engine's address, scripts/engine_address.py). For every turn it records the tokens llama-server actually processed
(`prompt_eval_count` = timings.prompt_n, cached tokens excluded), the seconds to the first streamed
token (thinking or text) and to the first word of the answer, and whether the slot of the chat model
still holds the first turn's thinking (router `/slots`). Goals: from the second turn on, only the new
tokens are processed (the previous answer with its thinking and the question), and the first token
arrives in under 15 s. Run under /usr/bin/lockf -k /tmp/earendel-build.lock, with the engine serving.
"""
import argparse
import json
from pathlib import Path
import time
import urllib.request

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import engine_address  # noqa: E402

ENGINE = engine_address.url()
ROUTER = 'http://127.0.0.1:47323'
# host/crates/setup/src/pin_chat_models.rs FILE_SYSTEM (the system prompt of Arc's models with files), first lines.
SYSTEM = "Sei Arc su questo Mac. Rispondi nella lingua del messaggio."
# Open WebUI 0.11.4 DEFAULT_RAG_TEMPLATE, the part around the context.
RAG = ("### Task:\nRespond to the user query using the provided context, incorporating inline citations in the "
       "format [id] **only when the <source> tag includes an explicit id attribute** (e.g., <source id=\"1\">).\n\n"
       "<context>\n{context}\n</context>\n")


def post(url, body, timeout=1800):
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    return urllib.request.urlopen(request, timeout=timeout)


def tokens(model, text):
    try:
        with post(f'{ROUTER}/tokenize', {'model': model, 'content': text}, 60) as response:
            return len(json.load(response).get('tokens', []))
    except OSError:
        return None


def slot_text(model):
    try:
        with urllib.request.urlopen(f'{ROUTER}/slots?model={model}', timeout=30) as response:
            return json.dumps(json.load(response), ensure_ascii=False)
    except OSError as error:
        return f'unavailable: {error}'


def turn(model, messages):
    started, first, first_word, thinking, content, done = time.monotonic(), None, None, '', '', {}
    with post(f'{ENGINE}/api/chat', {'model': model, 'messages': messages, 'stream': True, 'think': True,
                                      'keep_alive': -1, 'options': {'num_ctx': 262144}}) as response:
        for line in response:
            if not line.strip():
                continue
            frame = json.loads(line)
            message = frame.get('message') or {}
            now = time.monotonic() - started
            if (message.get('thinking') or message.get('content')) and first is None:
                first = now
            if message.get('content') and first_word is None:
                first_word = now
            thinking += message.get('thinking') or ''
            content += message.get('content') or ''
            if frame.get('done'):
                done = frame
    return {'first_token_s': round(first or 0, 1), 'first_word_s': round(first_word or 0, 1),
            'total_s': round(time.monotonic() - started, 1), 'prompt_eval_count': done.get('prompt_eval_count'),
            'eval_count': done.get('eval_count'), 'thinking': thinking, 'content': content}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--file', required=True)
    parser.add_argument('--question', action='append', required=True)
    parser.add_argument('--model', default='qwen3.6:35b-coding')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    router_model = args.model.replace(':', '-')
    document = Path(args.file).read_text(errors='replace')
    context = f'<source id="1" name="{Path(args.file).name}">{document}</source>'
    messages = [{'role': 'system', 'content': SYSTEM + '\n' + RAG.format(context=context)}]
    rows, out = [], Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    for index, question in enumerate(args.question):
        messages.append({'role': 'user', 'content': question})
        result = turn(args.model, messages)
        row = {'turn': index + 1, 'question': question, **{k: v for k, v in result.items() if k not in ('thinking', 'content')},
               'answer': result['content'][:600], 'thinking_chars': len(result['thinking'])}
        if index:
            previous = rows[-1]
            # What a cache hit must still process: the previous answer with its thinking, and this question.
            new = sum(filter(None, [tokens(router_model, previous['_thinking']), tokens(router_model, previous['_content']),
                                    tokens(router_model, question)]))
            row['new_tokens'] = new
            row['only_new_tokens'] = bool(row['prompt_eval_count'] is not None and row['prompt_eval_count'] <= new + 64)
            row['first_token_under_15s'] = row['first_token_s'] < 15
            slot = slot_text(router_model)
            row['slot_has_turn1_thinking'] = (rows[0]['_thinking'][:80] in slot) if rows[0]['_thinking'] else None
            row['slot_excerpt'] = slot[:300]
            try:
                slots = json.loads(slot)
                row['slot_tokens'] = [{k: x.get(k) for k in ('n_prompt_tokens', 'n_prompt_tokens_processed', 'n_prompt_tokens_cache')}
                                      for x in slots]
            except ValueError:
                pass
        row['_thinking'], row['_content'] = result['thinking'], result['content']
        rows.append(row)
        print(json.dumps({k: v for k, v in row.items() if not k.startswith('_') and k != 'slot_excerpt'}, ensure_ascii=False), flush=True)
        messages.append({'role': 'assistant', 'content': result['content'], 'thinking': result['thinking']})
    (out / 'chat-followup.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    print('written', out / 'chat-followup.json')


if __name__ == '__main__':
    main()
