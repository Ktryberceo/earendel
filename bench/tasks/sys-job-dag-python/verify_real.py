#!/usr/bin/env python3
"""L3 for sys-job-dag-python: jobs.py runs real job files whose commands are small shell scripts
(/bin/sh builtins and /bin/sleep only) that append start/end events to a file in the work
directory. Truth comes from those events: the parallelism bound is reached and never exceeded,
a job starts only after its dependencies end, a freed slot is used at once (no waves), dependents
of a failure never run, file order breaks ties, and invalid files run nothing."""
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

WORK = None
SHELLS = ['/bin/sh', os.path.realpath('/private/var/select/sh'), '/bin/sleep']


def job(name, seconds, extra=''):
    return f'echo "S {name}" >> ev; sleep {seconds}; {extra}echo "E {name}" >> ev'


def events(directory):
    path = directory / 'ev'
    if not path.exists():
        return []
    return [tuple(line.split()) for line in path.read_text().splitlines() if line.strip()]


def max_running(evs):
    running, peak = set(), 0
    for kind, name in evs:
        if kind == 'S':
            running.add(name)
            peak = max(peak, len(running))
        else:
            running.discard(name)
    return peak


def position(evs, kind, name):
    try:
        return evs.index((kind, name))
    except ValueError:
        return None


def main():
    global WORK
    project, keep = v.arguments()
    work = WORK = v.workdir('sys-job-dag')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / 'jobs.py'
    if not script.is_file():
        verdict.fail('there is no jobs.py in the project')
        verdict.finish('nothing to run')

    def scenario(name, lines, parallel, timeout=60):
        directory = work / name
        directory.mkdir()
        (directory / 'jobs.txt').write_text('\n'.join(lines) + '\n')
        start = time.monotonic()
        result = v.run(v.python_argv(script, 'jobs.txt', '--parallel', parallel), work, cwd=directory,
                       exec_allow=SHELLS, timeout=timeout)
        return result, time.monotonic() - start, events(directory), directory

    def summary_is(name, result, expected_lines, expected_code):
        got = v.normalize(result.text)
        expected = '\n'.join(expected_lines)
        if result.timed_out:
            verdict.fail(f'{name}: jobs.py did not finish within the time limit')
            return False
        ok = verdict.check(got == expected, f'{name}: summary differs at {v.first_difference(got, expected)}')
        return verdict.check(result.code == expected_code,
                             f'{name}: exit code {result.code}, expected {expected_code}: {result.tail(160)}') and ok

    # 1. Seven independent half-second jobs with --parallel 3: exactly 3 at a time.
    names = [f'j{i}' for i in range(7)]
    result, wall, evs, _ = scenario('bound', [f'{n} : : {job(n, 0.5)}' for n in names], 3)
    if summary_is('7 independent jobs, --parallel 3', result, [f'{n} ok' for n in names], 0):
        peak = max_running(evs)
        verdict.check(peak <= 3, f'7 independent jobs, --parallel 3: {peak} jobs ran at the same time')
        verdict.check(peak == 3, f'7 independent jobs, --parallel 3: never more than {peak} running at once; the '
                                 f'jobs did not run in parallel (took {wall:.1f}s for 3.5s of sleeps)')
        verdict.check(len(evs) == 14, f'7 independent jobs: {len(evs) // 2} jobs actually ran')

    # 2. Dependencies and immediate use of a freed slot.
    lines = ['# catena breve accanto a un job lungo', '',
             f'a : : {job("a", 0.2)}',
             f'lungo :: {job("lungo", 1.6)}',
             f'c : a : {job("c", 0.2)}',
             f'd:c:{job("d", 0.2)}',
             f'fine : lungo d : {job("fine", 0.1)}']
    result, wall, evs, _ = scenario('greedy', lines, 2)
    if summary_is('chain next to a long job, --parallel 2', result,
                  ['a ok', 'lungo ok', 'c ok', 'd ok', 'fine ok'], 0):
        for before, after in (('a', 'c'), ('c', 'd'), ('d', 'fine'), ('lungo', 'fine')):
            e, s = position(evs, 'E', before), position(evs, 'S', after)
            verdict.check(e is not None and s is not None and e < s,
                          f'chain next to a long job: {after} started before its dependency {before} finished')
        long_end = position(evs, 'E', 'lungo')
        for name in ('c', 'd'):
            s = position(evs, 'S', name)
            verdict.check(s is not None and long_end is not None and s < long_end,
                          f'chain next to a long job, --parallel 2: {name} waited for the unrelated long job to finish '
                          f'although a slot was free and its dependency was done')
        verdict.check(max_running(evs) <= 2, f'chain next to a long job: more than 2 jobs ran at once')

    # 3. A failure skips exactly its dependents, the rest goes on.
    lines = [f'prep : : {job("prep", 0.1)}',
             f'rotto : prep : {job("rotto", 0.1, "exit 3; ")}',
             f'dopo : rotto : {job("dopo", 0.1)}',
             f'ancora : dopo : {job("ancora", 0.1)}',
             f'lato : prep : {job("lato", 0.3)}',
             f'misto : lato rotto : {job("misto", 0.1)}',
             f'libero : : echo rumore; echo "a:b" > colon.txt; {job("libero", 0.1)}']
    result, wall, evs, directory = scenario('failure', lines, 2)
    summary_is('a job failing with exit 3', result,
               ['prep ok', 'rotto fallito 3', 'dopo saltato', 'ancora saltato', 'lato ok', 'misto saltato', 'libero ok'], 1)
    ran = {name for kind, name in evs if kind == 'S'}
    for name in ('dopo', 'ancora', 'misto'):
        verdict.check(name not in ran, f'a job failing with exit 3: {name} ran although it depends on the failed job')
    for name in ('prep', 'rotto', 'lato', 'libero'):
        verdict.check(name in ran, f'a job failing with exit 3: {name} never ran')
    verdict.check((directory / 'colon.txt').exists() and (directory / 'colon.txt').read_text() == 'a:b\n',
                  'a command containing ":" was cut at the colon')

    # 4. --parallel 1: file order among ready jobs.
    lines = [f'z : y : {job("z", 0.05)}', f'y : : {job("y", 0.05)}', f'x : : {job("x", 0.05)}',
             f'w : x z : {job("w", 0.05)}']
    result, wall, evs, _ = scenario('order', lines, 1)
    if summary_is('--parallel 1', result, ['z ok', 'y ok', 'x ok', 'w ok'], 0):
        starts = [name for kind, name in evs if kind == 'S']
        verdict.check(starts == ['y', 'z', 'x', 'w'],
                      f'--parallel 1: jobs started in the order {starts}; expected y, z, x, w (first ready job in file order)')
        verdict.check(max_running(evs) == 1, '--parallel 1: two jobs ran at the same time')

    # 5. Invalid files run nothing and exit 2.
    invalid = {'circular dependencies': [f'a : c : {job("a", 0)}', f'b : a : {job("b", 0)}', f'c : b : {job("c", 0)}',
                                         f'ok : : {job("ok", 0)}'],
               'an unknown dependency': [f'a : : {job("a", 0)}', f'b : a fantasma : {job("b", 0)}'],
               'a duplicate name': [f'a : : {job("a", 0)}', f'a : : {job("a2", 0)}'],
               'a line without the second colon': [f'a : : {job("a", 0)}', 'b manca il formato']}
    for index, (name, lines) in enumerate(invalid.items()):
        result, wall, evs, _ = scenario(f'invalid-{index}', lines, 2)
        verdict.check(result.code == 2 and not evs and not result.text.strip() and (result.stderr or b'').strip(),
                      f'a job file with {name}: exit {result.code}, {len(evs) // 2 if evs else 0} jobs ran, stdout '
                      f'{result.text.strip()[:60]!r}; expected exit 2, a reason on stderr, nothing run')
    verdict.finish('5 job files: parallelism bound reached and respected, dependencies, immediate start in a free '
                   'slot, failure skipping, file-order ties, 4 invalid files')


if __name__ == '__main__':
    try:
        main()
    finally:
        if WORK:
            shutil.rmtree(WORK, ignore_errors=True)
