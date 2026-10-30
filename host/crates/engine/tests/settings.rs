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

#[test]
fn kv_cache_type_for_every_chat_model_or_per_model() {
    let dir = scratch("settings3");
    let file = dir.join("model-engine.json");
    std::fs::write(&file, r#"{"kv_cache": "q8_0"}"#).unwrap();
    let s = Settings::read(&file);
    assert_eq!(s.kv_cache_for("qwen3.6:35b-coding", false), Some("q8_0".into()));
    // The embedding model keeps f16 unless it is named: its context is small.
    assert_eq!(s.kv_cache_for("qwen3-embedding:4b", true), None);
    std::fs::write(&file, r#"{"kv_cache": {"*": "q8_0", "qwen3.6:35b-coding": "f16", "qwen3.5:9b": "q3_x"}}"#).unwrap();
    let s = Settings::read(&file);
    assert_eq!(s.kv_cache_for("qwen3.6:35b-coding", false), Some("f16".into()));
    assert_eq!(s.kv_cache_for("qwen3.8:27b", false), Some("q8_0".into()));
    // An unknown type is ignored, never passed to llama-server (which would refuse to load).
    assert_eq!(s.kv_cache_for("qwen3.5:9b", false), Some("q8_0".into()));
    // Unset: q8_0 for chat models, so Heavy and Light fit together at 262144 with the embedding
    // model (34.1 GiB + 8.0 against 49.8 GiB of Metal); "f16" restores llama-server's default.
    let none = Settings::read(&dir.join("absent.json"));
    assert_eq!(none.kv_cache_for("qwen3.5:9b", false), Some("q8_0".into()));
    assert_eq!(none.kv_cache_for("qwen3-embedding:4b", true), None);
}

#[test]
fn defaults_keep_heavy_light_and_embedding_loaded_and_download_what_is_missing() {
    let dir = scratch("settings4");
    let none = Settings::read(&dir.join("absent.json"));
    assert_eq!(none.models_max(), 3);
    assert_eq!(none.keep_alive_default(), None, "forever");
    assert!(none.allow_pull, "first start downloads what is missing");
    let file = dir.join("model-engine.json");
    std::fs::write(&file, r#"{"models_max": 2, "keep_alive": "5m", "allow_pull": false}"#).unwrap();
    let s = Settings::read(&file);
    assert_eq!(s.models_max(), 2);
    assert_eq!(s.keep_alive_default(), Some(std::time::Duration::from_secs(300)));
    assert!(!s.allow_pull);
}

#[test]
fn slots_come_from_the_override_and_stay_between_one_and_four() {
    use earendel_engine::catalog::{slots_from, Role};
    assert_eq!(slots_from("heavy=2,light=3", Role::Heavy), Some(2));
    assert_eq!(slots_from("heavy=2, light = 3", Role::Light), Some(3));
    assert_eq!(slots_from("heavy=2", Role::Medium), None);
    assert_eq!(slots_from("heavy=9", Role::Heavy), None);
    assert_eq!(slots_from("heavy=x", Role::Heavy), None);
}

#[test]
fn heavy_gets_the_slots_its_measured_memory_allows_and_others_one() {
    use earendel_engine::catalog::{slots_for_memory, Role};
    let gb = |n: u64| n * 1_000_000_000;
    assert_eq!(slots_for_memory(Role::Heavy, 68_719_476_736), 3, "the 64 GB M2 Max: 32.2 GB of 37.8");
    assert_eq!(slots_for_memory(Role::Heavy, gb(56)), 2);
    assert_eq!(slots_for_memory(Role::Heavy, gb(48)), 1);
    assert_eq!(slots_for_memory(Role::Heavy, gb(128)), 3, "never more than three");
    assert_eq!(slots_for_memory(Role::Heavy, 0), 1);
    for role in [Role::Light, Role::Medium, Role::Vision] {
        assert_eq!(slots_for_memory(role, gb(128)), 1);
    }
}
