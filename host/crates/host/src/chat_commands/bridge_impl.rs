//! Bridge entry points and the Python-backed trait implementations (test tooling).
//!
//! `tests/rust_port/specs/chat_commands.py` wraps the Python objects so their answers are JSON:
//!
//! - `loop` → `LoopAdapter`: `exchange` takes and returns bytes as base64 and answers
//!   `{"ok": {"status", "bytes"|"str"|"other"}}` or `{"error": flags}`; `reply` returns an opaque
//!   handle `send(writer, reply)` writes; `begin_turn` returns a `TurnRef` handle;
//! - a turn dict → `TurnRef` (the same dict, so the task loop sees every change);
//! - `Workspace` → a factory answering `{"ok": WorkspaceAdapter}` or `{"error": flags}`, whose
//!   `run_command` answers the same way;
//! - flags: `{"os": str}` (OSError), `{"value": str}` (ValueError), `{"raised": handle}`.
//!
//! Replies: `{"result": v}` or `{"error": {"kind", "message", "object"?}}`.

use super::*;
use earendel_core::rpc::{PyErr, PyObject};
use std::path::PathBuf;

/// Python exception names caught as `OSError` / `ValueError` when they come from a plain
/// callback (turn dict, trace) rather than an adapter that classifies them itself.
const OS_ERRORS: [&str; 16] = [
    "OSError", "TimeoutError", "ConnectionError", "ConnectionResetError", "ConnectionRefusedError",
    "ConnectionAbortedError", "BrokenPipeError", "FileNotFoundError", "FileExistsError", "PermissionError",
    "IsADirectoryError", "NotADirectoryError", "InterruptedError", "BlockingIOError", "ChildProcessError", "ProcessLookupError",
];
const VALUE_ERRORS: [&str; 6] = ["ValueError", "JSONDecodeError", "UnicodeDecodeError", "UnicodeEncodeError", "WorkspaceError", "Error"];

fn from_py(error: PyErr) -> ChatError {
    if OS_ERRORS.contains(&error.kind.as_str()) {
        ChatError::Os(error.message)
    } else if VALUE_ERRORS.contains(&error.kind.as_str()) {
        ChatError::Value(error.message)
    } else if error.kind == "CancelledError" {
        ChatError::Cancelled
    } else {
        ChatError::Raise(Raise::new(&error.kind, error.message))
    }
}

/// `{"ok": v}` → v; `{"error": flags}` → the error.
fn answer(reply: Value) -> Result<Value, ChatError> {
    if let Some(flags) = reply.get("error") {
        if let Some(text) = flags.get("os") {
            return Err(ChatError::Os(py_str(text)));
        }
        if let Some(text) = flags.get("value") {
            return Err(ChatError::Value(py_str(text)));
        }
        if flags.get("cancelled").is_some() {
            return Err(ChatError::Cancelled);
        }
        return Err(ChatError::Raise(Raise { kind: "object".into(), message: String::new(), object: flags.get("raised").cloned() }));
    }
    Ok(reply.get("ok").cloned().unwrap_or(Value::Null))
}

fn call(object: &PyObject, name: &str, args: Vec<Value>) -> Result<Value, ChatError> {
    object.call(name, args, Map::new()).map_err(from_py)
}

pub(crate) struct PyTrace(PyObject);

impl Trace for PyTrace {
    fn emit(&self, kind: &str, fields: Map<String, Value>) -> Result<(), ChatError> {
        self.0.call("emit", vec![json!(kind)], fields).map(|_| ()).map_err(from_py)
    }
    fn finish(&self, outcome: &str) -> Result<(), ChatError> {
        call(&self.0, "finish", vec![json!(outcome)]).map(|_| ())
    }
}

pub(crate) struct PyTurn(PyObject);

impl Turn for PyTurn {
    type Event = Value;
    type Trace = PyTrace;
    fn get(&self, key: &str) -> Result<Value, ChatError> {
        call(&self.0, "get", vec![json!(key)])
    }
    fn item(&self, key: &str) -> Result<Value, ChatError> {
        call(&self.0, "item", vec![json!(key)])
    }
    fn update(&self, fields: Map<String, Value>) -> Result<(), ChatError> {
        call(&self.0, "update", vec![Value::Object(fields)]).map(|_| ())
    }
    fn cancel_event(&self) -> Result<Value, ChatError> {
        call(&self.0, "cancel_event", vec![])
    }
    fn trace(&self) -> Result<Option<PyTrace>, ChatError> {
        Ok(PyObject::from_value(&call(&self.0, "trace", vec![])?).map(PyTrace))
    }
    fn set_cancel_event(&self) -> Result<(), ChatError> {
        call(&self.0, "set_cancel_event", vec![]).map(|_| ())
    }
    fn cancel_task(&self) -> Result<(), ChatError> {
        call(&self.0, "cancel_task", vec![]).map(|_| ())
    }
}

pub(crate) struct PyLoop(PyObject);

fn body_of(ok: &Value) -> Body {
    if let Some(encoded) = ok.get("bytes").and_then(Value::as_str) {
        return Body::Bytes(b64decode_validate(encoded).unwrap_or_default());
    }
    match ok.get("str") {
        Some(Value::String(s)) => Body::Str(s.clone()),
        _ => Body::Other,
    }
}

impl TaskLoop for PyLoop {
    type Turn = PyTurn;
    type Writer = Value;
    type Reply = Value;
    fn auth_from(&self, headers: &Value) -> Result<Value, ChatError> {
        answer(call(&self.0, "auth_from", vec![headers.clone()])?)
    }
    fn reply(&self, status: u16, body: &str) -> Result<Value, ChatError> {
        answer(call(&self.0, "reply", vec![json!(status), json!(body)])?)
    }
    fn send(&self, writer: &Value, reply: Value) -> Result<(), ChatError> {
        answer(call(&self.0, "send", vec![writer.clone(), reply])?).map(|_| ())
    }
    fn exchange(&self, method: &str, path: &str, headers: &Value, body: Option<&[u8]>, timeout: Option<f64>) -> Result<Response, ChatError> {
        let body = body.map(|b| json!(b64encode(b))).unwrap_or(Value::Null);
        let timeout = timeout.map(|t| if t.fract() == 0.0 { json!(t as i64) } else { json!(t) }).unwrap_or(Value::Null);
        let ok = answer(call(&self.0, "exchange", vec![json!(method), json!(path), headers.clone(), body, timeout])?)?;
        Ok(Response { status: ok["status"].clone(), body: body_of(&ok) })
    }
    fn begin_turn(&self, message_id: &str, chat_id: &Value, headers: &Value) -> Result<(bool, Option<PyTurn>), ChatError> {
        let ok = answer(call(&self.0, "begin_turn", vec![json!(message_id), chat_id.clone(), headers.clone()])?)?;
        Ok((truthy(&ok[0]), PyObject::from_value(&ok[1]).map(PyTurn)))
    }
    fn active_pop(&self, message_id: &str) -> Result<(), ChatError> {
        answer(call(&self.0, "active_pop", vec![json!(message_id)])?).map(|_| ())
    }
    fn declare_message(&self, chat_id: &Value, message_id: &Value, auth: &Value, text: &str, files: &[Value]) -> Result<bool, ChatError> {
        let args = vec![chat_id.clone(), message_id.clone(), auth.clone(), json!(text), Value::Array(files.to_vec())];
        Ok(truthy(&answer(call(&self.0, "declare_message", args)?)?))
    }
    fn remember(&self, turn: &PyTurn) -> Result<(), ChatError> {
        answer(call(&self.0, "remember", vec![turn.0.to_value()])?).map(|_| ())
    }
    fn start_turn(&self, turn: &PyTurn, fields: Map<String, Value>, task_id: &str, trace: &Value) -> Result<(), ChatError> {
        answer(call(&self.0, "start_turn", vec![turn.0.to_value(), Value::Object(fields), json!(task_id), trace.clone()])?).map(|_| ())
    }
    fn spawn_turn(&self, turn: &PyTurn, message_id: &str, body: &Value, command: &str, owner: &str) -> Result<(), ChatError> {
        let args = vec![turn.0.to_value(), json!(message_id), body.clone(), json!(command), json!(owner)];
        answer(call(&self.0, "spawn_turn", args)?).map(|_| ())
    }
}

pub(crate) struct PyWorkspace(PyObject);

impl CommandWorkspace for PyWorkspace {
    type Cancel = Value;
    fn root(&self) -> Result<PathBuf, ChatError> {
        Ok(PathBuf::from(py_str(&answer(call(&self.0, "root", vec![])?)?)))
    }
    fn run_command(&self, argv: &[String], cancel: Option<&Value>, timeout: f64, cwd: &str, file_limit: u64) -> Result<Value, ChatError> {
        let timeout = if timeout.fract() == 0.0 { json!(timeout as i64) } else { json!(timeout) };
        let args = vec![json!(argv), cancel.cloned().unwrap_or(Value::Null), timeout, json!(cwd), json!(file_limit)];
        answer(call(&self.0, "run_command", args)?)
    }
}

fn open_with(factory: &Value) -> impl Fn(&str) -> Result<PyWorkspace, ChatError> + '_ {
    move |root: &str| {
        let object = PyObject::from_value(factory).ok_or_else(|| ChatError::Raise(Raise::new("TypeError", "no Workspace factory")))?;
        let ok = answer(object.invoke(vec![json!(root)], Map::new()).map_err(from_py)?)?;
        PyObject::from_value(&ok).map(PyWorkspace).ok_or_else(|| ChatError::Raise(Raise::new("TypeError", "Workspace factory gave no object")))
    }
}

fn reply(result: Result<Value, ChatError>) -> Value {
    match result {
        Ok(v) => json!({"result": v}),
        Err(ChatError::Os(m)) => json!({"error": {"kind": "OSError", "message": m}}),
        Err(ChatError::Value(m)) => json!({"error": {"kind": "ValueError", "message": m}}),
        Err(ChatError::Cancelled) => json!({"error": {"kind": "CancelledError", "message": ""}}),
        Err(ChatError::Raise(r)) => json!({"error": r.to_json()}),
    }
}

fn limits_of(p: &Value) -> Limits {
    let l = &p["_limits"];
    let d = Limits::default();
    Limits {
        max_outputs: l["MAX_OUTPUTS"].as_u64().map(|n| n as usize).unwrap_or(d.max_outputs),
        max_file: l["MAX_OUTPUT_FILE_BYTES"].as_u64().unwrap_or(d.max_file),
        max_total: l["MAX_TOTAL_OUTPUT_BYTES"].as_u64().unwrap_or(d.max_total),
    }
}

fn object(p: &Value, key: &str) -> Result<PyObject, ChatError> {
    PyObject::from_value(&p[key]).ok_or_else(|| ChatError::Raise(Raise::new("TypeError", format!("{key} is not an object"))))
}

fn sandbox_of(p: &Value) -> Result<ChatSandbox<PyWorkspace>, ChatError> {
    let workspace = PyWorkspace(object(p, "workspace").or_else(|_| object(p, "_workspace"))?);
    Ok(ChatSandbox::from_parts(workspace, PathBuf::from(py_str(&p["inputs"])), PathBuf::from(py_str(&p["outputs"]))))
}

fn outputs_json(found: Vec<(String, Vec<u8>)>) -> Value {
    Value::Array(found.into_iter().map(|(name, data)| json!([name, b64encode(&data)])).collect())
}

fn bytes_param(p: &Value, key: &str) -> Vec<u8> {
    p[key].as_str().and_then(|s| b64decode_validate(s).ok()).unwrap_or_default()
}

/// Differential helper: what `ChatSandbox.run` hands the workspace for `command` and what the
/// host workspace's allowlist makes of it (`shlex.split` then `Workspace.command_argv`), and the
/// program name `run_turn` shows. One host Workspace per root, kept for the process.
fn command_argv(p: &Value) -> Result<Value, ChatError> {
    use earendel_sandbox::runs::Argv;
    use std::sync::{Mutex, OnceLock};
    static CACHE: OnceLock<Mutex<Vec<(String, earendel_sandbox::Workspace)>>> = OnceLock::new();
    let root = py_str(&p["root"]);
    let command = py_str(&p["command"]);
    let program = if text::strip(&command).is_empty() {
        json!("")
    } else {
        match pycompat::shlex::split(&command, false) {
            Ok(argv) => json!(argv.first().cloned().unwrap_or_default()),
            Err(e) => json!({"error": e}),
        }
    };
    let Ok(argv) = pycompat::shlex::split(&command, false) else {
        return Ok(json!({"program": program, "argv": null, "command": "invalid_command"}));
    };
    let mut cache = CACHE.get_or_init(Default::default).lock().unwrap_or_else(|e| e.into_inner());
    if !cache.iter().any(|(r, _)| *r == root) {
        let config = earendel_sandbox::HostConfig { python: py_str(&p["python"]), support_dir: None };
        let workspace = earendel_sandbox::Workspace::new(std::path::Path::new(&root), &config).map_err(|e| ChatError::Value(e.to_string()))?;
        cache.push((root.clone(), workspace));
    }
    let workspace = &cache.iter().find(|(r, _)| *r == root).expect("cached").1;
    let checked = match workspace.command_argv(&Argv::Strings(argv.clone())) {
        Ok(command) => json!(command),
        Err(e) => json!(e.to_string()),
    };
    Ok(json!({"program": program, "argv": argv, "command": checked}))
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    let as_loop = || object(p, "loop").map(PyLoop);
    let as_turn = || object(p, "turn").map(PyTurn);
    Ok(reply(match function {
        "sandboxes_root" => Ok(json!(sandboxes_root())),
        "safe_name" => {
            let taken: Vec<String> = match &p["taken"] {
                Value::Array(items) => items.iter().map(py_str).collect(),
                _ => Vec::new(),
            };
            Ok(json!(safe_name(&p["name"], &taken)))
        }
        "attachments" => attachments(&p["body"]).map(Value::Array).map_err(ChatError::Raise),
        "attachment_note" => attachment_note(&p["body"]).map(|n| json!(n)).map_err(ChatError::Raise),
        "_size" => size_of(&p["count"]).map(|s| json!(s)).map_err(ChatError::Raise),
        "describe" => {
            let cards = p["cards"].as_array().cloned().unwrap_or_default();
            let seconds = p["seconds"].as_f64().unwrap_or(0.0);
            describe(&py_str(&p["command"]), &p["result"], &cards, seconds).map(|t| json!(t)).map_err(ChatError::Raise)
        }
        "ChatSandbox" => {
            let factory = p["_workspace"].clone();
            ChatSandbox::open(&py_str(&p["root"]), open_with(&factory)).map(|s| {
                json!({"workspace": s.workspace.0.to_value(), "inputs": s.inputs.to_string_lossy(), "outputs": s.outputs.to_string_lossy()})
            })
        }
        "ChatSandbox.reset" => sandbox_of(p).and_then(|s| s.reset()).map(|_| Value::Null),
        "ChatSandbox.add_input" => {
            sandbox_of(p).and_then(|s| s.add_input(&py_str(&p["sandbox_name"]), &bytes_param(p, "data"))).map(|v| json!(v))
        }
        "ChatSandbox.read_outputs" => read_outputs(&PathBuf::from(py_str(&p["outputs"])), limits_of(p)).map(outputs_json),
        "ChatSandbox.run" => sandbox_of(p).and_then(|s| {
            let cancel = if p["cancel_event"].is_null() { None } else { Some(&p["cancel_event"]) };
            let timeout = p["timeout"].as_f64().unwrap_or(COMMAND_TIMEOUT_S);
            s.run(&py_str(&p["command"]), cancel, timeout, limits_of(p)).map(|(result, outputs)| json!([result, outputs_json(outputs)]))
        }),
        "upload" => as_loop().and_then(|lp| {
            let turn = as_turn()?;
            upload(&lp, &turn, &py_str(&p["name"]), &bytes_param(p, "payload"), p["_boundary"].as_str())
        }),
        "fetch_input" => as_loop().and_then(|lp| fetch_input(&lp, &as_turn()?, &p["item"]).map(|b| json!(b64encode(&b)))),
        "progress" => as_loop().and_then(|lp| progress(&lp, &as_turn()?, &py_str(&p["text"])).map(|_| Value::Null)),
        "run_turn" => as_loop().and_then(|lp| {
            let turn = as_turn()?;
            let factory = p["_workspace"].clone();
            let probe = PyObject::from_value(&p["_cancelled"]);
            let cancelled = move || probe.as_ref().is_some_and(|probe| probe.invoke(vec![], Map::new()).map(|v| truthy(&v)).unwrap_or(false));
            let open = open_with(&factory);
            run_turn(&lp, &turn, &p["body"], &py_str(&p["command"]), &py_str(&p["owner"]), &open, limits_of(p), &cancelled)
                .map(|_| Value::Null)
        }),
        "dispatch" => as_loop().and_then(|lp| dispatch(&lp, &p["writer"], &p["body"], &p["headers"], &p["trace"], &p["route"]).map(|b| json!(b))),
        "_command_argv" => command_argv(p),
        "stop" => as_turn().and_then(|turn| stop(&turn)).map(|b| json!(b)),
        _ => return Err(format!("chat_commands.{function} is not ported")),
    }))
}
