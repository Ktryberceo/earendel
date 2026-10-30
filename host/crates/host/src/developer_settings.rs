//! Port of `scripts/developer_settings.py`: the developer engine, read once per job from the
//! Earendel support folder (M1.3).
//!
//! The default is the tool loop with reviewer v2 (Arc Heavy reviewing when installed). The
//! previous plan actor with review v1 stays available behind the app menu item "Usa il motore
//! di sviluppo precedente", which writes {"engine": "plan"} to developer-settings.json, until the
//! bench shows parity and it is removed. Only that explicit value selects it: a missing, damaged
//! or unknown file means the default.

use crate::resident_model::io::{self, Overrides, PyExc, PyResult, Val};
use crate::resident_model::{Bridged, Config, Native, Resident};
use serde_json::{json, Value};
use std::path::PathBuf;

pub const FILE: &str = "developer-settings.json";
pub const ENGINES: [&str; 2] = ["plan", "tools"];
pub const DEFAULT: &str = "tools";

pub fn path(resident: &Resident) -> PyResult<PathBuf> {
    if let Some(r) = resident.over.call("path", vec![]) {
        return io::path_param(&r?).ok_or_else(|| PyExc::new("TypeError", "expected a path"));
    }
    Ok(resident.support_dir()?.join(FILE))
}

pub fn engine(resident: &Resident) -> PyResult<String> {
    engine_at(path(resident))
}

/// `engine()` reading the settings file at `path` (`path()`'s result).
pub fn engine_at(path: PyResult<PathBuf>) -> PyResult<String> {
    let value = match path.and_then(|p| io::read_text(&p)).and_then(|t| io::loads_str(&t)) {
        Ok(v) => v,
        Err(e) if e.is("OSError") || e.is("ValueError") => return Ok(DEFAULT.into()),
        Err(e) => return Err(e),
    };
    let choice = match &value {
        Val::Dict(_) => io::val_get(&value, "engine")?,
        _ => None,
    };
    Ok(match choice {
        Some(Val::Str(s)) if ENGINES.contains(&s.as_str()) => s.clone(),
        _ => DEFAULT.into(),
    })
}

/// Subagents (`delegate`, developer_subagent): on unless the file says `"delegate": false` (the
/// Capacità page's switch). A missing or damaged file means on (2026-10-30: the final5 live test
/// found them never used, because nothing turned them on).
pub fn delegate_at(path: &std::path::Path) -> bool {
    let value = std::fs::read_to_string(path).ok().and_then(|t| serde_json::from_str::<Value>(t.trim_start_matches('\u{feff}')).ok());
    !matches!(value.as_ref().and_then(|v| v.get("delegate")), Some(Value::Bool(false)))
}

/// developer-settings.json in this Mac's support folder (production).
pub fn current_path() -> PyResult<PathBuf> {
    let over = Overrides::none();
    path(&Resident { cfg: Config::from_env()?, sys: &Native, over: &over })
}

/// The engine for this Mac (production).
pub fn current_engine() -> PyResult<String> {
    let over = Overrides::none();
    engine(&Resident { cfg: Config::from_env()?, sys: &Native, over: &over })
}

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    io::set_bridge_mode();
    let over = Overrides::from_params(p);
    let sys = Bridged(&over);
    let cfg = Config::from_state(&p["_resident"]).map_err(|e| e.message.clone())?;
    let r = Resident { cfg, sys: &sys, over: &over };
    let _ = state;
    Ok(io::reply(match function {
        "path" => path(&r).map(|p| json!(p.to_string_lossy())),
        "engine" => engine(&r).map(Value::String),
        _ => return Err(format!("developer_settings.{function} is not ported")),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// test_developer_engine_setting.SettingTests.test_the_tool_loop_is_the_default_and_only_explicit_plan_selects_the_previous_engine
    #[test]
    fn only_explicit_plan_selects_the_previous_engine() {
        let dir = std::env::temp_dir().join(format!("earendel-settings-{}", io::uuid4_hex()));
        std::fs::create_dir_all(&dir).unwrap();
        let file = dir.join(FILE);
        let engine = || engine_at(Ok(file.clone())).unwrap();
        assert_eq!(engine(), "tools"); // no file
        for text in ["not json", "[]", "{\"engine\": \"goose\"}", "{\"engine\": true}", "{}", "{\"engine\": \"tools\"}", "\u{feff}{\"engine\": \"plan\"}"] {
            std::fs::write(&file, text).unwrap();
            assert_eq!(engine(), "tools", "{text}");
        }
        std::fs::write(&file, "{\"engine\": \"plan\"}").unwrap();
        assert_eq!(engine(), "plan");
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
