//! Test tooling: `developer_runtime` behind the bridge, with the Python objects of the unchanged
//! tests as its [`Env`].
//!
//! `tests/rust_port/runtime/glue.py` replaces every function of `scripts/developer_runtime.py`
//! by a proxy. A call sends its bound arguments encoded with the glue's codec (the jobs codec of
//! `tests/rust_port/jobs/adapter.py` plus `pathlib` paths; turn dicts as references), and:
//!
//! - `__adapter__`: the call's adapter (`runtime_glue.Call`). A coroutine proxy's own task serves
//!   every operation of [`Env`] while Rust runs: plain calls synchronously on the loop thread,
//!   awaited calls awaited by that task (inside the module's `asyncio.timeout` when Rust gives a
//!   scope), so its cancellation reaches the await it interrupts, once, as in Python;
//! - `__globals__`: the module globals at call time (`native` while a name is still the proxy);
//! - `__current__`: `asyncio.current_task()` of the caller;
//! - `__rust_http__`: when set (differential runs), `loop.exchange` is Rust's own Open WebUI
//!   client ([`super::webui`]) against that upstream instead of the loop's Python function.
//!
//! Replies: the encoded value, or `{"\0raise": type, "msg", "kinds", "id"}` (the original Python
//! exception is raised again when `id` names one).

use super::live::LiveView;
use super::webui::OpenWebUi;
use super::{py, Env, Exc, Global, JobChoice, Mode, Rt, RtErr, R};
use earendel_core::developer_context::pyobj;
use earendel_core::developer_intent as di;
use earendel_core::objects::{self, BridgeObject};
use earendel_core::rpc::PyObject;
use serde_json::{json, Map, Value};
use std::sync::Arc;

pub struct PyEnv {
    adapter: PyObject,
    globals: Map<String, Value>,
    current: Value,
    http: Option<OpenWebUi>,
}

fn from_error(e: &Value) -> RtErr {
    if e.get("expired") == Some(&json!(true)) {
        return RtErr::Expired(0);
    }
    let kinds: Vec<String> = e["kinds"].as_array().map(|a| a.iter().map(py::str_of).collect()).unwrap_or_default();
    if kinds.iter().any(|k| k == "CancelledError") {
        return RtErr::Cancelled;
    }
    let message = match pyobj::py_str(&e["message"]) {
        Some(s) => s.lossy(),
        None => py::str_of(&e["message"]),
    };
    RtErr::Exc(Exc { kinds, message, id: e["id"].as_u64() })
}

fn answer(reply: Value) -> R<Value> {
    if let Some(e) = reply.get("error") {
        return Err(from_error(e));
    }
    Ok(reply.get("ok").cloned().unwrap_or(Value::Null))
}

fn opt(v: Option<f64>) -> Value {
    v.map(pycompat::json::float).unwrap_or(Value::Null)
}

impl PyEnv {
    pub fn from_params(p: &Value) -> Result<PyEnv, String> {
        let adapter = PyObject::from_value(&p["__adapter__"]).ok_or("developer_runtime: no adapter")?;
        let http = match p.get("__rust_http__").and_then(Value::as_str) {
            Some(url) => Some(OpenWebUi::from_url(url)?),
            None => None,
        };
        Ok(PyEnv {
            adapter,
            globals: p["__globals__"].as_object().cloned().unwrap_or_default(),
            current: p.get("__current__").cloned().unwrap_or(Value::Null),
            http,
        })
    }

    fn op(&self, name: &str, args: Vec<Value>) -> R<Value> {
        let reply = self.adapter.call(name, args, Map::new()).map_err(|e| RtErr::raise(&e.kind, e.message))?;
        answer(reply)
    }
}

fn mode_name(mode: Mode) -> &'static str {
    match mode {
        Mode::Sync => "sync",
        Mode::Await => "await",
        Mode::Thread => "thread",
    }
}

impl Env for PyEnv {
    fn call(&self, target: &Value, method: Option<&str>, args: Vec<Value>, kwargs: Map<String, Value>, mode: Mode, timeout: Option<f64>) -> R<Value> {
        let method = method.map(|m| json!(m)).unwrap_or(Value::Null);
        self.op("call", vec![target.clone(), method, Value::Array(args), Value::Object(kwargs), json!(mode_name(mode)), opt(timeout), json!(false), json!(false)])
    }

    fn call_keep(&self, target: &Value, method: Option<&str>, timeout: Option<f64>) -> R<(Value, Value)> {
        let method = method.map(|m| json!(m)).unwrap_or(Value::Null);
        let kept = self.op("call", vec![target.clone(), method, json!([]), json!({}), json!("await"), opt(timeout), json!(false), json!(true)])?;
        Ok((kept["value"].clone(), kept["ref"].clone()))
    }

    fn call_refs(&self, target: &Value, method: &str, args: Vec<Value>) -> R<Value> {
        self.op("call", vec![target.clone(), json!(method), Value::Array(args), json!({}), json!("sync"), Value::Null, json!(true), json!(false)])
    }

    fn get(&self, obj: &Value, key: &Value, refs: bool) -> R<Value> {
        self.op("get", vec![obj.clone(), key.clone(), json!(refs)])
    }

    fn item(&self, obj: &Value, key: &str, refs: bool) -> R<Value> {
        self.op("item", vec![obj.clone(), json!(key), json!(refs)])
    }

    fn set_item(&self, obj: &Value, key: &str, value: Value) -> R<()> {
        self.op("setitem", vec![obj.clone(), json!(key), value]).map(|_| ())
    }

    fn update(&self, obj: &Value, fields: Map<String, Value>) -> R<()> {
        self.op("update", vec![obj.clone(), Value::Object(fields)]).map(|_| ())
    }

    fn pop(&self, obj: &Value, key: &str) -> R<Value> {
        self.op("pop", vec![obj.clone(), json!(key)])
    }

    fn values(&self, obj: &Value) -> R<Vec<Value>> {
        Ok(self.op("values", vec![obj.clone()])?.as_array().cloned().unwrap_or_default())
    }

    fn attr(&self, obj: &Value, name: &str, default: Option<Value>, refs: bool) -> R<Value> {
        let has = default.is_some();
        self.op("attr", vec![obj.clone(), json!(name), json!(has), default.unwrap_or(Value::Null), json!(refs)])
    }

    fn set_attr(&self, obj: &Value, name: &str, value: Value) -> R<()> {
        self.op("setattr", vec![obj.clone(), json!(name), value]).map(|_| ())
    }

    fn has_attr(&self, obj: &Value, name: &str) -> R<bool> {
        Ok(py::truthy(&self.op("hasattr", vec![obj.clone(), json!(name)])?))
    }

    fn callable(&self, obj: &Value) -> R<bool> {
        Ok(py::truthy(&self.op("callable", vec![obj.clone()])?))
    }

    fn str(&self, obj: &Value) -> R<String> {
        Ok(py::str_of(&self.op("str", vec![obj.clone()])?))
    }

    fn same(&self, a: &Value, b: &Value) -> bool {
        match (a, b) {
            (Value::Null, Value::Null) => true,
            _ if py::is_ref(a) && py::is_ref(b) => a["ref"] == b["ref"],
            _ => false,
        }
    }

    fn global(&self, name: &str) -> Global {
        match self.globals.get(name) {
            Some(g) => Global { value: g["value"].clone(), native: g["native"] == json!(true) },
            None => Global { value: Value::Null, native: true },
        }
    }

    fn current_task(&self) -> Value {
        self.current.clone()
    }

    fn create_task(&self, function: &Value, args: Vec<Value>, kwargs: Map<String, Value>) -> R<Value> {
        self.op("create_task", vec![function.clone(), Value::Array(args), Value::Object(kwargs)])
    }

    fn closure(&self, name: &str, bound: Map<String, Value>, is_async: bool) -> R<Value> {
        self.op("closure", vec![json!(name), Value::Object(bound), json!(is_async)])
    }

    fn new_dict(&self) -> R<Value> {
        self.op("new_dict", vec![])
    }

    fn on_done_finish_owned(&self, task: &Value, args: Vec<Value>) -> R<()> {
        self.op("on_done", vec![task.clone(), Value::Array(args)]).map(|_| ())
    }

    fn wait_task(&self, task: &Value, timeout: f64) -> R<()> {
        self.op("wait_task", vec![task.clone(), pycompat::json::float(timeout)]).map(|_| ())
    }

    fn sleep(&self, seconds: &Value) -> R<()> {
        self.op("sleep", vec![seconds.clone()]).map(|_| ())
    }

    fn acquire(&self, lock: &Value) -> R<()> {
        self.op("acquire", vec![lock.clone()]).map(|_| ())
    }

    fn release(&self, lock: &Value) -> R<()> {
        self.op("release", vec![lock.clone()]).map(|_| ())
    }

    fn environ(&self, key: &str) -> R<Option<String>> {
        let v = self.op("environ", vec![json!(key)])?;
        Ok(v.as_str().map(str::to_string))
    }

    fn home(&self) -> R<String> {
        Ok(py::str_of(&self.op("home", vec![])?))
    }

    fn routes(&self) -> R<di::Routes> {
        Ok(di::Routes::from_value(&self.op("routes", vec![])?))
    }

    fn engine(&self) -> R<Value> {
        self.op("engine", vec![])
    }

    fn heavy_model(&self) -> R<Value> {
        self.op("heavy_model", vec![])
    }

    fn heavy_inventory(&self) -> R<Value> {
        self.op("heavy_inventory", vec![])
    }

    fn job_class(&self, choice: &JobChoice) -> R<Value> {
        self.op("job_class", vec![choice.to_value()])
    }

    fn workspace(&self, root: &str) -> R<Value> {
        self.op("workspace", vec![json!(root)])
    }

    fn sessions_stop_project(&self, root: &str) -> R<()> {
        self.op("sessions_stop_project", vec![json!(root)]).map(|_| ())
    }

    fn sessions_migration_binding(&self, user: &Value, slug: &Value) -> R<Value> {
        self.op("sessions_migration_binding", vec![user.clone(), slug.clone()])
    }

    fn sessions_project(&self, user: &Value, slug: &Value) -> R<Value> {
        self.op("sessions_project", vec![user.clone(), slug.clone()])
    }

    fn rea_runner(&self) -> R<Value> {
        self.op("rea_runner", vec![])
    }

    fn rea_aggregate_mode(&self) -> R<Value> {
        self.op("rea_mode", vec![])
    }

    fn learning_after_job(&self, args: Vec<Value>, brief: Value) -> R<()> {
        self.op("learning_after_job", vec![Value::Array(args), brief]).map(|_| ())
    }

    fn learning_drain(&self, lp: &Value) -> R<()> {
        self.op("learning_drain", vec![lp.clone()]).map(|_| ())
    }

    fn learning_yield(&self) -> R<i64> {
        self.op("learning_yield", vec![]).map(|v| v.as_i64().unwrap_or(0))
    }

    fn exchange(&self, lp: &Value, method: &str, path: &str, headers: &Value, body: Option<Vec<u8>>, timeout: Option<f64>, scope: Option<f64>) -> R<(Value, Value)> {
        if let Some(http) = &self.http {
            // Rust's own client, awaited by the caller's task (the loop keeps serving meanwhile).
            let request = json!({"host": http.host, "port": http.port, "method": method, "path": path, "headers": headers,
                                 "body": body.as_deref().map(py::bytes_value).unwrap_or(Value::Null), "timeout": opt(timeout)});
            let pair = self.op("rust_exchange", vec![request, opt(scope)])?;
            return Ok((pair[0].clone(), pair[1].clone()));
        }
        let body = body.as_deref().map(py::bytes_value).unwrap_or(Value::Null);
        let pair = self.op("exchange", vec![lp.clone(), json!(method), json!(path), headers.clone(), body, opt(timeout), opt(scope)])?;
        Ok((pair[0].clone(), pair[1].clone()))
    }
}

// ---------------------------------------------------------------------------------------------
// Entry points

fn reply(result: R<Value>) -> Value {
    let error = match result {
        Ok(v) => return v,
        Err(RtErr::Expired(_)) => RtErr::timeout(""),
        Err(e) => e,
    };
    let (kinds, message, id) = match error {
        RtErr::Exc(e) => (e.kinds, e.message, e.id),
        _ => (vec!["CancelledError".to_string(), "BaseException".to_string()], String::new(), None),
    };
    json!({"\u{0}raise": kinds.first().cloned().unwrap_or_else(|| "Exception".into()), "msg": message, "kinds": kinds, "id": id})
}

fn text_arg(v: &Value, method: &str) -> R<String> {
    match v.as_str() {
        Some(s) => Ok(s.to_string()),
        None => Err(RtErr::raise("AttributeError", format!("'{}' object has no attribute '{method}'", py::type_name(v)))),
    }
}

/// `developer_runtime.<function>` from the glue.
pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    if function == "_http" {
        return http(p);
    }
    if function == "_native_counts" {
        return Ok(super::native_counts());
    }
    if let Some(result) = learn_entry(function, p) {
        return result;
    }
    let env = PyEnv::from_params(p)?;
    let rt = Rt::new(&env);
    rt.enter(function);
    let a = |k: &str| p.get(k).cloned().unwrap_or(Value::Null);
    let arg0 = || p["args"].get(0).cloned().unwrap_or(Value::Null);
    let result: R<Value> = match function {
        "pending_clarification" => rt.pending_clarification(&a("loop"), &a("body"), &a("headers")),
        "project_request" => rt.project_request(&a("body")),
        "is_rea" => Ok(json!(super::is_rea(&a("contract")))),
        "stop_owned" => rt.stop_owned(&a("turn")).map(|b| json!(b)),
        "private_write" => rt.private_write(&a("path"), &a("value")).map(|_| Value::Null),
        "record_failure" => rt.record_failure(&a("path"), &a("value")).map(|b| json!(b)),
        "desktop_copy" => rt.desktop_copy_with(&a("turn"), &a("workspace"), &a("desktop")),
        "support_receipt" => Ok(super::support_receipt(&a("value"))),
        "review_receipt" => rt.review_receipt(&a("job")),
        "project_continuation" => Ok(json!(super::project_continuation(&a("text")))),
        "job_receipt" => {
            let extra: Vec<(String, Value)> = a("extra").as_object().map(|m| m.iter().map(|(k, v)| (k.clone(), v.clone())).collect()).unwrap_or_default();
            let state = py::str_of(&a("state"));
            rt.job_receipt(&a("turn"), &a("identity"), &state, extra.iter().map(|(k, v)| (k.as_str(), v.clone())).collect())
        }
        "migration_notice" => rt.migration_notice(&a("turn")).map(|s| json!(s)),
        "ancestor_project" => rt.ancestor_project(&a("records"), &a("chat_id"), &a("messages"), &a("user")),
        "active_context" => rt.active_context(&a("loop"), &a("body"), &a("headers")).map(|v| v.unwrap_or_else(|| json!({"\u{0}py": "same"}))),
        "post_live" => rt.post_live(&a("loop"), &a("turn"), &a("content")).map(|_| Value::Null),
        "event" => rt.event(&a("loop"), &a("turn"), &a("text")).map(|_| Value::Null),
        "upload" => rt.upload(&a("loop"), &a("turn"), &a("result")),
        "publication_remaining" => rt.publication_remaining(&a("turn")).map(pycompat::json::float),
        "terminal_message" => rt.terminal_message(&a("loop"), &a("turn"), &a("text")),
        "delivery_text" => super::delivery_text(&a("contract"), &a("verification"), &a("concerns"),
            a("desktop_name").as_str(), &a("example"), a("project_dir").as_str(), &a("acceptance")).map(|s| json!(s)),
        "shell_path" => Ok(json!(super::shell_path(&py::str_of(&a("path")), &py::str_of(&a("home"))))),
        "live_line" => rt.live_line(&a("turn"), a("now").as_f64().unwrap_or(0.0)).map(|s| json!(s)),
        "with_steps" => text_arg(&a("text"), "replace").and_then(|t| rt.with_steps(&a("turn"), &t)).map(|s| json!(s)),
        "step_blocks" => Ok(json!(super::live::step_blocks(a("rows").as_array().map(Vec::as_slice).unwrap_or(&[]), a("dropped").as_u64().unwrap_or(0) as usize))),
        "delivery_headline" => super::delivery_headline(&a("verification"), &a("concerns"), &a("acceptance")).map(|s| json!(s)),
        "incomplete_text" => text_arg(&a("text"), "replace").map(|t| json!(super::incomplete_text(&t))),
        "publish_incomplete_sources" => (|| {
            let reason = py::str_of(&a("reason"));
            let text = text_arg(&a("text"), "replace")?;
            rt.publish_incomplete_sources(&a("loop"), &a("turn"), &a("workspace"), &a("record"), &a("identity"), &reason, &text).map(|b| json!(b))
        })(),
        "_activity_identity" => rt.activity_identity(&a("turn")),
        "release_activity" => rt.release_activity(&a("loop"), &a("turn")).map(|b| json!(b)),
        "finish_lifecycle" => rt.finish_lifecycle(&a("loop"), &a("turn"), py::truthy(&a("clean"))).map(|_| Value::Null),
        "finish_owned" => rt
            .finish_owned(&a("loop"), &a("turn"), &a("record"), &a("identity"), &a("chat_id"), &a("message_id"), &a("done"))
            .map(|_| Value::Null),
        "review_model" => rt.review_model(),
        "developer_job_class" => rt.developer_job_class(&a("contract")),
        "add_attachments" => rt.add_attachments(&a("loop"), &a("turn"), &a("body"), &a("job")).map(|_| Value::Null),
        "learn_after_job" => rt
            .learn_after_job(&a("job"), &a("result"), &a("history"), &a("turn"), &a("body"), &a("job_id"), &a("loop"))
            .map(|_| Value::Null),
        "yield_learning" => rt.yield_learning().map(|n| json!(n)),
        "run_owned" => rt.run_owned(&a("loop"), &a("body"), &a("turn"), &a("workspace"), &a("record"), &a("identity")).map(|_| Value::Null),
        "dispatch" => rt.dispatch(&a("loop"), &a("writer"), &a("body"), &a("headers"), &a("trace")).map(|b| json!(b)),
        "_dispatch" => rt.dispatch_inner(&a("loop"), &a("writer"), &a("body"), &a("headers"), &a("trace"), &a("claimed")).map(|b| json!(b)),
        "_admit" => rt
            .admit(
                &a("loop"),
                &a("writer"),
                &a("body"),
                &a("headers"),
                &a("trace"),
                &a("contract"),
                &a("auth"),
                &a("window"),
                &a("message_id"),
                &a("direct"),
                &a("turn"),
            )
            .map(|b| json!(b)),
        "_notify" => rt.notify(&a("loop"), &a("turn"), &a("record"), &a("identity"), &a("cell"), &arg0()).map(|_| Value::Null),
        "_observe_progress" => rt.observe_progress(&a("turn"), &arg0()).map(|_| Value::Null),
        "_finish_owned_cleanup" => rt.finish_owned_cleanup(&a("loop"), &a("turn"), &a("message_id")).map(|_| Value::Null),
        "_job_choice" => rt.job_choice(&a("contract")).map(|c| c.to_value()),
        "_native_job_class" => (|| {
            let choice = rt.job_choice(&a("contract"))?;
            let class = choice.class();
            Ok(json!({"name": class.name, "tool_loop": class.kind.tool_loop, "review_v2": class.kind.review_v2,
                      "brief_first": class.attrs.brief_first, "acceptance_first": class.attrs.acceptance_first,
                      "contract_first": class.attrs.contract_first,
                      "shell": class.attrs.shell, "review_v2_model": class.attrs.review_v2_model,
                      "review_v2_thinking": class.attrs.review_v2_thinking}))
        })(),
        other => return Err(format!("developer_runtime.{other} is not ported")),
    };
    Ok(reply(result))
}

/// The Rust host's skill learning (`learn::native`) for the fake-Ollama scenario
/// (tests/rust_port/skills/learning_ollama_scenario.py): queue a job, run one drain to its end
/// (idle, a lease of its own, the given Ollama port), yield the running drains. The learned folder
/// is the bridge process's EARENDEL_LEARNED_SKILLS_DIR, as in the host.
fn learn_entry(function: &str, p: &Value) -> Option<Result<Value, String>> {
    use super::learn::native;
    let scripts = || std::path::PathBuf::from(p["scripts"].as_str().unwrap_or("scripts"));
    Some(match function {
        "_learn_queue" => {
            let args = p["args"].as_array().cloned().unwrap_or_default();
            native::after_job(&scripts(), &args, &p["brief"])
        }
        "_learn_drain" => {
            let setup = native::Setup {
                scripts: scripts(),
                port: p["port"].as_u64().and_then(|n| u16::try_from(n).ok()).unwrap_or(1),
                idle: Box::new(|| true),
                lease: Some(Arc::new(tokio::sync::Mutex::new(()))),
                wait_s: earendel_core::developer_skill_learning::IDLE_WAIT_S,
                poll_s: earendel_core::developer_skill_learning::IDLE_POLL_S,
            };
            match native::start_drain(setup) {
                Some(thread) => thread.join().unwrap_or_else(|_| Err("drain panicked".into())).map(Value::Array),
                None => Ok(json!("already_running")),
            }
        }
        "_learn_yield" => Ok(json!(native::yield_learning())),
        _ => return None,
    })
}

/// `_http`: one Open WebUI exchange with Rust's client (the glue awaits it in a worker thread).
fn http(p: &Value) -> Result<Value, String> {
    let port = p["port"].as_u64().and_then(|n| u16::try_from(n).ok()).ok_or("port")?;
    let client = OpenWebUi { host: p["host"].as_str().unwrap_or("127.0.0.1").to_string(), port };
    let Some(headers) = p["headers"].as_object().filter(|_| pyobj::kind(&p["headers"]).is_none()) else {
        return Ok(reply(Err(RtErr::raise("AttributeError", format!("'{}' object has no attribute 'items'", py::type_name(&p["headers"]))))));
    };
    let body = pyobj::bytes_of(&p["body"]);
    let timeout = p["timeout"].as_f64().unwrap_or(super::webui::CHAT_TIMEOUT);
    let result = client.exchange(p["method"].as_str().unwrap_or("GET"), p["path"].as_str().unwrap_or("/"), headers, body.as_deref(), timeout);
    Ok(reply(result.map(|r| json!([r.status, py::bytes_value(&r.body)]))))
}

// ---------------------------------------------------------------------------------------------
// LiveView as a bridge object

struct LiveObject(LiveView);

impl BridgeObject for LiveObject {
    fn call(&self, method: &str, p: &Value) -> Result<Value, String> {
        if method == "__getattr__" {
            let name = p["name"].as_str().unwrap_or("");
            let state = self.0.state.lock().unwrap_or_else(|e| e.into_inner()).clone();
            return state.attribute(name).ok_or_else(|| format!("LiveView has no attribute {name}"));
        }
        let env = PyEnv::from_params(p)?;
        let rt = Rt::new(&env);
        let view = p["__self__"].clone();
        let result: R<Value> = match method {
            "close" => self.0.close(&rt, &view).map(|_| Value::Null),
            "sink" => self.0.sink(&rt, &view, &p["kind"], &p["text"]).map(|_| Value::Null),
            "schedule" => self.0.schedule(&rt, &view).map(|_| Value::Null),
            "flush" => self.0.flush(&rt, &view, &p["delay"]).map(|_| Value::Null),
            "render" => self.0.render(&rt, &view).map(|s| json!(s)),
            "blocks" => Ok(json!(self.0.blocks())),
            "answer_blocks" => Ok(json!(self.0.answer_blocks())),
            "answer_card" => Ok(json!(self.0.answer_card())),
            "note" => {
                self.0.note(&p["name"], &p["text"]);
                Ok(Value::Null)
            }
            other => return Err(format!("LiveView.{other} is not ported")),
        };
        Ok(reply(result))
    }
}

/// Make `developer_runtime.LiveView` constructible from the glue.
pub fn register() {
    objects::register("developer_runtime.LiveView", |_| Ok(Arc::new(LiveObject(LiveView::new()))));
}
