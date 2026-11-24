//! An explicit page or data file is delivered directly in the project workspace.
//! The sandbox runtime remains available to jobs that actually request a program.
use crate::jobs_host::{Workspace, JR};
use crate::jobs_py::s;
use pycompat::{pyre, re::I};
use serde_json::{json, Value};

pub(crate) fn format(request: &str) -> Option<&'static str> {
    let text = earendel_core::developer_intent::normalize_developer_intent(&s(request));
    // A file in the inputs or outputs of a requested CLI is not the program itself.
    let executable = pyre!(concat!(
        r"\b(?:script|program(?:ma)?|utility|cli|tool|convertitore|converter|generatore|generator|parser|backend|server)\s+",
        r"(?:in|che|that|which|per|to|for|python|rust|node|genera\w*|reads?|writes?)\b|",
        r"\b(?:python|node(?:\.js)?|rust)\s+(?:script|program|tool|cli|server)\b|",
        r"\b(?:with|using|and|con|e)\s+(?:(?:a|an|un|uno|il|una)\s+)?",
        r"(?:python|node(?:\.js)?|rust|backend|server|react|vue|svelte)\b"), I);
    if executable.is_search(&text) {
        return None;
    }
    // The type of the requested artifact is independent of the verb or its conjugation.
    let artifact = pyre!(concat!(
        r"\b(?:pagina\s+(?:web|html|statica)|(?:static|web|html)\s+page|webpage|single[- ]page\s+html|",
        r"file\s+(?:statico\s+)?(?:html|json|csv|txt|md|markdown)|(?:html|json|csv|txt|markdown)\s+file)\b"), I);
    for target in artifact.finditer(&text) {
        let before = &text[..target.start()];
        let after = &text[target.end()..];
        if pyre!(r"\b(?:from|read|load|parse|import|dal|da|leggi|carica|importa)\s+(?:(?:a|an|the|un|uno|il|single|singolo)\s+)*$", I).is_search(before)
            || pyre!(r"^\s+(?:as\s+(?:an?\s+)?input|come\s+(?:dati?\s+di\s+)?input|in\s+ingresso)\b", I).is_search(after)
        {
            continue;
        }
        let label = target.as_str().to_ascii_lowercase();
        if label.contains("page") || label.contains("pagina") || label.contains("html") {
            return Some("html");
        }
        if label.contains("markdown") || label.contains("md") {
            return Some("md");
        }
        return ["json", "csv", "txt"].into_iter().find(|format| label.contains(format));
    }
    None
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
