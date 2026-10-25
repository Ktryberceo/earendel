"""End-to-end migration differential: the Python `Workspace` with the Python `DataStore` (runner:
`python -I -B -c RUNNER_SOURCE`) against `RustWorkspace` with the Rust store (runner: the
`earendel-migrate` binary), both in the real macOS sandbox.

Run with a copy of the app's interpreter home that holds the runner in its `bin/` (D6; the
current migration policy lets the sandbox execute only there, see
host/crates/data/src/workspace_store.rs):

    HOME=<scratch>/home PYTHONDONTWRITEBYTECODE=1 \\
    EARENDEL_SANDBOX_HELPER=<target>/release/earendel-workspace-helper \\
    EARENDEL_MIGRATE=<pyhome>/bin/earendel-migrate \\
        <pyhome>/bin/python3 -B tests/rust_port/data/migration_e2e.py --scratch <scratch dir>

Each case builds the same source database twice (byte-identical, checked), runs the same host
sequence on each side — import, write `migration.sql`, `stage_migration`, then (when staged)
`promote_migration`, a promotion replay, the follow-ups the case names (rollback, a chained
v2 → v3 stage, recovery) — and compares, with random ids (`data-*`, `version-*`) replaced by
placeholders:
- every result dict or raised error (class and message), including the runner's stdout, exit
  code, the stage proof and `inspect()`;
- the bytes of every `receipt.json` and of every database file in the data area and in the
  stages (`candidate.sqlite`), exactly.

`runner_sha256` in proofs and receipts is Python's `RUNNER_SHA256` (the hash of
`RUNNER_SOURCE`) on both sides: the Rust store keeps that value, by decision, so receipts stay
identical; the binary's own hash is not recorded.
"""

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests' / 'rust_port' / 'sandbox'))
import developer_data  # noqa: E402
from developer_data import DataError  # noqa: E402
import developer_workspace  # noqa: E402
from developer_workspace import WorkspaceError  # noqa: E402
from rust_workspace import RustWorkspace  # noqa: E402

PythonWorkspace = developer_workspace.Workspace

MIGRATION = '''CREATE TABLE contacts_new(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
email TEXT NOT NULL,canonical_email TEXT NOT NULL);
INSERT INTO contacts_new SELECT id,name,email,lower(trim(email)) FROM contacts;
DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
CREATE UNIQUE INDEX contacts_canonical_email ON contacts(canonical_email);
'''
ROWS = [(1, ' Ada ', 'ADA@example.invalid'), (3, 'Zoë', ' zoe@example.invalid '), (9, 'Zero', 'zero@example.invalid')]


def source_contacts(db):
    db.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)')
    db.executemany('INSERT INTO contacts VALUES(?,?,?)', ROWS)


def source_rich(db):
    source_contacts(db)
    db.execute('CREATE TABLE notes(id INTEGER PRIMARY KEY, contact INTEGER, body BLOB, score REAL)')
    db.executemany('INSERT INTO notes VALUES(?,?,?,?)',
                   [(i, i % 3, bytes(range(i % 256)) * 3, i / 7) for i in range(1, 400)])
    db.execute('CREATE INDEX notes_contact ON notes(contact)')
    db.execute('CREATE VIEW named AS SELECT name FROM contacts')
    db.execute('CREATE TABLE tags(name TEXT PRIMARY KEY, weight INTEGER) WITHOUT ROWID')
    db.executemany('INSERT INTO tags VALUES(?,?)', [('é', 1), ('z', 2), ('a', 3)])


def source_empty_contacts(db):
    db.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)')


SOURCES = {'contacts': source_contacts, 'rich': source_rich, 'empty': source_empty_contacts}

# (name, sql, expected_version, follow-ups). Follow-ups after a successful promotion.
SQLS = [
    ('migration', MIGRATION, 1, ('replay', 'rollback', 'restage')),
    ('comment_tail', MIGRATION + '\n-- End of migration\n/* Complete */\n', 1, ('chain',)),
    ('missing_table', MIGRATION + 'INSERT INTO missing_table VALUES(1);', 1, ()),
    ('syntax', 'ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL DEFAULT lower(trim(email));', 1, ()),
    ('add_column', "ALTER TABLE contacts ADD COLUMN note TEXT NOT NULL DEFAULT 'x';", 1, ('chain', 'rollback')),
    ('trigger', 'CREATE TRIGGER t AFTER INSERT ON contacts BEGIN SELECT 1; END;', 1, ()),
    ('virtual', 'CREATE VIRTUAL TABLE v USING fts5(body);', 1, ()),
    ('rtree', 'CREATE VIRTUAL TABLE r USING rtree(id, a, b);', 1, ()),
    ('temp', 'CREATE TEMP TABLE scratch(x);', 1, ()),
    ('attach', "ATTACH DATABASE ':memory:' AS other;", 1, ()),
    ('pragma_version', 'PRAGMA user_version=7;', 1, ()),
    ('transaction', 'BEGIN; CREATE TABLE t(x); COMMIT;', 1, ()),
    ('vacuum', 'VACUUM;', 1, ()),
    ('extension', "SELECT load_extension('x');", 1, ()),
    ('view', 'CREATE VIEW contact_names AS SELECT name FROM contacts;', 1, ('replay',)),
    ('index', 'CREATE INDEX contacts_email ON contacts(email);', 1, ('chain',)),
    ('bulk', 'CREATE TABLE numbers(n INTEGER PRIMARY KEY, label TEXT);\n'
             "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<5000) "
             "INSERT INTO numbers SELECT x, printf('n%05d', x) FROM c;", 1, ('rollback',)),
    ('unicode', "CREATE TABLE \"tabelle_ä\"(\"nome_ø\" TEXT); INSERT INTO \"tabelle_ä\" VALUES('Zoë 🌍');", 1, ()),
    ('drop_all', 'DROP TABLE contacts;', 1, ()),
    ('select_only', 'SELECT 1;', 1, ()),
    ('whitespace', '   \n\t  ', 1, ()),
    ('empty', '', 1, ()),
    ('too_large', 'SELECT 1;' + ' ' * (128 * 1024), 1, ()),
    ('too_many', 'SELECT 1;' * 65, 1, ()),
    ('sixty_four', 'SELECT 1;' * 63 + 'CREATE TABLE sixty_four(x);', 1, ()),
    ('wrong_version', MIGRATION, 2, ()),
    ('negative_version', MIGRATION, -1, ()),
    ('foreign_keys', 'PRAGMA foreign_keys=ON; CREATE TABLE child(id INTEGER REFERENCES contacts(id));', 1, ()),
    ('nul', "SELECT 'a\x00b';", 1, ()),
    ('error_after_change', "UPDATE contacts SET name='changed'; SELECT * FROM nowhere;", 1, ()),
    ('cancelled', MIGRATION, 1, ('pre_cancel',)),
    ('timeout', MIGRATION, 1, ('tiny_timeout',)),
    ('recover', MIGRATION, 1, ('recover',)),
]

ID = re.compile(r'(data|version|data-stage)-[0-9a-f]{32}')


class Normalizer:
    def __init__(self):
        self.names = {}

    def text(self, value):
        def name(match):
            return self.names.setdefault(match.group(0), f'{match.group(1)}-#{len(self.names)}')
        return ID.sub(name, value)

    def value(self, value):
        return json.loads(self.text(json.dumps(value, sort_keys=True, ensure_ascii=True, default=repr)))


def build_source(path, kind):
    db = sqlite3.connect(path)
    db.execute('PRAGMA user_version=1')
    SOURCES[kind](db)
    db.commit()
    db.close()


def outcome(call):
    try:
        return {'value': call()}
    except (DataError, WorkspaceError) as error:
        return {'error': [type(error).__name__, str(error)]}
    except OSError as error:
        return {'error': ['OSError', error.errno]}


async def aoutcome(call):
    try:
        return {'value': await call()}
    except (DataError, WorkspaceError) as error:
        return {'error': [type(error).__name__, str(error)]}


def stage_view(result):
    if not isinstance(result, dict) or not result.get('ok'):
        return result
    migration = result['migration']
    return {'ok': True, 'execution': result['execution'], 'proof': result['proof'],
            'migration': {key: getattr(migration, key) for key in
                          ('data_id', 'base_version', 'input_sha256', 'sql_sha256')}}


def files(root):
    """Every database, frozen SQL and receipt under the data area and the stages: (role, bytes).
    Receipts are compared as text with their ids replaced (per receipt), the rest as SHA-256;
    the list is sorted, so the comparison is of the two multisets."""
    rows = []
    for base in (root / '.earendel' / 'data', root / '.earendel-tmp' / 'data-stages'):
        if not base.exists():
            continue
        for path in base.rglob('*'):
            if not path.is_file():
                continue
            raw = path.read_bytes()
            if path.name == 'receipt.json':
                rows.append(('receipt', Normalizer().text(raw.decode())))
            elif path.suffix == '.sqlite' or path.name == 'migration.sql':
                role = 'candidate' if path.name == 'candidate.sqlite' else 'version' if path.suffix == '.sqlite' else 'sql'
                rows.append((role, hashlib.sha256(raw).hexdigest()))
    return sorted(rows)


async def run_case(workspace_class, base, kind, sql, version, follow):
    trace = []
    root = base / 'project'
    source = base / 'selected.sqlite'
    ws = workspace_class(root)
    info = outcome(lambda: ws.import_copied_data(source, closed_confirmed=True))
    trace.append(('import', info))
    if 'error' in info:
        return trace, ws
    data_id = info['value']['data_id']
    written = outcome(lambda: ws.write_file('migration.sql', sql))
    trace.append(('write', written))
    cancel = asyncio.Event()
    if 'pre_cancel' in follow:
        cancel.set()
    timeout = 0.001 if 'tiny_timeout' in follow else developer_data.MAX_SECONDS
    staged = await aoutcome(lambda: ws.stage_migration(data_id, version, cancel_event=cancel, timeout=timeout))
    trace.append(('stage', {k: stage_view(v) for k, v in staged.items()}))
    stage = staged.get('value')
    if not (isinstance(stage, dict) and stage.get('ok')):
        trace.append(('inspect', outcome(lambda: ws.data_store().inspect(data_id))))
        return trace, ws
    if 'recover' in follow:
        trace.append(('recover_before', outcome(lambda: ws.recover_migration_promotion(stage))))
    trace.append(('promote', outcome(lambda: ws.promote_migration(stage))))
    if 'replay' in follow or 'recover' in follow:
        trace.append(('replay', outcome(lambda: ws.promote_migration(stage))))
    if 'recover' in follow:
        trace.append(('recover_after', outcome(lambda: ws.recover_migration_promotion(stage))))
    trace.append(('discard', outcome(lambda: ws.discard_migration(stage))))
    trace.append(('inspect', outcome(lambda: ws.data_store().inspect(data_id))))
    if 'rollback' in follow:
        trace.append(('rollback', outcome(lambda: ws.rollback_copied_data(data_id))))
        trace.append(('rollback_again', outcome(lambda: ws.rollback_copied_data(data_id))))
    if 'restage' in follow or 'chain' in follow:
        current = ws.data_store().inspect(data_id)['current']['user_version']
        if 'chain' in follow:
            ws.write_file('migration.sql', 'CREATE TABLE chained(x INTEGER);')
        second = await aoutcome(lambda: ws.stage_migration(data_id, current))
        trace.append(('stage2', {k: stage_view(v) for k, v in second.items()}))
        if isinstance(second.get('value'), dict) and second['value'].get('ok'):
            trace.append(('promote2', outcome(lambda: ws.promote_migration(second['value']))))
            trace.append(('discard2', outcome(lambda: ws.discard_migration(second['value']))))
    trace.append(('inspect_end', outcome(lambda: ws.data_store().inspect(data_id))))
    return trace, ws


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--only', help='a SQL case name')
    args = parser.parse_args()
    scratch = Path(args.scratch).resolve() / ('migration-e2e-' + str(os.getpid()))
    scratch.mkdir(parents=True)
    cases = [(kind, *row) for kind in SOURCES for row in SQLS if not args.only or row[0] == args.only]
    differences = compared_files = compared_steps = 0
    started = time.monotonic()
    for index, (kind, name, sql, version, follow) in enumerate(cases):
        sides = {}
        for side, cls in (('py', PythonWorkspace), ('rs', RustWorkspace)):
            base = scratch / f'{index:03d}' / side
            base.mkdir(parents=True)
            build_source(base / 'selected.sqlite', kind)
            sides[side] = base
        a, b = (sides[s] / 'selected.sqlite' for s in ('py', 'rs'))
        if a.read_bytes() != b.read_bytes():
            raise SystemExit(f'{kind}: the two source databases differ')
        results = {}
        for side, cls in (('py', PythonWorkspace), ('rs', RustWorkspace)):
            trace, ws = asyncio.run(run_case(cls, sides[side], kind, sql, version, follow))
            normalizer = Normalizer()
            results[side] = (normalizer.value(trace), files(ws.root))
            del ws
        (py_trace, py_files), (rs_trace, rs_files) = results['py'], results['rs']
        compared_steps += len(py_trace)
        compared_files += len(py_files)
        label = f'{kind}/{name}'
        if py_trace != rs_trace:
            differences += 1
            for step_py, step_rs in zip(py_trace, rs_trace):
                if step_py != step_rs:
                    print(f'DIFF {label} step {step_py[0]}:\n  py {json.dumps(step_py[1])[:600]}\n  rs {json.dumps(step_rs[1])[:600]}')
                    break
            else:
                print(f'DIFF {label}: {len(py_trace)} steps vs {len(rs_trace)}')
        elif py_files != rs_files:
            differences += 1
            print(f'DIFF {label} files:\n  py {py_files}\n  rs {rs_files}')
        else:
            stage = dict(py_trace)['stage']
            value = stage.get('value') or {}
            state = 'staged' if value.get('ok') else (value.get('reason') or stage.get('error') or (value.get('stdout') or '')[:90])
            print(f'same {label}: {len(py_trace)} steps, {len(py_files)} files ({state})', flush=True)
    print(f'cases {len(cases)}, steps {compared_steps}, files {compared_files}, differences {differences}, '
          f'{time.monotonic() - started:.0f} s, python {sys.version.split()[0]}')
    shutil.rmtree(scratch, ignore_errors=True)
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
