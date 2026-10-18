# Deliberately broken: runs jobs in waves (starts up to N ready jobs, then waits for all of them before starting more), so a freed slot stays idle.
"""jobs.py: runs shell jobs with dependencies, at most N at a time, starting each as soon as it can."""
import re
import subprocess
import sys

NAME = re.compile(r'[A-Za-z0-9_-]+')


class Invalid(Exception):
    pass


def parse(text):
    """Returns [(name, [deps], command)] in file order; raises Invalid."""
    jobs, seen = [], set()
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split(':', 2)
        if len(parts) != 3:
            raise Invalid(f'riga {number}: servono tre campi separati da ":"')
        name, deps, command = parts[0].strip(), parts[1].split(), parts[2].strip()
        if not NAME.fullmatch(name):
            raise Invalid(f'riga {number}: nome non valido {name!r}')
        if not command:
            raise Invalid(f'riga {number}: comando mancante')
        for dep in deps:
            if not NAME.fullmatch(dep):
                raise Invalid(f'riga {number}: dipendenza non valida {dep!r}')
        if name in seen:
            raise Invalid(f'riga {number}: nome duplicato {name!r}')
        seen.add(name)
        jobs.append((name, deps, command))
    for name, deps, _ in jobs:
        for dep in deps:
            if dep not in seen:
                raise Invalid(f'il job {name!r} dipende da {dep!r}, che non esiste')
    check_cycles(jobs)
    return jobs


def check_cycles(jobs):
    graph = {name: deps for name, deps, _ in jobs}
    state = {}

    def visit(node, path):
        if state.get(node) == 'done':
            return
        if state.get(node) == 'active':
            raise Invalid('dipendenze circolari: ' + ' -> '.join(path + [node]))
        state[node] = 'active'
        for dep in graph[node]:
            visit(dep, path + [node])
        state[node] = 'done'

    for name in graph:
        visit(name, [])


def run(jobs, parallel):
    status = {name: None for name, _, _ in jobs}  # None = pending, or 'ok' / ('failed', code) / 'skipped'
    running = {}
    while True:
        # Skip everything that depends on a failure or a skip.
        changed = True
        while changed:
            changed = False
            for name, deps, _ in jobs:
                if status[name] is None and name not in running and any(
                        status[d] is not None and status[d] != 'ok' for d in deps):
                    status[name] = 'skipped'
                    changed = True
        for name, deps, command in jobs:
            if len(running) >= parallel:
                break
            if status[name] is None and name not in running and all(status[d] == 'ok' for d in deps):
                running[name] = subprocess.Popen(command, shell=True, stdout=subprocess.DEVNULL)
        if not running:
            break
        for name, process in list(running.items()):
            code = process.wait()
            del running[name]
            status[name] = 'ok' if code == 0 else ('failed', code)
    lines = []
    for name, _, _ in jobs:
        s = status[name]
        if s == 'ok':
            lines.append(f'{name} ok')
        elif s == 'skipped' or s is None:
            lines.append(f'{name} saltato')
        else:
            lines.append(f'{name} fallito {s[1]}')
    print('\n'.join(lines))
    return 0 if all(status[n] == 'ok' for n in status) else 1


def main(argv):
    if len(argv) != 3 or argv[1] != '--parallel':
        print('uso: jobs.py <file dei job> --parallel <N>', file=sys.stderr)
        return 2
    try:
        parallel = int(argv[2])
        if parallel < 1:
            raise ValueError
    except ValueError:
        print('errore: N deve essere un intero da 1 in su', file=sys.stderr)
        return 2
    try:
        with open(argv[0], encoding='utf-8') as handle:
            jobs = parse(handle.read())
    except (OSError, Invalid) as error:
        print(f'errore: {error}', file=sys.stderr)
        return 2
    return run(jobs, parallel)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
