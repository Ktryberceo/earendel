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
                'BRIEF_INSTRUCTION': b.BRIEF_INSTRUCTION, 'BRIEF_SCHEMA': b.BRIEF_SCHEMA, 'ENVIRONMENT': b.ENVIRONMENT}
    out = [key for key, value in expected.items() if rust.get(key) != value]
    if json.dumps(rust.get('BRIEF_SCHEMA')) != json.dumps(b.BRIEF_SCHEMA):
        out.append('BRIEF_SCHEMA order')
    if {k: set(v) for k, v in rust['_WORDS'].items()} != b._WORDS or list(rust['_WORDS']) != list(b._WORDS):
        out.append('_WORDS')
    return out


def piece(rng, texts, limit=420):
    text = rng.choice(texts)
    text = text[:rng.choice([limit, 40, 401, 399])]
    return rng.choice([text, f'  {text}  ', '\n' + text, '', ' ', text])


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
    def __init__(self, seed, texts):
        self.rng, self.texts, self.calls = random.Random(seed), texts, []

    async def __call__(self, model, messages, tools, timeout, format_schema=None, num_predict=None):
        self.calls.append((model, json.dumps(messages, ensure_ascii=False), tools, timeout, format_schema is b.BRIEF_SCHEMA,
                           num_predict))
        rng = self.rng
        roll = rng.random()
        if roll < 0.05:
            raise TimeoutError('local_model_timeout')
        if roll < 0.1:
            raise ValueError('model_output_too_large')
        reply = {}
        roll = rng.random()
        if roll < 0.6:
            reply['content'] = json.dumps(random_brief(rng, self.texts), ensure_ascii=rng.random() < 0.5)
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


def make_brief_cases(n, rng, texts):
    for _ in range(n):
        yield (rng.randrange(1 << 30), rng.choice(texts + REQUESTS * 50), rng.choice(['rust', 'python']), rng.choice([240, 12.5]),
               rng.choice([None, [('x.csv', 'a;b')]]), rng.choice(LANGUAGES))


def run_make_brief(items, texts):
    out = []
    for seed, request, runtime, timeout, files, language in items:
        chat = FakeChat(seed, texts)

        def call():
            return asyncio.run(b.make_brief('m', request, runtime, timeout=timeout, chat=chat, files=files))
        out.append((with_env(language, call), chat.calls))
    return out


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
    python = [with_env(lang, getattr(b, name), *copy.deepcopy(a), **copy.deepcopy(k)) for name, a, k, lang in corpus]
    python_briefs = run_make_brief(briefs, texts)
    shim.install(['developer_brief'])
    rust = [with_env(lang, getattr(b, name), *copy.deepcopy(a), **copy.deepcopy(k)) for name, a, k, lang in corpus]
    rust_briefs = run_make_brief(briefs, texts)
    for (name, a, k, lang), p, r in zip(corpus, python, rust):
        if p != r:
            differences.append((name, repr(a)[:300], k, lang, repr(p)[:300], repr(r)[:300]))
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
    print(f'{len(differences)} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
