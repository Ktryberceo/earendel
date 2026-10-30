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
