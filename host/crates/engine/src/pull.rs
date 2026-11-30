//! Downloads a pinned model into Earendel's own store: the manifest from the registry, accepted
//! only if its SHA-256 is the pinned digest, then each layer not already on this Mac (in either
//! store), streamed to `sha256-<hex>.partial`, resumed with `Range` when a partial file exists,
//! and renamed into place only when its SHA-256 matches. Progress events are Ollama's
//! `/api/pull` lines, so `prepare_models` and the setup window show them unchanged.

use crate::catalog::Entry;
use crate::store::{hex, parse_manifest, sha256_hex, Store};
use earendel_setup::http::{urlopen, Request};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::io::{Read, Write};
use std::sync::atomic::{AtomicBool, Ordering};

const ACCEPT: &str = "application/vnd.docker.distribution.manifest.v2+json";

fn fetch(url: &str, range_from: Option<u64>) -> Result<earendel_setup::http::Response, String> {
    let mut headers = vec![("Accept".to_string(), ACCEPT.to_string())];
    if let Some(n) = range_from {
        headers.push(("Range".into(), format!("bytes={n}-")));
    }
    let req = Request { url: url.into(), method: Some("GET".into()), data: None, headers, timeout: Some(60.0) };
    urlopen(&req).map_err(|e| unreachable(url, &e.message))
}

/// Shown in the setup window after "Download di … non riuscito:".
fn unreachable(url: &str, why: &str) -> String {
    let host = url.split("://").nth(1).and_then(|r| r.split('/').next()).unwrap_or(url);
    format!("{host} non raggiungibile ({why}). Controlla la connessione a internet e premi Riprova: i dati già scaricati vengono riutilizzati.")
}

fn layer(store: &Store, registry: &str, e: &Entry, l: &crate::store::Layer, progress: &mut dyn FnMut(Value), stop: &AtomicBool) -> Result<(), String> {
    let status = format!("pulling {}", &l.hex[..12]);
    let digest = format!("sha256:{}", l.hex);
    if store.blob(&l.hex, Some(l.size)).is_ok() {
        progress(json!({"status": status, "digest": digest, "total": l.size, "completed": l.size}));
        return Ok(());
    }
    let blobs = store.own.join("blobs");
    std::fs::create_dir_all(&blobs).map_err(|err| err.to_string())?;
    let partial = blobs.join(format!("sha256-{}.partial", l.hex));
    let final_path = store.own_blob(&l.hex);
    let mut hasher = Sha256::new();
    let mut have = 0u64;
    if let Ok(mut f) = std::fs::File::open(&partial) {
        let mut buf = vec![0u8; 1 << 20];
        let mut last = 0u64;
        loop {
            if stop.load(Ordering::SeqCst) {
                return Err(PAUSED.into());
            }
            let n = f.read(&mut buf).map_err(|err| err.to_string())?;
            if n == 0 {
                break;
            }
            hasher.update(&buf[..n]);
            have += n as u64;
            if have - last >= 8 << 20 || have == l.size {
                last = have;
                progress(json!({"status": "verifying partial file", "digest": digest, "total": l.size, "completed": have}));
            }
        }
        if have == l.size {
            // The whole layer is already here (stopped between the last byte and the rename):
            // asking for `bytes=<size>-` gets a 416 on every retry. Right bytes are kept, wrong
            // ones are downloaded again from zero.
            if hex(&hasher.clone().finalize()) == l.hex {
                return std::fs::rename(&partial, &final_path).map_err(|err| err.to_string());
            }
            hasher = Sha256::new();
            have = 0;
        } else if have > l.size {
            hasher = Sha256::new();
            have = 0;
        }
    }
    if stop.load(Ordering::SeqCst) {
        return Err(PAUSED.into());
    }
    let url = format!("{registry}/v2/library/{}/blobs/{digest}", e.repo);
    let mut resp = fetch(&url, (have > 0).then_some(have))?;
    let mut out = if have > 0 && resp.status == 206 {
        std::fs::OpenOptions::new().append(true).open(&partial)
    } else {
        hasher = Sha256::new();
        have = 0;
        std::fs::File::create(&partial)
    }
    .map_err(|err| err.to_string())?;
    let mut last = 0u64;
    loop {
        if stop.load(Ordering::SeqCst) {
            // The partial file stays: the next attempt resumes from it with Range.
            out.sync_all().map_err(|err| err.to_string())?;
            return Err(PAUSED.into());
        }
        let chunk = resp.read(1 << 20).map_err(|err| unreachable(&url, &err.message))?;
        if chunk.is_empty() {
            break;
        }
        hasher.update(&chunk);
        out.write_all(&chunk).map_err(|err| err.to_string())?;
        have += chunk.len() as u64;
        if have - last >= 8 << 20 || have == l.size {
            last = have;
            progress(json!({"status": status, "digest": digest, "total": l.size, "completed": have}));
        }
        if have > l.size {
            break;
        }
    }
    out.sync_all().map_err(|err| err.to_string())?;
    drop(out);
    if have < l.size {
        // The connection closed before the end (a clean close reads as the end of the body): the
        // network, not a corrupt file. The partial stays for the next attempt's Range.
        return Err(unreachable(&url, &format!("connessione chiusa dopo {have} di {} byte", l.size)));
    }
    let actual = hex(&hasher.finalize());
    if have != l.size || actual != l.hex {
        let _ = std::fs::remove_file(&partial);
        return Err(format!(
            "il file scaricato per {} non corrisponde al checksum sha256 fissato ({have} di {} byte, sha256:{actual} invece di {digest}); l'ho scartato. Premi Riprova.",
            e.name, l.size
        ));
    }
    std::fs::rename(&partial, &final_path).map_err(|err| err.to_string())
}

/// Downloads what is missing of `e` from `registry` (`https://registry.ollama.ai`).
/// `registry` empty: downloads are off, only models already on disk succeed.
pub fn pull(e: &Entry, store: &Store, registry: &str, progress: &mut dyn FnMut(Value)) -> Result<(), String> {
    pull_until(e, store, registry, progress, &AtomicBool::new(false))
}

/// The error of a download stopped by `stop` (pause): its partial files are kept.
pub const PAUSED: &str = "download in pausa";

/// [`pull`] that stops between chunks once `stop` is set, keeping what it downloaded.
pub fn pull_until(e: &Entry, store: &Store, registry: &str, progress: &mut dyn FnMut(Value), stop: &AtomicBool) -> Result<(), String> {
    pull_with_disk(e, store, registry, progress, stop, crate::facade::disk_free_gb(&store.own))
}

/// [`pull_until`] with `free_gb` the free space read on the models' disk.
pub fn pull_with_disk(e: &Entry, store: &Store, registry: &str, progress: &mut dyn FnMut(Value), stop: &AtomicBool, free_gb: Option<f64>) -> Result<(), String> {
    pull_with_floor(e, store, registry, progress, stop, free_gb, crate::facade::DOWNLOAD_DISK_FLOOR_GB)
}

/// [`pull_with_disk`] keeping `floor_gb` free beside the download.
pub fn pull_with_floor(e: &Entry, store: &Store, registry: &str, progress: &mut dyn FnMut(Value), stop: &AtomicBool, free_gb: Option<f64>, floor_gb: f64) -> Result<(), String> {
    progress(json!({"status": "pulling manifest"}));
    if store.resolve(e).is_ok() {
        progress(json!({"status": "verifying sha256 digest"}));
        progress(json!({"status": "success"}));
        return Ok(());
    }
    if registry.is_empty() {
        return Err(format!("{} is not on disk and downloads are off (model-engine.json \"allow_pull\": true turns them on)", e.name));
    }
    let url = format!("{registry}/v2/library/{}/manifests/{}", e.repo, e.tag);
    let bytes = fetch(&url, None)?.read_all().map_err(|err| unreachable(&url, &err.message))?;
    let got = sha256_hex(&bytes);
    if got != e.manifest_digest {
        return Err(format!(
            "il manifest di {} nel registro è sha256:{got}, non quello fissato sha256:{}: non lo scarico. Serve una versione di Earendel che fissi il nuovo manifest.",
            e.name, e.manifest_digest
        ));
    }
    let layers = parse_manifest(&bytes)?;
    // The disk check of every level's download (2026-11-26: Heavy's 40 GB had none and could fill
    // the disk): what is still to download, beside the floor that stays free.
    let need = layers.iter().filter(|l| store.blob(&l.hex, Some(l.size)).is_err()).map(|l| l.size).sum::<u64>() as f64 / 1e9;
    if let Some(why) = crate::downloads::disk_short(&crate::facade::level_and_model(e), need, free_gb, floor_gb) {
        return Err(why);
    }
    // Every layer's size first, so the setup window shows the whole model's total from the start.
    for l in &layers {
        let have = if store.blob(&l.hex, Some(l.size)).is_ok() { l.size } else { 0 };
        progress(json!({"status": format!("pulling {}", &l.hex[..12]), "digest": format!("sha256:{}", l.hex), "total": l.size, "completed": have}));
    }
    for l in &layers {
        layer(store, registry, e, l, progress, stop)?;
    }
    progress(json!({"status": "verifying sha256 digest"}));
    progress(json!({"status": "writing manifest"}));
    let blobs = store.own.join("blobs");
    std::fs::write(blobs.join(format!("sha256-{got}")), &bytes).map_err(|err| err.to_string())?;
    let dir = store.own.join("manifests").join(&e.repo);
    std::fs::create_dir_all(&dir).map_err(|err| err.to_string())?;
    std::fs::write(dir.join(&e.tag), &bytes).map_err(|err| err.to_string())?;
    store.resolve(e)?;
    progress(json!({"status": "success"}));
    Ok(())
}
