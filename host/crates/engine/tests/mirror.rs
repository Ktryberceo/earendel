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
