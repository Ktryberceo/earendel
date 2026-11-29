//! The package mirror, fetched after the first chat (2026-11-26: the notary refused it inside the app,
//! 374 unsigned `.so` in the wheels, 12 binaries in npm's cache): the pinned wheels from PyPI into the
//! layout the sandbox reads (`offline-packages/python/cp312`, `manifest.json`), with a status file the
//! sandbox reads to say how far. A local server and two tiny fake wheels.

use earendel_engine::mirror;
use earendel_engine::pieces::Unpack;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;
use std::path::PathBuf;
use std::sync::atomic::AtomicBool;

fn scratch(name: &str) -> PathBuf {
    static N: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let n = N.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    let dir = std::env::temp_dir().join(format!("mirror-{name}-{}-{n}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn sha(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

fn serve(files: Vec<(&'static str, Vec<u8>)>) -> String {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            let mut reader = BufReader::new(stream.try_clone().unwrap());
            let mut first = String::new();
            let _ = reader.read_line(&mut first);
            let path = first.split_whitespace().nth(1).unwrap_or("/").to_string();
            loop {
                let mut line = String::new();
                if reader.read_line(&mut line).unwrap_or(0) == 0 || line == "\r\n" {
                    break;
                }
            }
            let mut out = stream;
            match files.iter().find(|(p, _)| *p == path) {
                Some((_, data)) => {
                    let _ = write!(out, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", data.len());
                    let _ = out.write_all(data);
                }
                None => {
                    let _ = write!(out, "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                }
            }
        }
    });
    base
}

fn sources(base: &str, a: &[u8], b: &[u8]) -> Value {
    json!([
        {"name": "pandas", "version": "3.1.1", "file": "pandas-3.1.1-cp312-cp312-macosx_11_0_arm64.whl", "url": format!("{base}/pandas.whl"), "size": a.len(), "sha256": sha(a), "license": "BSD-3-Clause"},
        {"name": "six", "version": "1.17.0", "file": "six-1.17.0-py2.py3-none-any.whl", "url": format!("{base}/six.whl"), "size": b.len(), "sha256": sha(b), "license": "MIT"},
    ])
}

#[test]
fn the_shipped_python_sources_are_every_pinned_wheel_with_its_pin() {
    let piece = mirror::python_piece().expect("the app carries the wheels' sources");
    let pins = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../../scripts/offline-packages/python/wheels-cp312.txt")).unwrap();
    let pinned: Vec<(String, String)> = pins.lines().filter_map(|l| {
        let file = l.split('#').nth(1)?.split('|').next()?.trim().to_string();
        let sha = l.split("--hash=sha256:").nth(1)?.split_whitespace().next()?.to_string();
        Some((file, sha))
    }).collect();
    assert_eq!(piece.files.len(), pinned.len());
    for (file, sha) in &pinned {
        let f = piece.files.iter().find(|f| &f.name == file).unwrap_or_else(|| panic!("{file} has no source"));
        assert_eq!(&f.sha256, sha, "{file}: the source's SHA-256 is the pin");
        assert!(f.url.starts_with("https://files.pythonhosted.org/"), "{}", f.url);
        assert_eq!(f.unpack, Unpack::Plain);
    }
    assert_eq!(piece.place.as_deref(), Some("offline-packages/python/cp312"));
    assert_eq!(piece.id, "packages-python");
}

#[test]
fn the_wheels_land_where_the_sandbox_reads_them_with_their_manifest() {
    let (a, b) = (b"pandas wheel".to_vec(), b"six wheel".to_vec());
    let base = serve(vec![("/pandas.whl", a.clone()), ("/six.whl", b.clone())]);
    let piece = mirror::python_piece_from(&sources(&base, &a, &b)).unwrap();
    let support = scratch("support");
    // A crate mirror already there keeps its manifest rows.
    std::fs::create_dir_all(support.join("offline-packages")).unwrap();
    std::fs::write(support.join("offline-packages/manifest.json"), json!({"crates": [{"name": "serde", "version": "1.0.0", "license": "MIT", "ok": true}]}).to_string()).unwrap();
    piece.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    mirror::finished(&support, &piece).unwrap();
    let wheels = support.join("offline-packages/python/cp312");
    assert_eq!(std::fs::read(wheels.join("pandas-3.1.1-cp312-cp312-macosx_11_0_arm64.whl")).unwrap(), a);
    assert_eq!(std::fs::read(wheels.join("six-1.17.0-py2.py3-none-any.whl")).unwrap(), b);
    let m: Value = serde_json::from_slice(&std::fs::read(support.join("offline-packages/manifest.json")).unwrap()).unwrap();
    assert_eq!(m["python"]["cp312"][0], json!({"name": "pandas", "version": "3.1.1", "file": "pandas-3.1.1-cp312-cp312-macosx_11_0_arm64.whl", "license": "BSD-3-Clause", "ok": true}));
    assert_eq!(m["crates"][0]["name"], "serde", "the other ecosystems' rows stay");
    assert_eq!(mirror::status(&support)["python"], json!({"state": "ready", "percent": 100}));
    // A second run finds them in place and downloads nothing (the server is gone for it).
    let offline = mirror::python_piece_from(&sources("http://127.0.0.1:1", &a, &b)).unwrap();
    offline.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
}

/// The sandbox reads `offline-packages/status.json` to say how far the libraries are («the Python
/// libraries are still downloading (40%)»), never an internal reason.
#[test]
fn the_status_file_says_how_far_each_ecosystem_is() {
    let support = scratch("status");
    assert_eq!(mirror::status(&support), json!({}));
    mirror::set_status(&support, "python", "downloading", 40.6).unwrap();
    mirror::set_status(&support, "cargo", "queued", 0.0).unwrap();
    assert_eq!(mirror::status(&support), json!({"python": {"state": "downloading", "percent": 40}, "cargo": {"state": "queued", "percent": 0}}));
}

/// The crates: each pinned `.crate` from static.crates.io, unpacked into `cargo/vendor` as `cargo vendor
/// --versioned-dirs` leaves it (with `.cargo-checksum.json`), the folder appearing only whole (the sandbox
/// takes any `cargo/vendor` as ready). Real cargo builds a project against it offline.
#[test]
fn the_crates_land_in_a_vendor_folder_cargo_builds_from_offline() {
    let src = scratch("crate-src");
    std::fs::create_dir_all(src.join("tinyfake-0.1.0/src")).unwrap();
    std::fs::write(src.join("tinyfake-0.1.0/Cargo.toml"), "[package]\nname = \"tinyfake\"\nversion = \"0.1.0\"\nedition = \"2021\"\n").unwrap();
    std::fs::write(src.join("tinyfake-0.1.0/src/lib.rs"), "pub fn answer() -> u32 { 42 }\n").unwrap();
    assert!(std::process::Command::new("/usr/bin/tar").args(["-czf", "tinyfake-0.1.0.crate", "tinyfake-0.1.0"]).current_dir(&src).status().unwrap().success());
    let archive = std::fs::read(src.join("tinyfake-0.1.0.crate")).unwrap();
    let base = serve(vec![("/tinyfake-0.1.0.crate", archive.clone())]);
    let sources = json!([{"name": "tinyfake", "version": "0.1.0", "url": format!("{base}/tinyfake-0.1.0.crate"), "size": archive.len(), "sha256": sha(&archive)}]);
    let piece = mirror::cargo_piece_from(&sources).unwrap();
    assert_eq!((piece.id.as_str(), piece.place.as_deref()), ("packages-cargo", Some("offline-packages/cargo/vendor")));
    let support = scratch("crate-support");
    piece.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    mirror::finished(&support, &piece).unwrap();
    let vendor = support.join("offline-packages/cargo/vendor");
    assert!(!support.join("offline-packages/cargo/vendor.partial").exists(), "the staging folder is gone");
    let sums: Value = serde_json::from_slice(&std::fs::read(vendor.join("tinyfake-0.1.0/.cargo-checksum.json")).unwrap()).unwrap();
    assert_eq!(sums["package"], sha(&archive));
    assert_eq!(sums["files"]["src/lib.rs"], sha(b"pub fn answer() -> u32 { 42 }\n"));
    assert_eq!(piece.located(&support), Some(vendor.clone()));
    let m: Value = serde_json::from_slice(&std::fs::read(support.join("offline-packages/manifest.json")).unwrap()).unwrap();
    assert_eq!(m["crates"][0]["name"], "tinyfake");
    assert_eq!(mirror::status(&support)["cargo"]["state"], "ready");
    // Real cargo, offline, with the vendor folder as crates.io (as the sandbox runs it).
    let cargo = ["/opt/homebrew/bin/cargo", "/usr/local/bin/cargo"].iter().map(PathBuf::from).chain(std::env::var_os("CARGO").map(PathBuf::from)).find(|p| p.exists());
    let Some(cargo) = cargo else { return eprintln!("no cargo: build check skipped") };
    let app = scratch("crate-app");
    std::fs::create_dir_all(app.join("src")).unwrap();
    std::fs::write(app.join("Cargo.toml"), "[package]\nname = \"app\"\nversion = \"0.1.0\"\nedition = \"2021\"\n[dependencies]\ntinyfake = \"0.1.0\"\n").unwrap();
    std::fs::write(app.join("src/main.rs"), "fn main() { println!(\"{}\", tinyfake::answer()); }\n").unwrap();
    let out = std::process::Command::new(&cargo)
        .args(["build", "--offline", "--config", "source.crates-io.replace-with=\"earendel-offline\"", "--config", &format!("source.earendel-offline.directory=\"{}\"", vendor.display())])
        .env("CARGO_TARGET_DIR", app.join("target"))
        .current_dir(&app)
        .output()
        .unwrap();
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
}

/// One real download of the mirror's pieces into `EARENDEL_REAL_MIRROR_DIR` (a temporary folder, never
/// the person's): `cargo test -p earendel-engine --test mirror real_ -- --ignored --nocapture`
/// (`EARENDEL_REAL_MIRROR_PIECES=node` or `=rust` for one toolchain alone).
#[test]
#[ignore]
fn real_download_of_the_mirror_into_a_temporary_folder() {
    let Some(dir) = std::env::var_os("EARENDEL_REAL_MIRROR_DIR").map(PathBuf::from) else { return };
    let which = std::env::var("EARENDEL_REAL_MIRROR_PIECES").unwrap_or_else(|_| "python,npm,cargo".into());
    for piece in [mirror::python_piece(), mirror::npm_piece(), mirror::cargo_piece(), mirror::node_piece(), mirror::rust_piece()].into_iter().flatten() {
        if !which.split(',').any(|w| piece.id.ends_with(w)) {
            continue;
        }
        let started = std::time::Instant::now();
        piece.fetch(&dir, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
        mirror::finished(&dir, &piece).unwrap();
        eprintln!("{}: {} files, {:.1} MB downloaded in {:.0} s into {}", piece.id, piece.files.len(), piece.total() as f64 / 1e6, started.elapsed().as_secs_f64(), piece.dir(&dir).display());
        assert_eq!(piece.located(&dir), Some(piece.dir(&dir)));
    }
}

/// The real nodejs.org archive (a copy already on disk, e.g. nvm's
/// `~/.nvm/.cache/bin/node-v24.19.0-darwin-arm64/node-v24.19.0-darwin-arm64.tar.xz`), checked against the
/// shipped pin, served from 127.0.0.1 and taken through the engine's own piece mechanism into
/// `EARENDEL_REAL_MIRROR_DIR/toolchains`; then a Node job runs from it in the workspace sandbox:
/// `node`, npm through the scripts beside it, and the project's `npm test` recipe.
/// `EARENDEL_REAL_NODE_ARCHIVE=<tar.xz> EARENDEL_REAL_MIRROR_DIR=<tmp> EARENDEL_TOOLCHAINS=<tmp>/toolchains
/// cargo test -p earendel-engine --test mirror real_node -- --ignored --nocapture`.
#[test]
#[ignore]
fn real_node_archive_unpacks_and_runs_a_node_job_in_the_sandbox() {
    let (Some(archive), Some(support)) = (std::env::var_os("EARENDEL_REAL_NODE_ARCHIVE"), std::env::var_os("EARENDEL_REAL_MIRROR_DIR")) else { return };
    let (archive, support) = (PathBuf::from(archive), PathBuf::from(support));
    let shipped = mirror::node_piece().unwrap();
    let f = &shipped.files[0];
    let bytes = std::fs::read(&archive).unwrap();
    assert_eq!((bytes.len() as u64, sha(&bytes)), (f.size, f.sha256.clone()), "not the pinned nodejs.org archive");
    let Unpack::TarXz { root, .. } = &f.unpack else { panic!("{:?}", f.unpack) };
    let base = serve(vec![("/node.tar.xz", bytes.clone())]);
    let pin = json!({"version": "24.19.0", "license": "MIT", "root": root, "file": f.name, "url": format!("{base}/node.tar.xz"), "size": f.size, "sha256": f.sha256});
    let piece = mirror::node_piece_from(&pin).unwrap();
    assert_eq!((piece.place.clone(), piece.needs.clone()), (shipped.place.clone(), shipped.needs.clone()));
    piece.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    mirror::finished(&support, &piece).unwrap();
    assert_eq!(piece.located(&support), Some(support.join("toolchains/node")));
    assert_eq!(mirror::status(&support)["node-toolchain"]["state"], "ready");
    let pack = support.join("toolchains");
    let node = earendel_sandbox::toolchains::pack_tool(&pack, "node").expect("the sandbox resolves the real node");
    let version = std::process::Command::new(&node).arg("--version").env("PATH", "/usr/bin:/bin").output().unwrap();
    assert_eq!(String::from_utf8_lossy(&version.stdout).trim(), "v24.19.0");
    let scripts = earendel_sandbox::offline::npm_scripts(&node);
    assert_eq!(scripts.iter().map(|(n, _)| *n).collect::<Vec<_>>(), vec!["npm", "npx"], "npm beside the real node: {scripts:?}");
    let npm = std::process::Command::new(&node).arg(&scripts[0].1).arg("--version").env("PATH", "/usr/bin:/bin").output().unwrap();
    eprintln!("node {node}; npm {} -> {}", scripts[0].1, String::from_utf8_lossy(&npm.stdout).trim());
    assert!(npm.status.success(), "{}", String::from_utf8_lossy(&npm.stderr));

    // A Node job in the workspace sandbox, with the pack as the job's toolchain folder.
    let toolchains = std::env::var_os("EARENDEL_TOOLCHAINS").map(PathBuf::from).expect("EARENDEL_TOOLCHAINS=<EARENDEL_REAL_MIRROR_DIR>/toolchains");
    assert_eq!(std::fs::canonicalize(&toolchains).unwrap(), std::fs::canonicalize(&pack).unwrap());
    let project = std::fs::canonicalize(scratch("real-node-job")).unwrap();
    std::fs::create_dir_all(project.join("test")).unwrap();
    std::fs::write(project.join("package.json"), r#"{"name": "t", "version": "1.0.0", "scripts": {"test": "node --test"}}"#).unwrap();
    std::fs::write(project.join("index.js"), "console.log('sum', 2 + 3);\n").unwrap();
    std::fs::write(project.join("test/sum.test.js"), "const test = require('node:test');\nconst assert = require('node:assert');\ntest('sum', () => assert.strictEqual(2 + 3, 5));\n").unwrap();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"].into_iter().find(|p| std::path::Path::new(p).exists()).unwrap().to_string();
    let mut workspace = earendel_sandbox::workspace::Workspace::new(&project, &earendel_sandbox::workspace::HostConfig { python, support_dir: None }).unwrap();
    let pack_node = std::fs::canonicalize(&node).unwrap().to_string_lossy().into_owned();
    assert_eq!(workspace.recipe_program("node").map(|p| std::fs::canonicalize(p).unwrap().to_string_lossy().into_owned()), Some(pack_node.clone()), "the job's node is the pack's");
    let run = workspace.run_shell(Some("node --version && node index.js && npm --version"), None, 120.0, &earendel_sandbox::runs::Input::None).unwrap();
    eprintln!("run_shell: ok={} {}{}", run.ok, run.stdout, run.stderr);
    assert!(run.ok && run.stdout.contains("v24.19.0") && run.stdout.contains("sum 5"), "{run:?}");
    let npm = workspace.recipe_program("npm");
    eprintln!("recipe npm: {npm:?}");
    assert_eq!(npm, Some(scripts[0].1.clone()), "the recipe's npm is the one beside the pack's node");
    workspace.write_recipe().unwrap();
    let test = workspace.run_recipe("test", None, 120.0).unwrap();
    eprintln!("npm test: ok={} reason={:?}\n{}{}", test.ok, test.reason, test.stdout, test.stderr);
    assert!(test.ok, "{test:?}");
}

/// npm's cache written without npm: the tarball by the lock's sha512 with its index entry, and the
/// registry document from the lock. Real npm then installs the package offline from it.
#[test]
fn the_npm_cache_lets_real_npm_install_offline() {
    let src = scratch("npm-src");
    std::fs::create_dir_all(src.join("package")).unwrap();
    std::fs::write(src.join("package/package.json"), r#"{"name": "tinynpm", "version": "1.2.0", "main": "index.js", "license": "MIT"}"#).unwrap();
    std::fs::write(src.join("package/index.js"), "module.exports = () => 42;\n").unwrap();
    assert!(std::process::Command::new("/usr/bin/tar").args(["-czf", "tinynpm-1.2.0.tgz", "package"]).current_dir(&src).status().unwrap().success());
    let tgz = std::fs::read(src.join("tinynpm-1.2.0.tgz")).unwrap();
    let integrity = {
        use sha2::Sha512;
        let d = Sha512::digest(&tgz);
        format!("sha512-{}", base64(&d))
    };
    let base = serve(vec![("/tinynpm-1.2.0.tgz", tgz.clone())]);
    let resolved = "https://registry.npmjs.org/tinynpm/-/tinynpm-1.2.0.tgz";
    let sources = json!([{"name": "tinynpm", "version": "1.2.0", "url": format!("{base}/tinynpm-1.2.0.tgz"), "resolved": resolved, "size": tgz.len(), "sha256": sha(&tgz), "integrity": integrity}]);
    let lock = json!({"packages": {"": {"name": "x"}, "node_modules/tinynpm": {"version": "1.2.0", "resolved": resolved, "integrity": integrity, "license": "MIT"}}});
    let piece = mirror::npm_piece_from(&sources, &lock).unwrap();
    let support = scratch("npm-support");
    piece.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    mirror::finished(&support, &piece).unwrap();
    let cache = support.join("offline-packages/npm/cache");
    assert!(cache.join("_cacache/index-v5").is_dir() && !support.join("offline-packages/npm/cache.partial").exists());
    assert_eq!(piece.located(&support), Some(cache.clone()));
    assert_eq!(mirror::status(&support)["npm"]["state"], "ready");
    let m: Value = serde_json::from_slice(&std::fs::read(support.join("offline-packages/manifest.json")).unwrap()).unwrap();
    assert_eq!(m["npm"][0]["name"], "tinynpm");
    let npm = std::env::var_os("PATH").and_then(|p| std::env::split_paths(&p).map(|d| d.join("npm")).find(|p| p.exists()));
    let Some(npm) = npm else { return eprintln!("no npm: install check skipped") };
    let app = scratch("npm-app");
    std::fs::write(app.join("package.json"), r#"{"name": "app", "version": "1.0.0", "dependencies": {"tinynpm": "^1.0.0"}}"#).unwrap();
    let out = std::process::Command::new(&npm)
        .args(["install", "--offline", "--no-audit", "--no-fund", "--ignore-scripts", "--cache"]).arg(&cache)
        .current_dir(&app)
        .output()
        .unwrap();
    assert!(out.status.success(), "{}\n{}", String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
    assert_eq!(std::fs::read_to_string(app.join("node_modules/tinynpm/index.js")).unwrap(), "module.exports = () => 42;\n");
}

fn base64(bytes: &[u8]) -> String {
    const B: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for c in bytes.chunks(3) {
        let n = (u32::from(c[0]) << 16) | (u32::from(*c.get(1).unwrap_or(&0)) << 8) | u32::from(*c.get(2).unwrap_or(&0));
        for i in 0..4 {
            out.push(if i <= c.len() { B[((n >> (18 - 6 * i)) & 63) as usize] as char } else { '=' });
        }
    }
    out
}

/// The Node build for a Mac without Node (ROADMAP Now 1): pinned to nodejs.org's own listing.
#[test]
fn the_node_piece_pins_the_official_darwin_arm64_build() {
    let piece = mirror::node_piece().expect("the app carries Node's pin");
    assert_eq!((piece.id.as_str(), piece.place.as_deref(), piece.role()), ("tools-node", Some("toolchains/node"), "packages"));
    assert_eq!(piece.files.len(), 1);
    let f = &piece.files[0];
    assert_eq!(f.url, "https://nodejs.org/dist/v24.19.0/node-v24.19.0-darwin-arm64.tar.xz");
    // nodejs.org/dist/v24.19.0/SHASUMS256.txt and the file's Content-Length, read 2026-11-29.
    assert_eq!((f.size, f.sha256.as_str()), (27162556, "3f1cf157479c1480352083105e13faf9d008ede98e7e157746b6df940d197b94"));
    assert!(matches!(&f.unpack, Unpack::TarXz { root, take } if root == "node-v24.19.0-darwin-arm64" && take.iter().any(|t| t == "lib") && take.iter().any(|t| t == "bin")));
    assert_eq!(piece.title(), "Node.js (24.19.0)");
    assert_eq!(mirror::ecosystem(&piece.id), Some("node-toolchain"));
    // The same pin as the pack script's.
    let script = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../../scripts/prepare_toolchains.py")).unwrap();
    assert!(script.contains(&f.sha256) && script.contains(&f.size.to_string()));
}

/// Founder, 2026-11-29: the downloaded official Node build is used by default. On a Mac without Node
/// the engine lists it whenever downloads are on; a Mac with its own Node, or with downloads off,
/// does not, and a «queued» left by an earlier start is cleared then, so the chat never says Node
/// is downloading when no download will come (it names nodejs.org instead).
#[test]
fn node_is_fetched_by_default_on_a_mac_without_it_and_a_stale_status_is_cleared() {
    let support = scratch("node-default");
    assert!(mirror::node_for_this_mac(&support, true, false).is_some(), "no Node here, downloads on: fetched by default");
    for (downloads, own) in [(false, false), (true, true), (false, true)] {
        mirror::set_status(&support, "python", "ready", 100.0).unwrap();
        mirror::set_status(&support, mirror::NODE_STATUS, "queued", 0.0).unwrap();
        assert!(mirror::node_for_this_mac(&support, downloads, own).is_none(), "downloads {downloads}, own Node {own}");
        let status = mirror::status(&support);
        assert!(status.get(mirror::NODE_STATUS).is_none(), "the stale queued is gone: {status}");
        assert_eq!(status["python"]["state"], "ready", "the other ecosystems are kept: {status}");
    }
}

fn node_archive(root: &str) -> Vec<u8> {
    let src = scratch("node-src");
    let top = src.join(root);
    for dir in ["bin", "include/node", "lib/node_modules/npm/bin", "share/man"] {
        std::fs::create_dir_all(top.join(dir)).unwrap();
    }
    std::fs::write(top.join("bin/node"), "#!/bin/sh\necho v24.19.0\n").unwrap();
    std::fs::write(top.join("lib/node_modules/npm/bin/npm-cli.js"), "// npm\n").unwrap();
    std::fs::write(top.join("lib/node_modules/npm/bin/npx-cli.js"), "// npx\n").unwrap();
    std::fs::write(top.join("include/node/node.h"), "\n").unwrap();
    std::fs::write(top.join("LICENSE"), "MIT\n").unwrap();
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(top.join("bin/node"), std::fs::Permissions::from_mode(0o755)).unwrap();
    std::os::unix::fs::symlink("../lib/node_modules/npm/bin/npm-cli.js", top.join("bin/npm")).unwrap();
    assert!(std::process::Command::new("/usr/bin/tar").args(["-cJf", "node.tar.xz", root]).current_dir(&src).status().unwrap().success());
    std::fs::read(src.join("node.tar.xz")).unwrap()
}

/// Downloaded, verified and unpacked into `toolchains/node` with its row in `toolchains/manifest.json`,
/// the other tools' rows kept: the sandbox's own resolver then takes it before anything on PATH.
#[test]
fn node_lands_in_the_pack_layout_the_sandbox_resolves() {
    let root = "node-v24.19.0-darwin-arm64";
    let archive = node_archive(root);
    let base = serve(vec![("/node.tar.xz", archive.clone())]);
    let pin = json!({"version": "24.19.0", "license": "MIT", "root": root, "file": format!("{root}.tar.xz"), "url": format!("{base}/node.tar.xz"), "size": archive.len(), "sha256": sha(&archive)});
    let piece = mirror::node_piece_from(&pin).unwrap();
    let support = scratch("node-support");
    // A pack the script made earlier, with Rust only: its row stays.
    std::fs::create_dir_all(support.join("toolchains")).unwrap();
    std::fs::write(support.join("toolchains/manifest.json"), r#"{"schema": 1, "tools": {"rustc": {"path": "rust/bin/rustc", "bytes": 3}}}"#).unwrap();
    assert!(piece.missing(&support));
    piece.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    mirror::finished(&support, &piece).unwrap();
    let pack = support.join("toolchains");
    assert!(!pack.join("node.partial").exists(), "the staging folder is gone");
    assert_eq!(piece.located(&support), Some(pack.join("node")));
    assert!(pack.join("node/lib/node_modules/npm/bin/npm-cli.js").is_file() && pack.join("node/bin/npm").is_symlink());
    assert!(!pack.join("node/share").exists() && !pack.join("node/.download").exists());
    let m: Value = serde_json::from_slice(&std::fs::read(pack.join("manifest.json")).unwrap()).unwrap();
    assert_eq!(m["schema"], 1);
    assert_eq!(m["tools"]["rustc"]["path"], "rust/bin/rustc", "the other rows are kept");
    assert_eq!(m["tools"]["node"]["path"], "node/bin/node");
    assert_eq!(m["packs"]["node"]["archives"][0]["sha256"], sha(&archive));
    assert_eq!(mirror::status(&support)["node-toolchain"]["state"], "ready");
    let resolved = earendel_sandbox::toolchains::pack_tool(&pack, "node").expect("the sandbox resolves the downloaded node");
    assert_eq!(std::fs::canonicalize(resolved).unwrap(), std::fs::canonicalize(pack.join("node/bin/node")).unwrap());
    // A changed binary is no longer trusted.
    std::fs::write(pack.join("node/bin/node"), "#!/bin/sh\necho changed, longer\n").unwrap();
    assert_eq!(earendel_sandbox::toolchains::pack_tool(&pack, "node"), None);
    // The engine calls `finished` again at its next start: the changed binary is not re-measured.
    mirror::finished(&support, &piece).unwrap();
    assert_eq!(earendel_sandbox::toolchains::pack_tool(&pack, "node"), None, "a changed binary stays refused after a restart");
}

/// A pack folder the script made (no `.verified`) is used as it is and never replaced; an archive
/// that is not the pin leaves nothing in the pack.
#[test]
fn a_pack_made_by_the_script_stays_and_a_wrong_archive_leaves_nothing() {
    let root = "node-v24.19.0-darwin-arm64";
    let archive = node_archive(root);
    let base = serve(vec![("/node.tar.xz", archive.clone())]);
    let pin = json!({"version": "24.19.0", "license": "MIT", "root": root, "file": format!("{root}.tar.xz"), "url": format!("{base}/node.tar.xz"), "size": archive.len(), "sha256": sha(&archive)});
    let piece = mirror::node_piece_from(&pin).unwrap();
    let support = scratch("node-script");
    std::fs::create_dir_all(support.join("toolchains/node/bin")).unwrap();
    assert_eq!(piece.located(&support), Some(support.join("toolchains/node")));
    assert!(!piece.missing(&support));
    let wrong = mirror::node_piece_from(&json!({"version": "24.19.0", "license": "MIT", "root": root, "file": format!("{root}.tar.xz"), "url": format!("{base}/node.tar.xz"), "size": archive.len(), "sha256": "0".repeat(64)})).unwrap();
    let elsewhere = scratch("node-wrong");
    assert!(wrong.fetch(&elsewhere, &mut |_, _| {}, &AtomicBool::new(false)).is_err());
    assert!(!elsewhere.join("toolchains/node").exists() && !elsewhere.join("toolchains/manifest.json").exists());
    for bad in [json!({"root": "../x"}), json!({"file": "node.zip"}), json!({"sha256": "abc"})] {
        let mut p = pin.clone();
        for (k, v) in bad.as_object().unwrap() {
            p[k] = v.clone();
        }
        assert!(mirror::node_piece_from(&p).is_none(), "{bad}");
    }
}

/// The Rust toolchain for a Mac that has Apple's command line tools but no rustc (a Rust job did
/// not start there and nothing downloaded Rust): pinned to static.rust-lang.org's own listing, the
/// same pin as scripts/prepare_toolchains.py.
#[test]
fn the_rust_piece_pins_the_official_darwin_arm64_build() {
    let piece = mirror::rust_piece().expect("the app carries Rust's pin");
    assert_eq!((piece.id.as_str(), piece.place.as_deref(), piece.role()), ("tools-rust", Some("toolchains/rust"), "packages"));
    assert_eq!(piece.files.len(), 1);
    let f = &piece.files[0];
    assert_eq!(f.url, "https://static.rust-lang.org/dist/rust-1.97.1-aarch64-apple-darwin.tar.xz");
    // static.rust-lang.org/dist/rust-1.97.1-aarch64-apple-darwin.tar.xz.sha256 and the file's size, read 2026-11-29.
    assert_eq!((f.size, f.sha256.as_str()), (204675456, "c9748cc86107734a2a024069908a895de7caa2d37062fb641eef9f756938ace2"));
    assert!(matches!(&f.unpack, Unpack::RustDist { root, components, .. } if root == "rust-1.97.1-aarch64-apple-darwin"
        && components == &["rustc", "cargo", "rust-std-aarch64-apple-darwin"]));
    assert_eq!(piece.title(), "Rust (1.97.1)");
    assert_eq!(mirror::ecosystem(&piece.id), Some("rust-toolchain"));
    let script = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../../scripts/prepare_toolchains.py")).unwrap();
    assert!(script.contains(&f.sha256) && script.contains(&f.size.to_string()));
}

/// Founder, 2026-11-29: tools may download what they need from official sources. On a Mac without
/// rustc the engine lists Rust whenever downloads are on; with its own Rust, or downloads off, it
/// does not, and a «queued» left by an earlier start is cleared.
#[test]
fn rust_is_fetched_by_default_on_a_mac_without_it_and_a_stale_status_is_cleared() {
    let support = scratch("rust-default");
    assert!(mirror::rust_for_this_mac(&support, true, false).is_some(), "no Rust here, downloads on: fetched by default");
    for (downloads, own) in [(false, false), (true, true), (false, true)] {
        mirror::set_status(&support, "python", "ready", 100.0).unwrap();
        mirror::set_status(&support, mirror::RUST_STATUS, "queued", 0.0).unwrap();
        assert!(mirror::rust_for_this_mac(&support, downloads, own).is_none(), "downloads {downloads}, own Rust {own}");
        let status = mirror::status(&support);
        assert!(status.get(mirror::RUST_STATUS).is_none(), "the stale queued is gone: {status}");
        assert_eq!(status["python"]["state"], "ready", "the other ecosystems are kept: {status}");
    }
}

/// A Rust dist archive in the official layout: `components`, one folder per component with its
/// `manifest.in` (`file:` and `dir:` lines), and the licence files at the top.
fn rust_archive(root: &str, extra_line: Option<&str>) -> Vec<u8> {
    use std::os::unix::fs::PermissionsExt;
    let src = scratch("rust-src");
    let top = src.join(root);
    let put = |path: &str, body: &str| {
        let p = top.join(path);
        std::fs::create_dir_all(p.parent().unwrap()).unwrap();
        std::fs::write(&p, body).unwrap();
    };
    put("components", "rustc\ncargo\nrust-std-aarch64-apple-darwin\nrust-docs\n");
    put("rustc/bin/rustc", "#!/bin/sh\necho rustc 1.97.1\n");
    put("rustc/lib/librustc_driver.dylib", "driver\n");
    put("rustc/lib/rustlib/aarch64-apple-darwin/bin/rust-lld", "lld\n");
    put("rustc/share/man/man1/rustc.1", "man\n");
    put("rustc/manifest.in", &format!("file:bin/rustc\nfile:lib/librustc_driver.dylib\ndir:lib/rustlib/aarch64-apple-darwin/bin\nfile:share/man/man1/rustc.1\n{}", extra_line.unwrap_or("")));
    put("cargo/bin/cargo", "#!/bin/sh\necho cargo 1.97.1\n");
    put("cargo/manifest.in", "file:bin/cargo\n");
    put("rust-std-aarch64-apple-darwin/lib/rustlib/aarch64-apple-darwin/lib/libstd.rlib", "std\n");
    put("rust-std-aarch64-apple-darwin/manifest.in", "dir:lib/rustlib/aarch64-apple-darwin/lib\n");
    put("rust-docs/share/doc/rust/html/index.html", "docs\n");
    put("rust-docs/manifest.in", "dir:share/doc/rust/html\n");
    for license in ["LICENSE-MIT", "LICENSE-APACHE", "COPYRIGHT"] {
        put(license, "licence\n");
    }
    for tool in ["rustc/bin/rustc", "cargo/bin/cargo"] {
        std::fs::set_permissions(top.join(tool), std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    assert!(std::process::Command::new("/usr/bin/tar").args(["-cJf", "rust.tar.xz", root]).current_dir(&src).status().unwrap().success());
    std::fs::read(src.join("rust.tar.xz")).unwrap()
}

fn rust_pin(root: &str, base: &str, archive: &[u8]) -> Value {
    json!({"version": "1.97.1", "license": "MIT OR Apache-2.0", "root": root, "file": format!("{root}.tar.xz"), "url": format!("{base}/rust.tar.xz"),
           "size": archive.len(), "sha256": sha(archive), "components": ["rustc", "cargo", "rust-std-aarch64-apple-darwin"],
           "licenses": ["LICENSE-MIT", "LICENSE-APACHE", "COPYRIGHT"]})
}

/// Downloaded, verified and installed into `toolchains/rust` the way the dist's own installer lays it
/// out (each component's `manifest.in`, merged into one prefix; nothing of the archive is run), with
/// rustc and cargo in `toolchains/manifest.json` beside the rows already there: the sandbox's own
/// resolver then takes them before anything on PATH.
#[test]
fn rust_lands_in_the_pack_layout_the_sandbox_resolves() {
    let root = "rust-1.97.1-aarch64-apple-darwin";
    let archive = rust_archive(root, None);
    let base = serve(vec![("/rust.tar.xz", archive.clone())]);
    let piece = mirror::rust_piece_from(&rust_pin(root, &base, &archive)).unwrap();
    let support = scratch("rust-support");
    std::fs::create_dir_all(support.join("toolchains")).unwrap();
    std::fs::write(support.join("toolchains/manifest.json"), r#"{"schema": 1, "tools": {"node": {"path": "node/bin/node", "bytes": 3}}}"#).unwrap();
    assert!(piece.missing(&support));
    piece.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    mirror::finished(&support, &piece).unwrap();
    let pack = support.join("toolchains");
    let rust = pack.join("rust");
    assert!(!pack.join("rust.partial").exists(), "the staging folder is gone");
    assert_eq!(piece.located(&support), Some(rust.clone()));
    for path in ["bin/rustc", "bin/cargo", "lib/librustc_driver.dylib", "lib/rustlib/aarch64-apple-darwin/bin/rust-lld",
                 "lib/rustlib/aarch64-apple-darwin/lib/libstd.rlib", "share/man/man1/rustc.1", "LICENSE-MIT", "LICENSE-APACHE", "COPYRIGHT"] {
        assert!(rust.join(path).is_file(), "{path}");
    }
    assert!(!rust.join("share/doc").exists() && !rust.join("components").exists() && !rust.join(".download").exists(), "only the pinned components");
    let m: Value = serde_json::from_slice(&std::fs::read(pack.join("manifest.json")).unwrap()).unwrap();
    assert_eq!(m["tools"]["node"]["path"], "node/bin/node", "the other rows are kept");
    assert_eq!((m["tools"]["rustc"]["path"].as_str(), m["tools"]["cargo"]["path"].as_str()), (Some("rust/bin/rustc"), Some("rust/bin/cargo")));
    assert_eq!(m["packs"]["rust"]["archives"][0]["sha256"], sha(&archive));
    assert_eq!(mirror::status(&support)["rust-toolchain"]["state"], "ready");
    for tool in ["rustc", "cargo"] {
        let resolved = earendel_sandbox::toolchains::pack_tool(&pack, tool).unwrap_or_else(|| panic!("the sandbox resolves the downloaded {tool}"));
        assert_eq!(std::fs::canonicalize(resolved).unwrap(), std::fs::canonicalize(rust.join("bin").join(tool)).unwrap());
    }
    std::fs::write(rust.join("bin/rustc"), "#!/bin/sh\necho changed, and longer than before\n").unwrap();
    mirror::finished(&support, &piece).unwrap();
    assert_eq!(earendel_sandbox::toolchains::pack_tool(&pack, "rustc"), None, "a changed binary stays refused after a restart");
}

/// A `manifest.in` line that leaves the prefix, or a component the archive lacks, installs nothing.
#[test]
fn a_rust_archive_with_an_unsafe_entry_or_a_missing_component_leaves_nothing() {
    let root = "rust-1.97.1-aarch64-apple-darwin";
    for (extra, components) in [(Some("file:../../escape\n"), None), (None, Some(json!(["rustc", "cargo", "clippy-preview"])))] {
        let archive = rust_archive(root, extra);
        let base = serve(vec![("/rust.tar.xz", archive.clone())]);
        let mut pin = rust_pin(root, &base, &archive);
        if let Some(c) = components {
            pin["components"] = c;
        }
        let piece = mirror::rust_piece_from(&pin).unwrap();
        let support = scratch("rust-unsafe");
        let err = piece.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap_err();
        assert!(!support.join("toolchains/rust").exists() && !support.join("escape").exists(), "{err}");
    }
    let base = "http://127.0.0.1:1";
    for bad in [json!({"root": "../x"}), json!({"file": "rust.zip"}), json!({"sha256": "abc"}), json!({"components": ["../rustc"]}), json!({"components": []})] {
        let mut p = rust_pin(root, base, b"x");
        for (k, v) in bad.as_object().unwrap() {
            p[k] = v.clone();
        }
        assert!(mirror::rust_piece_from(&p).is_none(), "{bad}");
    }
}

/// The real static.rust-lang.org archive (a copy already on disk), checked against the shipped pin,
/// served from 127.0.0.1 and taken through the engine's own piece mechanism into
/// `EARENDEL_REAL_MIRROR_DIR/toolchains`; then a Rust job builds and tests from it in the workspace
/// sandbox (cargo and rustc of the pack, Apple's linker).
/// `EARENDEL_REAL_RUST_ARCHIVE=<tar.xz> EARENDEL_REAL_MIRROR_DIR=<tmp> EARENDEL_TOOLCHAINS=<tmp>/toolchains
/// cargo test -p earendel-engine --test mirror real_rust -- --ignored --nocapture`.
#[test]
#[ignore]
fn real_rust_archive_unpacks_and_runs_a_rust_job_in_the_sandbox() {
    let (Some(archive), Some(support)) = (std::env::var_os("EARENDEL_REAL_RUST_ARCHIVE"), std::env::var_os("EARENDEL_REAL_MIRROR_DIR")) else { return };
    let (archive, support) = (PathBuf::from(archive), PathBuf::from(support));
    let shipped = mirror::rust_piece().unwrap();
    let f = &shipped.files[0];
    let bytes = std::fs::read(&archive).unwrap();
    assert_eq!((bytes.len() as u64, sha(&bytes)), (f.size, f.sha256.clone()), "not the pinned static.rust-lang.org archive");
    let base = serve(vec![("/rust.tar.xz", bytes)]);
    let mut pin = shipped.meta.clone();
    pin["url"] = json!(format!("{base}/rust.tar.xz"));
    let piece = mirror::rust_piece_from(&pin).unwrap();
    assert_eq!((piece.place.clone(), piece.needs.clone(), piece.files[0].unpack.clone()), (shipped.place.clone(), shipped.needs.clone(), f.unpack.clone()));
    let started = std::time::Instant::now();
    piece.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    mirror::finished(&support, &piece).unwrap();
    eprintln!("installed in {:.0} s", started.elapsed().as_secs_f64());
    assert_eq!(piece.located(&support), Some(support.join("toolchains/rust")));
    let pack = support.join("toolchains");
    let rustc = earendel_sandbox::toolchains::pack_tool(&pack, "rustc").expect("the sandbox resolves the real rustc");
    let cargo = earendel_sandbox::toolchains::pack_tool(&pack, "cargo").expect("the sandbox resolves the real cargo");
    let version = std::process::Command::new(&rustc).arg("--version").env("PATH", "/usr/bin:/bin").output().unwrap();
    assert!(String::from_utf8_lossy(&version.stdout).starts_with("rustc 1.97.1"), "{version:?}");
    let version = std::process::Command::new(&cargo).arg("--version").env("PATH", "/usr/bin:/bin").output().unwrap();
    assert!(String::from_utf8_lossy(&version.stdout).starts_with("cargo 1.97.1"), "{version:?}");

    let toolchains = std::env::var_os("EARENDEL_TOOLCHAINS").map(PathBuf::from).expect("EARENDEL_TOOLCHAINS=<EARENDEL_REAL_MIRROR_DIR>/toolchains");
    assert_eq!(std::fs::canonicalize(&toolchains).unwrap(), std::fs::canonicalize(&pack).unwrap());
    let project = std::fs::canonicalize(scratch("real-rust-job")).unwrap();
    std::fs::create_dir_all(project.join("src")).unwrap();
    std::fs::write(project.join("Cargo.toml"), "[package]\nname = \"sum\"\nversion = \"0.1.0\"\nedition = \"2021\"\n\n[dependencies]\n").unwrap();
    std::fs::write(project.join("src/main.rs"), "fn sum(a: i32, b: i32) -> i32 { a + b }\nfn main() { println!(\"sum {}\", sum(2, 3)); }\n#[cfg(test)]\nmod tests { #[test] fn adds() { assert_eq!(super::sum(2, 3), 5); } }\n").unwrap();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"].into_iter().find(|p| std::path::Path::new(p).exists()).unwrap().to_string();
    // At the default terminal level, where cargo may run (the strict level keeps it to recipes).
    let config = earendel_sandbox::workspace::HostConfig { python, support_dir: None };
    let mut workspace = earendel_sandbox::workspace::Workspace::new_at(&project, &config, earendel_sandbox::terminal::Terminal::Protected).unwrap();
    let pack_rustc = std::fs::canonicalize(&rustc).unwrap().to_string_lossy().into_owned();
    assert_eq!(workspace.recipe_program("rustc").map(|p| std::fs::canonicalize(p).unwrap().to_string_lossy().into_owned()), Some(pack_rustc), "the job's rustc is the pack's");
    let run = workspace.run_shell(Some("rustc --version && cargo --version && cargo run --quiet"), None, 600.0, &earendel_sandbox::runs::Input::None).unwrap();
    eprintln!("run_shell: ok={} {}{}", run.ok, run.stdout, run.stderr);
    assert!(run.ok && run.stdout.contains("rustc 1.97.1") && run.stdout.contains("sum 5"), "{run:?}");
    workspace.write_recipe().unwrap();
    let test = workspace.run_recipe("test", None, 600.0).unwrap();
    eprintln!("cargo test: ok={} reason={:?}\n{}{}", test.ok, test.reason, test.stdout, test.stderr);
    assert!(test.ok, "{test:?}");
}

/// `earendel-engine fetch-tool`: only a pinned toolchain is fetched on the job's question (Node.js);
/// another name is refused before anything is downloaded or written.
#[test]
fn fetch_tool_knows_only_the_pinned_node() {
    let support = std::env::temp_dir().join(format!("earendel-fetch-tool-{}", std::process::id()));
    let stop = std::sync::atomic::AtomicBool::new(false);
    let refused = mirror::fetch_tool(&support, "cobol", &mut |_| {}, &stop);
    assert_eq!(refused, Err("unknown tool: cobol".to_string()));
    assert!(!support.exists(), "nothing written for an unknown tool");
}
