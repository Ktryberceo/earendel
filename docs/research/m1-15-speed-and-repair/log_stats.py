"""Per-call statistics of the Heavy model from Ollama's server log (llama-server engine).

Usage: python3 -I log_stats.py ~/.ollama/logs/server.log [model-blob-prefix]
Reads the log only. Splits calls by sampling: temperature 0.6 is the actor (Modelfile sampling),
temperature 0 the structured calls (brief, acceptance, reviewer).
"""
import collections
import re
import sys

path = sys.argv[1]
blob = sys.argv[2] if len(sys.argv) > 2 else 'd372de8e'  # qwen3.6:35b-a3b-coding-mtp-q4_K_M
rows, cur, temp, model = [], {}, None, None
for line in open(path, errors='replace'):
    m = re.search(r'blobs/sha256-(\w{8})', line)
    if 'loaded meta data' in line and m:
        model = m.group(1)
    m = re.search(r'temp = ([\d.]+)', line)
    if m and 'top_k' in line:
        temp = float(m.group(1))
    m = re.search(r'\| task (\d+) \| (.*)$', line)
    if not m:
        continue
    tid, rest = int(m.group(1)), m.group(2)
    if 'new prompt' in rest:
        cur = {'tid': tid, 'temp': temp, 'model': model, 'full': False,
               'n': int(re.search(r'task.n_tokens = (\d+)', rest).group(1))}
        rows.append(cur)
    elif cur.get('tid') == tid:
        if 'forcing full prompt' in rest:
            cur['full'] = True
        elif 'prompt eval time' in rest or rest.strip().startswith('eval time'):
            mm = re.search(r'=\s+([\d.]+) ms /\s+(\d+) tokens', rest)
            key = 'pe' if 'prompt' in rest else 'ev'
            cur[key + '_ms'], cur[key] = float(mm.group(1)), int(mm.group(2))
        elif 'draft acceptance' in rest:
            mm = re.search(r'\(\s*(\d+) accepted /\s*(\d+) generated', rest)
            cur['acc'], cur['gen'] = int(mm.group(1)), int(mm.group(2))

agg, prev = collections.defaultdict(collections.Counter), None
for r in rows:
    if r['model'] != blob or 'pe' not in r:
        continue
    kind = 'actor' if r['temp'] == 0.6 else 'structured' if r['temp'] == 0 else f'temp{r["temp"]}'
    a = agg[kind]
    a['calls'] += 1
    a['prompt_tokens'] += r['n']
    a['prompt_tokens_evaluated'] += r['pe']
    a['prompt_eval_s'] += r['pe_ms'] / 1000
    a['generated_tokens'] += r.get('ev', 0)
    a['generation_s'] += r.get('ev_ms', 0) / 1000
    a['draft_accepted'] += r.get('acc', 0)
    a['draft_generated'] += r.get('gen', 0)
    if r['full'] and r['n'] > 2000:
        a['full_reprocess_calls'] += 1
        a['full_reprocess_s'] += r['pe_ms'] / 1000
    if kind == 'actor' and r['pe'] > 3000:
        after = 'after_structured' if prev == 0 else 'after_actor'
        a[f'big_reeval_{after}_calls'] += 1
        a[f'big_reeval_{after}_s'] += r['pe_ms'] / 1000
    prev = r['temp']
for kind, a in agg.items():
    print(kind, {k: round(v) for k, v in a.items()})
    print(f'  generation {a["generated_tokens"] / max(a["generation_s"], 1):.1f} tok/s, '
          f'prompt eval {a["prompt_tokens_evaluated"] / max(a["prompt_eval_s"], 1):.0f} tok/s, '
          f'prompt eval share {100 * a["prompt_eval_s"] / max(a["prompt_eval_s"] + a["generation_s"], 1):.0f}%, '
          f'cache saved {100 * (1 - a["prompt_tokens_evaluated"] / max(a["prompt_tokens"], 1)):.0f}% of prompt tokens, '
          f'draft acceptance {a["draft_accepted"] / max(a["draft_generated"], 1):.2f}')
