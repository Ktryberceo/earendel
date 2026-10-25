//! Parity tooling only: Workspaces held by handle, driven by JSON lines on stdin.
//!
//! Requests (each with an `"id"`):
//! - `{"op": "new", "root", "python", "support_dir"}` → a handle;
//! - `{"op": "call", "handle", "method", "args": {...}}` → the method's answer;
//! - `{"op": "event_new"}` → an event id; `{"op": "event_set", "event"}`;
//! - `{"op": "state", "handle"}` / `{"op": "set", "handle", "field", "value"}`: the attributes
//!   Python tests read or override (`_tools`, `_sdk`, `_node_isolation_supported`, `_running`,
//!   `_api_sessions`, `_verified`, `last_test_ports`);
//! - `{"op": "lease_close", "handle", "token"}`; `{"op": "drop", "handle"}`;
//! - `{"op": "reply", "callback", "ok" | "error"}`: the answer to a callback.
//!
//! Answers: `{"id", "ok": value}` or `{"id", "error": {"type", "message" | "errno"}}`. While a call
//! runs, the helper may ask the proxy `{"callback": n, "for": id, "method", "args"}`: that is how
//! the copied-data store (`developer_data.DataStore`, still Python) is reached, through the
//! [`DataStore`] trait the Rust workspace defines.
//!
//! The Rust store (`earendel-data`): this file is also built, as a module, into the data crate's
//! `earendel-workspace-helper`, which installs [`main_with_rust_store`]. That binary uses the Rust
//! store by default; `"store": "python"` in `new` keeps the Python callback above (parity runs),
//! and `"migrate"` names the `earendel-migrate` runner (default: next to the helper). Then
//! `{"op": "store", "handle", "method", "args"}` calls the store's own methods (`root`,
//! `inspect`, `prepare_migration`, `discard`, ... by migration token). Built here, in the sandbox
//! crate (which cannot depend on the data crate), only the Python store exists.
//! `_execute` and `_migration_policy` are callable too (the Python tests that call them directly).
//!
//! Calls run on their own threads; a workspace is behind a mutex (one owner at a time, like the
//! job that owns it), its cross-thread state (`StateHandle`, leases, events) is not.
//!
//! JSON boundary (Python's `isinstance` checks): a path argument that is not a string becomes
//! `"\0"` (`_parts` refuses it with `unsafe_path`, as Python does); a non-number timeout NaN;
//! other wrong types map to the `None`/`Invalid` arguments the Rust methods take.

use std::collections::HashMap;
use std::io::{BufRead, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::sync::{LazyLock, OnceLock};

use earendel_sandbox::exec::Event;
use earendel_sandbox::leases::LoopbackLease;
use earendel_sandbox::observe::Number;
use earendel_sandbox::runs::{Argv, Identity, Input};
use earendel_sandbox::staging::{DataError, DataStore, Migration, StageOutcome};
use earendel_sandbox::workspace::{Error, HostConfig, StateHandle, Workspace};
use serde_json::{json, Map, Value};

// ---------------------------------------------------------------------------------------------
// Link: output lines and callbacks

pub(crate) struct Link {
    pub(crate) out: Mutex<std::io::Stdout>,
    pub(crate) next_callback: AtomicU64,
    pub(crate) waiting: Mutex<HashMap<u64, mpsc::Sender<Value>>>,
}

impl Link {
    pub(crate) fn send(&self, value: &Value) {
        let mut out = self.out.lock().unwrap_or_else(|e| e.into_inner());
        let _ = writeln!(out, "{value}");
        let _ = out.flush();
    }

    /// Ask the proxy and wait for its reply.
    fn callback(&self, call: u64, method: &str, args: Value) -> Value {
        let id = self.next_callback.fetch_add(1, Ordering::SeqCst);
        let (sender, receiver) = mpsc::channel();
        self.waiting.lock().unwrap_or_else(|e| e.into_inner()).insert(id, sender);
        self.send(&json!({"callback": id, "for": call, "method": method, "args": args}));
        receiver.recv().unwrap_or_else(|_| json!({"error": "helper_link_closed"}))
    }

    fn reply(&self, id: u64, value: Value) {
        if let Some(sender) = self.waiting.lock().unwrap_or_else(|e| e.into_inner()).remove(&id) {
            let _ = sender.send(value);
        }
    }
}

// ---------------------------------------------------------------------------------------------
// The Python DataStore behind the trait

struct CallbackStore {
    link: Arc<Link>,
    handle: u64,
    /// The call currently using the store (callbacks name it so the proxy finds its arguments).
    call: Arc<AtomicU64>,
}

fn migration_json(migration: &Migration) -> Value {
    json!({"token": migration.token, "directory": migration.directory.to_string_lossy(), "database": migration.database.to_string_lossy(),
           "sql": migration.sql.to_string_lossy(), "data_id": migration.data_id, "base_version": migration.base_version,
           "input_sha256": migration.input_sha256, "sql_sha256": migration.sql_sha256})
}

fn migration_from(value: &Value) -> Option<Migration> {
    let text = |key: &str| value[key].as_str().map(str::to_owned);
    Some(Migration {
        token: text("token")?,
        directory: PathBuf::from(text("directory")?),
        database: PathBuf::from(text("database")?),
        sql: PathBuf::from(text("sql")?),
        data_id: text("data_id")?,
        base_version: value["base_version"].as_i64()?,
        input_sha256: text("input_sha256")?,
        sql_sha256: text("sql_sha256")?,
    })
}

impl CallbackStore {
    fn ask(&self, method: &str, mut args: Value) -> Result<Value, DataError> {
        args["handle"] = json!(self.handle);
        let answer = self.link.callback(self.call.load(Ordering::SeqCst), method, args);
        match answer.get("error") {
            Some(error) => Err(DataError(error.as_str().unwrap_or("data_error").to_owned())),
            None => Ok(answer.get("ok").cloned().unwrap_or(Value::Null)),
        }
    }
}

impl DataStore for CallbackStore {
    fn import_selected(&mut self, _source: &Path, _closed: bool, _cancel: Option<&Event>) -> Result<Value, DataError> {
        // The proxy passes the caller's own source and cancel_event objects.
        self.ask("import_selected", json!({}))
    }
    fn rollback(&mut self, _data_id: &str, _cancel: Option<&Event>) -> Result<Value, DataError> {
        self.ask("rollback", json!({}))
    }
    fn prepare_migration(&mut self, data_id: &str, sql: &str, private_dir: &Path, expected_version: i64, _cancel: Option<&Event>) -> Result<Migration, DataError> {
        let value = self.ask("prepare_migration", json!({"data_id": data_id, "sql": sql, "private_dir": private_dir.to_string_lossy(), "expected_version": expected_version}))?;
        migration_from(&value).ok_or_else(|| DataError("invalid_migration".into()))
    }
    fn migration_argv(&self, migration: &Migration, python: &str) -> Vec<String> {
        self.ask("migration_argv", json!({"token": migration.token, "python": python}))
            .ok()
            .and_then(|v| v.as_array().map(|a| a.iter().filter_map(|s| s.as_str().map(str::to_owned)).collect()))
            .unwrap_or_default()
    }
    fn verify_stage(&mut self, migration: &Migration, execution: &Value, _cancel: Option<&Event>) -> Result<Value, DataError> {
        self.ask("verify_stage", json!({"token": migration.token, "execution": execution}))
    }
    fn promote(&mut self, migration: &Migration, execution: &Value, _cancel: Option<&Event>) -> Result<Value, DataError> {
        self.ask("promote", json!({"token": migration.token, "execution": execution}))
    }
    fn recover_promotion(&mut self, migration: &Migration) -> Result<Value, DataError> {
        self.ask("recover_promotion", json!({"token": migration.token}))
    }
    fn discard(&mut self, migration: &Migration) -> Result<(), DataError> {
        self.ask("discard", json!({"token": migration.token})).map(|_| ())
    }
}

// ---------------------------------------------------------------------------------------------
// The Rust store behind the trait (only when built into earendel-workspace-helper)

/// The store's own methods the proxy calls directly (`data_store().inspect(...)`, `.root`).
pub(crate) trait StoreOps: Send + Sync {
    fn op(&self, method: &str, args: &Value, cancel: Option<&Event>) -> Result<Value, DataError>;
}

/// A workspace's store and its direct-call handle.
pub(crate) type RustStore = (Box<dyn DataStore>, Arc<dyn StoreOps>);

/// `(workspace root, runner path)` → [`RustStore`].
pub(crate) type RustStoreFactory = fn(&Path, Option<&Path>) -> Result<RustStore, DataError>;

static RUST_STORE: OnceLock<RustStoreFactory> = OnceLock::new();
static RUST_STORES: LazyLock<Mutex<HashMap<u64, Arc<dyn StoreOps>>>> = LazyLock::new(Mutex::default);

/// Install the Rust store for every later `new` (a binary that links one and runs its own loop).
#[allow(dead_code)]
pub(crate) fn use_rust_store(factory: RustStoreFactory) {
    let _ = RUST_STORE.set(factory);
}

/// The entry point of a binary that links a Rust store.
#[allow(dead_code, clippy::main_recursion)]
pub(crate) fn main_with_rust_store(factory: RustStoreFactory) {
    use_rust_store(factory);
    main();
}

/// The Rust store's factory for `new`, unless the request asks for the Python store.
fn rust_store(request: &Value, handle: u64) -> Option<earendel_sandbox::staging::DataStoreFactory> {
    let factory = *RUST_STORE.get()?;
    if request["store"].as_str() == Some("python") {
        return None;
    }
    let migrate = request["migrate"].as_str().map(PathBuf::from);
    Some(Box::new(move |root| {
        let (store, ops) = factory(root, migrate.as_deref())?;
        RUST_STORES.lock().unwrap_or_else(|e| e.into_inner()).insert(handle, ops);
        Ok(store)
    }))
}

// ---------------------------------------------------------------------------------------------
// Handles

pub(crate) struct Held {
    /// Shared so host sessions (earendel-preview-helper) can hold the workspace with its lock.
    pub(crate) workspace: Arc<Mutex<Workspace>>,
    pub(crate) state: StateHandle,
    pub(crate) call: Arc<AtomicU64>,
    pub(crate) leases: Mutex<HashMap<String, LoopbackLease>>,
}

#[derive(Default)]
pub(crate) struct Registry {
    pub(crate) workspaces: Mutex<HashMap<u64, Arc<Held>>>,
    pub(crate) events: Mutex<HashMap<u64, Event>>,
    pub(crate) next: AtomicU64,
}

impl Registry {
    pub(crate) fn id(&self) -> u64 {
        self.next.fetch_add(1, Ordering::SeqCst) + 1
    }
    pub(crate) fn held(&self, handle: &Value) -> Result<Arc<Held>, Value> {
        let handle = handle.as_u64().unwrap_or(0);
        self.workspaces.lock().unwrap_or_else(|e| e.into_inner()).get(&handle).cloned().ok_or_else(|| failure("ValueError", "unknown handle"))
    }
    pub(crate) fn event(&self, value: &Value) -> Option<Event> {
        let id = value.get("$event")?.as_u64()?;
        self.events.lock().unwrap_or_else(|e| e.into_inner()).get(&id).cloned()
    }
}

pub(crate) fn failure(kind: &str, message: &str) -> Value {
    json!({"type": kind, "message": message})
}

pub(crate) fn error_json(error: &Error) -> Value {
    match error {
        Error::Workspace(error) => failure("WorkspaceError", error.code()),
        Error::Os(errno) => json!({"type": "OSError", "errno": errno}),
        Error::Data(code) => failure("DataError", code),
        Error::Value => failure("ValueError", "embedded null byte"),
        Error::Timeout => failure("TimeoutExpired", "timeout"),
        Error::Aborted => failure("CancelledError", "aborted"),
    }
}

// ---------------------------------------------------------------------------------------------
// Argument conversion (the JSON boundary)

/// A path argument: a string, or `"\0"` for anything else (`_parts` refuses it: unsafe_path).
fn path_arg(value: &Value) -> String {
    value.as_str().map(str::to_owned).unwrap_or_else(|| "\0".to_owned())
}

fn is_int(value: &Value) -> bool {
    matches!(value, Value::Number(n) if !n.to_string().contains(['.', 'e', 'E']))
}

/// `isinstance(x, (int, float)) and not isinstance(x, bool)` as f64, NaN otherwise.
fn number(value: &Value) -> f64 {
    match value {
        Value::Number(n) => n.as_f64().unwrap_or(f64::NAN),
        Value::Object(map) => map.get("$float").and_then(Value::as_str).map(|s| s.parse().unwrap_or(f64::NAN)).unwrap_or(f64::NAN),
        _ => f64::NAN,
    }
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn unhex(text: &str) -> Option<Vec<u8>> {
    if !text.len().is_multiple_of(2) {
        return None;
    }
    (0..text.len()).step_by(2).map(|i| u8::from_str_radix(&text[i..i + 2], 16).ok()).collect()
}

/// `{"$bytes": hex}` is bytes.
fn bytes_arg(value: &Value) -> Option<Vec<u8>> {
    unhex(value.get("$bytes")?.as_str()?)
}

fn input_arg(value: &Value) -> Input {
    match value {
        Value::Null => Input::None,
        other => bytes_arg(other).map(Input::Bytes).unwrap_or(Input::Invalid),
    }
}

fn argv_arg(value: &Value) -> Argv {
    match value.as_array() {
        Some(items) if items.iter().all(Value::is_string) => Argv::Strings(items.iter().map(|s| s.as_str().unwrap_or_default().to_owned()).collect()),
        _ => Argv::Invalid,
    }
}

fn identity_json(identity: &Identity, args: &Value) -> Value {
    match identity {
        Identity::Raw => json!({"$tuple": [args["profile"], args["path"]]}),
        Identity::Rust(profile, commands) => json!({"$tuple": [profile, {"$tuple": commands.iter().map(|c| json!({"$tuple": c})).collect::<Vec<_>>()}]}),
        Identity::Python(profile, path) => json!({"$tuple": [profile, path]}),
        Identity::Node(profile, files) => json!({"$tuple": [profile, {"$tuple": files}]}),
    }
}

fn rows_json(rows: &[earendel_sandbox::workspace::Row]) -> Value {
    Value::Array(rows.iter().map(|r| r.to_json()).collect())
}

// ---------------------------------------------------------------------------------------------
// Dispatch

fn call(registry: &Registry, held: &Held, method: &str, args: &Value) -> Result<Value, Value> {
    let cancel = registry.event(&args["cancel_event"]);
    let cancel = cancel.as_ref();
    let text = |key: &str| path_arg(&args[key]);
    let opt_text = |key: &str| args[key].as_str().map(str::to_owned);
    let mut ws = held.workspace.lock().unwrap_or_else(|e| e.into_inner());
    // Python's task cancellation of this call (see Workspace::set_abort).
    ws.set_abort(registry.event(&args["abort_event"]));
    let e = |error: Error| error_json(&error);
    let value = match method {
        "list_files" => rows_json(&ws.list_files().map_err(e)?),
        "artifacts" => rows_json(&ws.artifacts().map_err(e)?),
        "read_file" => json!(ws.read_file(&text("relative_path")).map_err(e)?),
        "write_file" => {
            let Some(content) = opt_text("text") else { return Err(failure("WorkspaceError", "invalid_text")) };
            let written = ws.write_file(&text("relative_path"), &content).map_err(e)?;
            json!({"path": written.path, "bytes": written.bytes, "sha256": written.sha256})
        }
        "rollback_file" => {
            ws.rollback_file(&text("relative_path")).map_err(e)?;
            json!({"rolled_back": true})
        }
        "remove_stray_outputs" => json!(ws.remove_stray_outputs().map_err(e)?),
        "prerequisites" => ws.prerequisites().to_json(),
        "commands" => ws.commands(),
        "shell_programs" => json!(ws.shell_programs()),
        "install_package" => Workspace::install_package(&text("name")),
        "write_output" => {
            ws.write_output(&text("relative"), bytes_arg(&args["payload"]).as_deref()).map_err(e)?;
            Value::Null
        }
        "remove_output" => {
            ws.remove_output(&text("relative")).map_err(e)?;
            Value::Null
        }
        "read_memory" => json!(ws.read_memory().map_err(e)?),
        "write_memory" => {
            ws.write_memory(args["text"].as_str()).map_err(e)?;
            Value::Null
        }
        "export_zip" => json!({"$bytes": hex(&ws.export_zip().map_err(e)?)}),
        "export_source_zip" => {
            let exported = ws.export_source_zip(args["reason"].as_str().unwrap_or("")).map_err(e)?;
            json!({"payload": {"$bytes": hex(&exported.payload)}, "sha256": exported.sha256,
                   "sources": exported.sources.iter().map(|(p, b, s)| json!({"path": p, "bytes": b, "sha256": s})).collect::<Vec<_>>()})
        }
        "package_app" => ws.package_app(args["name"].as_str().unwrap_or("")).map_err(e)?.to_json(),
        "copy_app_to" => json!({"$path": ws.copy_app_to(Path::new(&text("directory")), args["name"].as_str().unwrap_or("")).map_err(e)?.to_string_lossy()}),
        "check_identity" => match (args["profile"].as_str(), args["path"].as_str()) {
            (Some(profile), Some(path)) => identity_json(&ws.check_identity(profile, path), args),
            _ => identity_json(&Identity::Raw, args),
        },
        "command_argv" => json!(ws.command_argv(&argv_arg(&args["argv"])).map_err(e)?),
        "run" => {
            let (profile, path) = (args["profile"].as_str(), args["path"].as_str());
            let (profile, timeout) = match (profile, path) {
                (Some(profile), Some(_)) => (profile.to_owned(), number(&args["timeout"])),
                _ => (String::new(), f64::NAN),
            };
            ws.run(&profile, path.unwrap_or(""), cancel, timeout).map_err(e)?.to_json()
        }
        "run_command" => {
            let cwd = match &args["cwd"] {
                Value::String(s) => s.clone(),
                Value::Null | Value::Bool(false) => String::new(),
                Value::Number(n) if n.as_f64() == Some(0.0) => String::new(),
                _ => "\0".to_owned(),
            };
            let file_limit = match &args["file_limit"] {
                Value::Bool(b) => Some(i128::from(*b)),
                value if is_int(value) => Some(value.to_string().parse::<i128>().unwrap_or(i128::MAX)),
                _ => None,
            };
            ws.run_command(&argv_arg(&args["argv"]), cancel, number(&args["timeout"]), &cwd, file_limit, &input_arg(&args["stdin"])).map_err(e)?.to_json()
        }
        "run_shell" => ws.run_shell(args["script"].as_str(), cancel, number(&args["timeout"]), &input_arg(&args["stdin"])).map_err(e)?.to_json(),
        "admission" => ws.admission().map_err(e)?,
        "observe_app" => {
            let seconds = match &args["seconds"] {
                Value::Bool(b) => Some(Number::Int(i64::from(*b))),
                value if is_int(value) => value.as_i64().map(Number::Int),
                Value::Number(n) => n.as_f64().map(Number::Float),
                other => Some(Number::Float(number(other))).filter(|n| matches!(n, Number::Float(x) if !x.is_nan())),
            };
            ws.observe_app(seconds, args["keys"].as_str(), cancel, args["screen"].as_str(), args["screen_after"].as_str()).map_err(e)?
        }
        "data_store" => {
            ws.data_store().map_err(e)?;
            Value::Null
        }
        "_migration_policy" => {
            let host = earendel_sandbox::policy::Host { root: ws.root().to_string_lossy().into_owned(), tools: ws.tools.clone(), lease_ports: vec![] };
            json!(earendel_sandbox::policy::migration_policy(&host, &text("directory"), &text("sql")).map_err(|error| e(error.into()))?)
        }
        "_execute" => {
            let host = earendel_sandbox::policy::Host { root: ws.root().to_string_lossy().into_owned(), tools: ws.tools.clone(), lease_ports: vec![] };
            let root = earendel_sandbox::fsops::Root::create(ws.root()).map_err(|error| e(error.into()))?;
            let sandbox = earendel_sandbox::exec::Sandbox { root, host, sdk: ws.sdk.clone(), arm64: cfg!(target_arch = "aarch64") };
            let Argv::Strings(argv) = argv_arg(&args["argv"]) else { return Err(failure("TypeError", "argv")) };
            let mut request = earendel_sandbox::exec::Request::new(argv, args["policy"].as_str().unwrap_or("").to_owned(), PathBuf::from(text("private")), number(&args["timeout"]));
            request.cancel = cancel.cloned().into_iter().collect();
            let outcome = sandbox.execute(request).map_err(|_| failure("ValueError", "execute"))?;
            earendel_sandbox::runs::Report::from_outcome(&outcome).to_json()
        }
        "import_copied_data" => ws.import_copied_data(Path::new(&text("source")), args["closed_confirmed"].as_bool().unwrap_or(false), cancel).map_err(e)?,
        "rollback_copied_data" => ws.rollback_copied_data(&text("data_id"), cancel).map_err(e)?,
        "stage_migration" => {
            let expected = if is_int(&args["expected_version"]) { args["expected_version"].as_i64() } else { None };
            let timeout = number(&args["timeout"]);
            match ws.stage_migration(&text("data_id"), expected, &text("path"), cancel, timeout).map_err(e)? {
                StageOutcome::Staged(stage) => json!({"staged": {"nonce": stage.nonce, "migration": migration_json(&stage.migration),
                                                                 "execution": stage.execution.to_json(), "proof": stage.proof}}),
                StageOutcome::Failed(report) => json!({"failed": report.to_json()}),
            }
        }
        "promote_migration" => ws.promote_migration(&text("token"), &text("nonce"), cancel).map_err(e)?,
        "recover_migration_promotion" => ws.recover_migration_promotion(&text("token"), &text("nonce")).map_err(e)?,
        "discard_migration" => {
            ws.discard_migration(&text("token"), &text("nonce")).map_err(e)?;
            Value::Null
        }
        "_lease_loopback_listener" => {
            let Some(ipv6) = args["ipv6"].as_bool() else { return Err(failure("WorkspaceError", "invalid_loopback_lease")) };
            let lease = ws.lease_loopback_listener(ipv6).map_err(e)?;
            let answer = lease_json(&lease);
            held.leases.lock().unwrap_or_else(|e| e.into_inner()).insert(lease.token().to_owned(), lease);
            answer
        }
        "_sources" => rows_json(&ws.sources().map_err(e)?),
        "_bytes" => {
            let limit = args["limit"].as_u64().unwrap_or(earendel_sandbox::MAX_FILE_BYTES as u64) as usize;
            json!({"$bytes": hex(&ws.bytes(&text("relative"), args["internal"].as_bool().unwrap_or(false), limit).map_err(e)?)})
        }
        "_atomic" => {
            let Some(payload) = bytes_arg(&args["payload"]) else { return Err(failure("TypeError", "payload")) };
            ws.atomic(&text("relative"), &payload, args["internal"].as_bool().unwrap_or(false), args["mode"].as_u64().unwrap_or(0o600) as u32).map_err(e)?;
            Value::Null
        }
        "_commands" => {
            let (commands, produced) = ws.commands_for(&text("profile"), &text("path")).map_err(e)?;
            json!({"$tuple": [commands, produced]})
        }
        "_lease_snapshot" => Value::Array(
            ws.lease_snapshot().into_iter().map(|r| json!({"$tuple": [r.token, r.listener_fd, r.guard_fd, r.host, r.port]})).collect(),
        ),
        "_release_loopback_leases" => {
            ws.release_loopback_leases();
            Value::Null
        }
        other => return Err(failure("AttributeError", other)),
    };
    Ok(value)
}

fn lease_json(lease: &LoopbackLease) -> Value {
    let (host, port) = lease.endpoint();
    json!({"token": lease.token(), "endpoint": [host, port], "fileno": lease.fileno(), "revoked": lease.revoked()})
}

fn tools_json(ws: &Workspace) -> Value {
    let mut map = Map::new();
    for (name, path) in ws.tools.items() {
        map.insert(name.into(), json!(path));
    }
    // `items()` drops empty strings; keep the raw value of python.
    map.insert("python".into(), json!(ws.tools.python));
    Value::Object(map)
}

fn set_tool(ws: &mut Workspace, name: &str, value: Option<String>) {
    let tools = &mut ws.tools;
    match name {
        "python" => tools.python = value.unwrap_or_default(),
        "rustc" => tools.rustc = value,
        "cargo" => tools.cargo = value,
        "node" => tools.node = value,
        "sandbox-exec" => tools.sandbox_exec = value,
        "clang" => tools.clang = value,
        "ffmpeg" => tools.ffmpeg = value,
        "ffprobe" => tools.ffprobe = value,
        _ => {}
    }
}

fn state(held: &Held) -> Value {
    let mut value = json!({
        "running": held.state.running(),
        "api_sessions": held.state.api_sessions(),
        "probe_cache": held.state.probe_cache_len(),
        "lease_cancel": held.state.lease_cancel(),
    });
    // The rest needs the workspace itself: only when no call holds it.
    if let Ok(ws) = held.workspace.try_lock() {
        value["tools"] = tools_json(&ws);
        value["sdk"] = json!(ws.sdk);
        value["node_isolation_supported"] = json!(ws.node_isolation_supported);
        value["last_test_ports"] = json!(ws.last_test_ports);
        value["root"] = json!(ws.root().to_string_lossy());
        value["migration_stages"] = json!(ws.migration_stage_tokens());
        value["packaged_app"] = ws.packaged_app().map(|m| m.to_json()).unwrap_or(Value::Null);
        value["lease_tokens"] = json!(ws.lease_tokens());
        value["verified"] = Value::Array(ws.verified_rows().iter().map(|r| r.to_json()).collect());
    }
    value
}

fn set(held: &Held, field: &str, value: &Value) -> Result<Value, Value> {
    match field {
        "running" => held.state.set_running(value.as_bool().unwrap_or(false)),
        "api_sessions" => {
            let tokens: Vec<String> = value.as_array().map(|a| a.iter().filter_map(|t| t.as_str().map(str::to_owned)).collect()).unwrap_or_default();
            held.state.set_api_sessions(tokens.into_iter().map(|t| (t, Arc::new(|| {}) as Arc<dyn Fn() + Send + Sync>)).collect());
        }
        _ => {
            let mut ws = held.workspace.lock().unwrap_or_else(|e| e.into_inner());
            match field {
                "sdk" => ws.sdk = value.as_str().map(str::to_owned),
                "node_isolation_supported" => ws.node_isolation_supported = value.as_bool().unwrap_or(false),
                "tools" => {
                    if let Some(map) = value.as_object() {
                        for (name, path) in map {
                            set_tool(&mut ws, name, path.as_str().map(str::to_owned));
                        }
                    }
                }
                _ => return Err(failure("AttributeError", field)),
            }
        }
    }
    Ok(Value::Null)
}

pub(crate) fn handle(registry: &Arc<Registry>, link: &Arc<Link>, request: Value) {
    let id = request["id"].as_u64().unwrap_or(0);
    let answer = move |result: Result<Value, Value>| match result {
        Ok(value) => json!({"id": id, "ok": value}),
        Err(error) => json!({"id": id, "error": error}),
    };
    match request["op"].as_str().unwrap_or("") {
        "new" => {
            let config = HostConfig {
                python: request["python"].as_str().unwrap_or("").to_owned(),
                support_dir: request["support_dir"].as_str().map(PathBuf::from),
            };
            let result = Workspace::new(Path::new(&path_arg(&request["root"])), &config).map_err(|error| error_json(&error)).map(|mut ws| {
                let handle = registry.id();
                let call = Arc::new(AtomicU64::new(0));
                let store_link = link.clone();
                let store_call = call.clone();
                ws.set_data_store_factory(Box::new(move |_root| {
                    let store = CallbackStore { link: store_link.clone(), handle, call: store_call.clone() };
                    store.ask("new", json!({}))?;
                    Ok(Box::new(store) as Box<dyn DataStore>)
                }));
                if let Some(factory) = rust_store(&request, handle) {
                    ws.set_data_store_factory(factory);
                }
                let held = Held { state: ws.state(), workspace: Arc::new(Mutex::new(ws)), call, leases: Mutex::new(HashMap::new()) };
                registry.workspaces.lock().unwrap_or_else(|e| e.into_inner()).insert(handle, Arc::new(held));
                json!(handle)
            });
            link.send(&answer(result));
        }
        "call" => {
            let registry = registry.clone();
            let link = link.clone();
            std::thread::spawn(move || {
                let result = registry.held(&request["handle"]).and_then(|held| {
                    held.call.store(id, Ordering::SeqCst);
                    call(&registry, &held, request["method"].as_str().unwrap_or(""), &request["args"])
                });
                link.send(&answer(result));
            });
        }
        "event_new" => {
            let event_id = registry.id();
            registry.events.lock().unwrap_or_else(|e| e.into_inner()).insert(event_id, Event::new());
            link.send(&answer(Ok(json!(event_id))));
        }
        "event_set" => {
            if let Some(event) = registry.events.lock().unwrap_or_else(|e| e.into_inner()).get(&request["event"].as_u64().unwrap_or(0)) {
                event.set();
            }
            link.send(&answer(Ok(Value::Null)));
        }
        "state" => link.send(&answer(registry.held(&request["handle"]).map(|held| state(&held)))),
        "set" => {
            let registry = registry.clone();
            let link = link.clone();
            std::thread::spawn(move || {
                let result = registry.held(&request["handle"]).and_then(|held| set(&held, request["field"].as_str().unwrap_or(""), &request["value"]));
                link.send(&answer(result));
            });
        }
        "lease_close" => {
            let result = registry.held(&request["handle"]).map(|held| {
                let lease = held.leases.lock().unwrap_or_else(|e| e.into_inner()).get(request["token"].as_str().unwrap_or("")).cloned();
                match lease {
                    Some(lease) => {
                        lease.close();
                        lease_json(&lease)
                    }
                    None => Value::Null,
                }
            });
            link.send(&answer(result));
        }
        "lease_state" => {
            let result = registry.held(&request["handle"]).map(|held| {
                let leases = held.leases.lock().unwrap_or_else(|e| e.into_inner());
                leases.get(request["token"].as_str().unwrap_or("")).map(lease_json).unwrap_or(Value::Null)
            });
            link.send(&answer(result));
        }
        "parts" => {
            let relative = path_arg(&request["relative"]);
            let result = earendel_sandbox::paths::parts(&relative, request["internal"].as_bool().unwrap_or(false))
                .map(|pieces| json!(pieces))
                .map_err(|error| failure("WorkspaceError", error.code()));
            link.send(&answer(result));
        }
        "install_package" => link.send(&answer(Ok(Workspace::install_package(request["name"].as_str().unwrap_or(""))))),
        // Differential tooling: the ZIP writer and Info.plist alone.
        "zip" => {
            let mut archive = earendel_sandbox::artifacts::ZipWriter::default();
            let mut result = Ok(());
            for entry in request["entries"].as_array().cloned().unwrap_or_default() {
                let data = unhex(entry["data"].as_str().unwrap_or("")).unwrap_or_default();
                if let Err(error) = archive.add(entry["name"].as_str().unwrap_or(""), &data, entry["mode"].as_u64().unwrap_or(0o644) as u32) {
                    result = Err(error_json(&error));
                }
            }
            link.send(&answer(result.map(|()| json!(hex(&archive.finish())))));
        }
        "plist" => {
            use earendel_sandbox::artifacts::{plist_xml, Plist};
            let name = request["name"].as_str().unwrap_or("");
            let identifier = request["identifier"].as_str().unwrap_or("");
            let bytes = plist_xml(&[
                ("CFBundleName", Plist::Text(name)), ("CFBundleDisplayName", Plist::Text(name)), ("CFBundleExecutable", Plist::Text(name)),
                ("CFBundleIdentifier", Plist::Text(identifier)), ("CFBundlePackageType", Plist::Text("APPL")),
                ("CFBundleVersion", Plist::Text("1")), ("CFBundleShortVersionString", Plist::Text("1.0")),
                ("LSMinimumSystemVersion", Plist::Text("11.0")), ("NSHighResolutionCapable", Plist::Bool(true)),
            ]);
            link.send(&answer(Ok(json!(hex(&bytes)))));
        }
        "validate_receipt" => {
            let payload = unhex(request["payload"].as_str().unwrap_or("")).unwrap_or_default();
            let valid = earendel_sandbox::workspace::validate_seal_receipt(&payload, request["root"].as_str().unwrap_or("")).is_some();
            link.send(&answer(Ok(json!(valid))));
        }
        "store" => {
            let registry = registry.clone();
            let link = link.clone();
            std::thread::spawn(move || {
                let ops = RUST_STORES.lock().unwrap_or_else(|e| e.into_inner()).get(&request["handle"].as_u64().unwrap_or(0)).cloned();
                let result = match ops {
                    Some(ops) => {
                        let args = &request["args"];
                        let cancel = registry.event(&args["cancel_event"]);
                        ops.op(request["method"].as_str().unwrap_or(""), args, cancel.as_ref()).map_err(|DataError(code)| failure("DataError", &code))
                    }
                    None => Err(failure("ValueError", "no Rust store for this handle")),
                };
                link.send(&answer(result));
            });
        }
        "drop" => {
            RUST_STORES.lock().unwrap_or_else(|e| e.into_inner()).remove(&request["handle"].as_u64().unwrap_or(0));
            registry.workspaces.lock().unwrap_or_else(|e| e.into_inner()).remove(&request["handle"].as_u64().unwrap_or(0));
            link.send(&answer(Ok(Value::Null)));
        }
        "reply" => link.reply(request["callback"].as_u64().unwrap_or(u64::MAX), request),
        other => link.send(&answer(Err(failure("ValueError", &format!("unknown op {other}"))))),
    }
}

fn main() {
    let registry = Arc::new(Registry::default());
    let link = Arc::new(Link { out: Mutex::new(std::io::stdout()), next_callback: AtomicU64::new(1), waiting: Mutex::new(HashMap::new()) });
    for line in std::io::stdin().lock().lines() {
        let Ok(line) = line else { break };
        if line.trim().is_empty() {
            continue;
        }
        match serde_json::from_str::<Value>(&line) {
            Ok(request) => handle(&registry, &link, request),
            Err(error) => link.send(&json!({"id": 0, "error": failure("ValueError", &error.to_string())})),
        }
    }
}
