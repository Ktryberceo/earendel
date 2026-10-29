//! Which engine runs the models: `ollama` (the default and the fallback) or `embedded`.

mod common;

use common::scratch;
use earendel_engine::settings::{choose, Choice, Settings};

#[test]
fn ollama_unless_embedded_is_chosen_explicitly() {
    let dir = scratch("settings");
    let file = dir.join("model-engine.json");
    assert_eq!(choose(&file, None), Choice::Ollama);
    std::fs::write(&file, r#"{"engine": "embedded"}"#).unwrap();
    assert_eq!(choose(&file, None), Choice::Embedded);
    // The environment wins (one launch with the other engine, as EARENDEL_HOST does for the host).
    assert_eq!(choose(&file, Some("ollama")), Choice::Ollama);
    std::fs::write(&file, r#"{"engine": "mlx"}"#).unwrap();
    assert_eq!(choose(&file, None), Choice::Ollama);
    std::fs::write(&file, "not json").unwrap();
    assert_eq!(choose(&file, Some("embedded")), Choice::Embedded);
    assert_eq!(choose(&file, None), Choice::Ollama);
}

#[test]
fn settings_carry_slots_margin_and_context_overrides() {
    let dir = scratch("settings2");
    let file = dir.join("model-engine.json");
    std::fs::write(&file, r#"{"engine": "embedded", "models_max": 3, "memory_margin_mib": 4096, "ctx": {"qwen3-vl:8b": 32768}, "keep_alive": "10m"}"#).unwrap();
    let s = Settings::read(&file);
    assert_eq!(s.models_max, Some(3));
    assert_eq!(s.memory_margin_mib, Some(4096));
    assert_eq!(s.ctx.get("qwen3-vl:8b"), Some(&32768));
    assert_eq!(s.keep_alive.as_deref(), Some("10m"));
    let empty = Settings::read(&dir.join("absent.json"));
    assert_eq!(empty.models_max, None);
}
