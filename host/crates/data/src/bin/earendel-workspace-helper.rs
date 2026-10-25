//! Parity tooling only: the sandbox crate's `earendel-sandbox-helper` (the same source file, as
//! a module) with the Rust copied-data store installed, so `RustWorkspace` runs the Rust
//! `Workspace` on the Rust `DataStore` and the real `earendel-migrate` runner. The sandbox crate
//! cannot build this itself: `earendel-data` depends on `earendel-sandbox`.
//!
//! `{"op": "new", ..., "store": "python"}` keeps the Python callback store; `"migrate"` names the
//! runner (default: `earendel-migrate` next to this binary).

#[path = "../../../sandbox/src/bin/earendel-sandbox-helper.rs"]
mod helper;

use std::path::Path;
use std::sync::Arc;

use earendel_data::workspace_store::{default_runner, from_json, to_json, WorkspaceStore};
use earendel_sandbox::exec::Event;
use earendel_sandbox::staging::{DataError, DataStore, Migration};
use serde_json::{json, Value};

fn migration_json(migration: &Migration) -> Value {
    json!({"token": migration.token, "directory": migration.directory.to_string_lossy(), "database": migration.database.to_string_lossy(),
           "sql": migration.sql.to_string_lossy(), "data_id": migration.data_id, "base_version": migration.base_version,
           "input_sha256": migration.input_sha256, "sql_sha256": migration.sql_sha256})
}

struct Ops(WorkspaceStore);

impl Ops {
    fn migration(&self, args: &Value) -> Result<Migration, DataError> {
        self.0.view(args["token"].as_str().unwrap_or("")).ok_or_else(|| DataError("invalid_stage".into()))
    }
}

fn closed(error: earendel_data::DataError) -> DataError {
    DataError(error.0.to_owned())
}

impl helper::StoreOps for Ops {
    fn op(&self, method: &str, args: &Value, cancel: Option<&Event>) -> Result<Value, DataError> {
        let text = |key: &str| args[key].as_str().unwrap_or("").to_owned();
        let mut store = self.0.clone();
        match method {
            "root" => Ok(json!({"$path": store.store().root().to_string_lossy()})),
            "inspect" => store.store().inspect(&text("data_id")).map(|v| to_json(&v)).map_err(closed),
            "import_selected" => store.import_selected(Path::new(&text("source")), args["closed_confirmed"].as_bool().unwrap_or(false), cancel),
            "rollback" => store.rollback(&text("data_id"), cancel),
            "prepare_migration" => {
                let Some(version) = args["expected_version"].as_i64() else { return Err(DataError("version_changed".into())) };
                let Some(sql) = args["sql"].as_str() else { return Err(DataError("invalid_migration".into())) };
                store.prepare_migration(&text("data_id"), sql, Path::new(&text("private_dir")), version, cancel).map(|m| migration_json(&m))
            }
            "argv" => Ok(json!(store.migration_argv(&self.migration(args)?, &text("python")))),
            "verify_stage" => store.verify_stage(&self.migration(args)?, &args["execution"], cancel),
            "promote" => store.promote(&self.migration(args)?, &args["execution"], cancel),
            "recover_promotion" => store.recover_promotion(&self.migration(args)?),
            "discard" => store.discard(&self.migration(args)?).map(|()| Value::Null),
            // Round trip of the value conversion (differential tooling).
            "echo" => Ok(to_json(&from_json(&args["value"]))),
            _ => Err(DataError("unknown_store_method".into())),
        }
    }
}

fn factory(root: &Path, migrate: Option<&Path>) -> Result<helper::RustStore, DataError> {
    let runner = match migrate {
        Some(path) => path.to_owned(),
        None => default_runner().map_err(|_| DataError("runner_unavailable".into()))?,
    };
    let store = WorkspaceStore::with_runner(root, runner)?;
    Ok((Box::new(store.clone()), Arc::new(Ops(store))))
}

fn main() {
    helper::main_with_rust_store(factory);
}
