"""Host-owned, copied SQLite data. This module never launches a process.

Native selection/authorization and a genuinely closed source are caller
preconditions. Absence of sidecars cannot establish that a database is closed.
The caller runs Migration.argv() through the existing probed sandbox, with
write access to Migration.directory ONLY, and reaps it before verify/promote.
Ordinary project checks must not call promote: it is a separate final host
action after job review. SQL is data, never Python or shell code.

Ordinary tables/indexes and views are supported; triggers and virtual tables
and temporary schema objects are rejected. Data files/receipts live in
.earendel/data, outside source ZIPs. Host must freeze the SQL source hash again
after review and compare it to Migration.sql_sha256 before promote().
Immutable version files plus one atomic receipt pointer preserve old copies
even when publication fails. Receipts contain schema/counts, never row values.
"""

from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading
import uuid

MAX_DB_BYTES = 8 * 1024 * 1024
MAX_SQL_BYTES = 128 * 1024
MAX_STATEMENTS = 64
MAX_SECONDS = 30
_ID = re.compile(r'data-[0-9a-f]{32}\Z')
_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,63}\Z')
_VERSION_FILE = re.compile(r'version-[0-9a-f]{32}\.sqlite\Z')


class DataError(ValueError):
    """Closed, safe reason code; never includes source paths, SQL or row data."""


def _cancel(event):
    if event is not None and event.is_set():
        raise DataError('cancelled')


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _object_identity(info):
    return _identity(info)[:5]


def _parent(path):
    """Walk the literal absolute path with directory descriptors: no symlinks."""
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise DataError('unsafe_path')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in path.parts[1:-1]:
            next_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                              dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd, path.name
    except OSError:
        os.close(fd)
        raise DataError('unsafe_path') from None


def _check_file(info, private=False):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        raise DataError('unsafe_file')
    if private and stat.S_IMODE(info.st_mode) != 0o600:
        raise DataError('unsafe_permissions')


def _read(path, limit, *, private=False, sidecars=False, cancel_event=None):
    parent, name = _parent(path)
    fd = None
    try:
        def no_sidecars():
            if sidecars:
                for suffix in ('-wal', '-shm', '-journal'):
                    try:
                        os.stat(name + suffix, dir_fd=parent, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    raise DataError('sqlite_sidecar')
        no_sidecars()
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        before = os.fstat(fd)
        _check_file(before, private)
        if not 0 < before.st_size <= limit:
            raise DataError('file_limit')
        chunks = []
        size = 0
        while True:
            _cancel(cancel_event)
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                raise DataError('file_limit')
            chunks.append(chunk)
        raw = b''.join(chunks)
        os.lseek(fd, 0, os.SEEK_SET)
        digest = hashlib.sha256()
        while True:
            _cancel(cancel_event)
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            digest.update(chunk)
        after = os.fstat(fd)
        linked = os.stat(name, dir_fd=parent, follow_symlinks=False)
        no_sidecars()
        if (_identity(before) != _identity(after) or _identity(before) != _identity(linked)
                or len(raw) != before.st_size or digest.hexdigest() != _hash(raw)):
            raise DataError('file_changed')
        # Re-open the path, checking that a replaced ancestor did not redirect it.
        second_parent, second_name = _parent(path)
        try:
            current = os.stat(second_name, dir_fd=second_parent, follow_symlinks=False)
            if _identity(current) != _identity(before):
                raise DataError('file_changed')
        finally:
            os.close(second_parent)
        return raw, _identity(before)
    except OSError:
        raise DataError('unsafe_file') from None
    finally:
        if fd is not None:
            os.close(fd)
        os.close(parent)


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _directory(path, *, create=False):
    parent, name = _parent(path)
    try:
        if create:
            try:
                os.mkdir(name, 0o700, dir_fd=parent)
            except FileExistsError:
                pass
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise DataError('unsafe_directory')
        finally:
            os.close(fd)
    except OSError:
        raise DataError('unsafe_directory') from None
    finally:
        os.close(parent)
    return Path(path)


def _write_new(path, raw):
    parent, name = _parent(path)
    fd = None
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=parent)
        with os.fdopen(fd, 'wb') as stream:
            fd = None
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(parent)
    except OSError:
        raise DataError('write_failed') from None
    finally:
        if fd is not None:
            os.close(fd)
        os.close(parent)


def _publish(path, receipt, *, cancel_event=None):
    """Only the pointer is replaced; existing databases are never overwritten."""
    parent, name = _parent(path)
    temporary = 'receipt-' + uuid.uuid4().hex + '.tmp'
    fd = None
    try:
        _cancel(cancel_event)
        raw = json.dumps(receipt, sort_keys=True, separators=(',', ':')).encode('ascii')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=parent)
        with os.fdopen(fd, 'wb') as stream:
            fd = None
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        _cancel(cancel_event)
        os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
    except OSError:
        # Keep the new version and staging files: publication may be ambiguous
        # after replace. A fresh inspect() resolves the authoritative pointer.
        raise DataError('receipt_publication_failed') from None
    finally:
        if fd is not None:
            os.close(fd)
        os.close(parent)


def _inspect_database(path):
    raw, identity = _read(path, MAX_DB_BYTES, private=True, sidecars=True)
    if raw[:16] != b'SQLite format 3\x00':
        raise DataError('invalid_sqlite')
    connection = None
    try:
        connection = sqlite3.connect(Path(path).as_uri() + '?mode=ro&immutable=1', uri=True)
        connection.enable_load_extension(False)
        if connection.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise DataError('invalid_sqlite')
        version = connection.execute('PRAGMA user_version').fetchone()[0]
        if not 0 <= version < 2147483647:
            raise DataError('version_limit')
        objects = connection.execute(
            "SELECT type,name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        if len(objects) > 64:
            raise DataError('schema_limit')
        tables = []
        for kind, name, sql in objects:
            if not _NAME.fullmatch(name):
                raise DataError('schema_identifier')
            if kind == 'trigger' or (sql and re.match(r'\s*CREATE\s+VIRTUAL\s+TABLE\b', sql, re.I)):
                raise DataError('unsupported_schema')
            if kind not in ('table', 'index', 'view'):
                raise DataError('unsupported_schema')
            if kind != 'table':
                continue
            columns = []
            for _, column, declared, not_null, default, primary in connection.execute(
                    'PRAGMA table_info("' + name + '")'):
                if (not _NAME.fullmatch(column) or len(declared) > 64
                        or not re.fullmatch(r'[A-Za-z0-9_ (),]*', declared)):
                    raise DataError('schema_identifier')
                columns.append({'name': column, 'type': declared.upper(),
                                'not_null': bool(not_null), 'primary_key': int(primary)})
            if not columns or len(columns) > 64:
                raise DataError('schema_limit')
            count = connection.execute('SELECT COUNT(*) FROM "' + name + '"').fetchone()[0]
            tables.append({'name': name, 'columns': columns, 'row_count': count})
        schema_hash = _hash(json.dumps([(a, b, c) for a, b, c in objects],
                                      separators=(',', ':')).encode('utf-8'))
    except (sqlite3.Error, UnicodeError, OverflowError):
        raise DataError('invalid_sqlite') from None
    finally:
        if connection is not None:
            connection.close()
    again, current_identity = _read(path, MAX_DB_BYTES, private=True, sidecars=True)
    if identity != current_identity or raw != again:
        raise DataError('file_changed')
    return {'sha256': _hash(raw), 'size': len(raw), 'user_version': version,
            'schema_sha256': schema_hash, 'tables': tables}, identity


# Executed verbatim by the host-owned sandbox command. It does not import the
# mutable project, execute Python from it, emit row values, or launch children.
RUNNER_SOURCE = r'''
import hashlib, json, os, sqlite3, stat, sys, time

def sqlite_diagnostic(error):
    # Engine attributes are inert constants. Messages may contain SQL tokens,
    # table/column identifiers, row values or paths: inspect only to classify,
    # never return them or a substring. No near-token extraction is needed.
    code = getattr(error, 'sqlite_errorcode', None)
    name = getattr(error, 'sqlite_errorname', None)
    if type(code) is not int or not 0 < code <= 65535:
        code = None
    allowed_names = ('SQLITE_ERROR', 'SQLITE_INTERNAL', 'SQLITE_PERM', 'SQLITE_ABORT',
        'SQLITE_BUSY', 'SQLITE_LOCKED', 'SQLITE_NOMEM', 'SQLITE_READONLY',
        'SQLITE_INTERRUPT', 'SQLITE_IOERR', 'SQLITE_CORRUPT', 'SQLITE_NOTFOUND',
        'SQLITE_FULL', 'SQLITE_CANTOPEN', 'SQLITE_PROTOCOL', 'SQLITE_EMPTY',
        'SQLITE_SCHEMA', 'SQLITE_TOOBIG', 'SQLITE_CONSTRAINT', 'SQLITE_MISMATCH',
        'SQLITE_MISUSE', 'SQLITE_NOLFS', 'SQLITE_AUTH', 'SQLITE_FORMAT',
        'SQLITE_RANGE', 'SQLITE_NOTADB', 'SQLITE_NOTICE', 'SQLITE_WARNING')
    if (not isinstance(name, str) or len(name) > 64 or
            not any(name == base or name.startswith(base + '_') for base in allowed_names) or
            getattr(sqlite3, name, None) != code or code is None):
        name = None
    base_code = code & 255 if code is not None else None
    message = str(error).casefold()
    category = 'sqlite_error'
    if code == getattr(sqlite3, 'SQLITE_CONSTRAINT_NOTNULL', 1299):
        category = 'constraint_not_null'
    elif code in (getattr(sqlite3, 'SQLITE_CONSTRAINT_UNIQUE', 2067),
                  getattr(sqlite3, 'SQLITE_CONSTRAINT_PRIMARYKEY', 1555)):
        category = 'constraint_unique'
    elif base_code == sqlite3.SQLITE_CONSTRAINT:
        category = 'constraint_other'
    elif base_code == sqlite3.SQLITE_AUTH or message == 'not authorized to use function: load_extension':
        category = 'forbidden_operation'
    elif base_code == sqlite3.SQLITE_ERROR:
        if message == 'cannot add a not null column with default value null':
            category = 'required_column_without_default'
        elif message.endswith(': syntax error') or message in ('syntax error', 'incomplete input'):
            category = 'syntax_error'
    return {'category': category, 'code': code, 'name': name}

def run(database, sql_path, input_hash, sql_hash, version, cancel_event=None, seconds=30):
    deadline = time.monotonic() + min(30, seconds)
    reason = None
    connection = None
    def stopped():
        nonlocal reason
        if cancel_event is not None and cancel_event.is_set(): reason = 'cancelled'
        elif time.monotonic() >= deadline: reason = 'timeout'
        return reason is not None
    def read(path, maximum):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600 or not 0 < info.st_size <= maximum:
                raise ValueError()
            with os.fdopen(fd, 'rb', closefd=False) as stream: raw = stream.read(maximum + 1)
            after = os.fstat(fd)
            fields = ('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')
            if len(raw) != info.st_size or any(getattr(after, key) != getattr(info, key) for key in fields): raise ValueError()
            return raw
        finally: os.close(fd)
    def authorizer(action, first, second, database_name, trigger):
        denied = (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA,
                  sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT,
                  sqlite3.SQLITE_CREATE_TEMP_TABLE, sqlite3.SQLITE_CREATE_TEMP_INDEX,
                  sqlite3.SQLITE_CREATE_TEMP_VIEW,
                  sqlite3.SQLITE_CREATE_TRIGGER, sqlite3.SQLITE_CREATE_TEMP_TRIGGER,
                  sqlite3.SQLITE_DROP_TRIGGER, sqlite3.SQLITE_DROP_TEMP_TRIGGER,
                  sqlite3.SQLITE_CREATE_VTABLE, sqlite3.SQLITE_DROP_VTABLE)
        if action in denied or (action == sqlite3.SQLITE_FUNCTION and (second or '').lower() == 'load_extension'):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    try:
        if stopped(): raise ValueError()
        initial = read(database, 8 * 1024 * 1024)
        source = read(sql_path, 128 * 1024)
        if hashlib.sha256(initial).hexdigest() != input_hash or hashlib.sha256(source).hexdigest() != sql_hash:
            return {'ok': False, 'reason': 'binding_changed'}
        text = source.decode('utf-8', 'strict')
        statements, pending = [], ''
        for char in text:
            pending += char
            if char == ';' and sqlite3.complete_statement(pending):
                statements.append(pending)
                pending = ''
                if len(statements) > 64: return {'ok': False, 'reason': 'statement_limit'}
        # A comment after the last complete statement is not another command.
        # Only consume comment/whitespace tails; unfinished SQL still fails.
        tail = pending.lstrip()
        while tail:
            if tail.startswith('--'):
                newline = tail.find('\n')
                tail = '' if newline < 0 else tail[newline + 1:].lstrip()
            elif tail.startswith('/*'):
                end = tail.find('*/', 2)
                if end < 0: break
                tail = tail[end + 2:].lstrip()
            else:
                break
        if tail or not statements: return {'ok': False, 'reason': 'incomplete_sql'}
        connection = sqlite3.connect(database, isolation_level=None, timeout=.25)
        connection.enable_load_extension(False)
        page_size = connection.execute('PRAGMA page_size').fetchone()[0]
        connection.execute('PRAGMA max_page_count=' + str((8 * 1024 * 1024) // page_size))
        connection.execute('PRAGMA temp_store=MEMORY')
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 * 1024 * 1024)
        connection.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 128 * 1024)
        connection.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 64)
        connection.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        connection.set_progress_handler(lambda: int(stopped()), 100)
        if connection.execute('PRAGMA user_version').fetchone()[0] != version:
            return {'ok': False, 'reason': 'version_changed'}
        connection.execute('BEGIN IMMEDIATE')
        connection.set_authorizer(authorizer)
        for statement in statements:
            if stopped(): raise ValueError()
            connection.execute(statement)
        if stopped(): raise ValueError()
        connection.set_authorizer(None)
        connection.execute('PRAGMA user_version=' + str(version + 1))
        if connection.execute('PRAGMA integrity_check').fetchall() != [('ok',)]: raise ValueError()
        if stopped(): raise ValueError()
        connection.execute('COMMIT')
        connection.close()
        connection = None
        output = read(database, 8 * 1024 * 1024)
        return {'ok': True, 'input_sha256': input_hash, 'sql_sha256': sql_hash,
                'output_sha256': hashlib.sha256(output).hexdigest(), 'user_version': version + 1}
    except (sqlite3.Error, OSError, ValueError, UnicodeError, OverflowError) as error:
        result = {'ok': False, 'reason': reason or 'migration_failed'}
        if reason is None and isinstance(error, sqlite3.Error):
            result['sqlite_error'] = sqlite_diagnostic(error)
        return result
    finally:
        if connection is not None:
            connection.set_progress_handler(None, 0)
            connection.set_authorizer(None)
            if connection.in_transaction: connection.execute('ROLLBACK')
            connection.close()

if __name__ == '__main__':
    result = run(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]))
    print(json.dumps(result, sort_keys=True, separators=(',', ':')))
    sys.exit(0 if result['ok'] else 1)
'''
RUNNER_SHA256 = _hash(RUNNER_SOURCE.encode('utf-8'))


@dataclass(frozen=True)
class Migration:
    """Host capability. Never construct one from a model/request payload."""
    token: str
    directory: Path
    database: Path
    sql: Path
    data_id: str
    base_version: int
    input_sha256: str
    sql_sha256: str

    def argv(self, python):
        return [str(python), '-I', '-B', '-c', RUNNER_SOURCE, str(self.database),
                str(self.sql), self.input_sha256, self.sql_sha256, str(self.base_version)]


def run_stage_for_test(migration, *, cancel_event=None, seconds=MAX_SECONDS):
    """Real on-disk runner for host unit tests; not a sandbox qualification."""
    namespace = {'__name__': 'earendel_host_test'}
    exec(compile(RUNNER_SOURCE, '<immutable-sql-runner>', 'exec'), namespace)
    return namespace['run'](str(migration.database), str(migration.sql),
                            migration.input_sha256, migration.sql_sha256,
                            migration.base_version, cancel_event, seconds)


class DataStore:
    def __init__(self, workspace_root):
        # Workspace selection/ownership and stopped API are root's responsibility.
        root = Path(workspace_root)
        parent, name = _parent(root)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            try:
                if os.fstat(fd).st_uid != os.getuid():
                    raise DataError('unsafe_directory')
            finally:
                os.close(fd)
        except OSError:
            raise DataError('unsafe_directory') from None
        finally:
            os.close(parent)
        internal = _directory(root / '.earendel', create=True)
        self.workspace_root = root
        self.root = _directory(internal / 'data', create=True)
        self._guard = threading.RLock()
        self._stages = {}
        self._finished = {}

    def _area(self, data_id):
        if not isinstance(data_id, str) or not _ID.fullmatch(data_id):
            raise DataError('invalid_data_id')
        return _directory(self.root / data_id)

    def _lock(self, area):
        lock_path = area / 'lock'
        if not lock_path.exists():
            try:
                _write_new(lock_path, b'host-lock\n')
            except DataError:
                if not lock_path.exists():
                    raise
        parent, name = _parent(lock_path)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        except OSError:
            raise DataError('unsafe_file') from None
        finally:
            os.close(parent)
        try:
            _check_file(os.fstat(fd), True)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            os.close(fd)
            raise DataError('data_busy') from None
        except Exception:
            os.close(fd)
            raise

    def _receipt(self, area):
        raw, identity = _read(area / 'receipt.json', 128 * 1024, private=True)
        try:
            receipt = json.loads(raw)
            if (set(receipt) != {'format', 'data_id', 'generation', 'original_sha256',
                                'current', 'previous', 'migration'} or receipt['format'] != 1
                    or receipt['data_id'] != area.name
                    or type(receipt['generation']) is not int or receipt['generation'] < 1
                    or not re.fullmatch('[0-9a-f]{64}', receipt['original_sha256'])):
                raise ValueError()
            for reference in (receipt['current'], receipt['previous']):
                if reference is None:
                    continue
                if (set(reference) != {'file', 'metadata'}
                        or not _VERSION_FILE.fullmatch(reference['file'])):
                    raise ValueError()
                metadata, _ = _inspect_database(area / reference['file'])
                if metadata != reference['metadata']:
                    raise ValueError()
            if receipt['current'] is None:
                raise ValueError()
            migration = receipt['migration']
            if migration is not None:
                if (set(migration) != {'data_id', 'base_version', 'input_sha256', 'sql_sha256', 'runner_sha256'}
                        or migration['data_id'] != area.name
                        or type(migration['base_version']) is not int
                        or not 0 <= migration['base_version'] < 2147483647
                        or any(not isinstance(migration[key], str)
                            or not re.fullmatch('[0-9a-f]{64}', migration[key])
                            for key in ('input_sha256', 'sql_sha256', 'runner_sha256'))):
                    raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise DataError('invalid_receipt') from None
        return receipt, _hash(raw), identity

    def inspect(self, data_id):
        with self._guard:
            receipt, _, _ = self._receipt(self._area(data_id))
            return {'data_id': data_id, 'generation': receipt['generation'],
                    'original_sha256': receipt['original_sha256'],
                    'current': receipt['current']['metadata'],
                    'previous': (receipt['previous']['metadata'] if receipt['previous'] else None),
                    'migration': receipt['migration']}

    def import_selected(self, source, *, closed_confirmed=False, cancel_event=None):
        """Caller must have explicit native authorization AND closed-file proof."""
        if closed_confirmed is not True:
            raise DataError('closed_source_required')
        with self._guard:
            _cancel(cancel_event)
            raw, source_identity = _read(source, MAX_DB_BYTES, sidecars=True,
                                         cancel_event=cancel_event)
            data_id = 'data-' + uuid.uuid4().hex
            area = _directory(self.root / data_id, create=True)
            version_path = area / ('version-' + uuid.uuid4().hex + '.sqlite')
            _write_new(version_path, raw)
            metadata, _ = _inspect_database(version_path)
            again, identity = _read(source, MAX_DB_BYTES, sidecars=True,
                                    cancel_event=cancel_event)
            if again != raw or identity != source_identity:
                raise DataError('file_changed')
            _cancel(cancel_event)
            receipt = {'format': 1, 'data_id': data_id, 'generation': 1,
                       'original_sha256': _hash(raw),
                       'current': {'file': version_path.name, 'metadata': metadata},
                       'previous': None, 'migration': None}
            _publish(area / 'receipt.json', receipt, cancel_event=cancel_event)
            return self.inspect(data_id)

    def prepare_migration(self, data_id, sql, private_dir, *, expected_version,
                          cancel_event=None):
        """Prepare only. Root freezes SQL from source and owns expected_version."""
        with self._guard:
            _cancel(cancel_event)
            try:
                sql_raw = sql.encode('utf-8') if isinstance(sql, str) else b''
            except UnicodeError:
                raise DataError('invalid_migration') from None
            if (not sql_raw or len(sql_raw) > MAX_SQL_BYTES or type(expected_version) is not int):
                raise DataError('invalid_migration')
            area = self._area(data_id)
            lock = self._lock(area)
            try:
                receipt, receipt_hash, _ = self._receipt(area)
                if receipt['current']['metadata']['user_version'] != expected_version:
                    raise DataError('version_changed')
                private = _directory(private_dir)
                # No data stage can be placed inside source or the persistent store.
                if ((private == self.workspace_root or self.workspace_root in private.parents)
                        and not (self.workspace_root / '.earendel-tmp' in private.parents
                                 or private == self.workspace_root / '.earendel-tmp')):
                    raise DataError('unsafe_stage')
                directory = _directory(private / ('data-stage-' + uuid.uuid4().hex), create=True)
                database, sql_path = directory / 'candidate.sqlite', directory / 'migration.sql'
                raw, _ = _read(area / receipt['current']['file'], MAX_DB_BYTES,
                               private=True, sidecars=True, cancel_event=cancel_event)
                _write_new(database, raw)
                _write_new(sql_path, sql_raw)
                _, db_identity = _read(database, MAX_DB_BYTES, private=True, sidecars=True)
                _, sql_identity = _read(sql_path, MAX_SQL_BYTES, private=True)
                _cancel(cancel_event)
                migration = Migration(uuid.uuid4().hex, directory, database, sql_path,
                                      data_id, expected_version, _hash(raw), _hash(sql_raw))
                self._stages[migration.token] = {'capability': migration, 'lock': lock,
                    'receipt_sha256': receipt_hash, 'receipt': receipt,
                    'database_identity': db_identity[:5], 'sql_identity': sql_identity}
                return migration
            except Exception:
                os.close(lock)
                raise

    def _stage(self, migration):
        if not isinstance(migration, Migration):
            raise DataError('invalid_stage')
        stage = self._stages.get(migration.token)
        if stage is None or stage['capability'] is not migration:
            raise DataError('invalid_stage')
        return stage

    def verify_stage(self, migration, execution, *, cancel_event=None):
        """Read-only final-stage proof. Requires already reaped sandbox result."""
        with self._guard:
            stage = self._stage(migration)
            _cancel(cancel_event)
            if (not isinstance(execution, dict) or execution.get('ok') is not True
                    or execution.get('exit_code') != 0 or execution.get('cancelled')
                    or execution.get('timed_out')):
                raise DataError('migration_execution_failed')
            try:
                report = json.loads(execution['stdout'])
                if (set(report) != {'ok', 'input_sha256', 'sql_sha256', 'output_sha256', 'user_version'}
                        or report['ok'] is not True
                        or report['input_sha256'] != migration.input_sha256
                        or report['sql_sha256'] != migration.sql_sha256
                        or type(report['user_version']) is not int
                        or report['user_version'] != migration.base_version + 1):
                    raise ValueError()
            except (ValueError, TypeError, KeyError):
                raise DataError('invalid_runner_report') from None
            sql, sql_identity = _read(migration.sql, MAX_SQL_BYTES, private=True)
            metadata, identity = _inspect_database(migration.database)
            receipt, receipt_hash, _ = self._receipt(self._area(migration.data_id))
            if (sql_identity != stage['sql_identity'] or _hash(sql) != migration.sql_sha256
                    or identity[:5] != stage['database_identity']
                    or receipt_hash != stage['receipt_sha256']
                    or metadata['sha256'] != report['output_sha256']
                    or metadata['user_version'] != migration.base_version + 1):
                raise DataError('binding_changed')
            _cancel(cancel_event)
            return {'data_id': migration.data_id, 'base_version': migration.base_version,
                    'input_sha256': migration.input_sha256, 'sql_sha256': migration.sql_sha256,
                    'runner_sha256': RUNNER_SHA256, 'candidate': metadata}

    def promote(self, migration, execution, *, cancel_event=None):
        """One explicit final promotion; same capability replay is idempotent."""
        with self._guard:
            if isinstance(migration, Migration) and migration.token in self._finished:
                capability, result = self._finished[migration.token]
                if capability is not migration:
                    raise DataError('invalid_stage')
                return json.loads(json.dumps(result))
            proof = self.verify_stage(migration, execution, cancel_event=cancel_event)
            stage = self._stage(migration)
            area = self._area(migration.data_id)
            raw, _ = _read(migration.database, MAX_DB_BYTES, private=True, sidecars=True,
                           cancel_event=cancel_event)
            if _hash(raw) != proof['candidate']['sha256']:
                raise DataError('binding_changed')
            new_path = area / ('version-' + uuid.uuid4().hex + '.sqlite')
            _write_new(new_path, raw)
            metadata, _ = _inspect_database(new_path)
            if metadata != proof['candidate']:
                raise DataError('binding_changed')
            _cancel(cancel_event)
            receipt = stage['receipt']
            updated = dict(receipt, generation=receipt['generation'] + 1,
                           current={'file': new_path.name, 'metadata': metadata},
                           previous=receipt['current'], migration={key: value for key, value
                               in proof.items() if key != 'candidate'})
            # Atomic pointer publication is the commit boundary. A late Stop
            # does not retroactively turn a durable commit into a failed action.
            stage['pending_receipt'] = updated
            _publish(area / 'receipt.json', updated, cancel_event=cancel_event)
            result = self.inspect(migration.data_id)
            self._finished[migration.token] = (migration, result)
            self.discard(migration)
            return result

    def recover_promotion(self, migration):
        """Resolve a publication error AFTER pointer replace; never redo SQL.

        Call inspect first to report the actual state. If the pointer remained
        old, this fails with promotion_not_published; promote can retry instead.
        """
        with self._guard:
            stage = self._stage(migration)
            expected = stage.get('pending_receipt')
            if expected is None:
                raise DataError('promotion_not_published')
            area = self._area(migration.data_id)
            receipt, _, _ = self._receipt(area)
            if receipt == stage['receipt']:
                raise DataError('promotion_not_published')
            if receipt != expected:
                raise DataError('binding_changed')
            parent, name = _parent(area / 'receipt.json')
            try:
                os.fsync(parent)
            except OSError:
                raise DataError('receipt_publication_failed') from None
            finally:
                os.close(parent)
            result = self.inspect(migration.data_id)
            self._finished[migration.token] = (migration, result)
            self.discard(migration)
            return result

    def discard(self, migration):
        """Release admission; retain stage bytes for failure evidence/recovery."""
        with self._guard:
            stage = self._stage(migration)
            os.close(stage['lock'])
            del self._stages[migration.token]

    def rollback(self, data_id, *, cancel_event=None):
        """Host-authorized return to previous pointer; both versions survive."""
        with self._guard:
            area = self._area(data_id)
            lock = self._lock(area)
            try:
                receipt, _, _ = self._receipt(area)
                if receipt['previous'] is None:
                    raise DataError('previous_unavailable')
                _cancel(cancel_event)
                updated = dict(receipt, generation=receipt['generation'] + 1,
                               current=receipt['previous'], previous=receipt['current'],
                               migration=None)
                _publish(area / 'receipt.json', updated, cancel_event=cancel_event)
                return self.inspect(data_id)
            finally:
                os.close(lock)
