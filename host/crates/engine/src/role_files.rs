//! «Usa per Light/Medium/Heavy» (Impostazioni › Fornitori › Arc, final26 point 46): a GGUF file on
//! this Mac takes a level's place. `model-engine.json` keeps the choice (`"roles": {"heavy":
//! {"gguf": path, "mmproj": path?}}`); the engine changes the level at once when it is free
//! (facade.rs `use_for`), and applies the saved choice again at each start: the level's name stays
//! (`qwen3.6:35b-coding`), so the chat, the jobs and the helpers reach it as before; its file, its
//! context and the memory it takes come from the file itself, not from the measures of Arc's own
//! models. A file that does not read as GGUF, or does not fit this Mac, is refused before it is saved.

use crate::catalog::{models_budget_gb, Entry, Role};
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};

/// A level's own file: the model and, for one that sees images, its projector.
#[derive(Debug, Clone, PartialEq)]
pub struct RoleFile {
    pub gguf: PathBuf,
    pub mmproj: Option<PathBuf>,
}

/// What the engine learns from a GGUF before using it.
#[derive(Debug, Clone, PartialEq)]
pub struct Checked {
    pub architecture: String,
    /// The context it is trained for (`<arch>.context_length`), at most Earendel's.
    pub ctx: u32,
    pub bytes: u64,
    /// GB it takes loaded with one slot at `ctx` with the level's KV cache type, and per more slot.
    pub gb: f64,
    pub gb_per_slot: f64,
}

/// GB of compute buffers beside the weights and the cache (llama-server, Metal), from the
/// measures in catalog.rs (Arc Light: 11.09 GB with a 5.7 GB file and 4.2 GB of q8_0 cache).
pub const BUFFERS_GB: f64 = 1.2;

/// Reads `file` as GGUF and works out its context and memory for `slots` at most `max_ctx`.
pub fn check(file: &RoleFile, kv_cache: &str, slots: u32, max_ctx: u32) -> Result<Checked, String> {
    let meta = crate::gguf::metadata(&file.gguf).map_err(|e| format!("{}: non si legge come GGUF ({e})", file.gguf.display()))?;
    let architecture = meta.get("general.architecture").and_then(Value::as_str).ok_or("il file GGUF non dice la sua architettura")?.to_string();
    let trained = meta.get(&format!("{architecture}.context_length")).and_then(Value::as_u64).unwrap_or(u64::from(max_ctx));
    let ctx = u32::try_from(trained.min(u64::from(max_ctx))).unwrap_or(max_ctx);
    let mut bytes = std::fs::metadata(&file.gguf).map_err(|e| e.to_string())?.len();
    if let Some(p) = &file.mmproj {
        let projector = crate::gguf::metadata(p).map_err(|e| format!("{}: il proiettore delle immagini non si legge ({e})", p.display()))?;
        if projector.get("general.architecture").and_then(Value::as_str) != Some("clip") {
            return Err("il file delle immagini non è un proiettore (mmproj)".into());
        }
        bytes += std::fs::metadata(p).map_err(|e| e.to_string())?.len();
    }
    let kv = crate::gguf::kv_bytes(&meta, ctx, kv_cache).ok_or("il file GGUF non dice la forma della sua attenzione")?;
    let _ = slots;
    let gb_per_slot = kv as f64 / 1e9;
    let gb = bytes as f64 / 1e9 + gb_per_slot + BUFFERS_GB;
    Ok(Checked { architecture, ctx, bytes, gb, gb_per_slot })
}

/// Whether `need_gb` fits a level beside what it keeps loaded on a Mac of `memory_bytes`.
pub fn fits(role: Role, need_gb: f64, memory_bytes: u64) -> bool {
    let budget = models_budget_gb(memory_bytes);
    let room = if role == Role::Light { budget } else { budget - crate::catalog::memory_gb(Role::Light, 1) };
    need_gb <= room
}

/// The choices in `model-engine.json` (`roles`), level by level.
pub fn read(settings: &Value) -> Vec<(Role, RoleFile)> {
    let Some(roles) = settings["roles"].as_object() else { return vec![] };
    [Role::Light, Role::Medium, Role::Heavy]
        .into_iter()
        .filter_map(|r| {
            let v = roles.get(r.as_str())?;
            let gguf = v["gguf"].as_str().filter(|p| p.ends_with(".gguf") && Path::new(p).is_absolute())?;
            let mmproj = v["mmproj"].as_str().filter(|p| p.ends_with(".gguf") && Path::new(p).is_absolute()).map(PathBuf::from);
            Some((r, RoleFile { gguf: PathBuf::from(gguf), mmproj }))
        })
        .collect()
}

/// Gives `e` its own file: no MTP head (Arc's own model has it, another may not), its context and
/// its memory from the file; a projector only when one is given.
pub fn apply(e: &mut Entry, file: &RoleFile, checked: &Checked) {
    e.file = Some(file.clone());
    e.mtp = false;
    e.needs_projector = file.mmproj.is_some();
    e.ctx = checked.ctx;
    e.memory_gb = Some((checked.gb, checked.gb_per_slot));
}

/// Writes the choice for `role` into `model-engine.json` (`file`), keeping every other key; `None`
/// goes back to Arc's own model. A running engine changes the level itself; this is for its next start.
pub fn save(path: &Path, role: Role, file: Option<&RoleFile>) -> std::io::Result<()> {
    let mut value: Value = std::fs::read(path).ok().and_then(|b| serde_json::from_slice(&b).ok()).filter(Value::is_object).unwrap_or_else(|| json!({}));
    let mut roles: Map<String, Value> = value["roles"].as_object().cloned().unwrap_or_default();
    match file {
        Some(f) => {
            roles.insert(role.as_str().into(), json!({"gguf": f.gguf, "mmproj": f.mmproj}));
        }
        None => {
            roles.remove(role.as_str());
        }
    }
    value["roles"] = Value::Object(roles);
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let temporary = path.with_extension("json.tmp");
    std::fs::write(&temporary, serde_json::to_vec_pretty(&value).unwrap_or_default())?;
    std::fs::rename(&temporary, path)
}
