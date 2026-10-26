"""LoRA SFT of an Earendel model family on Tinker, from build_dataset.py output.

    # cost estimate only: exact token count with the base model's tokenizer, nothing sent to Tinker
    <venv>/bin/python -I training/tinker_sft.py --dataset <dir> --family heavy --dry-run
    # paid run (founder's key and budget, docs/research/fine-tuning/tinker-plan.md):
    bash training/with_tinker_key.sh <venv>/bin/python -I training/tinker_sft.py --dataset <dir> \
        --family heavy --budget-usd 25 --out output/training/runs/<name>

Venv: `tinker==0.34.0 tinker-cookbook==0.5.8` (hash-pinned in the plan). One example per assistant
turn, as the cookbook does for Qwen3.5/3.8 renderers (they lack the extension property): the system
prompt with the tool schemas, the opening request, the latest messages that fit --context-tokens
(Arc's own view keeps the newest exchanges whole and elides older ones), then the turn, with loss on
that turn only. --turns-per-trajectory samples turns (seeded) to bound the cost. Training tokens are
billed per token of every forward/backward pass (docs: models_and_pricing), so the estimate counts
every token of every example, every epoch, plus one held-out loss pass per epoch.
"""
import argparse
import json
from pathlib import Path
import random
import sys
import time

FAMILIES = {  # Tinker base, renderer, USD per million training tokens (64K tier, 2026-10-25)
    'heavy': ('Qwen/Qwen3.6-35B-A3B', 'qwen3_5_preserve_thinking', 1.177),
    'medium': ('Qwen/Qwen3.8-27B', 'qwen3_8_xhigh_reasoning', 4.103),
    'light': ('Qwen/Qwen3.5-9B', 'qwen3_5_preserve_thinking', 1.463),
}


def plain_messages(record):
    """Earendel's Ollama-shaped transcript as plain dicts in the cookbook's message shape:
    (system prompt, messages). Tool results get the id of the call they answer, in order."""
    system, out, pending, counter = None, [], [], 0
    for message in record['messages']:
        role = message.get('role')
        if role == 'system' and system is None:
            system = message.get('content') or ''
            continue
        if role == 'assistant':
            parts = []
            if message.get('thinking'):
                parts.append({'type': 'thinking', 'thinking': message['thinking']})
            if message.get('content'):
                parts.append({'type': 'text', 'text': message['content']})
            calls = []
            for call in message.get('tool_calls') or []:
                counter += 1
                calls.append({'id': f'call_{counter}', 'name': call['function']['name'],
                              'arguments': json.dumps(call['function'].get('arguments') or {}, ensure_ascii=False)})
            pending = [call['id'] for call in calls]
            entry = {'role': 'assistant', 'content': parts}
            if calls:
                entry['tool_calls'] = calls
            out.append(entry)
        elif role == 'tool':
            entry = {'role': 'tool', 'content': message.get('content') or ''}
            if message.get('tool_name'):
                entry['name'] = message['tool_name']
            if pending:
                entry['tool_call_id'] = pending.pop(0)
            out.append(entry)
        else:
            out.append({'role': role, 'content': message.get('content') or ''})
    return system or '', out


def tool_specs(tools):
    return [{'name': t['function']['name'], 'description': t['function'].get('description', ''),
             'parameters': t['function'].get('parameters') or {'type': 'object', 'properties': {}}} for t in tools]


def windows(messages, count_tokens, budget, turns=None, rng=None):
    """(window, index) per trained assistant turn: the opening request, the newest whole exchanges
    that fit `budget` tokens, then the turn. An exchange never starts with a tool result."""
    indices = [i for i, m in enumerate(messages) if m['role'] == 'assistant' and i > 0]
    if turns and len(indices) > turns:
        indices = sorted(rng.sample(indices, turns))
    for index in indices:
        head, target, context = messages[:1], messages[index], []
        used = count_tokens(head + [target])
        for earlier in reversed(messages[1:index]):
            cost = count_tokens([earlier])
            if used + cost > budget:
                break
            context.insert(0, earlier)
            used += cost
        while context and context[0]['role'] == 'tool':
            context.pop(0)
        yield head + context + [target], index


def cookbook_message(plain):
    from tinker_cookbook.renderers.base import ToolCall
    message = dict(plain)
    if 'tool_calls' in plain:
        message['tool_calls'] = [ToolCall(id=c['id'], function=ToolCall.FunctionBody(name=c['name'], arguments=c['arguments']))
                                 for c in plain['tool_calls']]
    return message


def build_examples(records, family, context_tokens, turns, seed, mode='sequence'):
    from tinker_cookbook.renderers import TrainOnWhat, get_renderer
    from tinker_cookbook.tokenizer_utils import get_tokenizer
    base, renderer_name, _ = FAMILIES[family]
    tokenizer = get_tokenizer(base)
    renderer = get_renderer(renderer_name, tokenizer)
    rough = lambda messages: len(tokenizer.encode(json.dumps(messages, ensure_ascii=False)))
    rng, examples = random.Random(seed), []
    for record in records:
        system, messages = plain_messages(record)
        prefix = renderer.create_conversation_prefix_with_tools(tool_specs(record['tools']), system_prompt=system)
        if mode == 'sequence':
            # One sequence per trajectory, loss on every assistant turn that reasoned. A turn without
            # reasoning is rendered in history differently from how it was sampled (the renderer's
            # missing extension property), so it is context only, never a target.
            conversation = [dict(m, trainable=False) for m in prefix] + [dict(cookbook_message(m), trainable=bool(
                m['role'] == 'assistant' and any(part['type'] == 'thinking' for part in m['content'])))
                for m in messages]
            model_input, weights = renderer.build_supervised_example(conversation, train_on_what=TrainOnWhat.CUSTOMIZED)
            examples.append({'task': record['task'], 'turn': None, 'input': model_input, 'weights': weights,
                             'tokens': model_input.length, 'trained': int((weights > 0).sum())})
            continue
        for window, index in windows(messages, rough, context_tokens, turns, rng):
            model_input, weights = renderer.build_supervised_example(
                prefix + [cookbook_message(m) for m in window], train_on_what=TrainOnWhat.LAST_ASSISTANT_MESSAGE)
            examples.append({'task': record['task'], 'turn': index, 'input': model_input, 'weights': weights,
                             'tokens': model_input.length, 'trained': int((weights > 0).sum())})
    return examples


def load(dataset, split, tools):
    rows = [json.loads(line) for line in (dataset / f'{split}.jsonl').read_text().splitlines() if line.strip()]
    for row in rows:
        row['tools'] = tools
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--family', choices=sorted(FAMILIES), required=True)
    parser.add_argument('--mode', choices=('sequence', 'turns'), default='sequence')
    parser.add_argument('--context-tokens', type=int, default=32768, help='turns mode: window per example')
    parser.add_argument('--turns-per-trajectory', type=int, default=None)
    parser.add_argument('--epochs', type=int, default=2)
    parser.add_argument('--batch', type=int, default=8)
    parser.add_argument('--rank', type=int, default=32)
    parser.add_argument('--seed', type=int, default=7)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--budget-usd', type=float)
    parser.add_argument('--ttl-days', type=int, default=30)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args(argv)
    tools = json.loads((args.dataset / 'tools.json').read_text())
    train = build_examples(load(args.dataset, 'train', tools), args.family, args.context_tokens,
                           args.turns_per_trajectory, args.seed, args.mode)
    held = build_examples(load(args.dataset, 'heldout', tools), args.family, args.context_tokens,
                          args.turns_per_trajectory, args.seed, args.mode)
    base, renderer_name, price = FAMILIES[args.family]
    tokens = args.epochs * (sum(e['tokens'] for e in train) + sum(e['tokens'] for e in held))
    estimate = {'base': base, 'renderer': renderer_name, 'mode': args.mode,
                'longest_example': max((e['tokens'] for e in train + held), default=0), 'train_examples': len(train),
                'heldout_examples': len(held), 'train_tokens_per_epoch': sum(e['tokens'] for e in train),
                'trained_tokens_per_epoch': sum(e['trained'] for e in train),
                'heldout_tokens_per_epoch': sum(e['tokens'] for e in held), 'epochs': args.epochs,
                'billed_tokens': tokens, 'usd_per_million': price, 'usd': round(tokens / 1e6 * price, 2)}
    print(json.dumps(estimate, indent=1))
    if args.dry_run:
        return 0
    if args.budget_usd is None or estimate['usd'] > args.budget_usd:
        print(f'refused: estimate {estimate["usd"]} USD exceeds --budget-usd {args.budget_usd}', file=sys.stderr)
        return 2
    if not args.out:
        parser.error('--out is required for a paid run')
    return train_on_tinker(args, train, held, estimate)


def train_on_tinker(args, train, held, estimate):
    import tinker
    from tinker_cookbook.hyperparam_utils import get_lr
    from tinker_cookbook.supervised.common import datum_from_model_input_weights
    from tinker_cookbook import weights as weights_utils
    args.out.mkdir(parents=True, exist_ok=True)
    log = open(args.out / 'log.jsonl', 'a')
    base = FAMILIES[args.family][0]
    lr = get_lr(base, is_lora=True)
    service = tinker.ServiceClient(display_name=f'earendel-{args.family}-sft')
    client = service.create_lora_training_client(base_model=base, rank=args.rank)
    data = [datum_from_model_input_weights(e['input'], e['weights'], reduction='mean') for e in train]
    held_data = [datum_from_model_input_weights(e['input'], e['weights'], reduction='mean') for e in held]
    rng, steps = random.Random(args.seed), args.epochs * ((len(data) + args.batch - 1) // args.batch)
    step = 0
    for epoch in range(args.epochs):
        order = list(range(len(data)))
        rng.shuffle(order)
        for start in range(0, len(order), args.batch):
            batch = [data[i] for i in order[start:start + args.batch]]
            rate = lr * (1 - step / steps)
            result = client.forward_backward(batch, 'cross_entropy').result()
            client.optim_step(adam_params=tinker.AdamParams(learning_rate=rate)).result()
            log.write(json.dumps({'epoch': epoch, 'step': step, 'lr': rate,
                                  'loss': result.metrics.get('loss:sum') if hasattr(result, 'metrics') else None}) + '\n')
            log.flush()
            step += 1
        held_loss = client.forward(held_data, 'cross_entropy').result() if held_data else None
        log.write(json.dumps({'epoch': epoch, 'heldout': getattr(held_loss, 'metrics', None)}) + '\n')
        path = client.save_weights_for_sampler(name=f'epoch-{epoch}', ttl_seconds=args.ttl_days * 86400).result().path
        log.write(json.dumps({'epoch': epoch, 'sampler_weights': path, 'time': time.time()}) + '\n')
        log.flush()
    adapter = weights_utils.download(tinker_path=path, output_dir=str(args.out / 'adapter'))
    (args.out / 'run.json').write_text(json.dumps({**estimate, 'lr': lr, 'rank': args.rank, 'final': path,
                                                   'adapter': str(adapter)}, indent=1))
    print(json.dumps({'final': path, 'adapter': str(adapter)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
