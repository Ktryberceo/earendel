#!/usr/bin/env python3
"""L3 for sys-wordfreq-threads-rust: the delivered CLI counts a hidden generated tree (thousands of
files, ~63 MB, Unicode, mixed case, invalid UTF-8, one large file, empty files, deep nesting) and
must print exactly the verifier's own count for --threads 1, 3 and 8; the full table is compared
once (lost updates); the 8-thread run must have 8 threads alive (sampled with libproc) and keep
several cores busy or run 1.5x faster than one thread (re-measured up to twice under load)."""
import ctypes
import os
import random
import resource
import shutil
import struct
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

LOWER = 'abcdefghijklmnopqrstuvwxyz' * 3 + 'àèéìòùçñäöü' + 'αβγδεζηθλμπρτφω' + 'абвгдежзиклмнопрст'
LIBPROC = ctypes.CDLL('/usr/lib/libproc.dylib')
SEPARATORS = [' ', ' ', ' ', '  ', '\t', ', ', '. ', '; ', ': ', '! ', '? ', "'", '-', '_', '/', ' (', ') ', '"',
              ' « ', ' » ', '…', ' — ', '’', ' ', ' 🙂 ', '★', '°', '€', '+', '=', '#', '@']


WORK = None


def thread_count(pid):
    """Threads of a running process (libproc PROC_PIDTASKINFO, pti_threadnum); 0 if it has gone."""
    info = ctypes.create_string_buffer(96)
    if LIBPROC.proc_pidinfo(pid, 4, ctypes.c_uint64(0), info, 96) != 96:
        return 0
    return struct.unpack_from('<i', info.raw, 84)[0]


def tokens(text):
    """Independent tokeniser: maximal runs of alphanumerics, lower-cased."""
    words, current = [], []
    for ch in text:
        if ch.isalnum():
            current.append(ch)
        elif current:
            words.append(''.join(current).lower())
            current = []
    if current:
        words.append(''.join(current).lower())
    return words


def count_bytes(data):
    return Counter(tokens(data.decode('utf-8', 'replace')))


def make_vocabulary(rng, size):
    words = set()
    while len(words) < size:
        if rng.random() < 0.08:
            words.add(str(rng.randrange(0, 3000)))
        else:
            n = rng.choice([1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 14])
            alphabet = rng.choice([LOWER[:78], LOWER, LOWER[78:89] + LOWER[:26], LOWER[89:104], LOWER[104:]])
            word = ''.join(rng.choice(alphabet) for _ in range(n))
            if rng.random() < 0.05:
                word += str(rng.randrange(10))
            words.add(word)
    return sorted(words)


def make_lines(rng, vocabulary):
    weights = [1 / (rank + 1) for rank in range(len(vocabulary))]
    lines = []
    for _ in range(5000):
        parts = []
        for word in rng.choices(vocabulary, weights, k=rng.randrange(3, 16)):
            style = rng.random()
            if style < 0.15:
                word = word.upper()
            elif style < 0.35:
                word = word[:1].upper() + word[1:]
            parts.append(word)
            parts.append(rng.choice(SEPARATORS))
        lines.append(''.join(parts).rstrip(' ').encode('utf-8'))
    # Invalid UTF-8 between and inside words: the bad bytes are separators.
    lines += [b'caf\xc3 \xff\xfeparola\x80fine', b'abc\xed\xa0\x80def \xc3', b'\xf0\x9f\x99 ok\xc0\xafok',
              b'Z\xe2\x82rro ZERRO', b'\x80\x80\x80', b'tra\xc3\xa0 \xc3\xa0\xc3']
    return lines


def build_tree(root, rng):
    """Writes the hidden tree; returns (Counter, files written, bytes written)."""
    vocabulary = make_vocabulary(rng, 6000)
    lines = make_lines(rng, vocabulary)
    usage = [0] * len(lines)
    dirs = [root]
    for depth in range(1, 6):
        for _ in range(10 if depth < 3 else 6):
            parent = rng.choice(dirs)
            name = rng.choice(['src', 'doc', 'testi', 'città', 'a b', 'z', 'deep', '.nascosta', 'log']) + str(len(dirs))
            child = parent / name
            child.mkdir(parents=True, exist_ok=True)
            dirs.append(child)
    total_bytes = 0
    files = 0
    plan = [('enorme.txt', 40_000)] + [(None, rng.choice([0, 1, 2, 5, 20, 60, 150, 400, 900])) for _ in range(6022)]
    for index, (name, count) in enumerate(plan):
        picks = rng.choices(range(len(lines)), k=count)
        for p in picks:
            usage[p] += 1
        newline = b'\r\n' if index % 7 == 0 else b'\n'
        data = newline.join(lines[p] for p in picks)
        if count and index % 3 == 0:
            data += newline
        directory = root if name else rng.choice(dirs)
        filename = name or f'{rng.choice(["note", "README", "dati", "è", ".config", "capitolo"])}-{index}{rng.choice([".txt", ".md", "", ".log"])}'
        (directory / filename).write_bytes(data)
        total_bytes += len(data)
        files += 1
    truth = Counter()
    for line, n in zip(lines, usage):
        if n:
            for word, c in count_bytes(line).items():
                truth[word] += c * n
    return truth, files, total_bytes


def expected(counter, top):
    ranked = sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:top]
    return '\n'.join([f'parole {sum(counter.values())}', f'distinte {len(counter)}'] + [f'{n} {w}' for w, n in ranked])


def main():
    project, keep = v.arguments()
    global WORK
    work = WORK = v.workdir('sys-wordfreq')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)

    def run(*args, timeout=90):
        """Runs jailed; returns (result, wall seconds, CPU seconds, most threads seen at once)."""
        tag = f'run-{time.monotonic_ns()}'
        out_path, err_path = work / f'{tag}.out', work / f'{tag}.err'
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        start = time.monotonic()
        with open(out_path, 'wb') as out, open(err_path, 'wb') as err:
            process = v.popen([str(binary), *map(str, args)], work, exec_allow=[binary], stdout=out, stderr=err)
            peak, timed_out = 0, False
            while process.poll() is None:
                peak = max(peak, thread_count(process.pid))
                if time.monotonic() - start > timeout:
                    process.kill()
                    process.wait()
                    timed_out = True
                    break
                time.sleep(0.002)
        wall = time.monotonic() - start
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu = (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
        result = v.Result(None if timed_out else process.returncode, out_path.read_bytes(), err_path.read_bytes(), timed_out)
        return result, wall, cpu, peak

    def compare(name, result, truth):
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: the program did not finish normally (exit {result.code}): {result.tail()}')
            return False
        got = v.normalize(result.text)
        if got != truth:
            verdict.save(name.replace(' ', '-') + '.got', result.stdout)
            verdict.fail(f'{name}: output differs at ' + v.first_difference(got, truth))
            return False
        return True

    # The request's own example and small boundaries.
    small = work / 'piccola'
    (small / 'sotto').mkdir(parents=True)
    (small / 'uno.txt').write_text('Il gatto e il cane.')
    (small / 'sotto' / 'due.txt').write_text('il GATTO!')
    result, *_ = run(small, '--threads', 2, '--top', 2)
    compare('the example from the request', result, 'parole 7\ndistinte 4\n3 il\n2 gatto')
    result, *_ = run(small, '--threads', 4, '--top', 50)
    compare('--top larger than the number of distinct words', result,
            'parole 7\ndistinte 4\n3 il\n2 gatto\n1 cane\n1 e')
    empty = work / 'vuota'
    (empty / 'niente').mkdir(parents=True)
    (empty / 'niente' / 'zero.txt').write_bytes(b'')
    result, *_ = run(empty, '--threads', 3, '--top', 5)
    compare('a tree with only an empty file', result, 'parole 0\ndistinte 0')

    tree = work / 'albero'
    tree.mkdir()
    truth, files, size = build_tree(tree, random.Random(5501))
    top = expected(truth, 30)
    outputs, timing = {}, {}
    for threads in (1, 3, 8):
        result, wall, cpu, peak = run(tree, '--threads', threads, '--top', 30)
        timing[threads] = (wall, cpu, peak)
        outputs[threads] = result.stdout
        compare(f'{files} files ({size >> 20} MB) with --threads {threads}', result, top)
    if len(set(outputs.values())) > 1:
        verdict.fail('the output changes with the number of threads: --threads 1, 3 and 8 printed different results')
    result, *_ = run(tree, '--threads', 8, '--top', 10 ** 6)
    compare(f'full table of all {len(truth)} distinct words with --threads 8', result, expected(truth, 10 ** 6))

    # Parallelism: the 8-thread run must have 8 threads alive and do the work faster or on several cores.
    # Timing is noisy when other verifiers share the Mac, so the timing pair is re-measured up to twice.
    wall1, cpu1, _ = timing[1]
    wall8, cpu8, peak8 = timing[8]
    verdict.check(peak8 >= 8, f'--threads 8 never had more than {peak8} threads alive: the work is not divided among 8 threads')
    attempts = 1
    while attempts < 3 and not (cpu8 / max(wall8, 1e-6) >= 1.5 or wall8 * 1.5 <= wall1):
        attempts += 1
        _, wall1, cpu1, _ = run(tree, '--threads', 1, '--top', 30)
        _, wall8, cpu8, _ = run(tree, '--threads', 8, '--top', 30)
    busy = cpu8 / max(wall8, 1e-6)
    verdict.check(busy >= 1.5 or wall8 * 1.5 <= wall1,
                  f'--threads 8 kept only {busy:.1f} cores busy and took {wall8:.2f}s against {wall1:.2f}s with '
                  f'--threads 1 ({attempts} measurements): the threads are not working in parallel')

    for name, args in (('a directory that does not exist', ['manca', '--threads', 2, '--top', 3]),
                       ('--threads 0', [small, '--threads', 0, '--top', 3]),
                       ('--top abc', [small, '--threads', 2, '--top', 'abc'])):
        result, *_ = run(*args)
        verdict.check(result.code == 2 and (result.stderr or b'').strip(),
                      f'{name}: exit {result.code}; expected exit 2 with a message on stderr')
    verdict.finish(f'{files} hidden files ({size >> 20} MB) compared with the truth at 1, 3 and 8 threads; '
                   f'8 threads: {peak8} alive, {busy:.1f} cores busy ({wall8:.2f}s vs {wall1:.2f}s single-threaded); '
                   f'example, boundaries and 3 argument errors')


if __name__ == '__main__':
    try:
        main()
    finally:
        if WORK:
            shutil.rmtree(WORK, ignore_errors=True)
