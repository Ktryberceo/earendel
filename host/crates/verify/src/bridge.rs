//! JSON entry points for the differential runs and the unchanged Python tests (test tooling; the
//! app never calls them). `tests/rust_port/verify/spec.py` replaces the module functions and the
//! methods of `Runner` and `Backend` with proxies that call `portable_verification.<name>` here.
//!
//! The runner's and backend's attributes stay on the Python object ([`PyAttrs`], read and written
//! through the spec's `Glue`), so tests that read `r.report`, replace `r.backend` or patch a
//! backend method keep working; every method body runs in Rust. Python objects travel as handles
//! (`earendel_core::rpc`): the backend object, the task loop, the diagnostics module, turns.
//!
//! Replies: `{"result": v}`, `{"case": [outcome, reason]}` (CaseResult), `{"cancelled": true}`,
//! `{"timeout": true}` or `{"raise": spec}`.

use crate::backend::{self, BackendEnv, ChatLoop, Ref};
use crate::export::{self, DiagnosticsExport};
use crate::report;
use crate::rt::{Attrs, Cancel, Raise, Res, Turn};
use crate::runner::{self, Backend, Diagnostics, RunnerEnv, RunnerRef};
use crate::socket::{Drain, LocalSocket};
use crate::val;
use earendel_core::rpc::PyObject;
use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::{self, HttpRequest, Overrides, PyExc, PyExcData, PyResult};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};

fn v2j(v: &Val) -> Value {
    io::val_to_value(v)
}

fn j2v(v: &Value) -> Val {
    io::value_to_val(v)
}

fn handle(v: &Value) -> Result<PyObject, String> {
    PyObject::from_value(v).ok_or_else(|| "expected a Python object handle".to_string())
}

fn handle_of(v: &Val) -> PyResult<PyObject> {
    PyObject::from_value(&v2j(v)).ok_or_else(|| PyExc::new("TypeError", "expected a Python object"))
}

/// A classified answer of the spec's guards: `{"ok"}` / `{"case"}` / `{"timeout"}` /
/// `{"cancelled"}` / `{"raise": object, "mro": [...], "message": ...}`.
fn classified(v: Value) -> Res<Val> {
    if let Some(ok) = v.get("ok") {
        return Ok(j2v(ok));
    }
    if let Some(case) = v.get("case").and_then(Value::as_array) {
        return Err(Raise::Case(case.first().and_then(Value::as_str).unwrap_or("").to_string(), j2v(case.get(1).unwrap_or(&Value::Null))));
    }
    if v.get("timeout").is_some() {
        return Err(Raise::Timeout);
    }
    if v.get("cancelled").is_some() {
        return Err(Raise::Cancelled);
    }
    if v.get("raise").is_some() {
        let mro: Vec<String> = v["mro"].as_array().map(|a| a.iter().filter_map(|k| k.as_str().map(str::to_string)).collect()).unwrap_or_default();
        let e: PyExc = PyExcData {
            mro: if mro.is_empty() { vec!["Exception".into()] } else { mro },
            message: v["message"].as_str().unwrap_or("").to_string(),
            object: Some(v["raise"].clone()),
            errno: v["errno"].as_i64(),
            ..Default::default()
        }
        .into();
        if e.is("TimeoutError") && !e.is("OSError") {
            return Err(Raise::Timeout);
        }
        return Err(Raise::Exc(e));
    }
    Err(Raise::Exc(PyExc::new("RuntimeError", "glue answered nothing")))
}

/// The spec's `Glue` object.
#[derive(Clone)]
struct Glue(PyObject);

impl Glue {
    fn raw(&self, name: &str, args: Vec<Value>) -> Res<Val> {
        let v = self.0.call(name, args, Map::new()).map_err(|e| Raise::Exc(PyExc::from_callback(e)))?;
        classified(v)
    }
    fn get(&self, obj: &PyObject, name: &str) -> PyResult<Val> {
        self.raw("get", vec![obj.to_value(), json!(name)]).map_err(into_exc)
    }
    fn set(&self, obj: &PyObject, name: &str, value: &Val) -> PyResult<()> {
        self.raw("set", vec![obj.to_value(), json!(name), v2j(value)]).map(|_| ()).map_err(into_exc)
    }
    fn obj(&self, obj: &PyObject, name: &str) -> PyResult<PyObject> {
        handle_of(&self.get(obj, name)?)
    }
    /// `await obj.name(*args)` (classified).
    fn call(&self, obj: &PyObject, name: &str, args: Vec<Value>, t: &mut Turn) -> Res<Val> {
        let glue = self.clone();
        let target = obj.to_value();
        t.awaited(|| glue.raw("call", vec![target, json!(name), Value::Array(args)]))
    }
    /// `obj.name(*args)` for a synchronous method.
    fn call_sync(&self, obj: &PyObject, name: &str, args: Vec<Value>) -> Res<Val> {
        self.raw("call_sync", vec![obj.to_value(), json!(name), Value::Array(args)])
    }
}

fn into_exc(r: Raise) -> PyExc {
    match r {
        Raise::Exc(e) => e,
        Raise::Case(o, _) => PyExc::new("CaseResult", o),
        Raise::Timeout => PyExc::new("TimeoutError", ""),
        Raise::Cancelled => PyExc::new("CancelledError", ""),
    }
}

/// Attributes of a Python object.
struct PyAttrs {
    obj: PyObject,
    glue: Glue,
}

impl Attrs for PyAttrs {
    fn get(&self, name: &str) -> PyResult<Val> {
        self.glue.get(&self.obj, name)
    }
    fn set(&self, name: &str, value: Val) -> PyResult<()> {
        self.glue.set(&self.obj, name, &value)
    }
}

/// Any Python backend object as the runner calls it (FakeBackend, or a Rust-ported Backend).
struct PyBackend {
    obj: PyObject,
    glue: Glue,
}

impl Backend for PyBackend {
    fn busy(&self) -> PyResult<bool> {
        Ok(self.glue.call_sync(&self.obj, "busy", vec![]).map_err(into_exc)?.truthy())
    }
    fn unsafe_value(&self) -> PyResult<Val> {
        self.glue.get(&self.obj, "unsafe")
    }
    fn set_defer_lease(&self, on: bool) -> PyResult<()> {
        self.glue.set(&self.obj, "defer_lease", &Val::Bool(on))
    }
    fn available(&self, auth: &Val, t: &mut Turn) -> Res<Val> {
        self.glue.call(&self.obj, "available", vec![v2j(auth)], t)
    }
    fn comparison(&self, t: &mut Turn) -> Res<Option<Val>> {
        let glue = self.glue.clone();
        let target = self.obj.to_value();
        let v = t.awaited(|| glue.raw("comparison", vec![target]))?;
        Ok(if v.get("__absent__").is_some() { None } else { Some(v) })
    }
    fn open(&self, auth: &Val, run_id: &str, t: &mut Turn) -> Res<()> {
        self.glue.call(&self.obj, "open", vec![v2j(auth), json!(run_id)], t).map(|_| ())
    }
    fn execute(&self, case: &Val, runner: &dyn RunnerRef, timeout: &Val, t: &mut Turn) -> Res<Val> {
        let runner = runner.py_handle().ok_or_else(|| Raise::Exc(PyExc::new("TypeError", "runner")))?;
        let glue = self.glue.clone();
        let args = vec![self.obj.to_value(), v2j(case), runner, v2j(timeout)];
        t.awaited(|| glue.raw("wait_for_execute", args))
    }
    fn stop(&self, t: &mut Turn) -> Res<Val> {
        self.glue.call(&self.obj, "stop", vec![], t)
    }
    fn release_resources(&self, t: &mut Turn) -> Res<Val> {
        self.glue.call(&self.obj, "release_resources", vec![], t)
    }
    fn close(&self, t: &mut Turn) -> Res<Val> {
        self.glue.call(&self.obj, "close", vec![], t)
    }
}


/// The Python runner object a backend method was given.
struct PyRunnerRef {
    obj: PyObject,
    glue: Glue,
}

impl RunnerRef for PyRunnerRef {
    fn stop_reason(&self) -> PyResult<Val> {
        self.glue.get(&self.obj, "stop_reason")
    }
    fn set_stop_reason(&self, value: Val) -> PyResult<()> {
        self.glue.set(&self.obj, "stop_reason", &value)
    }
    fn sample(&self, observation: Val) -> PyResult<()> {
        self.glue.call_sync(&self.obj, "sample", vec![v2j(&observation)]).map(|_| ()).map_err(into_exc)
    }
    fn samples(&self) -> PyResult<Val> {
        self.glue.get(&self.obj, "samples")
    }
    fn root(&self) -> PyResult<PathBuf> {
        runner::path_of(&self.glue.get(&self.obj, "root")?)
    }
    fn py_handle(&self) -> Option<Value> {
        Some(self.obj.to_value())
    }
}

/// The diagnostics module (`portable_verification.diagnostics`), whatever the test installed.
struct PyDiagnostics {
    glue: Glue,
}

impl Diagnostics for PyDiagnostics {
    fn identifiers(&self) -> PyResult<Val> {
        self.glue.raw("identifiers", vec![]).map_err(into_exc)
    }
    fn sample(&self, model: &str) -> PyResult<Val> {
        self.glue.raw("sample", vec![json!(model)]).map_err(into_exc)
    }
    fn emit(&self, event: Val) -> PyResult<()> {
        self.glue.raw("emit", vec![v2j(&event)]).map(|_| ()).map_err(into_exc)
    }
    fn session(&self) -> PyResult<Val> {
        self.glue.raw("session", vec![]).map_err(into_exc)
    }
}

fn memory_admission(glue: &Glue) -> PyResult<Val> {
    let v = glue.raw("memory_admission", vec![]).map_err(into_exc)?;
    if v.get("__native__").is_some() {
        return Ok(report::memory_admission());
    }
    Ok(v)
}

struct PyRunnerEnv {
    attrs: PyAttrs,
    glue: Glue,
    diagnostics: PyDiagnostics,
}

impl RunnerEnv for PyRunnerEnv {
    fn attrs(&self) -> &dyn Attrs {
        &self.attrs
    }
    fn backend(&self) -> PyResult<Arc<dyn Backend>> {
        Ok(Arc::new(PyBackend { obj: self.glue.obj(&self.attrs.obj, "backend")?, glue: self.glue.clone() }))
    }
    fn task_running(&self) -> PyResult<bool> {
        Ok(self.glue.raw("task_running", vec![self.attrs.obj.to_value()]).map_err(into_exc)?.truthy())
    }
    fn spawn_run(&self, auth: &Val, t: &mut Turn) -> PyResult<()> {
        let glue = self.glue.clone();
        let args = vec![self.attrs.obj.to_value(), v2j(auth)];
        t.wait(|| glue.raw("spawn_run", args)).map(|_| ()).map_err(into_exc)
    }
    fn memory_admission(&self) -> PyResult<Val> {
        memory_admission(&self.glue)
    }
    fn diagnostics(&self) -> &dyn Diagnostics {
        &self.diagnostics
    }
    fn runner_ref(&self) -> Arc<dyn RunnerRef> {
        Arc::new(PyRunnerRef { obj: self.attrs.obj.clone(), glue: self.glue.clone() })
    }
}

/// The task loop object (`backend.loop`: `task_loop` or a test's namespace).
struct PyChatLoop {
    obj: PyObject,
    glue: Glue,
}

fn hexed(v: &Val) -> PyResult<Vec<u8>> {
    io::unhex(v.as_str().unwrap_or("")).ok_or_else(|| PyExc::new("TypeError", "expected bytes"))
}

impl ChatLoop for PyChatLoop {
    fn window_header(&self) -> PyResult<String> {
        Ok(report::py_str(&self.glue.get(&self.obj, "WINDOW_HEADER")?))
    }
    fn upstream(&self) -> PyResult<(String, u16)> {
        let v = self.glue.call_sync(&self.obj, "upstream", vec![]).map_err(into_exc)?;
        let items = report::list_of(&v);
        let host = items.first().and_then(Val::as_str).unwrap_or("").to_string();
        let port = match items.get(1) {
            Some(Val::Int(p)) => u16::try_from(p).map_err(|_| PyExc::new("OverflowError", "port must be 0-65535"))?,
            _ => return Err(PyExc::new("TypeError", "port")),
        };
        Ok((host, port))
    }
    fn exchange(&self, method: &str, path: &str, headers: &Val, body: Option<Vec<u8>>, timeout: Option<f64>, t: &mut Turn) -> Res<(Val, Vec<u8>)> {
        let glue = self.glue.clone();
        // Python passes `timeout=3` (an int): keep integral timeouts ints.
        let timeout = match timeout {
            Some(t) if t.fract() == 0.0 && t.abs() < 1e15 => json!(t as i64),
            other => json!(other),
        };
        let args = vec![self.obj.to_value(), json!(method), json!(path), v2j(headers), json!(body.map(|b| io::hex(&b))), timeout];
        let v = t.awaited(|| glue.raw("exchange", args))?;
        let items = report::list_of(&v);
        Ok((items.first().cloned().unwrap_or(Val::Null), hexed(items.get(1).unwrap_or(&Val::Null))?))
    }
    fn any_busy(&self) -> PyResult<bool> {
        Ok(self.glue.raw("any_busy", vec![self.obj.to_value()]).map_err(into_exc)?.truthy())
    }
    fn owned(&self, window: &Val) -> PyResult<Vec<Ref>> {
        Ok(report::list_of(&self.glue.raw("owned", vec![self.obj.to_value(), v2j(window)]).map_err(into_exc)?))
    }
    fn turn_busy(&self, turn: &Ref) -> PyResult<bool> {
        Ok(self.glue.raw("ref_busy", vec![self.obj.to_value(), v2j(turn)]).map_err(into_exc)?.truthy())
    }
    fn turn_get(&self, turn: &Ref, key: &str) -> PyResult<Val> {
        self.glue.raw("ref_get", vec![v2j(turn), json!(key)]).map_err(into_exc)
    }
    fn turn_item(&self, turn: &Ref, key: &str) -> PyResult<Val> {
        self.glue.raw("ref_item", vec![v2j(turn), json!(key)]).map_err(into_exc)
    }
    fn active_busy(&self, key: &Val) -> PyResult<bool> {
        Ok(self.glue.raw("active_busy", vec![self.obj.to_value(), v2j(key)]).map_err(into_exc)?.truthy())
    }
    fn fetch_message(&self, chat: &Val, message: &Val, headers: &Val, t: &mut Turn) -> Res<Val> {
        self.glue.call(&self.obj, "fetch_message", vec![v2j(chat), v2j(message), v2j(headers)], t)
    }
    fn stop_window(&self, window: &Val, t: &mut Turn) -> Res<()> {
        self.glue.call(&self.obj, "stop_window", vec![v2j(window)], t).map(|_| ())
    }
    fn forward_done(&self, forward: &Ref) -> PyResult<bool> {
        Ok(self.glue.raw("forward_done", vec![v2j(forward)]).map_err(into_exc)?.truthy())
    }
    fn forward_result(&self, forward: &Ref) -> Res<Vec<u8>> {
        let v = self.glue.raw("forward_result", vec![v2j(forward)])?;
        Ok(hexed(&v)?)
    }
    fn complete(&self, path: &str, headers: &Val, raw: &[u8], body: &Val, run_id: &Val, t: &mut Turn) -> Res<Vec<u8>> {
        let glue = self.glue.clone();
        let args = vec![self.obj.to_value(), json!(path), v2j(headers), json!(io::hex(raw)), v2j(body), v2j(run_id)];
        let v = t.awaited(|| glue.raw("complete", args))?;
        Ok(hexed(&v)?)
    }
    fn requested_file(&self, body: &Val) -> PyResult<Val> {
        self.glue.call_sync(&self.obj, "requested_file", vec![v2j(body)]).map_err(into_exc)
    }
    fn verify_file_message(&self, message: &Val, contract: &Val, headers: &Val, t: &mut Turn) -> Res<Val> {
        self.glue.call(&self.obj, "verify_file_message", vec![v2j(message), v2j(contract), v2j(headers)], t)
    }
    fn receipts(&self, message: &Val) -> PyResult<Val> {
        self.glue.call_sync(&self.obj, "receipts", vec![v2j(message)]).map_err(into_exc)
    }
    fn prose_of(&self, message: &Val) -> PyResult<Val> {
        self.glue.call_sync(&self.obj, "prose_of", vec![v2j(message)]).map_err(into_exc)
    }
}

/// Open sockets and their drain threads, by backend object (`self.socket`, `self.poll_task`).
fn sockets() -> &'static Mutex<HashMap<u64, Drain>> {
    static SOCKETS: OnceLock<Mutex<HashMap<u64, Drain>>> = OnceLock::new();
    SOCKETS.get_or_init(Default::default)
}

/// Ports the bridge never opens: the real task module and chat; the engine's live ports
/// (earendel-address `is_live`) are refused beside them.
const REFUSED_PORTS: [u16; 2] = [47321, 47322];

struct PyBackendEnv {
    attrs: PyAttrs,
    glue: Glue,
    chat: PyChatLoop,
    me: PyBackend,
    over: Overrides,
    diagnostics: PyDiagnostics,
}

impl BackendEnv for PyBackendEnv {
    fn attrs(&self) -> &dyn Attrs {
        &self.attrs
    }
    fn chat(&self) -> &dyn ChatLoop {
        &self.chat
    }
    fn me(&self) -> &dyn Backend {
        &self.me
    }
    fn request(&self, method: &str, path: &str, body: Option<&Val>, t: &mut Turn) -> Res<Val> {
        let body = body.map(v2j).unwrap_or(Value::Null);
        self.glue.call(&self.attrs.obj, "request", vec![json!(method), json!(path), body], t)
    }
    fn lock_stop(&self, t: &mut Turn) -> Res<()> {
        let glue = self.glue.clone();
        let target = self.attrs.obj.to_value();
        t.awaited(|| glue.raw("lock", vec![target])).map(|_| ())
    }
    fn unlock_stop(&self) -> PyResult<()> {
        self.glue.raw("unlock", vec![self.attrs.obj.to_value()]).map(|_| ()).map_err(into_exc)
    }
    fn memory_admission(&self) -> PyResult<Val> {
        memory_admission(&self.glue)
    }
    fn diagnostics(&self) -> &dyn Diagnostics {
        &self.diagnostics
    }
    fn urlopen(&self, request: &HttpRequest) -> PyResult<Vec<u8>> {
        io::urlopen(&self.over, request)
    }
    fn check_output(&self, argv: &[&str], timeout: f64) -> PyResult<Vec<u8>> {
        check_output(&self.over, argv, timeout)
    }
    fn socket_open(&self, host: &str, port: u16, token: &str, t: &mut Turn) -> Res<Val> {
        let loopback = matches!(host, "127.0.0.1" | "localhost" | "::1");
        if !loopback || REFUSED_PORTS.contains(&port) || earendel_address::is_live(port) {
            return Err(PyExc::os(libc::ECONNREFUSED as i64, None).into());
        }
        let deadline = t.cancel.deadline.map(|d| std::time::Instant::now() + std::time::Duration::from_secs_f64((d - io::monotonic()).max(0.0)));
        let opened = t.wait(|| LocalSocket::open(host, port, token, deadline));
        let (socket, sid) = match opened {
            Ok(v) => v,
            Err(crate::socket::SocketError::Timeout) => return Err(Raise::Timeout),
            Err(e) => return Err(e.to_exc().into()),
        };
        let drain = socket.spawn_drain().map_err(|e| e.to_exc())?;
        if let Some(old) = sockets().lock().unwrap_or_else(|p| p.into_inner()).insert(self.attrs.obj.handle, drain) {
            old.cancel();
        }
        Ok(sid)
    }
    fn socket_close(&self, t: &mut Turn) -> PyResult<()> {
        let drain = sockets().lock().unwrap_or_else(|p| p.into_inner()).remove(&self.attrs.obj.handle);
        if let Some(d) = drain {
            t.wait(|| {
                crate::socket::close_drained(&d);
                d.cancel();
            });
        }
        Ok(())
    }
    fn turn(&self) -> PyResult<Option<Ref>> {
        let v = self.glue.raw("turn_ref", vec![self.attrs.obj.to_value()]).map_err(into_exc)?;
        Ok(if v.is_none() { None } else { Some(v) })
    }
    fn set_turn(&self, key: &Val) -> PyResult<()> {
        self.glue.raw("set_turn", vec![self.attrs.obj.to_value(), v2j(key)]).map(|_| ()).map_err(into_exc)
    }
    fn forward(&self) -> PyResult<Option<Ref>> {
        let v = self.glue.raw("forward_ref", vec![self.attrs.obj.to_value()]).map_err(into_exc)?;
        Ok(if v.is_none() { None } else { Some(v) })
    }
    fn start_forward(&self, path: &str, headers: &Val, raw: &[u8], body: &Val, run_id: &Val) -> PyResult<(Ref, Val)> {
        let args = vec![self.attrs.obj.to_value(), json!(path), v2j(headers), json!(io::hex(raw)), v2j(body), v2j(run_id)];
        let v = self.glue.raw("start_forward", args).map_err(into_exc)?;
        let request_id = v.get("request_id").cloned().unwrap_or(Val::Null);
        Ok((v, request_id))
    }
}

/// `subprocess.check_output(argv, timeout=t)` through a test's replacement when there is one.
fn check_output(over: &Overrides, argv: &[&str], timeout: f64) -> PyResult<Vec<u8>> {
    if let Some(result) = over.call("check_output", vec![json!(argv), json!(false), json!(timeout)]) {
        let v = result?;
        return io::unhex(v.as_str().unwrap_or("")).ok_or_else(|| PyExc::new("TypeError", "check_output replacement returned no bytes"));
    }
    io::native_check_output(argv, Some(timeout))
}

/// The store `export_run` was given: the spec's guarded `export(destination, run_id)`.
struct PyExport<'a> {
    over: &'a Overrides,
}

impl DiagnosticsExport for PyExport<'_> {
    fn export(&self, destination: &Path, run_id: &str) -> PyResult<()> {
        match self.over.call("store_export", vec![json!(destination.to_string_lossy()), json!(run_id)]) {
            Some(r) => r.map(|_| ()),
            None => Err(PyExc::new("AttributeError", "no store")),
        }
    }
}

fn reply(outcome: Res<Value>) -> Value {
    match outcome {
        Ok(v) => json!({"result": v}),
        Err(Raise::Case(o, r)) => json!({"case": [o, v2j(&r)]}),
        Err(Raise::Timeout) => json!({"timeout": true}),
        Err(Raise::Cancelled) => json!({"cancelled": true}),
        Err(Raise::Exc(e)) => json!({"raise": e.to_value()}),
    }
}

fn cancel_of(p: &Value) -> Cancel {
    match PyObject::from_value(&p["_cancel"]) {
        Some(event) => Cancel {
            deadline: None,
            flag: Some(Box::new(move || event.invoke(vec![], Map::new()).ok().and_then(|v| v.get("ok").and_then(Value::as_bool)).unwrap_or(false))),
        },
        None => Cancel::none(),
    }
}

fn runner_env(p: &Value) -> Result<PyRunnerEnv, String> {
    let glue = Glue(handle(&p["_glue"])?);
    Ok(PyRunnerEnv { attrs: PyAttrs { obj: handle(&p["self"])?, glue: glue.clone() }, glue: glue.clone(), diagnostics: PyDiagnostics { glue } })
}

fn backend_env(p: &Value) -> Result<PyBackendEnv, String> {
    let glue = Glue(handle(&p["_glue"])?);
    let obj = handle(&p["self"])?;
    let loop_obj = glue.obj(&obj, "loop").map_err(|e| e.message.clone())?;
    Ok(PyBackendEnv {
        attrs: PyAttrs { obj: obj.clone(), glue: glue.clone() },
        chat: PyChatLoop { obj: loop_obj, glue: glue.clone() },
        me: PyBackend { obj, glue: glue.clone() },
        over: Overrides::from_params(p),
        diagnostics: PyDiagnostics { glue: glue.clone() },
        glue,
    })
}

fn pairs_value(pairs: Vec<(&'static str, Val)>) -> Value {
    v2j(&Val::Dict(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect()))
}

/// One socket session for the frame differential: open, then `receives` messages (or drain to
/// the end with `drain`), the error that ended it.
fn socket_probe(p: &Value) -> Value {
    let host = p["host"].as_str().unwrap_or("127.0.0.1");
    let port = p["port"].as_u64().unwrap_or(0) as u16;
    let token = p["token"].as_str().unwrap_or("");
    let deadline = Some(std::time::Instant::now() + std::time::Duration::from_secs_f64(p["timeout"].as_f64().unwrap_or(10.0)));
    let mut out = Map::new();
    match LocalSocket::open(host, port, token, deadline) {
        Err(e) => {
            out.insert("error".into(), json!(e.name()));
        }
        Ok((mut socket, sid)) => {
            out.insert("sid".into(), v2j(&sid));
            let mut packets = Vec::new();
            let receives = p["receives"].as_u64().unwrap_or(0);
            for _ in 0..receives {
                match socket.receive() {
                    Ok(packet) => packets.push(json!(packet)),
                    Err(e) => {
                        out.insert("error".into(), json!(e.name()));
                        break;
                    }
                }
            }
            if p["drain"].as_bool().unwrap_or(false) && !out.contains_key("error") {
                out.insert("error".into(), json!(socket.drain_forever().name()));
            }
            out.insert("packets".into(), Value::Array(packets));
            socket.close();
        }
    }
    Value::Object(out)
}

/// verify-delivery's `main()` with a Python probe (the tests' fake `probe_live`).
struct PyProbe(PyObject);

impl crate::delivery::Probe for PyProbe {
    fn sign_in(&mut self) -> PyResult<String> {
        let v = self.0.call("sign_in", vec![], Map::new()).map_err(PyExc::from_callback)?;
        Ok(v.as_str().unwrap_or("").to_string())
    }
    fn ask(&mut self, token: &str, prompt: &str, web: bool, wait: f64) -> PyResult<Val> {
        let v = self.0.call("ask", vec![json!(token), json!(prompt), json!(web), json!(wait as i64)], Map::new()).map_err(PyExc::from_callback)?;
        Ok(j2v(&v))
    }
    fn ask_messages(&mut self, token: &str, messages: &Val, web: bool, wait: f64) -> PyResult<Val> {
        let v = self.0.call("ask_messages", vec![json!(token), v2j(messages), json!(web), json!(wait as i64)], Map::new()).map_err(PyExc::from_callback)?;
        Ok(j2v(&v))
    }
}

fn delivery_run(p: &Value) -> Value {
    let Some(probe) = PyObject::from_value(&p["_probe"]) else { return json!({"raise": PyExc::new("TypeError", "probe").to_value()}) };
    let args = crate::delivery::Args {
        output: PathBuf::from(p["output"].as_str().unwrap_or("")),
        phase: p["phase"].as_str().unwrap_or("all").to_string(),
        rounds: p["rounds"].as_i64().unwrap_or(1),
    };
    let mut printed = Vec::new();
    let outcome = crate::delivery::run(&args, &mut PyProbe(probe), &mut |line: &str| printed.push(line.to_string()));
    match outcome {
        Ok(code) => json!({"result": {"code": code, "printed": printed}}),
        Err(e) => json!({"raise": e.to_value(), "printed": printed}),
    }
}

pub fn call(function: &str, p: &Value, _state: &Value) -> Option<Result<Value, String>> {
    io::set_bridge_mode();
    let run = |f: &dyn Fn() -> Res<Value>| Ok(reply(f()));
    let result = match function {
        "pdf_text" => {
            let payload = io::unhex(p["payload"].as_str().unwrap_or("")).unwrap_or_default();
            Ok(match crate::pdf::pdf_text(&payload) {
                Ok(text) => json!({"result": text}),
                Err(e) => json!({"raise": PyExc::new("ValueError", e.0).to_value()}),
            })
        }
        "normalized" => run(&|| match &p["text"] {
            Value::String(t) => Ok(json!(report::normalized(t))),
            _ => Err(PyExc::new("AttributeError", "object has no attribute 'strip'").into()),
        }),
        "timing" => run(&|| Ok(v2j(&report::timing(&val::iterate(&j2v(&p["values"]))?)?))),
        "plan" => run(&|| Ok(v2j(&report::plan(&j2v(&p["suite"]))?))),
        "grouped_timings" => run(&|| Ok(v2j(&report::grouped_timings(&val::iterate(&j2v(&p["rows"]))?)?))),
        "clean_report" => run(&|| Ok(v2j(&report::clean_report(&j2v(&p["raw"]))?))),
        "readable" => run(&|| Ok(json!(report::readable(&j2v(&p["report"]))?))),
        "red_png" => Ok(json!({"result": io::hex(&report::red_png())})),
        "directory" => Ok(json!({"result": report::directory().to_string_lossy()})),
        "memory_admission" => Ok(json!({"result": v2j(&report::memory_admission())})),
        "atomic" => run(&|| {
            let data = io::unhex(p["data"].as_str().unwrap_or("")).unwrap_or_default();
            report::atomic(Path::new(p["path"].as_str().unwrap_or("")), &data)?;
            Ok(Value::Null)
        }),
        "prototype_fixture_matches" => {
            let payload = p["payload"].as_str().and_then(io::unhex);
            Ok(json!({"result": report::prototype_fixture_matches(payload.as_deref(), &p["contract"], &j2v(&p["expected"]))}))
        }
        "export_run" => run(&|| {
            let over = Overrides::from_params(p);
            let root = p["root"].as_str().filter(|r| !r.is_empty()).map(PathBuf::from);
            export::export_run(&j2v(&p["run_id"]), Path::new(p["destination"].as_str().unwrap_or("")), root.as_deref(), &PyExport { over: &over })?;
            Ok(Value::Null)
        }),
        "row" => run(&|| {
            let outcome = report::py_str(&j2v(&p["outcome"]));
            Ok(v2j(&report::row(&j2v(&p["case"]), &outcome, &j2v(&p["reason"]), j2v(&p["elapsed"]))?))
        }),
        "socket_probe" => Ok(socket_probe(p)),
        "html_unescape" => Ok(match crate::html::unescape(p["text"].as_str().unwrap_or("")) {
            Ok(text) => json!({"result": text}),
            Err(_) => json!({"raise": PyExc::new("ValueError", "Exceeds the limit (4300 digits) for integer string conversion").to_value()}),
        }),
        "delivery_tables" => Ok(json!({"result": {
            "cases": crate::delivery::CASES.iter().map(|(a, b, c)| json!([a, b, c])).collect::<Vec<_>>(),
            "history": crate::delivery::HISTORY.iter().map(|(a, f, q, e)| json!([a, f, q, e])).collect::<Vec<_>>(),
        }})),
        "delivery_run" => Ok(delivery_run(p)),
        "delivery_normalize" => Ok(json!({"result": crate::delivery::normalize(p["text"].as_str().unwrap_or(""))})),
        "delivery_history" => {
            let facts: Vec<String> = p["facts"].as_array().map(|a| a.iter().filter_map(|f| f.as_str().map(str::to_string)).collect()).unwrap_or_default();
            let refs: Vec<&str> = facts.iter().map(String::as_str).collect();
            Ok(json!({"result": v2j(&crate::delivery::history(&refs, p["question"].as_str().unwrap_or("")))}))
        }
        "runner_init" => {
            let root = p["root"].as_str().filter(|r| !r.is_empty()).map(PathBuf::from);
            let keep_suite = j2v(&p["suite"]).truthy();
            Ok(json!({"result": {"attrs": pairs_value(runner::initial(root)), "keep_suite": keep_suite}}))
        }
        "runner_busy" => runner_env(p).map(|env| reply(runner::busy(&env).map(|b| json!(b)).map_err(Raise::from))),
        "runner_status" => runner_env(p).map(|env| reply(runner::status(&env).map(|v| v2j(&v)).map_err(Raise::from))),
        "runner_save" => runner_env(p).map(|env| reply(runner::save(&env).map(|_| Value::Null).map_err(Raise::from))),
        "runner_sample" => runner_env(p).map(|env| reply(runner::sample(&env, &j2v(&p["observation"])).map(|_| Value::Null).map_err(Raise::from))),
        "runner_start" => runner_env(p).map(|env| {
            let mut t = Turn::enter(cancel_of(p));
            reply(runner::start(&env, &j2v(&p["auth"]), &j2v(&p["owner"]), &j2v(&p["profile"]), &mut t).map(|(code, body)| json!([code, v2j(&body)])))
        }),
        "runner_stop" => runner_env(p).map(|env| {
            let mut t = Turn::enter(cancel_of(p));
            reply(runner::stop(&env, &j2v(&p["reason"]), &mut t).map(|v| v2j(&v)))
        }),
        "runner_run" => runner_env(p).map(|env| {
            let mut t = Turn::enter(cancel_of(p));
            reply(runner::run(&env, &j2v(&p["auth"]), &mut t).map(|_| Value::Null))
        }),
        "backend_init" => Ok(json!({"result": pairs_value(backend::initial())})),
        "backend_comparison" => {
            let over = Overrides::from_params(p);
            let urlopen = |r: &HttpRequest| io::urlopen(&over, r);
            let check = |argv: &[&str], timeout: f64| check_output(&over, argv, timeout);
            Ok(reply(backend::comparison_with(&urlopen, &check).map(|v| v2j(&v)).map_err(Raise::from)))
        }
        "backend_busy" => backend_env(p).map(|env| reply(backend::busy(&env).map(|b| json!(b)).map_err(Raise::from))),
        "backend_request" | "backend_available" | "backend_open" | "backend_stop" | "backend_release_resources" | "backend_close"
        | "backend_execute" => backend_env(p).map(|env| {
            let full: &PyBackendEnv = &env;
            let mut t = Turn::enter(cancel_of(p));
            let out = match function {
                "backend_request" => {
                    let body = j2v(&p["body"]);
                    let body = if body.is_none() { None } else { Some(body) };
                    backend::request(full, p["method"].as_str().unwrap_or(""), p["path"].as_str().unwrap_or(""), body.as_ref(), &mut t).map(|v| v2j(&v))
                }
                "backend_available" => backend::available(full, &j2v(&p["auth"]), &mut t).map(|v| v2j(&v)),
                "backend_open" => {
                    let run_id = report::py_str(&j2v(&p["run_id"]));
                    backend::open(full, &j2v(&p["auth"]), &run_id, &mut t).map(|_| Value::Null)
                }
                "backend_stop" => backend::stop(full, &mut t).map(|v| v2j(&v)),
                "backend_release_resources" => backend::release_resources(full, &mut t).map(|v| v2j(&v)),
                "backend_close" => backend::close(full, &mut t).map(|v| v2j(&v)),
                _ => match PyObject::from_value(&p["runner"]) {
                    Some(r) => {
                        let runner = PyRunnerRef { obj: r, glue: env.glue.clone() };
                        backend::execute(full, &j2v(&p["case"]), &runner, &mut t).map(|v| v2j(&v))
                    }
                    None => Err(PyExc::new("TypeError", "runner").into()),
                },
            };
            reply(out)
        }),
        _ => return None,
    };
    Some(result)
}

