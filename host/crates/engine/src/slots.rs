//! A chat's cache on disk, so a follow-up question does not reread a long document after the
//! engine restarted or after another chat used the model.
//!
//! A chat model has one slot (`parallel = 1`) unless the engine gives it more (builder subagents
//! working at the same time, 2026-10-30): each request then takes a free slot ([`pick`], preferring
//! the one that already holds its chat) and is sent with that `id_slot`. A chat is named by the start of its prompt
//! ([`prefix_key`]: the tools, the system message, where Open WebUI puts attachments, and the first
//! question), which every later turn of that chat repeats. A slot holding a long chat is saved
//! (llama-server `POST /slots/0?action=save`, which also writes the context checkpoints Qwen's
//! hybrid layers need) as `<model>-<key>.bin` under `--slot-save-path` only when that is needed:
//! before another chat takes the slot, before the model is unloaded, and once the chat has been
//! idle for a while (2026-11-01: saving after every answer wrote 2.9 GB of Heavy's slot each time,
//! 15 GB in the folder). Before a request whose key is not what the slot holds (another chat, or
//! nothing since the engine started) the saved file is restored. llama-server still compares the
//! restored tokens with the new prompt, so a stale file costs time, never a wrong answer. Short
//! prompts are not saved, and the folder is kept under a byte limit, oldest file first.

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

/// The slot a request takes, and whether it already holds the request's chat.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Pick {
    pub slot: usize,
    pub holds_key: bool,
}

/// A free slot for `key` among `n`: the one holding that chat, else an empty one, else the lowest
/// free one (its chat is saved on disk). `None` when every slot is busy: llama-server queues it.
pub fn pick(n: usize, holds: &HashMap<usize, String>, busy: &[usize], key: &str) -> Option<Pick> {
    let free: Vec<usize> = (0..n.max(1)).filter(|s| !busy.contains(s)).collect();
    if let Some(&slot) = free.iter().find(|s| holds.get(s).map(String::as_str) == Some(key)) {
        return Some(Pick { slot, holds_key: true });
    }
    let slot = free.iter().find(|s| !holds.contains_key(s)).or(free.first())?;
    Some(Pick { slot: *slot, holds_key: false })
}

/// A request's hold on a slot, from [`SlotCache::acquire`] to [`SlotCache::release`].
#[derive(Debug, Clone)]
pub struct Lease {
    /// `None`: every slot was busy; the request goes without `id_slot` and nothing is saved.
    pub slot: Option<usize>,
    pub key: String,
    /// What was restored, for the log.
    pub note: Option<String>,
}

#[derive(Default)]
struct State {
    /// What each model's slots hold now, as far as this process knows.
    holds: HashMap<String, HashMap<usize, String>>,
    busy: HashMap<String, Vec<usize>>,
    slots: HashMap<String, usize>,
    /// Slots holding a long chat not saved since its last answer: (key, when it was answered, tokens).
    unsaved: HashMap<String, HashMap<usize, (String, std::time::Instant, i64)>>,
    /// Tokens in each chat's file on disk, by file name.
    on_disk: HashMap<String, i64>,
    /// Bytes this process has written to the folder.
    written: u64,
}

/// A chat's file is written again only with at least this many new tokens, or a tenth more: fewer
/// are cheaper to reread after a restore than 1.5-2.9 GB of Heavy's slot to write (final25's day:
/// 790 saves in engine.log).
pub const RESAVE_TOKENS: i64 = 2048;

pub fn worth_saving(tokens: i64, on_disk: Option<i64>) -> bool {
    match on_disk {
        None => true,
        Some(saved) => tokens >= saved + RESAVE_TOKENS.max(saved / 10),
    }
}

pub struct SlotCache {
    dir: PathBuf,
    max_bytes: u64,
    /// Prompts shorter than this are cheap to reread and are not saved.
    min_tokens: i64,
    /// A chat idle this long is saved (so a restart finds it).
    idle: Duration,
    state: Mutex<State>,
}

impl SlotCache {
    pub fn new(dir: PathBuf, max_bytes: u64, min_tokens: i64) -> SlotCache {
        let _ = std::fs::create_dir_all(&dir);
        SlotCache { dir, max_bytes, min_tokens, idle: Duration::from_secs(600), state: Mutex::new(State::default()) }
    }

    /// The same cache saving chats idle for `idle` instead of ten minutes.
    pub fn with_idle(mut self, idle: Duration) -> SlotCache {
        self.idle = idle;
        self
    }

    /// Saves `slot` of `router_id` when it holds an unsaved chat; the log line, if any.
    fn save_unsaved(&self, router_port: u16, router_id: &str, slot: usize) -> Option<String> {
        let (key, _, tokens) = self.state().unsaved.get_mut(router_id)?.remove(&slot)?;
        let name = Self::file_name(router_id, &key);
        let on_disk = if self.dir.join(&name).is_file() { self.state().on_disk.get(&name).copied() } else { None };
        if !worth_saving(tokens, on_disk) {
            return None;
        }
        let outcome = slot_action(router_port, router_id, slot, "save", &name);
        let total = {
            let mut st = self.state();
            if let Ok(text) = &outcome {
                let reply: Value = serde_json::from_str(text).unwrap_or(Value::Null);
                st.written += reply["n_written"].as_u64().unwrap_or(0);
                st.on_disk.insert(name.clone(), reply["n_saved"].as_i64().unwrap_or(tokens));
            }
            st.written as f64 / 1e9
        };
        self.prune();
        Some(format!("save {name} from slot {slot}: {} ({total:.1} GB written this session)", outcome.unwrap_or_else(|e| e)))
    }

    /// Before `router_id` is unloaded: every slot holding an unsaved chat is saved.
    pub fn save_all(&self, router_port: u16, router_id: &str) -> Vec<String> {
        let slots: Vec<usize> = self.state().unsaved.get(router_id).map(|m| m.keys().copied().collect()).unwrap_or_default();
        slots.into_iter().filter_map(|s| self.save_unsaved(router_port, router_id, s)).collect()
    }

    /// Chats idle for longer than the cache's idle time are saved, while their slot is free.
    pub fn save_idle(&self, router_port: u16) -> Vec<String> {
        let due: Vec<(String, usize)> = {
            let st = self.state();
            st.unsaved
                .iter()
                .flat_map(|(id, m)| m.iter().filter(|(_, (_, at, _))| at.elapsed() >= self.idle).map(move |(s, _)| (id.clone(), *s)))
                .filter(|(id, s)| !st.busy.get(id).is_some_and(|b| b.contains(s)))
                .collect()
        };
        due.into_iter().filter_map(|(id, s)| self.save_unsaved(router_port, &id, s)).collect()
    }

    pub fn dir(&self) -> &Path {
        &self.dir
    }

    pub fn file_name(router_id: &str, key: &str) -> String {
        format!("{router_id}-{key}.bin")
    }

    fn state(&self) -> std::sync::MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// The model was loaded with `n` slots (`parallel = n`).
    pub fn set_slots(&self, router_id: &str, n: usize) {
        self.state().slots.insert(router_id.into(), n.max(1));
    }

    pub fn slots(&self, router_id: &str) -> usize {
        self.state().slots.get(router_id).copied().unwrap_or(1)
    }

    /// Before a request: take a free slot and restore this chat's saved slot into it when it holds
    /// something else.
    pub fn acquire(&self, router_port: u16, router_id: &str, key: &str) -> Lease {
        let chosen = {
            let mut st = self.state();
            let n = st.slots.get(router_id).copied().unwrap_or(1);
            let holds = st.holds.get(router_id).cloned().unwrap_or_default();
            let busy = st.busy.get(router_id).cloned().unwrap_or_default();
            let chosen = pick(n, &holds, &busy, key);
            if let Some(p) = chosen {
                st.busy.entry(router_id.into()).or_default().push(p.slot);
            }
            chosen
        };
        let Some(chosen) = chosen else { return Lease { slot: None, key: key.into(), note: None } };
        let mut note = None;
        // The slot still holds this chat when it is the one not saved since its last answer, though a
        // request ended without an answer made it unknown (final22: every question on a long document
        // saved 65,000 tokens and restored the very file it had just written, 2.5-3.3 s each).
        let unsaved_here = {
            let mut st = self.state();
            let same = st.unsaved.get(router_id).and_then(|m| m.get(&chosen.slot)).is_some_and(|(k, _, _)| k == key);
            if same && !chosen.holds_key {
                st.holds.entry(router_id.into()).or_default().insert(chosen.slot, key.into());
            }
            same
        };
        if !chosen.holds_key && !unsaved_here {
            // The chat the slot holds now is saved before this one replaces it.
            note = self.save_unsaved(router_port, router_id, chosen.slot);
            let name = Self::file_name(router_id, key);
            if self.dir.join(&name).is_file() {
                let outcome = slot_action(router_port, router_id, chosen.slot, "restore", &name);
                if let Ok(text) = &outcome {
                    let restored = serde_json::from_str::<Value>(text).ok().and_then(|v| v["n_restored"].as_i64());
                    let mut st = self.state();
                    st.holds.entry(router_id.into()).or_default().insert(chosen.slot, key.into());
                    if let Some(n) = restored {
                        st.on_disk.insert(name.clone(), n);
                    }
                    drop(st);
                    touch(&self.dir.join(&name));
                }
                let line = format!("restore {name} into slot {}: {}", chosen.slot, outcome.unwrap_or_else(|e| e));
                note = Some(note.map_or(line.clone(), |saved| format!("{saved}; {line}")));
            }
        }
        Lease { slot: Some(chosen.slot), key: key.into(), note }
    }

    /// After an answer: the slot holds this chat and is free again. A long chat is marked unsaved:
    /// it is written only when needed (see the module docs), never here.
    pub fn release(&self, _router_port: u16, router_id: &str, lease: &Lease, prompt_tokens: i64) -> Option<String> {
        let slot = lease.slot?;
        let mut st = self.state();
        st.holds.entry(router_id.into()).or_default().insert(slot, lease.key.clone());
        if let Some(busy) = st.busy.get_mut(router_id) {
            busy.retain(|s| *s != slot);
        }
        let unsaved = st.unsaved.entry(router_id.into()).or_default();
        if prompt_tokens >= self.min_tokens {
            unsaved.insert(slot, (lease.key.clone(), std::time::Instant::now(), prompt_tokens));
        } else {
            unsaved.remove(&slot);
        }
        None
    }

    /// A request that failed before an answer: its slot is free again, holding nothing known.
    pub fn abandon(&self, router_id: &str, lease: &Lease) {
        let Some(slot) = lease.slot else { return };
        let mut st = self.state();
        if let Some(busy) = st.busy.get_mut(router_id) {
            busy.retain(|s| *s != slot);
        }
        if let Some(holds) = st.holds.get_mut(router_id) {
            holds.remove(&slot);
        }
    }

    /// The model was loaded or unloaded: its slots are empty.
    pub fn forget(&self, router_id: &str) {
        let mut st = self.state();
        st.holds.remove(router_id);
        st.busy.remove(router_id);
        st.unsaved.remove(router_id);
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

/// `POST /slots/<slot>?action=…` through the router (it routes by `model`).
fn slot_action(router_port: u16, router_id: &str, slot: usize, action: &str, file: &str) -> Result<String, String> {
    let body = json!({"model": router_id, "filename": file});
    let path = format!("/slots/{slot}?action={action}&model={router_id}");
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
