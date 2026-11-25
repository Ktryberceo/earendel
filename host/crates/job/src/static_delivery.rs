//! An explicit page or data file is delivered directly in the project workspace.
//! The sandbox runtime remains available to jobs that actually request a program.
use crate::jobs_host::{Workspace, JR};
use crate::jobs_py::s;
use pycompat::{pyre, re::I};
use serde_json::{json, Value};

pub(crate) use earendel_core::developer_intent::static_file_format as format;

/// An expressly requested one-page delivery, excluding programs that consume HTML.
pub(crate) fn single_html_page(request: &str) -> bool {
    format(request) == Some("html") && pyre!(concat!(
        r"\b(?:(?:single|one|standalone|self[- ]contained)[- ]+(?:self[- ]contained\s+)?(?:html\s+(?:page|file)|web\s+page)|",
        r"(?:singol[oa]|unic[oa])\s+(?:pagina|file)\s+(?:web|html)|",
        r"(?:pagina|file)\s+html\s+(?:singol[oa]|unic[oa]))\b"), I).is_search(request)
}

/// Resolve the deliverable once using the user's requested name and the workspace files.
pub(crate) fn entry(format: &str, paths: &[String], request: &str) -> Option<String> {
    let matches_format = |path: &str| {
        let ext = std::path::Path::new(path).extension().and_then(|s| s.to_str()).unwrap_or("");
        ext.eq_ignore_ascii_case(format) || (format == "html" && ext.eq_ignore_ascii_case("htm"))
    };
    let named = pyre!(r#"\b(?:named|called|chiamat[oa]|denominat[oa]|con\s+nome|save\s+as|salva\s+come)\s+['"`]?([\w-]+(?:[./][\w-]+)*)"#, I);
    for name in named.finditer(request) {
        if let Some(path) = name.group(1).filter(|p| matches_format(p)) {
            return Some(path.to_owned());
        }
    }
    let mut candidates = paths.iter().filter(|path| matches_format(path));
    match (candidates.next(), candidates.next()) {
        (Some(path), None) => Some(path.clone()),
        (Some(_), Some(_)) if pyre!(r"\b(?:singl[eo]|singol[oa]|unic[oa]|one|standalone)\b", I).is_search(request) => None,
        _ => Some(if format == "html" { "index.html".to_owned() } else { format!("output.{format}") }),
    }
}

pub(crate) fn check_text(workspace: &dyn Workspace, path: &str) -> JR<Value> {
    if !crate::developer_checker::source_paths(workspace).iter().any(|p| p == path) {
        return Ok(json!({"ok":false,"reason":"missing_static_file"}));
    }
    let content = workspace.read_file(&s(path))?;
    let text = content.as_str().unwrap_or("");
    if text.trim().is_empty() {
        return Ok(json!({"ok":false,"reason":"empty_static_file"}));
    }
    if path.to_ascii_lowercase().ends_with(".json") {
        if let Err(error) = serde_json::from_str::<Value>(text) {
            return Ok(json!({"ok":false,"reason":"invalid_json","stderr":error.to_string()}));
        }
    }
    Ok(json!({"ok":true,"bytes":text.len()}))
}

/// The request itself asks for something online: a web address, a CDN, «da internet».
pub(crate) fn online_requested(request: &str) -> bool {
    pyre!(r"https?://|\bcdn\b|\b(?:da|via|su|from|over|via\s+the)\s+(?:internet|web|rete)\b|\bonline\b", I).is_search(request)
}

/// A browser result whose only faults are resources taken from the internet counts as a pass when
/// the request asks for them; otherwise (the default) an offline page must not need them.
pub(crate) fn internet_as_requested(request: &str, mut result: Value) -> Value {
    let faults: Vec<&Value> = result["console"].as_array().map(|c| c.iter().filter(|e| e["kind"] != "alert").collect()).unwrap_or_default();
    let only_internet = !faults.is_empty() && faults.iter().all(|e| e["kind"] == "offline")
        && result["missing"].as_array().is_none_or(Vec::is_empty);
    if result["reason"] == "page_errors" && only_internet && online_requested(request) {
        result["ok"] = json!(true);
        result["reason"] = Value::Null;
    }
    result
}
