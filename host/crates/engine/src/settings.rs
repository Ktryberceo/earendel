//! `model-engine.json` in Earendel's support folder: which engine runs the models and the
//! embedded engine's limits. Only `{"engine": "embedded"}` selects the embedded engine; a missing,
//! damaged or unknown file means Ollama, which stays the fallback until the measurements and the
//! real-app tests say otherwise. `EARENDEL_MODEL_ENGINE` overrides the file for one launch.

use serde_json::Value;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

pub const FILE: &str = "model-engine.json";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Choice {
    Ollama,
    Embedded,
}

impl Choice {
    pub fn as_str(self) -> &'static str {
        match self {
            Choice::Ollama => "ollama",
            Choice::Embedded => "embedded",
        }
    }

    fn parse(s: &str) -> Option<Choice> {
        match s.trim() {
            "ollama" => Some(Choice::Ollama),
            "embedded" => Some(Choice::Embedded),
            _ => None,
        }
    }
}

/// `~/Library/Application Support/Earendel` (or `EARENDEL_SUPPORT_DIR`).
pub fn support_dir() -> PathBuf {
    if let Ok(d) = std::env::var("EARENDEL_SUPPORT_DIR") {
        if !d.is_empty() {
            return PathBuf::from(d);
        }
    }
    let home = std::env::var("HOME").unwrap_or_else(|_| "/".into());
    PathBuf::from(home).join("Library/Application Support/Earendel")
}

/// The engine for this launch: `env` (the value of `EARENDEL_MODEL_ENGINE`) when valid, else the
/// file, else Ollama.
pub fn choose(file: &Path, env: Option<&str>) -> Choice {
    if let Some(c) = env.and_then(Choice::parse) {
        return c;
    }
    Settings::read(file).engine.unwrap_or(Choice::Ollama)
}

#[derive(Debug, Clone, Default)]
pub struct Settings {
    pub engine: Option<Choice>,
    /// `--models-max`: models loaded at once (default: `EARENDEL_MODEL_SLOTS`, as Ollama's
    /// `OLLAMA_MAX_LOADED_MODELS`).
    pub models_max: Option<u32>,
    /// `--models-memory-margin` in MiB.
    pub memory_margin_mib: Option<u32>,
    /// Context per model name, overriding the catalog's.
    pub ctx: BTreeMap<String, u32>,
    /// Default keep-alive when a request sets none (Ollama's `OLLAMA_KEEP_ALIVE`, `5m`).
    pub keep_alive: Option<String>,
    /// KV cache type (`--cache-type-k/v`) by model name, `*` for every chat model: `"kv_cache":
    /// "q8_0"` or `{"*": "q8_0", "qwen3.6:35b-coding": "f16"}`. Unset is llama-server's f16.
    pub kv_cache: BTreeMap<String, String>,
}

/// The types llama-server b11960 accepts for `--cache-type-k/v`.
pub const KV_CACHE_TYPES: [&str; 9] = ["f32", "f16", "bf16", "q8_0", "q4_0", "q4_1", "iq4_nl", "q5_0", "q5_1"];

impl Settings {
    pub fn read(file: &Path) -> Settings {
        let value: Value = match std::fs::read(file).ok().and_then(|b| serde_json::from_slice(&b).ok()) {
            Some(v @ Value::Object(_)) => v,
            _ => return Settings::default(),
        };
        let u32_of = |v: &Value| v.as_u64().and_then(|n| u32::try_from(n).ok());
        Settings {
            engine: value["engine"].as_str().and_then(Choice::parse),
            models_max: u32_of(&value["models_max"]),
            memory_margin_mib: u32_of(&value["memory_margin_mib"]),
            ctx: value["ctx"].as_object().map(|m| m.iter().filter_map(|(k, v)| Some((k.clone(), u32_of(v)?))).collect()).unwrap_or_default(),
            keep_alive: value["keep_alive"].as_str().map(str::to_string),
            kv_cache: match &value["kv_cache"] {
                Value::String(t) => [("*".to_string(), t.clone())].into(),
                Value::Object(m) => m.iter().filter_map(|(k, v)| Some((k.clone(), v.as_str()?.to_string()))).collect(),
                _ => BTreeMap::new(),
            }
            .into_iter()
            .filter(|(_, t)| KV_CACHE_TYPES.contains(&t.as_str()))
            .collect(),
        }
    }

    /// The KV type for `name`: its own entry, else `*` unless it is the embedding model.
    pub fn kv_cache_for(&self, name: &str, embedding: bool) -> Option<String> {
        self.kv_cache.get(name).or(if embedding { None } else { self.kv_cache.get("*") }).cloned()
    }
}
