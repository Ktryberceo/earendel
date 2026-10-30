//! The host's side of the cloud gate (design docs/design/cloud-models.md). The gate itself, with
//! the keys, the budget and the egress record, lives in the model engine (`earendel-engine`,
//! `cloud` module); the host only:
//!
//! - remembers, per chat, whether the person chose a cloud model for it (`cloud-chats.json`; the
//!   chat's next request then names that model; no entry means the chat's own local model);
//! - passes the app's Settings changes to the engine with the engine's admin token (the app never
//!   sees that token, the engine never sees the person's sign-in);
//! - puts the gate's state in the status bar (`GET /earendel/status` → `cloud`).
//!
//! Developer jobs never reach this path (they are dispatched before it): project files stay on the
//! Mac until per-project consent exists (design §5 rule 3).

use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::time::Duration;

pub const ROUTE: &str = "/earendel/cloud";
pub const CONFIG: &str = "/earendel/cloud/config";
pub const KEY: &str = "/earendel/cloud/key";
pub const CHAT: &str = "/earendel/cloud/chat";
pub const CHOICES_FILE: &str = "cloud-chats.json";
/// The key for the chat the native app has not created yet (its first turn has no chat id).
pub const NEW_CHAT: &str = "new";
/// The engine's admin token file (the engine makes it, see `earendel_engine::cloud::ADMIN_FILE`).
pub const ADMIN_FILE: &str = "engine-admin-key";
const MAX_CHOICES: usize = 2000;

pub fn is_route(route: &str) -> bool {
    route == ROUTE || route == CONFIG || route == KEY || route == CHAT
}

/// Earendel's support folder (`EARENDEL_SUPPORT_DIR`, as the engine reads it).
pub fn support_dir() -> PathBuf {
    match std::env::var("EARENDEL_SUPPORT_DIR") {
        Ok(d) if !d.is_empty() => PathBuf::from(d),
        _ => PathBuf::from(earendel_sandbox::workspace::home()).join("Library/Application Support/Earendel"),
    }
}

/// A chat id as Open WebUI makes them (or [`NEW_CHAT`]).
pub fn chat_id_ok(id: &str) -> bool {
    (1..=64).contains(&id.len()) && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
}

/// A cloud model name as the engine lists them.
pub fn cloud_name_ok(name: &str) -> bool {
    let Some(rest) = name.strip_prefix("cloud/") else { return false };
    let Some((provider, model)) = rest.split_once('/') else { return false };
    matches!(provider, "anthropic" | "openai")
        && (1..=80).contains(&model.len())
        && model.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_' | ':'))
}

/// Under test isolation the founder's real support folder is never read or written.
fn refused(dir: &Path) -> bool {
    crate::resident_model::io::test_isolation() && crate::resident_model::io::in_real_support(dir)
}

pub fn load_choices(dir: &Path) -> BTreeMap<String, String> {
    if refused(dir) {
        return BTreeMap::new();
    }
    let Ok(text) = std::fs::read_to_string(dir.join(CHOICES_FILE)) else { return BTreeMap::new() };
    let Ok(Value::Object(o)) = serde_json::from_str::<Value>(&text) else { return BTreeMap::new() };
    o.into_iter()
        .filter_map(|(k, v)| v.as_str().filter(|n| chat_id_ok(&k) && cloud_name_ok(n)).map(|n| (k.clone(), n.to_string())))
        .collect()
}

fn save_choices(dir: &Path, map: &BTreeMap<String, String>) -> std::io::Result<()> {
    use std::os::unix::fs::OpenOptionsExt;
    if refused(dir) {
        return Err(std::io::Error::other("test isolation: the real support folder"));
    }
    std::fs::create_dir_all(dir)?;
    let path = dir.join(CHOICES_FILE);
    let tmp = dir.join(format!(".{CHOICES_FILE}.{}.tmp", std::process::id()));
    let text = serde_json::to_string(&map.iter().map(|(k, v)| (k.clone(), json!(v))).collect::<Map<String, Value>>())?;
    {
        let mut f = std::fs::OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(&tmp)?;
        f.write_all(text.as_bytes())?;
        f.sync_all()?;
    }
    std::fs::rename(tmp, path)
}

/// The cloud model this chat request should name, if the person chose one for its chat.
pub fn choice_for<'a>(choices: &'a BTreeMap<String, String>, chat_id: &str) -> Option<&'a str> {
    let key = if chat_id.is_empty() { NEW_CHAT } else { chat_id };
    choices.get(key).map(String::as_str)
}

/// Names the chat's cloud model in `body` (an Open WebUI completion request); false when the
/// chat has no cloud choice.
pub fn choose_model(body: &mut Value, choices: &BTreeMap<String, String>) -> bool {
    let chat_id = body.get("chat_id").and_then(Value::as_str).unwrap_or("").to_string();
    let Some(model) = choice_for(choices, &chat_id).map(str::to_string) else { return false };
    if let Some(o) = body.as_object_mut() {
        o.insert("model".into(), json!(model));
        return true;
    }
    false
}

/// True when this request names a cloud model.
pub fn names_cloud(body: &Value) -> bool {
    body.get("model").and_then(Value::as_str).is_some_and(|m| m.starts_with("cloud/"))
}

fn admin_token(dir: &Path) -> Option<String> {
    if refused(dir) {
        return None;
    }
    let text = std::fs::read_to_string(dir.join(ADMIN_FILE)).ok()?;
    let t = text.trim();
    (t.len() == 64 && t.chars().all(|c| c.is_ascii_hexdigit())).then(|| t.to_string())
}

/// The model engine's port (`OLLAMA_URL`), unless test isolation keeps the live one closed.
fn engine_port() -> Option<u16> {
    let port = earendel_job::job_runner::Endpoint::parse(&crate::chat_agent::ollama_url()).ok()?.port;
    (!crate::resident_model::io::refuse_live_ollama(port)).then_some(port)
}

/// One request to the engine on loopback: (status, JSON body).
pub fn engine_call(port: u16, method: &str, path: &str, body: Option<&Value>, admin: Option<&str>) -> Option<(u16, Value)> {
    let mut s = TcpStream::connect_timeout(&([127, 0, 0, 1], port).into(), Duration::from_secs(2)).ok()?;
    s.set_read_timeout(Some(Duration::from_secs(10))).ok()?;
    let payload = body.map(Value::to_string).unwrap_or_default();
    let mut head = format!("{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: {}\r\n", payload.len());
    if let Some(token) = admin {
        head.push_str(&format!("X-Earendel-Admin: {token}\r\n"));
    }
    head.push_str("\r\n");
    s.write_all(head.as_bytes()).ok()?;
    s.write_all(payload.as_bytes()).ok()?;
    let mut raw = vec![];
    s.take(4 << 20).read_to_end(&mut raw).ok()?;
    let split = raw.windows(4).position(|w| w == b"\r\n\r\n")?;
    let head = String::from_utf8_lossy(&raw[..split]).to_ascii_lowercase();
    let status: u16 = head.split_whitespace().nth(1)?.parse().ok()?;
    let mut rest = raw[split + 4..].to_vec();
    if head.contains("transfer-encoding: chunked") {
        let mut out = vec![];
        let mut i = 0;
        while let Some(end) = rest.get(i..).and_then(|r| r.windows(2).position(|w| w == b"\r\n")).map(|p| p + i) {
            let size = usize::from_str_radix(std::str::from_utf8(&rest[i..end]).ok()?.trim(), 16).ok()?;
            if size == 0 || end + 2 + size > rest.len() {
                break;
            }
            out.extend_from_slice(&rest[end + 2..end + 2 + size]);
            i = end + 2 + size + 2;
        }
        rest = out;
    }
    Some((status, serde_json::from_slice(&rest).unwrap_or(Value::Null)))
}

/// The gate's state for the status bar, with the chats' choices; `None` when the engine has no
/// gate (Ollama) or does not answer.
pub fn bar_state() -> Option<Value> {
    let (status, mut v) = engine_call(engine_port()?, "GET", ROUTE, None, None)?;
    if status != 200 || !v.is_object() || v.get("providers").is_none() {
        return None;
    }
    v["chats"] = json!(load_choices(&support_dir()));
    Some(v)
}

/// `/earendel/cloud…` for the signed-in person (the caller checked the sign-in):
/// `GET /earendel/cloud`, `POST /earendel/cloud/config`, `POST /earendel/cloud/key`,
/// `GET|POST /earendel/cloud/chat`.
pub fn answer(method: &str, route: &str, body: &[u8]) -> (i64, Value) {
    answer_in(&support_dir(), engine_port(), method, route, body)
}

/// [`answer`] with the support folder and engine port given (tests pass scratch ones).
pub fn answer_in(dir: &Path, port: Option<u16>, method: &str, route: &str, body: &[u8]) -> (i64, Value) {
    let parsed: Value = if body.is_empty() { json!({}) } else { serde_json::from_slice(body).unwrap_or(Value::Null) };
    if method == "POST" && !parsed.is_object() {
        return (400, json!({"reason": "invalid_json"}));
    }
    match (method, route) {
        ("GET", CHAT) => (200, json!({"chats": load_choices(dir)})),
        ("POST", CHAT) => {
            let id = parsed["chat_id"].as_str().unwrap_or("");
            if !chat_id_ok(id) {
                return (400, json!({"reason": "invalid_chat_id"}));
            }
            let mut choices = load_choices(dir);
            match &parsed["model"] {
                Value::Null => {
                    choices.remove(id);
                }
                Value::String(m) if cloud_name_ok(m) => {
                    if !choices.contains_key(id) && choices.len() >= MAX_CHOICES {
                        return (400, json!({"reason": "too_many_chats"}));
                    }
                    choices.insert(id.to_string(), m.clone());
                }
                _ => return (400, json!({"reason": "invalid_model"})),
            }
            // The app's new chat got its id: its choice moves there.
            if id != NEW_CHAT && parsed["from_new"] == json!(true) {
                choices.remove(NEW_CHAT);
            }
            match save_choices(dir, &choices) {
                Ok(()) => (200, json!({"chats": choices})),
                Err(e) => (500, json!({"reason": "not_saved", "detail": e.to_string()})),
            }
        }
        ("GET", ROUTE) | ("POST", CONFIG) | ("POST", KEY) => {
            let Some(port) = port else { return (404, json!({"reason": "engine_unavailable"})) };
            let admin = if method == "POST" {
                match admin_token(dir) {
                    Some(t) => Some(t),
                    None => return (503, json!({"reason": "engine_admin_token_missing"})),
                }
            } else {
                None
            };
            match engine_call(port, method, route, (method == "POST").then_some(&parsed), admin.as_deref()) {
                Some((status, mut v)) => {
                    if status == 200 && v.is_object() {
                        v["chats"] = json!(load_choices(dir));
                    }
                    (status as i64, v)
                }
                None => (502, json!({"reason": "engine_unavailable"})),
            }
        }
        _ => (404, json!({})),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("earendel-cloud-gate-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn a_chat_names_its_cloud_model_only_when_chosen() {
        let mut choices = BTreeMap::new();
        choices.insert("abc-1".to_string(), "cloud/anthropic/claude-sonnet-5-5".to_string());
        choices.insert(NEW_CHAT.to_string(), "cloud/openai/gpt-x".to_string());
        let mut chosen = json!({"chat_id": "abc-1", "model": "qwen3.5:9b"});
        assert!(choose_model(&mut chosen, &choices));
        assert_eq!(chosen["model"], "cloud/anthropic/claude-sonnet-5-5");
        let mut other = json!({"chat_id": "zzz", "model": "qwen3.5:9b"});
        assert!(!choose_model(&mut other, &choices));
        assert_eq!(other["model"], "qwen3.5:9b", "no choice: the local model stays");
        let mut first = json!({"model": "qwen3.5:9b"});
        assert!(choose_model(&mut first, &choices), "the app's new chat");
        assert_eq!(first["model"], "cloud/openai/gpt-x");
        assert!(names_cloud(&first) && !names_cloud(&other));
    }

    #[test]
    fn choices_are_saved_private_validated_and_moved_from_the_new_chat() {
        let dir = scratch("choices");
        let post = |b: Value| answer_in(&dir, None, "POST", CHAT, b.to_string().as_bytes());
        assert_eq!(post(json!({"chat_id": "new", "model": "cloud/anthropic/claude-opus-5-5"})).0, 200);
        let (code, v) = post(json!({"chat_id": "c-42", "model": "cloud/anthropic/claude-opus-5-5", "from_new": true}));
        assert_eq!(code, 200);
        assert_eq!(v["chats"], json!({"c-42": "cloud/anthropic/claude-opus-5-5"}));
        assert_eq!(post(json!({"chat_id": "c-42", "model": "qwen3.5:9b"})).0, 400, "only cloud names");
        assert_eq!(post(json!({"chat_id": "../x", "model": "cloud/anthropic/m"})).0, 400);
        assert_eq!(post(json!({"chat_id": "c-42", "model": "cloud/mistral/m"})).0, 400, "known providers only");
        let (_, v) = post(json!({"chat_id": "c-42", "model": null}));
        assert_eq!(v["chats"], json!({}), "back to local");
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(std::fs::metadata(dir.join(CHOICES_FILE)).unwrap().permissions().mode() & 0o777, 0o600);
    }

    #[test]
    fn settings_need_the_engine_and_its_token() {
        let dir = scratch("settings");
        assert_eq!(answer_in(&dir, None, "GET", ROUTE, b"").0, 404);
        // An engine that answers 200 and records the admin header it got.
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let seen = std::sync::Arc::new(std::sync::Mutex::new(String::new()));
        let log = seen.clone();
        std::thread::spawn(move || {
            for stream in listener.incoming().take(2) {
                let mut stream = stream.unwrap();
                let mut buf = [0u8; 8192];
                let n = stream.read(&mut buf).unwrap();
                *log.lock().unwrap() = String::from_utf8_lossy(&buf[..n]).to_string();
                let body = r#"{"enabled":true,"providers":{}}"#;
                write!(stream, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}", body.len()).unwrap();
            }
        });
        let (code, _) = answer_in(&dir, Some(port), "POST", CONFIG, br#"{"enabled": true}"#);
        assert_eq!(code, 503, "no admin token yet: nothing is sent");
        let token = "ab".repeat(32);
        std::fs::write(dir.join(ADMIN_FILE), format!("{token}\n")).unwrap();
        let (code, v) = answer_in(&dir, Some(port), "POST", CONFIG, br#"{"enabled": true}"#);
        assert_eq!(code, 200, "{v}");
        assert_eq!(v["chats"], json!({}));
        let sent = seen.lock().unwrap().clone();
        assert!(sent.starts_with("POST /earendel/cloud/config "), "{sent}");
        assert!(sent.contains(&format!("X-Earendel-Admin: {token}")));
        let (code, _) = answer_in(&dir, Some(port), "GET", ROUTE, b"");
        assert_eq!(code, 200);
        assert!(!seen.lock().unwrap().contains("X-Earendel-Admin"), "reads carry no token");
    }
}
