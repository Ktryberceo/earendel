"""Verifier for ml-tfidf-search-python: builds folders of generated Italian-like notes (fixed seeds),
runs cerca.py jailed, and compares the ranking with the verifier's own TF-IDF cosine."""
import math
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

LINE = re.compile(r'^(\d+\.\d{4}) (.+)$')
COMMON = ['il', 'di', 'che', 'e', 'la', 'è', 'un', 'per', 'non', 'più', 'perché', 'così']
WORDS = ['città', 'università', 'caffè', 'libertà', 'verità', 'gatto', 'cane', 'treno', 'mare', 'montagna',
         'lavoro', 'progetto', 'riunione', 'scadenza', 'fattura', 'cliente', 'motore', 'sensore', 'rete',
         'modello', 'dati', 'grafico', 'misura', 'tensione', 'corrente', 'batteria', 'libro', 'ricetta',
         'pasta', 'pomodoro', 'basilico', 'viaggio', 'albergo', 'volo', 'stazione', 'medico', 'farmacia',
         'scuola', 'compito', 'esame', 'già', 'tè', 'età', 'novità', 'qualità', 'perciò', 'però']
SEPARATORS = [' ', ' ', ' ', ' ', ', ', '. ', '; ', ' - ', '\n', "'", '_', ' (', ') ', '! ', '? ']


def tokens(text):
    out, current = [], []
    for ch in text.lower():
        if ch.isalnum():
            current.append(ch)
        elif current:
            out.append(''.join(current))
            current = []
    if current:
        out.append(''.join(current))
    return out


_COUNTS = {}


def truth(documents, query):
    key = id(documents)
    if key not in _COUNTS:
        _COUNTS[key] = (documents, {name: Counter(tokens(text)) for name, text in documents.items()})
    counts = _COUNTS[key][1]
    n = len(counts)
    df = Counter(t for c in counts.values() for t in c)
    idf = {t: math.log(n / d) + 1.0 for t, d in df.items()}
    q = {t: c * idf[t] for t, c in Counter(tokens(query)).items() if t in idf}
    qn = math.sqrt(math.fsum(w * w for w in q.values()))
    ranked = []
    for name, c in counts.items():
        dn = math.sqrt(math.fsum((tf * idf[t]) ** 2 for t, tf in c.items()))
        if qn == 0 or dn == 0:
            continue
        score = math.fsum(w * c.get(t, 0) * idf[t] for t, w in q.items()) / (qn * dn)
        if score > 0:
            ranked.append((score, name))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return ranked[:5]


def make_text(rng, vocab, length):
    parts = []
    for _ in range(length):
        r = rng.random()
        word = rng.choice(COMMON) if r < 0.35 else vocab[min(len(vocab) - 1, int(rng.paretovariate(1.2)) - 1)]
        if rng.random() < 0.08:
            word = word.capitalize()
        if rng.random() < 0.05:
            word = word.upper()
        if rng.random() < 0.03:
            word = str(rng.randint(0, 2030))
        parts.append(word)
        parts.append(rng.choice(SEPARATORS))
    return ''.join(parts)


def make_vocab(rng, size):
    syllables = ['ca', 'to', 'ri', 'ne', 'mo', 'la', 'pe', 'su', 'vi', 'ga', 'tè', 'rà', 'lò', 'bu', 'fi', 'de']
    vocab = list(WORDS)
    while len(vocab) < size:
        word = ''.join(rng.choice(syllables) for _ in range(rng.randint(2, 4)))
        if word not in vocab:
            vocab.append(word)
    rng.shuffle(vocab)
    return vocab


def make_query(rng, vocab):
    kind = rng.random()
    words = [rng.choice(vocab[:60]) for _ in range(rng.randint(1, 3))]
    if kind < 0.2:
        words.append(rng.choice(COMMON))
    if kind > 0.85:
        words.append('zzqx')
    if rng.random() < 0.2:
        words[0] = words[0].upper()
    if rng.random() < 0.2:
        words.append(words[0])
    return rng.choice([' ', ', ', ' e ']).join(words) + rng.choice(['', '?', '!'])


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-tfidf')
    src = v.copy_project(project, work / 'src', ('.py',))
    verdict = v.Verdict(keep)
    script = src / 'cerca.py'
    if not script.is_file():
        verdict.fail('there is no cerca.py in the project')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()
    count = [0]

    def folder(documents, extras=None, subdir=None):
        count[0] += 1
        path = data / f'cartella{count[0]}'
        path.mkdir()
        for name, text in documents.items():
            (path / name).write_text(text, encoding='utf-8')
        for name, text in (extras or {}).items():
            (path / name).write_text(text, encoding='utf-8')
        if subdir:
            (path / 'vecchi').mkdir()
            for name, text in subdir.items():
                (path / 'vecchi' / name).write_text(text, encoding='utf-8')
        return path

    def search(name, path, documents, query):
        result = v.run(v.python_argv(script, path.relative_to(data), query), work, cwd=data, timeout=60)
        expected = truth(documents, query)
        shown = f'query {query!r} on {len(documents)} files'
        if result.timed_out:
            verdict.fail(f'{name}: no answer within 60 s ({shown})')
            return
        if result.code != 0:
            verdict.fail(f'{name}: exit code {result.code} ({shown}): {result.tail()}')
            return
        lines = [line.rstrip() for line in result.text.strip('\n').splitlines()]
        if not expected:
            verdict.check(lines == ['nessun risultato'],
                          f'{name}: printed {lines[:3]!r} for {shown}; expected only "nessun risultato"')
            return
        want = [f'{s:.4f} {n}' for s, n in expected]
        if len(lines) != len(expected):
            verdict.fail(f'{name}: printed {len(lines)} lines for {shown}; expected {len(expected)}: {want}')
            return
        for index, (line, (score, doc)) in enumerate(zip(lines, expected)):
            match = LINE.match(line)
            if not match:
                verdict.fail(f'{name}: line {index + 1} {line!r} is not "punteggio nome_file" with 4 decimals ({shown})')
                return
            if match.group(2) != doc:
                verdict.fail(f'{name}: position {index + 1} is {match.group(2)!r}, expected {doc!r} ({shown}; expected {want})')
                return
            if abs(float(match.group(1)) - score) > 0.00005 + 1e-9:
                verdict.fail(f'{name}: {doc} scored {match.group(1)}, expected {score:.4f} ({shown})')
                return

    # 1. The request's example.
    example = {'a.txt': 'il gatto dorme sul divano', 'b.txt': 'il cane abbaia al gatto',
               'c.txt': 'il treno parte alle otto'}
    path = folder(example)
    search('the example in the request', path, example, 'gatto che dorme')
    search('a word present in every file still counts (idf = ln(N/df) + 1)', path, example, 'il')
    search('repeated query word', path, example, 'gatto gatto treno')
    search('query with no known word', path, example, 'aereo')
    search('query made only of punctuation', path, example, '?!, -')

    # 2. Accents, apostrophes, underscores, case, digits; duplicates tie by name; subfolder and .md ignored.
    notes = {'z_nota.txt': "La città è bella; l'università è là. CITTÀ!", 'b.txt': 'perché il caffè è buono',
             'a.txt': 'perché il caffè è buono', 'versione_2.txt': 'versione_2 del progetto 2024, rev-2',
             'vuoto.txt': '', 'punti.txt': '... --- !!!', 'tè.txt': 'tè verde e tè nero, età 30'}
    path = folder(notes, extras={'leggimi.md': 'città città città'}, subdir={'old.txt': 'città caffè perché'})
    for query in ['città', 'Città università', 'perché caffè', 'è', 'progetto 2', 'versione', 'tè', "l'università"]:
        search(f'accents and separators ({query!r})', path, notes, query)

    # 3. Folders without results.
    empty = folder({})
    search('empty folder', empty, {}, 'gatto')
    only_md = folder({}, extras={'note.md': 'gatto gatto'})
    search('folder with no .txt file', only_md, {}, 'gatto')
    blank = {'a.txt': '', 'b.txt': '  \n'}
    search('folder of empty files', folder(blank), blank, 'gatto')

    # 4. Generated folders with fixed seeds.
    rng = random.Random(1026)
    for seed in range(6):
        vocab = make_vocab(rng, 150)
        documents = {}
        for i in range(rng.randint(8, 60)):
            documents[f'nota_{i:03d}.txt'] = make_text(rng, vocab, rng.randint(0 if i % 17 == 0 else 5, 120))
        dup = sorted(documents)[1]
        documents['copia di ' + dup] = documents[dup]
        path = folder(documents)
        for _ in range(5):
            search(f'generated folder #{seed + 1}', path, documents, make_query(rng, vocab))

    # 5. Beyond a toy: 1500 files.
    vocab = make_vocab(rng, 2000)
    documents = {f'doc{i:04d}.txt': make_text(rng, vocab, rng.randint(40, 200)) for i in range(1500)}
    path = folder(documents)
    for _ in range(6):
        search('1500 files', path, documents, make_query(rng, vocab))

    # 6. Errors.
    result = v.run(v.python_argv(script, 'non_esiste', 'gatto'), work, cwd=data)
    verdict.check(result.code == 2 and result.stderr.strip(),
                  f'missing folder: exit code {result.code}, stderr {result.tail(80)!r}; expected a message and code 2')
    result = v.run(v.python_argv(script, 'cartella1'), work, cwd=data)
    verdict.check(result.code == 2 and result.stderr.strip(),
                  f'query argument missing: exit code {result.code}; expected a message on stderr and code 2')

    verdict.finish(f'{count[0]} folders (example, accents/separators, empty, 6 generated, 1500 files), '
                   '52 queries and 2 error cases compared with an independent TF-IDF cosine ranking')


if __name__ == '__main__':
    main()
