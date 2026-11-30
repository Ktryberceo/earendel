//! The offline toolchain pack (M2): pinned Node, Rust and ffmpeg that
//! `scripts/prepare_toolchains.py` installs into `~/Library/Application Support/Earendel/toolchains`
//! (or the folder `EARENDEL_TOOLCHAINS` names). A tool its `manifest.json` lists is preferred over
//! one found on `PATH` (Homebrew, rustup), so a Mac without either builds with the same versions
//! and Arc's builds never depend on what else is installed.
//!
//! The preparation verified every archive against a pinned SHA-256; here a listed tool counts only
//! when its path is relative, stays inside the pack after resolving links, is an executable file
//! and still has the size the manifest recorded. Anything else falls back to the host's search.

use std::path::{Component, Path, PathBuf};

use serde_json::Value;

use crate::policy::PyPath;
use crate::sweep::py_realpath;
use crate::workspace::{executable_file, home};

/// The environment variable that moves the pack (tests, the offline installer's dry run).
pub const ENV: &str = "EARENDEL_TOOLCHAINS";
/// The manifest's file name inside the pack.
pub const MANIFEST: &str = "manifest.json";
/// The manifest schema this host reads.
pub const SCHEMA: u64 = 1;
/// The tools a pack may provide. `sandbox-exec`, `clang` and the SDK always come from macOS.
pub const PACK_TOOLS: &[&str] = &["rustc", "cargo", "node", "ffmpeg", "ffprobe"];

/// The pack folder: `$EARENDEL_TOOLCHAINS`, else `~/Library/Application Support/Earendel/toolchains`.
/// The curated offline libraries (ambiente-offline, 2026-11-25): `EARENDEL_OFFLINE_PACKAGES`, else
/// `$EARENDEL_SUPPORT_DIR/offline-packages`, else the support folder's; only when its crate mirror is
/// there; else the copy the app ships beside the host (`Contents/Resources/offline-packages`, see
/// [`bundled_offline_packages`]). Read only for jobs: the sandbox never writes in it.
pub fn offline_packages() -> Option<PathBuf> {
    mirror(&mirror_dir()).or_else(|| bundled_offline_packages(&std::env::current_exe().ok()?))
}

/// Where the mirror is or will be: `EARENDEL_OFFLINE_PACKAGES`, else `$EARENDEL_SUPPORT_DIR/offline-packages`,
/// else the support folder's. The engine downloads into it after the first chat and keeps
/// `status.json` there (first start, 2026-11-26).
pub fn mirror_dir() -> PathBuf {
    let from_env = |key: &str| std::env::var_os(key).filter(|v| !v.is_empty()).map(PathBuf::from);
    from_env("EARENDEL_OFFLINE_PACKAGES")
        .or_else(|| from_env("EARENDEL_SUPPORT_DIR").map(|d| d.join("offline-packages")))
        .unwrap_or_else(|| PathBuf::from(PyPath::new(&home()).join("Library/Application Support/Earendel/offline-packages").as_string()))
}

/// A mirror counts when any of its ecosystems is in place; each user then asks for its own
/// ([`has_ecosystem`]): the first start downloads the Python wheels first, the rest later.
fn mirror(dir: &Path) -> Option<PathBuf> {
    let dir = std::fs::canonicalize(dir).ok()?;
    let python = std::fs::read_dir(dir.join("python")).ok().is_some_and(|tags| {
        tags.flatten().any(|tag| python_ready(&dir, &tag.path()))
    });
    (python || has_ecosystem(&dir, "cargo") || has_ecosystem(&dir, "npm")).then_some(dir)
}

/// `offline-packages/status.json`: `{"python": {"state", "percent"}, ...}` as the engine writes it
/// (`queued`, `downloading`, `paused`, `failed`, `ready`); `Null` when there is none.
pub fn mirror_status(dir: &Path) -> Value {
    std::fs::read(dir.join("status.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null)
}

/// A Python wheel folder is usable: the download marked it complete (`.verified`, written last), or
/// no download tracks Python here (a mirror made by scripts/offline-packages.sh).
pub fn python_ready(dir: &Path, wheels: &Path) -> bool {
    wheels.is_dir() && (wheels.join(".verified").is_file() || mirror_status(dir).get("python").is_none())
}

/// The crates (`cargo/vendor`) or the npm cache (`npm/cache`) are in place. Python is per
/// interpreter: [`crate::offline::wheelhouse`].
pub fn has_ecosystem(dir: &Path, ecosystem: &str) -> bool {
    match ecosystem {
        "cargo" => dir.join("cargo/vendor").is_dir(),
        "npm" => dir.join("npm/cache").is_dir(),
        _ => false,
    }
}

/// The mirror the app ships (first-install review, 2026-11-26: a person's Mac has no support-folder
/// mirror, so no pandas, Express or crates): `offline-packages` beside a host that runs from an app
/// bundle's `Contents/Resources` (scripts/offline-packages-bundle.sh copies it there, verified).
pub fn bundled_offline_packages(exe: &Path) -> Option<PathBuf> {
    let exe = std::fs::canonicalize(exe).ok()?;
    let resources = exe.parent()?;
    let contents = resources.parent()?;
    let in_bundle = resources.file_name()? == "Resources"
        && contents.file_name()? == "Contents"
        && contents.parent()?.extension().is_some_and(|e| e == "app");
    if !in_bundle {
        return None;
    }
    mirror(&resources.join("offline-packages"))
}

/// The offline mirror's packages of `ecosystem` («npm», «python», «crates», the keys of its
/// `manifest.json`) whose name is a word of `text`, as «name version», in the manifest's order, at most
/// `max`. Job 2026-11-29 (20261129T221332791Z-fab8adc4) spent five turns finding out that express and
/// jest were in the mirror.
pub fn mirror_packages_named(manifest: &Value, ecosystem: &str, text: &str, max: usize) -> Vec<String> {
    let words: std::collections::BTreeSet<String> = text
        .split(|c: char| !(c.is_alphanumeric() || matches!(c, '-' | '_' | '.' | '@' | '/')))
        .map(|w| w.trim_matches('.').to_lowercase())
        .filter(|w| w.len() > 1)
        .collect();
    let rows: Vec<&Value> = match &manifest[ecosystem] {
        Value::Array(rows) => rows.iter().collect(),
        // python: one list per interpreter tag.
        Value::Object(tags) => tags.values().filter_map(Value::as_array).flatten().collect(),
        _ => Vec::new(),
    };
    let mut out: Vec<String> = Vec::new();
    for row in rows {
        let (Some(name), Some(version)) = (row["name"].as_str(), row["version"].as_str()) else { continue };
        let entry = format!("{name} {version}");
        if row["ok"] != Value::Bool(false) && words.contains(&name.to_lowercase()) && !out.contains(&entry) {
            out.push(entry);
            if out.len() >= max {
                break;
            }
        }
    }
    out
}

/// The pack folder: `$EARENDEL_TOOLCHAINS`, else `$EARENDEL_SUPPORT_DIR/toolchains`, else the support
/// folder's. The engine downloads Node into `<its support folder>/toolchains` (engine/src/mirror.rs),
/// and its support folder follows `EARENDEL_SUPPORT_DIR`, as [`mirror_dir`] does.
pub fn pack_dir() -> PathBuf {
    pack_dir_from(std::env::var_os(ENV), std::env::var_os("EARENDEL_SUPPORT_DIR"), &home())
}

fn pack_dir_from(toolchains: Option<std::ffi::OsString>, support: Option<std::ffi::OsString>, home: &str) -> PathBuf {
    let set = |v: Option<std::ffi::OsString>| v.filter(|v| !v.is_empty()).map(PathBuf::from);
    set(toolchains)
        .or_else(|| set(support).map(|d| d.join("toolchains")))
        .unwrap_or_else(|| PathBuf::from(PyPath::new(home).join("Library/Application Support/Earendel/toolchains").as_string()))
}

/// The resolved path of `name` in the pack at `root`, when the manifest lists it and it passes
/// the checks above.
pub fn pack_tool(root: &Path, name: &str) -> Option<String> {
    if !PACK_TOOLS.contains(&name) {
        return None;
    }
    let manifest: Value = serde_json::from_slice(&std::fs::read(root.join(MANIFEST)).ok()?).ok()?;
    if manifest.get("schema").and_then(Value::as_u64) != Some(SCHEMA) {
        return None;
    }
    let row = manifest.get("tools")?.get(name)?;
    let relative = Path::new(row.get("path")?.as_str()?);
    let bytes = row.get("bytes")?.as_u64()?;
    if relative.as_os_str().is_empty() || !relative.components().all(|part| matches!(part, Component::Normal(_))) {
        return None;
    }
    let pack = py_realpath(&root.to_string_lossy());
    let resolved = py_realpath(&root.join(relative).to_string_lossy());
    if !resolved.starts_with(&format!("{pack}/")) || !executable_file(&resolved) {
        return None;
    }
    (std::fs::metadata(&resolved).ok()?.len() == bytes).then_some(resolved)
}

/// The folder the sandbox may read for a tool at `path` (already resolved): its first-level
/// folder inside the resolved `pack` (`<pack>/node` for `<pack>/node/bin/node`), or nothing when
/// the tool is not inside the pack.
pub fn pack_read(path: &str, pack: &str) -> Option<String> {
    let rest = path.strip_prefix(pack)?.strip_prefix('/')?;
    let (first, inner) = rest.split_once('/')?;
    if first.is_empty() || first == "." || first == ".." || inner.is_empty() {
        return None;
    }
    Some(format!("{pack}/{first}"))
}

#[cfg(test)]
mod tests {
    /// A first install has no mirror in the support folder: the one the app ships beside the
    /// host is used; a host outside an app bundle, or a bundle without it, has none.
    #[test]
    fn the_mirror_the_app_ships_is_found_beside_the_host() {
        let temp = std::env::temp_dir().join(format!("earendel-bundle-{}", crate::exec::uuid4_hex()));
        let resources = temp.join("Earendel.app/Contents/Resources");
        std::fs::create_dir_all(resources.join("offline-packages/cargo/vendor")).unwrap();
        std::fs::write(resources.join("earendel-host"), b"").unwrap();
        let found = bundled_offline_packages(&resources.join("earendel-host"));
        assert_eq!(found, Some(std::fs::canonicalize(resources.join("offline-packages")).unwrap()));
        std::fs::create_dir_all(temp.join("loose/offline-packages/cargo/vendor")).unwrap();
        std::fs::write(temp.join("loose/earendel-host"), b"").unwrap();
        assert_eq!(bundled_offline_packages(&temp.join("loose/earendel-host")), None, "not in an app bundle");
        std::fs::remove_dir_all(resources.join("offline-packages/cargo")).unwrap();
        assert_eq!(bundled_offline_packages(&resources.join("earendel-host")), None, "a bundle without the mirror");
        let _ = std::fs::remove_dir_all(&temp);
    }

    use super::*;
    use std::os::unix::fs::PermissionsExt;

    struct Temp(PathBuf);

    impl Temp {
        fn new() -> Temp {
            let path = std::env::temp_dir().join(format!("earendel-toolchains-test-{}", &crate::exec::uuid4_hex()[..12]));
            std::fs::create_dir_all(&path).unwrap();
            Temp(path.canonicalize().unwrap())
        }
    }

    impl Drop for Temp {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn executable(path: &Path, body: &[u8]) {
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, body).unwrap();
        std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o755)).unwrap();
    }

    fn manifest(root: &Path, tools: Value) {
        std::fs::write(root.join(MANIFEST), serde_json::to_vec(&serde_json::json!({"schema": 1, "tools": tools})).unwrap()).unwrap();
    }

    /// The engine puts Node in `<support>/toolchains`, its support folder following
    /// `EARENDEL_SUPPORT_DIR`: the host looks in the same place.
    #[test]
    fn the_pack_follows_the_support_folder_as_the_engine_does() {
        let os = |s: &str| Some(std::ffi::OsString::from(s));
        assert_eq!(pack_dir_from(os("/t"), os("/s"), "/Users/p"), PathBuf::from("/t"));
        assert_eq!(pack_dir_from(None, os("/s"), "/Users/p"), PathBuf::from("/s/toolchains"));
        assert_eq!(pack_dir_from(os(""), os(""), "/Users/p"), PathBuf::from("/Users/p/Library/Application Support/Earendel/toolchains"));
        assert_eq!(pack_dir_from(None, None, "/Users/p"), PathBuf::from("/Users/p/Library/Application Support/Earendel/toolchains"));
    }

    #[test]
    fn a_listed_tool_resolves_inside_the_pack() {
        let pack = Temp::new();
        executable(&pack.0.join("node/bin/node"), b"#!/bin/sh\n");
        executable(&pack.0.join("rust/bin/rustc"), b"#!/bin/sh\nexit 0\n");
        manifest(&pack.0, serde_json::json!({
            "node": {"path": "node/bin/node", "bytes": 10},
            "rustc": {"path": "rust/bin/rustc", "bytes": 17},
        }));
        assert_eq!(pack_tool(&pack.0, "node"), Some(pack.0.join("node/bin/node").to_string_lossy().into_owned()));
        assert_eq!(pack_tool(&pack.0, "rustc"), Some(pack.0.join("rust/bin/rustc").to_string_lossy().into_owned()));
        // Listed nowhere: the host searches PATH as before.
        assert_eq!(pack_tool(&pack.0, "ffmpeg"), None);
    }

    #[test]
    fn no_pack_or_an_unreadable_manifest_means_no_pack_tool() {
        let pack = Temp::new();
        assert_eq!(pack_tool(&pack.0.join("missing"), "node"), None);
        assert_eq!(pack_tool(&pack.0, "node"), None);
        std::fs::write(pack.0.join(MANIFEST), b"{not json").unwrap();
        assert_eq!(pack_tool(&pack.0, "node"), None);
        executable(&pack.0.join("node/bin/node"), b"#!/bin/sh\n");
        std::fs::write(pack.0.join(MANIFEST), br#"{"schema": 2, "tools": {"node": {"path": "node/bin/node", "bytes": 10}}}"#).unwrap();
        assert_eq!(pack_tool(&pack.0, "node"), None, "an unknown schema is not trusted");
    }

    #[test]
    fn paths_that_leave_the_pack_are_refused() {
        let pack = Temp::new();
        let outside = Temp::new();
        executable(&outside.0.join("node"), b"#!/bin/sh\n");
        std::fs::create_dir_all(pack.0.join("node/bin")).unwrap();
        std::os::unix::fs::symlink(outside.0.join("node"), pack.0.join("node/bin/node")).unwrap();
        let absolute = outside.0.join("node").to_string_lossy().into_owned();
        for path in ["node/bin/node", "../outside/node", absolute.as_str(), "", "node/./bin/../bin/node"] {
            manifest(&pack.0, serde_json::json!({"node": {"path": path, "bytes": 10}}));
            assert_eq!(pack_tool(&pack.0, "node"), None, "{path}");
        }
    }

    #[test]
    fn a_changed_or_non_executable_file_is_refused() {
        let pack = Temp::new();
        executable(&pack.0.join("ffmpeg/bin/ffmpeg"), b"#!/bin/sh\n");
        manifest(&pack.0, serde_json::json!({"ffmpeg": {"path": "ffmpeg/bin/ffmpeg", "bytes": 11}}));
        assert_eq!(pack_tool(&pack.0, "ffmpeg"), None, "size differs from the manifest");
        manifest(&pack.0, serde_json::json!({"ffmpeg": {"path": "ffmpeg/bin/ffmpeg", "bytes": "10"}}));
        assert_eq!(pack_tool(&pack.0, "ffmpeg"), None, "size must be a number");
        manifest(&pack.0, serde_json::json!({"ffmpeg": {"path": "ffmpeg/bin/ffmpeg", "bytes": 10}}));
        assert!(pack_tool(&pack.0, "ffmpeg").is_some());
        std::fs::set_permissions(pack.0.join("ffmpeg/bin/ffmpeg"), std::fs::Permissions::from_mode(0o644)).unwrap();
        assert_eq!(pack_tool(&pack.0, "ffmpeg"), None, "not executable");
        std::fs::remove_file(pack.0.join("ffmpeg/bin/ffmpeg")).unwrap();
        std::fs::create_dir_all(pack.0.join("ffmpeg/bin/ffmpeg")).unwrap();
        assert_eq!(pack_tool(&pack.0, "ffmpeg"), None, "a directory is not a tool");
    }

    #[test]
    fn the_readable_folder_is_the_tools_own_folder_inside_the_pack() {
        assert_eq!(pack_read("/p/tc/node/bin/node", "/p/tc"), Some("/p/tc/node".into()));
        assert_eq!(pack_read("/p/tc/ffmpeg/bin/ffprobe", "/p/tc"), Some("/p/tc/ffmpeg".into()));
        for outside in ["/Users/x/bin/node", "/p/tcx/node/bin/node", "/p/tc/node", "/p/tc/../x/bin/node", "/p/tc//bin/node"] {
            assert_eq!(pack_read(outside, "/p/tc"), None, "{outside}");
        }
    }

    #[test]
    fn only_pack_tools_are_ever_taken_from_the_pack() {
        let pack = Temp::new();
        executable(&pack.0.join("bin/sandbox-exec"), b"#!/bin/sh\n");
        executable(&pack.0.join("bin/python3"), b"#!/bin/sh\n");
        manifest(&pack.0, serde_json::json!({
            "sandbox-exec": {"path": "bin/sandbox-exec", "bytes": 10},
            "python3": {"path": "bin/python3", "bytes": 10},
            "clang": {"path": "bin/python3", "bytes": 10},
        }));
        for name in ["sandbox-exec", "python3", "clang", "rustup"] {
            assert_eq!(pack_tool(&pack.0, name), None, "{name}");
        }
    }

    /// The board-games request named express and jest; the mirror's other packages stay out.
    #[test]
    fn the_mirror_packages_a_request_names() {
        let manifest = serde_json::json!({
            "npm": [{"name": "@jest/core", "version": "30.5.2", "ok": true}, {"name": "express", "version": "5.3.0", "ok": true},
                    {"name": "jest", "version": "30.5.2", "ok": true}, {"name": "supertest", "version": "7.3.2", "ok": true}],
            "python": {"cp312": [{"name": "Flask", "version": "3.1.3", "ok": true}], "cp315": [{"name": "Flask", "version": "3.1.3", "ok": true}]}
        });
        let request = "Set up a small Node service with Express where friends can lend each other board games. Write jest tests that call the real routes.";
        assert_eq!(mirror_packages_named(&manifest, "npm", request, 12), vec!["express 5.3.0", "jest 30.5.2"]);
        assert_eq!(mirror_packages_named(&manifest, "python", "A flask app.", 12), vec!["Flask 3.1.3"]);
        assert!(mirror_packages_named(&manifest, "crates", request, 12).is_empty());
    }
}
