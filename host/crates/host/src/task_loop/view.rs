//! What a saved reply shows, and the request facts the module reads: pure functions.
//!
//! Messages and bodies are JSON as Open WebUI and the native client send them; Python's
//! `dict.get`, truthiness and iteration rules are kept (`earendel_core::py`).

use super::{web, Fail, Res, COMPLETIONS, WINDOW_HEADER};
use earendel_core::developer_context::pyobj;
use earendel_core::py::{get, truthy};
use pycompat::json::Dumps;
use pycompat::text;
use serde_json::{json, Map, Value};

/// Request or response headers: lowercased names, in first-seen order, later values win.
pub type Headers = Map<String, Value>;

// ---------------------------------------------------------------------------------------------
// JSON as Python reads and writes it

fn fail_of(error: pyobj::PyErr) -> Fail {
    let kind: &'static str = match error.kind {
        "JSONDecodeError" => "JSONDecodeError",
        "UnicodeDecodeError" => "UnicodeDecodeError",
        "ValueError" => "ValueError",
        "RecursionError" => "RecursionError",
        "TypeError" => "TypeError",
        _ => "ValueError",
    };
    Fail::new(kind, error.msg)
}

/// `json.loads(raw.decode("utf-8"))`.
pub fn loads_utf8(raw: &[u8]) -> Res<Value> {
    let text = std::str::from_utf8(raw).map_err(|e| Fail::new("UnicodeDecodeError", e.to_string()))?;
    let units: Vec<u32> = text.chars().map(|c| c as u32).collect();
    pyobj::loads_units(&units, &pyobj::Loads::default()).map_err(fail_of)
}

/// `json.loads(raw)` for `bytes` (encoding detection, `surrogatepass`).
pub fn loads_bytes(raw: &[u8]) -> Res<Value> {
    pyobj::loads_bytes(raw, &pyobj::Loads::default()).map_err(fail_of)
}

/// Python's `json.dumps` with tagged values (NaN, infinities, lone surrogates) written as
/// Python writes them. `ensure_ascii=False` with a lone surrogate fails at `.encode()`.
pub fn dumps_with(value: &Value, ensure_ascii: bool, sort_keys: bool) -> Res<String> {
    if !pyobj::has_wrapped(value) {
        return Ok(Dumps::default().ascii(ensure_ascii).sorted(sort_keys).dumps(value));
    }
    let mut out = String::new();
    write_tagged(&mut out, value, ensure_ascii, sort_keys)?;
    Ok(out)
}

fn write_tagged(out: &mut String, value: &Value, ensure_ascii: bool, sort_keys: bool) -> Res<()> {
    match pyobj::kind(value) {
        Some("float") => {
            out.push_str(match value["repr"].as_str().unwrap_or("nan") {
                "inf" => "Infinity",
                "-inf" => "-Infinity",
                _ => "NaN",
            });
            return Ok(());
        }
        Some("str") => {
            let units = pyobj::py_str(value).map(|s| s.units()).unwrap_or_default();
            if !ensure_ascii {
                return Err(Fail::new("UnicodeEncodeError", "'utf-8' codec can't encode character: surrogates not allowed"));
            }
            out.push('"');
            for u in units {
                match char::from_u32(u) {
                    Some(c) => {
                        let mut one = String::new();
                        pycompat::json::write_str(&mut one, &c.to_string(), true);
                        out.push_str(&one[1..one.len() - 1]);
                    }
                    None => out.push_str(&format!("\\u{u:04x}")),
                }
            }
            out.push('"');
            return Ok(());
        }
        Some(other) if other != "dict" => return Err(Fail::type_error(format!("Object of type {other} is not JSON serializable"))),
        _ => {}
    }
    match value {
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                write_tagged(out, item, ensure_ascii, sort_keys)?;
            }
            out.push(']');
        }
        Value::Object(map) => {
            out.push('{');
            let mut keys: Vec<&String> = map.keys().collect();
            if sort_keys {
                keys.sort();
            }
            for (i, key) in keys.into_iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                pycompat::json::write_str(out, key, ensure_ascii);
                out.push_str(": ");
                write_tagged(out, &map[key], ensure_ascii, sort_keys)?;
            }
            out.push('}');
        }
        other => out.push_str(&Dumps::default().ascii(ensure_ascii).dumps(other)),
    }
    Ok(())
}

/// `json.dumps(value).encode()`.
pub fn dumps(value: &Value) -> Vec<u8> {
    dumps_with(value, true, false).unwrap_or_default().into_bytes()
}

/// `json.dumps(value, ensure_ascii=False).encode("utf-8")`.
pub fn dumps_utf8(value: &Value) -> Res<Vec<u8>> {
    dumps_with(value, false, false).map(String::into_bytes)
}

/// Python's iteration of `value or []` for the containers a message holds: a list's items, a
/// string's characters, a dict's keys; a truthy number is not iterable (TypeError).
pub fn items(value: &Value) -> Res<Vec<Value>> {
    if !truthy(value) {
        return Ok(Vec::new());
    }
    match value {
        Value::Array(a) => Ok(a.clone()),
        Value::String(s) => Ok(s.chars().map(|c| Value::String(c.to_string())).collect()),
        Value::Object(m) if pyobj::kind(value).is_none() => Ok(m.keys().map(|k| Value::String(k.clone())).collect()),
        other => Err(Fail::type_error(format!("'{}' object is not iterable", pyobj::type_name(other)))),
    }
}

/// `isinstance(v, dict)`.
pub fn is_dict(v: &Value) -> bool {
    pyobj::is_dict(v)
}

// ---------------------------------------------------------------------------------------------
// The visible reply

/// `visible(text)`: the shown prose on one line, and whether a reasoning block was cut.
pub fn visible(text: &Value) -> (String, bool) {
    let (shown, closed) = shown_text(text);
    let one = pycompat::pyre!(r"\s+").sub(" ", &shown, 0);
    (text::strip(&one).to_string(), closed)
}

/// The visible part of a streamed reply with its line breaks; reasoning blocks removed.
pub fn shown_text(text: &Value) -> (String, bool) {
    let Some(text) = text.as_str().filter(|t| !t.is_empty()) else { return (String::new(), false) };
    let work = pycompat::pyre!(r"<think>.*?</think>", pycompat::re::I | pycompat::re::S).sub(" ", text, 0);
    let mut work = pycompat::pyre!(r"<details\b[^>]*>.*?</details>", pycompat::re::I | pycompat::re::S).sub(" ", &work, 0);
    let mut closed = false;
    let mut lowered = text::lower(&work);
    for mark in ["<think>", "<details"] {
        if let Some(byte) = lowered.rfind(mark) {
            // The index is taken on the lowered text and applied to the original (code points).
            let index = lowered[..byte].chars().count();
            work = work.chars().take(index).collect();
            lowered = text::lower(&work);
            closed = true;
        }
    }
    (text::strip(&work).to_string(), closed)
}

/// `(prose, closed, shown)` of a message: the longest visible chunk.
pub fn visible_of(message: &Value) -> Res<(String, bool, String)> {
    let mut chunks: Vec<Value> = Vec::new();
    let content = get(message, "content");
    if content.is_string() {
        chunks.push(content.clone());
    }
    for item in items(get(message, "output"))? {
        if !is_dict(&item) || get(&item, "type").as_str() != Some("message") {
            continue;
        }
        for part in items(get(&item, "content"))? {
            if is_dict(&part) && matches!(get(&part, "type").as_str(), Some("output_text" | "text")) {
                let t = get(&part, "text");
                chunks.push(if truthy(t) { t.clone() } else { json!("") });
            }
        }
    }
    let (mut best, mut shown) = (String::new(), String::new());
    let mut closed = false;
    for chunk in &chunks {
        let (prose, inside) = visible(chunk);
        if inside {
            closed = true;
        }
        if text::len(&prose) > text::len(&best) {
            shown = shown_text(chunk).0;
            best = prose;
        }
    }
    Ok((best, closed, shown))
}

pub fn prose_of(message: &Value) -> Res<(String, bool)> {
    visible_of(message).map(|(p, c, _)| (p, c))
}

/// What the person sees of the reply, formatting kept, to publish when it must be cut.
pub fn shown_of(message: &Value) -> Res<String> {
    visible_of(message).map(|(_, _, s)| s)
}

fn unhashable(v: &Value) -> Res<()> {
    if matches!(v, Value::Array(_)) || is_dict(v) {
        return Err(Fail::type_error(format!("unhashable type: '{}'", pyobj::type_name(v))));
    }
    Ok(())
}

fn py_eq(a: &Value, b: &Value) -> bool {
    crate::resident_model::py_eq(a, b)
}

/// `(ran, pending, verified)` tool names: a call is finished only by its completed/failed output.
pub fn tool_state(message: &Value) -> Res<(Vec<Value>, Vec<Value>, Vec<Value>)> {
    let output: Vec<Value> = items(get(message, "output"))?.into_iter().filter(is_dict).collect();
    let mut finished: Vec<(Value, Value)> = Vec::new();
    for item in &output {
        if get(item, "type").as_str() != Some("function_call_output") || !truthy(get(item, "call_id")) {
            continue;
        }
        if matches!(get(item, "status").as_str(), Some("completed" | "failed")) {
            let call = get(item, "call_id");
            unhashable(call)?;
            match finished.iter_mut().find(|(k, _)| py_eq(k, call)) {
                Some(slot) => slot.1 = get(item, "status").clone(),
                None => finished.push((call.clone(), get(item, "status").clone())),
            }
        }
    }
    let name_of = |item: &Value| {
        let n = get(item, "name");
        if truthy(n) { n.clone() } else { json!("tool") }
    };
    let mut pending = Vec::new();
    let mut ran = Vec::new();
    for item in &output {
        if get(item, "type").as_str() != Some("function_call") {
            continue;
        }
        let name = name_of(item);
        ran.push(name.clone());
        let call = get(item, "call_id");
        let in_progress = get(item, "status").as_str() == Some("in_progress");
        if !in_progress {
            unhashable(call)?;
        }
        if in_progress || !finished.iter().any(|(k, _)| py_eq(k, call)) {
            pending.push(name);
        }
    }
    let mut verified = Vec::new();
    for item in &output {
        if get(item, "type").as_str() != Some("function_call") {
            continue;
        }
        let call = get(item, "call_id");
        unhashable(call)?;
        if finished.iter().find(|(k, _)| py_eq(k, call)).map(|(_, v)| v.as_str() == Some("completed")).unwrap_or(false) {
            verified.push(name_of(item));
        }
    }
    Ok((ran, pending, verified))
}

/// The reasoning a saved reply holds: Open WebUI's `reasoning` output items and the
/// `<details type="reasoning">` blocks of its content, joined. Kept for a failed turn's log.
pub fn reasoning_text(message: &Value) -> String {
    fn strings(value: &Value, out: &mut Vec<String>) {
        match value {
            Value::String(s) if !s.trim().is_empty() => out.push(s.clone()),
            Value::Array(items) => items.iter().for_each(|v| strings(v, out)),
            Value::Object(map) => {
                for (key, v) in map {
                    if key != "type" && key != "id" && key != "status" {
                        strings(v, out);
                    }
                }
            }
            _ => {}
        }
    }
    let mut parts = Vec::new();
    if let Ok(output) = items(get(message, "output")) {
        for item in output.iter().filter(|i| get(i, "type").as_str() == Some("reasoning")) {
            strings(item, &mut parts);
        }
    }
    if let Some(content) = get(message, "content").as_str() {
        let mut rest = content;
        while let Some(start) = rest.find("<details type=\"reasoning\"") {
            let after = &rest[start..];
            let Some(open_end) = after.find('>') else { break };
            let body = &after[open_end + 1..];
            let end = body.find("</details>").unwrap_or(body.len());
            let block = &body[..end];
            let block = match (block.find("<summary>"), block.find("</summary>")) {
                (Some(a), Some(b)) if b > a => format!("{}{}", &block[..a], &block[b + "</summary>".len()..]),
                _ => block.to_string(),
            };
            parts.push(block.trim().to_string());
            rest = &body[end..];
        }
    }
    parts.join("\n\n")
}

pub fn thought_only(message: &Value, prose: &str) -> Res<bool> {
    if !prose.is_empty() {
        return Ok(false);
    }
    let content = get(message, "content");
    if let Some(c) = content.as_str() {
        let lowered = text::lower(c);
        if lowered.contains("<think") || lowered.contains("<details") {
            return Ok(true);
        }
    } else if truthy(content) && !content.is_string() {
        // `content or ""` is not a str: `isinstance` fails, fall through.
    }
    Ok(items(get(message, "output"))?.iter().any(|item| is_dict(item) && get(item, "type").as_str() == Some("reasoning")))
}

/// Technical end is structured. A sentence is not proof a tool succeeded.
pub fn assess(message: &Value) -> Res<Value> {
    let empty = json!({});
    let message = if truthy(message) { message } else { &empty };
    let (prose, closed) = prose_of(message)?;
    let visible_answer = !prose.is_empty();
    let (ran, pending, verified) = tool_state(message)?;
    let reason = if !pending.is_empty() {
        "strumento".to_string()
    } else if !ran.is_empty() && !visible_answer {
        match ran.last() {
            Some(Value::String(name)) => format!("dopo {name}"),
            Some(other) => {
                return Err(Fail::type_error(format!("can only concatenate str (not \"{}\") to str", pyobj::type_name(other))))
            }
            None => unreachable!(),
        }
    } else if !visible_answer && (closed || thought_only(message, &prose)?) {
        "pensiero".to_string()
    } else if !visible_answer {
        "vuota".to_string()
    } else {
        "risposta".to_string()
    };
    let finished = visible_answer && pending.is_empty();
    Ok(json!({
        "visible": visible_answer,
        "pending": pending,
        "tools": ran,
        "verified": verified,
        "reason": reason,
        "finished": finished,
    }))
}

pub fn empty_view() -> Value {
    json!({"visible": false, "pending": [], "tools": [], "verified": [], "reason": "attesa"})
}

pub fn messages_of(payload: &Value) -> Value {
    if !is_dict(payload) {
        return json!({});
    }
    let chat = get(payload, "chat");
    if is_dict(chat) {
        let history = get(chat, "history");
        let history = if truthy(history) { history.clone() } else { json!({}) };
        if is_dict(&history) {
            let m = get(&history, "messages");
            return if truthy(m) { m.clone() } else { json!({}) };
        }
    }
    let history = get(payload, "history");
    if is_dict(history) {
        let m = get(history, "messages");
        return if truthy(m) { m.clone() } else { json!({}) };
    }
    json!({})
}

/// `messages.get(key)` for whatever `messages_of` returned (a non-dict has no `.get`).
pub fn messages_get(messages: &Value, key: &str) -> Res<Value> {
    if is_dict(messages) {
        return Ok(get(messages, key).clone());
    }
    Err(Fail::new("AttributeError", format!("'{}' object has no attribute 'get'", pyobj::type_name(messages))))
}

/// A comparable picture of a saved reply (content, done, error, output items).
pub fn snapshot(message: &Value) -> Res<String> {
    let sorted = |v: &Value| dumps_with(v, true, true);
    let output = get(message, "output");
    let output = if truthy(output) { output.clone() } else { json!([]) };
    let mut items_out = Vec::new();
    if let Value::Array(list) = &output {
        for item in list {
            if !is_dict(item) {
                items_out.push(json!(["raw", pyobj::repr(item)]));
                continue;
            }
            items_out.push(json!([
                get(item, "type"),
                get(item, "call_id"),
                get(item, "name"),
                get(item, "status"),
                get(item, "done"),
                sorted(get(item, "output"))?,
                sorted(get(item, "content"))?,
            ]));
        }
    }
    let content = get(message, "content");
    let content = if truthy(content) { content.clone() } else { json!("") };
    sorted(&json!([content, get(message, "done"), sorted(get(message, "error"))?, items_out]))
}

// ---------------------------------------------------------------------------------------------
// Request facts

/// The header lines of a head (ISO-8859-1 text): names stripped and lowercased.
pub fn header_map(head: &str) -> Headers {
    let mut found = Map::new();
    for line in head.split("\r\n").skip(1) {
        let Some((name, value)) = line.split_once(':') else { continue };
        found.insert(text::lower(text::strip(name)), Value::String(text::strip(value).to_string()));
    }
    found
}

/// `(METHOD, path)` of the request line; an absolute-form target keeps only its path.
pub fn request_target(head: &str) -> Res<(String, String)> {
    let first = head.split("\r\n").next().unwrap_or("");
    let parts: Vec<&str> = first.split(' ').collect();
    if parts.len() < 2 {
        return Ok(("GET".into(), "/".into()));
    }
    let mut path = parts[1].to_string();
    if path.starts_with("http://") || path.starts_with("https://") {
        let p = web::urlparse(&path)?.path;
        path = if p.is_empty() { "/".into() } else { p };
    }
    Ok((text::upper(parts[0]), path))
}

pub fn header<'a>(headers: &'a Headers, name: &str) -> &'a str {
    headers.get(name).and_then(Value::as_str).unwrap_or("")
}

pub fn content_length(headers: &Headers) -> i128 {
    match headers.get("content-length").and_then(Value::as_str) {
        Some(v) => web::py_int(v, 10).unwrap_or(0),
        None => 0,
    }
}

pub fn is_upgrade(headers: &Headers) -> bool {
    text::lower(header(headers, "connection")).contains("upgrade") || text::lower(header(headers, "upgrade")) == "websocket"
}

pub fn completion_path(path: &str) -> Res<bool> {
    Ok(COMPLETIONS.contains(&web::path_of(path)?.as_str()))
}

/// True when a request comes from a page served elsewhere: its `Origin` is not this host's own
/// address (the chat's page sends this host's), or the browser says it crossed sites. Chat turns
/// are taken only from the chat's own page and the native app, which sends neither header.
pub fn from_another_page(headers: &Headers) -> bool {
    let fetch_site = text::lower(header(headers, "sec-fetch-site"));
    if fetch_site == "same-site" || fetch_site == "cross-site" {
        return true;
    }
    let origin = text::lower(header(headers, "origin"));
    if origin.is_empty() {
        return false;
    }
    let host = text::lower(header(headers, "host"));
    origin.strip_prefix("http://").map_or(true, |authority| host.is_empty() || authority.trim_end_matches('/') != host)
}

#[cfg(test)]
mod page_tests {
    use super::*;

    fn headers(pairs: &[(&str, &str)]) -> Headers {
        pairs.iter().map(|(k, v)| (k.to_string(), serde_json::json!(v))).collect()
    }

    /// The chat's own page and the native app may send chat turns; a preview on another port, a
    /// sandboxed frame (`null`) or a page another site serves may not.
    #[test]
    fn only_the_chats_own_page_and_the_app_send_chat_turns() {
        let host = ("host", "127.0.0.1:47321");
        assert!(!from_another_page(&headers(&[host])), "the native app");
        assert!(!from_another_page(&headers(&[host, ("origin", "http://127.0.0.1:47321"), ("sec-fetch-site", "same-origin")])), "the chat's page");
        for origin in ["http://127.0.0.1:5173", "http://localhost:47321", "null", "https://example.com", "http://127.0.0.1:47322"] {
            assert!(from_another_page(&headers(&[host, ("origin", origin)])), "{origin}");
        }
        assert!(from_another_page(&headers(&[host, ("sec-fetch-site", "same-site")])), "a preview's form post");
        assert!(from_another_page(&headers(&[host, ("sec-fetch-site", "cross-site")])));
    }
}

/// The name the chat without Docker shows: Open WebUI's license asks that its name stay visible.
pub const NATIVE_NAME: &str = "Earendel · Open WebUI";

/// `/api/config` as shown: [`NATIVE_NAME`] when this host runs the chat (`chat_server`), else
/// "earendel" as the Docker path always did.
pub fn shown_name_for(payload: &[u8], native: bool) -> Vec<u8> {
    if !native {
        return shown_name(payload);
    }
    let Ok(mut data) = loads_utf8(payload) else { return payload.to_vec() };
    if is_dict(&data) && get(&data, "name").is_string() {
        data["name"] = json!(NATIVE_NAME);
        return dumps(&data);
    }
    payload.to_vec()
}

/// The page title, the same choice as [`shown_name_for`].
pub fn shown_title(payload: &[u8], native: bool) -> Vec<u8> {
    let title = if native { format!("<title>{NATIVE_NAME}</title>") } else { "<title>earendel</title>".into() };
    super::handle::replace_all(payload, b"<title>Open WebUI</title>", title.as_bytes())
}

/// `/api/config`: the chat is shown as "earendel".
pub fn shown_name(payload: &[u8]) -> Vec<u8> {
    let Ok(mut data) = loads_utf8(payload) else { return payload.to_vec() };
    if is_dict(&data) && get(&data, "name").is_string() {
        data["name"] = json!("earendel");
        return dumps(&data);
    }
    payload.to_vec()
}

/// `auth_from(headers)`: only the credentials.
pub fn auth_from(headers: &Headers) -> Headers {
    headers.iter().filter(|(k, _)| matches!(k.as_str(), "authorization" | "cookie")).map(|(k, v)| (k.clone(), v.clone())).collect()
}

/// Open WebUI dispatches each reply to its own model from message_ids, including in a
/// single-model chat. Keep its saved placeholder and the actual inference on the chosen model.
pub(crate) fn set_completion_model(body: &mut Value, selected: &str) {
    let previous = body["model"].take();
    body["model"] = json!(selected);
    let Some(ids) = body.get_mut("message_ids") else { return };
    // The pinned WebUI also accepts an older model-to-message map. Normalize it to rows
    // so two columns choosing the same model can retain their distinct message IDs.
    if let Some(legacy) = ids.as_object() {
        *ids = Value::Array(legacy.iter().map(|(model, id)| json!({"model_id":model,"message_id":id})).collect());
    }
    if let Some(rows) = ids.as_array_mut() {
        let single = rows.len() == 1;
        for row in rows.iter_mut().filter(|row| row["model_id"].is_string()) {
            if single || row["model_id"] == previous {
                row["model_id"] = json!(selected);
            }
        }
    }
}

/// `(message_id, chat_id, body)`; `body` is `None` when the request is not a JSON object.
pub fn ids_of(raw: &[u8]) -> (String, String, Option<Value>) {
    let Ok(body) = loads_utf8(raw) else { return (String::new(), String::new(), None) };
    if !is_dict(&body) {
        return (String::new(), String::new(), None);
    }
    let first = get(&body, "assistant_message_id");
    let message = if truthy(first) { first } else { get(&body, "id") };
    let message_id = message.as_str().filter(|_| truthy(message)).unwrap_or("").to_string();
    let chat = get(&body, "chat_id");
    let chat_id = chat.as_str().filter(|_| truthy(chat)).unwrap_or("").to_string();
    (message_id, chat_id, Some(body))
}

/// `ids_of` reading `raw` that could also be a non-object (the Python returns `None` for it).
pub fn window_of(headers: &Headers) -> String {
    header(headers, WINDOW_HEADER).to_string()
}

/// Which upstream stop this is: `("task", id)` or `("chat", id)`.
pub fn stop_target(method: &str, path: &str) -> Res<Option<(&'static str, String)>> {
    if method != "POST" {
        return Ok(None);
    }
    let parsed = web::path_of(path)?;
    if parsed.starts_with("/api/tasks/stop/") {
        let task_id = web::unquote(parsed.rsplit('/').next().unwrap_or(""));
        return Ok(if task_id.is_empty() { None } else { Some(("task", task_id)) });
    }
    let marker = "/api/tasks/chat/";
    if parsed.starts_with(marker) && parsed.ends_with("/stop") {
        // parsed[len(marker):-len("/stop")]: overlapping ends give an empty slice.
        let start = marker.len();
        let end = parsed.len() - "/stop".len();
        let middle = if end > start { &parsed[start..end] } else { "" };
        let chat_id = web::unquote(middle);
        return Ok(if chat_id.is_empty() { None } else { Some(("chat", chat_id)) });
    }
    Ok(None)
}

/// Keep the identifiers Open WebUI uses to reload tool results.
pub fn continuation_body(body: &Value, chat_id: &str, message_id: &str) -> Value {
    let mut follow = body.as_object().cloned().unwrap_or_default();
    follow.insert("chat_id".into(), json!(chat_id));
    follow.insert("assistant_message_id".into(), json!(message_id));
    if !follow.get("id").is_some_and(truthy) {
        follow.insert("id".into(), json!(message_id));
    }
    Value::Object(follow)
}

/// Counts attached images. Does not keep their bytes.
pub fn image_facts(raw: &[u8]) -> (i64, i64) {
    let Ok(body) = loads_utf8(raw) else { return (0, 0) };
    if !is_dict(&body) {
        return (0, 0);
    }
    let mut count = 0;
    let mut size = 0;
    for message in items(get(&body, "messages")).unwrap_or_default() {
        if !is_dict(&message) {
            continue;
        }
        if let Value::Array(content) = get(&message, "content") {
            for item in content {
                if !is_dict(item) || !matches!(get(item, "type").as_str(), Some("image_url" | "input_image")) {
                    continue;
                }
                let image = get(item, "image_url");
                let url = if is_dict(image) { get(image, "url").clone() } else if image.is_string() { image.clone() } else { json!("") };
                count += 1;
                size += url.as_str().map(text::len).unwrap_or(0) as i64;
            }
        }
        for file in items(get(&message, "files")).unwrap_or_default() {
            if !is_dict(&file) {
                continue;
            }
            let content_type = get(&file, "content_type");
            let ct = if truthy(content_type) { py_str(content_type) } else { String::new() };
            if get(&file, "type").as_str() == Some("image") || ct.starts_with("image/") {
                count += 1;
                let url = get(&file, "url");
                size += if truthy(url) { text::len(&py_str(url)) } else { 0 } as i64;
            }
        }
    }
    (count, size)
}

/// `str(value)`.
pub fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        other => pyobj::str_units(other).iter().map(|&u| char::from_u32(u).unwrap_or('\u{fffd}')).collect(),
    }
}

/// A step event: only fixed enums and counts reach the store.
pub fn step_line(step: i64, action: &str) -> Value {
    if matches!(action, "TimeoutError" | "CancelledError" | "errore" | "stop-failed") || action.ends_with("Error") {
        return json!({"event": "error", "step": step, "error": if action == "TimeoutError" { "timeout" } else { "upstream" }});
    }
    json!({"event": "step", "step": step})
}
