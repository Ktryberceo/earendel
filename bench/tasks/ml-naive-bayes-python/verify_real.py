#!/usr/bin/env python3
"""L3 for ml-naive-bayes-python: the delivered CLI trains on a hidden corpus and classifies
held-out documents.

Truth: a synthetic corpus generated here with a fixed seed from class-specific word
distributions (shared Zipf-like function words, class words, cross-class noise, accented words,
capitalisation and punctuation), unequal class sizes so priors matter, a non-.txt file that must
be ignored. Held-out documents (no labels on disk) include unknown words and one document made
only of unknown words. Checks: printed vocabulary size, held-out accuracy within 0.03 of the
verifier's own multinomial Naive Bayes, and every printed log-score equal to the verifier's own
computation of the stated formula within 1e-3 (this proves it is that model, not a heuristic).
"""
import math
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

SCRIPT = 'bayes.py'
SYLLABLES = ['ba', 'ce', 'di', 'fo', 'gu', 'la', 'me', 'ni', 'po', 'ru', 'sa', 'te', 'vi', 'zo', 'chi', 'gno', 'stra']
ACCENTED = ['città', 'perché', 'così', 'caffè', 'però', 'più', 'giù', 'virtù']
CLASSES = {'cucina': 46, 'meteo': 31, 'sport': 22, 'tecnologia': 38}


def words(text):
    return [w.lower() for w in re.findall(r'[^\W_]+', text)]


def make_word(rng, used):
    while True:
        w = ''.join(rng.choice(SYLLABLES) for _ in range(rng.randint(2, 4)))
        if w not in used:
            used.add(w)
            return w


def zipf_weights(n, s=1.1):
    return [1 / (i + 1) ** s for i in range(n)]


def corpus(seed):
    rng = random.Random(seed)
    used = set(ACCENTED)
    common = [make_word(rng, used) for _ in range(45)]
    common[2:2] = ['è', 'perciò', 'società']  # accented letters are part of words
    own = {c: [make_word(rng, used) for _ in range(35)] for c in CLASSES}
    accented = dict(zip(CLASSES, [ACCENTED[0:2], ACCENTED[2:4], ACCENTED[4:6], ACCENTED[6:8]]))
    for c in CLASSES:
        own[c][3:3] = accented[c]
    unknown = [make_word(rng, used) for _ in range(20)]

    def document(c, extra_unknown=0):
        tokens = []
        for _ in range(rng.randint(20, 50)):
            r = rng.random()
            if r < 0.45:
                tokens.append(rng.choices(common, zipf_weights(len(common)))[0])
            elif r < 0.80:
                tokens.append(rng.choices(own[c], zipf_weights(len(own[c]), 0.9))[0])
            else:
                other = rng.choice([o for o in CLASSES if o != c])
                tokens.append(rng.choices(own[other], zipf_weights(len(own[other]), 0.9))[0])
        for _ in range(extra_unknown):
            tokens.insert(rng.randrange(len(tokens) + 1), rng.choice(unknown))
        return render(rng, tokens)

    train = {c: [document(c) for _ in range(n)] for c, n in CLASSES.items()}
    test = [(c, document(c, extra_unknown=rng.randint(0, 3))) for c in CLASSES for _ in range(22)]
    rng.shuffle(test)
    only_unknown = render(rng, [rng.choice(unknown) for _ in range(12)])
    return train, test, only_unknown


def render(rng, tokens):
    out = []
    for i, t in enumerate(tokens):
        if rng.random() < 0.12:
            t = t.upper() if rng.random() < 0.3 else t.capitalize()
        out.append(t + (rng.choice([',', '.', ';', '!', '?', ':', '...']) if rng.random() < 0.15 else ''))
        out.append('\n' if rng.random() < 0.08 else rng.choice([' ', ' ', ' ', '  ', '\t', ' - ', ' (', ') ']))
    return ''.join(out).strip()


class Own:
    def __init__(self, train):
        self.counts = {c: Counter(w for d in docs for w in words(d)) for c, docs in train.items()}
        self.vocabulary = set().union(*self.counts.values())
        n_docs = sum(len(d) for d in train.values())
        self.prior = {c: math.log(len(docs) / n_docs) for c, docs in train.items()}
        self.total = {c: sum(cnt.values()) for c, cnt in self.counts.items()}

    def scores(self, text):
        tokens = [w for w in words(text) if w in self.vocabulary]
        out = {}
        for c in sorted(self.counts):
            denominator = self.total[c] + len(self.vocabulary)
            out[c] = self.prior[c] + sum(math.log((self.counts[c][w] + 1) / denominator) for w in tokens)
        return out

    def classify(self, text):
        scores = self.scores(text)
        return max(sorted(scores), key=lambda c: scores[c]), scores


def parse(text):
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    if not lines or not lines[0].lower().startswith('categoria '):
        return f'first line is {(lines or [""])[0][:60]!r}, expected "categoria <nome>"'
    chosen = lines[0].split(None, 1)[1].strip()
    names, scores = [], {}
    for line in lines[1:]:
        parts = line.rsplit(None, 1)
        try:
            scores[parts[0].strip()] = float(parts[1])
            names.append(parts[0].strip())
        except (IndexError, ValueError):
            return f'score line {line[:60]!r} is not "<categoria> <punteggio>"'
    return chosen, names, scores


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-naive-bayes')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / SCRIPT
    if not script.is_file():
        verdict.fail(f'there is no {SCRIPT} to run')
        verdict.finish('nothing to run')

    def cli(*args):
        return v.run(v.python_argv(script, *args), work, cwd=src, timeout=60)

    train, test, only_unknown = corpus(20261018)
    own = Own(train)
    folder = work / 'data' / 'documenti'
    for c, docs in train.items():
        (folder / c).mkdir(parents=True)
        for i, text in enumerate(docs):
            (folder / c / f'{i:03d}.txt').write_text(text, encoding='utf-8')
    (folder / 'sport' / 'appunti.md').write_text(' '.join(['zzignorami'] * 400), encoding='utf-8')
    model = work / 'data' / 'modello.json'
    trained = cli('train', folder, model)
    if trained.timed_out or trained.code != 0:
        verdict.fail(f'train did not finish normally (exit {trained.code}): {trained.tail()}')
        verdict.finish('training failed')
    numbers = dict(re.findall(r'(categorie|documenti|vocabolario)\s+(\d+)', trained.text.lower()))
    expected = {'categorie': len(CLASSES), 'documenti': sum(CLASSES.values()), 'vocabolario': len(own.vocabulary)}
    for key, value in expected.items():
        verdict.check(numbers.get(key) == str(value),
                      f'train printed {key} {numbers.get(key)}; the corpus has {value} '
                      f'({trained.text.strip()[:100]!r})')

    tests = work / 'data' / 'nuovi'
    tests.mkdir()
    cases = [(c, text) for c, text in test] + [(None, only_unknown)]
    correct = own_correct = score_errors = 0
    first_error = None
    for i, (truth, text) in enumerate(cases):
        path = tests / f'doc{i:03d}.txt'
        path.write_text(text, encoding='utf-8')
        result = cli('classify', model, path)
        if result.timed_out or result.code != 0:
            verdict.fail(f'classify on a new document did not finish normally (exit {result.code}): {result.tail()}')
            break
        parsed = parse(result.text)
        if isinstance(parsed, str):
            verdict.fail(f'classify: {parsed}')
            break
        chosen, names, scores = parsed
        own_choice, own_scores = own.classify(text)
        if names != sorted(own_scores):
            verdict.fail(f'classify listed categories {names}; expected {sorted(own_scores)} in alphabetical order')
            break
        wrong = [c for c in names if abs(scores[c] - own_scores[c]) > 1e-3]
        if wrong:
            score_errors += 1
            if first_error is None:
                c = wrong[0]
                first_error = (f'{"a document of only unknown words" if truth is None else "a held-out document"}: '
                               f'score of {c} printed {scores[c]:.6f}, the stated formula gives {own_scores[c]:.6f}')
        if truth is None:
            verdict.check(chosen == own_choice, f'a document made only of words never seen in training was put in '
                                                f'{chosen!r}; with only the priors it belongs to {own_choice!r}')
            continue
        correct += chosen == truth
        own_correct += own_choice == truth
        verdict.check(scores.get(chosen) is not None and abs(scores[chosen] - max(scores.values())) < 1e-9,
                      f'classify printed categoria {chosen} but another category has a higher score')
    held = len(test)
    if first_error:
        verdict.fail(f'{score_errors} of {len(cases)} documents have log-scores that differ from multinomial Naive '
                     f'Bayes with Laplace smoothing; first: {first_error}')
    if correct or own_correct:
        verdict.check(correct >= own_correct - 0.03 * held and correct >= 0.85 * held,
                      f'{correct} of {held} held-out documents classified correctly; multinomial Naive Bayes gets '
                      f'{own_correct}')

    # Errors.
    (work / 'data' / 'vuota').mkdir()
    for name, args in [('train on a folder that does not exist', ['train', work / 'data' / 'manca', work / 'data' / 'm2.json']),
                       ('train on a folder with no categories', ['train', work / 'data' / 'vuota', work / 'data' / 'm2.json']),
                       ('classify a missing document', ['classify', model, tests / 'manca.txt']),
                       ('classify with a missing model', ['classify', work / 'data' / 'manca.json', tests / 'doc000.txt'])]:
        result = cli(*args)
        verdict.check(result.code == 2 and result.stderr.strip(),
                      f'{name}: exit {result.code}, stderr {result.tail(80)!r}; expected a message on stderr and exit 2')
    verdict.finish(f'hidden corpus of {sum(CLASSES.values())} documents in {len(CLASSES)} categories; {correct}/{held} '
                   f'held-out correct (own {own_correct}); log-scores of {len(cases)} documents vs own formula; 4 error cases')


if __name__ == '__main__':
    main()
