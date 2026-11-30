//! The catalog's downloads (offer_downloads.rs) against a fake server on loopback: a whole file,
//! a resumed one (`Range` → 206), one whose bytes are not the catalog's (discarded), a cancel.
//! A few kilobytes only: no model is downloaded.

use earendel_engine::offer_downloads::fetch;
use sha2::{Digest, Sha256};
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;
use std::path::PathBuf;
use std::sync::atomic::AtomicBool;
use std::sync::{Arc, Mutex};

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("offer-dl-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn sha(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

/// Serves `data` at any path, honouring `Range: bytes=N-`; records the ranges asked.
fn serve(data: Vec<u8>) -> (String, Arc<Mutex<Vec<String>>>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
    let seen = Arc::new(Mutex::new(vec![]));
    let log = seen.clone();
    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            let mut reader = BufReader::new(stream.try_clone().unwrap());
            let mut range = String::new();
            loop {
                let mut line = String::new();
                if reader.read_line(&mut line).unwrap_or(0) == 0 || line == "\r\n" {
                    break;
                }
                if line.to_ascii_lowercase().starts_with("range:") {
                    range = line[6..].trim().to_string();
                }
            }
            log.lock().unwrap().push(range.clone());
            let from = range.strip_prefix("bytes=").and_then(|r| r.trim_end_matches('-').parse::<usize>().ok()).unwrap_or(0);
            let body = &data[from..];
            let status = if from > 0 { "206 Partial Content" } else { "200 OK" };
            let mut out = stream;
            let _ = write!(out, "HTTP/1.1 {status}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len());
            let _ = out.write_all(body);
        }
    });
    (base, seen)
}

#[test]
fn a_file_arrives_whole_and_verified() {
    let data: Vec<u8> = (0..50_000u32).map(|i| (i % 251) as u8).collect();
    let (base, _) = serve(data.clone());
    let dir = scratch("whole");
    let path = dir.join("m.gguf");
    let mut last = 0;
    fetch(&format!("{base}/x"), &path, data.len() as u64, &sha(&data), &mut |d| last = d, &AtomicBool::new(false)).unwrap();
    assert_eq!(std::fs::read(&path).unwrap(), data);
    assert_eq!(std::fs::read_to_string(dir.join("m.gguf.sha256")).unwrap(), sha(&data));
    assert_eq!(last, data.len() as u64, "progress up to the last byte");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn a_stopped_download_resumes_where_it_was() {
    let data: Vec<u8> = (0..40_000u32).map(|i| (i % 199) as u8).collect();
    let (base, seen) = serve(data.clone());
    let dir = scratch("resume");
    let path = dir.join("m.gguf");
    std::fs::write(dir.join("m.gguf.part"), &data[..12_345]).unwrap();
    fetch(&format!("{base}/x"), &path, data.len() as u64, &sha(&data), &mut |_| {}, &AtomicBool::new(false)).unwrap();
    assert_eq!(std::fs::read(&path).unwrap(), data);
    assert_eq!(seen.lock().unwrap().as_slice(), ["bytes=12345-"]);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn bytes_that_are_not_the_catalogs_are_discarded_and_a_cancel_stops() {
    let data = vec![7u8; 10_000];
    let (base, _) = serve(data.clone());
    let dir = scratch("bad");
    let path = dir.join("m.gguf");
    let err = fetch(&format!("{base}/x"), &path, data.len() as u64, &"0".repeat(64), &mut |_| {}, &AtomicBool::new(false)).unwrap_err();
    assert!(err.contains("SHA-256"), "{err}");
    assert!(!path.exists() && !dir.join("m.gguf.part").exists(), "nothing kept");
    let err = fetch(&format!("{base}/x"), &path, 5_000, &sha(&data), &mut |_| {}, &AtomicBool::new(false)).unwrap_err();
    assert!(err.contains("più byte"), "a larger file than the catalog's: {err}");
    let err = fetch(&format!("{base}/x"), &path, data.len() as u64, &sha(&data), &mut |_| {}, &AtomicBool::new(true)).unwrap_err();
    assert_eq!(err, "annullato");
    let _ = std::fs::remove_dir_all(&dir);
}

/// A model found on Hugging Face (not in the catalog): downloaded at its commit, checked by its
/// SHA-256, then listed among the found models with its projector, ready for «Usa per».
#[test]
fn a_found_model_is_downloaded_checked_and_listed() {
    let data: Vec<u8> = (0..30_000u32).map(|i| (i % 97) as u8).collect();
    let (base, _) = serve(data.clone());
    let models = scratch("found");
    let downloads = Arc::new(earendel_engine::offer_downloads::OfferDownloads::default());
    let spec = serde_json::json!({"repo": "org/Some-GGUF", "revision": "a".repeat(40), "file": "Q4/some-Q4_K_M.gguf", "size_bytes": data.len(), "sha256": sha(&data),
                                  "mmproj": {"file": "mmproj-some.gguf", "size_bytes": data.len(), "sha256": sha(&data)}});
    downloads.start_found(&spec, &models, &base).unwrap();
    for _ in 0..100 {
        if downloads.progress("org/Some-GGUF/Q4/some-Q4_K_M.gguf").is_some_and(|p| p.state == "installed") {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    let found = earendel_engine::offer_downloads::found(&models);
    assert_eq!(found.len(), 1, "{found:?}");
    assert_eq!((found[0]["repo"].clone(), found[0]["file"].clone()), (serde_json::json!("org/Some-GGUF"), serde_json::json!("some-Q4_K_M.gguf")));
    assert!(found[0]["mmproj_path"].as_str().unwrap().ends_with("mmproj-some.gguf"));
    let bad = serde_json::json!({"repo": "../x", "revision": "a".repeat(40), "file": "m.gguf", "size_bytes": 1, "sha256": "0".repeat(64)});
    assert!(downloads.start_found(&bad, &models, &base).is_err(), "a bad repository name never reaches a URL");
    let _ = std::fs::remove_dir_all(&models);
}

/// A GGUF v3 header with an architecture, its block count, its MTP layers and these tensors.
fn gguf_header(path: &std::path::Path, arch: &str, blocks: u32, nextn: u32, tensors: &[String]) {
    let mut b = b"GGUF".to_vec();
    b.extend(3u32.to_le_bytes());
    b.extend((tensors.len() as u64).to_le_bytes());
    b.extend(3u64.to_le_bytes());
    let key = |b: &mut Vec<u8>, k: &str| {
        b.extend((k.len() as u64).to_le_bytes());
        b.extend(k.as_bytes());
    };
    key(&mut b, "general.architecture");
    b.extend(8u32.to_le_bytes());
    b.extend((arch.len() as u64).to_le_bytes());
    b.extend(arch.as_bytes());
    for (k, v) in [("block_count", blocks), ("nextn_predict_layers", nextn)] {
        key(&mut b, &format!("{arch}.{k}"));
        b.extend(4u32.to_le_bytes());
        b.extend(v.to_le_bytes());
    }
    for (i, name) in tensors.iter().enumerate() {
        key(&mut b, name);
        b.extend(1u32.to_le_bytes());
        b.extend(1u64.to_le_bytes());
        b.extend(0u32.to_le_bytes());
        b.extend((i as u64 * 32).to_le_bytes());
    }
    b.extend(vec![0u8; 256]);
    std::fs::write(path, &b).unwrap();
    std::fs::write(path.with_extension("gguf.sha256"), sha(&b)).unwrap();
}

/// 2026-11-29: the found models listed ggml-org's separate MTP heads beside their models (the
/// catalog names only the models' files), and Settings › Models measured each «model»; measuring
/// `mtp-Qwen3.5-4B-Q8_0.gguf` crashed llama-server. A head is not a model to list.
#[test]
fn the_found_models_never_list_a_separate_mtp_head() {
    let models = scratch("found-heads");
    let dir = models.join("offers").join("org--Some-GGUF");
    std::fs::create_dir_all(&dir).unwrap();
    let blocks = |range: std::ops::Range<u32>| range.map(|i| format!("blk.{i}.attn_norm.weight")).collect::<Vec<_>>();
    gguf_header(&dir.join("Some-Q8_0.gguf"), "qwen35", 32, 0, &blocks(0..32));
    gguf_header(&dir.join("mtp-Some-Q8_0.gguf"), "qwen35", 33, 1, &[vec!["token_embd.weight".to_string()], blocks(32..33)].concat());
    gguf_header(&dir.join("mtp-gemma-Q8_0.gguf"), "gemma4-assistant", 4, 4, &blocks(0..4));
    // A whole model with its own MTP layer stays.
    gguf_header(&dir.join("Whole-MTP-Q8_0.gguf"), "qwen35moe", 41, 1, &blocks(0..41));
    let mut files: Vec<String> = earendel_engine::offer_downloads::found(&models).iter().map(|f| f["file"].as_str().unwrap().to_string()).collect();
    files.sort();
    assert_eq!(files, vec!["Some-Q8_0.gguf", "Whole-MTP-Q8_0.gguf"]);
    let _ = std::fs::remove_dir_all(&models);
}

#[test]
fn cancelling_while_a_partial_catalog_file_is_checked_keeps_it_for_resume() {
    let dir = scratch("stop-resume-check");
    let path = dir.join("m.gguf");
    let part = dir.join("m.gguf.part");
    let data = vec![11; 2 << 20];
    std::fs::write(&part, &data).unwrap();
    let stop = AtomicBool::new(false);
    let result = fetch("http://127.0.0.1:1", &path, data.len() as u64, &sha(&data), &mut |n| {
        if n > 0 { stop.store(true, std::sync::atomic::Ordering::SeqCst); }
    }, &stop);
    assert_eq!(result.unwrap_err(), "annullato");
    assert!(part.is_file() && !path.exists());
}
