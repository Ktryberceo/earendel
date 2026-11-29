"""Compare model builds under identical conditions: prompt and generation speed, load time.

    python3 bench/tools/engine_speed.py --model qwen3.6:35b-coding --model qwen3.6:35b-a3b-coding-mtp-q4_K_M

For each model: unload everything, then for each context size (short, ~20k tokens of real
repository code) run the same request --repeat times with a fresh nonce at the start, so
Ollama's prefix cache cannot reuse a previous prompt. Numbers come from Ollama's own
counters (prompt_eval_*, eval_*, load_duration). Writes JSON to --output. Run only when no
other model job is active (AGENTS.md section 1).
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import engine_address  # noqa: E402

OLLAMA = os.environ.get('OLLAMA_URL', engine_address.url()).rstrip('/')


def call(path, body, timeout=900):
    request = urllib.request.Request(OLLAMA + path, data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def loaded():
    with urllib.request.urlopen(OLLAMA + '/api/ps', timeout=10) as response:
        return [m['name'] for m in json.load(response).get('models', [])]


def unload_all():
    for name in loaded():
        call('/api/generate', {'model': name, 'keep_alive': 0})
    for _ in range(60):
        if not loaded():
            return
        time.sleep(1)


def code_context(chars):
    text = ''
    for path in sorted((ROOT / 'scripts').glob('*.py')):
        text += f'\n# file: {path.name}\n' + path.read_text(errors='replace')
        if len(text) >= chars:
            break
    return text[:chars]


def run(model, prompt, predict):
    started = time.monotonic()
    answer = call('/api/generate', {'model': model, 'prompt': prompt, 'stream': False, 'think': False,
                                    'options': {'temperature': 0, 'num_predict': predict, 'num_ctx': 32768}})
    ns = 1e9
    return {'wall_s': round(time.monotonic() - started, 2),
            'load_s': round(answer.get('load_duration', 0) / ns, 2),
            'prompt_tokens': answer.get('prompt_eval_count'),
            'prompt_tps': round(answer.get('prompt_eval_count', 0) / (answer.get('prompt_eval_duration', 1) / ns), 1),
            'gen_tokens': answer.get('eval_count'),
            'gen_tps': round(answer.get('eval_count', 0) / (answer.get('eval_duration', 1) / ns), 1),
            'done_reason': answer.get('done_reason')}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', action='append', required=True)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--predict', type=int, default=256)
    parser.add_argument('--long-chars', type=int, default=70000)
    parser.add_argument('--output', default=str(ROOT / 'output/engine-speed'))
    args = parser.parse_args()
    task = 'Explain in about 150 words what the code above does and name its main risks.'
    contexts = {'short': 'You are reviewing a small Python function.\n\ndef add(a, b):\n    return a + b\n\n' + task,
                'long': code_context(args.long_chars) + '\n\n' + task}
    results = []
    for model in args.model:
        unload_all()
        cold = run(model, f'[{uuid.uuid4().hex}] Say ok.', 8)
        results.append({'model': model, 'context': 'cold_load', **cold})
        print(model, 'cold', cold, flush=True)
        for name, body in contexts.items():
            for i in range(args.repeat):
                row = run(model, f'[{uuid.uuid4().hex}]\n' + body, args.predict)
                results.append({'model': model, 'context': name, 'repeat': i, **row})
                print(model, name, i, row, flush=True)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{datetime.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({'ollama': OLLAMA, 'results': results}, indent=1) + '\n')
    print('written', path)


if __name__ == '__main__':
    main()
