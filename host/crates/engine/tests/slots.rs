//! A chat's key and the saved slots' folder (see `slots`; the facade's use is in facade.rs).

mod common;

use common::scratch;
use earendel_engine::slots::{prefix_key, SlotCache};
use serde_json::json;
use std::time::{Duration, SystemTime};

#[test]
fn every_turn_of_a_chat_has_the_key_of_its_start() {
    let system = json!({"role": "system", "content": "Arc.\n<context>registro</context>"});
    let first = json!({"messages": [system, {"role": "user", "content": "Chi amministra?"}]});
    let later = json!({"messages": [system, {"role": "user", "content": "Chi amministra?"},
        {"role": "assistant", "content": "Venturi", "reasoning_content": "cerco"}, {"role": "user", "content": "E il tetto?"}]});
    let key = prefix_key("heavy", &first).unwrap();
    assert_eq!(prefix_key("heavy", &later).unwrap(), key);
    let other_question = json!({"messages": [system, {"role": "user", "content": "Quanto costa?"}]});
    let other_doc = json!({"messages": [{"role": "system", "content": "Arc.\n<context>contratto</context>"}, {"role": "user", "content": "Chi amministra?"}]});
    let with_tools = json!({"messages": first["messages"], "tools": [{"type": "function", "function": {"name": "search_web"}}]});
    for other in [&other_question, &other_doc, &with_tools] {
        assert_ne!(prefix_key("heavy", other).unwrap(), key);
    }
    assert_ne!(prefix_key("light", &first).unwrap(), key, "one file per model");
    assert!(prefix_key("heavy", &json!({"messages": [system]})).is_none(), "no question, no chat");
}

#[test]
fn the_folder_stays_under_its_limit_dropping_the_least_recently_used() {
    let dir = scratch("slot-prune");
    let cache = SlotCache::new(dir.clone(), 25, 0);
    let now = SystemTime::now();
    for (i, name) in ["old.bin", "mid.bin", "new.bin"].iter().enumerate() {
        let f = std::fs::File::create(dir.join(name)).unwrap();
        f.set_len(10).unwrap();
        f.set_modified(now - Duration::from_secs(300 - 100 * i as u64)).unwrap();
    }
    std::fs::write(dir.join("notes.txt"), [0u8; 100]).unwrap();
    cache.prune();
    assert!(!dir.join("old.bin").exists());
    assert!(dir.join("mid.bin").exists() && dir.join("new.bin").exists());
    assert!(dir.join("notes.txt").exists(), "only saved slots are removed");
}
