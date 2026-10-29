//! A thin layer over the SQLite C API with the call pattern of CPython 3.12's `sqlite3`
//! module, so error codes, messages and how far a statement runs match the app's interpreter:
//! `connect()` (`sqlite3_open_v2` + busy timeout), `execute()` (statement checks of
//! `pysqlite_statement_create`, one `sqlite3_step`), `fetchone()`, `fetchall()`.

use std::ffi::{c_int, CStr, CString};
use std::ptr;

use rusqlite::ffi;

/// A `sqlite3.Error` as the runner/inspector sees it: `sqlite_errorcode` (None for errors the
/// `sqlite3` module raises itself, like "You can only execute one statement at a time.") and
/// `str(error)`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SqlError {
    pub code: Option<i64>,
    pub message: String,
}

impl SqlError {
    fn module(message: &str) -> SqlError {
        SqlError { code: None, message: message.to_string() }
    }
}

/// A fetched column value (`int`, `float`, `str`, `bytes`, `None`).
#[derive(Clone, Debug, PartialEq)]
pub enum Value {
    Null,
    Int(i64),
    Real(f64),
    Text(String),
    Blob(Vec<u8>),
}

impl Value {
    pub fn as_int(&self) -> Option<i64> {
        match self {
            Value::Int(i) => Some(*i),
            _ => None,
        }
    }

    pub fn as_text(&self) -> Option<&str> {
        match self {
            Value::Text(s) => Some(s),
            _ => None,
        }
    }
}

pub struct Db {
    pub(crate) raw: *mut ffi::sqlite3,
}

pub const OPEN_DEFAULT: c_int = ffi::SQLITE_OPEN_READWRITE | ffi::SQLITE_OPEN_CREATE;

impl Db {
    /// `sqlite3.connect(path, timeout=..., uri=...)`.
    pub fn connect(path: &[u8], uri: bool, timeout_ms: c_int) -> Result<Db, SqlError> {
        let Ok(name) = CString::new(path) else {
            return Err(SqlError::module("embedded null byte"));
        };
        let mut raw = ptr::null_mut();
        let flags = OPEN_DEFAULT | if uri { ffi::SQLITE_OPEN_URI } else { 0 };
        // SAFETY: valid C string and out pointer; the handle is closed on every path.
        let rc = unsafe { ffi::sqlite3_open_v2(name.as_ptr(), &mut raw, flags, ptr::null()) };
        let db = Db { raw };
        if rc != ffi::SQLITE_OK {
            return Err(db.error());
        }
        // SAFETY: open handle.
        unsafe { ffi::sqlite3_busy_timeout(raw, timeout_ms) };
        Ok(db)
    }

    /// `_pysqlite_seterror`: extended error code and `sqlite3_errmsg`.
    pub fn error(&self) -> SqlError {
        if self.raw.is_null() {
            return SqlError { code: Some(ffi::SQLITE_NOMEM as i64), message: "out of memory".into() };
        }
        // SAFETY: open handle; errmsg is a valid C string owned by SQLite.
        unsafe {
            let code = ffi::sqlite3_extended_errcode(self.raw) as i64;
            let message = CStr::from_ptr(ffi::sqlite3_errmsg(self.raw)).to_string_lossy().into_owned();
            SqlError { code: Some(code), message }
        }
    }

    /// `connection.enable_load_extension(False)`.
    pub fn disable_load_extension(&self) {
        // SAFETY: open handle.
        unsafe { ffi::sqlite3_enable_load_extension(self.raw, 0) };
    }

    /// `connection.setlimit(category, limit)`.
    pub fn setlimit(&self, category: c_int, limit: c_int) {
        // SAFETY: open handle.
        unsafe { ffi::sqlite3_limit(self.raw, category, limit) };
    }

    /// `connection.in_transaction`.
    pub fn in_transaction(&self) -> bool {
        // SAFETY: open handle.
        unsafe { ffi::sqlite3_get_autocommit(self.raw) == 0 }
    }

    /// `pysqlite_statement_create`: size limit, NUL check, prepare, single-statement check.
    fn prepare(&self, sql: &str) -> Result<Stmt<'_>, SqlError> {
        // SAFETY: open handle.
        let max_length = unsafe { ffi::sqlite3_limit(self.raw, ffi::SQLITE_LIMIT_SQL_LENGTH, -1) };
        if sql.len() > max_length as usize {
            return Err(SqlError::module("query string is too large"));
        }
        let Ok(text) = CString::new(sql) else {
            return Err(SqlError::module("the query contains a null character"));
        };
        let mut stmt = ptr::null_mut();
        let mut tail = ptr::null();
        // SAFETY: valid buffer of len+1 bytes including the terminator.
        let rc = unsafe {
            ffi::sqlite3_prepare_v2(self.raw, text.as_ptr(), (sql.len() + 1) as c_int, &mut stmt, &mut tail)
        };
        if rc != ffi::SQLITE_OK {
            return Err(self.error());
        }
        let stmt = Stmt { raw: stmt, db: self };
        // SAFETY: tail points into `text`, which is NUL-terminated.
        let rest = unsafe { CStr::from_ptr(tail) }.to_bytes();
        if lstrip_sql(rest).is_some() {
            return Err(SqlError::module("You can only execute one statement at a time."));
        }
        Ok(stmt)
    }

    /// `connection.execute(sql)` whose cursor is dropped at once: one step, then reset.
    pub fn execute(&self, sql: &str) -> Result<(), SqlError> {
        let stmt = self.prepare(sql)?;
        stmt.step()?;
        Ok(())
    }

    /// `connection.execute(sql).fetchone()`.
    pub fn fetchone(&self, sql: &str) -> Result<Option<Vec<Value>>, SqlError> {
        let stmt = self.prepare(sql)?;
        if !stmt.step()? {
            return Ok(None);
        }
        let row = stmt.row()?;
        stmt.step()?; // the cursor pre-steps after returning a row
        Ok(Some(row))
    }

    /// `connection.execute(sql).fetchall()`.
    pub fn fetchall(&self, sql: &str) -> Result<Vec<Vec<Value>>, SqlError> {
        let stmt = self.prepare(sql)?;
        let mut rows = Vec::new();
        while stmt.step()? {
            rows.push(stmt.row()?);
        }
        Ok(rows)
    }
}

impl Drop for Db {
    fn drop(&mut self) {
        // SAFETY: the handle (possibly null) is closed once.
        unsafe { ffi::sqlite3_close(self.raw) }; // every statement is finalized first, so close == close_v2
    }
}

struct Stmt<'a> {
    raw: *mut ffi::sqlite3_stmt,
    db: &'a Db,
}

impl Stmt<'_> {
    /// `stmt_step`; true for SQLITE_ROW. An empty statement (comments only) has no rows.
    fn step(&self) -> Result<bool, SqlError> {
        if self.raw.is_null() {
            return Ok(false);
        }
        // SAFETY: prepared statement of an open handle.
        let rc = unsafe { ffi::sqlite3_step(self.raw) };
        match rc {
            ffi::SQLITE_ROW => Ok(true),
            ffi::SQLITE_DONE => Ok(false),
            _ => Err(self.db.error()),
        }
    }

    /// `_pysqlite_fetch_one_row` with the default `text_factory=str`.
    fn row(&self) -> Result<Vec<Value>, SqlError> {
        // SAFETY: the statement is positioned on a row; pointers are valid until the next step.
        unsafe {
            let n = ffi::sqlite3_column_count(self.raw);
            let mut row = Vec::with_capacity(n as usize);
            for i in 0..n {
                let value = match ffi::sqlite3_column_type(self.raw, i) {
                    ffi::SQLITE_INTEGER => Value::Int(ffi::sqlite3_column_int64(self.raw, i)),
                    ffi::SQLITE_FLOAT => Value::Real(ffi::sqlite3_column_double(self.raw, i)),
                    ffi::SQLITE_TEXT => {
                        let p = ffi::sqlite3_column_text(self.raw, i);
                        let len = ffi::sqlite3_column_bytes(self.raw, i) as usize;
                        let bytes = if p.is_null() { &[][..] } else { std::slice::from_raw_parts(p, len) };
                        match std::str::from_utf8(bytes) {
                            Ok(s) => Value::Text(s.to_string()),
                            Err(_) => return Err(SqlError::module("Could not decode to UTF-8")),
                        }
                    }
                    ffi::SQLITE_BLOB => {
                        let p = ffi::sqlite3_column_blob(self.raw, i) as *const u8;
                        let len = ffi::sqlite3_column_bytes(self.raw, i) as usize;
                        Value::Blob(if p.is_null() { Vec::new() } else { std::slice::from_raw_parts(p, len).to_vec() })
                    }
                    _ => Value::Null,
                };
                row.push(value);
            }
            Ok(row)
        }
    }
}

impl Drop for Stmt<'_> {
    fn drop(&mut self) {
        // SAFETY: finalize once; null is a no-op.
        unsafe { ffi::sqlite3_finalize(self.raw) };
    }
}

/// CPython's `lstrip_sql`: skip whitespace and comments; `None` when nothing else remains.
pub fn lstrip_sql(sql: &[u8]) -> Option<usize> {
    let mut pos = 0;
    while pos < sql.len() {
        match sql[pos] {
            b' ' | b'\t' | b'\x0c' | b'\n' | b'\r' => pos += 1,
            b'-' if sql.get(pos + 1) == Some(&b'-') => {
                pos += 2;
                while pos < sql.len() && sql[pos] != b'\n' {
                    pos += 1;
                }
                if pos >= sql.len() {
                    return None;
                }
                pos += 1;
            }
            b'/' if sql.get(pos + 1) == Some(&b'*') => {
                pos += 2;
                while pos < sql.len() && !(sql[pos] == b'*' && sql.get(pos + 1) == Some(&b'/')) {
                    pos += 1;
                }
                if pos >= sql.len() {
                    return None;
                }
                pos += 2;
            }
            _ => return Some(pos),
        }
    }
    None
}

/// `sqlite3.complete_statement(text)`; `None` for an embedded NUL (`ValueError`).
pub fn complete_statement(text: &str) -> Option<bool> {
    let c = CString::new(text).ok()?;
    // SAFETY: valid C string.
    Some(unsafe { ffi::sqlite3_complete(c.as_ptr()) } != 0)
}

/// `sqlite3.sqlite_version`.
pub fn sqlite_version() -> String {
    // SAFETY: static string.
    unsafe { CStr::from_ptr(ffi::sqlite3_libversion()) }.to_string_lossy().into_owned()
}
