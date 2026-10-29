"""Differential test of developer_review_v2: Python vs Rust.

1. Texts and schemas the model reads: byte for byte (Rust constants, the extracted text files).
2. `_check` on fuzzed values for every closed schema the host validates (review v2, acceptance spec,
   brief) and small synthetic schemas: boundaries, wrong types, extra and missing keys, tuples,
   bools for ints, huge ints, NaN, astral characters, lone surrogates.
3. On the regex corpus (tests/rust_port/regex_diff.py): fingerprint, extract/trace/check
   messages, render_context, check_view, numbered, quote_found, _words, distinct_problems,
   passed_tests, contradicts_checks.
4. run_review_v2 driven by scripted fake generators (random valid, invalid and oversize answers,
   output limits, timeouts, partial and duplicate traces, unjudged and duplicate verdicts): the
   full sequence of calls made to `generate` and the result (or exception) must match.
5. ollama_generate with scripted fake chats (length, invalid JSON, invalid answers, timeouts,
   output-limit errors, other exceptions, thinking fallback): calls and results.

    python3 -B tests/rust_port/developer_review_v2_diff.py [--check-cases N] [--reviews N] [--seed S]

Exit 1 on any difference. Python first, then the same inputs with the Rust functions installed.
"""
import argparse
import asyncio
import copy
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import bridge  # noqa: E402
import job_handles as jh  # noqa: E402
import regex_diff  # noqa: E402
import shim  # noqa: E402
import developer_acceptance as acc  # noqa: E402
import developer_brief as brief_mod  # noqa: E402
import developer_review_v2 as v2  # noqa: E402

SCHEMA_NAMES = ('EXTRACT_SCHEMA', 'TRACE_SCHEMA', 'MISMATCH_SCHEMA', 'JUDGE_SCHEMA')
ALPHABET = ['a', 'Z', ' ', '\n', 'é', '😀', '́', '漢', '\t', '"', "'", '\\', '0']


def outcome(fn, *args, **kwargs):
    try:
        return ('ok', fn(*args, **kwargs))
    except Exception as error:  # noqa: BLE001 - the exception is the compared result
        return ('raise', type(error).__name__, str(error))


def run_async(fn, *args, **kwargs):
    async def go():
        return await fn(*args, **kwargs)
    return outcome(asyncio.run, go())


# ---------------------------------------------------------------------------------------------
# 1. constants

def constants_differ():
    rust = bridge.shared().call('developer_review_v2.constants')
    expected = {name: getattr(v2, name) for name in (
        'REVIEW_V2_CONTEXT_BYTES', 'CHECK_EXCERPT_BYTES', 'MIN_QUOTE_CHARS', 'MAX_REQUIREMENTS', 'MAX_CLAIMS',
        'MAX_DEFECTS', 'THINK_CALL_LIMIT_S', 'OUTPUT_TOKENS', 'HOST_INPUT_DIR', 'THINK_TOKENS',
        'EXTRACT_INSTRUCTION', 'TRACE_INSTRUCTION', 'MISMATCH_INSTRUCTION', 'JUDGE_INSTRUCTION') + SCHEMA_NAMES}
    import developer_jobs
    expected['GENERATION_LIMIT_S'] = developer_jobs.GENERATION_LIMIT_S
    out = [key for key, value in expected.items() if rust.get(key) != value]
    out += [key for key in SCHEMA_NAMES if json.dumps(rust.get(key)) != json.dumps(expected[key])]  # key order
    return out


# ---------------------------------------------------------------------------------------------
# 2. _check fuzz

def text_of(rng, n):
    return ''.join(rng.choice(ALPHABET) for _ in range(n))


def length_for(rng, low, high):
    options = [low, high, max(0, low - 1), high + 1, rng.randint(low, min(high, low + 30))]
    if high > 5000:
        options = [low, max(0, low - 1), rng.randint(low, low + 30)] * 3 + [high, high + 1]
    return max(0, rng.choice(options))


def generate(rng, schema):
    kind = schema.get('type')
    if kind == 'object':
        keys = list(schema['properties'])
        if rng.random() < 0.2:
            rng.shuffle(keys)
        return {k: generate(rng, schema['properties'][k]) for k in keys}
    if kind == 'array':
        low, high = schema.get('minItems', 0), schema['maxItems']
        n = rng.choice([low, high, low + 1, max(0, low - 1), high + 1, rng.randint(low, high)])
        if rng.random() < 0.7:
            n = min(n, low + 3) if n > 4 else n
        return [generate(rng, schema['items']) for _ in range(max(0, n))]
    if kind == 'string':
        if 'enum' in schema:
            return rng.choice(schema['enum'] + ['Met', 'met ', 'unknown', ''])
        return text_of(rng, length_for(rng, schema.get('minLength', 0), schema.get('maxLength', 4000)))
    if kind == 'boolean':
        return rng.choice([True, False])
    if kind == 'integer':
        low, high = schema['minimum'], schema['maximum']
        return rng.choice([low, high, low - 1, high + 1, rng.randint(low, high), 0])
    return None


WRONG = [None, 1, 0, 1.0, -0.0, True, False, '1', '', [], {}, (), 2 ** 70, -2 ** 70, float('nan'), float('inf'),
         'met', [1], {'x': 1}, ('a',), '\udfff', b'x']


def mutate(rng, value):
    if rng.random() < 0.3 or not isinstance(value, (dict, list)) or not value:
        return rng.choice(WRONG) if rng.random() < 0.6 else value
    if isinstance(value, dict):
        out = dict(value)
        action = rng.random()
        key = rng.choice(list(out))
        if action < 0.25:
            out.pop(key)
        elif action < 0.5:
            out[rng.choice(['extra', 'Number', key + ' '])] = 1
        else:
            out[key] = mutate(rng, out[key])
        return out
    out = list(value)
    i = rng.randrange(len(out))
    out[i] = mutate(rng, out[i])
    return tuple(out) if rng.random() < 0.1 else out


SYNTHETIC = [
    {'type': 'integer', 'minimum': -3, 'maximum': 3},
    {'type': 'string', 'minLength': 2},
    {'type': 'array', 'maxItems': 2, 'items': {'type': 'boolean'}},
    {'type': 'object', 'properties': {}},
    {'type': 'number'},
    {},
]


def check_cases(n, rng):
    schemas = [getattr(v2, name) for name in SCHEMA_NAMES] + [acc.SPEC_SCHEMA, brief_mod.BRIEF_SCHEMA] + SYNTHETIC
    for _ in range(n):
        schema = rng.choice(schemas)
        value = generate(rng, schema)
        if rng.random() < 0.5:
            value = mutate(rng, value)
        yield value, schema


def rust_check_outcome(value, schema):
    try:
        return ('ok', jh.rust_check(value, schema))
    except Exception as error:  # noqa: BLE001
        return ('raise', type(error).__name__, str(error))


def same_value(a, b):
    """Equality that treats NaN as equal to NaN and keeps tuple/list apart."""
    if isinstance(a, float) and isinstance(b, float) and a != a and b != b:
        return True
    if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool)):
        return False
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same_value(a[k], b[k]) for k in a)
    return a == b


# ---------------------------------------------------------------------------------------------
# 3. corpus

RUNTIMES = ['rust', 'python', 'node', 'shell', '']
BRIEF = {'goal': 'Uno strumento.', 'requirements': ['Legge.', 'Mostra 🪐.'], 'interfaces': ['finestra'],
         'constraints': ['offline'], 'acceptance': ['4'], 'open_questions': [
             {'question': 'Tema?', 'changes_result': False, 'default': 'scuro'}]}


def corpus_cases(texts, rng):
    for i, text in enumerate(texts):
        runtime = RUNTIMES[i % len(RUNTIMES)]
        other = texts[(i * 7919) % len(texts)]
        source = {'main.rs': text} if i % 3 else {'main.rs': other, 'src/b.rs': text, 'café.py': ''}
        host = None if i % 4 else {'path': 'earendel_macos.rs', 'api': other, 'source_sha256': 'a' * 64}
        checks = [{'profile': 'rust_test', 'path': 'main.rs', 'ok': i % 2 == 0, 'exit_code': 0,
                   'stdout': text * (1 + (i % 5) * 300), 'stderr': other, **({'reason': 'x'} if i % 6 == 0 else {})},
                  {'path': 'no profile'}]
        yield 'fingerprint', (text, runtime, 'development', source, host if i % 8 else {}), {}
        yield 'extract_messages', (text, runtime), {}
        yield 'render_context', (text, runtime, 'backend', source, host, checks), {'brief': BRIEF if i % 5 == 0 else None}
        if i % 3 == 0:
            yield 'check_view', (checks,), {}
            reqs = [{'requirement': text, 'expected': other}, {'requirement': '2', 'expected': ''}]
            yield 'numbered', (reqs,), {}
            yield 'trace_messages', ('ctx ' + other, reqs), {}
            yield 'check_messages', (v2.JUDGE_INSTRUCTION, other, text), {}
            yield 'quote_found', (text[i % 7:], {'a': other, 'b': ' '.join(text.split())}), {}
            yield '_words', (text,), {}
            yield 'passed_tests', ([{'profile': 'rust_test', 'ok': True, 'stdout': f'test m::{w} ... ok\n'}
                                    for w in text.split()[:5]] + checks,), {}
            yield 'contradicts_checks', (text, {w for w in other.split()[:4]} | {'adds_two_numbers'}), {}
            reasons = [{'kind': 'difference', 'requirement': 'r', 'detail': rng.choice([text, other, f'x | claimed {text}'])}
                       for _ in range(rng.randint(0, 5))]
            yield 'distinct_problems', (reasons,), {'threshold': rng.choice([0.5, 0.3, 1, 0])}


# ---------------------------------------------------------------------------------------------
# 4. run_review_v2

def schema_name(schema):
    for name in SCHEMA_NAMES:
        if schema is getattr(v2, name):
            return name
    return repr(schema)[:40]


class FakeGenerate:
    """Scripted answers from its own seed; records every call it receives."""

    def __init__(self, seed, source, texts, passing):
        self.rng = random.Random(seed)
        self.source, self.texts, self.passing = source, texts, passing
        self.calls = []
        self.n = 1

    def quote(self):
        rng = self.rng
        if rng.random() < 0.5 and self.source:
            text = rng.choice(list(self.source.values()))
            start = rng.randrange(max(1, len(text)))
            return text[start:start + rng.randint(3, 40)]
        return rng.choice(['', 'fn nowhere() {}', 'a + b', rng.choice(self.texts)[:60]])

    def phrase(self, limit=200):
        text = self.rng.choice(self.texts)[:limit]
        if self.rng.random() < 0.1:
            text += ' build/in/file.csv'
        if self.rng.random() < 0.1 and self.passing:
            text += f' the test {self.rng.choice(self.passing)} would fail'
        return text

    def answer(self, step):
        rng = self.rng
        if step == 'extract':
            self.n = rng.choice([0, 1, 2, 2, 3, 3, 5, 5, 8, 8, 23, 23, 32, 33])
            return {'requirements': [{'requirement': self.phrase(300) or 'r', 'expected': self.phrase(400) or 'e'}
                                     for _ in range(self.n)]}
        if step == 'trace':
            count = rng.choice([0, 1, self.n // 3, self.n // 2, self.n, self.n + 2])
            numbers = [rng.choice([i + 1, rng.randint(1, max(1, self.n + 2))]) for i in range(max(1, count))]
            return {'traces': [{'number': min(32, max(1, k)), 'actual': self.phrase(rng.choice([300] * 15 + [1201])),
                                'status': rng.choice(['met', 'met', 'partial', 'not_met']), 'quote': self.quote()}
                               for k in numbers],
                    'defects': [{'description': self.phrase(500) or 'd', 'quote': self.quote()}
                                for _ in range(rng.choice([0, 0, 1, 3, 9]))]}
        if step == 'check':
            return {'difference_found': rng.random() < 0.4, 'difference': self.phrase(rng.choice([300] * 15 + [1501])),
                    'quote': self.quote()}
        claims = rng.randint(0, 12)
        return {'verdicts': [{'claim': rng.choice([k + 1, rng.randint(1, 41)]), 'real': rng.random() < 0.7,
                              'material': rng.random() < 0.7, 'explanation': self.phrase(rng.choice([300] * 15 + [901])),
                              'code_meets_request': rng.random() < 0.3} for k in range(claims)]}

    async def __call__(self, messages, schema, validator, timeout, thinking, step='check'):
        self.calls.append((json.dumps(messages, ensure_ascii=False), schema_name(schema), timeout, thinking, step))
        rng = self.rng
        roll = rng.random()
        if roll < 0.01:
            raise TimeoutError('local_model_timeout')
        if roll < 0.05:
            raise v2.OutputLimit(rng.choice(['review_output_limit', 'review_invalid_json']))
        if roll < 0.055:
            raise KeyError('boom')
        answer = self.answer(step)
        try:
            value = validator(answer)
        except ValueError:
            if rng.random() < 0.7:
                raise v2.OutputLimit('review_invalid_answer') from None
            raise
        return value, {'step': step, 'calls': len(self.calls)}


def review_case(rng, texts, recorded):
    request = rng.choice(texts)
    source = {'main.rs': rng.choice(texts) + '\nfn add(a: i32, b: i32) -> i32 { a + b }\n'}
    if rng.random() < 0.3:
        source['tests/t.py'] = rng.choice(texts)
    if rng.random() < 0.02:
        source['big.rs'] = 'x' * (70 * 1024)
    passing = ['adds_two_numbers', 'test_gradient_check']
    checks = [{'profile': 'rust_test', 'path': 'main.rs', 'ok': True, 'exit_code': 0,
               'stdout': 'test t::adds_two_numbers ... ok\ntest result: ok', 'stderr': ''}]
    if rng.random() < 0.5:
        checks.append({'profile': 'python_test', 'ok': rng.random() < 0.5,
                       'stderr': 'test_gradient_check (t.T.test_gradient_check) ... ok'})
    kwargs = {'thinking': rng.choice([True, False]), 'check_thinking': rng.choice([False, True]),
              'timeout': rng.choice([900, 30, 900.5]), 'brief': rng.choice([None, BRIEF])}
    host = rng.choice([None, None, {'path': 'earendel_macos.rs', 'api': 'fn tick()', 'source_sha256': 'b' * 64}])
    seed = rng.randrange(1 << 30)
    if recorded is not None and rng.random() < 0.1:
        return ('recorded', seed, request, source, host, checks, kwargs, passing)
    return ('random', seed, request, source, host, checks, kwargs, passing)


class RecordedGenerate(FakeGenerate):
    """The recorded u05 loop (tests/fixtures/review_loop) with random follow-ups."""

    def __init__(self, seed, source, texts, passing, recorded):
        super().__init__(seed, source, texts, passing)
        self.recorded = recorded

    def answer(self, step):
        if step == 'extract':
            self.n = len(self.recorded['requirements'])
            return {'requirements': copy.deepcopy(self.recorded['requirements'])}
        if step == 'trace' and self.rng.random() < 0.7:
            return copy.deepcopy(self.recorded['trace'])
        if step == 'judge' and self.rng.random() < 0.5:
            return {'verdicts': [{**v, 'code_meets_request': self.rng.random() < 0.5} for v in self.recorded['judge']]}
        return super().answer(step)


def run_reviews(cases, texts, recorded):
    out = []
    for kind, seed, request, source, host, checks, kwargs, passing in cases:
        fake = (RecordedGenerate(seed, source, texts, passing, recorded) if kind == 'recorded'
                else FakeGenerate(seed, source, texts, passing))
        result = run_async(v2.run_review_v2, fake, request, 'rust', 'development', source, host, checks, **kwargs)
        out.append((result, fake.calls))
    return out


# ---------------------------------------------------------------------------------------------
# 5. ollama_generate

def timeout_view(value):
    return ('int', value) if isinstance(value, int) else ('float', value)


class FakeChat:
    def __init__(self, seed, schema):
        self.rng, self.schema, self.calls = random.Random(seed), schema, []

    async def __call__(self, model, messages, tools, timeout, port=11434, *, format_schema=None, think=False, num_predict=None):
        self.calls.append((model, json.dumps(messages), tools, timeout_view(timeout), port, format_schema is self.schema,
                           think, num_predict))
        rng = self.rng
        roll = rng.random()
        if roll < 0.1:
            raise TimeoutError(rng.choice(['', 'local_model_timeout']))
        if roll < 0.18:
            raise ValueError(rng.choice(['model_output_too_large', 'local_model_unavailable']))
        if roll < 0.2:
            raise KeyError('x')
        reply = {'tool_calls': []}
        choice = rng.random()
        if choice < 0.15:
            reply['done_reason'] = 'length'
        elif choice < 0.9:
            reply['done_reason'] = rng.choice(['stop', None])
        content = rng.random()
        if content < 0.1:
            reply['content'] = 'not json'
        elif content < 0.15:
            reply['content'] = None
        elif content < 0.18:
            pass
        elif content < 0.3:
            reply['content'] = json.dumps({'unexpected': True})
        else:
            reply['content'] = json.dumps(generate(rng, self.schema))
        return reply, {'eval_count': rng.randint(0, 100), 'thinking': 'x'}


def generate_cases(n, rng):
    schemas = [getattr(v2, name) for name in SCHEMA_NAMES] + [acc.SPEC_SCHEMA]
    for _ in range(n):
        schema_index = rng.randrange(len(schemas))
        yield {'seed': rng.randrange(1 << 30), 'schema_index': schema_index,
               'think_limit': rng.choice([300, 5, 0.5]), 'port': rng.choice([11434, 1]),
               'validator': rng.choice(['schema', 'schema', 'identity', 'keyerror']),
               'timeout': rng.choice([900, 5, 361, 360, 900.5, 0]), 'thinking': rng.choice([True, False, 1, 0]),
               'step': rng.choice(['extract', 'trace', 'check', 'judge', 'acceptance', 'bogus'])}


def run_generates(cases):
    schemas = [getattr(v2, name) for name in SCHEMA_NAMES] + [acc.SPEC_SCHEMA]
    out = []
    for case in cases:
        schema = schemas[case['schema_index']]
        chat = FakeChat(case['seed'], schema)
        generate_fn = v2.ollama_generate('m', think_limit=case['think_limit'], port=case['port'], chat=chat)
        if case['validator'] == 'schema':
            validator = v2.validator_for(schema)
        elif case['validator'] == 'identity':
            validator = lambda value: value  # noqa: E731
        else:
            def validator(value):
                raise KeyError('validator')
        result = run_async(generate_fn, [{'role': 'user', 'content': 'x'}], schema, validator, case['timeout'],
                           case['thinking'], case['step'])
        if result[0] == 'ok':
            value, metrics = result[1]
            result = ('ok', (value, metrics))
        out.append((result, chat.calls))
    return out


def calls_match(a, b):
    """Call logs equal, except the fallback timeout (budget minus measured elapsed time, which
    depends on machine load) within 30 s."""
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x[:3] != y[:3] or x[4:] != y[4:]:
            return False
        (kx, vx), (ky, vy) = x[3], y[3]
        if kx != ky or (kx == 'int' and vx != vy) or (kx == 'float' and abs(vx - vy) > 30.0):
            return False
    return True


# ---------------------------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check-cases', type=int, default=20000)
    parser.add_argument('--reviews', type=int, default=1500)
    parser.add_argument('--generates', type=int, default=1500)
    parser.add_argument('--corpus-limit', type=int, default=0)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    differences = [('constants', key) for key in constants_differ()]

    checks = list(check_cases(args.check_cases, rng))
    python_checks = [outcome(v2._check, copy.deepcopy(value), schema) for value, schema in checks]
    rust_checks = [rust_check_outcome(copy.deepcopy(value), schema) for value, schema in checks]
    for (value, schema), p, r in zip(checks, python_checks, rust_checks):
        if not (p[0] == r[0] and (same_value(p[1], r[1]) if p[0] == 'ok' else p == r)):
            differences.append(('_check', repr(value)[:200], repr(schema)[:80], p if p[0] != 'ok' else 'ok', r if r[0] != 'ok' else 'ok'))
    valid = sum(1 for p in python_checks if p[0] == 'ok')

    texts = regex_diff.corpus(args.corpus_limit)
    corpus = list(corpus_cases(texts, rng))
    recorded = json.loads((ROOT / 'tests' / 'fixtures' / 'review_loop' / 'u05-step17-review.json').read_text())
    reviews = [review_case(rng, texts, recorded) for _ in range(args.reviews)]
    generates = list(generate_cases(args.generates, rng))

    python_corpus = [outcome(getattr(v2, name), *copy.deepcopy(a), **copy.deepcopy(k)) for name, a, k in corpus]
    python_reviews = run_reviews(reviews, texts, recorded)
    python_generates = run_generates(generates)

    shim.install(['developer_review_v2'])
    rust_corpus = [outcome(getattr(v2, name), *copy.deepcopy(a), **copy.deepcopy(k)) for name, a, k in corpus]
    rust_reviews = run_reviews(reviews, texts, recorded)
    rust_generates = run_generates(generates)

    for (name, a, k), p, r in zip(corpus, python_corpus, rust_corpus):
        if p != r:
            differences.append((name, repr(a)[:300], repr(p)[:300], repr(r)[:300]))
    review_outcomes = {}
    for case, (p, pcalls), (r, rcalls) in zip(reviews, python_reviews, rust_reviews):
        key = (f"finish={p[1]['finish']}" + (' judged' if p[1]['judge'] else '')) if p[0] == 'ok' else p[1]
        review_outcomes[key] = review_outcomes.get(key, 0) + 1
        if p != r or pcalls != rcalls:
            differences.append(('run_review_v2', case[:2], repr(p)[:400], repr(r)[:400], len(pcalls), len(rcalls)))
    generate_outcomes = {}
    for case, (p, pcalls), (r, rcalls) in zip(generates, python_generates, rust_generates):
        key = p[0] if p[0] == 'ok' else p[1] + ':' + p[2]
        generate_outcomes[key] = generate_outcomes.get(key, 0) + 1
        if p != r or not calls_match(pcalls, rcalls):
            differences.append(('ollama_generate', case, repr(p)[:300], repr(r)[:300], pcalls, rcalls))
    for item in differences[:20]:
        print('DIFF', repr(item)[:1500])
    names = {}
    for name, _, _ in corpus:
        names[name] = names.get(name, 0) + 1
    print(f'_check: {len(checks)} values ({valid} valid); corpus: {len(texts)} texts, {len(corpus)} calls {names}')
    print(f'run_review_v2: {len(reviews)} scripted reviews {review_outcomes}, '
          f'{sum(len(c) for _, c in python_reviews)} generate calls')
    print(f'ollama_generate: {len(generates)} scripted generations {generate_outcomes}')
    print(f'{len(differences)} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
