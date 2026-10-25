//! The SQLite build must behave like the app's CPython 3.12.14 `sqlite3` (SQLite 3.53.1).
//!
//! libsqlite3-sys 0.38.0 bundles SQLite 3.53.1 but compiles it with options CPython's build
//! does not use, and lacks some it does. Options that change SQL behaviour or database bytes
//! are aligned at build time through `LIBSQLITE3_FLAGS` (read by libsqlite3-sys' build
//! script), which the workspace sets in `host/.cargo/config.toml` `[env]`:
//!
//! - `-USQLITE_DEFAULT_FOREIGN_KEYS`: CPython's SQLite starts with `foreign_keys=OFF`; with
//!   it ON a migration's `DROP TABLE` of a referenced table fails or cascades.
//! - `-USQLITE_ENABLE_STAT4`: `ANALYZE` would also write `sqlite_stat4` (different bytes).
//! - `-USQLITE_SOUNDEX`, `-DSQLITE_ENABLE_MATH_FUNCTIONS`, `-DSQLITE_ENABLE_PERCENTILE`,
//!   `-DSQLITE_ENABLE_GEOPOLY`, `-DSQLITE_ENABLE_FTS4`: the same SQL functions/modules exist.
//! - `-USQLITE_USE_URI`: a plain filename is never parsed as a URI.
//!
//! What remains different is API-only (`ENABLE_API_ARMOR`, `ENABLE_COLUMN_METADATA`,
//! `ENABLE_LOAD_EXTENSION` listed, `ENABLE_MEMORY_MANAGEMENT`, `HAVE_ISNAN`) and the compiler.

/// The value `LIBSQLITE3_FLAGS` must have when libsqlite3-sys is built.
pub const LIBSQLITE3_FLAGS: &str = "-USQLITE_DEFAULT_FOREIGN_KEYS -USQLITE_ENABLE_STAT4 -USQLITE_SOUNDEX -USQLITE_USE_URI -DSQLITE_ENABLE_FTS4 -DSQLITE_ENABLE_GEOPOLY -DSQLITE_ENABLE_MATH_FUNCTIONS -DSQLITE_ENABLE_PERCENTILE";

/// `PRAGMA compile_options` of the app's CPython 3.12.14 (without `COMPILER=`).
pub const PYTHON_COMPILE_OPTIONS: &[&str] = &[
    "ATOMIC_INTRINSICS=1",
    "DEFAULT_AUTOVACUUM",
    "DEFAULT_CACHE_SIZE=-2000",
    "DEFAULT_FILE_FORMAT=4",
    "DEFAULT_JOURNAL_SIZE_LIMIT=-1",
    "DEFAULT_MMAP_SIZE=0",
    "DEFAULT_PAGE_SIZE=4096",
    "DEFAULT_PCACHE_INITSZ=20",
    "DEFAULT_RECURSIVE_TRIGGERS",
    "DEFAULT_SECTOR_SIZE=4096",
    "DEFAULT_SYNCHRONOUS=2",
    "DEFAULT_WAL_AUTOCHECKPOINT=1000",
    "DEFAULT_WAL_SYNCHRONOUS=2",
    "DEFAULT_WORKER_THREADS=0",
    "DIRECT_OVERFLOW_READ",
    "ENABLE_DBSTAT_VTAB",
    "ENABLE_FTS3",
    "ENABLE_FTS3_PARENTHESIS",
    "ENABLE_FTS4",
    "ENABLE_FTS5",
    "ENABLE_GEOPOLY",
    "ENABLE_MATH_FUNCTIONS",
    "ENABLE_PERCENTILE",
    "ENABLE_RTREE",
    "MALLOC_SOFT_LIMIT=1024",
    "MAX_ATTACHED=10",
    "MAX_COLUMN=2000",
    "MAX_COMPOUND_SELECT=500",
    "MAX_DEFAULT_PAGE_SIZE=8192",
    "MAX_EXPR_DEPTH=1000",
    "MAX_FUNCTION_ARG=1000",
    "MAX_LENGTH=1000000000",
    "MAX_LIKE_PATTERN_LENGTH=50000",
    "MAX_MMAP_SIZE=0x7fff0000",
    "MAX_PAGE_COUNT=0xfffffffe",
    "MAX_PAGE_SIZE=65536",
    "MAX_SQL_LENGTH=1000000000",
    "MAX_TRIGGER_DEPTH=1000",
    "MAX_VARIABLE_NUMBER=32766",
    "MAX_VDBE_OP=250000000",
    "MAX_WORKER_THREADS=8",
    "MUTEX_PTHREADS",
    "SYSTEM_MALLOC",
    "TEMP_STORE=1",
    "THREADSAFE=1",
];

/// Options this build may have beyond CPython's: they change no SQL behaviour or bytes.
pub const API_ONLY_OPTIONS: &[&str] = &[
    "ENABLE_API_ARMOR",
    "ENABLE_COLUMN_METADATA",
    "ENABLE_LOAD_EXTENSION",
    "ENABLE_MEMORY_MANAGEMENT",
    "HAVE_ISNAN",
];

/// `PRAGMA compile_options` of the linked SQLite.
pub fn compile_options() -> Vec<String> {
    let db = crate::db::Db::connect(b":memory:", false, 0).expect("in-memory database");
    db.fetchall("PRAGMA compile_options")
        .expect("compile_options")
        .into_iter()
        .filter_map(|row| row[0].as_text().map(str::to_string))
        .collect()
}

/// The differences from CPython's build that matter: (missing, extra). Both empty when the
/// build is aligned.
pub fn mismatch() -> (Vec<String>, Vec<String>) {
    let ours: Vec<String> = compile_options().into_iter().filter(|o| !o.starts_with("COMPILER=")).collect();
    let missing = PYTHON_COMPILE_OPTIONS.iter().filter(|o| !ours.iter().any(|x| x == *o)).map(|o| o.to_string()).collect();
    let extra = ours
        .iter()
        .filter(|o| !PYTHON_COMPILE_OPTIONS.contains(&o.as_str()) && !API_ONLY_OPTIONS.contains(&o.as_str()))
        .cloned()
        .collect();
    (missing, extra)
}
