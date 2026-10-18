#!/usr/bin/env python3
"""L3 for sw-todo-undo-python: drives `python3 todo.py --db FILE ...` one invocation at a time, as a
person would over days, through the request's example, fixed scenarios (nothing to undo/redo, undo
back to the start, redo after a new command, id reuse after an undone add, failed commands kept out
of the history) and 120 commands generated with a fixed seed on two independent database files.
Every stdout, exit code and error prefix is compared with the verifier's own model of the stated
semantics."""
import copy
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v


class Model:
    """The stated behaviour: snapshots of (todos, next id) for undo and redo."""

    def __init__(self):
        self.todos, self.next, self.undo, self.redo = {}, 1, [], []

    def state(self):
        return copy.deepcopy((self.todos, self.next))

    def run(self, command, args):
        """(exit code, stdout lines)."""
        if command == 'list':
            if not self.todos:
                return 0, ['nessun todo']
            rows = sorted(self.todos.items(), key=lambda item: (item[1][1], item[0]))
            return 0, [f'[{"x" if done else " "}] {i} {text}' for i, (text, done) in rows]
        if command in ('undo', 'redo'):
            source, target = (self.undo, self.redo) if command == 'undo' else (self.redo, self.undo)
            if not source:
                return 0, ['niente da annullare' if command == 'undo' else 'niente da ripristinare']
            description, snapshot = source.pop()
            target.append((description, self.state()))
            self.todos, self.next = snapshot
            return 0, [('annullato: ' if command == 'undo' else 'ripristinato: ') + description]
        before = self.state()
        text = ' '.join(args[1:] if command == 'edit' else args).strip()
        if command == 'add':
            if not text:
                return 1, []
            self.todos[self.next] = [text, False]
            message, description = f'aggiunto {self.next}', f'add {self.next}'
            self.next += 1
        elif command in ('done', 'edit', 'delete'):
            if not args or not args[0].isdigit() or int(args[0]) not in self.todos:
                return 1, []
            todo_id = int(args[0])
            if command == 'done':
                if self.todos[todo_id][1]:
                    return 1, []
                self.todos[todo_id][1] = True
                message = f'completato {todo_id}'
            elif command == 'edit':
                if not text:
                    return 1, []
                self.todos[todo_id][0] = text
                message = f'modificato {todo_id}'
            else:
                del self.todos[todo_id]
                message = f'eliminato {todo_id}'
            description = f'{command} {todo_id}'
        else:
            return 1, []
        self.undo.append((description, before))
        self.redo = []
        return 0, [message]


EXAMPLE = [['add', 'comprare', 'il', 'latte'], ['add', 'pagare', 'la', 'bolletta'], ['done', '2'], ['list'],
           ['undo'], ['undo'], ['redo'], ['list']]
SCENARIOS = {
    'fresh database': [['undo'], ['redo'], ['list'], ['add', 'primo'], ['undo'], ['undo'], ['list'], ['redo'], ['redo'], ['list']],
    'redo after a new command': [['add', 'a'], ['add', 'b'], ['undo'], ['add', 'c'], ['redo'], ['list'], ['undo'], ['undo'],
                                 ['redo'], ['redo'], ['redo'], ['list']],
    'undo of edit, delete and done': [['add', 'caffè', '☕'], ['add', 'due', 'parole'], ['add', 'terzo'], ['done', '1'],
                                      ['edit', '1', 'caffè', 'macinato'], ['delete', '1'], ['list'], ['undo'], ['list'],
                                      ['undo'], ['list'], ['undo'], ['list'], ['redo'], ['redo'], ['list'], ['done', '3'],
                                      ['delete', '2'], ['list'], ['undo'], ['undo'], ['undo'], ['undo'], ['undo'], ['undo'],
                                      ['undo'], ['undo'], ['list']],
    'failed commands stay out of the history': [['add', 'x'], ['done', '7'], ['done', 'abc'], ['edit', '1'], ['add'],
                                                ['frobnicate', '1'], ['done', '1'], ['done', '1'], ['undo'], ['list'],
                                                ['undo'], ['list'], ['undo']],
}
WORDS = ['latte', 'pane', 'chiamare', 'Anna', 'dentista', 'città', 'ore', '10:30', 'bolletta', 'è', 'urgente']


def generated(rng, count):
    commands, alive = [], 0
    for _ in range(count):
        roll = rng.random()
        known = str(rng.randint(1, max(1, alive + 2)))
        if roll < 0.28:
            commands.append(['add'] + rng.sample(WORDS, rng.randint(1, 4)))
            alive += 1
        elif roll < 0.42:
            commands.append(['done', known])
        elif roll < 0.50:
            commands.append(['edit', known] + rng.sample(WORDS, rng.randint(1, 3)))
        elif roll < 0.58:
            commands.append(['delete', known])
        elif roll < 0.74:
            commands.append(['undo'])
        elif roll < 0.86:
            commands.append(['redo'])
        elif roll < 0.96:
            commands.append(['list'])
        else:
            commands.append(rng.choice([['done', 'x1'], ['edit', known], ['delete', '0'], ['remove', '1']]))
    return commands


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-todo-undo')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / 'todo.py'
    if not script.is_file():
        verdict.fail('there is no todo.py in the project')
        verdict.finish('nothing to run')
    (work / 'dati').mkdir()
    rng = random.Random(5150)
    runs = [('the request example', 'casa.json', EXAMPLE)] + [(name, f'{i}.db', cmds) for i, (name, cmds) in enumerate(SCENARIOS.items())]
    mixed_a, mixed_b = generated(rng, 60), generated(rng, 60)
    interleaved = []
    for a, b in zip(mixed_a, mixed_b):
        interleaved += [('lavoro.json', a), ('casa', b)]
    runs.append(('120 generated commands on two database files', None, interleaved))
    invocations = 0
    for number, (name, db_name, commands) in enumerate(runs):
        models = {}
        steps = commands if db_name is None else [(db_name, c) for c in commands]
        history = []
        for db, command in steps:
            model = models.setdefault(db, Model())
            code, lines = model.run(command[0], command[1:])
            argv = v.python_argv(script, '--db', work / 'dati' / f'{number}-{db}', *command)
            result = v.run(argv, work, cwd=src, timeout=20)
            invocations += 1
            shown = ('todo.py ' if db_name else f'todo.py --db {db} ') + ' '.join(command)
            history.append(shown)
            context = f'{name}, after `{"; ".join(history[-4:-1])}`' if len(history) > 1 else name
            if result.timed_out:
                verdict.fail(f'{context}: `{shown}` did not finish within 20 s')
                break
            if code == 0:
                got = v.normalize(result.text)
                if result.code != 0 or got != '\n'.join(lines):
                    verdict.fail(f'{context}: `{shown}` printed {got[:120]!r} (exit {result.code}), expected '
                                 f'{chr(10).join(lines)[:120]!r} (exit 0) {result.tail(120) if result.code else ""}')
                    break
            else:
                errors = result.stderr.decode('utf-8', 'replace').splitlines()
                if result.code != 1 or not any(line.startswith('errore: ') for line in errors):
                    verdict.fail(f'{context}: `{shown}` should fail with exit 1 and "errore: ..." on stderr; '
                                 f'got exit {result.code}, stdout {result.text[:60]!r}, stderr {errors[-1:]!r}')
                    break
    verdict.finish(f'{invocations} separate invocations compared with the stated undo/redo semantics')


if __name__ == '__main__':
    main()
