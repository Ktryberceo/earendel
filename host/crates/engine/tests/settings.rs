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
fn heavy_gets_the_slots_left_after_light_within_one_budget_for_all_models() {
    use earendel_engine::catalog::{memory_gb, models_budget_gb, slots_for_memory, Role};
    let gib = |n: u64| n << 30;
    // The 64 GB M2 Max (2026-10-31): Light 11.09 + Heavy with 3 slots 32.56 = 43.65 GB swapped
    // the Mac with Docker and the apps open; with 2 slots (28.96) both stay within the budget.
    let budget = models_budget_gb(gib(64));
    assert!(memory_gb(Role::Light, 1) + memory_gb(Role::Heavy, 2) <= budget, "{budget}");
    assert!(memory_gb(Role::Light, 1) + memory_gb(Role::Heavy, 3) > budget, "{budget}");
    assert_eq!(slots_for_memory(Role::Heavy, gib(64)), 2);
    // 32 GB: Light alone fits; Heavy (25.35 GB with one slot) cannot stay beside it, one slot.
    assert!(memory_gb(Role::Light, 1) <= models_budget_gb(gib(32)));
    assert_eq!(slots_for_memory(Role::Heavy, gib(32)), 1);
    // 128 GB: three slots beside Light, and never more.
    assert_eq!(slots_for_memory(Role::Heavy, gib(128)), 3);
    assert!(memory_gb(Role::Light, 1) + memory_gb(Role::Heavy, 3) + memory_gb(Role::Medium, 1) <= models_budget_gb(gib(128)));
    // The system, Docker and the apps always keep at least 16 GB, and 40 % of a large Mac.
    for n in [16, 32, 64, 128, 192] {
        let ram = gib(n) as f64 / 1e9;
        assert!(ram - models_budget_gb(gib(n)) >= 16.0_f64.min(ram) && models_budget_gb(gib(n)) <= ram * 0.6 + 1e-9, "{n} GiB");
    }
    assert_eq!(models_budget_gb(0), 0.0);
    assert_eq!(slots_for_memory(Role::Heavy, 0), 1);
    for role in [Role::Light, Role::Medium, Role::Vision] {
        assert_eq!(slots_for_memory(role, gib(128)), 1);
    }
}

#[test]
fn documents_are_embedded_at_a_context_sized_for_the_chats_chunks() {
    use earendel_engine::catalog::{memory_gb, Catalog, Role, EMBEDDING_CTX};
    use earendel_engine::preset::preset_ini;
    // Open WebUI cuts documents into chunks of at most 1000 characters: even at one token per
    // character a chunk fits four times, and the model takes 3.77 GB instead of 18.35 at 40960.
    assert!(EMBEDDING_CTX >= 4 * 1000);
    assert!(memory_gb(Role::Embedding, 1) < 4.0);
    let e = Catalog::pinned().entries.into_iter().find(|e| e.role == Role::Embedding).unwrap();
    assert_eq!(e.ctx, EMBEDDING_CTX);
    let r = earendel_engine::store::Resolved {
        entry: e,
        model: "/m/emb.gguf".into(),
        model_hex: String::new(),
        projector: None,
        params: Default::default(),
        origin: earendel_engine::store::Origin::Own,
        size: 0,
    };
    let ini = preset_ini(&[r]);
    assert!(ini.contains("ctx-size = 4096\n") && ini.contains("batch-size = 4096\nubatch-size = 4096\n"), "{ini}");
    assert!(ini.contains("n-gpu-layers = 0\n"), "on the CPU: {ini}");
    // final25: on every performance core it starved Heavy while embedding a document.
    assert!(ini.contains("threads = 4\nthreads-batch = 4\n"), "half the threads: {ini}");
}

#[test]
fn heavy_gets_two_slots_only_when_the_memory_macos_has_now_holds_them() {
    use earendel_engine::catalog::{heavy_slots_available, memory_gb, Role, AVAILABLE_MARGIN_GB};
    let two = memory_gb(Role::Heavy, 2) + AVAILABLE_MARGIN_GB;
    // Plenty (Docker closed): two slots, never past the cap the Mac's size allows.
    assert_eq!(heavy_slots_available(2, 50.0, 0.0), 2);
    assert_eq!(heavy_slots_available(3, 80.0, 0.0), 3);
    assert_eq!(heavy_slots_available(2, 80.0, 0.0), 2);
    // At the limit: two slots fit exactly, a little less and helpers wait in turn.
    assert_eq!(heavy_slots_available(2, two, 0.0), 2);
    assert_eq!(heavy_slots_available(2, two - 0.1, 0.0), 1);
    // A kept model still to load (Light) counts before Heavy.
    assert_eq!(heavy_slots_available(2, two, memory_gb(Role::Light, 1)), 1);
    // Scarce (Docker's VM at 22 GB, the apps open): one slot, still 256K, never zero.
    assert_eq!(heavy_slots_available(2, 10.0, 0.0), 1);
    assert_eq!(heavy_slots_available(2, 0.0, 30.0), 1);
}

#[test]
fn available_memory_is_free_inactive_speculative_and_purgeable_pages() {
    use earendel_engine::memory::available_gb_in;
    let text = "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:                                     4090.\nPages active:                                 606965.\nPages inactive:                               604902.\nPages speculative:                               765.\nPages throttled:                                   0.\nPages wired down:                            2507379.\nPages purgeable:                                2097.\n";
    let gb = available_gb_in(text).unwrap();
    let want = (4090 + 604902 + 765 + 2097) as f64 * 16384.0 / 1e9;
    assert!((gb - want).abs() < 1e-9, "{gb} {want}");
    assert_eq!(available_gb_in("no numbers here"), None);
}

#[test]
fn available_memory_is_macos_own_estimate_when_it_gives_one() {
    use earendel_engine::memory::available_gb_from;
    let vm = "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:                                   172369.\nPages inactive:                               432927.\nPages speculative:                              1223.\nPages purgeable:                                2034.\n";
    // 2026-11-01 with an rsync's file cache: vm_stat's free + inactive said 10 GB, macOS 25 % (17.2 GB).
    let both = available_gb_from(Some("25\n"), 68_719_476_736, Some(vm)).unwrap();
    assert!((both - 0.25 * 68_719_476_736.0 / 1e9).abs() < 1e-9, "{both}");
    // The larger of the two counts: macOS's level is coarse (one per cent is 0.69 GB).
    let low = available_gb_from(Some("1"), 68_719_476_736, Some(vm)).unwrap();
    assert!(low > 9.9 && low < 10.1, "{low}");
    assert!(available_gb_from(None, 68_719_476_736, Some(vm)).is_some_and(|g| g > 9.9));
    assert!(available_gb_from(Some("x"), 0, None).is_none());
}
