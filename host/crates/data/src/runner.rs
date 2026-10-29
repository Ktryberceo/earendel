//! `RUNNER_SOURCE` of `developer_data.py`: the migration runner the host executes inside the
//! probed sandbox (`earendel-migrate`, see `src/bin`). It does not import the mutable project,
//! execute code from it, emit row values, or launch children.

use std::cell::Cell;
use std::ffi::{c_char, c_int, c_void, CStr, OsStr};
use std::os::fd::AsFd;
use std::os::unix::ffi::OsStrExt;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use num_bigint::BigInt;
use rusqlite::ffi;
use rustix::fs::{FileType, Mode, OFlags, CWD};
use rustix::io::Errno;

use crate::db::{complete_statement, Db, SqlError};
use crate::pyjson::Val;
use crate::{hash, MAX_DB_BYTES, MAX_SQL_BYTES, MAX_STATEMENTS};

/// Python `sqlite3` error names by extended code: `pysqlite_error_name`'s table as the app's
/// CPython 3.12.14 exports it (all 100 names that pass `sqlite_diagnostic`'s base-name filter;
/// each value has one name).
pub static ERROR_NAMES: &[(i64, &str)] = &[
    (1, "SQLITE_ERROR"),
    (2, "SQLITE_INTERNAL"),
    (3, "SQLITE_PERM"),
    (4, "SQLITE_ABORT"),
    (5, "SQLITE_BUSY"),
    (6, "SQLITE_LOCKED"),
    (7, "SQLITE_NOMEM"),
    (8, "SQLITE_READONLY"),
    (9, "SQLITE_INTERRUPT"),
    (10, "SQLITE_IOERR"),
    (11, "SQLITE_CORRUPT"),
    (12, "SQLITE_NOTFOUND"),
    (13, "SQLITE_FULL"),
    (14, "SQLITE_CANTOPEN"),
    (15, "SQLITE_PROTOCOL"),
    (16, "SQLITE_EMPTY"),
    (17, "SQLITE_SCHEMA"),
    (18, "SQLITE_TOOBIG"),
    (19, "SQLITE_CONSTRAINT"),
    (20, "SQLITE_MISMATCH"),
    (21, "SQLITE_MISUSE"),
    (22, "SQLITE_NOLFS"),
    (23, "SQLITE_AUTH"),
    (24, "SQLITE_FORMAT"),
    (25, "SQLITE_RANGE"),
    (26, "SQLITE_NOTADB"),
    (27, "SQLITE_NOTICE"),
    (28, "SQLITE_WARNING"),
    (257, "SQLITE_ERROR_MISSING_COLLSEQ"),
    (261, "SQLITE_BUSY_RECOVERY"),
    (262, "SQLITE_LOCKED_SHAREDCACHE"),
    (264, "SQLITE_READONLY_RECOVERY"),
    (266, "SQLITE_IOERR_READ"),
    (267, "SQLITE_CORRUPT_VTAB"),
    (270, "SQLITE_CANTOPEN_NOTEMPDIR"),
    (275, "SQLITE_CONSTRAINT_CHECK"),
    (279, "SQLITE_AUTH_USER"),
    (283, "SQLITE_NOTICE_RECOVER_WAL"),
    (284, "SQLITE_WARNING_AUTOINDEX"),
    (513, "SQLITE_ERROR_RETRY"),
    (516, "SQLITE_ABORT_ROLLBACK"),
    (517, "SQLITE_BUSY_SNAPSHOT"),
    (518, "SQLITE_LOCKED_VTAB"),
    (520, "SQLITE_READONLY_CANTLOCK"),
    (522, "SQLITE_IOERR_SHORT_READ"),
    (523, "SQLITE_CORRUPT_SEQUENCE"),
    (526, "SQLITE_CANTOPEN_ISDIR"),
    (531, "SQLITE_CONSTRAINT_COMMITHOOK"),
    (539, "SQLITE_NOTICE_RECOVER_ROLLBACK"),
    (769, "SQLITE_ERROR_SNAPSHOT"),
    (773, "SQLITE_BUSY_TIMEOUT"),
    (776, "SQLITE_READONLY_ROLLBACK"),
    (778, "SQLITE_IOERR_WRITE"),
    (779, "SQLITE_CORRUPT_INDEX"),
    (782, "SQLITE_CANTOPEN_FULLPATH"),
    (787, "SQLITE_CONSTRAINT_FOREIGNKEY"),
    (1032, "SQLITE_READONLY_DBMOVED"),
    (1034, "SQLITE_IOERR_FSYNC"),
    (1038, "SQLITE_CANTOPEN_CONVPATH"),
    (1043, "SQLITE_CONSTRAINT_FUNCTION"),
    (1288, "SQLITE_READONLY_CANTINIT"),
    (1290, "SQLITE_IOERR_DIR_FSYNC"),
    (1294, "SQLITE_CANTOPEN_DIRTYWAL"),
    (1299, "SQLITE_CONSTRAINT_NOTNULL"),
    (1544, "SQLITE_READONLY_DIRECTORY"),
    (1546, "SQLITE_IOERR_TRUNCATE"),
    (1550, "SQLITE_CANTOPEN_SYMLINK"),
    (1555, "SQLITE_CONSTRAINT_PRIMARYKEY"),
    (1802, "SQLITE_IOERR_FSTAT"),
    (1811, "SQLITE_CONSTRAINT_TRIGGER"),
    (2058, "SQLITE_IOERR_UNLOCK"),
    (2067, "SQLITE_CONSTRAINT_UNIQUE"),
    (2314, "SQLITE_IOERR_RDLOCK"),
    (2323, "SQLITE_CONSTRAINT_VTAB"),
    (2570, "SQLITE_IOERR_DELETE"),
    (2579, "SQLITE_CONSTRAINT_ROWID"),
    (2826, "SQLITE_IOERR_BLOCKED"),
    (2835, "SQLITE_CONSTRAINT_PINNED"),
    (3082, "SQLITE_IOERR_NOMEM"),
    (3338, "SQLITE_IOERR_ACCESS"),
    (3594, "SQLITE_IOERR_CHECKRESERVEDLOCK"),
    (3850, "SQLITE_IOERR_LOCK"),
    (4106, "SQLITE_IOERR_CLOSE"),
    (4362, "SQLITE_IOERR_DIR_CLOSE"),
    (4618, "SQLITE_IOERR_SHMOPEN"),
    (4874, "SQLITE_IOERR_SHMSIZE"),
    (5130, "SQLITE_IOERR_SHMLOCK"),
    (5386, "SQLITE_IOERR_SHMMAP"),
    (5642, "SQLITE_IOERR_SEEK"),
    (5898, "SQLITE_IOERR_DELETE_NOENT"),
    (6154, "SQLITE_IOERR_MMAP"),
    (6410, "SQLITE_IOERR_GETTEMPPATH"),
    (6666, "SQLITE_IOERR_CONVPATH"),
    (6922, "SQLITE_IOERR_VNODE"),
    (7178, "SQLITE_IOERR_AUTH"),
    (7434, "SQLITE_IOERR_BEGIN_ATOMIC"),
    (7690, "SQLITE_IOERR_COMMIT_ATOMIC"),
    (7946, "SQLITE_IOERR_ROLLBACK_ATOMIC"),
    (8202, "SQLITE_IOERR_DATA"),
    (8458, "SQLITE_IOERR_CORRUPTFS"),
];

fn error_name(code: i64) -> Option<&'static str> {
    ERROR_NAMES.iter().find(|(c, _)| *c == code).map(|(_, n)| *n)
}

fn error_code(name: &str) -> Option<i64> {
    ERROR_NAMES.iter().find(|(_, n)| *n == name).map(|(c, _)| *c)
}

const ALLOWED_NAMES: [&str; 28] = [
    "SQLITE_ERROR", "SQLITE_INTERNAL", "SQLITE_PERM", "SQLITE_ABORT", "SQLITE_BUSY", "SQLITE_LOCKED",
    "SQLITE_NOMEM", "SQLITE_READONLY", "SQLITE_INTERRUPT", "SQLITE_IOERR", "SQLITE_CORRUPT",
    "SQLITE_NOTFOUND", "SQLITE_FULL", "SQLITE_CANTOPEN", "SQLITE_PROTOCOL", "SQLITE_EMPTY",
    "SQLITE_SCHEMA", "SQLITE_TOOBIG", "SQLITE_CONSTRAINT", "SQLITE_MISMATCH", "SQLITE_MISUSE",
    "SQLITE_NOLFS", "SQLITE_AUTH", "SQLITE_FORMAT", "SQLITE_RANGE", "SQLITE_NOTADB", "SQLITE_NOTICE",
    "SQLITE_WARNING",
];

/// `sqlite_diagnostic(error)` over the error's `sqlite_errorcode` and `sqlite_errorname`
/// attributes (`Val::Null` when absent or None) and `str(error)`.
///
/// Engine attributes are inert constants. Messages may contain SQL tokens, table/column
/// identifiers, row values or paths: inspect only to classify, never return them or a
/// substring. No near-token extraction is needed.
pub fn sqlite_diagnostic(code: &Val, name: &Val, message: &str) -> Val {
    let code: Option<i64> = match code {
        Val::Int(i) => i.try_into().ok().filter(|c: &i64| 0 < *c && *c <= 65535),
        _ => None,
    };
    let name: Option<String> = match name {
        Val::Str(n)
            if pycompat::text::len(n) <= 64
                && ALLOWED_NAMES.iter().any(|base| n == base || n.starts_with(&format!("{base}_")))
                && code.is_some()
                && error_code(n) == code =>
        {
            Some(n.clone())
        }
        _ => None,
    };
    let base_code = code.map(|c| c & 255);
    let message = pycompat::text::casefold(message);
    let mut category = "sqlite_error";
    if code == Some(1299) {
        category = "constraint_not_null";
    } else if code == Some(2067) || code == Some(1555) {
        category = "constraint_unique";
    } else if base_code == Some(ffi::SQLITE_CONSTRAINT as i64) {
        category = "constraint_other";
    } else if base_code == Some(ffi::SQLITE_AUTH as i64) || message == "not authorized to use function: load_extension" {
        category = "forbidden_operation";
    } else if base_code == Some(ffi::SQLITE_ERROR as i64) {
        if message == "cannot add a not null column with default value null" {
            category = "required_column_without_default";
        } else if message.ends_with(": syntax error") || message == "syntax error" || message == "incomplete input" {
            category = "syntax_error";
        }
    }
    Val::dict(vec![
        ("category", Val::str(category)),
        ("code", code.map(Val::int).unwrap_or(Val::Null)),
        ("name", name.map(Val::Str).unwrap_or(Val::Null)),
    ])
}

/// The diagnostic of a real engine or module error.
pub fn diagnose(error: &SqlError) -> Val {
    let code = error.code.map(Val::int).unwrap_or(Val::Null);
    let name = error.code.and_then(error_name).map(Val::str).unwrap_or(Val::Null);
    sqlite_diagnostic(&code, &name, &error.message)
}

/// Why the runner's `try` block failed.
enum Fail {
    /// `sqlite3.Error`.
    Sql(SqlError),
    /// `OSError`, `ValueError`, `UnicodeError`, `OverflowError`.
    Other,
}

impl From<SqlError> for Fail {
    fn from(e: SqlError) -> Fail {
        Fail::Sql(e)
    }
}

/// The runner's `read(path, maximum)`: owner-only regular file, read whole, unchanged.
fn read(path: &OsStr, maximum: u64) -> Result<Vec<u8>, Fail> {
    let fd = rustix::fs::openat(CWD, path.as_bytes(), OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC, Mode::empty())
        .map_err(|_| Fail::Other)?;
    let info = rustix::fs::fstat(&fd).map_err(|_| Fail::Other)?;
    if FileType::from_raw_mode(info.st_mode as _) != FileType::RegularFile
        || info.st_uid != rustix::process::getuid().as_raw()
        || info.st_nlink != 1
        || (info.st_mode as u32 & 0o7777) != 0o600
        || !(0 < info.st_size && info.st_size as u64 <= maximum)
    {
        return Err(Fail::Other);
    }
    let mut raw = Vec::new();
    let mut chunk = vec![0u8; 65536];
    while (raw.len() as u64) < maximum + 1 {
        let want = ((maximum + 1) as usize - raw.len()).min(chunk.len());
        match rustix::io::read(fd.as_fd(), &mut chunk[..want]) {
            Err(Errno::INTR) => continue,
            Err(_) => return Err(Fail::Other),
            Ok(0) => break,
            Ok(n) => raw.extend_from_slice(&chunk[..n]),
        }
    }
    let after = rustix::fs::fstat(&fd).map_err(|_| Fail::Other)?;
    let same = info.st_dev == after.st_dev
        && info.st_ino == after.st_ino
        && info.st_uid == after.st_uid
        && info.st_mode == after.st_mode
        && info.st_nlink == after.st_nlink
        && info.st_size == after.st_size
        && (info.st_mtime, info.st_mtime_nsec) == (after.st_mtime, after.st_mtime_nsec)
        && (info.st_ctime, info.st_ctime_nsec) == (after.st_ctime, after.st_ctime_nsec);
    if raw.len() as i64 != info.st_size || !same {
        return Err(Fail::Other);
    }
    Ok(raw)
}

struct Stop<'a> {
    deadline: Instant,
    cancel: Option<&'a AtomicBool>,
    reason: Cell<Option<&'static str>>,
}

impl Stop<'_> {
    /// `stopped()`: records the reason as a side effect.
    fn stopped(&self) -> bool {
        if self.cancel.is_some_and(|c| c.load(Ordering::SeqCst)) {
            self.reason.set(Some("cancelled"));
        } else if Instant::now() >= self.deadline {
            self.reason.set(Some("timeout"));
        }
        self.reason.get().is_some()
    }
}

extern "C" fn progress(context: *mut c_void) -> c_int {
    // SAFETY: the context is the `Stop` of the running `run`, cleared before it returns.
    let stop = unsafe { &*(context as *const Stop) };
    stop.stopped() as c_int
}

extern "C" fn authorizer(
    _context: *mut c_void,
    action: c_int,
    _first: *const c_char,
    second: *const c_char,
    _database: *const c_char,
    _trigger: *const c_char,
) -> c_int {
    const DENIED: [c_int; 14] = [
        ffi::SQLITE_ATTACH, ffi::SQLITE_DETACH, ffi::SQLITE_PRAGMA, ffi::SQLITE_TRANSACTION,
        ffi::SQLITE_SAVEPOINT, ffi::SQLITE_CREATE_TEMP_TABLE, ffi::SQLITE_CREATE_TEMP_INDEX,
        ffi::SQLITE_CREATE_TEMP_VIEW, ffi::SQLITE_CREATE_TRIGGER, ffi::SQLITE_CREATE_TEMP_TRIGGER,
        ffi::SQLITE_DROP_TRIGGER, ffi::SQLITE_DROP_TEMP_TRIGGER, ffi::SQLITE_CREATE_VTABLE,
        ffi::SQLITE_DROP_VTABLE,
    ];
    if DENIED.contains(&action) {
        return ffi::SQLITE_DENY;
    }
    if action == ffi::SQLITE_FUNCTION {
        let name = if second.is_null() {
            String::new()
        } else {
            // SAFETY: SQLite passes a NUL-terminated function name.
            match unsafe { CStr::from_ptr(second) }.to_str() {
                Ok(s) => s.to_lowercase(),
                Err(_) => return ffi::SQLITE_DENY, // the Python callback would raise: deny
            }
        };
        if name == "load_extension" {
            return ffi::SQLITE_DENY;
        }
    }
    ffi::SQLITE_OK
}

fn set_authorizer(db: &Db, on: bool) {
    // SAFETY: open handle; the callback has no context.
    unsafe {
        if on {
            ffi::sqlite3_set_authorizer(db.raw, Some(authorizer), std::ptr::null_mut());
        } else {
            ffi::sqlite3_set_authorizer(db.raw, None, std::ptr::null_mut());
        }
    }
}

fn set_progress(db: &Db, stop: Option<&Stop>) {
    // SAFETY: open handle; the context outlives every use (cleared in `run` before returning).
    unsafe {
        match stop {
            Some(stop) => ffi::sqlite3_progress_handler(db.raw, 100, Some(progress), stop as *const Stop as *mut c_void),
            None => ffi::sqlite3_progress_handler(db.raw, 0, None, std::ptr::null_mut()),
        }
    }
}

fn failure(reason: &str) -> Val {
    Val::dict(vec![("ok", Val::Bool(false)), ("reason", Val::str(reason))])
}

/// Split the migration into statements at `;` where `sqlite3.complete_statement` agrees.
/// `Err(Some(result))` is an early return value, `Err(None)` a `ValueError` (embedded NUL).
fn split(text: &str) -> Result<Vec<String>, Option<Val>> {
    let mut statements = Vec::new();
    let mut pending = String::new();
    for c in text.chars() {
        pending.push(c);
        if c == ';' && complete_statement(&pending).ok_or(None)? {
            statements.push(std::mem::take(&mut pending));
            if statements.len() > MAX_STATEMENTS {
                return Err(Some(failure("statement_limit")));
            }
        }
    }
    // A comment after the last complete statement is not another command.
    // Only consume comment/whitespace tails; unfinished SQL still fails.
    let mut tail: &str = pycompat::text::lstrip(&pending);
    while !tail.is_empty() {
        if tail.starts_with("--") {
            tail = match tail.find('\n') {
                None => "",
                Some(newline) => pycompat::text::lstrip(&tail[newline + 1..]),
            };
        } else if tail.starts_with("/*") {
            match tail[2..].find("*/") {
                None => break,
                Some(end) => tail = pycompat::text::lstrip(&tail[2 + end + 2..]),
            }
        } else {
            break;
        }
    }
    if !tail.is_empty() || statements.is_empty() {
        return Err(Some(failure("incomplete_sql")));
    }
    Ok(statements)
}

/// `run(database, sql_path, input_hash, sql_hash, version, cancel_event=None, seconds=30)`.
pub fn run(
    database: &OsStr,
    sql_path: &OsStr,
    input_hash: &str,
    sql_hash: &str,
    version: &BigInt,
    cancel_event: Option<&AtomicBool>,
    seconds: f64,
) -> Val {
    let limit = if seconds.is_nan() { 30.0 } else { seconds.min(30.0) };
    let deadline = Instant::now() + Duration::try_from_secs_f64(limit.max(0.0)).unwrap_or(Duration::ZERO);
    let stop = Stop { deadline, cancel: cancel_event, reason: Cell::new(None) };
    let mut connection: Option<Db> = None;
    let result = body(database, sql_path, input_hash, sql_hash, version, &stop, &mut connection);
    let result = match result {
        Ok(value) => value,
        Err(error) => {
            let mut result = failure(stop.reason.get().unwrap_or("migration_failed"));
            if let (None, Fail::Sql(error)) = (stop.reason.get(), &error) {
                result.set("sqlite_error", diagnose(error));
            }
            result
        }
    };
    if let Some(db) = connection.take() {
        set_progress(&db, None);
        set_authorizer(&db, false);
        if db.in_transaction() {
            let _ = db.execute("ROLLBACK");
        }
        drop(db);
    }
    result
}

fn body(
    database: &OsStr,
    sql_path: &OsStr,
    input_hash: &str,
    sql_hash: &str,
    version: &BigInt,
    stop: &Stop,
    connection: &mut Option<Db>,
) -> Result<Val, Fail> {
    if stop.stopped() {
        return Err(Fail::Other);
    }
    let initial = read(database, MAX_DB_BYTES)?;
    let source = read(sql_path, MAX_SQL_BYTES)?;
    if hash(&initial) != input_hash || hash(&source) != sql_hash {
        return Ok(failure("binding_changed"));
    }
    let text = std::str::from_utf8(&source).map_err(|_| Fail::Other)?;
    let statements = match split(text) {
        Ok(statements) => statements,
        Err(Some(result)) => return Ok(result),
        Err(None) => return Err(Fail::Other),
    };
    let db = connection.insert(Db::connect(database.as_bytes(), false, 250)?);
    db.disable_load_extension();
    let page_size = db.fetchone("PRAGMA page_size")?.and_then(|r| r[0].as_int()).ok_or(Fail::Other)?;
    if page_size == 0 {
        return Err(Fail::Other); // ZeroDivisionError cannot happen: SQLite pages are >= 512
    }
    db.execute(&format!("PRAGMA max_page_count={}", (MAX_DB_BYTES as i64).div_euclid(page_size)))?;
    db.execute("PRAGMA temp_store=MEMORY")?;
    db.setlimit(ffi::SQLITE_LIMIT_LENGTH, MAX_DB_BYTES as c_int);
    db.setlimit(ffi::SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_BYTES as c_int);
    db.setlimit(ffi::SQLITE_LIMIT_COLUMN, 64);
    db.setlimit(ffi::SQLITE_LIMIT_ATTACHED, 0);
    set_progress(db, Some(stop));
    let current = db.fetchone("PRAGMA user_version")?.and_then(|r| r[0].as_int()).ok_or(Fail::Other)?;
    if BigInt::from(current) != *version {
        return Ok(failure("version_changed"));
    }
    db.execute("BEGIN IMMEDIATE")?;
    set_authorizer(db, true);
    for statement in &statements {
        if stop.stopped() {
            return Err(Fail::Other);
        }
        db.execute(statement)?;
    }
    if stop.stopped() {
        return Err(Fail::Other);
    }
    set_authorizer(db, false);
    let next = version + 1;
    db.execute(&format!("PRAGMA user_version={next}"))?;
    let check = db.fetchall("PRAGMA integrity_check")?;
    if check.len() != 1 || check[0].len() != 1 || check[0][0].as_text() != Some("ok") {
        return Err(Fail::Other);
    }
    if stop.stopped() {
        return Err(Fail::Other);
    }
    db.execute("COMMIT")?;
    if let Some(db) = connection.take() {
        set_progress(&db, None);
        drop(db);
    }
    let output = read(database, MAX_DB_BYTES)?;
    Ok(Val::dict(vec![
        ("ok", Val::Bool(true)),
        ("input_sha256", Val::str(input_hash)),
        ("sql_sha256", Val::str(sql_hash)),
        ("output_sha256", Val::str(hash(&output))),
        ("user_version", Val::Int(next)),
    ]))
}

/// Python `int(text)` for the version argument: optional whitespace and sign, ASCII digits
/// with single underscores between them. `None` is the `ValueError` of a non-integer.
pub fn parse_int(text: &str) -> Option<BigInt> {
    let t = pycompat::text::strip(text);
    let (sign, digits) = match t.as_bytes().first() {
        Some(b'-') => ("-", &t[1..]),
        Some(b'+') => ("", &t[1..]),
        _ => ("", t),
    };
    if digits.is_empty() || digits.starts_with('_') || digits.ends_with('_') || digits.contains("__") {
        return None;
    }
    if !digits.bytes().all(|b| b.is_ascii_digit() || b == b'_') {
        return None;
    }
    let clean: String = digits.chars().filter(|c| *c != '_').collect();
    if clean.len() > 4300 {
        return None;
    }
    format!("{sign}{clean}").parse().ok()
}
