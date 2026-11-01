//! «Scarica» for the catalog's models (offers.rs, final26 point 46): each file from Hugging Face at
//! the commit the catalog pins (`/<repo>/resolve/<revision>/<file>`), resumed where it stopped
//! (`Range`), its size and SHA-256 checked against the catalog before it counts as installed. A
//! file whose bytes do not match is deleted, never used. Files go to `<models>/offers/<repo>/`.

use crate::offers::{Offer, OFFERS};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

pub const HUGGING_FACE: &str = "https://huggingface.co";

#[derive(Debug, Clone, PartialEq)]
pub struct Progress {
    /// downloading, verifying, installed, failed, cancelled
    pub state: String,
    pub done: u64,
    pub total: u64,
    pub error: Option<String>,
}

#[derive(Default)]
pub struct OfferDownloads {
    running: Mutex<HashMap<String, (Progress, Arc<AtomicBool>)>>,
}

/// Where an offer's files go.
pub fn folder(models: &Path, offer: &Offer) -> PathBuf {
    models.join("offers").join(offer.repo.replace('/', "--"))
}

/// The model's and the projector's paths, when both are on disk with the catalog's size and the
/// SHA-256 recorded at download time (`<file>.sha256`).
pub fn installed(models: &Path, offer: &Offer) -> Option<(PathBuf, Option<PathBuf>)> {
    let dir = folder(models, offer);
    let ok = |file: &str, size: u64, sha: &str| {
        let path = dir.join(file);
        let right = std::fs::metadata(&path).is_ok_and(|m| m.len() == size)
            && std::fs::read_to_string(dir.join(format!("{file}.sha256"))).is_ok_and(|s| s.trim() == sha);
        right.then_some(path)
    };
    let model = ok(offer.file, offer.size_bytes, offer.sha256)?;
    match offer.mmproj {
        Some((file, size, sha)) => Some((model, Some(ok(file, size, sha)?))),
        None => Some((model, None)),
    }
}

/// One file: resumed from `<path>.part`, hashed as it arrives, renamed into place only when its
/// size and SHA-256 are the catalog's. `progress(done)` after each piece; `stop` ends it.
pub fn fetch(url: &str, path: &Path, size: u64, sha256: &str, progress: &mut dyn FnMut(u64), stop: &AtomicBool) -> Result<(), String> {
    let part = path.with_extension("gguf.part");
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let mut hasher = Sha256::new();
    let mut have = 0u64;
    if let Ok(mut f) = std::fs::File::open(&part) {
        let mut buf = vec![0u8; 1 << 20];
        loop {
            let n = f.read(&mut buf).map_err(|e| e.to_string())?;
            if n == 0 {
                break;
            }
            hasher.update(&buf[..n]);
            have += n as u64;
        }
    }
    if have > size {
        let _ = std::fs::remove_file(&part);
        return Err("il file parziale è più grande di quello vero: riparto da zero".into());
    }
    if have < size {
        let mut headers = vec![("User-Agent".to_string(), format!("Earendel/{}", env!("CARGO_PKG_VERSION")))];
        if have > 0 {
            headers.push(("Range".into(), format!("bytes={have}-")));
        }
        let request = earendel_setup::http::Request { url: url.to_string(), method: Some("GET".into()), data: None, headers, timeout: Some(60.0) };
        let mut response = earendel_setup::http::urlopen(&request).map_err(|e| format!("Hugging Face non ha risposto: {}", e.message))?;
        if have > 0 && response.status != 206 {
            // The server sent the whole file: start again from the first byte.
            hasher = Sha256::new();
            have = 0;
        }
        let mut out = std::fs::OpenOptions::new().create(true).write(true).append(have > 0).truncate(have == 0).open(&part).map_err(|e| e.to_string())?;
        loop {
            if stop.load(Ordering::SeqCst) {
                return Err("annullato".into());
            }
            let chunk = response.read(1 << 20).map_err(|e| format!("download interrotto: {}", e.message))?;
            if chunk.is_empty() {
                break;
            }
            if have + chunk.len() as u64 > size {
                let _ = std::fs::remove_file(&part);
                return Err("Hugging Face ha mandato più byte di quelli del catalogo: file scartato".into());
            }
            out.write_all(&chunk).map_err(|e| e.to_string())?;
            hasher.update(&chunk);
            have += chunk.len() as u64;
            progress(have);
        }
    }
    if have != size {
        return Err(format!("arrivati {have} byte su {size}: riprova, il download riparte da qui"));
    }
    let got = hex(&hasher.finalize());
    if got != sha256 {
        let _ = std::fs::remove_file(&part);
        return Err("l'impronta SHA-256 non è quella del catalogo: file scartato".into());
    }
    std::fs::rename(&part, path).map_err(|e| e.to_string())?;
    std::fs::write(path.with_extension("gguf.sha256"), sha256).map_err(|e| e.to_string())?;
    Ok(())
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

impl OfferDownloads {
    pub fn progress(&self, file: &str) -> Option<Progress> {
        self.running.lock().unwrap_or_else(|e| e.into_inner()).get(file).map(|(p, _)| p.clone())
    }

    fn set(&self, file: &str, update: impl FnOnce(&mut Progress)) {
        if let Some((p, _)) = self.running.lock().unwrap_or_else(|e| e.into_inner()).get_mut(file) {
            update(p);
        }
    }

    /// Starts the offer named by its model `file`, from `base` (Hugging Face, or a fake in tests).
    pub fn start(self: &Arc<Self>, file: &str, models: &Path, base: &str) -> Result<Value, String> {
        let offer = OFFERS.iter().find(|o| o.file == file).ok_or("questo modello non è nel catalogo")?;
        if installed(models, offer).is_some() {
            return Ok(json!({"file": file, "state": "installed"}));
        }
        let stop = Arc::new(AtomicBool::new(false));
        {
            let mut running = self.running.lock().unwrap_or_else(|e| e.into_inner());
            if running.get(file).is_some_and(|(p, _)| p.state == "downloading" || p.state == "verifying") {
                return Ok(json!({"file": file, "state": "downloading"}));
            }
            running.insert(file.into(), (Progress { state: "downloading".into(), done: 0, total: offer.total_bytes(), error: None }, stop.clone()));
        }
        let (me, dir, base) = (self.clone(), folder(models, offer), base.trim_end_matches('/').to_string());
        let answer = json!({"file": file, "state": "downloading"});
        let file = file.to_string();
        std::thread::spawn(move || {
            let mut parts = vec![(offer.file, offer.size_bytes, offer.sha256)];
            if let Some(m) = offer.mmproj {
                parts.push(m);
            }
            let mut before = 0u64;
            for (name, size, sha) in parts {
                let url = format!("{base}/{}/resolve/{}/{name}", offer.repo, offer.revision);
                let result = fetch(&url, &dir.join(name), size, sha, &mut |done| me.set(&file, |p| p.done = before + done), &stop);
                if let Err(why) = result {
                    let cancelled = stop.load(Ordering::SeqCst);
                    me.set(&file, |p| {
                        p.state = if cancelled { "cancelled".into() } else { "failed".into() };
                        p.error = Some(why);
                    });
                    return;
                }
                before += size;
            }
            me.set(&file, |p| {
                p.state = "installed".into();
                p.done = p.total;
            });
        });
        Ok(answer)
    }

    pub fn cancel(&self, file: &str) -> bool {
        match self.running.lock().unwrap_or_else(|e| e.into_inner()).get(file) {
            Some((_, stop)) => {
                stop.store(true, Ordering::SeqCst);
                true
            }
            None => false,
        }
    }
}
