//! The memory plan (docs/design/memory-plan.md): budget, resident set and admission with fixed
//! numbers for the Macs Earendel runs on.

use earendel_engine::catalog::{Catalog, Role};
use earendel_engine::plan::{budget_gb, default_reserve_gb, Plan};
use earendel_engine::preset::{router_args, RouterConfig};

fn gib(n: u64) -> u64 {
    n * 1024 * 1024 * 1024
}

/// The catalog with the Q4_K_M levels' measures these tests were written with (Light 11.09, Medium
/// 26.56, Heavy 25.35 + 3.61 a slot); the Q8_0 levels of 2026-11-25 are in memory_mode.rs.
fn pinned(heavy_cap: u32) -> Catalog {
    let mut c = Catalog::pinned();
    for e in &mut c.entries {
        if e.role == Role::Heavy {
            e.slots = heavy_cap;
        }
        e.memory_gb = match e.role {
            Role::Light => Some((11.09, 0.0)),
            Role::Medium => Some((26.56, 0.0)),
            Role::Heavy => Some((25.35, 3.61)),
            _ => e.memory_gb,
        };
    }
    c
}

fn near(a: f64, b: f64) -> bool {
    (a - b).abs() < 0.01
}

/// A 64 GiB Mac with the reserve these tests were written for (40 %, 27.49 GB: a 41.23 GB budget);
/// the default is 34.5 % since 2026-11-25 ([`the_budget_is_the_mac_less_a_reserve_that_is_a_setting`]).
fn mac64() -> f64 {
    budget_gb(gib(64), Some(27.49))
}

#[test]
fn the_budget_is_the_mac_less_a_reserve_that_is_a_setting() {
    // output/classifica-modelli/RAPPORTO.md, «Regola della RAM»: 34.5 % of the Mac, at least 8 GB.
    assert!(near(default_reserve_gb(68.72), 23.71));
    assert!(near(default_reserve_gb(17.18), 8.0));
    assert!(near(budget_gb(gib(64), None), 45.01));
    assert!(near(budget_gb(gib(32), None), 22.51));
    assert!(near(budget_gb(gib(16), None), 9.18));
    assert!(near(budget_gb(gib(128), None), 90.03));
    assert!(near(budget_gb(gib(64), Some(20.0)), 48.72));
    // Unreadable memory or a reserve larger than the Mac leaves nothing, never a negative budget.
    assert_eq!(budget_gb(0, None), 0.0);
    assert_eq!(budget_gb(gib(32), Some(99.0)), 0.0);
    // A nonsense setting falls back to the default.
    assert!(near(budget_gb(gib(64), Some(-3.0)), 45.01));
}

#[test]
fn on_64_gb_light_and_heavy_with_two_slots_are_resident_and_the_documents_model_is_not() {
    let plan = Plan::new(mac64(), &pinned(3).entries);
    let resident: Vec<(Role, u32)> = plan.resident.iter().map(|r| (r.role, r.slots)).collect();
    assert_eq!(resident, vec![(Role::Light, 1), (Role::Heavy, 2)]);
    assert!(near(plan.resident_gb(), 40.05));
    assert!(plan.is_resident("qwen3.5-9b") && plan.is_resident("qwen3.6-35b-coding"));
    assert!(!plan.is_resident("qwen3.8-27b") && !plan.is_resident("qwen3-vl-8b") && !plan.is_resident("qwen3-embedding-4b"));
    assert_eq!(plan.slots_for(Role::Heavy), Some(2));
}

#[test]
fn on_32_gb_light_and_documents_are_resident_and_heavy_is_not() {
    let plan = Plan::new(budget_gb(gib(32), Some(16.0)), &pinned(3).entries);
    let resident: Vec<(Role, u32)> = plan.resident.iter().map(|r| (r.role, r.slots)).collect();
    // Heavy (25.35) does not fit the 18.36 GB budget even alone; documents (3.77) fit beside Light.
    assert_eq!(resident, vec![(Role::Light, 1), (Role::Embedding, 1)]);
    assert_eq!(plan.slots_for(Role::Heavy), None);
}

#[test]
fn on_128_gb_or_with_a_smaller_reserve_heavy_takes_three_slots_and_documents_stay_too() {
    let plan = Plan::new(budget_gb(gib(64), Some(20.0)), &pinned(3).entries);
    let resident: Vec<(Role, u32)> = plan.resident.iter().map(|r| (r.role, r.slots)).collect();
    assert_eq!(resident, vec![(Role::Light, 1), (Role::Heavy, 3), (Role::Embedding, 1)]);
    assert!(near(plan.resident_gb(), 47.43));
    // 128 GB: Medium stays too, with its margin and the others' (the levels that fit stay together).
    let plan = Plan::new(budget_gb(gib(128), None), &pinned(3).entries);
    let resident: Vec<(Role, u32)> = plan.resident.iter().map(|r| (r.role, r.slots)).collect();
    assert_eq!(resident, vec![(Role::Light, 1), (Role::Heavy, 3), (Role::Embedding, 1), (Role::Medium, 1)]);
}

#[test]
fn heavy_never_takes_more_slots_than_its_cap() {
    let plan = Plan::new(budget_gb(gib(128), None), &pinned(1).entries);
    assert_eq!(plan.slots_for(Role::Heavy), Some(1));
}

#[test]
fn medium_fits_beside_light_alone_but_not_beside_the_residents() {
    let plan = Plan::new(mac64(), &pinned(3).entries);
    // Light + Heavy at two slots loaded: 1.18 GB left of 41.23.
    assert!(near(plan.free_gb(40.05, 0.0), 1.18));
    assert!(!plan.fits(26.56, 40.05, 0.0));
    // Light alone: 30.14 left.
    assert!(plan.fits(26.56, 11.09, 0.0));
    // An idle Vision model (26.73) that would leave counts as freed room.
    assert!(plan.fits(26.56, 11.09 + 26.73, 26.73));
}

#[test]
fn the_note_says_in_italian_what_did_not_fit_and_who_answers() {
    let plan = Plan::new(mac64(), &pinned(3).entries);
    let note = plan.stand_in_note(Role::Medium, 26.56, 1.18, Role::Heavy);
    assert_eq!(
        note,
        "_Arc Medium non entra adesso in memoria accanto ai modelli che restano caricati (servono 26,6 GB, ne restano 1,2 dei 41,2 per i modelli): rispondo con Arc Heavy._\n\n"
    );
    let reason = plan.refusal(Role::Vision, 26.73, 1.18);
    assert_eq!(reason, "Il modello Immagini non entra adesso in memoria accanto ai modelli che restano caricati (servono 26,7 GB, ne restano 1,2 dei 41,2 per i modelli). Non lo carico per non mandare il Mac in swap: aspetto che un modello non residente lasci la memoria. Riprova tra qualche minuto.");
}

#[test]
fn the_router_never_evicts_by_count() {
    // `--models-max 0`: no count limit, only the host unloads (llama-server b11960: 0 = unlimited).
    let a = router_args(&RouterConfig { port: 1, preset: "/p.ini".into(), models_max: earendel_engine::settings::Settings::default().models_max(), memory_margin_mib: 2048, slot_save_path: None });
    let i = a.iter().position(|x| x == "--models-max").unwrap();
    assert_eq!(a[i + 1], "0");
}

#[test]
fn a_model_marked_for_mlock_keeps_its_weights_in_memory_and_only_that_one() {
    use earendel_engine::catalog::Entry;
    use earendel_engine::store::{Origin, Resolved};
    let resolved = |name: &str, role: Role, mlock: bool| {
        let mut entry = Entry::new(name, role, "r", "t", &"ab".repeat(32));
        entry.mlock = mlock;
        Resolved { entry, model: format!("/m/{name}").into(), model_hex: String::new(), projector: None, params: Default::default(), origin: Origin::Own, size: 0, draft: None }
    };
    let ini = earendel_engine::preset::preset_ini(&[resolved("qwen3.5:9b", Role::Light, true), resolved("qwen3.6:35b-coding", Role::Heavy, false)]);
    let light = ini.split("[qwen3.6-35b-coding]").next().unwrap();
    assert!(light.contains("[qwen3.5-9b]") && light.contains("load-mode = mmap+mlock"), "{ini}");
    assert_eq!(ini.matches("load-mode").count(), 1, "{ini}");
}

#[test]
fn a_resident_that_waits_for_memory_says_what_it_waits_for() {
    let plan = Plan::new(budget_gb(gib(64), None), &pinned(3).entries);
    let w = earendel_engine::plan::Wait { need_gb: 30.35, available_gb: 22.1, swap_growth_gb: None };
    assert_eq!(
        plan.wait_note(Role::Heavy, &w, Role::Light),
        "_Arc Heavy aspetta che il Mac liberi memoria (servono 30,4 GB compreso il margine, macOS ne ha liberi 22,1): rispondo con Arc Light._\n\n"
    );
    assert!(plan.wait_reason(Role::Heavy, &w).ends_with("Non lo carico per non mandare il Mac in swap: si carica da solo appena c'è spazio."));
    let grew = earendel_engine::plan::Wait { swap_growth_gb: Some(2.0), available_gb: 37.7, ..w };
    assert_eq!(plan.wait_why(Role::Heavy, &grew), "Arc Heavy aspetta che il Mac liberi memoria: lo swap è cresciuto di 2,0 GB di recente (servono 30,4 GB compreso il margine, macOS ne ha liberi 37,7)");
}

/// final28b: engine.log read «qwen3-embedding-4b not loaded: Il modello Documenti non entra adesso in
/// memoria…» with Earendel in Italian. The chat's note follows the app's language; engine.log is read
/// by whoever debugs it beside its other lines, so its copy of the note is English in either.
#[test]
fn the_note_s_engine_log_line_is_english_in_either_language() {
    use earendel_engine::policy::Note;
    let note = Note { asked: Role::Embedding, need_gb: 3.77, left_gb: 0.0, swap_growth_gb: Some(1.3), resident: false, waited_long: false };
    earendel_i18n::FORCED.with(|c| c.set(Some(false)));
    let chat = note.why(41.23);
    let log = note.log_line(41.23);
    earendel_i18n::FORCED.with(|c| c.set(None));
    assert!(chat.starts_with("Il modello Documenti non entra adesso in memoria"), "{chat}");
    assert_eq!(log, "The model Documenti does not fit in memory right now: swap grew by 1.3 GB recently (it needs 3.8 GB, 0.0 are left)");
    assert!(earendel_i18n::FORCED.with(|c| c.get()).is_none(), "the language is given back");
}
