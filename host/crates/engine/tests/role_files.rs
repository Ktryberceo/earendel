//! «Usa per Light/Medium/Heavy» (role_files.rs): a GGUF file takes a level's place, checked and
//! measured from the file itself, saved in model-engine.json, applied to the level's entry and
//! resolved by the store; one that is not GGUF or does not fit is refused. Small synthetic GGUF
//! files only: no model is downloaded or loaded.

use earendel_engine::catalog::{entry_memory_gb, Catalog, Role};
use earendel_engine::role_files::{self, RoleFile};
use earendel_engine::store::{Origin, Store};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("role-files-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

/// A GGUF v3 with no tensors and these metadata (u32 numbers and strings), then `pad` bytes.
fn gguf(path: &Path, meta: &[(&str, Value)], pad: usize) {
    let mut b = b"GGUF".to_vec();
    b.extend(3u32.to_le_bytes());
    b.extend(0u64.to_le_bytes());
    b.extend((meta.len() as u64).to_le_bytes());
    for (k, v) in meta {
        b.extend((k.len() as u64).to_le_bytes());
        b.extend(k.as_bytes());
        match v {
            Value::String(s) => {
                b.extend(8u32.to_le_bytes());
                b.extend((s.len() as u64).to_le_bytes());
                b.extend(s.as_bytes());
            }
            Value::Number(n) => {
                b.extend(4u32.to_le_bytes());
                b.extend((n.as_u64().unwrap() as u32).to_le_bytes());
            }
            _ => unreachable!(),
        }
    }
    b.extend(vec![0u8; pad]);
    std::fs::write(path, b).unwrap();
}

fn model(path: &Path, ctx: u64) {
    gguf(path, &[("general.architecture", json!("llama")), ("llama.context_length", json!(ctx)), ("llama.block_count", json!(32)),
                 ("llama.attention.head_count_kv", json!(8)), ("llama.attention.key_length", json!(128))], 4096);
}

#[test]
fn a_gguf_is_checked_measured_and_given_to_its_level() {
    let dir = scratch("check");
    let file = RoleFile { gguf: dir.join("m.gguf"), mmproj: None };
    model(&file.gguf, 131_072);
    let checked = role_files::check(&file, "q8_0", 1, 262_144).unwrap();
    assert_eq!((checked.architecture.as_str(), checked.ctx), ("llama", 131_072), "its own context, at most Earendel's");
    // 32 layers × 8 heads × (128+128) × 2 bytes / 2 × 131072 tokens × 34/32 (q8_0).
    let kv = 32.0 * 8.0 * 256.0 * 131_072.0 * 34.0 / 32.0 / 1e9;
    assert!((checked.gb_per_slot - kv).abs() < 1e-6 && (checked.gb - (checked.bytes as f64 / 1e9 + kv + role_files::BUFFERS_GB)).abs() < 1e-6, "{checked:?}");

    let mut catalog = Catalog::pinned();
    let heavy = catalog.entries.iter_mut().find(|e| e.role == Role::Heavy).unwrap();
    role_files::apply(heavy, &file, &checked);
    assert!(!heavy.mtp && !heavy.needs_projector && heavy.ctx == 131_072);
    assert!((entry_memory_gb(heavy, 2) - (checked.gb + checked.gb_per_slot)).abs() < 1e-9, "memory from the file, per slot");
    let resolved = Store::new(dir.join("own"), None).resolve(heavy).unwrap();
    assert_eq!((resolved.model, resolved.origin, resolved.size), (file.gguf.clone(), Origin::File, std::fs::metadata(&file.gguf).unwrap().len()));
    let _ = std::fs::remove_dir_all(&dir);
}

/// collaudo-app 2026-11-24: Qwen3.6 35B Q8_0 with its MTP head, chosen with «Usa per», ran without
/// MTP because a level's own file always had it off. A file whose GGUF declares next-token
/// prediction layers (`<arch>.nextn_predict_layers`, the head `--spec-type draft-mtp` reads from the
/// same file) keeps MTP; a file without them still has it off.
#[test]
fn a_level_file_with_an_mtp_head_decodes_with_it() {
    let dir = scratch("mtp");
    let with = RoleFile { gguf: dir.join("mtp.gguf"), mmproj: None };
    gguf(&with.gguf, &[("general.architecture", json!("qwen35moe")), ("qwen35moe.context_length", json!(262_144)), ("qwen35moe.block_count", json!(41)),
                       ("qwen35moe.attention.head_count_kv", json!(2)), ("qwen35moe.attention.key_length", json!(256)), ("qwen35moe.nextn_predict_layers", json!(1))], 4096);
    let without = RoleFile { gguf: dir.join("plain.gguf"), mmproj: None };
    model(&without.gguf, 131_072);
    let mut catalog = Catalog::pinned();
    let heavy = catalog.entries.iter_mut().find(|e| e.role == Role::Heavy).unwrap();
    let checked = role_files::check(&with, "q8_0", 1, 262_144).unwrap();
    role_files::apply(heavy, &with, &checked);
    assert!(heavy.mtp, "{checked:?}");
    let checked = role_files::check(&without, "q8_0", 1, 262_144).unwrap();
    role_files::apply(heavy, &without, &checked);
    assert!(!heavy.mtp);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn what_is_not_gguf_or_too_big_is_refused() {
    let dir = scratch("refuse");
    std::fs::write(dir.join("x.gguf"), b"not a model").unwrap();
    let not = RoleFile { gguf: dir.join("x.gguf"), mmproj: None };
    assert!(role_files::check(&not, "q8_0", 1, 262_144).unwrap_err().contains("GGUF"));
    let real = RoleFile { gguf: dir.join("m.gguf"), mmproj: Some(dir.join("p.gguf")) };
    model(&real.gguf, 262_144);
    gguf(real.mmproj.as_ref().unwrap(), &[("general.architecture", json!("llama"))], 0);
    assert!(role_files::check(&real, "q8_0", 1, 262_144).unwrap_err().contains("proiettore"), "a projector must be one");
    // 64 GiB: 41,2 GB for the models; Heavy beside Light has about 30.
    assert!(role_files::fits(Role::Heavy, 29.0, 64 << 30) && !role_files::fits(Role::Heavy, 31.0, 64 << 30));
    assert!(role_files::fits(Role::Light, 40.0, 64 << 30), "Light has the whole budget");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn the_choice_is_saved_beside_the_engines_other_settings_and_read_back() {
    let dir = scratch("save");
    let settings = dir.join("model-engine.json");
    std::fs::write(&settings, r#"{"engine": "embedded", "kv_cache": "q8_0"}"#).unwrap();
    let file = RoleFile { gguf: dir.join("m.gguf"), mmproj: None };
    role_files::save(&settings, Role::Medium, Some(&file)).unwrap();
    let saved: Value = serde_json::from_slice(&std::fs::read(&settings).unwrap()).unwrap();
    assert_eq!((saved["engine"].clone(), saved["roles"]["medium"]["gguf"].clone()), (json!("embedded"), json!(file.gguf)));
    let read = earendel_engine::settings::Settings::read(&settings);
    assert_eq!(read.roles, vec![(Role::Medium, file.clone())]);
    role_files::save(&settings, Role::Medium, None).unwrap();
    assert!(earendel_engine::settings::Settings::read(&settings).roles.is_empty(), "back to Arc's own model");
    // «Torna al modello di Arc» keeps the other keys: the engine chosen stays the one chosen.
    let saved: Value = serde_json::from_slice(&std::fs::read(&settings).unwrap()).unwrap();
    assert_eq!((saved["engine"].clone(), saved["kv_cache"].clone()), (json!("embedded"), json!("q8_0")));
    // Without a file it writes no engine, so the bundled engine stays the choice.
    let fresh = dir.join("fresh.json");
    role_files::save(&fresh, Role::Heavy, None).unwrap();
    assert_eq!(earendel_engine::settings::choose(&fresh, None), earendel_engine::settings::Choice::Embedded);
    // A relative path or a non-GGUF name is never read as a choice.
    assert!(role_files::read(&json!({"roles": {"heavy": {"gguf": "m.gguf"}, "light": {"gguf": "/x/m.bin"}}})).is_empty());
    let _ = std::fs::remove_dir_all(&dir);
}

/// Inkling 2 Mini (2026-11-23): its KV heads are a per-layer array, so the formula has no shape, and
/// llama-server's own measure found 27.3 GB of compute buffers at 256K with ubatch 512 beside 17.1 GB of
/// weights and 4.7 GB of cache (49 GB; the formula's guess would have been about 23). The buffers grow
/// with ubatch × context: at ubatch 128 it takes 28.6 GB and keeps 256K. With a measure, the level gets
/// the largest context that fits its room, at the largest ubatch that fits there.
#[test]
fn a_measured_file_keeps_the_full_context_with_a_smaller_ubatch() {
    let dir = scratch("measured");
    let file = RoleFile { gguf: dir.join("m.gguf"), mmproj: None };
    gguf(&file.gguf, &[("general.architecture", json!("inkling2_loop")), ("inkling2_loop.context_length", json!(1_048_576))], 4096);
    let asked = std::sync::Mutex::new(Vec::new());
    // The measures of 2026-11-23: weights 17.12 GB, cache 4.7 GB at 256K, compute 27.3 GB at 256K and ubatch 512.
    let measure = |_: &RoleFile, kv: &str, tried: &[(u32, u32)]| -> Result<Vec<role_files::Measured>, String> {
        asked.lock().unwrap().push((kv.to_string(), tried.to_vec()));
        Ok(tried.iter().map(|&(ctx, ubatch)| {
            let share = f64::from(ctx) / 262_144.0;
            let context_gb = 4.7 * share;
            role_files::Measured { ctx, ubatch, gb: 17.12 + context_gb + 27.3 * f64::from(ubatch) / 512.0 * share, context_gb }
        }).collect())
    };
    let room = 41.2 - 11.09;
    let checked = role_files::check_measured(&file, "q8_0", 262_144, Some(room), Some(&measure)).unwrap();
    assert_eq!(asked.lock().unwrap().clone(), vec![("q8_0".to_string(), vec![(262_144, 512), (262_144, 256), (262_144, 128)])],
               "the full context first, at each ubatch; nothing smaller once one fits");
    assert_eq!((checked.ctx, checked.ubatch), (262_144, Some(128)), "256K beside Light, with ubatch 128");
    assert!((checked.gb - 28.645).abs() < 0.01 && role_files::fits(Role::Heavy, checked.gb, 64 << 30), "{checked:?}");
    // Applied to the level: the router's preset gets its ubatch.
    let mut catalog = Catalog::pinned();
    let heavy = catalog.entries.iter_mut().find(|e| e.role == Role::Heavy).unwrap();
    role_files::apply(heavy, &file, &checked);
    assert_eq!((heavy.ctx, heavy.ubatch), (262_144, Some(128)));
    // Room for the preset's ubatch: none is set (the router's 512).
    assert_eq!(role_files::check_measured(&file, "q8_0", 262_144, None, Some(&measure)).unwrap().ubatch, None);
    // Less room: a smaller context, at the largest ubatch that fits there.
    let tight = role_files::check_measured(&file, "q8_0", 262_144, Some(25.0), Some(&measure)).unwrap();
    assert_eq!((tight.ctx, tight.ubatch), (131_072, Some(128)), "{tight:?}");
    // The level's own context setting bounds the file: Heavy set to 64K measures 64K and less.
    let set = role_files::check_measured(&file, "q8_0", 65_536, Some(room), Some(&measure)).unwrap();
    assert_eq!((set.ctx, set.ubatch), (65_536, None));
    // Nothing fits: the smallest measure, which the level's own check then refuses.
    let none = role_files::check_measured(&file, "q8_0", 262_144, Some(10.0), Some(&measure)).unwrap();
    assert!(none.ctx == 32_768 && none.ubatch == Some(128) && none.gb > 10.0, "{none:?}");
    // A model trained for less is measured at its own context first.
    let small = RoleFile { gguf: dir.join("s.gguf"), mmproj: None };
    model(&small.gguf, 40_960);
    asked.lock().unwrap().clear();
    assert_eq!(role_files::check_measured(&small, "q8_0", 262_144, Some(room), Some(&measure)).unwrap().ctx, 40_960);
    assert_eq!(asked.lock().unwrap()[0].1, vec![(40_960, 512), (40_960, 256), (40_960, 128)]);
    // Without a measure (no llama-server): the formula, which has no shape for this file.
    assert!(role_files::check_measured(&file, "q8_0", 262_144, Some(room), None).unwrap_err().contains("attenzione"));
    let _ = std::fs::remove_dir_all(&dir);
}

/// Live: `EARENDEL_LIVE_MEASURE=<llama-server>|<model.gguf>[|<mmproj.gguf>] cargo test -p earendel-engine
/// --test role_files live_measure -- --ignored --nocapture`. Prints llama-server's own measure.
#[test]
#[ignore]
fn live_measure() {
    let Ok(spec) = std::env::var("EARENDEL_LIVE_MEASURE") else { return };
    let parts: Vec<&str> = spec.split('|').collect();
    let file = RoleFile { gguf: PathBuf::from(parts[1]), mmproj: parts.get(2).map(PathBuf::from) };
    let tried: Vec<(u32, u32)> = role_files::CONTEXTS.iter().flat_map(|&c| role_files::UBATCHES.iter().map(move |&u| (c, u))).collect();
    let measured = role_files::measure_with_server(Path::new(parts[0]), &file, "q8_0", &tried).unwrap();
    for m in &measured {
        println!("{m:?}");
    }
    let measure = |f: &RoleFile, kv: &str, c: &[(u32, u32)]| role_files::measure_with_server(Path::new(parts[0]), f, kv, c);
    let checked = role_files::check_measured(&file, "q8_0", 262_144, Some(role_files::room_gb(Role::Heavy, 64 << 30)), Some(&measure)).unwrap();
    println!("chosen for Heavy on 64 GiB: {checked:?}");
}
