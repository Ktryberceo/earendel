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

/// Parallel slots (2026-10-30, builder subagents): each request takes a free slot, preferring the
/// one that already holds its chat; with every slot busy it waits for llama-server's queue; with one
/// slot the engine behaves as before (slot 0, restored when it holds another chat).
#[test]
fn requests_take_a_free_slot_preferring_the_one_that_holds_their_chat() {
    use earendel_engine::slots::{pick, Pick};
    use std::collections::HashMap;
    let empty: HashMap<usize, String> = HashMap::new();
    assert_eq!(pick(1, &empty, &[], "a"), Some(Pick { slot: 0, holds_key: false }));
    let holds_a: HashMap<usize, String> = [(0, "a".to_string())].into();
    assert_eq!(pick(1, &holds_a, &[], "a"), Some(Pick { slot: 0, holds_key: true }));
    assert_eq!(pick(1, &holds_a, &[], "b"), Some(Pick { slot: 0, holds_key: false }), "one slot: the other chat is restored into it");
    assert_eq!(pick(1, &holds_a, &[0], "b"), None, "busy: llama-server queues it");
    // Two slots: a second chat at the same time takes the other slot.
    assert_eq!(pick(2, &holds_a, &[0], "b"), Some(Pick { slot: 1, holds_key: false }));
    let both: HashMap<usize, String> = [(0, "a".to_string()), (1, "b".to_string())].into();
    assert_eq!(pick(2, &both, &[], "b"), Some(Pick { slot: 1, holds_key: true }), "its own slot, nothing to restore");
    assert_eq!(pick(2, &both, &[1], "b"), Some(Pick { slot: 0, holds_key: false }), "its slot is busy: another free one");
    assert_eq!(pick(3, &both, &[], "c"), Some(Pick { slot: 2, holds_key: false }), "an empty slot before one holding another chat");
    assert_eq!(pick(2, &both, &[0, 1], "c"), None);
}

#[test]
fn a_lease_marks_its_slot_busy_until_released_and_remembers_what_it_holds() {
    let dir = scratch("slot-lease");
    let cache = SlotCache::new(dir.clone(), 1 << 30, i64::MAX);
    cache.set_slots("heavy", 2);
    assert_eq!(cache.slots("heavy"), 2);
    assert_eq!(cache.slots("light"), 1, "one slot unless set");
    // Port 1: nothing listens, so restores and saves fail quietly (none happen here: no files, short prompts).
    let a = cache.acquire(1, "heavy", "a");
    let b = cache.acquire(1, "heavy", "b");
    assert_eq!((a.slot, b.slot), (Some(0), Some(1)));
    assert_eq!(cache.acquire(1, "heavy", "c").slot, None, "both busy");
    cache.release(1, "heavy", &a, 10);
    cache.release(1, "heavy", &b, 10);
    let again = cache.acquire(1, "heavy", "b");
    assert_eq!(again.slot, Some(1), "back to the slot that holds its chat");
    cache.release(1, "heavy", &again, 10);
    cache.forget("heavy");
    assert_eq!(cache.acquire(1, "heavy", "b").slot, Some(0), "after a reload every slot is empty");
}

/// final22, long document: a request that ended without an answer left its slot unknown, and every
/// later question saved the slot and restored the file it had just written. The slot still holds the
/// chat not saved since its last answer: nothing is saved or restored.
#[test]
fn a_chat_whose_request_ended_without_an_answer_is_not_saved_and_restored_into_itself() {
    let dir = scratch("slot-abandon");
    let cache = SlotCache::new(dir.clone(), 1 << 30, 100);
    std::fs::write(dir.join(SlotCache::file_name("heavy", "doc")), b"old").unwrap();
    let first = cache.acquire(1, "heavy", "doc");
    cache.release(1, "heavy", &first, 65_000);
    let cut = cache.acquire(1, "heavy", "doc");
    assert!(cut.note.is_none(), "the slot holds the chat: {:?}", cut.note);
    cache.abandon("heavy", &cut);
    let next = cache.acquire(1, "heavy", "doc");
    assert!(next.note.is_none(), "neither saved nor restored: {:?}", next.note);
    cache.release(1, "heavy", &next, 65_100);
    // Another chat still saves this one before taking the slot (port 1: the save fails quietly, the line says so).
    let other = cache.acquire(1, "heavy", "other");
    assert!(other.note.as_deref().is_some_and(|n| n.starts_with("save heavy-doc.bin")), "{:?}", other.note);
}

/// final25's day: 790 saves of Heavy's slot (1.5-2.9 GB each) in engine.log. A chat's file is written
/// again only with RESAVE_TOKENS new tokens, or a tenth more, than the file on disk holds.
#[test]
fn a_chat_is_saved_again_only_with_enough_new_tokens() {
    use earendel_engine::slots::{worth_saving, RESAVE_TOKENS};
    assert!(worth_saving(500, None), "no file yet: saved");
    assert!(!worth_saving(10_000 + RESAVE_TOKENS - 1, Some(10_000)), "a few new tokens: reread after a restore instead");
    assert!(worth_saving(10_000 + RESAVE_TOKENS, Some(10_000)));
    assert!(!worth_saving(65_000 + 5_000, Some(65_000)), "a long chat needs a tenth more (6,500)");
    assert!(worth_saving(65_000 + 6_500, Some(65_000)));
}
