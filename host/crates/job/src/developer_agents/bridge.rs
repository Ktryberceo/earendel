//! Test tooling: `developer_agents` functions, `ModelProxy` and `ExternalAgentJob` as bridge
//! entry points (Python side: tests/rust_port/specs/developer_agents.py and
//! tests/rust_port/sessions/agents_proxy.py).
//!
//! `ExternalAgentJob` extends the Rust tool-loop job: the bridge object owns an inner
//! `developer_jobs.Job` object (`earendel_core::objects`) built from the same constructor
//! arguments, forwards every inherited method and attribute to it, and implements its own
//! methods ([`ExternalAgentJob`]) over an [`AgentHost`] that calls the inner job with the
//! caller's Python objects (`__objects__`, `__state__`, `__class__`, `__cancel__`).

use super::{fs, AgentHost, Command, ExternalAgent, ExternalAgentJob, ModelProxy};
use crate::pyshared::PyFail;
use crate::jobs_bridge::Adapter;
use crate::jobs_host::{JobError, JR};
use crate::jobs_py as py;
use earendel_core::developer_context::pyobj;
use earendel_core::objects::BridgeObject;
use earendel_core::rpc::PyObject;
use serde_json::{json, Map, Value};
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};

/// The reply that raises `error` in Python (tests/rust_port/jobs/adapter.py `raise_from`).
pub fn raise_reply(error: &JobError) -> Value {
    let id = match &error.fail {
        PyFail::Callback { id: Some(id), .. } => json!(id),
        _ => Value::Null,
    };
    let mut out = Map::new();
    out.insert(pyobj::RAISE.into(), Value::String(error.type_name()));
    out.insert("msg".into(), Value::String(error.message().to_string()));
    out.insert("kinds".into(), json!(error.kinds()));
    out.insert("id".into(), id);
    out.insert("attrs".into(), Value::Object((*error.attrs).clone()));
    Value::Object(out)
}

fn reply(outcome: JR<Value>) -> Value {
    match outcome {
        Ok(v) => v,
        Err(e) => raise_reply(&e),
    }
}

/// A reply of another bridge object back as a result.
fn decode(value: Value) -> JR<Value> {
    if let Some(kind) = value.get(pyobj::RAISE).and_then(Value::as_str) {
        let kinds: Vec<String> = py::list(&value["kinds"]).iter().map(py::str_of).collect();
        let kinds = if kinds.is_empty() { vec![kind.to_string()] } else { kinds };
        return Err(JobError {
            fail: PyFail::Callback { kinds, message: py::str_of(&value["msg"]), id: value["id"].as_u64() },
            attrs: Box::new(value["attrs"].as_object().cloned().unwrap_or_default()),
        });
    }
    Ok(value)
}

fn fs_list(items: &[Vec<u8>]) -> Value {
    Value::Array(items.iter().map(|i| fs::value(i)).collect())
}

fn command_value(command: &Command) -> Value {
    let (argv, env) = command;
    let mut pairs = Vec::new();
    let mut plain = Map::new();
    let mut all_plain = true;
    for (k, v) in env {
        let key = fs::value(k);
        if let Some(text) = key.as_str() {
            plain.insert(text.to_string(), fs::value(v));
        } else {
            all_plain = false;
        }
        pairs.push(json!([key, fs::value(v)]));
    }
    let env = if all_plain { Value::Object(plain) } else { json!({pyobj::PY: "dict", "items": pairs}) };
    py::tuple(vec![fs_list(argv), env])
}

fn command_from(value: &Value) -> JR<Command> {
    let (argv, env) = py::unpack2(value.clone())?;
    let argv = py::items(&argv).cloned().unwrap_or_default().iter().map(fs::bytes).collect::<JR<Vec<_>>>()?;
    let mut pairs = Vec::new();
    match pyobj::kind(&env) {
        None => {
            for (k, v) in env.as_object().into_iter().flatten() {
                pairs.push((k.as_bytes().to_vec(), fs::bytes(v)?));
            }
        }
        _ => {
            for pair in py::list(&env["items"]) {
                pairs.push((fs::bytes(&pair[0])?, fs::bytes(&pair[1])?));
            }
        }
    }
    Ok((argv, pairs))
}

fn path_arg(v: &Value) -> JR<Vec<u8>> {
    fs::bytes(v)
}

/// `str(model_port)`
fn port_text(v: &Value) -> String {
    pyobj::lossy(&pyobj::str_units(v))
}

/// Module functions (`developer_agents.<function>`).
pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    super::proxy::BRIDGE.store(true, Ordering::Relaxed);
    Ok(reply(match function {
        "agent_command" => (|| {
            let name = p["name"].as_str().map(String::from).unwrap_or_default();
            if !p["name"].is_string() {
                return Err(JobError::value("unknown_agent"));
            }
            let command = super::agent_command(
                &name,
                &path_arg(&p["binary"])?,
                &p["model"],
                &path_arg(&p["prompt"])?,
                &path_arg(&p["workdir"])?,
                &path_arg(&p["agent_home"])?,
                &port_text(&p["model_port"]),
            )?;
            Ok(command_value(&command))
        })(),
        "sandbox_profile" => (|| {
            let readable = py::list(&p["readable"]).iter().map(fs::bytes).collect::<JR<Vec<_>>>()?;
            super::sandbox_profile(&path_arg(&p["workdir"])?, &path_arg(&p["agent_home"])?, &readable, &port_text(&p["model_port"])).map(Value::String)
        })(),
        "remaining_processes" => path_arg(&p["workdir"]).map(|w| json!(super::remaining_processes(&w))),
        // Differential probes.
        "_py_int" => Ok(super::proxy::py_int(p["text"].as_str().unwrap_or("")).map(|n| json!(n.to_string())).unwrap_or(Value::Null)),
        "_resolve" => path_arg(&p["path"]).and_then(|path| fs::resolve(&path)).map(|r| fs::value(&r)),
        _ => return Err(format!("developer_agents.{function} is not ported")),
    }))
}

// ---------------------------------------------------------------------------------------------
// ModelProxy

struct ProxyObject {
    model: Value,
    upstream_port: u16,
    thinking: bool,
    proxy: Mutex<Option<Arc<ModelProxy>>>,
}

fn new_proxy(p: &Value) -> Result<Arc<dyn BridgeObject>, String> {
    super::proxy::BRIDGE.store(true, Ordering::Relaxed);
    let a = &p["args"];
    let port = a["upstream_port"].as_u64().and_then(|p| u16::try_from(p).ok()).unwrap_or_else(earendel_address::port);
    Ok(Arc::new(ProxyObject { model: a["model"].clone(), upstream_port: port, thinking: py::truthy(&a["thinking"]), proxy: Mutex::new(None) }))
}

impl ProxyObject {
    fn current(&self) -> Option<Arc<ModelProxy>> {
        self.proxy.lock().unwrap_or_else(|e| e.into_inner()).clone()
    }
}

impl BridgeObject for ProxyObject {
    fn call(&self, method: &str, p: &Value) -> Result<Value, String> {
        Ok(reply(match method {
            "start" => match ModelProxy::start(self.model.clone(), self.upstream_port, self.thinking) {
                Ok(proxy) => {
                    let port = proxy.port();
                    *self.proxy.lock().unwrap_or_else(|e| e.into_inner()) = Some(Arc::new(proxy));
                    Ok(json!(port))
                }
                Err(e) => Err(fs::os_error(&e, None)),
            },
            "close" => {
                if let Some(proxy) = self.current() {
                    proxy.close();
                }
                Ok(Value::Null)
            }
            "__getattr__" => match p["name"].as_str().unwrap_or("") {
                "port" => Ok(self.current().map(|x| json!(x.port())).unwrap_or(Value::Null)),
                "refused" => Ok(json!(self.current().map(|x| x.refused()).unwrap_or_default())),
                "requests" => Ok(Value::Object(self.current().map(|x| x.requests()).unwrap_or_default().into_iter().map(|(k, v)| (k, json!(v))).collect())),
                "model" => Ok(self.model.clone()),
                "upstream_port" => Ok(json!(self.upstream_port)),
                "thinking" => Ok(json!(self.thinking)),
                other => Err(JobError::raise("AttributeError", format!("'ModelProxy' (Rust) has no ported attribute '{other}'"))),
            },
            other => Err(JobError::raise("AttributeError", format!("'ModelProxy' (Rust) has no method '{other}'"))),
        }))
    }
}

// ---------------------------------------------------------------------------------------------
// ExternalAgentJob

struct AgentObject {
    inner: u64,
    args: Value,
    job: Mutex<Option<Arc<ExternalAgentJob>>>,
}

fn new_agent_job(p: &Value) -> Result<Arc<dyn BridgeObject>, String> {
    super::proxy::BRIDGE.store(true, Ordering::Relaxed);
    let a = &p["args"];
    let inner_params = json!({
        "args": {"contract": a["contract"], "model": a["model"], "prepared_support": Value::Null},
        "__state__": p["__state__"], "__class__": p["__class__"],
    });
    let made = earendel_core::objects::bridge("new", &json!({"class": "developer_jobs.Job", "params": inner_params}))?;
    let inner = made["__rust_object__"].as_u64().ok_or("inner job")?;
    Ok(Arc::new(AgentObject { inner, args: a.clone(), job: Mutex::new(None) }))
}

impl Drop for AgentObject {
    fn drop(&mut self) {
        let _ = earendel_core::objects::bridge("drop", &json!({"id": self.inner}));
    }
}

/// The inherited job and the Python collaborators of one call.
struct Host<'a> {
    object: &'a AgentObject,
    params: &'a Value,
}

impl Host<'_> {
    fn objects(&self) -> &Value {
        &self.params["__objects__"]
    }
    fn adapter(&self) -> JR<Adapter> {
        PyObject::from_value(&self.objects()["adapter"]).map(Adapter).ok_or_else(|| JobError::raise("RuntimeError", "no adapter"))
    }
    fn call(&self, method: &str, args: Value) -> JR<Value> {
        let mut params = self.params.clone();
        params["args"] = args;
        self.object.forward(method, &params)
    }
    fn getattr(&self, name: &str) -> JR<Value> {
        let mut params = self.params.clone();
        params["name"] = json!(name);
        self.object.forward("__getattr__", &params)
    }
    fn workspace(&self, method: &str, args: Vec<Value>) -> JR<Value> {
        self.adapter()?.call(&self.objects()["workspace"], Some(method), args, Map::new(), json!({"await": false}))
    }
}

impl AgentHost for Host<'_> {
    fn prepare_support(&self) -> JR<()> {
        self.call("prepare_support", json!({"imported_only": false})).map(|_| ())
    }
    fn support(&self) -> JR<Value> {
        self.getattr("support")
    }
    fn contract(&self) -> JR<Value> {
        self.getattr("contract")
    }
    fn model(&self) -> JR<Value> {
        self.getattr("model")
    }
    fn progress_event(&self, phase: &str, round: i64) -> JR<()> {
        self.call("progress_event", json!({"phase": phase, "force": true, "counts": {"round": round}})).map(|_| ())
    }
    fn phase(&self, text: &str) -> JR<()> {
        self.call("phase", json!({"value": text})).map(|_| ())
    }
    fn remaining(&self) -> JR<f64> {
        let value = self.call("remaining", json!({}))?;
        py::num(&value).ok_or_else(|| JobError::raise("TypeError", "remaining() is not a number"))
    }
    fn finish(&self, summary: &str, turn: i64) -> JR<(Value, Value)> {
        py::unpack2(self.call("finish", json!({"summary": summary, "turn": turn}))?)
    }
    fn history_append(&self, row: Value) -> JR<()> {
        let mut rows = py::list(&self.getattr("history")?).to_vec();
        rows.push(row);
        let mut params = self.params.clone();
        params["name"] = json!("history");
        params["value"] = Value::Array(rows);
        self.object.forward("__setattr__", &params).map(|_| ())
    }
    fn history(&self) -> JR<Value> {
        self.getattr("history")
    }
    fn attr(&self, name: &str) -> JR<Value> {
        self.getattr(name)
    }
    fn cancel_set(&self) {
        if let Ok(adapter) = self.adapter() {
            let _ = adapter.0.call("cancel_set", vec![self.objects()["cancel"].clone()], Map::new());
        }
    }
    fn cancelled(&self) -> bool {
        match PyObject::from_value(&self.params["__cancel__"]) {
            Some(event) => event.call("is_set", vec![], Map::new()).map(|v| py::truthy(&v)).unwrap_or(false),
            None => false,
        }
    }
    fn list_files(&self) -> JR<Value> {
        self.workspace("list_files", vec![])
    }
    fn read_file(&self, path: &Value) -> JR<Value> {
        self.workspace("read_file", vec![path.clone()])
    }
    fn apply_plan_changes(&self, plan: Value, support: Value) -> JR<()> {
        self.call(
            "fn.apply_plan_changes",
            json!({"plan": plan, "support": support, "require_source_change": false, "migration_allowed": false, "source_readonly": false}),
        )
        .map(|_| ())
    }
    fn agent_command(&self, name: &str, binary: &[u8], model: &Value, prompt: &[u8], workdir: &[u8], agent_home: &[u8], port: u16) -> Option<JR<Command>> {
        let target = self.objects().get("agent_command").filter(|v| !v.is_null())?;
        let adapter = match self.adapter() {
            Ok(a) => a,
            Err(e) => return Some(Err(e)),
        };
        let args = vec![json!(name), fs::value(binary), model.clone(), fs::value(prompt), fs::value(workdir), fs::value(agent_home), json!(port)];
        Some(adapter.call(target, None, args, Map::new(), json!({"await": false})).and_then(|v| command_from(&v)))
    }
}

impl AgentObject {
    fn forward(&self, method: &str, params: &Value) -> JR<Value> {
        let reply = earendel_core::objects::bridge("call", &json!({"id": self.inner, "method": method, "params": params})).map_err(|e| JobError::raise("RuntimeError", e))?;
        decode(reply)
    }

    fn job(&self) -> JR<Arc<ExternalAgentJob>> {
        self.job.lock().unwrap_or_else(|e| e.into_inner()).clone().ok_or_else(|| JobError::raise("AttributeError", "ExternalAgentJob not initialised"))
    }

    fn init(&self, params: &Value) -> JR<Value> {
        let host = Host { object: self, params };
        host.call("__init__", json!({"migration_binding": Value::Null, "max_turns": Value::Null}))?;
        let a = &self.args;
        let log_dir = if a["log_dir"].is_null() { None } else { Some(fs::bytes(&a["log_dir"])?) };
        let config = ExternalAgent {
            agent: py::str_of(&a["agent"]),
            binary: super::resolved(&fs::bytes(&a["binary"])?)?,
            workdir: super::absolute(&fs::bytes(&a["workdir"])?),
            agent_home: super::absolute(&fs::bytes(&a["agent_home"])?),
            log_dir,
            readable: py::list(&a["readable"]).iter().map(fs::bytes).collect::<JR<Vec<_>>>()?,
            max_passes: a["max_passes"].as_i64().unwrap_or(super::MAX_PASSES),
            thinking: py::truthy(&a["thinking"]),
        };
        *self.job.lock().unwrap_or_else(|e| e.into_inner()) = Some(Arc::new(ExternalAgentJob::new(config)));
        Ok(Value::Null)
    }

    fn own_attr(&self, name: &str) -> Option<JR<Value>> {
        let job = match self.job() {
            Ok(job) => job,
            Err(e) => return Some(Err(e)),
        };
        let c = &job.config;
        Some(Ok(match name {
            "agent" => json!(c.agent),
            "binary" => fs::value(&c.binary),
            "workdir" => fs::value(&c.workdir),
            "agent_home" => fs::value(&c.agent_home),
            "log_dir" => c.log_dir.as_ref().map(|l| fs::value(l)).unwrap_or(Value::Null),
            "readable" => fs_list(&c.readable),
            "max_passes" => json!(c.max_passes),
            "passes" => Value::Array(job.passes()),
            "thinking" => json!(c.thinking),
            _ => return None,
        }))
    }

    fn dispatch(&self, method: &str, params: &Value) -> JR<Value> {
        let host = Host { object: self, params };
        let arg = |name: &str| &params["args"][name];
        match method {
            "__init__" => self.init(params),
            "__getattr__" => match self.own_attr(params["name"].as_str().unwrap_or("")) {
                Some(value) => value,
                None => self.forward(method, params),
            },
            "run" => self.job()?.run(&host),
            "run_agent" => {
                let prompt = fs::bytes(arg("prompt"))?;
                self.job()?.run_agent(&host, &prompt, arg("index").as_i64().unwrap_or(0))
            }
            "task" => self.job()?.task(&host).map(Value::String),
            "seed_workdir" => self.job()?.seed_workdir(&host).map(|_| Value::Null),
            "collect_sources" => {
                let (found, skipped) = self.job()?.collect_sources()?;
                let plain = found.iter().all(|(p, _)| fs::value(p).is_string());
                let found = if plain {
                    Value::Object(found.into_iter().map(|(p, t)| (String::from_utf8_lossy(&p).into_owned(), Value::String(t))).collect())
                } else {
                    json!({pyobj::PY: "dict", "items": found.into_iter().map(|(p, t)| json!([fs::value(&p), t])).collect::<Vec<_>>()})
                };
                Ok(py::tuple(vec![found, fs_list(&skipped)]))
            }
            "import_sources" => self.job()?.import_sources(&host),
            "summary_fields" => Ok(py::dict(self.job()?.summary_fields(&host)?)),
            _ => self.forward(method, params),
        }
    }
}

impl BridgeObject for AgentObject {
    fn call(&self, method: &str, params: &Value) -> Result<Value, String> {
        Ok(reply(self.dispatch(method, params)))
    }
}

pub fn register() {
    earendel_core::objects::register("developer_agents.ModelProxy", new_proxy);
    earendel_core::objects::register("developer_agents.ExternalAgentJob", new_agent_job);
}
