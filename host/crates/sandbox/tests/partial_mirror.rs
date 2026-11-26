//! The mirror as a first start leaves it (2026-11-26: the notary refused the mirror inside the app,
//! so the engine downloads it after the first chat, Python first): an ecosystem is there or not on
//! its own, `status.json` says how far each download is, and every user asks for its own.
//!
//! One test in its own binary: it sets EARENDEL_OFFLINE_PACKAGES, which every Workspace reads.
use std::path::{Path, PathBuf};

use earendel_sandbox::runs::Input;
use earendel_sandbox::workspace::{HostConfig, Workspace};
use serde_json::{json, Value};

fn python() -> String {
    ["/opt/homebrew/bin/python3", "/usr/bin/python3"].iter().find(|p| Path::new(p).exists()).expect("python3").to_string()
}

fn temp(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("earendel-partial-mirror-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::canonicalize(dir).unwrap()
}

fn open(root: &Path) -> Workspace {
    Workspace::new(root, &HostConfig { python: python(), support_dir: None }).unwrap()
}

/// A full mirror the wheels for this test's Python are copied from: `EARENDEL_TEST_MIRROR_SOURCE`,
/// else the developer's support folder.
fn source_wheels(tag: &str) -> Option<PathBuf> {
    let dir = std::env::var_os("EARENDEL_TEST_MIRROR_SOURCE").map(PathBuf::from).or_else(|| {
        Some(PathBuf::from(std::env::var("HOME").ok()?).join("Library/Application Support/Earendel/offline-packages"))
    })?;
    dir.join("python").join(tag).is_dir().then_some(dir)
}

#[test]
fn each_ecosystem_of_the_mirror_stands_on_its_own() {
    // Downloading, nothing in place yet: the answer says how far, in a sentence for the person.
    let mirror = temp("op");
    std::fs::write(mirror.join("status.json"), json!({"python": {"state": "downloading", "percent": 40}}).to_string()).unwrap();
    std::env::set_var("EARENDEL_OFFLINE_PACKAGES", &mirror);
    let mut workspace = open(&temp("p1"));
    let answer = workspace.install_offline("pandas", "pip", None, 60.0).unwrap();
    assert_eq!(answer["reason"], "package_mirror_downloading", "{answer}");
    let detail = answer["detail"].as_str().unwrap();
    assert!(detail.contains("40%") && detail.contains("pandas") && detail.contains("Python"), "{answer}");
    // No status file and nothing in place: the mirror is not there.
    std::fs::remove_file(mirror.join("status.json")).unwrap();
    let answer = workspace.install_offline("pandas", "pip", None, 60.0).unwrap();
    assert_eq!(answer["reason"], "package_mirror_unavailable", "{answer}");

    // Python in place, crates still queued: pip installs from the wheels alone.
    let tag = if python().contains("3.15") || std::fs::canonicalize(python()).unwrap().to_string_lossy().contains("3.15") { "cp315" } else { "cp312" };
    let Some(source) = source_wheels(tag) else {
        eprintln!("no developer mirror to copy the {tag} wheels from: the wheels-only half skipped");
        return;
    };
    let wheels = mirror.join("python").join(tag);
    std::fs::create_dir_all(wheels.parent().unwrap()).unwrap();
    assert!(std::process::Command::new("/bin/cp").args(["-cR"]).arg(source.join("python").join(tag)).arg(&wheels).status().unwrap().success());
    std::fs::write(wheels.join(".verified"), "test").unwrap();
    let mut manifest: Value = serde_json::from_slice(&std::fs::read(source.join("manifest.json")).unwrap()).unwrap();
    manifest.as_object_mut().unwrap().retain(|key, _| key == "python");
    std::fs::write(mirror.join("manifest.json"), manifest.to_string()).unwrap();
    std::fs::write(mirror.join("status.json"), json!({"python": {"state": "ready", "percent": 100}, "cargo": {"state": "queued", "percent": 0}}).to_string()).unwrap();
    let mut workspace = open(&temp("p2"));
    let answer = workspace.install_offline("pandas", "pip", None, 300.0).unwrap();
    assert_eq!(answer["ok"], true, "{answer}");
    let used = workspace.run_shell(Some("build/venv/bin/python -c 'import pandas; print(pandas.DataFrame({\"a\": [1, 2]}).a.sum())'"), None, 120.0, &Input::None).unwrap();
    assert!(used.ok && used.stdout.trim() == "3", "{used:?}");
    // Crates: queued says so, with the sentence; no status at all says the mirror is not there.
    let answer = workspace.install_offline("serde", "cargo", None, 60.0).unwrap();
    assert_eq!(answer["reason"], "package_mirror_downloading", "{answer}");
    assert!(answer["detail"].as_str().unwrap().contains("Rust"), "{answer}");
    std::fs::write(mirror.join("status.json"), json!({"python": {"state": "ready", "percent": 100}}).to_string()).unwrap();
    let answer = workspace.install_offline("serde", "cargo", None, 60.0).unwrap();
    assert_eq!(answer["reason"], "package_mirror_unavailable", "{answer}");
    let answer = workspace.install_offline("express", "npm", None, 60.0).unwrap();
    assert!(["package_mirror_unavailable", "missing_node"].contains(&answer["reason"].as_str().unwrap()), "{answer}");
    // A Cargo project with a dependency, and no crates here: cargo_build says the crates are missing.
    let mut rust = open(&temp("r"));
    rust.write_file("Cargo.toml", "[package]\nname = \"p\"\nversion = \"0.1.0\"\nedition = \"2021\"\n\n[dependencies]\nserde_json = \"1\"\n").unwrap();
    rust.write_file("src/main.rs", "fn main() {}\n").unwrap();
    let built = rust.run("cargo_build", "", None, 300.0).unwrap();
    assert!(!built.ok, "{built:?}");
    if !["missing_rustc", "missing_macos_sdk", "cargo_disabled_untrusted_build_scripts"].contains(&built.reason.as_deref().unwrap_or("")) {
        assert_eq!(built.reason.as_deref(), Some("package_mirror_unavailable"), "{built:?}");
    }
    let _ = std::fs::remove_dir_all(&mirror);
}
