//! Port of `scripts/literal_input.py`: lossless literal-TXT input adapter for the pinned
//! Open WebUI 0.11.4 UI.
//!
//! Only the audited RichTextInput chunk is changed, in the existing local proxy.
//! Never guess minifier symbols on another build. No clipboard/prompt cache or
//! request rewriting: serialization always reads the editor's current document.

use crate::resident_model::io::{self, PyExc, PyResult};
use serde_json::{json, Value};

pub const PREFIX: &str = "/earendel/ui/literal-v1";
pub const CHUNK: &str = "/_app/immutable/chunks/BCYN5LlE.js";
pub const SHA256: &str = "9cda4840053aa3c7284725f4b18dcbe6b07bc22bce16d376d6534961dfa21696";

pub const JAVASCRIPT: &str = r#"
function earendelLiteralCandidate(text) {
  const outer = text.split('```', 1)[0];
  return /^\s*(crea|esporta|salva|create|export|save)\b/i.test(outer) &&
    /\bTXT\b/i.test(outer) &&
    /(con questo testo esatto|contenente esattamente|with this exact text|containing exactly)\s*:/i.test(outer);
}
function earendelLiteralDocument(doc) {
  function text(node) {
    if (node.type === 'text') return node.text;
    if (node.type === 'hardBreak') return '\n';
    if (!['doc', 'paragraph', 'codeBlock'].includes(node.type)) throw new Error('unsupported input node');
    const content = (node.content || []).map(text).join(node.type === 'doc' ? '\n' : '');
    if (node.type === 'codeBlock') return '```' + (node.attrs?.language || '') + '\n' + content + '\n```';
    return content;
  }
  try { return text(doc); } catch (_) { return null; }
}
function earendelLiteralMarkdown(doc, fallback) {
  const current = earendelLiteralDocument(doc);
  return current !== null && earendelLiteralCandidate(current) ? current : fallback;
}
function earendelLiteralPaste(view, event) {
  return earendelLiteralCandidate(event.clipboardData?.getData('text/plain') || '') ||
    earendelLiteralCandidate(earendelLiteralDocument(view.state.doc.toJSON()) || '');
}
"#;

/// Audited onTransaction, handlePaste and onValueChange in RichTextInput.svelte.
pub const REPLACEMENTS: [(&str, &str); 3] = [
    ("g()({html:De,json:We,md:et})", "et=earendelLiteralMarkdown(We,et),g()({html:De,json:We,md:et})"),
    (
        "handlePaste:(T,N)=>{var ee;if(!z()||!E())",
        "handlePaste:(T,N)=>{var ee;if(!z()||!E()||earendelLiteralPaste(T,N))",
    ),
    (
        "if(P()===\"\"){b().commands.clearContent(),ct();return}v()?Hp(P(),T)",
        "ee=earendelLiteralMarkdown(T,ee);if(P()===\"\"){b().commands.clearContent(),ct();return}v()?Hp(P(),T)",
    ),
];

/// `patch_chunk(payload)` with the audited digest `expected` (the module's `SHA256`).
pub fn patch_chunk_with(payload: &[u8], expected: &str) -> PyResult<Vec<u8>> {
    if pycompat::text::sha256_hex(payload) != expected {
        return Err(PyExc::new("ValueError", "Unsupported Open WebUI input build"));
    }
    let mut source = io::decode_utf8(payload)?;
    for (before, after) in REPLACEMENTS {
        if source.matches(before).count() != 1 {
            return Err(PyExc::new("ValueError", "Unsupported Open WebUI input shape"));
        }
        source = source.replacen(before, after, 1);
    }
    Ok(format!("{JAVASCRIPT}{source}").into_bytes())
}

pub fn patch_chunk(payload: &[u8]) -> PyResult<Vec<u8>> {
    patch_chunk_with(payload, SHA256)
}

/// Version the complete module graph so an old immutable chunk is not reused.
pub fn asset_path_with(route: &str, prefix: &str) -> String {
    let immutable = format!("{prefix}/_app/immutable/");
    if route.starts_with(&immutable) || route == format!("{prefix}/static/loader.js") {
        return route[prefix.len()..].to_string();
    }
    route.to_string()
}

pub fn asset_path(route: &str) -> String {
    asset_path_with(route, PREFIX)
}

/// `bytes.replace(old, new)`: every non-overlapping occurrence, left to right.
fn replace_bytes(data: &[u8], old: &[u8], new: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len());
    let mut i = 0;
    while i < data.len() {
        if data[i..].starts_with(old) {
            out.extend_from_slice(new);
            i += old.len();
        } else {
            out.push(data[i]);
            i += 1;
        }
    }
    out
}

pub fn html_with(payload: &[u8], prefix: &str) -> Vec<u8> {
    let first = replace_bytes(payload, b"/_app/immutable/", format!("{prefix}/_app/immutable/").as_bytes());
    replace_bytes(&first, b"/static/loader.js", format!("{prefix}/static/loader.js").as_bytes())
}

pub fn html(payload: &[u8]) -> Vec<u8> {
    html_with(payload, PREFIX)
}

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    io::set_bridge_mode();
    let prefix = state["PREFIX"].as_str().unwrap_or(PREFIX);
    let bytes = |name: &str| io::unhex(p[name].as_str().unwrap_or("")).ok_or_else(|| format!("{name} must be bytes"));
    Ok(match function {
        "patch_chunk" => {
            let sha = state["SHA256"].as_str().unwrap_or(SHA256);
            io::reply(patch_chunk_with(&bytes("payload")?, sha).map(|b| json!(io::hex(&b))))
        }
        "asset_path" => io::reply(Ok(json!(asset_path_with(p["route"].as_str().ok_or("route must be a str")?, prefix)))),
        "html" => io::reply(Ok(json!(io::hex(&html_with(&bytes("payload")?, prefix))))),
        _ => return Err(format!("literal_input.{function} is not ported")),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// test_literal_input.LiteralInputTests.test_unknown_build_is_not_guessed
    #[test]
    fn unknown_build_is_not_guessed() {
        assert_eq!(patch_chunk(b"changed upstream bundle").unwrap_err().message, "Unsupported Open WebUI input build");
    }

    #[test]
    fn audited_shape_is_patched_once() {
        let source = format!("a{}b{}c{}d", REPLACEMENTS[0].0, REPLACEMENTS[1].0, REPLACEMENTS[2].0);
        let sha = pycompat::text::sha256_hex(source.as_bytes());
        let out = String::from_utf8(patch_chunk_with(source.as_bytes(), &sha).unwrap()).unwrap();
        assert!(out.starts_with(JAVASCRIPT) && out.contains(REPLACEMENTS[2].1));
        let twice = format!("{source}{}", REPLACEMENTS[0].0);
        let sha = pycompat::text::sha256_hex(twice.as_bytes());
        assert_eq!(patch_chunk_with(twice.as_bytes(), &sha).unwrap_err().message, "Unsupported Open WebUI input shape");
    }

    /// test_literal_input.LiteralInputTests.test_versioned_graph_and_only_static_routes
    #[test]
    fn versioned_graph_and_only_static_routes() {
        let changed = html(b"<script>import(\"/_app/immutable/entry/app.js\")</script>");
        assert!(String::from_utf8(changed).unwrap().contains(PREFIX));
        assert_eq!(asset_path(&format!("{PREFIX}{CHUNK}")), CHUNK);
        assert_eq!(asset_path(&format!("{PREFIX}/static/loader.js")), "/static/loader.js");
        for route in ["/api/chat/completions", "/c/a", &format!("{PREFIX}/api/config")] {
            assert_eq!(asset_path(route), route);
        }
    }
}
