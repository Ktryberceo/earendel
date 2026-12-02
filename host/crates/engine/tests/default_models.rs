//! The default models per memory size (founder, 2026-11-29; output/ragionamento-2026-11-29/TABELLA.md):
//! Light Gemma 4 E4B, Medium Qwen3.8 27B, Heavy Inkling 2 Mini; Qwen3.6 35B-A3B, Gemma 4 26B-A4B and
//! Gemma 4 12B are alternatives. Capability first, speed never decides: the working model is the most
//! capable in the catalog's rank (Inkling 2 Mini, Qwen3.8 27B, Qwen3.6 35B-A3B, Gemma 4 26B-A4B, Gemma 4
//! 12B, Gemma 4 E4B) whose cost at a job window of at least 64K, plus 5 GB, fits the budget; Gemma 4 E4B
//! runs beside it where both fit. These tests read the engine's own plan ([`Catalog::for_budget`],
//! [`Plan::with_mode`], [`MemoryMode::Auto`], [`download_order`]): no table of sizes sits on top of it.

use earendel_engine::catalog::{entry_memory_gb, Catalog, Role};
use earendel_engine::plan::{budget_gb, download_order, MemoryMode, Plan};

fn gib(n: u64) -> u64 {
    n * 1024 * 1024 * 1024
}

/// Arc's catalog as the engine starts it on a Mac of `ram` GiB (earendel-engine.rs `own_catalog`): Heavy
/// may get up to three slots, as many as the two-model plan leaves beside Light.
fn catalog_for(ram: u64) -> Catalog {
    let mut c = Catalog::pinned().for_budget(budget_gb(gib(ram), None));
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
        ("qwen3.8:27b", "Qwen3.8 27B".to_string()),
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
    let q38 = hf(Role::Medium);
    assert_eq!((q38.repo.as_str(), q38.revision.as_str(), q38.file.as_str(), q38.size), ("unsloth/Qwen3.8-27B-GGUF", "4af51b3542f775b0a8e4b310bfb3f17e01c306c9", "Qwen3.8-27B-Q8_0.gguf", 29_047_086_048));
    assert_eq!(q38.sha256, "a680f44a06920e5d689774823782006aa3acc8db95750323373b24139b67e348");
    // The capability rank is data on each model, most capable first.
    let mut all: Vec<&earendel_engine::catalog::Entry> = c.entries.iter().chain(c.alternatives.iter()).filter(|e| e.rank > 0).collect();
    all.sort_by_key(|e| std::cmp::Reverse(e.rank));
    let order: Vec<String> = all.iter().map(|e| e.title()).collect();
    assert_eq!(order, ["Inkling 2 Mini", "Qwen3.8 27B", "Qwen3.6 35B-A3B MTP", "Gemma 4 26B-A4B", "Gemma 4 12B", "Gemma 4 E4B"]);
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
/// 32 and 48 GB: Inkling 2 Mini (33.2 GB at 128K), Qwen3.8 27B (32.7 at 128K), Qwen3.6 35B-A3B and Gemma 4
/// 26B-A4B (32.67 at 256K; smaller windows not measured) do not fit with the margin; Gemma 4 12B (16.1 GB at
/// 256K) does. On 48 GB Gemma 4 E4B fits beside it (6.0 + 16.1 + their margins in 33.8).
#[test]
fn the_working_model_and_its_window_per_memory_size() {
    let c = catalog();
    let expected: [(u64, &str, u32, bool, bool); 9] = [
        // (GiB, working model, its window, one model, Light resident beside it)
        (16, "Gemma 4 E4B", 32_768, true, false),
        (18, "Gemma 4 E4B", 32_768, true, false),
        (24, "Gemma 4 E4B", 32_768, true, false),
        (32, "Gemma 4 12B", 262_144, true, false),
        (36, "Gemma 4 12B", 262_144, false, true),
        (48, "Gemma 4 12B", 262_144, false, true),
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
        assert_eq!(plan.resident.iter().any(|r| r.role == Role::Embedding), ram >= 18 && ram != 36, "{ram} GB: {:?}", plan.resident);
        // A working Medium or Heavy fits with the margin every load needs beside the apps; Light is the
        // working model where none does (plan.rs).
        assert!(working == Role::Light || entry_memory_gb(e, 1) + earendel_engine::catalog::AVAILABLE_MARGIN_GB <= b + 1e-9, "{ram} GB: {model}");
    }
    assert_eq!(title(&catalog_for(64), Role::Medium), "Qwen3.8 27B", "Medium where it is not the working model");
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
        (32, vec![Role::Light, Role::Medium]),
        (48, vec![Role::Light, Role::Medium]),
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

/// Settings › Models (founder, 2026-11-29): every catalog model, most capable first, with what it would get on
/// this Mac: quantisation, window, memory, disk and whether Light fits beside it; those that do not fit stay
/// listed, marked as needing a larger Mac. The default is the first that fits as the working model.
#[test]
fn the_choices_for_a_mac_list_every_model_most_capable_first() {
    let c = Catalog::pinned();
    let row = |rows: &[serde_json::Value], title: &str| rows.iter().find(|r| r["title"] == title).cloned().unwrap();
    let at64 = c.choices(Some(budget_gb(gib(64), None)));
    let titles: Vec<&str> = at64.iter().map(|r| r["title"].as_str().unwrap()).collect();
    assert_eq!(titles, ["Inkling 2 Mini", "Qwen3.8 27B", "Qwen3.6 35B-A3B MTP", "Gemma 4 26B-A4B", "Gemma 4 12B", "Gemma 4 E4B"]);
    let ink = row(&at64, "Inkling 2 Mini");
    assert_eq!((ink["fits"].clone(), ink["default"].clone(), ink["window"].clone(), ink["light_beside"].clone(), ink["quant"].clone()),
               (serde_json::json!(true), serde_json::json!(true), serde_json::json!(262_144), serde_json::json!(false), serde_json::json!("Q8_0")));
    assert_eq!(ink["disk_bytes"], 27_820_099_264u64);
    assert_eq!(row(&at64, "Qwen3.6 35B-A3B MTP")["fits"], false, "42.11 + 5 > 45.0: needs a larger Mac");
    assert_eq!(row(&at64, "Qwen3.8 27B")["default"], false);
    assert_eq!(row(&at64, "Gemma 4 E4B")["window"], 32_768);
    let at48 = c.choices(Some(budget_gb(gib(48), None)));
    let g12 = row(&at48, "Gemma 4 12B");
    assert_eq!((g12["fits"].clone(), g12["default"].clone(), g12["light_beside"].clone()), (serde_json::json!(true), serde_json::json!(true), serde_json::json!(true)));
    assert_eq!(row(&at48, "Inkling 2 Mini")["fits"], false);
}

/// Live test 2026-11-29: Qwen3.6 35B-A3B, on disk and Heavy here for weeks, was «Needs a larger Mac» on 64 GB.
/// The rule: a model that fits at a measured window of 64K or more is offered at the largest such window,
/// shown; «needs a larger Mac» only when no window of 64K or more fits. Qwen3.6 has only its 256K measure
/// (42.11 + 5 > 45.0), so with today's data it stays unfit; given a measured 64K cost that fits, it is offered.
#[test]
fn a_model_is_offered_at_the_largest_measured_window_of_64k_or_more_that_fits() {
    let mut c = Catalog::pinned();
    let row = |rows: &[serde_json::Value], title: &str| rows.iter().find(|r| r["title"] == title).cloned().unwrap();
    let q36 = c.alternatives.iter_mut().find(|e| e.title() == "Qwen3.6 35B-A3B MTP").unwrap();
    q36.costs = vec![(262_144, 42.11, Some(128)), (131_072, 40.3, Some(128)), (65_536, 39.4, Some(128)), (32_768, 38.9, Some(128))];
    let at64 = c.choices(Some(budget_gb(gib(64), None)));
    let r = row(&at64, "Qwen3.6 35B-A3B MTP");
    assert_eq!((r["fits"].clone(), r["window"].clone(), r["gb"].clone()), (serde_json::json!(true), serde_json::json!(65_536), serde_json::json!(39.4)));
    // Only a window under 64K fits: a larger Mac.
    let q36 = c.alternatives.iter_mut().find(|e| e.title() == "Qwen3.6 35B-A3B MTP").unwrap();
    q36.costs = vec![(262_144, 42.11, Some(128)), (65_536, 40.5, Some(128)), (32_768, 38.9, Some(128))];
    assert_eq!(row(&c.choices(Some(budget_gb(gib(64), None))), "Qwen3.6 35B-A3B MTP")["fits"], false);
}

/// What `/api/tags` reports for the shipped levels (audit 2026-11-29: it said Q4_K_M for all):
/// each level's quantization read from its pinned file, Q8_0 for all three.
#[test]
fn the_shipped_levels_report_q8_0() {
    let c = Catalog::pinned();
    for role in [Role::Light, Role::Medium, Role::Heavy] {
        let e = c.entries.iter().find(|e| e.role == role).unwrap();
        assert_eq!(earendel_engine::facade::quantization(&e.tag), "Q8_0", "{}", e.name);
    }
}

/// Audit 2026-11-29: the router's thinking call ran for any Light. No pinned model is marked to route
/// better when it reasons first: Gemma 4 E4B (Light) routes 65/68 without thinking and 62/68 with it
/// (output/ragionamento-2026-11-29/RAPPORTO.md); Qwen3.5 4B, which gained, is no longer pinned.
#[test]
fn no_pinned_model_is_marked_to_think_before_routing() {
    let c = Catalog::pinned();
    for e in c.entries.iter().chain(c.alternatives.iter()) {
        assert!(!e.router_thinks, "{}", e.title());
    }
}

/// The capacity shown by Settings must agree with what the automatic residency plan actually
/// keeps for work, including budgets near the transition between one and two chat models.
#[test]
fn the_working_resident_matches_settings_from_16_through_128_gib() {
    let base = Catalog::pinned();
    for ram in 16..=128 {
        let budget = budget_gb(gib(ram), None);
        let choices = base.choices(Some(budget));
        let expected = choices.iter().find(|r| r["default"] == true).unwrap();
        let c = catalog_for(ram);
        let plan = Plan::with_mode(budget, &c.entries, MemoryMode::Auto.one_model(budget, &c.entries));
        let working = plan.working_level().unwrap();
        let entry = c.entries.iter().find(|e| e.role == working).unwrap();
        assert_eq!(entry.title(), expected["title"].as_str().unwrap(), "{ram} GiB");
        assert_eq!(entry.ctx as u64, expected["window"].as_u64().unwrap(), "{ram} GiB");
        assert!(plan.resident_gb() <= budget + 1e-9, "{ram} GiB");
    }
}
