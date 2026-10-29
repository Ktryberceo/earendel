//! JSON-in, JSON-out entry points used by the differential tests (`tests/rust_port/`), which run
//! the unchanged Python test modules with these functions in place of the Python ones.
//!
//! A call is `{"fn": "module.function", "params": {name: value}, "state": {...}}`: `params` are the
//! Python function's bound arguments (defaults applied), `state` the module globals it reads.

use crate::developer_intent as di;
use pycompat::re::Re;
use serde_json::{json, Value};

fn char_offset(text: &str, byte: usize) -> usize {
    text[..byte].chars().count()
}

fn re_probe(p: &Value) -> Result<Value, String> {
    let pattern = p["pattern"].as_str().ok_or("pattern")?;
    let flags = p["flags"].as_u64().ok_or("flags")? as u32;
    let texts = p["texts"].as_array().ok_or("texts")?;
    let re = Re::new(pattern, flags).map_err(|e| format!("compile: {e}"))?;
    let mut out = Vec::with_capacity(texts.len());
    for text in texts {
        let text = text.as_str().ok_or("text")?;
        let spans: Vec<Value> = re
            .finditer(text)
            .iter()
            .map(|m| {
                (0..=m.groups_len())
                    .map(|g| match m.span(g) {
                        Some((s, e)) => json!([char_offset(text, s), char_offset(text, e)]),
                        None => Value::Null,
                    })
                    .collect::<Vec<_>>()
                    .into()
            })
            .collect();
        let matched = re.match_(text).map(|m| char_offset(text, m.end()));
        let full = re.is_fullmatch(text);
        out.push(json!({"iter": spans, "match": matched, "full": full}));
    }
    Ok(Value::Array(out))
}

pub fn s<'a>(p: &'a Value, name: &str) -> Result<&'a str, String> {
    p[name].as_str().ok_or_else(|| format!("{name} must be a str"))
}

pub fn opt(v: Option<Value>) -> Value {
    v.unwrap_or(Value::Null)
}

fn route_arg(p: &Value) -> di::Route {
    di::Route { value: p["route"].clone(), from_body: p["route_from_body"].as_bool().unwrap_or(false) }
}

/// Dispatch to the module named by the prefix of `name` ("module.function").
/// Each ported module owns its `bridge(function, params, state)` in its own file.
pub fn call(name: &str, p: &Value, state: &Value) -> Result<Value, String> {
    if name == "re.probe" {
        return re_probe(p);
    }
    if let Some(function) = name.strip_prefix("obj.") {
        return crate::objects::bridge(function, p);
    }
    if name == "rpc.selftest" {
        // obj.method(*args), then getattr(obj, attr): proves callbacks and handles round-trip.
        let obj = crate::rpc::PyObject::from_value(&p["obj"]).ok_or("obj must be a handle")?;
        let args = p["args"].as_array().cloned().unwrap_or_default();
        let called = obj.call(p["method"].as_str().unwrap_or(""), args, serde_json::Map::new());
        let attr = obj.getattr(p["attr"].as_str().unwrap_or(""));
        let show = |r: Result<Value, crate::rpc::PyErr>| match r {
            Ok(v) => json!({"ok": v}),
            Err(e) => json!({"raise": [e.kind, e.message]}),
        };
        return Ok(json!({"called": show(called), "attr": show(attr)}));
    }
    let (module, function) = name.split_once('.').ok_or("name must be module.function")?;
    match module {
        "developer_intent" => developer_intent_bridge(function, p, state),
        // modules: one line per ported module (agents add theirs here)
        _ => crate::modules::bridge(module, function, p, state),
    }
}

fn developer_intent_bridge(name: &str, p: &Value, state: &Value) -> Result<Value, String> {
    let routes = || di::Routes::from_value(&state["_ROUTES"]);
    Ok(match name {
        "_text" => json!(di::text(&p["value"])),
        "normalize_developer_intent" => json!(di::normalize_developer_intent(&p["text"])),
        "_current" => json!(di::current(&p["body"])),
        "_branch_users" => json!(di::branch_users(&p["body"], s(p, "current")?)),
        "_source_only" => json!(di::source_only(s(p, "intent")?)),
        "_excluded" => json!(di::excluded(s(p, "intent")?)),
        "migration_requested" => json!(di::migration_requested(&p["text"])),
        "source_verification_requested" => json!(di::source_verification_requested(&p["text"])),
        "_selection_intent" => json!(di::selection_intent(&p["text"])),
        "_explicit" => json!(di::explicit(&p["text"])),
        "_contract" => di::contract(s(p, "request")?),
        "route_of" => {
            opt(di::route_of(&p["body"], p["text"].as_str(), &routes()).map(|r| r.value))
        }
        "_clarifies" => json!(di::clarifies(&p["body"], &route_arg(p))),
        "_routed_contract" => di::routed_contract(s(p, "request")?, &p["route"]),
        "_continued_project" => {
            opt(di::continued_project(&p["body"], s(p, "current")?, &p["route"], &routes()))
        }
        "_routed_request" => {
            opt(di::routed_request(&p["body"], s(p, "current")?, &route_arg(p), &routes()))
        }
        "developer_request" => {
            opt(di::developer_request(&p["body"], p["use_routes"].as_bool().unwrap_or(true), &routes()))
        }
        "developer_instruction" => json!(di::developer_instruction(&p["contract"])),
        _ => return Err(format!("unknown function {name}")),
    })
}
