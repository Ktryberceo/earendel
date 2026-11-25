//! `memory_mode` in model-engine.json (output/memoria-modelli, 2026-11-23): «two» keeps Light loaded beside
//! the level that works (today's default); «one» keeps only that level, so it gets the whole budget and
//! a lighter compression (Inkling 2 Mini Q8_0: 38.82 GB at 256K, llama-server's measure); «auto» is
//! «one» when Light does not fit beside the largest level.

use std::time::{Duration, Instant};

use earendel_engine::catalog::{memory_gb, Catalog, Role};
use earendel_engine::plan::{budget_gb, MemoryMode, Plan};
use earendel_engine::policy::{Action, Decision, Model, Policy, Reading, View};
use earendel_engine::role_files;
use earendel_engine::settings::Settings;

fn gib(n: u64) -> u64 {
    n * 1024 * 1024 * 1024
}

#[test]
fn the_setting_reads_two_one_and_auto_and_defaults_to_auto() {
    let dir = std::env::temp_dir().join(format!("earendel-memory-mode-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let file = dir.join("model-engine.json");
    for (text, mode) in [(r#"{"memory_mode": "one"}"#, MemoryMode::One), (r#"{"memory_mode": "auto"}"#, MemoryMode::Auto),
                         (r#"{"memory_mode": "two"}"#, MemoryMode::Two), (r#"{"memory_mode": "tre"}"#, MemoryMode::Auto), ("{}", MemoryMode::Auto)] {
        std::fs::write(&file, text).unwrap();
        assert_eq!(Settings::read(&file).memory_mode, mode, "{text}");
    }
    let _ = std::fs::remove_dir_all(&dir);
    assert_eq!(Settings::default().memory_mode, MemoryMode::Auto, "by the Mac's memory (2026-11-25)");
}

#[test]
fn auto_is_one_only_when_light_does_not_fit_beside_the_largest_level() {
    let budget = budget_gb(gib(64), None);
    // Arc's own Q8_0 levels (2026-11-25): Light 6.5 + Heavy 42.11, each with 1.5 GB (51.6), do not fit 45.01.
    assert!(MemoryMode::Auto.one_model(budget, &Catalog::pinned().entries));
    // The Q4_K_M levels of before: Light 11.09 + Heavy 25.35 (Medium 26.56), with margins 40.65, fit.
    let mut c = Catalog::pinned();
    for e in &mut c.entries {
        e.memory_gb = match e.role {
            Role::Light => Some((11.09, 0.0)),
            Role::Medium => Some((26.56, 0.0)),
            Role::Heavy => Some((25.35, 3.61)),
            _ => e.memory_gb,
        };
    }
    assert!(!MemoryMode::Auto.one_model(budget, &c.entries));
    // Inkling 2 Mini Q8_0 as Heavy: 38.82 + 11.09 do not fit.
    c.entries.iter_mut().find(|e| e.role == Role::Heavy).unwrap().memory_gb = Some((38.82, 0.0));
    assert!(MemoryMode::Auto.one_model(budget, &c.entries));
    assert!(MemoryMode::One.one_model(budget, &Catalog::pinned().entries));
    assert!(!MemoryMode::Two.one_model(budget, &c.entries));
    // 128 GB: everything fits beside Light.
    assert!(!MemoryMode::Auto.one_model(budget_gb(gib(128), None), &c.entries));
}

#[test]
fn with_one_model_light_is_not_resident_and_heavy_has_the_whole_budget() {
    let budget = budget_gb(gib(64), None);
    let mut c = Catalog::pinned();
    c.entries.iter_mut().find(|e| e.role == Role::Heavy).unwrap().memory_gb = Some((38.82, 0.0));
    let plan = Plan::with_mode(budget, &c.entries, true);
    let roles: Vec<Role> = plan.resident.iter().map(|r| r.role).collect();
    assert_eq!(roles, vec![Role::Heavy, Role::Embedding], "no Light; the documents model (3.77) fits beside 38.8 GB in 45.0");
    let two = Plan::with_mode(budget, &c.entries, false);
    assert_eq!(two.resident.first().map(|r| r.role), Some(Role::Light), "two keeps today's plan");
}

#[test]
fn use_for_measures_a_level_without_light_in_one_model_mode() {
    let m = gib(64);
    assert!((role_files::room_gb_for(Role::Heavy, m, true) - budget_gb(m, None)).abs() < 1e-9);
    assert!((role_files::room_gb_for(Role::Heavy, m, false) - (budget_gb(m, None) - memory_gb(Role::Light, 1))).abs() < 1e-9);
    assert!(role_files::fits_for(Role::Heavy, 38.82, m, true) && !role_files::fits_for(Role::Heavy, 38.82, m, false));
}

fn model(id: &str, role: Role, gb: f64, loaded: bool, resident: bool) -> Model {
    Model { id: id.into(), role, gb, cpu_gb: 0.0, loaded, busy: false, resident, kept: resident, projector: false, last_used: None }
}

fn view(light_loaded: bool, heavy_loaded: bool) -> View {
    View {
        budget_gb: Some(41.23),
        models: vec![model("light", Role::Light, 11.09, light_loaded, false), model("heavy", Role::Heavy, 38.82, heavy_loaded, true)],
        reading: Reading { strict_gb: Some(60.0), macos_gb: Some(60.0), swap_growth_gb: None },
        light_held: false,
    }
}

#[test]
fn with_one_model_light_s_requests_go_to_the_loaded_level_and_light_never_comes_back() {
    let now = Instant::now();
    let mut p = Policy::with_mode(Duration::from_secs(300), true);
    assert!(p.light_yields(), "Light yields from the start");
    // The classifier asks Light: the loaded Heavy answers, nothing loads or leaves.
    match p.admit(&view(false, true), "light", false, false, now) {
        Decision::Use { id, unload, .. } => assert_eq!((id.as_str(), unload.len()), ("heavy", 0)),
        d => panic!("{d:?}"),
    }
    // Nothing loaded yet: Heavy loads for it, not Light.
    match p.admit(&view(false, false), "light", false, false, now) {
        Decision::Use { id, .. } => assert_eq!(id, "heavy"),
        d => panic!("{d:?}"),
    }
    // A preload of Light waits for ever, and the reaper never brings Light back beside Heavy.
    assert!(matches!(p.admit(&view(false, true), "light", true, true, now), Decision::Defer(None)));
    let later = now + Duration::from_secs(3600);
    assert_eq!(p.tick(&view(false, true), later), None);
    assert!(!matches!(p.tick(&view(false, false), later), Some(Action::Load { ref id, .. }) if id == "light"));
    // Two keeps today's behaviour: Light is not yielding before anything happened.
    assert!(!Policy::with_mode(Duration::from_secs(300), false).light_yields());
}

/// 2026-11-24: this Mac's `memory_reserve_gb` 23.719 gives a 45 GB budget. A 42.1 GB Heavy file plans with
/// one slot in «one» and fits «Usa per» within that budget; since 2026-11-25 the default reserve (34.5 %)
/// gives the same budget, where the old 40 % (41.2) refused it.
#[test]
fn a_configured_reserve_plans_a_heavy_file_the_default_would_refuse() {
    let budget = budget_gb(gib(64), Some(23.719));
    assert!((budget - 45.0).abs() < 0.01, "{budget}");
    let mut c = Catalog::pinned();
    c.entries.iter_mut().find(|e| e.role == Role::Heavy).unwrap().memory_gb = Some((42.1, 4.7));
    let plan = Plan::with_mode(budget, &c.entries, true);
    let heavy = plan.resident.iter().find(|r| r.role == Role::Heavy).expect("Heavy resident");
    assert_eq!((heavy.slots, (heavy.gb * 10.0).round() / 10.0), (1, 42.1));
    assert!(role_files::fits_in(Role::Heavy, 42.1, budget, true));
    assert!(role_files::fits_in(Role::Heavy, 42.1, budget_gb(gib(64), None), true), "the default 45.0 holds it");
    assert!(!role_files::fits_in(Role::Heavy, 42.1, budget_gb(gib(64), Some(27.49)), true), "the old 41.2 refused it");
}

/// 2026-11-24, lavori-veloci «trottola» (output/lavori-veloci-live/qwen38-trottola-engine.log): in
/// «one» a level kept loaded answered for the level asked. Here the other way: Medium (the person's
/// file, kept, 38.0 GB) is loaded and idle and a request names Heavy, the resident. In «one» only one
/// level is in memory, so the asked one replaces the idle one; before, Medium answered as Heavy.
#[test]
fn with_one_model_the_asked_level_replaces_an_idle_kept_level() {
    let mut medium = model("medium", Role::Medium, 38.0, true, false);
    medium.kept = true;
    let v = View {
        budget_gb: Some(45.0),
        models: vec![model("heavy", Role::Heavy, 25.4, false, true), medium],
        reading: Reading { strict_gb: Some(2.0), macos_gb: Some(10.0), swap_growth_gb: None },
        light_held: true,
    };
    let mut p = Policy::with_mode(Duration::from_secs(60), true);
    let d = p.admit(&v, "heavy", false, false, Instant::now());
    assert_eq!(d, Decision::Use { id: "heavy".into(), unload: vec!["medium".into()], note: None });
    // «two» too since collaudo-app build 20: the level asked gets its model, the idle previous one leaves.
    let d = Policy::with_mode(Duration::from_secs(60), false).admit(&v, "heavy", false, false, Instant::now());
    assert_eq!(d, Decision::Use { id: "heavy".into(), unload: vec!["medium".into()], note: None });
}

/// The trottola's own case: Heavy resident with 3 slots (32.6 GB), loaded and idle, and the job names
/// Medium (38.0 GB). With room once Heavy leaves, Heavy leaves and Medium loads, also when the caller
/// did not mark the request as the person's choice.
#[test]
fn with_one_model_an_idle_resident_level_leaves_for_the_asked_one() {
    let v = View {
        budget_gb: Some(45.0),
        models: vec![model("heavy", Role::Heavy, 32.6, true, true), model("medium", Role::Medium, 38.0, false, false)],
        reading: Reading { strict_gb: Some(2.0), macos_gb: Some(11.0), swap_growth_gb: None },
        light_held: true,
    };
    let mut p = Policy::with_mode(Duration::from_secs(60), true);
    for explicit in [true, false] {
        let d = p.admit(&v, "medium", explicit, false, Instant::now());
        assert_eq!(d, Decision::Use { id: "medium".into(), unload: vec!["heavy".into()], note: None }, "explicit {explicit}");
        assert_eq!(p.room_for(&v, "medium", explicit), vec!["heavy".to_string()], "explicit {explicit}");
    }
    // The trottola's numbers: macOS read 10.3 beside Heavy, so 10.3 + 32.6 = 42.9 GB once it leaves,
    // short of 38.0 + the 5 GB margin. The asked level does not fit even alone: the resident was not
    // what kept it out, the reading was. Heavy answers, and the note says so.
    let short = View { reading: Reading { strict_gb: Some(2.0), macos_gb: Some(10.3), swap_growth_gb: None }, ..v.clone() };
    let d = p.admit(&short, "medium", true, false, Instant::now());
    assert!(matches!(&d, Decision::Use { id, unload, note: Some(n) } if id == "heavy" && unload.is_empty() && (n.left_gb - 37.9).abs() < 1e-6), "{d:?}");
}

/// collaudo-app build 8 (2026-11-24): in «one» Light loaded for the classifier at the start
/// («qwen3.5-9b loads for a request (11.1 GB …)») while Heavy waited for memory: Light is outside the
/// plan, so its request took the path of a model the person chose and loaded beside nothing. In
/// «one» Light never loads: its request is Heavy's, which waits or is refused with Heavy's numbers.
#[test]
fn with_one_model_light_never_loads_even_when_heavy_does_not_fit_yet() {
    let now = Instant::now();
    let mut v = view(false, false);
    // Heavy (38.8 GB) does not fit in what macOS has free now; Light (11.1) would.
    v.reading = Reading { strict_gb: Some(20.0), macos_gb: Some(20.0), swap_growth_gb: None };
    let mut one = Policy::with_mode(Duration::from_secs(600), true);
    for explicit in [true, false] {
        match one.admit(&v, "light", explicit, false, now) {
            Decision::Use { id, .. } => assert_ne!(id, "light", "explicit {explicit}: Light loaded in «one»"),
            Decision::Refuse(n) => assert_eq!(n.asked, Role::Heavy, "the refusal is Heavy's: {n:?}"),
            Decision::Defer(_) => {}
        }
    }
    // «two» is unchanged: Light loads for its request.
    let mut two = Policy::with_mode(Duration::from_secs(600), false);
    assert!(matches!(two.admit(&v, "light", true, false, now), Decision::Use { ref id, .. } if id == "light"));
}

/// 2026-11-25, founder: the three levels are three models the person chooses, one at a time on 64 GB.
/// In «one» the person's own chat on Light (`chosen`) takes the place of the idle level loaded, as
/// Medium and Heavy do; the classifier's calls (not chosen) and a preload never load Light, and while a
/// job holds Light out its requests go to the level loaded.
#[test]
fn with_one_model_a_chosen_light_replaces_the_idle_level_and_the_classifier_does_not() {
    let now = Instant::now();
    let mut p = Policy::with_mode(Duration::from_secs(300), true);
    let v = view(false, true);
    let d = p.admit_level(&v, "light", true, true, false, now);
    assert_eq!(d, Decision::Use { id: "light".into(), unload: vec!["heavy".into()], note: None });
    assert!(p.take_log().iter().any(|l| l.contains("light chosen by the person: it takes the place of the level loaded")));
    // The classifier's call: the loaded Heavy answers, nothing leaves.
    match p.admit_level(&v, "light", false, true, false, now) {
        Decision::Use { id, unload, .. } => assert_eq!((id.as_str(), unload.len()), ("heavy", 0)),
        d => panic!("{d:?}"),
    }
    // A preload of Light waits for ever (collaudo-app build 8: Light at the start).
    assert!(matches!(p.admit_level(&v, "light", true, true, true, now), Decision::Defer(None)));
    // A job holds Light out: the person's message goes to the loaded Heavy.
    let job = View { light_held: true, ..v.clone() };
    assert!(matches!(p.admit_level(&job, "light", true, true, false, now), Decision::Use { ref id, .. } if id == "heavy"));
    // A busy Heavy never leaves: the loaded level answers.
    let mut busy = v.clone();
    busy.models[1].busy = true;
    assert!(matches!(p.admit_level(&busy, "light", true, true, false, now), Decision::Use { ref id, ref unload, .. } if id == "heavy" && unload.is_empty()));
    // Nothing loaded: the chosen Light loads, not Heavy.
    assert_eq!(p.admit_level(&view(false, false), "light", true, true, false, now), Decision::Use { id: "light".into(), unload: vec![], note: None });
    // «two» is unchanged: `chosen` does not move a loaded Heavy for Light.
    let mut two = Policy::with_mode(Duration::from_secs(300), false);
    assert_eq!(two.admit_level(&v, "light", true, true, false, now), two.admit(&v, "light", true, false, now));
}

/// After the person switched to Medium or Light in «one», nothing brings Heavy (the resident) back
/// beside it, even with room for both: one level at a time, no preload of the others.
#[test]
fn with_one_model_no_other_level_comes_back_beside_the_chosen_one() {
    let later = Instant::now() + Duration::from_secs(7200);
    for (id, role, gb) in [("medium", Role::Medium, 32.7), ("light", Role::Light, 6.5)] {
        let v = View {
            budget_gb: Some(200.0),
            models: vec![model(id, role, gb, true, false), model("heavy", Role::Heavy, 42.1, false, true)],
            reading: Reading { strict_gb: Some(150.0), macos_gb: Some(150.0), swap_growth_gb: None },
            light_held: false,
        };
        let mut p = Policy::with_mode(Duration::from_secs(60), true);
        assert_eq!(p.tick(&v, later), None, "{id} loaded: Heavy stays out");
        // «two» on the same Mac: Heavy comes back beside it, as today.
        let mut two = Policy::with_mode(Duration::from_secs(60), false);
        assert!(matches!(two.tick(&v, later), Some(Action::Load { ref id, .. }) if id == "heavy"), "{id}: «two»");
        // With no level loaded Heavy, the resident, loads again in «one».
        let empty = View { models: vec![model(id, role, gb, false, false), model("heavy", Role::Heavy, 42.1, false, true)], ..v.clone() };
        assert!(matches!(p.tick(&empty, later), Some(Action::Load { ref id, .. }) if id == "heavy"));
    }
}

/// One level at a time also with room for two: a request for Medium in «one» sends the idle Heavy away
/// even when both would fit (a 128 GB Mac set to «one»).
#[test]
fn with_one_model_a_level_that_loads_sends_the_idle_one_away_even_with_room() {
    let v = View {
        budget_gb: Some(90.0),
        models: vec![model("heavy", Role::Heavy, 42.1, true, true), model("medium", Role::Medium, 32.7, false, false)],
        reading: Reading { strict_gb: Some(80.0), macos_gb: Some(80.0), swap_growth_gb: None },
        light_held: false,
    };
    let mut p = Policy::with_mode(Duration::from_secs(60), true);
    assert_eq!(p.admit(&v, "medium", true, false, Instant::now()), Decision::Use { id: "medium".into(), unload: vec!["heavy".into()], note: None });
    let mut two = Policy::with_mode(Duration::from_secs(60), false);
    assert_eq!(two.admit(&v, "medium", true, false, Instant::now()), Decision::Use { id: "medium".into(), unload: vec![], note: None }, "«two»: beside it");
}

/// collaudo-app build 20, default setup («two», roles {}), 02:45 (output/collaudo-app/out/b20a-0241-engine.log):
/// the person chatted on Medium (Heavy «unloaded explicitly to make room for qwen3.8-27b»), then asked
/// Heavy for a job. The job held Light out; Medium (26.6 GB, kept) stayed loaded and Heavy «is waiting
/// for the Mac to free memory (it needs 30.4 GB including the margin, macOS has 20.0 free);
/// qwen3.8-27b answers», five times, and the job ended local_model_invalid in 46 s. The level asked gets
/// its model: the idle previous level leaves for it.
#[test]
fn the_level_asked_replaces_the_idle_previous_level_in_two_as_in_one() {
    let mut medium = model("qwen3.8-27b", Role::Medium, 26.6, true, false);
    medium.kept = true;
    let v = View {
        budget_gb: Some(45.0),
        models: vec![model("qwen3.5-9b", Role::Light, 11.1, false, true), model("qwen3.6-35b-coding", Role::Heavy, 25.4, false, true), medium],
        reading: Reading { strict_gb: Some(0.0), macos_gb: Some(20.0), swap_growth_gb: None },
        light_held: true,
    };
    let mut two = Policy::with_mode(Duration::from_secs(600), false);
    let d = two.admit(&v, "qwen3.6-35b-coding", false, false, Instant::now());
    assert_eq!(d, Decision::Use { id: "qwen3.6-35b-coding".into(), unload: vec!["qwen3.8-27b".into()], note: None });
}

/// A job's level that cannot load even once the idle levels left is refused with the reason, never
/// answered by another level: a job run by a model it did not ask for fails without saying why.
#[test]
fn a_job_s_level_that_cannot_load_is_refused_not_answered_by_another_level() {
    let mut medium = model("qwen3.8-27b", Role::Medium, 26.6, true, false);
    medium.busy = true;
    let v = View {
        budget_gb: Some(45.0),
        models: vec![model("qwen3.5-9b", Role::Light, 11.1, false, true), model("qwen3.6-35b-coding", Role::Heavy, 25.4, false, true), medium],
        reading: Reading { strict_gb: Some(0.0), macos_gb: Some(20.0), swap_growth_gb: None },
        light_held: true,
    };
    let mut two = Policy::with_mode(Duration::from_secs(600), false);
    match two.admit(&v, "qwen3.6-35b-coding", false, false, Instant::now()) {
        Decision::Refuse(n) => assert_eq!(n.asked, Role::Heavy),
        d => panic!("another level answered the job: {d:?}"),
    }
}

/// The RAM rule measured by classifica-modelli (output/classifica-modelli/RAPPORTO.md, «Regola della
/// RAM»): need = Metal cost with MTP + 1.5 GB, budget = RAM − 34.5 % (at least 8 GB); two models only
/// when Light and the largest level fit together. Measured on this Mac at 256K, q8_0 KV: Heavy Qwen3.6
/// 35B-A3B Q8_0 + MTP 42.11 GB, Medium Gemma 4 26B-A4B Q8_0 + MTP 32.67; Light Qwen3.5 4B Q8_0 + MTP
/// 6.5 at 32K (the context it is measured at).
#[test]
fn auto_follows_the_measured_ram_rule_from_16_to_128_gb() {
    let mut c = Catalog::pinned();
    for e in &mut c.entries {
        e.memory_gb = match e.role {
            Role::Light => Some((6.5, 0.0)),
            Role::Medium => Some((32.67, 0.0)),
            Role::Heavy => Some((42.11, 2.9)),
            _ => e.memory_gb,
        };
    }
    for (gib_ram, budget, one) in [(16, 9.18, true), (32, 22.51, true), (64, 45.01, true), (128, 90.03, false)] {
        let b = budget_gb(gib(gib_ram), None);
        assert!((b - budget).abs() < 0.01, "{gib_ram} GB: budget {b}");
        assert_eq!(MemoryMode::Auto.one_model(b, &c.entries), one, "{gib_ram} GB");
    }
    // 64 GB: Heavy alone (43.6 with its margin) fits the budget; with Light (8.0) it does not.
    let b = budget_gb(gib(64), None);
    let plan = Plan::with_mode(b, &c.entries, true);
    assert_eq!(plan.resident.iter().find(|r| r.role == Role::Heavy).map(|r| r.slots), Some(1));
    // 128 GB: Light, Heavy and Medium stay loaded together, each with its margin.
    let plan = Plan::with_mode(budget_gb(gib(128), None), &c.entries, false);
    let roles: Vec<Role> = plan.resident.iter().map(|r| r.role).collect();
    assert!(roles.contains(&Role::Light) && roles.contains(&Role::Heavy) && roles.contains(&Role::Medium), "{roles:?}");
}
