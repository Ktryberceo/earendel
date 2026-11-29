"""Speculative decoding for Medium: Ollama (plain, MTP) against llama-server (plain, DFlash draft).

    python3 bench/tools/spec_speed.py --gguf <medium.gguf> --draft <dflash.gguf> --output <dir>
        [--ollama qwen3.8:27b --ollama qwen3.8:27b-mtp-q4_K_M] [--repeat 3]

Hermes Agent pairs Qwen3.8 27B with a DFlash draft (catalog.json:41-49, draft depth 7, llama.cpp
>= b11370). Same chat requests through every arm: a short code request and one with ~20k tokens
of repository code, each at temperature 0 and at the card's 1.0 / top_p 0.95 / top_k 20, thinking
off, fresh nonce first so no prefix cache helps. llama-server runs on loopback with the same GGUF
file Ollama loads, so "llama-server plain" separates the engine from the draft. Speeds come from
each engine's own counters. Speculative decoding changes speed, not the output distribution, so
the score question is measured separately on the bench (Ollama arms only: Arc speaks Ollama).
Run only when no other model job is active.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import engine_address  # noqa: E402

OLLAMA = os.environ.get('OLLAMA_URL', engine_address.url()).rstrip('/')
PORT = 47998
SAMPLING = {'greedy': {'temperature': 0}, 'card': {'temperature': 1.0, 'top_p': 0.95, 'top_k': 20}}


def post(url, body, timeout=900):
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def prompts(long_chars):
    task = 'Explain in about 150 words what the code above does and name its main risks.'
    code = ''
    for path in sorted((ROOT / 'scripts').glob('*.py')):
        code += f'\n# file: {path.name}\n' + path.read_text(errors='replace')
        if len(code) >= long_chars:
            break
    return {'short': 'def add(a, b):\n    return a + b\n\n' + task, 'long': code[:long_chars] + '\n\n' + task}


def ollama_arm(model, text, sampling, predict):
    answer = post(OLLAMA + '/api/chat', {'model': model, 'stream': False, 'think': False,
                                         'messages': [{'role': 'user', 'content': text}],
                                         'options': {**sampling, 'num_predict': predict, 'num_ctx': 32768}})
    ns = 1e9
    return {'prompt_tokens': answer.get('prompt_eval_count'),
            'prompt_tps': round(answer.get('prompt_eval_count', 0) / (answer.get('prompt_eval_duration', 1) / ns), 1),
            'gen_tokens': answer.get('eval_count'),
            'gen_tps': round(answer.get('eval_count', 0) / (answer.get('eval_duration', 1) / ns), 1)}


def server_arm(text, sampling, predict):
    answer = post(f'http://127.0.0.1:{PORT}/v1/chat/completions',
                  {'messages': [{'role': 'user', 'content': text}], 'max_tokens': predict, **sampling,
                   'chat_template_kwargs': {'enable_thinking': False}})
    timings = answer.get('timings', {})
    return {'prompt_tokens': timings.get('prompt_n'), 'prompt_tps': round(timings.get('prompt_per_second', 0), 1),
            'gen_tokens': timings.get('predicted_n'), 'gen_tps': round(timings.get('predicted_per_second', 0), 1),
            'draft_n': timings.get('draft_n'), 'draft_accepted': timings.get('draft_n_accepted')}


def unload_ollama():
    with urllib.request.urlopen(OLLAMA + '/api/ps', timeout=10) as response:
        for model in json.load(response).get('models', []):
            post(OLLAMA + '/api/generate', {'model': model['name'], 'keep_alive': 0})
    time.sleep(3)


def start_server(gguf, draft, log):
    argv = ['llama-server', '-m', gguf, '--host', '127.0.0.1', '--port', str(PORT), '-c', '32768',
            '-ngl', '99', '--jinja', '--no-webui']
    if draft:
        argv += ['-md', draft, '--spec-type', 'draft-dflash', '--spec-draft-n-max', '7', '-ngld', '99']
    process = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT)
    for _ in range(600):
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/health', timeout=2) as response:
                if response.status == 200:
                    return process
        except OSError:
            pass
        if process.poll() is not None:
            raise RuntimeError(f'llama-server exited {process.returncode}, see {log.name}')
        time.sleep(1)
    process.kill()
    raise RuntimeError('llama-server did not become healthy in 600 s')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--gguf', required=True)
    parser.add_argument('--draft', required=True)
    parser.add_argument('--ollama', action='append', default=[])
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--predict', type=int, default=384)
    parser.add_argument('--long-chars', type=int, default=70000)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    texts, rows = prompts(args.long_chars), []

    def measure(arm, call):
        for context, text in texts.items():
            for mode, sampling in SAMPLING.items():
                for i in range(args.repeat):
                    row = {'arm': arm, 'context': context, 'sampling': mode, 'repeat': i,
                           **call(f'[{uuid.uuid4().hex}]\n' + text, sampling, args.predict)}
                    rows.append(row)
                    print(json.dumps(row), flush=True)

    for model in args.ollama:
        unload_ollama()
        measure(f'ollama {model}', lambda text, sampling, predict: ollama_arm(model, text, sampling, predict))
    unload_ollama()
    for arm, draft in (('llama-server plain', None), ('llama-server dflash', args.draft)):
        with open(out / f'{arm.replace(" ", "-")}.log', 'w') as log:
            server = start_server(args.gguf, draft, log)
            try:
                measure(arm, server_arm)
            finally:
                server.terminate()
                server.wait(timeout=60)
    summary = {}
    for row in rows:
        key = f'{row["arm"]} | {row["context"]} | {row["sampling"]}'
        summary.setdefault(key, []).append(row['gen_tps'])
    summary = {key: round(sorted(v)[len(v) // 2], 1) for key, v in summary.items()}
    path = out / f'{datetime.datetime.now():%Y%m%d-%H%M%S}.json'
    path.write_text(json.dumps({'gguf': args.gguf, 'draft': args.draft, 'median_gen_tps': summary,
                                'rows': rows}, indent=1) + '\n')
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
