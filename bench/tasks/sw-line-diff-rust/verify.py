#!/usr/bin/env python3
"""L3 for sw-line-diff-rust: the delivered `app OLD NEW` on hidden file pairs (identical and empty files,
edits at both ends, changes separated by exactly 6 and 7 unchanged lines, the classic case where a
greedy diff is not minimal, lines that look like diff syntax, whitespace-only and Unicode changes,
60 random small-alphabet pairs and a 3000-line file). Truth: the real /usr/bin/patch applies the
output to OLD and must give NEW byte for byte; the verifier's own strict reader applies every hunk at
its stated line numbers and checks counts, 3-line context and hunk merging; the number of removed
plus added lines must equal len(OLD) + len(NEW) - 2 * LCS, with the LCS computed by the verifier."""
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

HUNK = re.compile(r'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')


def lcs_length(a, b):
    """Bit-parallel LCS length (Hyyrö 2004)."""
    if not a or not b:
        return 0
    masks = {}
    for i, line in enumerate(a):
        masks[line] = masks.get(line, 0) | (1 << i)
    full = (1 << len(a)) - 1
    row = full
    for line in b:
        match = row & masks.get(line, 0)
        row = ((row + match) | (row - match)) & full
    return len(a) - bin(row).count('1')


def check_diff(text, a, b, old_name, new_name):
    """Problems found reading the diff strictly (empty list when it is exact)."""
    lines = text.split('\n')
    if lines[-1] != '':
        return ['the output does not end with a newline']
    lines.pop()
    if len(lines) < 3 or not lines[0].startswith(f'--- {old_name}') or not lines[1].startswith(f'+++ {new_name}'):
        return [f'the output does not start with "--- {old_name}" and "+++ {new_name}": {lines[:2]!r}']
    pos, old_at, out, hunks, problems = 2, 0, [], [], []
    while pos < len(lines):
        header = HUNK.fullmatch(lines[pos])
        if not header:
            return [f'line {pos + 1} should be a hunk header "@@ -a,b +c,d @@": {lines[pos][:80]!r}']
        a_start, b_count = int(header.group(1)), int(header.group(2) if header.group(2) is not None else 1)
        c_start, d_count = int(header.group(3)), int(header.group(4) if header.group(4) is not None else 1)
        body, pos = [], pos + 1
        while pos < len(lines) and (sum(1 for l in body if l[0] in ' -') < b_count or sum(1 for l in body if l[0] in ' +') < d_count):
            if not lines[pos] or lines[pos][0] not in ' -+':
                return [f'line {pos + 1} inside hunk {lines[pos - len(body) - 1]!r} is not " ", "-" or "+": {lines[pos][:80]!r}']
            body.append(lines[pos])
            pos += 1
        olds = sum(1 for l in body if l[0] in ' -')
        news = sum(1 for l in body if l[0] in ' +')
        label = lines[pos - len(body) - 1]
        if olds != b_count or news != d_count:
            return [f'hunk {label!r} has {olds} old and {news} new lines']
        start = a_start - 1 if b_count else a_start
        if start < old_at:
            return [f'hunk {label!r} starts at old line {a_start}, before the end of the previous hunk']
        out += a[old_at:start]
        new_line = len(out) + 1 if d_count else len(out)
        if new_line != c_start:
            problems.append(f'hunk {label!r} says the new file starts at line {c_start}, but it starts at line {new_line}')
        cursor = start
        for line in body:
            if line[0] in ' -':
                if cursor >= len(a) or a[cursor] != line[1:]:
                    return [f'hunk {label!r} expects old line {cursor + 1} to be {line[1:][:60]!r}, '
                            f'it is {a[cursor][:60] if cursor < len(a) else "past the end"!r}']
                cursor += 1
            if line[0] in ' +':
                out.append(line[1:])
        old_at = cursor
        hunks.append((label, start, cursor, body))
    out += a[old_at:]
    if out != b:
        return ['applying the hunks at their stated lines does not give the new file']
    for index, (label, start, end, body) in enumerate(hunks):
        kinds = ''.join(l[0] for l in body)
        if '-' not in kinds and '+' not in kinds:
            problems.append(f'hunk {label!r} has no changes')
            continue
        lead = len(kinds) - len(kinds.lstrip(' '))
        trail = len(kinds) - len(kinds.rstrip(' '))
        if lead > 3 or (lead < 3 and start != 0):
            problems.append(f'hunk {label!r} has {lead} lines of context before its first change, expected 3')
        if trail > 3 or (trail < 3 and end != len(a)):
            problems.append(f'hunk {label!r} has {trail} lines of context after its last change, expected 3')
        runs = [len(r) for r in re.findall(r' +', kinds.strip(' '))]
        if runs and max(runs) > 6:
            problems.append(f'hunk {label!r} keeps changes {max(runs)} unchanged lines apart in one hunk (more than 6)')
        if index and start - hunks[index - 1][2] < 1:
            problems.append(f'hunks {hunks[index - 1][0]!r} and {label!r} are separated by 6 or fewer unchanged lines '
                            'and should be one hunk')
    changed = sum(1 for h in hunks for l in h[3] if l[0] in '-+')
    minimal = len(a) + len(b) - 2 * lcs_length(a, b)
    if changed != minimal:
        problems.append(f'the diff removes and adds {changed} lines; the minimum is {minimal}')
    return problems


def with_patch(old_text, diff_text, new_text):
    """The real /usr/bin/patch applies the diff to a copy of OLD; returns a problem or None.
    The diff is model output: patch runs jailed and may exec nothing else (an ed-style script
    would otherwise reach /bin/ed and its shell escape)."""
    place = Path(tempfile.mkdtemp(prefix='sw-line-diff-patch-')).resolve()
    try:
        (place / 'target').write_text(old_text)
        (place / 'change.diff').write_text(diff_text)
        done = v.run(['/usr/bin/patch', '-F0', '-s', '-o', 'result', 'target', 'change.diff'], place,
                     exec_allow=['/usr/bin/patch'], timeout=30)
        result = place / 'result'
        if done.code != 0 or not result.exists():
            return f'/usr/bin/patch could not apply the diff: {(done.stdout + done.stderr).decode("utf-8", "replace").strip()[:160]}'
        if result.read_text() != new_text:
            return '/usr/bin/patch applied the diff but the result differs from the new file'
        return None
    finally:
        shutil.rmtree(place, ignore_errors=True)


def lines_text(lines):
    return ''.join(line + '\n' for line in lines)


def numbered(n, prefix='riga'):
    return [f'{prefix} {i}' for i in range(1, n + 1)]


def cases(rng):
    base = numbered(20)
    six = list(base)
    six[4], six[11] = 'cambiata 5', 'cambiata 12'
    seven = list(base)
    seven[4], seven[12] = 'cambiata 5', 'cambiata 13'
    tricky = ['--- x', '+++ y', '@@ -1 +1 @@', '-dash', '+plus', ' space', '', '\\ No newline at end of file', 'fine']
    yield 'identical files', base, list(base)
    yield 'two empty files', [], []
    yield 'empty old file', [], ['x', 'y', 'z']
    yield 'empty new file', ['x', 'y', 'z'], []
    yield 'first line changed', base, ['nuova'] + base[1:]
    yield 'last line changed', base, base[:-1] + ['nuova']
    yield 'line inserted at the start', base, ['inizio'] + base
    yield 'line deleted at the end', base, base[:-1]
    yield 'the request example', list('abcdefghij'), list('aBcdefghj')
    yield 'changes 6 unchanged lines apart', base, six
    yield 'changes 7 unchanged lines apart', base, seven
    yield 'insertions and deletions in the middle', base, base[:5] + ['nuova A', 'nuova B'] + base[5:9] + base[12:]
    yield 'a greedy diff is not minimal', list('abcabba'), list('cbabac')
    yield 'repeated lines', ['x', 'y', 'x', 'y', 'x', 'y', 'x'], ['y', 'x', 'y', 'y', 'x', 'x', 'y', 'x']
    yield 'lines that look like diff syntax', tricky, tricky[:2] + ['@@ -2 +2 @@'] + tricky[3:5] + ['--- z'] + tricky[5:]
    yield 'whitespace-only and Unicode changes', ['a', 'b ', ' c', 'città', 'x\ty'], ['a ', 'b', ' c', 'citta', 'x\ty', '→ ok']
    for n in range(60):
        size = rng.randint(0, 50)
        old = [rng.choice('wxyz') for _ in range(size)]
        new = list(old)
        for _ in range(rng.randint(1, 8)):
            roll = rng.random()
            spot = rng.randint(0, len(new))
            if roll < 0.4 and new and spot < len(new):
                del new[spot]
            elif roll < 0.8:
                new.insert(spot, rng.choice('wxyz'))
            elif new and spot < len(new):
                new[spot] = rng.choice('wxyz') + '!'
        yield f'random pair {n + 1} ({len(old)} and {len(new)} lines of w/x/y/z)', old, new
    big = [f'{rng.choice(["alpha", "beta", "gamma", "delta"])} {rng.randint(0, 40)}' for _ in range(3000)]
    edited = list(big)
    for _ in range(30):
        spot = rng.randrange(len(edited))
        roll = rng.random()
        if roll < 0.33:
            del edited[spot]
        elif roll < 0.66:
            edited.insert(spot, f'inserita {spot}')
        else:
            edited[spot] = f'modificata {spot}'
    yield '3000-line file with 30 edits', big, edited


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-line-diff')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    data = work / 'files'
    data.mkdir()
    rng = random.Random(2718)
    count = 0
    for index, (name, a, b) in enumerate(cases(rng)):
        count += 1
        old_name, new_name = f'files/old{index}.txt', f'files/new{index}.txt'
        (work / old_name).write_text(lines_text(a))
        (work / new_name).write_text(lines_text(b))
        result = v.run([str(binary), old_name, new_name], work, exec_allow=[binary], timeout=30)
        if result.timed_out:
            verdict.fail(f'{name}: no answer within 30 s')
            continue
        if a == b:
            verdict.check(result.code == 0 and result.stdout == b'',
                          f'{name}: exit {result.code} with {len(result.stdout)} bytes of output; expected exit 0 and no output')
            continue
        if result.code != 1:
            verdict.fail(f'{name}: exit {result.code} instead of 1: {result.tail(160)}')
            continue
        text = result.stdout.decode('utf-8', 'replace')
        problems = check_diff(text, a, b, old_name, new_name)
        patched = with_patch(lines_text(a), text, lines_text(b))
        if patched:
            problems.insert(0, patched)
        if problems:
            verdict.save(f'case{index}.diff', result.stdout)
            verdict.fail(f'{name}: ' + '; '.join(problems[:2]))
    missing = v.run([str(binary), 'files/does-not-exist.txt', 'files/old0.txt'], work, exec_allow=[binary], timeout=30)
    verdict.check(missing.code == 2 and missing.stderr.strip() and not missing.stdout.strip(),
                  f'a missing OLD file gave exit {missing.code}, stderr {missing.stderr[:60]!r}; expected exit 2 and a message on stderr')
    verdict.finish(f'{count} file pairs diffed: applied by /usr/bin/patch and strictly at the stated lines, '
                   'context and merging checked, size equal to the LCS minimum; missing file exit 2')


if __name__ == '__main__':
    main()
