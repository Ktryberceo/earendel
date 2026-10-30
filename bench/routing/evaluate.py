"""Measure the chat agent's first action on the frozen request set.

    python3 bench/routing/evaluate.py --model qwen3.8:27b [--repeat 1] [--only d01,c03]

Each request goes through chat_agent.first_action exactly as the app calls it (same
system prompt, tools, options, timeout), as the first message of a new chat. A first
action is correct when it is the expected one: start_project with the right runtime for
development, create_file for a file, text for everything else; expected.accept lists
other actions also counted correct (develop_unknown = start_project with runtime unknown,
after which the job asks for the runtime). Graphical/Desktop flags are scored separately.
The old keyword rules are scored on the same set for comparison. Run only when no other
model job is active (AGENTS.md section 1).
"""
import argparse
import datetime
import re
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import chat_agent  # noqa: E402


def outcome(got):
    if got is None:
        return 'none'
    if got['route'] == 'develop' and got.get('runtime') is None:
        return 'develop_unknown'
    return got['route']


RUST_COMMANDS = ROOT / 'host/crates/host/src/chat_commands.rs'
# The Rust host's note and the attachments it reads whole (chat_commands.rs; the Python host is frozen).
WHOLE_TEXT_NOTE = re.search(r'pub const WHOLE_TEXT_NOTE: &str = "(.*)";', RUST_COMMANDS.read_text()).group(1)
TEXT_SUFFIXES = tuple(re.findall(r'"(\.\w+)"', re.search(r'const PREVIEW_SUFFIXES[^=]*= \[(.*)\];', RUST_COMMANDS.read_text()).group(1)))
WHOLE_TEXT = False
ROUTER_BUDGET = 0
ROUTER_CLOSE = re.search(r'pub const ROUTER_CLOSE: &str = "(.*)";', (ROOT / 'host/crates/host/src/chat_agent.rs').read_text()).group(1)
ATTEMPTS = []


def stream(payload, timeout):
    """The app's stream, with the Rust host's reasoning budget (--router-budget) on a thinking
    request; each request's `think` is recorded, so a retry without thinking shows in the row."""
    ATTEMPTS.append(payload['think'])
    if ROUTER_BUDGET and payload['think'] is True:
        payload = {**payload, 'options': {**payload['options'], 'thinking_budget_tokens': ROUTER_BUDGET,
                                          'reasoning_budget_message': ROUTER_CLOSE}}
    return chat_agent._stream(payload, timeout)


def whole_text(item):
    """With --whole-text: every attachment is a text file, as the host sees a small one (<= 4 KiB)."""
    names = item.get('attachments', [])
    return WHOLE_TEXT and bool(names) and all(n.lower().endswith(TEXT_SUFFIXES) for n in names)


def message(item):
    """The user message as the app shows it to the agent, attachment names included."""
    import chat_commands
    files = [{'type': 'file', 'id': f'eval-{i}', 'name': name} for i, name in enumerate(item.get('attachments', []))]
    attached = chat_commands.attachment_note({'files': files})
    if attached and whole_text(item):
        attached += '\n' + WHOLE_TEXT_NOTE
    notes = [n for n in (item.get('note', ''), attached) if n]
    return '\n\n'.join([item['text'], *notes])


def messages(item):
    """A follow-up carries the chat's earlier turns (`history`), as conversation() gives them."""
    return [*item.get('history', []), {'role': 'user', 'content': message(item)}]


def decide(item, model, think):
    """`think`: 'model' as the app chooses (think_for), 'off' without thinking, 'host' off where the
    Rust host's router_thinks turns it off (a follow-up, or small text files read whole)."""
    if think == 'off' or (think == 'host' and (item.get('history') or whole_text(item))):
        return chat_agent._first_action(messages(item), model, False, 300, stream, False)
    return chat_agent.first_action(messages(item), model=model, timeout=300, stream=stream)


def correct(expected, got):
    if got is None:
        return False
    accept = expected.get('accept') or []
    if outcome(got) in accept or (got['route'] in accept and got['route'] != 'develop'):
        return True
    if got['route'] != expected['route']:
        return False
    return expected['route'] != 'develop' or got.get('runtime') == expected['runtime']


def flags(expected, got):
    scored = {}
    if got and got['route'] == 'develop' == expected['route']:
        for key in ('graphical', 'desktop'):
            if expected.get(key) is not None:
                scored[key] = got.get(key) == expected[key]
    return scored


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default=chat_agent.DEFAULT_MODEL)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--only', default='')
    parser.add_argument('--set', default=str(Path(__file__).with_name('requests.json')))
    parser.add_argument('--output', default=str(Path(__file__).with_name('results')))
    parser.add_argument('--think', choices=['model', 'off', 'host'], default='model')
    parser.add_argument('--whole-text', action='store_true', help='text attachments carry the whole-text note')
    parser.add_argument('--router-budget', type=int, default=0, help='reasoning tokens before the first action (0: none)')
    args = parser.parse_args()
    global WHOLE_TEXT, ROUTER_BUDGET
    WHOLE_TEXT, ROUTER_BUDGET = args.whole_text, args.router_budget
    data_bytes = Path(args.set).read_bytes()
    data = json.loads(data_bytes)
    chosen = [i for i in data['requests'] if not args.only or i['id'] in args.only.split(',')]
    git = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(['git', 'status', '--porcelain', 'scripts/chat_agent.py'], cwd=ROOT,
                                capture_output=True, text=True).stdout.strip())
    started = time.monotonic()
    try:
        chat_agent.first_action([{'role': 'user', 'content': 'Ciao'}], model=args.model, timeout=300)
        warmup_s = round(time.monotonic() - started, 2)
    except chat_agent.AgentUnavailable as error:
        warmup_s = None
        print('warmup failed:', error)
    rows = []
    for repeat in range(args.repeat):
        for item in chosen:
            started = time.monotonic()
            ATTEMPTS.clear()
            try:
                got, error = decide(item, args.model, args.think), ''
            except chat_agent.AgentUnavailable as failure:
                got, error = None, str(failure)
            seconds = round(time.monotonic() - started, 2)
            keyword = chat_agent.keyword_opinion({'user_message': item['text']})
            row = {'id': item['id'], 'category': item['category'], 'repeat': repeat, 'expected': item['expected'],
                   'got': got, 'outcome': outcome(got), 'error': error, 'seconds': seconds,
                   'correct': correct(item['expected'], got), 'flags': flags(item['expected'], got),
                   'keyword': keyword, 'attempts': list(ATTEMPTS),
                   'keyword_correct': correct(item['expected'], {'route': keyword, 'runtime': item['expected'].get('runtime')})}
            rows.append(row)
            print(f"{item['id']} {'ok ' if row['correct'] else 'BAD'} {seconds:6.2f}s {row['outcome']}/"
                  f"{got and got.get('runtime')} keyword={keyword}", flush=True)
    n = len(rows)
    by_category = {}
    for row in rows:
        c = by_category.setdefault(row['category'], [0, 0, 0])
        c[0] += 1
        c[1] += row['correct']
        c[2] += row['keyword_correct']
    flag_rows = [v for row in rows for v in row['flags'].values()]
    times = sorted(row['seconds'] for row in rows)
    summary = {
        'date': datetime.date.today().isoformat(), 'git': git + ('-dirty' if dirty else ''), 'model': args.model,
        'set': Path(args.set).name, 'set_version': data.get('version'),
        'set_sha256': hashlib.sha256(data_bytes).hexdigest(),
        'prompt_sha256': hashlib.sha256((chat_agent.SYSTEM + json.dumps([chat_agent.START_PROJECT, chat_agent.CREATE_FILE, chat_agent.RUN_COMMAND, chat_agent.REPLY])).encode()).hexdigest(),
        'requests': len(chosen), 'repeats': args.repeat, 'think': args.think, 'whole_text': args.whole_text,
        'router_budget': args.router_budget, 'think_retries': sum(r['attempts'] == [True, False] for r in rows),
        'first_action_accuracy': round(sum(r['correct'] for r in rows) / n, 4),
        'keyword_accuracy': round(sum(r['keyword_correct'] for r in rows) / n, 4),
        'flag_accuracy': round(sum(flag_rows) / len(flag_rows), 4) if flag_rows else None,
        'by_category': {k: {'n': v[0], 'model': v[1], 'keyword': v[2]} for k, v in sorted(by_category.items())},
        'seconds_median': times[n // 2], 'seconds_p90': times[min(n - 1, int(n * 0.9))], 'seconds_max': times[-1],
        'warmup_seconds': warmup_s,
        'failures': [{'id': r['id'], 'expected': r['expected'], 'got': r['got'], 'error': r['error']}
                     for r in rows if not r['correct']],
    }
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    name = f"{summary['date']}-{Path(args.set).stem}-{args.model.replace(':', '_')}-{git}{'-subset' if args.only else ''}{'' if args.think == 'model' else '-think-' + args.think}{'-whole-text' if args.whole_text else ''}{f'-budget-{args.router_budget}' if args.router_budget else ''}.json"
    (out / name).write_text(json.dumps({'summary': summary, 'rows': rows}, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps({k: v for k, v in summary.items() if k != 'failures'}, indent=1))
    for failure in summary['failures']:
        print('FAIL', json.dumps(failure, ensure_ascii=False))
    print('written', out / name)


if __name__ == '__main__':
    main()
