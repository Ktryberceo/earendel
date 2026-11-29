//! Download state per model for the setup screen and the work window's bar: bytes for the whole
//! model, speed and time left, and the state (queued, downloading, failed, downloaded).

use earendel_engine::downloads::{Downloads, State};
use serde_json::json;
use std::time::{Duration, Instant};

#[test]
fn progress_is_per_model_with_speed_and_time_left() {
    let d = Downloads::new();
    d.set_state("qwen3.6:35b-coding", State::Queued);
    assert_eq!(d.get("qwen3.6:35b-coding").unwrap().state, State::Queued);
    let t0 = Instant::now();
    // The engine announces every layer first, then streams bytes.
    d.on_event_at("qwen3.6:35b-coding", &json!({"digest": "sha256:a", "total": 20_000_000_000u64, "completed": 0}), t0);
    d.on_event_at("qwen3.6:35b-coding", &json!({"digest": "sha256:b", "total": 2_000_000_000u64, "completed": 0}), t0);
    d.on_event_at("qwen3.6:35b-coding", &json!({"digest": "sha256:a", "total": 20_000_000_000u64, "completed": 500_000_000u64}), t0 + Duration::from_secs(10));
    let p = d.get("qwen3.6:35b-coding").unwrap();
    assert_eq!(p.state, State::Downloading);
    assert_eq!((p.done, p.total), (500_000_000, 22_000_000_000));
    assert!((p.speed_bps - 50_000_000.0).abs() < 1.0, "{}", p.speed_bps);
    assert_eq!(p.eta_s.map(|s| s.round() as u64), Some(430));
    let v = p.to_json("qwen3.6:35b-coding", "Arc Heavy", "heavy");
    assert_eq!(v["state"], "downloading");
    assert_eq!(v["label"], "Arc Heavy");
    assert_eq!(v["done_bytes"], 500_000_000u64);
    assert_eq!(v["total_bytes"], 22_000_000_000u64);
    assert_eq!(v["percent"].as_f64().map(|p| (p * 10.0).round() / 10.0), Some(2.3));
    d.fail("qwen3.6:35b-coding", "registry.ollama.ai non raggiungibile");
    let p = d.get("qwen3.6:35b-coding").unwrap();
    assert_eq!(p.state, State::Failed);
    assert_eq!(p.error.as_deref(), Some("registry.ollama.ai non raggiungibile"));
    assert_eq!(p.speed_bps, 0.0);
}

/// Audit 2026-11-29 (#8): a model downloaded again because its file failed its checksum says why
/// on its row (`note`) while it downloads, through its progress and a failed attempt, and the note
/// ends once it is downloaded.
#[test]
fn a_repair_says_why_on_the_row_until_the_model_is_downloaded() {
    let d = Downloads::new();
    d.set_note("qwen3-embedding:4b", Some("the file did not match its checksum: downloading it again"));
    d.set_state("qwen3-embedding:4b", State::Downloading);
    d.on_event_at("qwen3-embedding:4b", &json!({"digest": "sha256:a", "total": 1000u64, "completed": 10u64}), Instant::now());
    let v = d.get("qwen3-embedding:4b").unwrap().to_json("qwen3-embedding:4b", "Arc Documenti", "embedding");
    assert_eq!((v["state"].as_str(), v["note"].as_str()), (Some("downloading"), Some("the file did not match its checksum: downloading it again")), "{v}");
    d.fail("qwen3-embedding:4b", "registry not reachable");
    let v = d.get("qwen3-embedding:4b").unwrap().to_json("qwen3-embedding:4b", "Arc Documenti", "embedding");
    assert!(v["note"].is_string() && v["error"] == "registry not reachable", "{v}");
    d.set_state("qwen3-embedding:4b", State::Downloaded);
    let v = d.get("qwen3-embedding:4b").unwrap().to_json("qwen3-embedding:4b", "Arc Documenti", "embedding");
    assert!(v["note"].is_null(), "{v}");
    let plain = d.get("qwen3-embedding:4b").unwrap();
    assert!(plain.note.is_none());
}

#[test]
fn one_download_per_model_at_a_time() {
    let d = Downloads::new();
    let lock = d.lock_for("qwen3.5:9b");
    let held = lock.try_lock().unwrap();
    assert!(d.lock_for("qwen3.5:9b").try_lock().is_err(), "the same model is not downloaded twice");
    assert!(d.lock_for("qwen3.6:35b-coding").try_lock().is_ok());
    drop(held);
}

#[test]
fn a_model_downloaded_in_this_run_says_when_it_became_ready() {
    let d = Downloads::new();
    d.set_state("qwen3.6:35b-coding", State::Downloading);
    assert_eq!(d.get("qwen3.6:35b-coding").unwrap().ready_at, None);
    d.set_state("qwen3.6:35b-coding", State::Downloaded);
    let at = d.get("qwen3.6:35b-coding").unwrap().ready_at.unwrap();
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs_f64();
    assert!((now - at).abs() < 5.0, "{at} vs {now}");
}

#[test]
fn the_engine_stops_two_checks_after_the_app_is_gone() {
    use earendel_engine::downloads::AppWatch;
    let mut w = AppWatch::new(2);
    assert!(!w.observe(true));
    assert!(!w.observe(false), "one miss is not enough (the app may be restarting)");
    assert!(!w.observe(true), "back: the count starts again");
    assert!(!w.observe(false));
    assert!(w.observe(false));
}

/// 2026-11-26 review of the first start: a background download that failed (the disk too small for
/// Heavy's 40 GB, the registry down) was retried for ever, and every model after it in the order
/// (documents, images, Medium) never started. A failed model waits its turn; the others go on.
#[test]
fn a_failed_download_does_not_hold_the_ones_after_it() {
    use earendel_engine::downloads::next_to_download;
    use std::collections::HashMap;
    let order: Vec<String> = ["light", "heavy", "embedding", "medium"].iter().map(|s| s.to_string()).collect();
    let t0 = Instant::now();
    let retry = Duration::from_secs(60);
    let missing = |n: &str| n != "light";
    let mut failed = HashMap::new();
    assert_eq!(next_to_download(&order, missing, &failed, t0, retry), Some("heavy"));
    failed.insert("heavy".to_string(), t0);
    assert_eq!(next_to_download(&order, missing, &failed, t0 + Duration::from_secs(1), retry), Some("embedding"), "the next one starts");
    failed.insert("embedding".to_string(), t0);
    failed.insert("medium".to_string(), t0);
    assert_eq!(next_to_download(&order, missing, &failed, t0 + Duration::from_secs(1), retry), None, "all failed: wait");
    assert_eq!(next_to_download(&order, missing, &failed, t0 + Duration::from_secs(61), retry), Some("heavy"), "tried again after the wait, in order");
    assert_eq!(next_to_download(&order, |_| false, &HashMap::new(), t0, retry), None, "nothing missing");
}

/// The disk check of a level's download, one rule for both sources (Hugging Face and the registry,
/// which had none: Heavy's 40 GB filled the disk) and one sentence the setup window translates,
/// naming the level with its model (before: «qwen3.5:9b: 5.3 GB to download, 15.0 GB free on the
/// disk; at least 20 GB must stay free», in English in the Italian window).
#[test]
fn a_download_that_would_fill_the_disk_does_not_start_and_says_so() {
    use earendel_engine::downloads::disk_short;
    assert_eq!(disk_short("Arc Heavy (Qwen3.6 35B-A3B)", 40.2, Some(80.0), 20.0), None);
    let why = disk_short("Arc Heavy (Qwen3.6 35B-A3B)", 40.2, Some(50.0), 20.0).expect("short");
    assert_eq!(why, "Spazio insufficiente per Arc Heavy (Qwen3.6 35B-A3B): servono circa 61 GB liberi, sul disco ne restano 50. Libera spazio e premi Riprova: i dati già scaricati vengono riutilizzati.");
    assert_eq!(disk_short("Arc Light (Qwen3.5 4B)", 5.3, None, 20.0), None, "an unreadable disk does not stop a download");
}

/// No internet at the first start, or a download that stalls (60 s without a byte): before, the
/// window read «Qwen3.5-4B-Q8_0.gguf: Hugging Face non ha risposto: …», with no word on what to do
/// and no English. Now the registry's sentence: where, why, and that Try again resumes.
#[test]
fn a_network_failure_of_a_level_s_file_says_what_to_do() {
    use earendel_engine::downloads::hf_failure;
    for err in ["Hugging Face non ha risposto: failed to lookup address information", "download interrotto: timed out"] {
        let why = hf_failure("Qwen3.5-4B-Q8_0.gguf", err);
        assert!(why.starts_with("huggingface.co non raggiungibile (") && why.ends_with("Controlla la connessione a internet e premi Riprova: i dati già scaricati vengono riutilizzati."), "{why}");
    }
    assert_eq!(hf_failure("a.gguf", "l'impronta SHA-256 non è quella del catalogo: file scartato"), "a.gguf: l'impronta SHA-256 non è quella del catalogo: file scartato");
}
