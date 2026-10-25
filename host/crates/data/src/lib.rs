//! Port of `scripts/developer_data.py`: host-owned, copied SQLite data. This crate never
//! launches a process.
//!
//! Native selection/authorization and a genuinely closed source are caller
//! preconditions. Absence of sidecars cannot establish that a database is closed.
//! The caller runs `Migration::argv()` (the `earendel-migrate` binary) through the existing
//! probed sandbox, with write access to `Migration::directory` ONLY, and reaps it before
//! verify/promote. Ordinary project checks must not call promote: it is a separate final host
//! action after job review. SQL is data, never code.
//!
//! Ordinary tables/indexes and views are supported; triggers and virtual tables
//! and temporary schema objects are rejected. Data files/receipts live in
//! `.earendel/data`, outside source ZIPs. Host must freeze the SQL source hash again
//! after review and compare it to `Migration::sql_sha256` before `promote()`.
//! Immutable version files plus one atomic receipt pointer preserve old copies
//! even when publication fails. Receipts contain schema/counts, never row values.
//!
//! Behaviour target (D6): the app's CPython 3.12.14 with SQLite 3.53.1. Errors are the
//! Python `DataError` codes; the few raw Python exceptions that escape `developer_data.py`
//! uncaught are reported with their class name as the code (`"OSError"`, `"TypeError"`,
//! `"RecursionError"`).

use sha2::{Digest, Sha256};

pub mod db;
pub mod fsx;
#[cfg(test)]
pub(crate) mod hooks;
pub mod inspect;
pub mod pyjson;
pub mod pypath;
pub mod runner;
pub mod sqlite_build;
pub mod store;
pub mod workspace_store;

#[cfg(test)]
mod tests;

pub use inspect::inspect_database;
pub use pyjson::Val;
pub use runner::{run, sqlite_diagnostic};
pub use store::{run_stage_for_test, DataStore, Migration};
pub use workspace_store::WorkspaceStore;

pub const MAX_DB_BYTES: u64 = 8 * 1024 * 1024;
pub const MAX_SQL_BYTES: u64 = 128 * 1024;
pub const MAX_STATEMENTS: usize = 64;
pub const MAX_SECONDS: u64 = 30;

/// `RUNNER_SHA256` written into receipts' `migration.runner_sha256`: the SHA-256 of the
/// Python `RUNNER_SOURCE` this runner ports (developer_data.py at f9e9950d), so receipts stay
/// identical to the Python host's. The differential run checks it against the current Python
/// file, which detects runner changes on `main` that this port has not followed.
pub const RUNNER_SHA256: &str = "e6bb68ddd9e7f5ede7141ad8696850e17b53a704936b0b231ed0fddbbe67ce4a";

/// Closed, safe reason code; never includes source paths, SQL or row data.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct DataError(pub &'static str);

impl std::fmt::Display for DataError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.0)
    }
}

impl std::error::Error for DataError {}

pub(crate) fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// `_hash(raw)`: SHA-256 hex digest.
pub fn hash(raw: &[u8]) -> String {
    hex(&Sha256::digest(raw))
}
