//! The default models per memory size (founder, 2026-11-29; output/ragionamento-2026-11-29/TABELLA.md):
//! Light Gemma 4 E4B, Medium Gemma 4 26B-A4B, Heavy Inkling 2 Mini. Where only one working model fits
//! (64 GB) it is the most capable that fits, Inkling 2 Mini, alone; where two fit, Gemma 4 E4B runs
//! beside it; 16 and 24 GB run Gemma 4 E4B alone. These tests read the engine's own plan
//! ([`Plan::with_mode`], [`MemoryMode::Auto`], [`download_order`]) on the pinned catalog: no table of
//! cases sits on top of it.

use earendel_engine::catalog::{entry_memory_gb, Catalog, Role};
use earendel_engine::plan::{budget_gb, download_order, MemoryMode, Plan};

fn gib(n: u64) -> u64 {
    n * 1024 * 1024 * 1024
}

/// Arc's catalog as the engine starts it on a Mac of `ram` GiB (earendel-engine.rs `own_catalog`): Heavy
/// may get up to three slots, as many as the two-model plan leaves beside Light.
fn catalog_for(ram: u64) -> Catalog {
    let mut c = Catalog::pinned();
    for e in &mut c.entries {
        if e.role == Role::Heavy {
            e.slots = 3;
        }
    }
    let plan = Plan::new(budget_gb(gib(ram), None), &c.entries);
    for e in &mut c.entries {
        if !e.embedding {
            e.slots = plan.slots_for(e.role).unwrap_or(1);
        }
    }
    c
}

fn catalog() -> Catalog {
    catalog_for(64)
}

fn title(c: &Catalog, role: Role) -> String {
    c.entries.iter().find(|e| e.role == role).map(|e| e.title()).unwrap_or_default()
}

#[test]
fn the_levels_are_the_decided_models_under_the_names_callers_use() {
    let c = Catalog::pinned();
    let names: Vec<(&str, String)> = [Role::Light, Role::Medium, Role::Heavy].iter().map(|r| {
        let e = c.entries.iter().find(|e| e.role == *r).unwrap();
        (e.name.as_str(), e.title())
    }).collect();
    assert_eq!(names, [
        ("qwen3.5:9b", "Gemma 4 E4B".to_string()),
        ("qwen3.8:27b", "Gemma 4 26B-A4B".to_string()),
        ("qwen3.6:35b-coding", "Inkling 2 Mini".to_string()),
    ]);
    // Each pinned to a Hugging Face repository, revision and SHA-256 (output/ragionamento-2026-11-29/downloads.log).
    let hf = |r: Role| c.entries.iter().find(|e| e.role == r).and_then(|e| e.hf.clone()).expect("a Hugging Face file");
    let light = hf(Role::Light);
    assert_eq!((light.repo.as_str(), light.revision.as_str(), light.file.as_str(), light.size), ("ggml-org/gemma-4-E4B-it-GGUF", "8903cb408c7df39cde2ed15fac397e6d7be92951", "gemma-4-E4B-it-Q8_0.gguf", 8_031_237_344));
    assert_eq!(light.sha256, "49008e7cc7edadf154c8748904a89ee86eb6905d220aac568f6b7b92ca6aa0c6");
    let heavy = hf(Role::Heavy);
    assert_eq!((heavy.repo.as_str(), heavy.revision.as_str(), heavy.file.as_str(), heavy.size), ("ggml-org/Inkling-2-Mini-GGUF", "0bdc580634ceac4c4d921f452777bf44228de9af", "Inkling-2-Mini-Q8_0.gguf", 27_820_099_264));
    assert_eq!(heavy.sha256, "d57542f8aea5d7639beba5fc4ae7f584754916f63ac5d5a69328c27f652f45da");
    // E4B with its own MTP head; Inkling 2 Mini has none.
    let e4b = c.entries.iter().find(|e| e.role == Role::Light).unwrap();
    assert_eq!(e4b.draft.as_ref().map(|d| (d.file.as_str(), d.sha256.as_str())), Some(("mtp-gemma-4-E4B-it-Q8_0.gguf", "f38ae62962657c7a6303c49bbb147e9ae23634e911cfa532fac0818c2e18b665")));
    let ink = c.entries.iter().find(|e| e.role == Role::Heavy).unwrap();
    assert!(ink.draft.is_none() && !ink.mtp);
    // The sampling the measurements used: Gemma temperature 1, top-k 64, top-p 0.95; Inkling temperature 1,
    // top-k off, top-p 1 (results.jsonl rows 90, 112-114).
    let get = |e: &earendel_engine::catalog::Entry, k: &str| e.defaults.iter().find(|(n, _)| n == k).map(|(_, v)| *v);
    assert_eq!((get(e4b, "temperature"), get(e4b, "top_k"), get(e4b, "top_p")), (Some(1.0), Some(64.0), Some(0.95)));
    assert_eq!((get(ink, "temperature"), get(ink, "top_k"), get(ink, "top_p")), (Some(1.0), Some(0.0), Some(1.0)));
}

/// The working model, its window and whether Light stays beside it, per memory size, from the engine's own
/// plan. The engine's cost of each model (llama-server's own measure, output/ragionamento-2026-11-29/tiers):
/// Gemma 4 E4B 6.0 GB at 32K, Gemma 4 26B-A4B 32.67 GB at 256K, Inkling 2 Mini 38.82 GB at 256K (+4.7 per
/// more slot). A level is the working model when its cost plus 5 GB fits the budget.
///
/// 32 and 48 GB are the open choice (output/modelli-default-2026-11-29/STATO.md): with the three decided
/// models no Medium or Heavy fits there with the 5 GB margin (Gemma 4 26B-A4B's file and head alone are
/// 27.3 GB; Inkling 2 Mini's 27.8), so the engine runs Gemma 4 E4B alone. Pinned here as what the engine
/// does today, not as the decision.
#[test]
fn the_working_model_and_its_window_per_memory_size() {
    let c = catalog();
    let expected: [(u64, &str, u32, bool, bool); 7] = [
        // (GiB, working model, its window, one model, Light resident beside it)
        (16, "Gemma 4 E4B", 32_768, true, false),
        (24, "Gemma 4 E4B", 32_768, true, false),
        (32, "Gemma 4 E4B", 32_768, true, false),
        (48, "Gemma 4 E4B", 32_768, true, false),
        (64, "Inkling 2 Mini", 262_144, true, false),
        (96, "Inkling 2 Mini", 262_144, false, true),
        (128, "Inkling 2 Mini", 262_144, false, true),
    ];
    for (ram, model, window, one, light_beside) in expected {
        let c = catalog_for(ram);
        let b = budget_gb(gib(ram), None);
        let one_model = MemoryMode::Auto.one_model(b, &c.entries);
        let plan = Plan::with_mode(b, &c.entries, one_model);
        let working = plan.working_level().expect("a working level");
        let e = c.entries.iter().find(|e| e.role == working).unwrap();
        assert_eq!((e.title().as_str(), e.ctx, one_model), (model, window, one), "{ram} GB (budget {b:.1}): {:?}", plan.resident);
        let light = working != Role::Light && plan.resident.iter().any(|r| r.role == Role::Light);
        assert_eq!(light, light_beside, "{ram} GB: Light beside the working model: {:?}", plan.resident);
        // Inkling 2 Mini gets three slots where Gemma 4 E4B fits beside them (6.0 + 38.82 + 2 × 4.7 = 54.2).
        let slots = plan.slots_for(working).unwrap_or(0);
        assert_eq!(slots, if ram >= 96 { 3 } else { 1 }, "{ram} GB: slots of {model}");
        // The documents model stays loaded beside it from 24 GB (on 16 GB, 6.0 + 3.8 > 9.2).
        assert_eq!(plan.resident.iter().any(|r| r.role == Role::Embedding), ram >= 24, "{ram} GB: {:?}", plan.resident);
        // A working Medium or Heavy fits with the margin every load needs beside the apps; Light is the
        // working model where none does (plan.rs).
        assert!(working == Role::Light || entry_memory_gb(e, 1) + earendel_engine::catalog::AVAILABLE_MARGIN_GB <= b + 1e-9, "{ram} GB: {model}");
    }
    assert_eq!(title(&c, Role::Medium), "Gemma 4 26B-A4B", "Medium stays");
}

/// The background downloads Light, the working model, the documents and images models, and another level
/// only when the plan keeps it loaded: the others download when the person chooses them. On 64 GB the
/// first start brings Gemma 4 E4B (8.1 GB) and Inkling 2 Mini (27.8 GB) where it brought Qwen3.5 4B (5.3)
/// and Gemma 4 26B-A4B (27.3): about 3.3 GB more, not Medium's 27.3 on top.
#[test]
fn the_first_start_downloads_only_the_levels_the_plan_uses() {
    let c = catalog();
    for (ram, levels) in [
        (16, vec![Role::Light]),
        (24, vec![Role::Light]),
        (32, vec![Role::Light]),
        (48, vec![Role::Light]),
        (64, vec![Role::Light, Role::Heavy]),
        (96, vec![Role::Light, Role::Heavy]),
        (128, vec![Role::Light, Role::Heavy]),
    ] {
        let c = catalog_for(ram);
        let b = budget_gb(gib(ram), None);
        let one = MemoryMode::Auto.one_model(b, &c.entries);
        let order = download_order(b, &c.entries, one);
        let chat: Vec<Role> = order.iter().filter_map(|n| c.entries.iter().find(|e| &e.name == n)).map(|e| e.role).filter(|r| r.chat()).collect();
        assert_eq!(chat, levels, "{ram} GB: {order:?}");
    }
    let file_gb = |r: Role| {
        let e = c.entries.iter().find(|e| e.role == r).unwrap();
        (e.hf.as_ref().map_or(0, |f| f.size) + e.draft.as_ref().map_or(0, |f| f.size)) as f64 / 1e9
    };
    let chat_now = file_gb(Role::Light) + file_gb(Role::Heavy);
    // Before: Qwen3.5 4B + head 5.30 GB, Gemma 4 26B-A4B + head 27.32 GB.
    assert!(chat_now - (5.297 + 27.322) < 10.0, "64 GB downloads {chat_now:.1} GB of chat models");
}
