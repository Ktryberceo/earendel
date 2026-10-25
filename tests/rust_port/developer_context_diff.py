"""Differential test of developer_context: Python vs Rust on generated inputs.

decode_context on ordinary inputs is json.loads, so the corpus holds tricky JSON (escapes,
surrogates, constants, trailing commas, truncations) and random mutations of valid JSON, as
str and as bytes in every encoding json.loads detects; results, exception types, messages and
positions must match. framed_context/decode_context run on random sources (Unicode, restricted
and alias paths) and on byte-level tampering of their frames; context_size on random shapes.

    python3 tests/rust_port/developer_context_diff.py [--cases N] [--seed S]

Exit 1 on any difference.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import shim  # noqa: E402
import developer_context as dc  # noqa: E402

JSON_TRICKS = ['null', '[1,true,"è"]', '{"x":1,"x":2}', 'NaN', '-Infinity', 'Infinity', '-Inf', '1e400', '-1e400',
               '-0', '0.0', '1E5', '1.5e-7', '123456789012345678901234567890', '1' * 4301, '01', '1.', '1e', '-',
               '[1,]', '{"a":1,}', '{"a" 1}', '{1:2}', '[1 2]', '"abc', '"a\x01"', '"\\q"', '"\\u12g4"', '"\\u12"',
               '"\\u123', '"\\u1234', '"\\ud800"', '"\\ud800\\u0041"', '"\\ud800\\udc00"', '"\\udc00\\ud800"',
               '"\\ud800\\uzzzz"', '"\\ud800\\"', '"\\', '"\\u', '[', '{', '', '  ', ' 1 x', '﻿1', '{"a":}',
               '[,]', '{"a":1,"b"', ' \t\n\r[ ] ', '{"\\u0000py":"float","repr":"nan"}', '{"\\ud800":1}',
               '"\\/\\b\\f\\n\\r\\t"', '[[[[[]]]]]', '[' * 50 + ']' * 50, '{"a":[1,{"b":null}],"c":"\U0001fa90"}',
               'true false', 'nul', 'tru', 'fals', '"\x7f\x80"', '[-0.0, 1.0, 1e16, 1e-5, 0.1]', '{"":""}',
               '[' * 10000, '{"a":' * 5000, '[' * 9000 + ']' * 9000]
MUTATE = '{}[]",:\\u0 1e-+.ntfNI\n\t\x01d8'


def outcome(fn, *args):
    try:
        return ('ok', repr(fn(*args)))
    except json.JSONDecodeError as error:
        return ('raise', 'JSONDecodeError', str(error), error.pos, error.doc)
    except Exception as error:  # noqa: BLE001 - the exception itself is the compared result
        return ('raise', type(error).__name__, str(error))


def random_value(rng, depth=0):
    roll = rng.random()
    if depth > 2 or roll < 0.4:
        return rng.choice([None, True, False, 0, -7, 2 ** 70, 0.5, -1e-9, 1e300, '', 'è', '🪐', 'a"b\\c\n',
                           '\x00', 'line sep'])
    if roll < 0.7:
        return [random_value(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    return {rng.choice(['a', 'b', 'é', 'source', '_x', '']): random_value(rng, depth + 1) for _ in range(rng.randint(0, 3))}


def mutated(rng, text):
    chars = list(text)
    for _ in range(rng.randint(1, 3)):
        action = rng.random()
        at = rng.randint(0, len(chars))
        if action < 0.3 and chars:
            del chars[min(at, len(chars) - 1)]
        elif action < 0.6:
            chars.insert(at, rng.choice(MUTATE))
        elif chars:
            chars[min(at, len(chars) - 1)] = rng.choice(MUTATE)
    return ''.join(chars)


def as_bytes(text):
    out = []
    for encoding in ('utf-8', 'utf-8-sig', 'utf-16', 'utf-16-le', 'utf-16-be', 'utf-32', 'utf-32-le', 'utf-32-be'):
        try:
            out.append(text.encode(encoding, 'surrogatepass'))
        except UnicodeError:
            pass
    return out


PATHS = ['a.py', 'src/café.py', 'café.py', 'A.py', 'a.py/b.py', 'tests/test_a.py', '../a.py', '/a.py', 'a\\b.py',
         'a:b.py', '.env', 'secrets.txt', 'build/a.py', 'x' * 241, 'foo.', 'id_rsa.pub', 'k.PEM', 'İ.py', 'ß.py',
         'SS.py', 'dir/sub/file.rs', 'node_modules/x.js', 'src//a.py', './a.py', 'a.key.txt',
         'secrets.', 'k.pem.', 'id_rsa.', 'x..pem']


def random_context(rng):
    source = {}
    for _ in range(rng.randint(0, 4)):
        source[rng.choice(PATHS)] = rng.choice(['', 'x', 'label = "🪐 è"\n', '\r\n\t"\\', 'EAR_CONTEXT/1\n{}\n'])
    hashes = {path: hashlib.sha256(text.encode()).hexdigest() for path, text in source.items()}
    if rng.random() < 0.1 and hashes:
        hashes[next(iter(hashes))] = '0' * 64
    context = {'request': rng.choice(['Conserva byte. 🪐', 'r']), 'source': source, 'source_sha256': hashes,
               'runtime': 'node', 'nested': random_value(rng)}
    if rng.random() < 0.1:
        context['nested'] = rng.choice([(1, 2), {1: 'coerced'}, float('inf'), '\ud800', b'x'])
    return context


def tampered(rng, framed):
    raw = bytearray(framed.encode())
    for _ in range(rng.randint(1, 2)):
        at = rng.randrange(len(raw))
        roll = rng.random()
        if roll < 0.4:
            raw[at] = rng.randrange(256)
        elif roll < 0.7:
            del raw[at]
        else:
            raw.insert(at, rng.choice(b'\n{}"0123456789:,'))
    return bytes(raw)


def cases(n, seed):
    rng = random.Random(seed)
    for text in JSON_TRICKS:
        yield 'decode_context', (text,)
        for raw in as_bytes(text):
            yield 'decode_context', (raw,)
    for value in (None, 1, [], {}, ('x',), bytearray(b'{"a":1}')):
        yield 'decode_context', (value,)
    for _ in range(n):
        base = json.dumps(random_value(rng), ensure_ascii=rng.random() < 0.5, separators=rng.choice([None, (',', ':')]))
        text = mutated(rng, base) if rng.random() < 0.7 else base
        yield 'decode_context', (text,)
        if rng.random() < 0.2:
            yield 'decode_context', (rng.choice(as_bytes(text) or [b'']),)
        context = random_context(rng)
        yield 'framed_context', (context,)
        try:
            framed = dc.framed_context(context)
        except ValueError:
            continue
        yield 'decode_context', (framed,)
        yield 'decode_context', (tampered(rng, framed),)
        messages = [{'role': 'system', 'content': 'system'}, {'role': 'user', 'content': framed}]
        if rng.random() < 0.3:
            messages[rng.randrange(2)] = rng.choice([{'role': 'tool', 'content': 'b'}, {'role': 'user', 'content': b'b'},
                                                     {'role': 'user', 'content': '\ud800'}, None])
        yield 'context_size', (messages,)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', type=int, default=3000)
    parser.add_argument('--seed', type=int, default=20261025)
    args = parser.parse_args()
    corpus = list(cases(args.cases, args.seed))
    python = [outcome(getattr(dc, name), *call) for name, call in corpus]
    shim.install(['developer_context'])
    rust = [outcome(getattr(dc, name), *call) for name, call in corpus]
    differences = [(name, call, p, r) for (name, call), p, r in zip(corpus, python, rust) if p != r]
    for name, call, p, r in differences[:20]:
        print(f'DIFF {name}{call!r:.200}\n  python {p!r:.300}\n  rust   {r!r:.300}')
    counts = {name: sum(1 for n, _ in corpus if n == name) for name in dc_names(corpus)}
    print(f'{len(corpus)} cases {counts}, {len(differences)} differences')
    return 1 if differences else 0


def dc_names(corpus):
    return sorted({name for name, _ in corpus})


if __name__ == '__main__':
    sys.exit(main())
