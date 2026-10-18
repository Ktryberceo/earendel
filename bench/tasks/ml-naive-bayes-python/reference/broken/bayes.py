# Deliberately broken: Laplace smoothing denominator forgets the vocabulary size (total + 1 instead of total + |V|).
"""Multinomial Naive Bayes text classifier with Laplace smoothing, standard library only."""
import json
import math
import sys
from collections import Counter
from pathlib import Path


class UserError(Exception):
    pass


def words(text):
    token, out = [], []
    for ch in text:
        if ch.isalnum():
            token.append(ch)
        elif token:
            out.append(''.join(token).lower())
            token = []
    if token:
        out.append(''.join(token).lower())
    return out


def read(path):
    try:
        return Path(path).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as error:
        raise UserError(f'cannot read {path}: {error}')


def train(folder, model_path):
    root = Path(folder)
    if not root.is_dir():
        raise UserError(f'{folder} is not a directory')
    docs, counts, totals = {}, {}, {}
    for sub in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith('.')):
        files = sorted(f for f in sub.iterdir() if f.is_file() and f.suffix == '.txt')
        if not files:
            continue
        counter = Counter()
        for f in files:
            counter.update(words(read(f)))
        docs[sub.name], counts[sub.name], totals[sub.name] = len(files), counter, sum(counter.values())
    if not docs:
        raise UserError(f'{folder} has no category with .txt files')
    vocabulary = sorted(set().union(*counts.values()))
    n_docs = sum(docs.values())
    model = {'categories': {}, 'vocabulary_size': len(vocabulary)}
    for c in docs:
        denominator = totals[c] + 1
        model['categories'][c] = {
            'log_prior': math.log(docs[c] / n_docs),
            'log_unseen': math.log(1 / denominator),
            'log_likelihood': {w: math.log((counts[c][w] + 1) / denominator) for w in vocabulary},
        }
    try:
        Path(model_path).write_text(json.dumps(model), encoding='utf-8')
    except OSError as error:
        raise UserError(f'cannot write {model_path}: {error}')
    print(f'categorie {len(docs)} documenti {n_docs} vocabolario {len(vocabulary)}')


def classify(model_path, document):
    try:
        model = json.loads(read(model_path))
        categories = model['categories']
    except (ValueError, KeyError, TypeError):
        raise UserError(f'{model_path} is not a model file')
    tokens = words(read(document))
    scores = {}
    for c in sorted(categories):
        table = categories[c]['log_likelihood']
        scores[c] = categories[c]['log_prior'] + sum(table[w] for w in tokens if w in table)
    best = max(sorted(scores), key=lambda c: scores[c])
    lines = [f'categoria {best}'] + [f'{c} {scores[c]:.6f}' for c in sorted(scores)]
    print('\n'.join(lines))


def main(argv):
    try:
        if len(argv) == 3 and argv[0] == 'train':
            train(argv[1], argv[2])
        elif len(argv) == 3 and argv[0] == 'classify':
            classify(argv[1], argv[2])
        else:
            raise UserError('usage: bayes.py train <folder> <model.json> | bayes.py classify <model.json> <file.txt>')
    except UserError as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
