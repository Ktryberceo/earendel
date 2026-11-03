//! Reading an attached document while the person types the question (2026-11-02; the engine's side
//! is `earendel_engine::prewarm`).
//!
//! Live final27o/p: the first question on a 118.5 KB text waited 88 s for its first word, 75 s of
//! them reading 28,840 tokens. Between the upload and the question the person types for 10-30 s.
//! When the proxy sees an upload (`POST /api/v1/files/`), this waits for Open WebUI to finish
//! extracting it, then sends Open WebUI the request the question will become: the person's last
//! chat settings (model, tools, features, their own system message), the file, and [`MARK`] for the
//! question. Open WebUI's pipeline builds the prompt as it will for the question (the context filter,
//! the document in the system message, the tools), and the engine reads its start into the slot
//! without writing anything. A text that will not go whole (over 160 KB: it is searched) or is short
//! is left alone. Removing the file, a newer upload or closing the window cancels it.

use super::state::Host;
use super::view::{auth_from, Headers};
use earendel_core::py::get;
use serde_json::{json, Map, Value};
use std::sync::{Arc, Mutex};

/// The question of a prewarm (the engine recognises it): invisible characters around a fixed word.
pub const MARK: &str = "\u{2063}earendel-prewarm\u{2063}";

/// Shorter texts are read in seconds; longer ones are searched, not sent whole
/// (`scripts/context_budget.py` `WHOLE_FILE_CHARS`), so their prompt is not known before the question.
pub const MIN_CHARS: usize = 8_000;
pub const MAX_CHARS: usize = 160_000;

/// How long an upload may stay in Open WebUI's processing before it is given up.
const PROCESSING_LIMIT_S: f64 = 180.0;
/// The prewarm waits behind running answers and jobs in the engine; then reads at ≈400 tok/s.
const PREWARM_TIMEOUT_S: f64 = 900.0;

/// Keys of a chat request that belong to one turn, not to the person's settings.
const PER_TURN: [&str; 12] = ["messages", "files", "chat_id", "id", "parent_id", "session_id", "user_message", "background_tasks",
    "stream", "assistant_message_id", "parent_message", "model_item"];

/// The parts of a chat request that shape its prompt's start: the model, tools, features and the
/// person's own system messages (the frontend sends them first). `None` for a cloud model: nothing
/// to read on the Mac.
pub fn settings_of(body: &Value) -> Option<Value> {
    let map = body.as_object()?;
    let model = map.get("model")?.as_str()?;
    if model.is_empty() || model.starts_with("cloud/") {
        return None;
    }
    let mut out: Map<String, Value> = map.iter().filter(|(k, _)| !PER_TURN.contains(&k.as_str()) && !k.starts_with("earendel")).map(|(k, v)| (k.clone(), v.clone())).collect();
    let system: Vec<Value> = get(body, "messages").as_array().into_iter().flatten().take_while(|m| get(m, "role") == "system").cloned().collect();
    out.insert("messages".into(), Value::Array(system));
    Some(Value::Object(out))
}

/// The request Open WebUI turns into the question's prompt, with [`MARK`] for the question: the
/// file as the frontend attaches it (`Chat.svelte`: the upload's record, its id and name).
pub fn body_for(settings: &Value, upload: &Value) -> Option<Value> {
    let id = get(upload, "id").as_str().filter(|i| !i.is_empty())?;
    let name = get(get(upload, "meta"), "name").as_str().or_else(|| get(upload, "filename").as_str()).unwrap_or("");
    let mut body = settings.as_object().cloned().unwrap_or_default();
    let mut messages = get(settings, "messages").as_array().cloned().unwrap_or_default();
    messages.push(json!({"role": "user", "content": MARK}));
    body.insert("messages".into(), Value::Array(messages));
    body.insert("files".into(), json!([{"type": "file", "file": upload, "id": id, "url": id, "name": name,
        "collection_name": get(get(upload, "meta"), "collection_name"), "status": "uploaded", "size": get(get(upload, "meta"), "size")}]));
    body.insert("stream".into(), json!(true));
    body.insert("background_tasks".into(), json!({"title_generation": false, "tags_generation": false, "follow_up_generation": false}));
    Some(Value::Object(body))
}

/// From Open WebUI's record of the file (`GET /api/v1/files/{id}`): `None` while its text is not
/// stored yet, else whether it is worth reading before the question. Open WebUI stores the text before
/// it indexes it, and the context filter sends a text that fits whole whatever the status (live
/// final27y: indexing took 47 s to 14 minutes), a failed one too.
pub fn worth(record: &Value) -> Option<bool> {
    let data = get(record, "data");
    let content = get(data, "content").as_str().unwrap_or("");
    match get(data, "status").as_str() {
        Some("pending" | "processing") | None if content.is_empty() => None,
        _ => Some((MIN_CHARS..=MAX_CHARS).contains(&content.chars().count())),
    }
}

struct Running {
    file: String,
    window: String,
    /// The login that uploaded the file: the only one shown this prewarm's reading.
    auth: Headers,
    task: tokio::task::AbortHandle,
}

#[derive(Default)]
struct Registry {
    /// The last local chat settings of each login (`authorization` or cookie).
    /// By [`login_key`].
    settings: Vec<(String, Value)>,
    running: Vec<Running>,
}

fn registry() -> std::sync::MutexGuard<'static, Registry> {
    static REGISTRY: std::sync::OnceLock<Mutex<Registry>> = std::sync::OnceLock::new();
    REGISTRY.get_or_init(Default::default).lock().unwrap_or_else(|e| e.into_inner())
}

/// A local chat request went to Open WebUI: its settings are the ones the next upload's question
/// will most likely use. Kept on disk too, so the first upload after the app starts has them.
pub fn remember(headers: &Headers, body: &Value) {
    let auth = auth_from(headers);
    if auth.is_empty() {
        return;
    }
    let settings = settings_of(body);
    let key = login_key(&auth);
    {
        let mut r = registry();
        r.settings.retain(|(k, _)| *k != key);
        if let Some(s) = &settings {
            r.settings.push((key.clone(), s.clone()));
        }
    }
    if let (Some(path), Some(s)) = (settings_file(), settings) {
        save_settings(&path, &key, &s);
    }
}

/// The settings file (`<support>/prewarm-settings.json`); none in the unit tests.
fn settings_file() -> Option<std::path::PathBuf> {
    (!cfg!(test)).then(|| crate::cloud_gate::support_dir().join("prewarm-settings.json"))
}

/// A login's name in the settings file: a hash of the Open WebUI user id its token names (the token
/// is new at every app start), else of the token; never the token or the id.
pub fn login_key(auth: &Headers) -> String {
    match user_of(auth) {
        Some(id) => user_key(&id),
        None => hashed(&Value::Object(auth.clone()).to_string()),
    }
}

/// The settings file's name for Open WebUI user `id`.
pub fn user_key(id: &str) -> String {
    hashed(&format!("user:{id}"))
}

fn hashed(text: &str) -> String {
    use sha2::{Digest, Sha256};
    Sha256::digest(text.as_bytes()).iter().take(16).map(|b| format!("{b:02x}")).collect()
}

/// The user id in an Open WebUI token (a JWT, `{"id": …}`), from `authorization: Bearer` or the
/// `token` cookie. Not verified: it only finds this person's saved settings, and the request the
/// prewarm sends still carries the token, which Open WebUI checks.
fn user_of(auth: &Headers) -> Option<String> {
    let bearer = auth.get("authorization").and_then(Value::as_str).and_then(|v| v.strip_prefix("Bearer "));
    let cookie = || auth.get("cookie").and_then(Value::as_str)?.split(';').find_map(|c| c.trim().strip_prefix("token="));
    let token = bearer.or_else(cookie)?;
    let payload = base64url(token.split('.').nth(1)?)?;
    serde_json::from_slice::<Value>(&payload).ok()?.get("id")?.as_str().filter(|id| !id.is_empty()).map(str::to_string)
}

fn base64url(text: &str) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(text.len() * 3 / 4);
    let (mut acc, mut bits) = (0u32, 0u32);
    for c in text.trim_end_matches('=').bytes() {
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'-' | b'+' => 62,
            b'_' | b'/' => 63,
            _ => return None,
        };
        acc = (acc << 6) | u32::from(v);
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits) as u8);
            acc &= (1 << bits) - 1;
        }
    }
    Some(out)
}

/// `settings` under `key` in the file at `path` (0600; other logins' entries kept, at most 8).
pub fn save_settings(path: &std::path::Path, key: &str, settings: &Value) {
    let mut all: Map<String, Value> = std::fs::read(path).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    if all.get(key) == Some(settings) {
        return;
    }
    all.shift_remove(key);
    while all.len() >= 8 {
        let Some(oldest) = all.keys().next().cloned() else { break };
        all.shift_remove(&oldest);
    }
    all.insert(key.into(), settings.clone());
    let tmp = path.with_extension("json.tmp");
    if std::fs::write(&tmp, Value::Object(all).to_string()).is_ok() {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o600));
        let _ = std::fs::rename(&tmp, path);
    }
}

pub fn load_settings(path: &std::path::Path, key: &str) -> Option<Value> {
    let all: Value = serde_json::from_slice(&std::fs::read(path).ok()?).ok()?;
    all.get(key).filter(|s| s.is_object()).cloned()
}

/// A login with no chat request seen yet: the chat model the person last used (Heavy if none), no
/// system message of their own, Open WebUI's own tools. When the question's settings differ, the
/// question simply reads its prompt as before.
pub fn default_settings(model: &str) -> Value {
    json!({"model": model, "messages": []})
}

/// `POST /api/v1/files/` answered `payload`: read the text before the question, when worth it.
pub fn upload_seen(host: &Arc<Host>, headers: &Headers, window: &str, payload: &[u8]) {
    let Ok(upload) = serde_json::from_slice::<Value>(payload) else { return };
    let Some(file) = get(&upload, "id").as_str().map(str::to_string) else { return };
    let auth = auth_from(headers);
    let uploader = auth.clone();
    // Open WebUI's answer names the uploader (it checked the token); the token's own id otherwise.
    let key = get(&upload, "user_id").as_str().filter(|id| !id.is_empty()).map(user_key).unwrap_or_else(|| login_key(&auth));
    let seen = registry().settings.iter().find(|(k, _)| *k == key).map(|(_, s)| s.clone());
    let (settings, from) = match seen {
        Some(s) => (s, "this run's last chat request"),
        None => match settings_file().and_then(|p| load_settings(&p, &key)) {
            Some(s) => (s, "the last chat request of an earlier run"),
            None => {
                let model = host.services.resident.remembered().unwrap_or_else(|| super::services::heavy_model_name().to_string());
                (default_settings(&model), "the defaults")
            }
        },
    };
    let Some(body) = body_for(&settings, &upload) else { return };
    eprintln!("[earendel-host] prewarm of {file}: starts, with {} and the settings of {from}; waits for Open WebUI to store its text", get(&body, "model").as_str().unwrap_or("?"));
    let host = host.clone();
    let file2 = file.clone();
    let task = tokio::task::spawn_local(async move {
        let outcome = run(&host, &auth, &file2, &body).await;
        eprintln!("[earendel-host] prewarm of {file2}: {outcome}");
        registry().running.retain(|r| r.file != file2);
    });
    // One prewarm at a time: a newer upload is the one the person is about to ask about.
    cancel_where(|_| true);
    registry().running.push(Running { file, window: window.to_string(), auth: uploader, task: task.abort_handle() });
}

async fn run(host: &Host, auth: &Headers, file: &str, body: &Value) -> String {
    let started = super::monotonic();
    let path = format!("/api/v1/files/{}", super::web::quote(file));
    loop {
        let record = match host.exchange("GET", &path, auth, None, 10.0).await {
            Ok(ex) if ex.status == 200 => serde_json::from_slice::<Value>(&ex.payload).unwrap_or(Value::Null),
            Ok(ex) => return format!("file record answered {}", ex.status),
            Err(e) => return format!("file record: {}", e.msg),
        };
        match worth(&record) {
            Some(true) => break,
            Some(false) => return "not read ahead (short, failed, or too long to go whole)".into(),
            None if super::monotonic() - started > PROCESSING_LIMIT_S => return "text not stored yet: given up".into(),
            None => tokio::time::sleep(std::time::Duration::from_secs(1)).await,
        }
    }
    let mut headers = auth.clone();
    headers.insert("content-type".into(), json!("application/json"));
    let raw = super::view::dumps(body);
    match host.exchange("POST", "/api/chat/completions", &headers, Some(&raw), PREWARM_TIMEOUT_S).await {
        Ok(ex) => format!("sent after {:.1} s, Open WebUI answered {} (the engine logs what it read)", super::monotonic() - started, ex.status),
        Err(e) => format!("failed: {}", e.msg),
    }
}

fn cancel_where(which: impl Fn(&Running) -> bool) -> bool {
    let gone: Vec<Running> = {
        let mut r = registry();
        let (gone, kept) = std::mem::take(&mut r.running).into_iter().partition(|x| which(x));
        r.running = kept;
        gone
    };
    for g in &gone {
        g.task.abort();
        eprintln!("[earendel-host] prewarm of {} cancelled", g.file);
    }
    if !gone.is_empty() {
        // The request may already be reading in the engine: it stops there too.
        tokio::task::spawn_blocking(cancel_in_engine);
    }
    !gone.is_empty()
}

fn cancel_in_engine() {
    if cfg!(test) {
        return; // never the running engine from a unit test
    }
    let base = crate::resident_model::Config::from_env().map(|c| c.ollama_url).unwrap_or_else(|_| "http://127.0.0.1:11434".into());
    let mut request = crate::resident_model::io::HttpRequest::get(format!("{base}/earendel/prewarm/cancel"), 5.0);
    request.method = Some("POST".into());
    request.data = Some(b"{}".to_vec());
    let _ = crate::resident_model::io::urlopen(&crate::resident_model::io::Overrides::none(), &request);
}

/// Whether `auth` (a turn's login) started a prewarm still running.
pub fn started_by(auth: &Value) -> bool {
    registry().running.iter().any(|r| Value::Object(r.auth.clone()) == *auth)
}

/// `DELETE /api/v1/files/{id}`: its prewarm stops.
pub fn file_removed(file: &str) -> bool {
    cancel_where(|r| r.file == file)
}

/// The window closed (`POST /earendel/stop`): its prewarm stops.
pub fn window_closed(window: &str) -> bool {
    !window.is_empty() && cancel_where(|r| r.window == window)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn frontend_request() -> Value {
        json!({"model": "qwen3.6:35b-coding", "chat_id": "c1", "id": "m2", "stream": true,
               "messages": [{"role": "system", "content": "Rispondi breve."}, {"role": "user", "content": "ciao"}, {"role": "assistant", "content": "Ciao!"}, {"role": "user", "content": "e ora?"}],
               "files": [{"type": "file", "id": "old"}], "tool_ids": ["web"], "features": {"web_search": false},
               "params": {"temperature": 0.6}, "variables": {"{{USER_NAME}}": "Giuseppe"}, "session_id": "s", "earendel_thinking": "alto",
               "background_tasks": {"title_generation": true}})
    }

    #[test]
    fn the_settings_keep_what_shapes_the_prompt_start_and_drop_the_turn() {
        let s = settings_of(&frontend_request()).unwrap();
        assert_eq!(s["model"], "qwen3.6:35b-coding");
        assert_eq!(s["tool_ids"], json!(["web"]));
        assert_eq!(s["features"], json!({"web_search": false}));
        assert_eq!(s["variables"], json!({"{{USER_NAME}}": "Giuseppe"}));
        assert_eq!(s["messages"], json!([{"role": "system", "content": "Rispondi breve."}]), "only the person's system message");
        for k in ["chat_id", "id", "files", "session_id", "earendel_thinking", "background_tasks", "stream"] {
            assert!(s.get(k).is_none(), "{k}");
        }
        let mut cloud = frontend_request();
        cloud["model"] = json!("cloud/anthropic/claude-opus");
        assert!(settings_of(&cloud).is_none());
    }

    #[test]
    fn the_prewarm_request_is_the_question_with_the_mark() {
        let upload = json!({"id": "f9", "filename": "cronaca-faro.txt", "meta": {"name": "cronaca-faro.txt", "size": 118500, "collection_name": "file-f9"}});
        let body = body_for(&settings_of(&frontend_request()).unwrap(), &upload).unwrap();
        assert_eq!(body["messages"], json!([{"role": "system", "content": "Rispondi breve."}, {"role": "user", "content": MARK}]));
        assert_eq!(body["files"][0]["id"], "f9");
        assert_eq!(body["files"][0]["type"], "file");
        assert_eq!(body["files"][0]["name"], "cronaca-faro.txt");
        assert_eq!(body["files"][0]["file"], upload);
        assert_eq!(body["model"], "qwen3.6:35b-coding");
        assert!(body.get("chat_id").is_none(), "no chat is created or written");
        assert_eq!(body["background_tasks"]["title_generation"], false);
        assert!(body_for(&json!({}), &json!({"filename": "x"})).is_none());
    }

    #[test]
    fn only_a_stored_text_that_will_go_whole_is_read_ahead() {
        let record = |status: &str, chars: usize| json!({"data": {"status": status, "content": "a".repeat(chars)}});
        assert_eq!(worth(&record("pending", 0)), None);
        assert_eq!(worth(&record("processing", 0)), None);
        // Live final27y: Open WebUI stores the text, then indexes it for 47 s to 14 minutes; the context
        // filter sends a text that fits whole meanwhile, so it is read ahead at once.
        assert_eq!(worth(&record("processing", 118_500)), Some(true));
        assert_eq!(worth(&record("pending", 118_500)), Some(true));
        assert_eq!(worth(&record("processing", 212_000)), Some(false), "its first pages, then searched");
        assert_eq!(worth(&json!({"data": {}})), None);
        assert_eq!(worth(&record("failed", 0)), Some(false));
        assert_eq!(worth(&record("failed", 118_500)), Some(true), "its extracted text still goes whole");
        assert_eq!(worth(&record("completed", 118_500)), Some(true));
        assert_eq!(worth(&record("completed", 2_000)), Some(false), "short: read in seconds anyway");
        assert_eq!(worth(&record("completed", 212_000)), Some(false), "searched, not sent whole");
    }
}

#[cfg(test)]
mod saved_tests {
    use super::*;

    #[test]
    fn settings_survive_a_restart_by_login_without_its_token() {
        let dir = std::env::temp_dir().join(format!("earendel-prewarm-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join("prewarm-settings.json");
        let _ = std::fs::remove_file(&path);
        let mut a = Headers::new();
        a.insert("authorization".into(), json!("Bearer secret-token-a"));
        let mut b = Headers::new();
        b.insert("authorization".into(), json!("Bearer secret-token-b"));
        let s = json!({"model": "qwen3.6:35b-coding", "tool_ids": ["web"], "messages": []});
        assert_eq!(load_settings(&path, &login_key(&a)), None);
        save_settings(&path, &login_key(&a), &s);
        assert_eq!(load_settings(&path, &login_key(&a)), Some(s));
        assert_eq!(load_settings(&path, &login_key(&b)), None, "another login has its own");
        let text = std::fs::read_to_string(&path).unwrap();
        assert!(!text.contains("secret-token"), "{text}");
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(std::fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(default_settings("qwen3.6:35b-coding"), json!({"model": "qwen3.6:35b-coding", "messages": []}));
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// Live final27z: prewarm-settings.json held four entries for one person, one per app start: the
    /// key was the login's token, new at every start, so the upload after a restart got the defaults
    /// (no tools), its start differed from the question's and the question stopped it. The key is
    /// Open WebUI's user id: from the upload's answer (Open WebUI checked it), else from the token.
    #[test]
    fn settings_are_found_after_a_restart_by_the_person_not_the_token() {
        let login = |k: &str, v: &str| {
            let mut h = Headers::new();
            h.insert(k.into(), json!(v));
            h
        };
        let run1 = login("authorization", "Bearer eyJhbGciOiJIUzI1NiJ9.eyJpZCI6InUxIiwiZXhwIjoxfQ.firma1");
        let run2 = login("authorization", "Bearer eyJhbGciOiJIUzI1NiJ9.eyJpZCI6InUxIiwiZXhwIjoyfQ.firma2");
        let cookie = login("cookie", "lang=it; token=eyJhbGciOiJIUzI1NiJ9.eyJpZCI6InUxIiwiZXhwIjoyfQ.firma2");
        let other = login("authorization", "Bearer eyJhbGciOiJIUzI1NiJ9.eyJpZCI6InUyIiwiZXhwIjoxfQ.firma3");
        assert_eq!(login_key(&run1), login_key(&run2), "the same person after a restart");
        assert_eq!(login_key(&run1), login_key(&cookie));
        assert_eq!(login_key(&run1), user_key("u1"), "the upload's own user_id finds them too");
        assert_ne!(login_key(&run1), login_key(&other));
        assert!(!login_key(&run1).contains("u1"), "the key names nobody");
    }
}
