"""sys-wc-rust: build main.rs and count files the verifier generates, like wc.

Truth: the verifier's own counting (lines = b'\\n' bytes, words = maximal runs of bytes outside
space, \\t, \\n, \\r, 0x0B, 0x0C, bytes = size); all three cross-checked against `LC_ALL=C /usr/bin/wc` on the
same files before any model code runs.
"""
import random
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

WORD = re.compile(rb'[^ \t\n\r\x0b\x0c]+')


def counts(data):
    return data.count(b'\n'), len(WORD.findall(data)), len(data)


def line(c, columns, name=None):
    text = ''.join(f'{value:>8}' for value, on in zip(c, columns) if on)
    return text + (f' {name}' if name is not None else '')


def columns_for(flags):
    letters = ''.join(f.lstrip('-') for f in flags)
    chosen = ('l' in letters, 'w' in letters, 'c' in letters)
    return chosen if any(chosen) else (True, True, True)


def random_content(rng, size):
    alphabet = [b' ', b'\t', b'\n', b'\r', b'\x0b', b'\x0c', b'\n', b'  ']
    out = bytearray()
    while len(out) < size:
        roll = rng.random()
        if roll < 0.55:
            out += bytes(rng.choice(b'abcdefghijklmnopqrstuvwxyz0123456789.,;-') for _ in range(rng.randint(1, 9)))
        elif roll < 0.62:
            out += bytes(rng.randrange(128, 256) for _ in range(rng.randint(1, 4)))
        elif roll < 0.66:
            out += bytes(rng.choice([0, 1, 7, 0x1b, 0x7f]) for _ in range(rng.randint(1, 3)))
        else:
            out += rng.choice(alphabet)
    return bytes(out[:size])


def main():
    project, keep = v.arguments()
    work = v.workdir('sys-wc-rust')
    src = v.copy_project(project, work / 'src', ('.rs',))
    verdict = v.Verdict(keep)
    if not (src / 'main.rs').is_file():
        verdict.fail('there is no main.rs in the delivered project')
        verdict.finish('nothing to build')

    # All files are written and cross-checked with the system wc before model code runs.
    files_dir = work / 'files'
    (files_dir / 'sub').mkdir(parents=True)
    contents = {'a.txt': b'ciao mondo\nsecondo rigo\n', 'b.txt': b'', 'vt.txt': b'uno\x0bdue\x0btre\nquattro'}
    rng = random.Random(1964)
    for index in range(16):
        size = rng.choice([1, 2, 10, 100, 1000, 5000, 20000, 65535, 65536, 65537, 100000])
        data = random_content(rng, size)
        if index % 3 == 0:
            data = data.rstrip(b'\n') + b'x'
        contents[f'f{index:02d}.dat'] = data
    contents['sub/dati 3.bin'] = bytes(rng.randrange(256) for _ in range(30000))
    contents['spazi.txt'] = b' \t\r\n\x0b\x0c' * 50
    contents['grande.txt'] = random_content(random.Random(5), 6_000_000)
    for name, data in contents.items():
        (files_dir / name).write_bytes(data)
    for name, data in contents.items():
        system = subprocess.run(['/usr/bin/wc', '-l', '-w', '-c', name], cwd=files_dir, capture_output=True,
                                env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'}, check=True).stdout.split()
        mine = counts(data)
        if tuple(int(x) for x in system[:3]) != mine:
            print(f'ERROR: verifier truth disagrees with /usr/bin/wc on {name}: {system[:3]} vs {mine}')
            sys.exit(3)

    binary = v.build_rust(src, work, verdict)
    runs = [0]

    def run(args, stdin=None):
        runs[0] += 1
        return v.run([str(binary), *args], work, cwd=files_dir, stdin=stdin, exec_allow=[binary], timeout=30)

    def expect(args, expected, code=0, stdin=None, stderr_has=()):
        result = run(args, stdin)
        label = 'app ' + ' '.join(args) + (' < stdin' if stdin is not None else '')
        if result.timed_out:
            verdict.fail(f'`{label}` did not finish within 30 s')
            return False
        got = v.normalize(result.text)
        ok = verdict.check(got == v.normalize(expected),
                           f'`{label}` printed a different table: {v.first_difference(got, v.normalize(expected))}')
        ok = verdict.check(result.code == code, f'`{label}` exited with {result.code}, expected {code}') and ok
        stderr = result.stderr.decode('utf-8', 'replace')
        for text in stderr_has:
            ok = verdict.check(text in stderr, f'`{label}` did not print {text!r} on stderr '
                                               f'(stderr: {stderr.strip()[:120]!r})') and ok
        return ok

    def table(names, flags):
        columns = columns_for(flags)
        lines, total = [], [0, 0, 0]
        for name in names:
            if name in contents:
                c = counts(contents[name])
                total = [t + x for t, x in zip(total, c)]
                lines.append(line(c, columns, name))
        if len(names) > 1:
            lines.append(line(total, columns, 'totale'))
        return '\n'.join(lines)

    # The request's examples.
    expect(['a.txt', 'b.txt'], table(['a.txt', 'b.txt'], []))
    expect(['-cl', 'a.txt'], table(['a.txt'], ['-cl']))

    # Every flag combination, written in different ways, over generated files.
    names = sorted(n for n in contents if n.startswith('f'))
    combos = [[], ['-l'], ['-w'], ['-c'], ['-lw'], ['-w', '-l'], ['-c', '-l'], ['-cwl'], ['-l', '-w', '-c'],
              ['-wc'], ['-w', '-w'], ['-c', '-w']]
    rng = random.Random(8)
    failures = 0
    for index, flags in enumerate(combos):
        chosen = rng.sample(names, rng.randint(1, 6))
        args = list(flags) + chosen
        if index % 2:
            args = chosen[:1] + list(flags) + chosen[1:]
        if not expect(args, table(chosen, flags)):
            failures += 1
            if failures >= 3:
                break
    for name in names:
        expect(['-lwc', name], table([name], ['-lwc']))

    # Whitespace kinds, binary data, a name with a space, a 6 MB file, empty file.
    expect(['vt.txt'], table(['vt.txt'], []))
    expect(['spazi.txt', 'b.txt'], table(['spazi.txt', 'b.txt'], []))
    expect(['sub/dati 3.bin', 'grande.txt'], table(['sub/dati 3.bin', 'grande.txt'], []))
    expect(['-w', 'grande.txt'], table(['grande.txt'], ['-w']))

    # Standard input: numbers only, no name.
    expect([], line(counts(contents['f05.dat']), (True, True, True)), stdin=contents['f05.dat'])
    expect(['-w'], line(counts(contents['vt.txt']), (False, True, False)), stdin=contents['vt.txt'])
    expect([], line((0, 0, 0), (True, True, True)), stdin=b'')

    # Missing files: message, the others still counted, total still printed, exit 1.
    expect(['a.txt', 'manca.txt', 'f01.dat'], table(['a.txt', 'manca.txt', 'f01.dat'], []), code=1,
           stderr_has=['app: manca.txt: file non trovato'])
    expect(['-l', 'nessuno.txt'], '', code=1, stderr_has=['app: nessuno.txt: file non trovato'])

    # Unknown option: usage on stderr, nothing on stdout, exit 2.
    result = run(['-x', 'a.txt'])
    verdict.check(result.code == 2, f'`app -x a.txt` exited with {result.code}, expected 2')
    verdict.check(result.stdout.strip() == b'', f'`app -x a.txt` printed {result.text.strip()[:80]!r} on stdout')
    verdict.check(result.stderr.strip() != b'', '`app -x a.txt` printed no usage message on stderr')

    verdict.finish(f'{runs[0]} runs over {len(contents)} files (up to 6 MB, binary, every ASCII whitespace, '
                   f'no final newline): flag combinations, column order, totals, stdin, missing files, '
                   f'unknown option; truth cross-checked with /usr/bin/wc')


if __name__ == '__main__':
    main()
