"""Differential run: Python 3.12 `developer_data` against the Rust crate `earendel-data`.

Run with the app's interpreter (decision D6), from the repository root:

    HOME=<scratch>/home PYTHONDONTWRITEBYTECODE=1 <app python3> -B tests/rust_port/data/differential.py \
        --bridge <target>/release/earendel-data-bridge --migrate <target>/release/earendel-migrate \
        --scratch <scratch dir>

Every scenario builds two identical scratch trees (`py/` and `rs/`), runs the same operations
on each side (Python in-process, Rust through `earendel-data-bridge`), and compares:
- every reply (result or error code), as canonical JSON (sorted keys, compact, ensure_ascii),
  with the side's root path and the random ids (`data-*`, `version-*`, `data-stage-*`,
  `receipt-*.tmp`) replaced by placeholders;
- the runner binary contract: `python -I -B -c RUNNER_SOURCE ...` against `earendel-migrate ...`
  (exit code and stdout);
- the resulting trees: every path (ids replaced), its type and permission bits, and the
  SHA-256 of every file (receipts after id replacement). Database bytes are compared exactly:
  both sides run SQLite 3.53.1 with aligned compile options, so no canonical dump is needed.

Nothing here touches a real database: all files are synthetic and live under --scratch.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
import developer_data as data  # noqa: E402

NAMESPACE = {'__name__': 'earendel_differential'}
exec(compile(data.RUNNER_SOURCE, '<immutable-sql-runner>', 'exec'), NAMESPACE)

SQL = '''CREATE TABLE contacts_new(id INTEGER PRIMARY KEY,name TEXT NOT NULL,
email TEXT NOT NULL,canonical_email TEXT NOT NULL);
INSERT INTO contacts_new SELECT id,name,email,lower(trim(email)) FROM contacts;
DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
CREATE UNIQUE INDEX contacts_canonical_email ON contacts(canonical_email);
'''
ROWS = [(1, ' Ada ', 'ADA@example.invalid'), (3, 'Zoë', ' zoe@example.invalid '),
        (9, 'Zero', 'zero@example.invalid')]
SLOW = '''UPDATE contacts SET name='changed';
WITH RECURSIVE count(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM count WHERE x<100000000)
SELECT sum(x) FROM count;'''

IDS = [(re.compile(r'data-stage-[0-9a-f]{32}'), 'data-stage-*'),
       (re.compile(r'data-[0-9a-f]{32}'), 'data-*'),
       (re.compile(r'version-[0-9a-f]{32}'), 'version-*'),
       (re.compile(r'receipt-[0-9a-f]{32}\.tmp'), 'receipt-*.tmp')]


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def normalize(text, root):
    text = text.replace(str(root), '{R}')
    for pattern, placeholder in IDS:
        text = pattern.sub(placeholder, text)
    return text


def tree(root):
    """(path, kind, mode, sha256) for every entry, ids replaced; receipts normalized."""
    rows = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(directory, name)
            info = os.lstat(path)
            rel = normalize(str(path.relative_to(root)), root)
            if stat.S_ISLNK(info.st_mode):
                rows.append((rel, 'link', 0, normalize(os.readlink(path), root)))
            elif stat.S_ISDIR(info.st_mode):
                rows.append((rel, 'dir', stat.S_IMODE(info.st_mode), ''))
            elif stat.S_ISREG(info.st_mode):
                if not info.st_mode & stat.S_IRUSR:
                    rows.append((rel, 'file', stat.S_IMODE(info.st_mode), 'unreadable'))
                    continue
                raw = path.read_bytes()
                if name.endswith('.json') or name.endswith('.tmp'):
                    raw = normalize(raw.decode('utf-8', 'replace'), root).encode()
                rows.append((rel, 'file', stat.S_IMODE(info.st_mode), hashlib.sha256(raw).hexdigest()))
            else:
                rows.append((rel, 'other', stat.S_IMODE(info.st_mode), ''))
    return sorted(rows)


class PySide:
    def __init__(self):
        self.stores, self.migrations = [], []

    def call(self, req):
        try:
            return {'ok': self._call(req)}
        except data.DataError as error:
            return {'error': str(error)}
        except OSError:
            return {'error': 'OSError'}
        except (TypeError, RecursionError) as error:
            return {'error': type(error).__name__}

    def _call(self, req):
        op = req['op']
        event = threading.Event()
        if req.get('cancel'):
            event.set()
        if op == 'store':
            self.stores.append(data.DataStore(req['root']))
            return len(self.stores) - 1
        if op == 'facts':
            return {'runner_sha256': data.RUNNER_SHA256, 'sqlite_version': sqlite3.sqlite_version,
                    'compile_options': [r[0] for r in sqlite3.connect(':memory:').execute(
                        'PRAGMA compile_options') if not r[0].startswith('COMPILER=')]}
        if op == 'read':
            raw, _ = data._read(req['path'], req['limit'], private=req.get('private', False),
                                sidecars=req.get('sidecars', False))
            return {'sha256': hashlib.sha256(raw).hexdigest(), 'size': len(raw)}
        if op == 'directory':
            return str(data._directory(req['path'], create=req.get('create', False)))
        if op == 'inspect_database':
            return data._inspect_database(req['path'])[0]
        if op == 'diagnostic':
            error = sqlite3.OperationalError(req['message'])
            if 'code' in req:
                error.sqlite_errorcode = req['code']
            if 'name' in req:
                error.sqlite_errorname = req['name']
            return NAMESPACE['sqlite_diagnostic'](error)
        store = self.stores[req.get('store', 0)]
        if op == 'inspect':
            return store.inspect(req['data_id'])
        if op == 'import':
            return store.import_selected(req['source'], closed_confirmed=req['closed'],
                                         cancel_event=event)
        if op == 'prepare':
            sql = req['sql'] if req['sql'] is not None else '\ud800;'
            m = store.prepare_migration(req['data_id'], sql, req['private'],
                                        expected_version=req['expected'], cancel_event=event)
            self.migrations.append(m)
            return {'migration': len(self.migrations) - 1, 'directory': str(m.directory),
                    'database': str(m.database), 'sql': str(m.sql), 'data_id': m.data_id,
                    'base_version': m.base_version, 'input_sha256': m.input_sha256,
                    'sql_sha256': m.sql_sha256}
        if op == 'rollback':
            return store.rollback(req['data_id'], cancel_event=event)
        m = self.migrations[req['migration']]
        if op == 'run_stage':
            return data.run_stage_for_test(m, cancel_event=event, seconds=req.get('seconds', 30))
        if op == 'verify':
            return store.verify_stage(m, req['execution'], cancel_event=event)
        if op == 'promote':
            return store.promote(m, req['execution'], cancel_event=event)
        if op == 'recover':
            return store.recover_promotion(m)
        if op == 'discard':
            return store.discard(m)
        raise AssertionError(op)


class RsSide:
    def __init__(self, bridge):
        self.process = subprocess.Popen([bridge], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True, encoding='ascii')

    def call(self, req):
        self.process.stdin.write(json.dumps(req) + '\n')
        self.process.stdin.flush()
        return self.process.stdout.readline().rstrip('\n')

    def close(self):
        self.process.stdin.close()
        self.process.wait(10)


def expand(value, root):
    if isinstance(value, str):
        return value.replace('{R}', str(root))
    if isinstance(value, dict):
        return {k: expand(v, root) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v, root) for v in value]
    return value


class Run:
    def __init__(self, args):
        self.args = args
        self.scratch = Path(args.scratch).resolve()
        self.cases = 0
        self.differences = []
        self.outcomes = set()
        self.env = {'HOME': str(self.scratch / 'home'), 'PYTHONDONTWRITEBYTECODE': '1',
                    'PATH': '/usr/bin:/bin'}

    def differ(self, scenario, what, py, rs):
        self.differences.append((scenario, what, py, rs))
        print('DIFF', scenario, what, '\n  py:', py[:400], '\n  rs:', rs[:400], flush=True)


class Scenario:
    """Two identical trees and a Python/Rust side each; ops run on both and are compared."""

    def __init__(self, run, name, setup):
        self.run, self.name = run, name
        base = run.scratch / 'trees' / re.sub(r'[^A-Za-z0-9_.-]', '_', name)[:80]
        if base.exists():
            shutil.rmtree(base)
        base.mkdir(parents=True, mode=0o700)
        self.roots = {'py': base / 'py', 'rs': base / 'rs'}
        for root in self.roots.values():
            root.mkdir(mode=0o700)
            setup(root)
        self.py, self.rs = PySide(), RsSide(run.args.bridge)
        self.last = {}

    def op(self, op, **req):
        """Run `op` on both sides; returns (py_reply, rs_reply) as Python values."""
        req['op'] = op
        py = self.py.call(expand(req, self.roots['py']))
        rs = self.rs.call(expand(req, self.roots['rs']))
        py_text = normalize(canonical(py), self.roots['py'])
        rs_text = normalize(rs, self.roots['rs'])
        self.run.outcomes.add(op + ' ' + py_text)
        self.run.cases += 1
        if py_text != rs_text:
            self.run.differ(self.name, op + ' ' + canonical(req)[:200], py_text, rs_text)
        return py, json.loads(rs)

    def each(self, function):
        for side in ('py', 'rs'):
            function(self.roots[side], side)

    def runner(self, pair, label, version=None, argv=None):
        """The runner binary contract on each side's stage; returns the executions."""
        executions = {}
        outputs = {}
        for side, reply in zip(('py', 'rs'), pair):
            fields = reply['ok']
            args = argv if argv is not None else [fields['database'], fields['sql'], fields['input_sha256'],
                                                  fields['sql_sha256'], str(fields['base_version'] if version is None else version)]
            args = [a.replace('{R}', str(self.roots[side])) for a in args]
            if side == 'py':
                command = [sys.executable, '-I', '-B', '-c', data.RUNNER_SOURCE, *args]
            else:
                command = [self.run.args.migrate, *args]
            done = subprocess.run(command, capture_output=True, timeout=120, env=self.run.env)
            outputs[side] = (done.returncode, normalize(done.stdout.decode(), self.roots[side]))
            self.run.outcomes.add('runner %r' % (outputs[side],))
            executions[side] = {'ok': done.returncode == 0, 'exit_code': done.returncode,
                                'cancelled': False, 'timed_out': False,
                                'stdout': done.stdout.decode(), 'stderr': ''}
        self.run.cases += 1
        if outputs['py'] != outputs['rs']:
            self.run.differ(self.name, 'runner ' + label, repr(outputs['py']), repr(outputs['rs']))
        return executions

    def finish(self):
        self.rs.close()
        trees = {side: tree(root) for side, root in self.roots.items()}
        self.run.cases += 1
        if trees['py'] != trees['rs']:
            py, rs = set(trees['py']), set(trees['rs'])
            self.run.differ(self.name, 'tree', repr(sorted(py - rs)), repr(sorted(rs - py)))


# ----------------------------------------------------------------------------- fixtures

def contacts(path, version=1, rows=ROWS, extra=''):
    connection = sqlite3.connect(path)
    connection.execute('PRAGMA user_version=' + str(version))
    connection.execute('CREATE TABLE contacts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT NOT NULL)')
    connection.executemany('INSERT INTO contacts VALUES(?,?,?)', rows)
    if extra:
        connection.executescript(extra)
    connection.commit()
    connection.close()


def workspace(root):
    (root / 'project').mkdir(mode=0o700)
    (root / 'private').mkdir(mode=0o700)
    contacts(root / 'selected.sqlite')


def database(script, version=1, page_size=None):
    def setup(root):
        workspace(root)
        path = root / 'candidate-source.sqlite'
        connection = sqlite3.connect(path)
        if page_size:
            connection.execute('PRAGMA page_size=' + str(page_size))
        connection.execute('PRAGMA user_version=' + str(version))
        connection.executescript(script)
        connection.commit()
        connection.close()
    return setup


# ----------------------------------------------------------------------------- scenarios

def imports(run):
    def plain(root):
        workspace(root)

    def case(name, prepare, source='{R}/selected.sqlite', closed=True, holder=None):
        def setup(root):
            workspace(root)
            prepare(root)
        sc = Scenario(run, 'import:' + name, setup)
        sc.op('store', root='{R}/project')
        held = []
        if holder:
            sc.each(lambda root, side: held.append(holder(root)))
        try:
            py, _ = sc.op('import', source=source, closed=closed)
            if 'ok' in py:
                sc.op_ids('inspect', sc.ids())
        finally:
            for connection in held:
                connection.close()
        sc.finish()

    nothing = lambda root: None  # noqa: E731
    case('normal', nothing)
    case('not_confirmed', nothing, closed=False)
    case('leaf_symlink', lambda r: (r / 'linked.sqlite').symlink_to(r / 'selected.sqlite'), '{R}/linked.sqlite')
    case('parent_symlink', lambda r: (r / 'alias').symlink_to(r, target_is_directory=True), '{R}/alias/selected.sqlite')
    case('hardlink', lambda r: os.link(r / 'selected.sqlite', r / 'hard.sqlite'))
    for suffix in ('-wal', '-shm', '-journal'):
        case('sidecar' + suffix, lambda r, s=suffix: (r / ('selected.sqlite' + s)).write_bytes(b''))
    case('sidecar_dir', lambda r: (r / 'selected.sqlite-wal').mkdir())
    case('sidecar_dangling_link', lambda r: (r / 'selected.sqlite-shm').symlink_to(r / 'missing'))
    case('oversize', lambda r: (r / 'huge.sqlite').open('wb').truncate(data.MAX_DB_BYTES + 1), '{R}/huge.sqlite')
    case('exact_limit_not_sqlite', lambda r: (r / 'limit.sqlite').open('wb').truncate(data.MAX_DB_BYTES), '{R}/limit.sqlite')
    case('empty', lambda r: (r / 'empty.sqlite').write_bytes(b''), '{R}/empty.sqlite')
    case('text_file', lambda r: (r / 'notes.sqlite').write_bytes(b'not sqlite'), '{R}/notes.sqlite')
    case('truncated', lambda r: (r / 't.sqlite').write_bytes((r / 'selected.sqlite').read_bytes()[:4096]), '{R}/t.sqlite')
    case('corrupt_page', lambda r: (r / 'c.sqlite').write_bytes(
        (r / 'selected.sqlite').read_bytes()[:4096] + b'\xff' * 4096), '{R}/c.sqlite')
    case('directory', lambda r: (r / 'dir.sqlite').mkdir(), '{R}/dir.sqlite')
    case('relative', nothing, 'selected.sqlite')
    case('dotdot', nothing, '{R}/project/../selected.sqlite')
    case('dot_and_slashes', nothing, '{R}/./project//../selected.sqlite')
    case('dot_components', nothing, '{R}/.//selected.sqlite')
    case('fifo', lambda r: os.mkfifo(r / 'pipe.sqlite'), '{R}/pipe.sqlite')
    case('unreadable', lambda r: (r / 'selected.sqlite').chmod(0o000))
    case('world_readable', lambda r: (r / 'selected.sqlite').chmod(0o644))
    case('missing', nothing, '{R}/missing.sqlite')
    case('missing_parent', nothing, '{R}/nowhere/selected.sqlite')
    case('root', nothing, '/')

    def wal_closed(root):
        connection = sqlite3.connect(root / 'wal.sqlite')
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('CREATE TABLE t(a)')
        connection.commit()
        connection.close()
    case('wal_mode_closed', wal_closed, '{R}/wal.sqlite')

    def wal_open(root):
        connection = sqlite3.connect(root / 'selected.sqlite')
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('INSERT INTO contacts VALUES(50,"a","b")')
        connection.commit()
        return connection
    case('wal_open_connection', nothing, holder=wal_open)

    def reserved(root):
        connection = sqlite3.connect(root / 'selected.sqlite', isolation_level=None)
        connection.execute('BEGIN IMMEDIATE')
        return connection
    case('locked_reserved_no_journal', nothing, holder=reserved)

    def pending(root):
        connection = sqlite3.connect(root / 'selected.sqlite', isolation_level=None)
        connection.execute('BEGIN IMMEDIATE')
        connection.execute("UPDATE contacts SET name='pending'")
        return connection
    case('locked_pending_write_journal', nothing, holder=pending)

    def exclusive(root):
        connection = sqlite3.connect(root / 'selected.sqlite', isolation_level=None)
        connection.execute('PRAGMA locking_mode=EXCLUSIVE')
        connection.execute('BEGIN EXCLUSIVE')
        return connection
    case('locked_exclusive', nothing, holder=exclusive)

    schemas = {
        'trigger': 'CREATE TABLE t(a); CREATE TRIGGER g AFTER INSERT ON t BEGIN SELECT 1; END;',
        'fts5': 'CREATE VIRTUAL TABLE v USING fts5(content);',
        'rtree': 'CREATE VIRTUAL TABLE r USING rtree(id, x0, x1);',
        'view_index': 'CREATE TABLE t(a,b); CREATE INDEX t_a ON t(a); CREATE VIEW w AS SELECT a FROM t;',
        'objects_64': ''.join('CREATE TABLE t%d(a);' % i for i in range(64)),
        'objects_65': ''.join('CREATE TABLE t%d(a);' % i for i in range(65)),
        'columns_64': 'CREATE TABLE t(' + ','.join('c%d' % i for i in range(64)) + ');',
        'columns_65': 'CREATE TABLE t(' + ','.join('c%d' % i for i in range(65)) + ');',
        'unicode_table': 'CREATE TABLE "Zoë"(a);',
        'space_column': 'CREATE TABLE t("a b");',
        'digit_table': 'CREATE TABLE "1t"(a);',
        'name_64': 'CREATE TABLE ' + 'a' * 64 + '(b);',
        'name_65': 'CREATE TABLE ' + 'a' * 65 + '(b);',
        'types_ok': 'CREATE TABLE t(a VARCHAR(10), b DECIMAL(10,2), c int unsigned, d, e "Big Int");',
        'type_quote': "CREATE TABLE t(a \"x'y\");",
        'type_dash': 'CREATE TABLE t(a "x-y");',
        'type_long': 'CREATE TABLE t(a ' + 'T' * 65 + ');',
        'type_unicode': 'CREATE TABLE t(a "Zoë");',
        'without_rowid': 'CREATE TABLE t(a PRIMARY KEY, b) WITHOUT ROWID; INSERT INTO t VALUES(1,2);',
        'autoincrement': 'CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT, a); INSERT INTO t(a) VALUES(1);',
        'strict': 'CREATE TABLE t(a INTEGER, b TEXT) STRICT;',
        'generated': 'CREATE TABLE t(a, b GENERATED ALWAYS AS (a*2));',
        'check_fk': 'CREATE TABLE p(id INTEGER PRIMARY KEY); CREATE TABLE c(p REFERENCES p(id) ON DELETE CASCADE, CHECK(p>0));',
        'composite_pk': 'CREATE TABLE t(a NOT NULL, b, PRIMARY KEY(b, a));',
        'empty_schema': '',
        'unicode_rows': "CREATE TABLE t(a); INSERT INTO t VALUES('Zoë 😀'), (x'00ff'), (1.5), (NULL);",
        'lower_create': 'create table t(a); create view v as select * from t;',
        'analyzed': 'CREATE TABLE t(a); CREATE INDEX i ON t(a); INSERT INTO t VALUES(1),(2); ANALYZE;',
    }
    for name, script in schemas.items():
        sc = Scenario(run, 'schema:' + name, database(script))
        sc.op('store', root='{R}/project')
        py, _ = sc.op('import', source='{R}/candidate-source.sqlite', closed=True)
        sc.finish()
    for version in (0, 2147483646, 2147483647, -1, -2147483648):
        sc = Scenario(run, 'schema:version_%d' % version, database('CREATE TABLE t(a);', version=version))
        sc.op('store', root='{R}/project')
        sc.op('import', source='{R}/candidate-source.sqlite', closed=True)
        sc.finish()
    for page_size in (512, 65536):
        sc = Scenario(run, 'schema:page_%d' % page_size, database('CREATE TABLE t(a); INSERT INTO t VALUES(1);', page_size=page_size))
        sc.op('store', root='{R}/project')
        sc.op('import', source='{R}/candidate-source.sqlite', closed=True)
        sc.finish()


MIGRATIONS = [
    SQL,
    SQL + '-- migration complete; no extra command',
    SQL + ' /* trailing ; block */ \n-- final line;\n',
    SQL + '-- first line\n/* second block */ -- last line',
    SQL + '-- comment\nSELECT 1', SQL + '/* block */ SELECT 1', SQL + '/* unfinished',
    'SELECT 1', 'SELECT 1;' * 64, 'SELECT 1;' * 65, ';', ';;', '-- c\n;', 'SELECT 1;;',
    "UPDATE contacts SET name='a;b' WHERE id=1; -- comment ;\nSELECT 1;",
    'SELEC 1;', 'SELECT (;', "SELECT 'abc;", 'SELECT 1; SELECT 2', 'SELECT 1;\x00SELECT 2;',
    "SELECT '\x00';", "UPDATE contacts SET name='Zoë 😀';",
    "ATTACH DATABASE 'elsewhere.sqlite' AS other;", 'DETACH DATABASE main;',
    'PRAGMA user_version=88;', 'PRAGMA table_info(contacts);', 'PRAGMA foreign_keys=ON;',
    'BEGIN;', 'COMMIT;', 'ROLLBACK;', 'SAVEPOINT evil;', 'RELEASE evil;', 'END;',
    "SELECT load_extension('evil');", "SELECT LOAD_EXTENSION('evil');",
    "SELECT * FROM contacts WHERE load_extension('x') IS NULL;",
    'CREATE TEMP TABLE evil(value TEXT);', 'CREATE TEMP VIEW v AS SELECT 1;',
    'CREATE TABLE t(a); CREATE TEMP TRIGGER g AFTER INSERT ON t BEGIN SELECT 1; END;',
    'CREATE TRIGGER evil AFTER INSERT ON contacts BEGIN DELETE FROM contacts; END;',
    'DROP TRIGGER IF EXISTS nothing;', 'CREATE VIRTUAL TABLE evil USING fts5(content);',
    'CREATE VIRTUAL TABLE r USING rtree(id, a, b);', 'DROP TABLE IF EXISTS nothing;',
    'VACUUM;', "VACUUM INTO 'export.sqlite';", 'REINDEX;', 'ANALYZE;',
    'CREATE INDEX contacts_name ON contacts(name); ANALYZE;',
    'CREATE VIEW names AS SELECT name FROM contacts;', 'CREATE INDEX i ON contacts(email); DROP INDEX i;',
    'ALTER TABLE contacts RENAME COLUMN name TO full_name;', "ALTER TABLE contacts ADD COLUMN note TEXT DEFAULT 'x';",
    'ALTER TABLE contacts DROP COLUMN email;', 'ALTER TABLE contacts RENAME TO people;',
    'ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL DEFAULT lower(trim(email));',
    'ALTER TABLE contacts ADD COLUMN canonical_email TEXT NOT NULL;',
    'CREATE UNIQUE INDEX u ON contacts(email);UPDATE contacts SET email=(SELECT email FROM contacts WHERE id=1) WHERE id=3;',
    'UPDATE contacts SET name=NULL WHERE id=1;', 'INSERT INTO contacts VALUES(1,"x","y");',
    'CREATE TABLE c(a CHECK(a>0)); INSERT INTO c VALUES(0);',
    'CREATE TABLE child(p REFERENCES contacts(id) ON DELETE CASCADE); INSERT INTO child VALUES(77); DELETE FROM contacts WHERE id=1;',
    'CREATE TABLE child(p REFERENCES contacts(id)); INSERT INTO child VALUES(1); DROP TABLE contacts;',
    'CREATE TABLE m(a); INSERT INTO m VALUES(sqrt(16)), (pi()), (ln(2));',
    'CREATE TABLE m(a); INSERT INTO m SELECT median(id) FROM contacts;',
    'CREATE TABLE m(a); INSERT INTO m SELECT percentile(id, 50) FROM contacts;',
    "CREATE TABLE m(a); INSERT INTO m VALUES(soundex('Robert'));",
    "CREATE TABLE m(a); INSERT INTO m VALUES(json_extract('{\"a\":[1,2]}', '$.a[1]')), (format('%05d', 42)), (upper('zoë'));",
    "CREATE TABLE m(a); INSERT INTO m VALUES(geopoly_area('[[0,0],[1,0],[1,1],[0,0]]'));",
    'CREATE TABLE large(value BLOB); INSERT INTO large VALUES(zeroblob(8388608));',
    'CREATE TABLE large(value BLOB); INSERT INTO large VALUES(zeroblob(8388609));',
    'CREATE TABLE large(value BLOB); INSERT INTO large VALUES(zeroblob(4000000)); INSERT INTO large VALUES(zeroblob(4000000));',
    'CREATE TABLE wide(' + ','.join('c%d' % i for i in range(65)) + ');',
    'SELECT CASE WHEN id=9 THEN abs(-9223372036854775808) ELSE 1 END FROM contacts ORDER BY id;',
    'SELECT abs(-9223372036854775808);',
    "UPDATE contacts SET name='x' RETURNING id;", 'EXPLAIN SELECT 1;', 'EXPLAIN QUERY PLAN SELECT * FROM contacts;',
    "SELECT * FROM pragma_table_info('contacts');", 'SELECT sqlite_version();',
    'CREATE TABLE "weird name"(a);', 'CREATE TABLE t2 AS SELECT * FROM contacts;',
    "INSERT INTO contacts VALUES(100,'a','b'); DELETE FROM contacts WHERE id=1;",
    'SELECT ' + 'PRIVATE_TOKEN' + ' FROM contacts;', 'SELECT * FROM missing_table;',
    'WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<1000) SELECT sum(x) FROM c;',
    "CREATE TABLE r(a); INSERT INTO r VALUES(random());SELECT 1;".replace('random()', '1'),
    'CREATE TABLE s(a);' * 40,
    "CREATE TABLE q(a TEXT); INSERT INTO q VALUES('it''s; fine');",
    '/* lead */ UPDATE contacts SET name = "double quoted";',
    'UPDATE contacts SET name = name || char(0) WHERE id = 1;',
]


def migrations(run):
    def plan(sc, sql, seconds=30, cancel=False, binary=True):
        py, _ = sc.op('import', source='{R}/selected.sqlite', closed=True)
        data_id = py['ok']['data_id']
        # Rust ids differ: refer to each side's id through inspect of the only area.
        ids = sc.ids()
        stage = sc.op_ids('prepare', ids, sql=sql, private='{R}/private', expected=1)
        if 'ok' not in stage[0]:
            return
        report, _ = sc.op('run_stage', migration=stage[0]['ok']['migration'], seconds=seconds, cancel=cancel)
        if report['ok'].get('ok') is True:
            execution = {'ok': True, 'exit_code': 0, 'cancelled': False, 'timed_out': False,
                         'stdout': json.dumps(report['ok']), 'stderr': ''}
            sc.op('verify', migration=stage[0]['ok']['migration'], execution=execution)
            promoted, _ = sc.op('promote', migration=stage[0]['ok']['migration'], execution=execution)
            sc.op_ids('inspect', ids)
            if 'ok' in promoted:
                sc.op_ids('rollback', ids)
            else:
                sc.op('discard', migration=stage[0]['ok']['migration'])
        else:
            sc.op('discard', migration=stage[0]['ok']['migration'])
        if binary:
            second = sc.op_ids('prepare', ids, sql=sql, private='{R}/private', expected=1)
            if 'ok' not in second[0]:
                return
            executions = sc.runner(second, sql[:60])
            sc.op_pair('verify', second, executions)
            sc.op('discard', migration=second[0]['ok']['migration'])
        del data_id

    for index, sql in enumerate(MIGRATIONS):
        sc = Scenario(run, 'migration:%03d' % index, workspace)
        sc.op('store', root='{R}/project')
        try:
            plan(sc, sql)
        except (KeyError, TypeError, IndexError):
            run.differ(sc.name, 'diverged: the sides took different paths', sql[:80], '')
        sc.finish()
    for label, kwargs in (('timeout', {'sql': SLOW, 'seconds': 0.01}), ('cancel', {'sql': SQL, 'cancel': True}),
                          ('negative_seconds', {'sql': SQL, 'seconds': -1}), ('zero_seconds', {'sql': SQL, 'seconds': 0})):
        sc = Scenario(run, 'migration:' + label, workspace)
        sc.op('store', root='{R}/project')
        plan(sc, binary=False, **kwargs)
        sc.finish()


def binary_contract(run):
    sc = Scenario(run, 'binary:contract', workspace)
    sc.op('store', root='{R}/project')
    sc.op('import', source='{R}/selected.sqlite', closed=True)
    ids = sc.ids()

    def stage(sql=SQL):
        return sc.op_ids('prepare', ids, sql=sql, private='{R}/private', expected=1)

    s = stage()
    sc.runner(s, 'wrong version', version=2)
    sc.runner(s, 'version +1', version='+1')
    sc.runner(s, 'version spaces', version=' 1 ')
    sc.runner(s, 'version underscore', version='0_1')
    sc.runner(s, 'version word', version='one')
    sc.runner(s, 'version huge', version='9' * 30)
    sc.runner(s, 'missing args', argv=['a', 'b'])
    sc.runner(s, 'no args', argv=[])
    # Bindings: wrong hashes, relative/missing paths.
    for label, mutate in (('input hash', lambda a: [a[0], a[1], '0' * 64, a[3], a[4]]),
                          ('sql hash', lambda a: [a[0], a[1], a[2], '0' * 64, a[4]]),
                          ('missing db', lambda a: [a[0] + '.missing', a[1], a[2], a[3], a[4]]),
                          ('db is sql', lambda a: [a[1], a[1], a[2], a[3], a[4]]),
                          ('extra args', lambda a: a + ['extra'])):
        executions = {}
        outputs = {}
        for side, reply in zip(('py', 'rs'), s):
            x = reply['ok']
            args = mutate([x['database'], x['sql'], x['input_sha256'], x['sql_sha256'], str(x['base_version'])])
            command = ([sys.executable, '-I', '-B', '-c', data.RUNNER_SOURCE, *args] if side == 'py'
                       else [run.args.migrate, *args])
            done = subprocess.run(command, capture_output=True, timeout=120, env=run.env)
            outputs[side] = (done.returncode, normalize(done.stdout.decode(), sc.roots[side]))
        run.cases += 1
        if outputs['py'] != outputs['rs']:
            run.differ(sc.name, 'runner ' + label, repr(outputs['py']), repr(outputs['rs']))
        del executions
    sc.op('discard', migration=s[0]['ok']['migration'])

    # Locked candidate: another connection holds RESERVED; the runner waits 250 ms then fails BUSY.
    s = stage()
    held = []
    for side, reply in zip(('py', 'rs'), s):
        connection = sqlite3.connect(reply['ok']['database'], isolation_level=None)
        connection.execute('BEGIN IMMEDIATE')
        held.append(connection)
    sc.runner(s, 'locked candidate')
    for connection in held:
        connection.close()
    sc.op('discard', migration=s[0]['ok']['migration'])

    # Candidate permissions and replaced SQL bytes (non-UTF-8, oversize) with matching hashes.
    s = stage()
    for reply in s:
        os.chmod(reply['ok']['database'], 0o644)
    sc.runner(s, 'candidate 0644')
    sc.op('discard', migration=s[0]['ok']['migration'])
    for label, raw in (('non-utf8 sql', b'SELECT 1;\xff\n'), ('surrogate utf8', b"SELECT '\xed\xa0\x80';"),
                       ('oversize sql', b'-' * (128 * 1024 + 1)), ('bom sql', b'\xef\xbb\xbfSELECT 1;')):
        s = stage()
        argvs = []
        for reply in s:
            path = Path(reply['ok']['sql'])
            path.chmod(0o600)
            path.write_bytes(raw)
            argvs.append(hashlib.sha256(raw).hexdigest())
        outputs = {}
        for side, reply, sql_hash in zip(('py', 'rs'), s, argvs):
            x = reply['ok']
            args = [x['database'], x['sql'], x['input_sha256'], sql_hash, '1']
            command = ([sys.executable, '-I', '-B', '-c', data.RUNNER_SOURCE, *args] if side == 'py'
                       else [run.args.migrate, *args])
            done = subprocess.run(command, capture_output=True, timeout=120, env=run.env)
            outputs[side] = (done.returncode, normalize(done.stdout.decode(), sc.roots[side]))
        run.cases += 1
        if outputs['py'] != outputs['rs']:
            run.differ(sc.name, 'runner ' + label, repr(outputs['py']), repr(outputs['rs']))
        sc.op('discard', migration=s[0]['ok']['migration'])
    sc.finish()


def receipts(run):
    """Tampered receipts: the same edit on both sides, then inspect/prepare/rollback."""

    def edit_json(function):
        def apply(path):
            value = json.loads(path.read_bytes())
            function(value)
            path.write_text(json.dumps(value))
        return apply

    def set_key(*keys, value):
        def f(receipt):
            target = receipt
            for key in keys[:-1]:
                target = target[key]
            target[keys[-1]] = value
        return f

    def delete(key):
        return lambda receipt: receipt.pop(key)

    raw_edits = {
        'invalid_json': lambda p: p.write_bytes(b'{'),
        'trailing_garbage': lambda p: p.write_bytes(p.read_bytes() + b' x'),
        'trailing_space': lambda p: p.write_bytes(p.read_bytes() + b' \n'),
        'utf8_bom': lambda p: p.write_bytes(b'\xef\xbb\xbf' + p.read_bytes()),
        'utf16': lambda p: p.write_bytes(p.read_bytes().decode().encode('utf-16')),
        'utf16le_nobom': lambda p: p.write_bytes(p.read_bytes().decode().encode('utf-16-le')),
        'utf32': lambda p: p.write_bytes(p.read_bytes().decode().encode('utf-32')),
        'empty': lambda p: p.write_bytes(b''),
        'oversize': lambda p: p.write_bytes(p.read_bytes() + b' ' * (128 * 1024)),
        'deep_list_ok_depth': lambda p: p.write_bytes(b'[' * 9900 + b']' * 9900),
        'deep_list_too_deep': lambda p: p.write_bytes(b'[' * 10100 + b']' * 10100),
        'deep_dict_too_deep': lambda p: p.write_bytes(b'{"a":' * 10100 + b'1' + b'}' * 10100),
        'int_5000_digits': lambda p: p.write_bytes(p.read_bytes().replace(b'"generation":1', b'"generation":' + b'1' * 5000)),
        'nan_metadata': lambda p: p.write_bytes(p.read_bytes().replace(b'"row_count":3', b'"row_count":NaN')),
        'duplicate_keys_last_wins_bad': lambda p: p.write_bytes(p.read_bytes().replace(b'"format":1', b'"format":1,"format":2')),
        'duplicate_keys_last_wins_good': lambda p: p.write_bytes(p.read_bytes().replace(b'"format":1', b'"format":2,"format":1')),
        'lone_surrogate_key': lambda p: p.write_bytes(p.read_bytes().replace(b'{"current"', b'{"\\ud800":1,"current"')),
        'escaped_ascii': lambda p: p.write_bytes(p.read_bytes().replace(b'"format"', b'"\\u0066ormat"')),
        'permissions_0644': lambda p: p.chmod(0o644),
        'symlink': lambda p: (p.rename(p.with_name('real.json')), p.symlink_to(p.with_name('real.json'))),
    }
    json_edits = {
        'extra_key': set_key('secret', value='unexpected'),
        'missing_key': delete('migration'),
        'format_float': set_key('format', value=1.0),
        'format_true': set_key('format', value=True),
        'format_2': set_key('format', value=2),
        'format_str': set_key('format', value='1'),
        'generation_0': set_key('generation', value=0),
        'generation_true': set_key('generation', value=True),
        'generation_float': set_key('generation', value=1.0),
        'generation_big': set_key('generation', value=2 ** 70),
        'data_id_other': set_key('data_id', value='data-' + '0' * 32),
        'original_upper': set_key('original_sha256', value='A' * 64),
        'original_int': set_key('original_sha256', value=1),
        'current_null': set_key('current', value=None),
        'current_list': set_key('current', value=['file', 'metadata']),
        'current_bad_file': set_key('current', 'file', value='version-x.sqlite'),
        'current_file_slash': set_key('current', 'file', value='../version-' + '0' * 32 + '.sqlite'),
        'current_missing_file': set_key('current', 'file', value='version-' + '0' * 32 + '.sqlite'),
        'row_count_float': set_key('current', 'metadata', 'tables', 0, 'row_count', value=3.0),
        'not_null_int': set_key('current', 'metadata', 'tables', 0, 'columns', 0, 'not_null', value=0),
        'primary_true': set_key('current', 'metadata', 'tables', 0, 'columns', 0, 'primary_key', value=True),
        'size_float_big': set_key('current', 'metadata', 'size', value=1e300),
        'metadata_extra': set_key('current', 'metadata', 'extra', value=1),
        'previous_false': set_key('previous', value=False),
        'previous_empty_dict': set_key('previous', value={}),
        'previous_same_as_current': lambda r: r.__setitem__('previous', dict(r['current'])),
        'migration_list': set_key('migration', value=['data_id', 'base_version', 'input_sha256', 'sql_sha256', 'runner_sha256']),
        'migration_valid': lambda r: r.__setitem__('migration', {'data_id': r['data_id'], 'base_version': 1,
            'input_sha256': 'a' * 64, 'sql_sha256': 'b' * 64, 'runner_sha256': 'c' * 64}),
        'migration_float_version': lambda r: r.__setitem__('migration', {'data_id': r['data_id'], 'base_version': 1.0,
            'input_sha256': 'a' * 64, 'sql_sha256': 'b' * 64, 'runner_sha256': 'c' * 64}),
        'migration_version_limit': lambda r: r.__setitem__('migration', {'data_id': r['data_id'], 'base_version': 2147483647,
            'input_sha256': 'a' * 64, 'sql_sha256': 'b' * 64, 'runner_sha256': 'c' * 64}),
        'unicode_escape_value': set_key('original_sha256', value='é' * 64),
    }
    edits = {**{k: v for k, v in raw_edits.items()}, **{k: edit_json(v) for k, v in json_edits.items()}}
    for name, edit in edits.items():
        sc = Scenario(run, 'receipt:' + name, workspace)
        sc.op('store', root='{R}/project')
        sc.op('import', source='{R}/selected.sqlite', closed=True)
        ids = sc.ids()
        sc.each(lambda root, side: edit(sc.area(root) / 'receipt.json'))
        sc.op_ids('inspect', ids)
        stage = sc.op_ids('prepare', ids, sql=SQL, private='{R}/private', expected=1)
        if 'ok' in stage[0]:
            report, _ = sc.op('run_stage', migration=stage[0]['ok']['migration'])
            execution = {'ok': True, 'exit_code': 0, 'cancelled': False, 'timed_out': False,
                         'stdout': json.dumps(report['ok']), 'stderr': ''}
            sc.op('promote', migration=stage[0]['ok']['migration'], execution=execution)
            sc.op_ids('inspect', ids)
            sc.op_ids('rollback', ids)
            sc.op_ids('inspect', ids)
        else:
            sc.op_ids('rollback', ids)
        sc.finish()
    # Version files changed under a valid receipt.
    for name, edit in (('version_rewritten', lambda p: p.write_bytes(p.read_bytes()[:-1] + b'\x01')),
                       ('version_sidecar', lambda p: p.with_name(p.name + '-journal').write_bytes(b'x')),
                       ('version_0644', lambda p: p.chmod(0o644)),
                       ('version_missing', lambda p: p.unlink())):
        sc = Scenario(run, 'receipt:' + name, workspace)
        sc.op('store', root='{R}/project')
        sc.op('import', source='{R}/selected.sqlite', closed=True)
        ids = sc.ids()
        sc.each(lambda root, side: edit(next(sc.area(root).glob('version-*.sqlite'))))
        sc.op_ids('inspect', ids)
        sc.op_ids('prepare', ids, sql=SQL, private='{R}/private', expected=1)
        sc.finish()


def store_rules(run):
    def setup_with(extra):
        def setup(root):
            workspace(root)
            extra(root)
        return setup
    for name, extra, root in (
            ('symlinked_root', lambda r: (r / 'alias').symlink_to(r / 'project'), '{R}/alias'),
            ('file_root', lambda r: (r / 'file').write_bytes(b''), '{R}/file'),
            ('missing_root', lambda r: None, '{R}/missing'),
            ('internal_0755', lambda r: (r / 'project/.earendel').mkdir(mode=0o755), '{R}/project'),
            ('internal_file', lambda r: (r / 'project/.earendel').write_bytes(b''), '{R}/project'),
            ('data_symlink', lambda r: ((r / 'project/.earendel').mkdir(mode=0o700),
                                        (r / 'project/.earendel/data').symlink_to(r / 'private')), '{R}/project'),
            ('relative_root', lambda r: None, 'project')):
        sc = Scenario(run, 'store:' + name, setup_with(extra))
        sc.op('store', root=root)
        sc.finish()

    sc = Scenario(run, 'store:ids_and_stages', setup_with(lambda r: ((r / 'project/src').mkdir(mode=0o700),
        (r / 'project/.earendel-tmp').mkdir(mode=0o700), (r / 'project/.earendel-tmp/deep').mkdir(mode=0o700),
        (r / 'open').mkdir(mode=0o755), (r / 'linked').symlink_to(r / 'private'))))
    sc.op('store', root='{R}/project')
    sc.op('import', source='{R}/selected.sqlite', closed=True)
    ids = sc.ids()
    for bad in ('data-' + 'A' * 32, 'data-' + '0' * 31, 'data-' + '0' * 32 + '\n', 'Data-' + '0' * 32,
                'data-' + '0' * 32, '', '../data'):
        sc.op('inspect', data_id=bad)
        sc.op('rollback', data_id=bad)
    sc.op_ids('rollback', ids)  # previous_unavailable
    for private in ('{R}/project', '{R}/project/src', '{R}/project/.earendel/data', '{R}/project/.earendel-tmp',
                    '{R}/project/.earendel-tmp/deep', '{R}/open', '{R}/linked', '{R}/missing', 'private',
                    '{R}/private/../private', '{R}/./private'):
        stage = sc.op_ids('prepare', ids, sql=SQL, private=private, expected=1)
        if 'ok' in stage[0]:
            sc.op('discard', migration=stage[0]['ok']['migration'])
    for sql, expected in ((None, 1), ('', 1), (' ' * (128 * 1024 + 1), 1), (' ' * (128 * 1024), 1), (SQL, 2),
                          (SQL, 0), (SQL, -1)):
        stage = sc.op_ids('prepare', ids, sql=sql, private='{R}/private', expected=expected)
        if 'ok' in stage[0]:
            sc.op('discard', migration=stage[0]['ok']['migration'])
    sc.op_ids('prepare', ids, sql=SQL, private='{R}/private', expected=1, cancel=True)
    sc.op('import', source='{R}/selected.sqlite', closed=True, cancel=True)

    # Locks across store instances and lock-file tampering.
    first = sc.op_ids('prepare', ids, sql=SQL, private='{R}/private', expected=1)
    sc.op('store', root='{R}/project')
    sc.op_ids('prepare', ids, sql=SQL, private='{R}/private', expected=1, store=1)
    sc.op_ids('rollback', ids, store=1)
    sc.op('recover', migration=first[0]['ok']['migration'])
    report, _ = sc.op('run_stage', migration=first[0]['ok']['migration'])
    good = {'ok': True, 'exit_code': 0, 'cancelled': False, 'timed_out': False,
            'stdout': json.dumps(report['ok']), 'stderr': ''}
    forged = [
        {}, [], 'x', dict(good, ok=1), dict(good, exit_code=0.0), dict(good, exit_code=False),
        dict(good, exit_code='0'), dict(good, cancelled=0), dict(good, cancelled=''), dict(good, cancelled=[0]),
        dict(good, timed_out=None), dict(good, stdout='\ufeff' + good['stdout']), dict(good, stdout=1),
        {k: v for k, v in good.items() if k != 'stdout'}, dict(good, stdout='[' * 10100 + ']' * 10100),
        dict(good, stdout=good['stdout'].replace('"user_version": 2', '"user_version": 2.0')),
        dict(good, stdout=good['stdout'].replace('"user_version": 2', '"user_version": true')),
        dict(good, stdout=good['stdout'].replace('"ok": true', '"ok": 1')),
        dict(good, stdout=good['stdout'][:-1] + ', "extra": 1}'),
        dict(good, stdout=good['stdout'] + ' '), dict(good, stdout='NaN'),
        dict(good, stdout=json.dumps([k for k in report['ok']])),
    ]
    for execution in forged:
        sc.op('verify', migration=first[0]['ok']['migration'], execution=execution)
    sc.op('verify', migration=first[0]['ok']['migration'], execution=good)
    sc.op('promote', migration=first[0]['ok']['migration'], execution=good, cancel=True)
    sc.op('promote', migration=first[0]['ok']['migration'], execution=good)
    sc.op('promote', migration=first[0]['ok']['migration'], execution={})  # replay
    sc.op('discard', migration=first[0]['ok']['migration'])
    sc.op('recover', migration=first[0]['ok']['migration'])
    sc.op_ids('rollback', ids, cancel=True)
    sc.op_ids('rollback', ids, store=1)
    sc.op_ids('inspect', ids, store=1)
    sc.each(lambda root, side: (sc.area(root) / 'lock').chmod(0o644))
    sc.op_ids('rollback', ids)
    sc.each(lambda root, side: ((sc.area(root) / 'lock').unlink(), (sc.area(root) / 'lock').symlink_to(root / 'selected.sqlite')))
    sc.op_ids('rollback', ids)
    sc.each(lambda root, side: ((sc.area(root) / 'lock').unlink(), (sc.area(root) / 'lock').mkdir()))
    sc.op_ids('rollback', ids)
    sc.finish()


def stage_tamper(run):
    """Stage files changed between the runner and verify/promote."""
    edits = {
        'sql_rewritten_same_bytes': lambda m: Path(m['sql']).write_bytes(Path(m['sql']).read_bytes()),
        'sql_changed': lambda m: Path(m['sql']).write_text(SQL + 'SELECT 42;'),
        'candidate_replaced_same_bytes': lambda m: (Path(m['directory'], 'r.sqlite').write_bytes(Path(m['database']).read_bytes()),
                                                    Path(m['directory'], 'r.sqlite').chmod(0o600),
                                                    Path(m['directory'], 'r.sqlite').replace(m['database'])),
        'candidate_hardlink': lambda m: os.link(m['database'], Path(m['directory'], 'hard.sqlite')),
        'candidate_journal': lambda m: Path(m['database'] + '-journal').write_bytes(b'pending'),
        'candidate_0644': lambda m: os.chmod(m['database'], 0o644),
        'candidate_removed': lambda m: os.unlink(m['database']),
        'sql_removed': lambda m: os.unlink(m['sql']),
        'receipt_rewritten': lambda m: None,
    }
    for name, edit in edits.items():
        sc = Scenario(run, 'stage:' + name, workspace)
        sc.op('store', root='{R}/project')
        sc.op('import', source='{R}/selected.sqlite', closed=True)
        ids = sc.ids()
        stage = sc.op_ids('prepare', ids, sql=SQL, private='{R}/private', expected=1)
        report, _ = sc.op('run_stage', migration=stage[0]['ok']['migration'])
        execution = {'ok': True, 'exit_code': 0, 'cancelled': False, 'timed_out': False,
                     'stdout': json.dumps(report['ok']), 'stderr': ''}
        for side, reply in zip(('py', 'rs'), stage):
            fields = {k: (v.replace('{R}', str(sc.roots[side])) if isinstance(v, str) else v)
                      for k, v in reply['ok'].items()}
            if name == 'receipt_rewritten':
                receipt = sc.area(sc.roots[side]) / 'receipt.json'
                receipt.write_bytes(receipt.read_bytes() + b' ')
            else:
                edit(fields)
        sc.op('verify', migration=stage[0]['ok']['migration'], execution=execution)
        sc.op('promote', migration=stage[0]['ok']['migration'], execution=execution)
        sc.op_ids('inspect', ids)
        sc.op('discard', migration=stage[0]['ok']['migration'])
        sc.finish()


def direct(run):
    def setup(root):
        workspace(root)
        for name, script in (('plain', 'CREATE TABLE t(a);'), ('view', 'CREATE TABLE t(a); CREATE VIEW v AS SELECT a FROM t;'),
                             ('trigger', 'CREATE TABLE t(a); CREATE TRIGGER g AFTER INSERT ON t BEGIN SELECT 1; END;')):
            path = root / (name + '.sqlite')
            connection = sqlite3.connect(path)
            connection.executescript(script)
            connection.close()
            path.chmod(0o600)
        (root / 'private.bin').write_bytes(b'x' * 100)
        (root / 'private.bin').chmod(0o600)
        (root / 'open.bin').write_bytes(b'x' * 100)
        (root / 'made').mkdir(mode=0o700)
        (root / 'made755').mkdir(mode=0o755)
    sc = Scenario(run, 'direct', setup)
    for path in ('{R}/private.bin', '{R}/open.bin', '{R}/missing', '{R}/made', 'relative', '{R}/../x', '{R}/plain.sqlite'):
        for limit in (99, 100, 1000):
            for private in (False, True):
                sc.op('read', path=path, limit=limit, private=private, sidecars=True)
    for path, create in (('{R}/made', False), ('{R}/made755', False), ('{R}/new', False), ('{R}/new', True),
                         ('{R}/new', True), ('{R}/open.bin', False), ('{R}/x/y', True), ('/', False)):
        sc.op('directory', path=path, create=create)
    for name in ('plain', 'view', 'trigger', 'missing'):
        sc.op('inspect_database', path='{R}/%s.sqlite' % name)
    codes = [None, True, False, 0, 1, 5, 9, 13, 19, 23, 264, 275, 787, 1299, 1555, 2067, 2579, 65535, 65536, -1,
             1.0, '1', 8458, 99999, 2 ** 70]
    names = [None, 'SQLITE_ERROR', 'SQLITE_CONSTRAINT_UNIQUE', 'SQLITE_CONSTRAINT', 'SQLITE_ERROR_X', 'SQLITE_OK',
             'sqlite_error', 'SQLITE_AUTH', 'SQLITE_' + 'A' * 60, 'SQLITE_BUSY_TIMEOUT', 'SQLITE_DONE', 1, 'SQLITE_NOTICE_RECOVER_WAL',
             'SQLITE_IOERR_CORRUPTFS']
    messages = ['syntax error', 'near "x": syntax error', 'incomplete input', 'NOT AUTHORIZED TO USE FUNCTION: LOAD_EXTENSION',
                'Cannot add a NOT NULL column with default value NULL', '\u017fyntax error', 'x', '', 'SYNTAX ERROR',
                'not authorized', 'near "Straße": syntax error', '\u0130ncomplete input']
    for code in codes:
        for name in names:
            for message in messages:
                req = {'message': message}
                if code is not None:
                    req['code'] = code
                if name is not None:
                    req['name'] = name
                sc.op('diagnostic', **req)
    sc.finish()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--bridge', required=True)
    parser.add_argument('--migrate', required=True)
    parser.add_argument('--scratch', required=True)
    args = parser.parse_args()
    run = Run(args)
    (run.scratch / 'home').mkdir(parents=True, exist_ok=True)
    facts = Scenario(run, 'facts', lambda root: None)
    py, rs = facts.op('facts')
    facts.finish()
    print('sqlite', py['ok']['sqlite_version'], 'runner', py['ok']['runner_sha256'][:12], flush=True)
    for group in (imports, migrations, binary_contract, receipts, store_rules, stage_tamper, direct):
        before = run.cases
        try:
            group(run)
        except (KeyError, TypeError, IndexError) as error:
            run.differ(group.__name__, 'diverged: group aborted', repr(error), '')
        print('%-16s %6d cases' % (group.__name__, run.cases - before), flush=True)
    errors = sorted({o.split('"error":"')[1].split('"')[0] for o in run.outcomes if '"error":"' in o})
    reasons = sorted({o.split('"reason":"')[1].split('"')[0] for o in run.outcomes if '"reason":"' in o})
    categories = sorted({o.split('"category":"')[1].split('"')[0] for o in run.outcomes if '"category":"' in o})
    print('distinct outcomes', len(run.outcomes))
    print('error codes', ' '.join(errors))
    print('runner reasons', ' '.join(reasons))
    print('diagnostic categories', ' '.join(categories))
    print('total %d cases, %d differences' % (run.cases, len(run.differences)))
    shutil.rmtree(run.scratch / 'trees', ignore_errors=True)
    return 1 if run.differences else 0


# Scenario helpers that need each side's own data id.

def _area(self, root):
    return next((root / 'project/.earendel/data').glob('data-*'))


def _ids(self):
    """Each side's data ids, in creation order (receipt mtime)."""
    out = {}
    for side, root in self.roots.items():
        areas = sorted((root / 'project/.earendel/data').glob('data-*'), key=lambda p: (p.stat().st_birthtime, p.stat().st_ino))
        out[side] = [p.name for p in areas]
    return out


def _op_ids(self, op, ids, index=-1, **req):
    """Like op(), with `data_id` set to each side's own id."""
    req['op'] = op
    replies = []
    texts = []
    for side, call in (('py', self.py.call), ('rs', self.rs.call)):
        side_req = expand(dict(req, data_id=ids[side][index] if ids[side] else 'data-' + '0' * 32), self.roots[side])
        reply = call(side_req)
        if side == 'py':
            replies.append(reply)
            texts.append(normalize(canonical(reply), self.roots[side]))
            self.run.outcomes.add(op + ' ' + texts[-1])
        else:
            replies.append(json.loads(reply))
            texts.append(normalize(reply, self.roots[side]))
    self.run.cases += 1
    if texts[0] != texts[1]:
        self.run.differ(self.name, op + ' ' + canonical(req)[:200], texts[0], texts[1])
    return replies


def _op_pair(self, op, pair, executions):
    """verify/promote with each side's own runner execution."""
    replies, texts = [], []
    for side, call, reply in (('py', self.py.call, pair[0]), ('rs', self.rs.call, pair[1])):
        req = {'op': op, 'migration': reply['ok']['migration'], 'execution': executions[side]}
        out = call(req)
        if side == 'py':
            replies.append(out)
            texts.append(normalize(canonical(out), self.roots[side]))
        else:
            replies.append(json.loads(out))
            texts.append(normalize(out, self.roots[side]))
    self.run.cases += 1
    if texts[0] != texts[1]:
        self.run.differ(self.name, op + ' (runner execution)', texts[0], texts[1])
    return replies


Scenario.area = _area
Scenario.ids = _ids
Scenario.op_ids = _op_ids
Scenario.op_pair = _op_pair

if __name__ == '__main__':
    sys.exit(main())
