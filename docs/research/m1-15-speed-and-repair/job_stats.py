"""Where the actor's generation time goes, from Earendel job evidence (read-only).

Usage: python3 -I job_stats.py [number-of-latest-jobs]
"""
import collections
import glob
import json
import os
import sys

count = int(sys.argv[1]) if len(sys.argv) > 1 else 25
files = sorted(glob.glob(os.path.expanduser(
    '~/Library/Application Support/Earendel/Projects/*/.earendel-jobs/*-evidence.json')), key=os.path.getmtime)[-count:]
seconds, turns = collections.Counter(), collections.Counter()
thinking, total = [], collections.Counter()
for f in files:
    history = json.load(open(f)).get('history') or []
    gen_by_step, written, previous = {}, set(), None
    for row in history:
        if row.get('phase') == 'turn':
            metrics = row.get('metrics') or {}
            g = (metrics.get('eval_duration') or 0) / 1e9
            gen_by_step[row.get('step')] = g
            tools = row.get('tools') or []
            key = ','.join(sorted(set(tools))) or f'(no call: {row.get("done_reason") or row.get("reason")})'
            seconds[key] += g
            turns[key] += 1
            total['turns'] += 1
            total['generation_s'] += g
            total['multi_call_turns'] += len(tools) > 1
            think = metrics.get('thinkingbytes') or 0
            thinking.append(think)
            if think > 8192:
                total['turns_thinking_over_8KB'] += 1
                total['generation_s_in_those'] += g
            if previous and set(previous) & {'write_file', 'apply_edit'} and tools and set(tools) <= {'run_command', 'run_check'}:
                total['run_only_turns_after_an_edit'] += 1
            previous = tools
        elif row.get('phase') == 'tool' and row.get('tool') == 'write_file' and row.get('path'):
            if row['path'] in written:
                total['write_file_rewrites'] += 1
                total['write_file_rewrite_generation_s'] += gen_by_step.get(row.get('step'), 0)
            written.add(row['path'])
thinking.sort()
print(len(files), 'jobs', {k: round(v) for k, v in total.items()})
print('thinking bytes per turn: median', thinking[len(thinking) // 2], 'p90', thinking[int(len(thinking) * .9)],
      'p99', thinking[int(len(thinking) * .99)])
for key, value in seconds.most_common(12):
    print(f'  {key:32} {value:7.0f} s {turns[key]:5d} turns {value / turns[key]:6.1f} s/turn')
