# Defect: the token pattern only knows ASCII letters, so accented letters (città, è, perché) split or vanish.
"""Ricerca TF-IDF nei file .txt di una cartella: python cerca.py <cartella> "<query>" """
import math
import re
import sys
from collections import Counter
from pathlib import Path

TOKEN = re.compile(r'[a-z0-9]+')


def tokenize(text):
    return TOKEN.findall(text.lower())


def rank(documents, query, top=5):
    """documents: {nome: testo}. Restituisce [(punteggio, nome)] con punteggio > 0."""
    counts = {name: Counter(tokenize(text)) for name, text in documents.items()}
    n = len(counts)
    df = Counter()
    for c in counts.values():
        df.update(c.keys())
    idf = {t: math.log(n / d) + 1 for t, d in df.items()}
    q = {t: tf * idf[t] for t, tf in Counter(tokenize(query)).items() if t in idf}
    q_norm = math.sqrt(sum(w * w for w in q.values()))
    if q_norm == 0:
        return []
    scores = []
    for name, c in counts.items():
        vec = {t: tf * idf[t] for t, tf in c.items()}
        norm = math.sqrt(sum(w * w for w in vec.values()))
        if norm == 0:
            continue
        score = sum(w * vec.get(t, 0.0) for t, w in q.items()) / (q_norm * norm)
        if score > 0:
            scores.append((score, name))
    scores.sort(key=lambda item: (-item[0], item[1]))
    return scores[:top]


def main(argv):
    if len(argv) != 3:
        print('uso: python cerca.py <cartella> "<query>"', file=sys.stderr)
        return 2
    folder = Path(argv[1])
    if not folder.is_dir():
        print(f'errore: la cartella {argv[1]} non esiste', file=sys.stderr)
        return 2
    documents = {p.name: p.read_text(encoding='utf-8') for p in sorted(folder.iterdir())
                 if p.is_file() and p.suffix == '.txt'}
    results = rank(documents, argv[2])
    if not results:
        print('nessun risultato')
    for score, name in results:
        print(f'{score:.4f} {name}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
