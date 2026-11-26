//! The large pieces the first chat does not need (the voice's weights), fetched after it in the
//! background by the levels' own machinery (offer_downloads::fetch, Downloads): pinned in the app,
//! resumed, checked by SHA-256, unpacked into the support folder. Founder, 2026-11-26: the app stays
//! a reasonable size. A local server and a few bytes: nothing real is downloaded.

use earendel_engine::pieces::{Piece, PieceFile, Unpack};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;
use std::sync::{Arc, Mutex};

fn scratch(name: &str) -> PathBuf {
    // Tests run in parallel and several build the same world: one folder per call.
    static N: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let n = N.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    let dir = std::env::temp_dir().join(format!("pieces-{name}-{}-{n}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn sha(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

/// Serves each path's bytes, honouring `Range: bytes=N-`; records (path, range) asked.
fn serve(files: HashMap<String, Vec<u8>>) -> (String, Arc<Mutex<Vec<(String, String)>>>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let base = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
    let seen = Arc::new(Mutex::new(vec![]));
    let log = seen.clone();
    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            let mut reader = BufReader::new(stream.try_clone().unwrap());
            let mut first = String::new();
            let _ = reader.read_line(&mut first);
            let path = first.split_whitespace().nth(1).unwrap_or("/").to_string();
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
            log.lock().unwrap().push((path.clone(), range.clone()));
            let mut out = stream;
            let Some(data) = files.get(&path) else {
                let _ = write!(out, "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                continue;
            };
            let from = range.strip_prefix("bytes=").and_then(|r| r.trim_end_matches('-').parse::<usize>().ok()).unwrap_or(0);
            let body = &data[from.min(data.len())..];
            let status = if from > 0 { "206 Partial Content" } else { "200 OK" };
            let _ = write!(out, "HTTP/1.1 {status}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len());
            let _ = out.write_all(body);
        }
    });
    (base, seen)
}

fn run(dir: &Path, program: &str, args: &[&str]) {
    let ok = std::process::Command::new(program).args(args).current_dir(dir).status().unwrap().success();
    assert!(ok, "{program} {args:?}");
}

/// A whisper-like piece: a plain file and a zipped Core ML folder (with the `__MACOSX` a Mac zip
/// carries); a Kokoro-like piece: some files of a tar.bz2's folder.
fn world() -> (String, Arc<Mutex<Vec<(String, String)>>>, Piece, Piece, Vec<u8>) {
    let src = scratch("src");
    let model: Vec<u8> = (0..60_000u32).map(|i| (i % 251) as u8).collect();
    std::fs::create_dir_all(src.join("enc.mlmodelc/weights")).unwrap();
    std::fs::write(src.join("enc.mlmodelc/weights/weight.bin"), b"core ml weights").unwrap();
    std::fs::write(src.join("enc.mlmodelc/model.mil"), b"program").unwrap();
    std::fs::create_dir_all(src.join("__MACOSX")).unwrap();
    std::fs::write(src.join("__MACOSX/._enc.mlmodelc"), b"resource fork").unwrap();
    run(&src, "/usr/bin/zip", &["-qr", "enc.mlmodelc.zip", "enc.mlmodelc", "__MACOSX"]);
    std::fs::create_dir_all(src.join("kokoro-v1/espeak-ng-data")).unwrap();
    std::fs::write(src.join("kokoro-v1/model.onnx"), b"onnx").unwrap();
    std::fs::write(src.join("kokoro-v1/voices.bin"), b"voices").unwrap();
    std::fs::write(src.join("kokoro-v1/README.md"), b"not taken").unwrap();
    std::fs::write(src.join("kokoro-v1/espeak-ng-data/it_dict"), b"it").unwrap();
    run(&src, "/usr/bin/tar", &["-cjf", "kokoro.tar.bz2", "kokoro-v1"]);
    let zip = std::fs::read(src.join("enc.mlmodelc.zip")).unwrap();
    let tar = std::fs::read(src.join("kokoro.tar.bz2")).unwrap();
    let files = HashMap::from([("/model.bin".to_string(), model.clone()), ("/enc.zip".to_string(), zip.clone()), ("/kokoro.tar.bz2".to_string(), tar.clone())]);
    let (base, seen) = serve(files);
    let stt = Piece {
        id: "voice-stt".into(),
        label: "Whisper large-v3-turbo".into(),
        files: vec![
            PieceFile { name: "model.bin".into(), url: format!("{base}/model.bin"), size: model.len() as u64, sha256: sha(&model), unpack: Unpack::Plain },
            PieceFile { name: "enc.mlmodelc".into(), url: format!("{base}/enc.zip"), size: zip.len() as u64, sha256: sha(&zip), unpack: Unpack::Zip },
        ],
        needs: vec!["model.bin".into(), "enc.mlmodelc".into()],
        bundled: None,
        place: None,
        meta: serde_json::Value::Null,
    };
    let tts = Piece {
        id: "voice-tts".into(),
        label: "Kokoro-82M".into(),
        files: vec![PieceFile {
            name: "kokoro.tar.bz2".into(),
            url: format!("{base}/kokoro.tar.bz2"),
            size: tar.len() as u64,
            sha256: sha(&tar),
            unpack: Unpack::TarBz2 { root: "kokoro-v1".into(), take: vec!["model.onnx".into(), "voices.bin".into(), "espeak-ng-data".into()] },
        }],
        needs: vec!["model.onnx".into(), "voices.bin".into(), "espeak-ng-data".into()],
        bundled: None,
        place: None,
        meta: serde_json::Value::Null,
    };
    (base, seen, stt, tts, model)
}

#[test]
fn a_piece_arrives_verified_and_unpacked_in_the_support_folder() {
    let (_, _, stt, tts, model) = world();
    let support = scratch("support");
    assert_eq!(stt.located(&support), None, "neither the support folder nor the bundle has it");
    let mut last = (String::new(), 0u64);
    stt.fetch(&support, &mut |file, done| last = (file.to_string(), done), &AtomicBool::new(false)).unwrap();
    let dir = support.join("pieces/voice-stt");
    assert_eq!(std::fs::read(dir.join("model.bin")).unwrap(), model);
    assert_eq!(std::fs::read(dir.join("enc.mlmodelc/weights/weight.bin")).unwrap(), b"core ml weights");
    assert!(!dir.join("__MACOSX").exists(), "the zip's resource forks are left out");
    assert_eq!(stt.located(&support), Some(dir.clone()));
    assert_eq!(last.0, "enc.mlmodelc", "progress per file");
    tts.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    let k = support.join("pieces/voice-tts");
    assert_eq!(std::fs::read(k.join("model.onnx")).unwrap(), b"onnx");
    assert_eq!(std::fs::read(k.join("espeak-ng-data/it_dict")).unwrap(), b"it");
    assert!(!k.join("README.md").exists(), "only what the piece takes");
    assert_eq!(tts.located(&support), Some(k.clone()));
    // Nothing of the download is left beside it.
    let left: Vec<String> = std::fs::read_dir(&k).unwrap().map(|e| e.unwrap().file_name().to_string_lossy().into_owned()).filter(|n| n.contains("tar.bz2") || n.starts_with(".download")).collect();
    assert!(left.is_empty(), "{left:?}");
}

#[test]
fn the_support_folder_s_verified_copy_wins_then_the_bundle_then_nothing() {
    let (_, _, mut stt, _, _) = world();
    let support = scratch("prefer");
    let bundle = scratch("bundle");
    std::fs::write(bundle.join("model.bin"), b"shipped").unwrap();
    std::fs::create_dir_all(bundle.join("enc.mlmodelc")).unwrap();
    stt.bundled = Some(bundle.clone());
    assert_eq!(stt.located(&support), Some(bundle.clone()), "tonight's build: the copy inside the app");
    assert!(!stt.missing(&support), "nothing to download when the app has it");
    stt.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    assert_eq!(stt.located(&support), Some(support.join("pieces/voice-stt")), "the verified download first");
    // A copy whose pins changed (a new app version) is not the verified one any more.
    stt.files[0].sha256 = "0".repeat(64);
    assert_eq!(stt.located(&support), Some(bundle.clone()));
    // A bundle without the piece (the build left it out): nothing until it downloads.
    stt.bundled = Some(scratch("empty-bundle"));
    assert_eq!(stt.located(&support), None);
    assert!(stt.missing(&support));
}

#[test]
fn a_wrong_file_is_refused_and_nothing_counts_as_ready() {
    let (_, _, mut stt, _, _) = world();
    stt.files[1].sha256 = "1".repeat(64);
    let support = scratch("wrong");
    let err = stt.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap_err();
    assert!(err.contains("SHA-256"), "{err}");
    assert_eq!(stt.located(&support), None);
}

#[test]
fn an_interrupted_piece_resumes_where_it_was() {
    let (_, seen, stt, _, model) = world();
    let support = scratch("resume");
    // A previous run stopped 20 000 bytes into the model file.
    let part = support.join("pieces/voice-stt/.download/model.gguf.part");
    std::fs::create_dir_all(part.parent().unwrap()).unwrap();
    std::fs::write(&part, &model[..20_000]).unwrap();
    stt.fetch(&support, &mut |_, _| {}, &AtomicBool::new(false)).unwrap();
    assert!(seen.lock().unwrap().iter().any(|(p, r)| p == "/model.bin" && r == "bytes=20000-"), "{:?}", seen.lock().unwrap());
    // Stopped by a pause: the error says so and the next fetch goes on.
    let again = scratch("paused");
    assert!(stt.fetch(&again, &mut |_, _| {}, &AtomicBool::new(true)).is_err());
    assert_eq!(stt.located(&again), None);
}

#[test]
fn the_voice_manifest_pins_its_pieces_and_its_args_name_where_they_are() {
    let dir = scratch("manifest");
    let manifest = serde_json::json!({
        "stt": {"name": "whisper", "program": "bin/whisper-server", "args": ["-m", "{stt}/model.bin", "-vm", "{dir}/vad.bin"], "need_gb": 1.5,
                "piece": {"id": "voice-stt", "label": "Whisper large-v3-turbo", "bundled": ".", "needs": ["model.bin"],
                          "files": [{"name": "model.bin", "url": "https://huggingface.co/x/model.bin", "size": 3, "sha256": "ab".repeat(32)}]}},
    });
    let piece = earendel_engine::pieces::from_voice_side(&manifest["stt"], &dir).unwrap();
    assert_eq!((piece.id.as_str(), piece.files.len(), piece.bundled.as_deref()), ("voice-stt", 1, Some(dir.as_path())));
    assert_eq!(piece.total(), 3);
    assert!(earendel_engine::pieces::from_voice_side(&serde_json::json!({"name": "old"}), &dir).is_none(), "tonight's manifest has no pieces");
}

/// The engine's background downloads fetch a piece like a level, and `/earendel/downloads` lists it
/// where the work window's bar and Settings read the levels: label, state, bytes, usable.
#[test]
fn the_engine_downloads_a_piece_in_the_background_and_lists_it_with_the_levels() {
    use earendel_engine::catalog::Catalog;
    use earendel_engine::facade::{Facade, FacadeConfig};
    use earendel_engine::store::Store;
    let (_, _, stt, _, _) = world();
    let dir = scratch("facade");
    let support = dir.join("support");
    // A router with no model loaded.
    let router = TcpListener::bind("127.0.0.1:0").unwrap();
    let router_port = router.local_addr().unwrap().port();
    std::thread::spawn(move || {
        for stream in router.incoming().flatten() {
            let mut reader = BufReader::new(stream.try_clone().unwrap());
            loop {
                let mut line = String::new();
                if reader.read_line(&mut line).unwrap_or(0) == 0 || line == "\r\n" {
                    break;
                }
            }
            let body = br#"{"data": []}"#;
            let mut out = stream;
            let _ = write!(out, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len());
            let _ = out.write_all(body);
        }
    });
    let mut cfg = FacadeConfig::new(Catalog::new(vec![]), Store::new(dir.join("own"), None), router_port);
    cfg.listen_port = 0;
    cfg.registry = "http://127.0.0.1:1".into();
    cfg.background = vec!["voice-stt".into()];
    cfg.pieces = vec![stt.clone()];
    cfg.pieces_support = support.clone();
    let facade = Facade::start(cfg).unwrap();
    let row = || -> serde_json::Value {
        let body = earendel_engine::http::call(facade.port(), "GET", "/earendel/downloads", None, Some(std::time::Duration::from_secs(5))).unwrap().read_all().unwrap();
        let v: serde_json::Value = serde_json::from_slice(&body).unwrap();
        v["models"].as_array().unwrap().iter().find(|m| m["name"] == "voice-stt").cloned().unwrap_or_default()
    };
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(20);
    while row()["usable"] != true && std::time::Instant::now() < deadline {
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
    let r = row();
    assert_eq!((r["state"].clone(), r["usable"].clone(), r["role"].clone()), (serde_json::json!("downloaded"), serde_json::json!(true), serde_json::json!("voice")), "{r}");
    assert_eq!(r["label"], "Voce: dettatura (Whisper large-v3-turbo)", "{r}");
    assert_eq!(r["total_bytes"], stt.total(), "{r}");
    assert_eq!(stt.located(&support), Some(support.join("pieces/voice-stt")));
}

/// What scripts/bundle-voice.sh writes (tests/fixtures/voice-pieces.json, its voice.json block run on
/// the pinned files): both sides pin their weights, the engine reads them, and the layout the app
/// ships tonight (weights inside: the model and encoder beside the program, Kokoro in `kokoro/`)
/// counts as there, so nothing is downloaded.
#[test]
fn the_build_s_voice_manifest_pins_both_sides_and_the_shipped_layout_is_used_as_it_is() {
    let dir = scratch("shipped");
    std::fs::copy(concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/voice-pieces.json"), dir.join("voice.json")).unwrap();
    let cfg = earendel_engine::voice::from_manifest_in(&dir, dir.join("work"), &dir, &scratch("shipped-support"), None).unwrap();
    let pieces: Vec<(&str, u64)> = cfg.pieces.iter().map(|p| (p.id.as_str(), p.total())).collect();
    assert_eq!(pieces, [("voice-stt", 574_041_195 + 1_173_393_014), ("voice-tts", 349_886_476)]);
    assert_eq!(cfg.pieces[0].files[1].unpack, Unpack::Zip);
    assert!(matches!(&cfg.pieces[1].files[0].unpack, Unpack::TarBz2 { root, take } if root == "kokoro-multi-lang-v1_0" && take.len() == 5));
    let waiting = cfg.waiting.clone().unwrap();
    assert_eq!((waiting(true), waiting(false)), (Some(0.0), Some(0.0)), "weights left out of the app: both download");
    std::fs::write(dir.join("ggml-large-v3-turbo-q5_0.bin"), b"m").unwrap();
    std::fs::create_dir_all(dir.join("ggml-large-v3-turbo-encoder.mlmodelc")).unwrap();
    std::fs::create_dir_all(dir.join("kokoro/espeak-ng-data")).unwrap();
    for f in ["model.onnx", "voices.bin", "tokens.txt", "lexicon-us-en.txt"] {
        std::fs::write(dir.join("kokoro").join(f), b"k").unwrap();
    }
    assert_eq!((waiting(true), waiting(false)), (None, None), "weights inside the app: used where they are");
}
