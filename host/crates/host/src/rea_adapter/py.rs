//! The bridge side of `rea_adapter` (test tooling): the `rea_adapter.ReaAdapter` class the
//! Python proxy constructs (tests/rust_port/rea/glue.py) and the module functions. The
//! workspace and the cancel Event stay Python objects and travel with every call.

use super::*;
use earendel_core::objects::{self, BridgeObject};
use earendel_core::rpc::PyObject;
use earendel_job::rea_job::py::Host;

struct PyAdapterHost {
    host: Host,
    workspace: Value,
    cancel: Value,
}

fn job_err(e: JobErr) -> AErr {
    AErr::Other(e)
}

impl AdapterHost for PyAdapterHost {
    fn sources(&self) -> AR<Value> {
        self.host.sync(&self.workspace, Some("_sources"), vec![]).map_err(job_err)
    }
    fn read_file(&self, path: &str) -> AR<Value> {
        self.host.sync(&self.workspace, Some("read_file"), vec![json!(path)]).map_err(job_err)
    }
    fn cancel_is_set(&self) -> AR<bool> {
        if self.cancel.is_null() {
            return Ok(false);
        }
        Ok(pyv::truthy(&self.host.sync(&self.cancel, Some("is_set"), vec![]).map_err(job_err)?))
    }
    fn interrupted(&self) -> bool {
        self.host.plain("interrupted", vec![]).map(|v| v == Value::Bool(true)).unwrap_or(false)
    }
}

fn host_from(p: &Value) -> Result<PyAdapterHost, String> {
    let objects = p.get("__objects__").ok_or("__objects__")?;
    Ok(PyAdapterHost {
        host: Host::from(objects).ok_or("host")?,
        workspace: objects["workspace"].clone(),
        cancel: objects["cancel_event"].clone(),
    })
}

fn wrap(r: AR<Value>) -> Value {
    match r {
        Ok(v) => json!({"result": v}),
        Err(e) => e.to_value(),
    }
}

struct AdapterObject {
    adapter: Result<ReaAdapter, AErr>,
}

fn opt_path(p: &Option<PathBuf>) -> Value {
    p.as_ref().map(|p| json!(path_str(p))).unwrap_or(Value::Null)
}

impl AdapterObject {
    fn attribute(&self, a: &ReaAdapter, name: &str) -> Option<Value> {
        if name == "_active" {
            return Some(match a.active() {
                Some(child) => json!({"pid": child.pid, "returncode": child.returncode()}),
                None => Value::Null,
            });
        }
        let st = a.state();
        Some(match name {
            "job_id" => json!(st.job_id),
            "tool_root" => json!(path_str(&st.tool_root)),
            "tool_manifest" => st.tool_manifest.clone(),
            "source_rows" => st.source_rows.clone(),
            "source_fingerprint" => st.source_fingerprint.clone(),
            "records" => json!(st.records),
            "raw_records" => Value::Object(st.raw_records.iter().map(|(k, v)| (k.clone(), contract::bytes_value(v))).collect()),
            "confinement_proof" => st.confinement_proof.clone(),
            "cleanup_proof" => st.cleanup_proof.clone(),
            "scratch" => opt_path(&st.scratch),
            "staging" => opt_path(&st.staging),
            "node" => opt_path(&st.node),
            "cli" => opt_path(&st.cli),
            "_owned" => json!(st.owned.iter().map(|(pid, row)| json!([pid, row])).collect::<Vec<_>>()),
            "_closed" => json!(st.closed),
            "_prepared" => json!(st.prepared),
            "_total" => json!(st.total),
            "_inputs_total" => json!(st.inputs_total),
            "_evidence" => Value::Object(st.evidence.clone()),
            "_allowed_executables" => json!(st.allowed),
            "_owner" => st.owner.as_ref().map(|o| contract::bytes_value(o)).unwrap_or(Value::Null),
            _ => return None,
        })
    }

    fn set(&self, a: &ReaAdapter, name: &str, value: &Value) -> Result<(), String> {
        let mut st = a.state();
        let path = |v: &Value| v.as_str().map(PathBuf::from);
        match name {
            "staging" => st.staging = path(value),
            "scratch" => st.scratch = path(value),
            "tool_root" => st.tool_root = path(value).ok_or("tool_root must be a path")?,
            "source_rows" => st.source_rows = value.clone(),
            "tool_manifest" => st.tool_manifest = value.clone(),
            "_evidence" => st.evidence = value.as_object().cloned().ok_or("_evidence must be a dict")?,
            "records" => st.records = value.as_array().cloned().ok_or("records must be a list")?,
            _ => return Err(format!("ReaAdapter attribute {name} cannot be set from outside")),
        }
        Ok(())
    }
}

fn arg<'a>(p: &'a Value, name: &str) -> &'a Value {
    p.get(name).unwrap_or(&Value::Null)
}

impl BridgeObject for AdapterObject {
    fn call(&self, method: &str, p: &Value) -> Result<Value, String> {
        if method == "__init_result__" {
            return Ok(match &self.adapter {
                Ok(_) => json!({"result": null}),
                Err(e) => e.to_value(),
            });
        }
        let a = self.adapter.as_ref().map_err(|e| format!("{e:?}"))?;
        match method {
            "__getattr__" => {
                let name = p["name"].as_str().ok_or("name")?;
                return self.attribute(a, name).ok_or_else(|| format!("ReaAdapter (Rust) has no attribute {name}"));
            }
            "__setattr__" => return self.set(a, p["name"].as_str().ok_or("name")?, &p["value"]).map(|()| Value::Null),
            "read_record" => return Ok(wrap(a.read_record(arg(p, "label").as_str().unwrap_or("")).map(|raw| contract::bytes_value(&raw)))),
            "_check_tool_manifest" => return Ok(wrap(a.check_tool_manifest().map(|()| Value::Null))),
            "_validate_static_paths" => return Ok(wrap(a.validate_static_paths().map(|()| Value::Null))),
            "_environment" => {
                return Ok(wrap(a.environment().map(|env| Value::Object(env.into_iter().map(|(k, v)| (k, json!(v))).collect()))))
            }
            "_policy" => return Ok(wrap(a.policy().map(Value::String))),
            "_application" => return Ok(wrap(a.application(arg(p, "application")).map(|()| Value::Null))),
            "close" => return Ok(wrap(a.close().map(|()| Value::Null))),
            _ => {}
        }
        let h = host_from(p)?;
        Ok(match method {
            "_cancel" => wrap(a.cancel(&h).map(|()| Value::Null)),
            "_sources" => wrap(a.sources(&h)),
            "_check_sources" => wrap(a.check_sources(&h).map(|()| Value::Null)),
            "prepare" => wrap(a.prepare(&h)),
            "analyze" => wrap(a.analyze(&h)),
            "view" => wrap(a.view(&h, arg(p, "application"))),
            "trace" => wrap(a.trace(&h, arg(p, "application"), arg(p, "seed"))),
            "_run_raw" => {
                let argv: Vec<String> = arg(p, "argv").as_array().map(|v| v.iter().map(pyv::py_str).collect()).unwrap_or_default();
                let timeout = arg(p, "timeout").as_f64().unwrap_or(120.0);
                wrap(a.run_raw(&h, argv, arg(p, "label").as_str().unwrap_or(""), timeout).map(|raw| contract::bytes_value(&raw)))
            }
            other => return Err(format!("ReaAdapter.{other} is not ported")),
        })
    }
}

fn construct(p: &Value) -> Result<Arc<dyn BridgeObject>, String> {
    let tools = arg(p, "__tools_dir__").as_str().map(str::to_string);
    let home = arg(p, "__home__").as_str().map(str::to_string);
    Ok(Arc::new(AdapterObject { adapter: ReaAdapter::new(arg(p, "job_id"), tools, home) }))
}

pub fn register() {
    objects::register("rea_adapter.ReaAdapter", construct);
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    Ok(match function {
        "_identity" => json!({"result": p["pid"].as_i64().and_then(|pid| identity(pid as i32))}),
        "_child_pids" => wrap(child_pids(p["parent_pid"].as_i64().unwrap_or(0) as i32).map(|v| json!(v))),
        "_same" => json!({"result": same(&p["row"])}),
        "_canonical" => json!({"result": contract::bytes_value(&canonical(&p["value"]))}),
        "_quote" => json!({"result": quote(&pyv::py_str(&p["path"]))}),
        "_sha" => match contract::bytes_of(&p["data"]) {
            Some(raw) => json!({"result": sha(&raw)}),
            None => return Err("data must be bytes".into()),
        },
        _ => return Err(format!("unknown function rea_adapter.{function}")),
    })
}

#[allow(dead_code)]
fn _unused(_: PyObject) {}
