"""Next-action agreement on held-out turns: does the model choose the tool a verified run chose?

    <mlx venv>/bin/python -I training/next_call_eval.py --model <hf-dir> [--adapter <dir>]
        --samples <valid.jsonl> [--limit 40] [--seed 7] --out <result.json>

A cheap, offline proxy for a fine-tune pilot, never a bench result: for each sampled held-out
turn (to_chat_samples.py output) the model sees the same context and writes its next turn; we
record whether it wrote a well-formed tool call in the Qwen XML format and whether the tool is
the one the verified trajectory called. Sampling follows the Qwen card (temperature 0.6,
top_p 0.95, never greedy), with a fixed seed, so base and adapter see the same draws.
"""
import argparse
import json
import random
import re
import time

CALL = re.compile(r'<tool_call>\s*<function=([A-Za-z0-9_\-]+)>(.*?)</function>\s*</tool_call>', re.S)


def first_call(text):
    after = text.split('</think>', 1)[-1]
    match = CALL.search(after)
    return match.group(1) if match else None


def main(argv=None):
    from mlx_lm import load, generate
    from mlx_lm.sample_utils import make_sampler
    import mlx.core as mx
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--model', required=True)
    parser.add_argument('--adapter')
    parser.add_argument('--samples', required=True)
    parser.add_argument('--limit', type=int, default=40)
    parser.add_argument('--seed', type=int, default=7)
    parser.add_argument('--max-tokens', type=int, default=1536)
    parser.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in open(args.samples)]
    rows = random.Random(args.seed).sample(rows, min(args.limit, len(rows)))
    model, tokenizer = load(args.model, adapter_path=args.adapter)
    results, started = [], time.monotonic()
    for index, row in enumerate(rows):
        mx.random.seed(args.seed + index)
        prompt = tokenizer.apply_chat_template(row['messages'][:-1], tools=row['tools'],
                                               add_generation_prompt=True, tokenize=False)
        text = generate(model, tokenizer, prompt=prompt, max_tokens=args.max_tokens, verbose=False,
                        sampler=make_sampler(temp=0.6, top_p=0.95))
        expected = [c['function']['name'] for c in row['messages'][-1].get('tool_calls') or []]
        got = first_call(text)
        results.append({'meta': row['meta'], 'expected': expected[:1], 'got': got,
                        'well_formed': got is not None, 'agree': bool(expected) and got == expected[0],
                        'chars': len(text)})
    summary = {'model': args.model, 'adapter': args.adapter, 'samples': len(results), 'seed': args.seed,
               'well_formed': sum(r['well_formed'] for r in results),
               'agree': sum(r['agree'] for r in results),
               'minutes': round((time.monotonic() - started) / 60, 1)}
    with open(args.out, 'w') as handle:
        json.dump({'summary': summary, 'results': results}, handle, indent=1)
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
