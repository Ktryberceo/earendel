# DEFECT: only keys containing '.' or '[' are bracketed; empty keys and keys with ] " \ = are written bare.
"""Print every leaf of a JSON document as path=value, sorted by path."""
import json
import sys

SPECIAL = set('.[')


def key_part(key, first):
    """Path segment for an object key: bare with a dot, or bracketed as a JSON string."""
    if any(ch in SPECIAL for ch in key):
        return '[' + json.dumps(key, ensure_ascii=False) + ']'
    return key if first else '.' + key


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def leaves(document):
    """(path, encoded value) pairs for every leaf, iteratively (no recursion limit)."""
    out = []
    stack = [('', document)]
    while stack:
        path, value = stack.pop()
        if isinstance(value, dict) and value:
            for key, child in value.items():
                stack.append((path + key_part(key, path == ''), child))
        elif isinstance(value, list) and value:
            for index, child in enumerate(value):
                stack.append((f'{path}[{index}]', child))
        else:
            out.append((path, encode(value)))
    out.sort(key=lambda pair: pair[0])
    return out


def main(argv):
    if len(argv) != 2:
        print('usage: python flatten.py <file.json>', file=sys.stderr)
        return 1
    try:
        with open(argv[1], encoding='utf-8') as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        print(f'error: cannot read {argv[1]}: {error}', file=sys.stderr)
        return 1
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        print(f'error: invalid JSON: {error}', file=sys.stderr)
        return 1
    sys.stdout.write(''.join(f'{path}={value}\n' for path, value in leaves(document)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
