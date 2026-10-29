//! A chat's cache on disk, so a follow-up question does not reread a long document after the
//! engine restarted or after another chat used the model.
//!
//! Each chat model has one slot (`parallel = 1`). A chat is named by the start of its prompt
//! ([`prefix_key`]: the tools, the system message, where Open WebUI puts attachments, and the first
//! question), which every later turn of that chat repeats. After an answer the slot is saved
//! (llama-server `POST /slots/0?action=save`, which also writes the context checkpoints Qwen's
//! hybrid layers need) as `<model>-<key>.bin` under `--slot-save-path`; before a request whose key
//! is not what the slot holds (another chat, or nothing since the engine started) the saved file is
//! restored. llama-server still compares the restored tokens with the new prompt, so a stale file
//! costs time, never a wrong answer. Short prompts are not saved, and the folder is kept under a
//! byte limit, oldest file first.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

/// The start every turn of a chat repeats: the tools, the system message and the first user
/// message of an OpenAI request. `None` without a user message.
pub fn prefix_key(router_id: &str, request: &Value) -> Option<String> {
    let messages = request["messages"].as_array()?;
    let first_user = messages.iter().find(|m| m["role"] == "user")?;
    let system = messages.iter().take_while(|m| m["role"] == "system").collect::<Vec<_>>();
    let mut h = Sha256::new();
    for part in [json!(router_id), request["tools"].clone(), json!(system), first_user["content"].clone()] {
        h.update(part.to_string().as_bytes());
        h.update([0]);
    }
    Some(h.finalize().iter().take(12).map(|b| format!("{b:02x}")).collect())
}

pub struct SlotCache {
    dir: PathBuf,
    max_bytes: u64,
    /// Prompts shorter than this are cheap to reread and are not saved.
    min_tokens: i64,
    /// What each model's slot holds now, as far as this process knows.
    holds: Mutex<HashMap<String, String>>,
}

impl SlotCache {
    pub fn new(dir: PathBuf, max_bytes: u64, min_tokens: i64) -> SlotCache {
        let _ = std::fs::create_dir_all(&dir);
        SlotCache { dir, max_bytes, min_tokens, holds: Mutex::new(HashMap::new()) }
    }

    pub fn dir(&self) -> &Path {
        &self.dir
    }

    pub fn file_name(router_id: &str, key: &str) -> String {
        format!("{router_id}-{key}.bin")
    }

    fn holds(&self) -> std::sync::MutexGuard<'_, HashMap<String, String>> {
        self.holds.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// Before a request: restore this chat's saved slot when the model's slot holds something else.
    /// Returns what was done, for the log.
    pub fn before(&self, router_port: u16, router_id: &str, key: &str) -> Option<String> {
        if self.holds().get(router_id).map(String::as_str) == Some(key) {
            return None;
        }
        let name = Self::file_name(router_id, key);
        if !self.dir.join(&name).is_file() {
            return None;
        }
        let outcome = slot_action(router_port, router_id, "restore", &name);
        if outcome.is_ok() {
            self.holds().insert(router_id.into(), key.into());
            touch(&self.dir.join(&name));
        }
        Some(format!("restore {name}: {}", outcome.unwrap_or_else(|e| e)))
    }

    /// After an answer: the slot now holds this chat; save it when the prompt was long.
    pub fn after(&self, router_port: u16, router_id: &str, key: &str, prompt_tokens: i64) -> Option<String> {
        self.holds().insert(router_id.into(), key.into());
        if prompt_tokens < self.min_tokens {
            return None;
        }
        let name = Self::file_name(router_id, key);
        let outcome = slot_action(router_port, router_id, "save", &name);
        self.prune();
        Some(format!("save {name}: {}", outcome.unwrap_or_else(|e| e)))
    }

    /// The model was loaded or unloaded: its slot is empty.
    pub fn forget(&self, router_id: &str) {
        self.holds().remove(router_id);
    }

    /// Keeps the folder under `max_bytes`, removing the least recently used files first.
    pub fn prune(&self) {
        let Ok(entries) = std::fs::read_dir(&self.dir) else { return };
        let mut files: Vec<(std::time::SystemTime, u64, PathBuf)> = entries
            .filter_map(Result::ok)
            .filter(|e| e.path().extension().is_some_and(|x| x == "bin"))
            .filter_map(|e| {
                let m = e.metadata().ok()?;
                Some((m.modified().ok()?, m.len(), e.path()))
            })
            .collect();
        files.sort();
        let mut total: u64 = files.iter().map(|f| f.1).sum();
        for (_, size, path) in files {
            if total <= self.max_bytes {
                break;
            }
            if std::fs::remove_file(&path).is_ok() {
                total -= size;
            }
        }
    }
}

fn touch(path: &Path) {
    if let Ok(f) = std::fs::File::options().append(true).open(path) {
        let _ = f.set_modified(std::time::SystemTime::now());
    }
}

/// `POST /slots/0?action=…` through the router (it routes by `model`).
fn slot_action(router_port: u16, router_id: &str, action: &str, file: &str) -> Result<String, String> {
    let body = json!({"model": router_id, "filename": file});
    let path = format!("/slots/0?action={action}&model={router_id}");
    let r = crate::http::call(router_port, "POST", &path, Some(body.to_string().as_bytes()), Some(Duration::from_secs(300)))
        .map_err(|e| format!("llama-server: {e}"))?;
    let status = r.status;
    let text = String::from_utf8_lossy(&r.read_all().map_err(|e| e.to_string())?).to_string();
    if status == 200 {
        Ok(text.chars().take(200).collect())
    } else {
        Err(format!("HTTP {status}: {}", text.chars().take(200).collect::<String>()))
    }
}
