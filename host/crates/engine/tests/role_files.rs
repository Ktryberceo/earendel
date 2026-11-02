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
