//! The copied-data store the Rust workspace asks for: [`earendel_sandbox::staging::DataStore`]
//! implemented by [`DataStore`] (Python: `Workspace.data_store()` returning
//! `developer_data.DataStore(self.root)`).
//!
//! Boundary between the two crates:
//! - **Capabilities.** The workspace carries a plain [`ws::Migration`] (fields only). The store
//!   keeps a token → [`Migration`] table, so every call maps back to the exact capability
//!   `prepare_migration` returned. A token the store never handed out, or a struct whose fields
//!   differ from that capability's, is refused with Python's `invalid_stage` (what
//!   `stage['capability'] is not migration` raises); `migration_argv` answers an empty argv,
//!   which the workspace's `_execute` refuses. Entries stay for the store's lifetime, as
//!   Python's `_finished` table does: a promotion replay after `discard` is still recognised.
//! - **Values.** [`Val`] ↔ [`serde_json::Value`] without loss: the workspace's serde_json has
//!   `arbitrary_precision` and `preserve_order`, so integers of any size and Python dict order
//!   survive. Non-finite floats (which JSON cannot hold) cross as `{"$float": "nan" | "inf" |
//!   "-inf"}`, the convention of the parity helper.
//! - **Cancellation.** A workspace [`Event`] becomes the `AtomicBool` the data crate checks: set
//!   at the start of the call when the event already is, else mirrored by a watcher thread
//!   (polling every millisecond) until the call returns. The store checks the flag only at its
//!   own checkpoints, as Python's synchronous `cancel_event.is_set()` calls do.
//! - **Runner.** `migration_argv` ignores the host interpreter and runs the `earendel-migrate`
//!   binary ([`Migration::argv`]). Production finds it next to the host executable
//!   ([`default_runner`]); tests and the parity helper pass an explicit path
//!   ([`WorkspaceStore::with_runner`]). There is deliberately no environment override: the
//!   runner is part of the trusted host, like the interpreter path.
//!
//! S4 consequence (not this crate's to change): the migration SBPL policy
//! (`earendel_sandbox::policy::migration_policy`) allows `process-exec` only for the workspace's
//! tools, its `build/` and the interpreter's home, so a runner next to the host binary
//! (`Earendel.app/Contents/MacOS/earendel-migrate`) is refused with EPERM at `execvp`. Either the
//! policy gains `(allow process-exec (literal RUNNER))` plus `(allow file-read* (literal
//! RUNNER))` for the exact runner path (recommended; the probe code stays Python), or the app
//! ships the runner inside the bundled interpreter's home (`.../python/bin/earendel-migrate`),
//! which the current policy already allows. The parity runs use the second form: a copy of the
//! app's CPython 3.12.14 home in the scratch directory with the runner in its `bin/`.
//!
//! Receipts keep Python's `RUNNER_SHA256` (the hash of the Python `RUNNER_SOURCE` this binary
//! ports), not the binary's own hash, so receipts stay byte-identical to the Python host's.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::Duration;

use earendel_sandbox::exec::Event;
use earendel_sandbox::staging as ws;
use num_bigint::BigInt;
use serde_json::{Map, Number, Value};

use crate::pyjson::Val;
use crate::store::{DataStore, Migration};

/// The runner binary's file name.
pub const RUNNER_NAME: &str = "earendel-migrate";

/// `earendel-migrate` next to the running host executable (symlinks resolved).
pub fn default_runner() -> std::io::Result<PathBuf> {
    let exe = std::env::current_exe()?.canonicalize()?;
    let directory = exe.parent().ok_or_else(|| std::io::Error::from(std::io::ErrorKind::NotFound))?;
    Ok(directory.join(RUNNER_NAME))
}

// ---------------------------------------------------------------------------------------------
// Values

/// [`Val`] → JSON, without loss (see the module notes for non-finite floats).
pub fn to_json(value: &Val) -> Value {
    match value {
        Val::Null => Value::Null,
        Val::Bool(b) => Value::Bool(*b),
        Val::Int(i) => Value::Number(i.to_string().parse::<Number>().expect("an integer is a JSON number")),
        Val::Float(f) => match Number::from_f64(*f) {
            Some(n) => Value::Number(n),
            None => {
                let text = if f.is_nan() { "nan" } else if *f > 0.0 { "inf" } else { "-inf" };
                Value::Object(Map::from_iter([("$float".to_owned(), Value::String(text.to_owned()))]))
            }
        },
        Val::Str(s) => Value::String(s.clone()),
        Val::List(items) => Value::Array(items.iter().map(to_json).collect()),
        Val::Dict(pairs) => {
            let mut map = Map::new();
            for (key, item) in pairs {
                map.insert(key.clone(), to_json(item));
            }
            Value::Object(map)
        }
    }
}

/// JSON → [`Val`], without loss: an integer literal stays an exact `int`, anything else with a
/// fraction or exponent is a Python `float`.
pub fn from_json(value: &Value) -> Val {
    match value {
        Value::Null => Val::Null,
        Value::Bool(b) => Val::Bool(*b),
        Value::Number(n) => {
            let text = n.to_string();
            if text.contains(['.', 'e', 'E']) {
                Val::Float(text.parse::<f64>().unwrap_or(f64::NAN))
            } else {
                Val::Int(text.parse::<BigInt>().expect("a JSON integer"))
            }
        }
        Value::String(s) => Val::Str(s.clone()),
        Value::Array(items) => Val::List(items.iter().map(from_json).collect()),
        Value::Object(map) => {
            if map.len() == 1 {
                if let Some(Value::String(text)) = map.get("$float") {
                    match text.as_str() {
                        "nan" => return Val::Float(f64::NAN),
                        "inf" => return Val::Float(f64::INFINITY),
                        "-inf" => return Val::Float(f64::NEG_INFINITY),
                        _ => {}
                    }
                }
            }
            Val::Dict(map.iter().map(|(k, v)| (k.clone(), from_json(v))).collect())
        }
    }
}

fn data_error(error: crate::DataError) -> ws::DataError {
    ws::DataError(error.0.to_owned())
}

// ---------------------------------------------------------------------------------------------
// Cancellation

/// The `AtomicBool` view of a workspace [`Event`] for the length of one store call.
struct Mirror {
    flag: Arc<AtomicBool>,
    done: Arc<AtomicBool>,
    thread: Option<std::thread::JoinHandle<()>>,
}

impl Mirror {
    fn new(event: Option<&Event>) -> Option<Mirror> {
        let event = event?.clone();
        let flag = Arc::new(AtomicBool::new(event.is_set()));
        let done = Arc::new(AtomicBool::new(false));
        let thread = if flag.load(Ordering::SeqCst) {
            None
        } else {
            let (flag, done) = (flag.clone(), done.clone());
            std::thread::Builder::new()
                .name("earendel-data-cancel".into())
                .spawn(move || {
                    while !done.load(Ordering::SeqCst) {
                        if event.is_set() {
                            flag.store(true, Ordering::SeqCst);
                            return;
                        }
                        std::thread::sleep(Duration::from_millis(1));
                    }
                })
                .ok()
        };
        Some(Mirror { flag, done, thread })
    }

    fn flag(mirror: &Option<Mirror>) -> Option<&AtomicBool> {
        mirror.as_ref().map(|m| m.flag.as_ref())
    }
}

impl Drop for Mirror {
    fn drop(&mut self) {
        self.done.store(true, Ordering::SeqCst);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

// ---------------------------------------------------------------------------------------------
// The store

/// [`DataStore`] as the workspace's [`ws::DataStore`]. Cloning shares the store and its
/// capability table (the parity helper keeps a clone for the store's own methods).
#[derive(Clone)]
pub struct WorkspaceStore {
    store: Arc<DataStore>,
    runner: PathBuf,
    capabilities: Arc<Mutex<HashMap<String, Migration>>>,
}

impl WorkspaceStore {
    /// `DataStore(workspace_root)` with the runner next to the host executable.
    pub fn new(workspace_root: &Path) -> Result<WorkspaceStore, ws::DataError> {
        let runner = default_runner().map_err(|_| ws::DataError("runner_unavailable".into()))?;
        WorkspaceStore::with_runner(workspace_root, runner)
    }

    /// `DataStore(workspace_root)` with an explicit runner binary.
    pub fn with_runner(workspace_root: &Path, runner: impl Into<PathBuf>) -> Result<WorkspaceStore, ws::DataError> {
        let store = DataStore::new(workspace_root).map_err(data_error)?;
        Ok(WorkspaceStore { store: Arc::new(store), runner: runner.into(), capabilities: Arc::default() })
    }

    /// The factory [`earendel_sandbox::Workspace::set_data_store_factory`] takes.
    pub fn factory(runner: PathBuf) -> ws::DataStoreFactory {
        Box::new(move |root| Ok(Box::new(WorkspaceStore::with_runner(root, runner.clone())?) as Box<dyn ws::DataStore>))
    }

    /// The data crate's store (`inspect`, `root`).
    pub fn store(&self) -> &DataStore {
        &self.store
    }

    pub fn runner(&self) -> &Path {
        &self.runner
    }

    fn table(&self) -> MutexGuard<'_, HashMap<String, Migration>> {
        self.capabilities.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// The workspace's view of a capability this store handed out.
    pub fn view(&self, token: &str) -> Option<ws::Migration> {
        self.table().get(token).map(view)
    }

    /// Run `f` with the exact capability behind `migration`, or refuse with `invalid_stage`.
    fn with<T>(&self, migration: &ws::Migration, f: impl FnOnce(&Migration) -> Result<T, crate::DataError>) -> Result<T, ws::DataError> {
        let table = self.table();
        match table.get(&migration.token) {
            Some(capability) if view(capability) == *migration => f(capability).map_err(data_error),
            _ => Err(ws::DataError("invalid_stage".into())),
        }
    }
}

/// The plain fields the workspace carries.
fn view(migration: &Migration) -> ws::Migration {
    ws::Migration {
        token: migration.token().to_owned(),
        directory: migration.directory(),
        database: migration.database(),
        sql: migration.sql(),
        data_id: migration.data_id().to_owned(),
        base_version: migration.base_version(),
        input_sha256: migration.input_sha256().to_owned(),
        sql_sha256: migration.sql_sha256().to_owned(),
    }
}

impl ws::DataStore for WorkspaceStore {
    fn import_selected(&mut self, source: &Path, closed_confirmed: bool, cancel: Option<&Event>) -> Result<Value, ws::DataError> {
        let mirror = Mirror::new(cancel);
        self.store.import_selected(source, closed_confirmed, Mirror::flag(&mirror)).map(|v| to_json(&v)).map_err(data_error)
    }

    fn rollback(&mut self, data_id: &str, cancel: Option<&Event>) -> Result<Value, ws::DataError> {
        let mirror = Mirror::new(cancel);
        self.store.rollback(data_id, Mirror::flag(&mirror)).map(|v| to_json(&v)).map_err(data_error)
    }

    fn prepare_migration(&mut self, data_id: &str, sql: &str, private_dir: &Path, expected_version: i64, cancel: Option<&Event>) -> Result<ws::Migration, ws::DataError> {
        let mirror = Mirror::new(cancel);
        let migration = self.store.prepare_migration(data_id, Some(sql), private_dir, expected_version, Mirror::flag(&mirror)).map_err(data_error)?;
        let seen = view(&migration);
        self.table().insert(seen.token.clone(), migration);
        Ok(seen)
    }

    /// `migration.argv(python)` became `earendel-migrate DATABASE SQL INPUT SQL_SHA VERSION`:
    /// the host interpreter is not used.
    fn migration_argv(&self, migration: &ws::Migration, _python: &str) -> Vec<String> {
        self.with(migration, |capability| Ok(capability.argv(&self.runner)))
            .map(|argv| argv.into_iter().map(|part| part.to_string_lossy().into_owned()).collect())
            .unwrap_or_default()
    }

    fn verify_stage(&mut self, migration: &ws::Migration, execution: &Value, cancel: Option<&Event>) -> Result<Value, ws::DataError> {
        let mirror = Mirror::new(cancel);
        let execution = from_json(execution);
        self.with(migration, |capability| self.store.verify_stage(capability, &execution, Mirror::flag(&mirror))).map(|v| to_json(&v))
    }

    fn promote(&mut self, migration: &ws::Migration, execution: &Value, cancel: Option<&Event>) -> Result<Value, ws::DataError> {
        let mirror = Mirror::new(cancel);
        let execution = from_json(execution);
        self.with(migration, |capability| self.store.promote(capability, &execution, Mirror::flag(&mirror))).map(|v| to_json(&v))
    }

    fn recover_promotion(&mut self, migration: &ws::Migration) -> Result<Value, ws::DataError> {
        self.with(migration, |capability| self.store.recover_promotion(capability)).map(|v| to_json(&v))
    }

    fn discard(&mut self, migration: &ws::Migration) -> Result<(), ws::DataError> {
        self.with(migration, |capability| self.store.discard(capability))
    }
}

#[cfg(test)]
#[path = "workspace_store_tests.rs"]
mod tests;
