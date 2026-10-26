"""Turn verified trajectories (build_dataset.py) into per-turn chat samples for SFT.

    python3 training/to_chat_samples.py <dataset-dir> <out-dir> [--max-chars 24000]

One sample per assistant turn: the system prompt, the opening request, as many of the
immediately preceding messages as fit in --max-chars, and that assistant turn last. With
loss only on the last message (mlx-lm `--mask-prompt`, Tinker's renderer with
`train_on_what=LAST_ASSISTANT_MESSAGE`) every turn is learned once, in a context of the size
the tool loop really shows (it keeps the last exchanges whole and elides older ones).

Ollama's message shape becomes the Hugging Face chat-template shape: assistant `thinking`
→ `reasoning_content`, tool calls as `{"type": "function", "function": {name, arguments}}`.
Long tool results in the context are cut like the tool loop's elided view; the learned turn
is never cut. Output: train.jsonl, valid.jsonl (held-out tasks) with {"messages", "tools"}.
"""
import argparse
import json
from pathlib import Path

RESULT_CAP = 3000


def hf_message(message, cap=None):
    role = message.get('role')
    out = {'role': role, 'content': message.get('content') or ''}
    if role == 'assistant':
        if message.get('thinking'):
            out['reasoning_content'] = message['thinking']
        calls = [{'type': 'function', 'function': {'name': call['function']['name'],
                                                    'arguments': call['function'].get('arguments') or {}}}
                 for call in message.get('tool_calls') or []]
        if calls:
            out['tool_calls'] = calls
    if role == 'tool':
        if message.get('tool_name'):
            out['name'] = message['tool_name']
        if cap and len(out['content']) > cap:
            out['content'] = out['content'][:cap] + f' [{len(out["content"]) - cap} bytes elided]'
    return out


def size(messages):
    return len(json.dumps(messages, ensure_ascii=False))


def samples(record, tools, max_chars):
    messages = record['messages']
    head = [hf_message(m) for m in messages[:2]]
    for index, message in enumerate(messages):
        if index < 2 or message.get('role') != 'assistant':
            continue
        target = hf_message(message)
        context = []
        for earlier in reversed(messages[2:index]):
            candidate = [hf_message(earlier, cap=RESULT_CAP)] + context
            if size(head + candidate + [target]) > max_chars:
                break
            context = candidate
        while context and context[0]['role'] == 'tool':  # never start inside an exchange
            context.pop(0)
        yield {'messages': head + context + [target], 'tools': tools,
               'meta': {'task': record['task'], 'record': record['id'], 'turn': index}}


def convert(dataset, out, max_chars):
    tools = json.loads((dataset / 'tools.json').read_text())
    out.mkdir(parents=True, exist_ok=True)
    counts = {}
    for split, name in (('train', 'train'), ('heldout', 'valid')):
        rows = 0
        with open(out / f'{name}.jsonl', 'w') as handle:
            for line in (dataset / f'{split}.jsonl').read_text().splitlines():
                for sample in samples(json.loads(line), tools, max_chars):
                    handle.write(json.dumps(sample, ensure_ascii=False) + '\n')
                    rows += 1
        counts[name] = rows
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('dataset', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--max-chars', type=int, default=24000)
    args = parser.parse_args(argv)
    print(json.dumps(convert(args.dataset, args.out, args.max_chars)))


if __name__ == '__main__':
    main()
