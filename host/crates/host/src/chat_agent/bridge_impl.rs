//! Bridge entry points (test tooling): `tests/rust_port/specs/chat_agent.py` binds the Python
//! arguments, adds the module state (`_routes` = `developer_intent._ROUTES`, `_routes_file` =
//! `ROUTES_FILE`, `_ollama_url` = `OLLAMA_URL`) and wraps Python callables:
//!
//! - `stream` → an object with `start(payload, timeout)` and `next()` answering
//!   `{"chunk": value, "dict": bool}`, `{"end": true}` or an error `{"os": str}`, `{"value": true}`,
//!   `{"raised": <exception handle>}`;
//! - `decide` → a callable answering `{"action": value}`, `{"unavailable": reason}` or
//!   `{"raised": handle}`.
//!
//! Every reply is `{"result": v}` or `{"raise": {...}}` / `{"unavailable": reason}`, plus the
//! caller state to write back (`routes`, `route_key`).

use super::*;
use earendel_core::rpc::{PyErr, PyObject};

fn handle(v: &Value) -> Option<PyObject> {
    PyObject::from_value(v)
}

fn callback_raise(error: PyErr) -> Raise {
    Raise::new(&error.kind, error.message)
}

/// An error dict from an adapter: `{"os": text}`, `{"value": true}` or `{"raised": handle}`.
fn adapter_error(v: &Value) -> Option<StreamError> {
    if let Some(text) = v.get("os") {
        return Some(StreamError::Os(py_str(text)));
    }
    if v.get("value").is_some() {
        return Some(StreamError::Value);
    }
    v.get("raised").map(|object| StreamError::Raise(Raise { kind: "object".into(), message: String::new(), object: Some(object.clone()) }))
}

/// A Python stream fake through its adapter.
pub(crate) struct PyStream(pub PyObject);

impl ModelStream for PyStream {
    fn start(&mut self, payload: &Value, timeout: f64) -> Result<(), StreamError> {
        let reply = self.0.call("start", vec![payload.clone(), json!(timeout)], Map::new()).map_err(|e| StreamError::Raise(callback_raise(e)))?;
        match adapter_error(&reply) {
            Some(error) => Err(error),
            None => Ok(()),
        }
    }

    fn next_chunk(&mut self) -> Result<Option<Value>, StreamError> {
        let reply = self.0.call("next", vec![], Map::new()).map_err(|e| StreamError::Raise(callback_raise(e)))?;
        if let Some(error) = adapter_error(&reply) {
            return Err(error);
        }
        if reply.get("end").is_some() {
            return Ok(None);
        }
        // A chunk that is not a dict travels as null with dict=false (never a dict here).
        Ok(Some(if reply["dict"] == json!(true) { reply["chunk"].clone() } else { json!([]) }))
    }
}

fn routes_of(p: &Value) -> Routes {
    Routes::from_value(&p["_routes"])
}

fn envelope(result: Result<Value, AgentError>) -> Value {
    match result {
        Ok(v) => json!({"result": v}),
        Err(AgentError::Unavailable(reason)) => json!({"unavailable": reason}),
        Err(AgentError::Raise(r)) => json!({"raise": r.to_json()}),
    }
}

fn raised<T>(result: Result<T, Raise>) -> Result<T, AgentError> {
    result.map_err(AgentError::Raise)
}

fn timeout_of(p: &Value) -> f64 {
    p["timeout"].as_f64().unwrap_or_else(agent_timeout_s)
}

fn stream_of(p: &Value) -> Box<dyn ModelStream> {
    match handle(&p["stream"]) {
        Some(object) => Box::new(PyStream(object)),
        None => Box::new(OllamaHttp::new(p["_ollama_url"].as_str().map(str::to_string).unwrap_or_else(ollama_url).as_str())),
    }
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    let bool_of = |key: &str| truthy(&p[key]);
    Ok(match function {
        "text_sha256" => envelope(match &p["text"] {
            Value::Null => Ok(json!(text_sha256(None))),
            Value::String(s) => Ok(json!(text_sha256(Some(s)))),
            v if !truthy(v) => Ok(json!(text_sha256(None))),
            v => Err(AgentError::Raise(Raise::new("AttributeError", format!("'{}' object has no attribute 'encode'", pyobj::type_name(v))))),
        }),
        "_action_from_call" => envelope(raised(action_from_call(&p["call"])).map(|a| a.unwrap_or(Value::Null))),
        "think_for" => envelope(Ok(json!(think_for(&p["model"])))),
        "first_action" => {
            let mut stream = stream_of(p);
            envelope(first_action(&p["messages"], &p["model"], bool_of("project_mode"), timeout_of(p), stream.as_mut()))
        }
        "_first_action" => {
            let mut stream = stream_of(p);
            envelope(first_action_once(&p["messages"], &p["model"], bool_of("project_mode"), timeout_of(p), stream.as_mut(), &p["think"]))
        }
        "keyword_opinion" => envelope(raised(keyword_opinion(&p["body"], &routes_of(p)).map(|k| json!(k)))),
        "conversation" => {
            let history = if p["history"].is_null() { None } else { Some(&p["history"]) };
            envelope(raised(conversation(&p["body"], history, &routes_of(p))))
        }
        "project_note" => {
            let history = if p["history"].is_null() { None } else { Some(&p["history"]) };
            let current = py_str(&p["current"]);
            envelope(raised(project_note(&p["body"], &current, history, &routes_of(p)).map(|n| json!(n))))
        }
        "chat_model" => envelope(Ok(json!(chat_model(&p["body"])))),
        "agent_model" => envelope(Ok(json!(agent_model(&p["body"])))),
        "project_mode_requested" => envelope(raised(project_mode_requested(&p["headers"]).map(|b| json!(b)))),
        "route_request" => {
            let mut body = p["body"].clone();
            let mut routes = routes_of(p);
            let file = p["_routes_file"].as_str().map(PathBuf::from);
            let history = if p["history"].is_null() { None } else { Some(&p["history"]) };
            let decide_object = handle(&p["decide"]);
            let mut decide_fn = |messages: Value, project: bool| -> Result<Value, AgentError> {
                let object = decide_object.as_ref().expect("decide handle");
                let reply = object.invoke(vec![messages, json!(project)], Map::new()).map_err(|e| AgentError::Raise(callback_raise(e)))?;
                if let Some(reason) = reply.get("unavailable") {
                    return Err(AgentError::Unavailable(py_str(reason)));
                }
                if let Some(object) = reply.get("raised") {
                    return Err(AgentError::Raise(Raise { kind: "object".into(), message: String::new(), object: Some(object.clone()) }));
                }
                Ok(reply["action"].clone())
            };
            let decide: Option<&mut dyn FnMut(Value, bool) -> Result<Value, AgentError>> =
                if decide_object.is_some() { Some(&mut decide_fn) } else { None };
            let mut stream = OllamaHttp::new(p["_ollama_url"].as_str().map(str::to_string).unwrap_or_else(ollama_url).as_str());
            let result = route_request(&mut body, bool_of("project_mode"), history, decide, &mut routes, file.as_deref(), &mut stream);
            let mut out = envelope(result.map(|r| r.unwrap_or(Value::Null)).map_err(AgentError::Raise));
            out["routes"] = routes.to_value();
            out["route_key"] = get(&body, ROUTE_KEY).clone();
            out
        }
        "load_routes" => {
            let mut routes = routes_of(p);
            let file = load_routes(&py_str(&p["path"]), &mut routes);
            json!({"result": Value::Null, "routes": routes.to_value(), "path": file.to_string_lossy()})
        }
        "save_routes" => {
            let file = p["_routes_file"].as_str().map(PathBuf::from);
            envelope(raised(save_routes(&routes_of(p), file.as_deref()).map(|_| Value::Null)))
        }
        _ => return Err(format!("chat_agent.{function} is not ported")),
    })
}
