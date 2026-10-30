"""Differential test of developer_brief: Python vs Rust.

Constants byte for byte; on the regex corpus (tests/rust_port/regex_diff.py) request_language and
brief_messages (runtimes, attached files, EARENDEL_BRIEF_LANGUAGE unset, empty, equal to the
request's language or another one; Italian, English and unknown-language requests); validate on
generated and mutated briefs, with and without a summary (blank, long, non-string); understood, questions_text, render_for_model and
blocking_questions on validated and raw briefs; make_brief with scripted fake chats (valid,
invalid and non-JSON replies, missing or non-string content, transport exceptions), comparing the
calls made to `chat` and the result.

    python3 -B tests/rust_port/developer_brief_diff.py [--cases N] [--seed S]

Exit 1 on any difference.
"""
import argparse
import asyncio
import copy
import json
import os
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import bridge  # noqa: E402
import regex_diff  # noqa: E402
import shim  # noqa: E402
import developer_brief as b  # noqa: E402

# Rust-only (final6 live test, 2026-10-30): how the person wants the work done is not a program
# requirement. The Python host is frozen (AGENTS.md §8), so the Python side compared here gets the
# same rule, byte for byte.
b.BRIEF_INSTRUCTION = b.BRIEF_INSTRUCTION.replace('- Exact rules (a numbering,', (
    '- How the person wants the work done (split among helpers or subagents, parts done in parallel\n'
    '  by them, an order of work) is an instruction to the developer, not a behaviour of the program:\n'
    '  never turn it into a requirement, a constraint or an acceptance check. The developer reads it in\n'
    '  the original request.\n- Exact rules (a numbering,'), 1)


LANGUAGES = [None, None, '', 'English', 'Italian', 'Deutsch', 'italian']
# Requests whose language request_language names (Italian, English) or not, so that the written
# language is equal to, different from, or absent next to the person's.
REQUESTS = ['Mi fai uno script Python che prende una cartella di foto e le rinomina con la data?',
            'Scrivi un programma che legge il file e deve contare le righe per ogni cartella, anche vuote.',
            'Write a tool that reads each file from the folder and should build the report for every line.',
            'I want a program that must make this into a table with the totals for each month.',
            'ok', 'Hallo, bitte ein Programm, das Dateien sortiert.', '']


def outcome(fn, *args, **kwargs):
    try:
        return ('ok', fn(*args, **kwargs))
    except Exception as error:  # noqa: BLE001
        return ('raise', type(error).__name__, str(error))


def with_env(language, fn, *args, **kwargs):
    saved = os.environ.pop('EARENDEL_BRIEF_LANGUAGE', None)
    try:
        if language is not None:
            os.environ['EARENDEL_BRIEF_LANGUAGE'] = language
        return outcome(fn, *args, **kwargs)
    finally:
        os.environ.pop('EARENDEL_BRIEF_LANGUAGE', None)
        if saved is not None:
            os.environ['EARENDEL_BRIEF_LANGUAGE'] = saved


def constants_differ():
    rust = bridge.shared().call('developer_brief.constants')
    expected = {'BRIEF_LIMIT_S': b.BRIEF_LIMIT_S, 'BRIEF_TOKENS': b.BRIEF_TOKENS, 'MAX_ITEMS': b.MAX_ITEMS,
                'BRIEF_INSTRUCTION': b.BRIEF_INSTRUCTION, 'BRIEF_SCHEMA': b.BRIEF_SCHEMA, 'ENVIRONMENT': b.ENVIRONMENT,
                'ITEM_CHARS': b.ITEM_CHARS, 'CHECK_LIMIT_S': b.CHECK_LIMIT_S, 'CHECK_TOKENS': b.CHECK_TOKENS,
                'CHECK_MAX_FLAGGED': b.CHECK_MAX_FLAGGED, 'CHECK_INSTRUCTION': b.CHECK_INSTRUCTION,
                'CHECK_SCHEMA': b.CHECK_SCHEMA, 'SLOWEST_TOKENS_PER_S': b.SLOWEST_TOKENS_PER_S}
    out = [key for key, value in expected.items() if rust.get(key) != value]
    if json.dumps(rust.get('BRIEF_SCHEMA')) != json.dumps(b.BRIEF_SCHEMA):
        out.append('BRIEF_SCHEMA order')
    if json.dumps(rust.get('CHECK_SCHEMA')) != json.dumps(b.CHECK_SCHEMA):
        out.append('CHECK_SCHEMA order')
    if {k: set(v) for k, v in rust['_WORDS'].items()} != b._WORDS or list(rust['_WORDS']) != list(b._WORDS):
        out.append('_WORDS')
    return out


def piece(rng, texts, limit=420):
    text = rng.choice(texts)
    text = text[:rng.choice([limit, 40, 401, 399])]
    return rng.choice([text, f'  {text}  ', '\n' + text, '', ' ', text])


# Requests and brief items for sanitize and check_brief (session A, 2026-10-25): tools that do not
# exist here, quoted literals that differ from the request only in white space, items cut at the limit.
GAP_REQUESTS = ["Scrivi un programma: l'intestazione è 'gruppo\tconteggio\tsomma\tmedia' e N conta i record a "
                "partire dall'intestazione (record 1).",
                'Write a Cargo project with cargo test and a "Total:  12" line.',
                'Il programma stampa “Totale per mese” e poi le righe, con npm vietato.',
                'Count the lines of `access.log` and print "lines: N".', 'ok']
TOOLS = ['cargo run -- data.csv', 'Cargo.toml', 'npm install', 'npx tsc', 'yarn', 'pip3 install x', 'pipenv', 'poetry',
         'brew', 'apt-get', 'apt', 'docker', 'CARGO', 'cargoes', 'pip']


def literal_item(rng, request):
    words = request.split()
    if not words:
        return 'nothing'
    a = rng.randrange(len(words))
    chunk = ' '.join(words[a:a + rng.randint(1, 5)])
    if rng.random() < 0.5 and ' ' in chunk:
        chunk = chunk.replace(' ', rng.choice(['', '  ', '\t', '\\t']), 1)
    elif rng.random() < 0.5:
        chunk = chunk[:2] + ' ' + chunk[2:]
    if rng.random() < 0.3:
        chunk = chunk.replace('\t', '\\t')
    left, right = rng.choice([("'", "'"), ('"', '"'), ('`', '`'), ('\u201c', '\u201d'), ("'", '"')])
    return rng.choice(['The header is ', 'Print ', '', 'Exactly ']) + left + chunk + right + rng.choice(['.', '', ' then stop.'])


def gap_piece(rng, texts, request):
    roll = rng.random()
    if roll < 0.25:
        return literal_item(rng, request)
    if roll < 0.4:
        return f'Use {rng.choice(TOOLS)} to run it.'
    if roll < 0.47:
        return ('x' * 7 + ' ') * 80
    return piece(rng, texts, rng.choice([420, 599, 600, 601, 650]))


def gap_brief(rng, texts, request):
    brief = random_brief(rng, texts)
    if not isinstance(brief, dict):
        return brief
    for key in ('requirements', 'interfaces', 'constraints', 'acceptance'):
        if isinstance(brief.get(key), list) and rng.random() < 0.8:
            brief[key] = [gap_piece(rng, texts, request) for _ in range(rng.choice([0, 1, 3, 6]))]
    questions = brief.get('open_questions')
    for q in questions if isinstance(questions, list) else []:
        if isinstance(q, dict) and rng.random() < 0.5:
            q['default'] = gap_piece(rng, texts, request)
    return brief


def check_reply(rng, request, brief):
    keys = list(b.numbered_items(brief)) if isinstance(brief, dict) else []
    words = request.split()

    def quote():
        roll = rng.random()
        if roll < 0.6 and words:
            a = rng.randrange(len(words))
            text = ' '.join(words[a:a + rng.randint(1, 8)])
            return rng.choice([text, text.upper(), '"' + text + '"', text.replace(' ', '  ')])
        return rng.choice(['a paraphrase of the request', '', 'short', 3, None, ['x'], 'é' * 9])
    roll = rng.random()
    if roll < 0.05:
        return 'not json'
    if roll < 0.08:
        return json.dumps([1, 2])
    if roll < 0.1:
        return json.dumps({'contradictions': rng.choice([None, 'R1', {'R1': 'x'}, 3])})
    if roll < 0.2 and keys:
        # Many items, each with a real quote: more than CHECK_MAX_FLAGGED means the check misread.
        picked = rng.sample(keys, min(len(keys), rng.choice([3, 4, 5, 6])))
        return json.dumps({'contradictions': [{'item': k, 'request_says': request[:60]} for k in picked]})
    rows = []
    for _ in range(rng.choice([0, 1, 1, 2, 3, 4, 5, 7])):
        item = rng.choice(keys + ['Z9', 'R0', ' r1', 3, None] if keys else ['R1', 'Z9'])
        if isinstance(item, str) and rng.random() < 0.3:
            item = rng.choice([item + '.', ' ' + item + ' ', item + '..'])
        row = {'item': item, 'request_says': quote()}
        if rng.random() < 0.1:
            row.pop('request_says')
        rows.append(rng.choice([row, row, row, 'R1', [item]]))
    return json.dumps({'contradictions': rows}, ensure_ascii=rng.random() < 0.5)


def random_brief(rng, texts):
    brief = {'goal': piece(rng, texts),
             'requirements': [piece(rng, texts) for _ in range(rng.choice([0, 1, 2, 5, 31, 12]))],
             'interfaces': [piece(rng, texts) for _ in range(rng.choice([0, 1, 13]))],
             'constraints': [piece(rng, texts) for _ in range(rng.choice([0, 2]))],
             'acceptance': [piece(rng, texts) for _ in range(rng.choice([0, 1, 3]))],
             'open_questions': [{'question': piece(rng, texts, 310), 'changes_result': rng.choice([True, False, 1, 'yes', None]),
                                 'default': rng.choice([piece(rng, texts, 310), '', None, 5])}
                                for _ in range(rng.choice([0, 1, 2, 6]))]}
    summary = rng.random()
    if summary < 0.5:
        brief['summary'] = piece(rng, texts, rng.choice([620, 601, 600, 599, 40]))
    elif summary < 0.6:
        brief['summary'] = rng.choice([None, 3, ['x'], {}, '   ', True])
    if 'summary' in brief and rng.random() < 0.3:
        brief = {'goal': brief['goal'], 'summary': brief.pop('summary'), **brief}
    roll = rng.random()
    if roll < 0.05:
        return rng.choice([None, [], 'brief', 3])
    if roll < 0.2:
        key = rng.choice(list(brief))
        if rng.random() < 0.5:
            brief.pop(key)
        else:
            brief[key] = rng.choice([None, 'x', 3, {}, ('a',)])
    if roll > 0.9:
        brief['requirements'] = brief['requirements'] + [3, None, ['x']]
        brief['open_questions'] = brief['open_questions'] + ['x', {'changes_result': True}]
    return brief


class FakeChat:
    def __init__(self, seed, texts, request=''):
        self.rng, self.texts, self.calls, self.request = random.Random(seed), texts, [], request
        self.brief = None

    async def __call__(self, model, messages, tools, timeout, format_schema=None, num_predict=None):
        self.calls.append((model, json.dumps(messages, ensure_ascii=False), tools, timeout, format_schema is b.BRIEF_SCHEMA,
                           format_schema is b.CHECK_SCHEMA, num_predict))
        rng = self.rng
        if format_schema is b.CHECK_SCHEMA:
            roll = rng.random()
            if roll < 0.04:
                raise TimeoutError('local_model_timeout')
            if roll < 0.07:
                raise OSError('connection refused')
            if roll < 0.09:
                raise ValueError('model_output_too_large')
            if roll < 0.1:
                raise RuntimeError('boom')
            if roll < 0.12:
                return {}, {}
            return {'content': check_reply(rng, self.request, self.brief)}, {'eval_count': 2}
        roll = rng.random()
        if roll < 0.05:
            raise TimeoutError('local_model_timeout')
        if roll < 0.1:
            raise ValueError('model_output_too_large')
        reply = {}
        roll = rng.random()
        if roll < 0.6:
            brief = gap_brief(rng, self.texts, self.request) if rng.random() < 0.5 else random_brief(rng, self.texts)
            try:
                self.brief = b.sanitize(b.validate(copy.deepcopy(brief)), self.request, 'rust')[0]
            except Exception:  # noqa: BLE001
                self.brief = None
            reply['content'] = json.dumps(brief, ensure_ascii=rng.random() < 0.5)
        elif roll < 0.7:
            reply['content'] = 'not json'
        elif roll < 0.75:
            reply['content'] = ''
        elif roll < 0.8:
            reply['content'] = None
        elif roll < 0.85:
            reply['content'] = {'goal': 'x'}
        elif roll < 0.9:
            reply['content'] = 'NaN'
        return reply, {'eval_count': rng.randint(0, 9)}


def cases(texts, n, rng):
    for text in REQUESTS:
        for language in LANGUAGES:
            for runtime in ('rust', 'python', 'node', 'shell'):
                yield 'brief_messages', (text, runtime), {'files': None}, language
    for i, text in enumerate(texts):
        yield 'request_language', (text,), {}, None
        if i % 2 == 0:
            files = rng.choice([None, [], [('build/in/a.csv', texts[(i * 31) % len(texts)])],
                                [('a.txt', 'x'), ('b.csv', 'Data;Importo\n01/09')], [['c', 'd']]])
            yield 'brief_messages', (text, rng.choice(['rust', 'python', 'node', 'shell', ''])), {'files': files}, rng.choice(LANGUAGES)
    for _ in range(n):
        brief = random_brief(rng, texts)
        yield 'validate', (brief,), {}, None
        try:
            clean = b.validate(copy.deepcopy(brief))
        except Exception:  # noqa: BLE001
            clean = brief
        for value in (clean, brief):
            yield 'understood', (value,), {'limit': rng.choice([10, 10, 0, 1, -1, 3])}, None
            yield 'questions_text', (value,), {}, None
            yield 'render_for_model', (value,), {}, None
            yield 'blocking_questions', (value,), {}, None
    for _ in range(n):
        request = rng.choice(GAP_REQUESTS + texts[:200])
        brief = gap_brief(rng, texts, request)
        runtime = rng.choice(['rust', 'python', 'node', None, '', 'shell'])
        try:
            clean = b.sanitize(b.validate(copy.deepcopy(brief)), request, runtime)[0]
        except Exception:  # noqa: BLE001
            clean = brief
        yield 'sanitize', (brief, request, runtime), {}, None
        for value in (clean, brief):
            yield 'numbered_items', (value,), {}, None
            yield 'check_messages', (request, value), {'runtime': runtime}, None
            yield 'render_for_model', (value,), {}, None


def make_brief_cases(n, rng, texts):
    for _ in range(n):
        yield (rng.randrange(1 << 30), rng.choice(texts + REQUESTS * 50 + GAP_REQUESTS * 50), rng.choice(['rust', 'python']),
               rng.choice([240, 12.5, 500, 435, 100.5]), rng.choice([None, [('x.csv', 'a;b')]]), rng.choice(LANGUAGES),
               rng.choice([True, True, False, None]))


def run_make_brief(items, texts):
    out = []
    for seed, request, runtime, timeout, files, language, check in items:
        chat = FakeChat(seed, texts, request)
        kwargs = {} if check is None else {'check': check}

        def call():
            return asyncio.run(b.make_brief('m', request, runtime, timeout=timeout, chat=chat, files=files, **kwargs))
        out.append((with_env(language, call), chat.calls))
    return out


def check_brief_cases(n, rng, texts):
    for _ in range(n):
        request = rng.choice(GAP_REQUESTS + texts[:300])
        brief = gap_brief(rng, texts, request)
        try:
            brief = b.sanitize(b.validate(brief), request, 'rust')[0]
        except Exception:  # noqa: BLE001
            pass
        yield rng.randrange(1 << 30), request, brief, rng.choice([150, 247, 12.5]), rng.choice(['rust', 'python', None])


def run_check_brief(items, texts):
    out = []
    for seed, request, brief, timeout, runtime in items:
        chat = FakeChat(seed, texts, request)
        chat.brief = brief

        def call():
            return asyncio.run(b.check_brief('m', request, copy.deepcopy(brief), chat=chat, timeout=timeout, runtime=runtime))
        out.append((outcome(call), chat.calls))
    return out


def first_difference(a, b, path='$'):
    """Where two results first differ, with both values there."""
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and type(a) is type(b):
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                return first_difference(x, y, f'{path}[{i}]')
        return (path + ' len', len(a), len(b))
    if isinstance(a, dict) and isinstance(b, dict):
        if list(a) != list(b):
            return (path + ' keys', list(a), list(b))
        for k in a:
            if a[k] != b[k]:
                return first_difference(a[k], b[k], f'{path}.{k}')
    return (path, repr(a)[:400], repr(b)[:400])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', type=int, default=5000)
    parser.add_argument('--briefs', type=int, default=1500)
    parser.add_argument('--corpus-limit', type=int, default=0)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    differences = [('constants', key) for key in constants_differ()]
    texts = regex_diff.corpus(args.corpus_limit)
    corpus = list(cases(texts, args.cases, rng))
    briefs = list(make_brief_cases(args.briefs, rng, texts))
    checks = list(check_brief_cases(args.briefs, rng, texts))
    python = [with_env(lang, getattr(b, name), *copy.deepcopy(a), **copy.deepcopy(k)) for name, a, k, lang in corpus]
    python_briefs = run_make_brief(briefs, texts)
    python_checks = run_check_brief(checks, texts)
    shim.install(['developer_brief'])
    rust = [with_env(lang, getattr(b, name), *copy.deepcopy(a), **copy.deepcopy(k)) for name, a, k, lang in corpus]
    rust_briefs = run_make_brief(briefs, texts)
    rust_checks = run_check_brief(checks, texts)
    checked = {}
    for case, (p, pc), (r, rc) in zip(checks, python_checks, rust_checks):
        key = (p[0] + (':' + str(len(p[1][1])) if p[0] == 'ok' else ':' + p[2]))[:40]
        checked[key] = checked.get(key, 0) + 1
        if p != r or pc != rc:
            differences.append(('check_brief', case[0], repr(p)[:300], repr(r)[:300], repr(pc)[:200], repr(rc)[:200]))
    for (name, a, k, lang), p, r in zip(corpus, python, rust):
        if p != r:
            differences.append((name, first_difference(p, r), repr(a)[:300], k, lang))
    results = {}
    for case, (p, pc), (r, rc) in zip(briefs, python_briefs, rust_briefs):
        key = p[0] if p[0] == 'ok' else f'{p[1]}:{p[2]}'
        results[key] = results.get(key, 0) + 1
        if p != r or pc != rc:
            differences.append(('make_brief', case[0], repr(p)[:300], repr(r)[:300]))
    for item in differences[:20]:
        print('DIFF', repr(item)[:1500])
    names = {}
    for name, *_ in corpus:
        names[name] = names.get(name, 0) + 1
    print(f'{len(texts)} corpus texts, {len(corpus)} calls {names}; make_brief {len(briefs)} {results}')
    print(f'check_brief {len(checks)} {dict(sorted(checked.items()))}')
    whys = {}
    for (name, *_), p in zip(corpus, python):
        if name == 'sanitize' and p[0] == 'ok':
            for row in p[1][1]:
                whys[row['why']] = whys.get(row['why'], 0) + 1
    print(f'sanitize dropped {dict(sorted(whys.items()))}')
    print(f'{len(differences)} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
