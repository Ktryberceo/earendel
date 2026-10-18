# Deliberately broken: a new modifying command does not clear the redo history.
"""Command-line todo manager with undo/redo that survives between invocations."""
import argparse
import copy
import json
import os
import sys


class TodoError(Exception):
    pass


def load(path):
    if not os.path.exists(path):
        return {'state': {'todos': [], 'next_id': 1}, 'undo': [], 'redo': []}
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def save(path, db):
    temporary = path + '.tmp'
    with open(temporary, 'w', encoding='utf-8') as handle:
        json.dump(db, handle, ensure_ascii=False)
    os.replace(temporary, path)


def find(state, raw_id):
    try:
        wanted = int(raw_id)
    except ValueError:
        raise TodoError(f'id non numerico: {raw_id}')
    for todo in state['todos']:
        if todo['id'] == wanted:
            return todo
    raise TodoError(f'todo {wanted} non trovato')


def text_of(words):
    text = ' '.join(words).strip()
    if not text:
        raise TodoError('testo mancante')
    return text


def modify(state, command, args):
    """Apply a modifying command to `state` in place; returns (message, description)."""
    if command == 'add':
        text = text_of(args)
        new_id = state['next_id']
        state['todos'].append({'id': new_id, 'text': text, 'done': False})
        state['next_id'] += 1
        return f'aggiunto {new_id}', f'add {new_id}'
    if not args:
        raise TodoError('id mancante')
    todo = find(state, args[0])
    if command == 'done':
        if todo['done']:
            raise TodoError(f'todo {todo["id"]} già completato')
        todo['done'] = True
        return f'completato {todo["id"]}', f'done {todo["id"]}'
    if command == 'edit':
        todo['text'] = text_of(args[1:])
        return f'modificato {todo["id"]}', f'edit {todo["id"]}'
    state['todos'].remove(todo)
    return f'eliminato {todo["id"]}', f'delete {todo["id"]}'


def listing(state):
    if not state['todos']:
        return ['nessun todo']
    ordered = sorted(state['todos'], key=lambda t: (t['done'], t['id']))
    return [f'[{"x" if t["done"] else " "}] {t["id"]} {t["text"]}' for t in ordered]


def run(db, command, args):
    if command == 'list':
        return listing(db['state'])
    if command in ('undo', 'redo'):
        source, target = (db['undo'], db['redo']) if command == 'undo' else (db['redo'], db['undo'])
        if not source:
            return ['niente da annullare' if command == 'undo' else 'niente da ripristinare']
        entry = source.pop()
        target.append({'description': entry['description'], 'state': db['state']})
        db['state'] = entry['state']
        return [('annullato: ' if command == 'undo' else 'ripristinato: ') + entry['description']]
    if command not in ('add', 'done', 'edit', 'delete'):
        raise TodoError(f'comando sconosciuto: {command}')
    before = copy.deepcopy(db['state'])
    message, description = modify(db['state'], command, args)
    db['undo'].append({'description': description, 'state': before})
    return [message]


def main():
    parser = argparse.ArgumentParser(description='Todo con annulla e ripristina')
    parser.add_argument('--db', required=True)
    parser.add_argument('command')
    parser.add_argument('args', nargs=argparse.REMAINDER)
    options = parser.parse_args()
    db = load(options.db)
    try:
        lines = run(db, options.command, options.args)
    except TodoError as error:
        print(f'errore: {error}', file=sys.stderr)
        return 1
    if options.command != 'list':
        save(options.db, db)
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main())
