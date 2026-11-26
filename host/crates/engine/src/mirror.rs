//! The package mirror a job installs from without internet (`<support>/offline-packages`, the layout
//! the sandbox reads: host/crates/sandbox/src/toolchains.rs, offline.rs). The notary refused it inside
//! the app (2026-11-26: 374 unsigned `.so` in twelve wheels, 12 binaries in npm's cache), so the engine
//! fetches it after the first chat, as [`crate::pieces`], from the official registries, every file
//! checked against the pins the app carries (scripts/offline-packages/, compiled into this binary).
//!
//! Beside the packages it keeps `manifest.json` (what a job may install, read by the sandbox) and
//! `status.json` (`{"python": {"state", "percent"}}`: how far each ecosystem is, so the sandbox says
//! «the Python libraries are still downloading (40%)» instead of an internal reason).

use crate::pieces::{Piece, PieceFile, Unpack};
use serde_json::{json, Value};
use std::path::Path;

/// scripts/offline-packages/sources.py's output for the app's Python 3.12: url, size and the pin's
/// SHA-256 of every wheel.
const PYTHON_CP312: &str = include_str!("../../../../scripts/offline-packages/python/sources-python-cp312.json");

pub const PYTHON_ID: &str = "packages-python";

/// The pinned wheels of the app's Python as a piece placed in `offline-packages/python/cp312`.
pub fn python_piece() -> Option<Piece> {
    python_piece_from(&serde_json::from_str(PYTHON_CP312).ok()?)
}

/// [`python_piece`] from `sources` (`[{name, version, file, url, size, sha256, license}]`).
pub fn python_piece_from(sources: &Value) -> Option<Piece> {
    let rows = sources.as_array()?;
    let files = rows
        .iter()
        .map(|r| {
            let file = r["file"].as_str().filter(|f| f.ends_with(".whl") && !f.contains('/'))?;
            let sha = r["sha256"].as_str().filter(|s| s.len() == 64 && s.chars().all(|c| c.is_ascii_hexdigit()))?;
            Some(PieceFile { name: file.to_string(), url: r["url"].as_str()?.to_string(), size: r["size"].as_u64()?, sha256: sha.to_ascii_lowercase(), unpack: Unpack::Plain })
        })
        .collect::<Option<Vec<_>>>()?;
    Some(Piece {
        id: PYTHON_ID.into(),
        label: format!("{} {}", files.len(), earendel_i18n::tr("pacchetti")),
        needs: files.iter().map(|f| f.name.clone()).collect(),
        files,
        bundled: None,
        place: Some("offline-packages/python/cp312".into()),
        meta: sources.clone(),
    })
}

/// The ecosystem a mirror piece fills (`python`), `None` for other pieces.
pub fn ecosystem(piece_id: &str) -> Option<&'static str> {
    match piece_id {
        PYTHON_ID => Some("python"),
        _ => None,
    }
}

fn read_json(path: &Path) -> Value {
    std::fs::read(path).ok().and_then(|b| serde_json::from_slice(&b).ok()).filter(Value::is_object).unwrap_or_else(|| json!({}))
}

fn write_json(path: &Path, v: &Value) -> Result<(), String> {
    let dir = path.parent().ok_or("no folder")?;
    std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let tmp = path.with_extension("json.tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(v).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, path).map_err(|e| e.to_string())
}

/// `offline-packages/status.json`: each ecosystem's state (`queued`, `downloading`, `paused`,
/// `failed`, `ready`) and whole per cent.
pub fn status(support: &Path) -> Value {
    read_json(&support.join("offline-packages/status.json"))
}

pub fn set_status(support: &Path, ecosystem: &str, state: &str, percent: f64) -> Result<(), String> {
    let path = support.join("offline-packages/status.json");
    let mut v = read_json(&path);
    v[ecosystem] = json!({"state": state, "percent": percent.clamp(0.0, 100.0).floor() as u64});
    write_json(&path, &v)
}

/// A mirror piece is in place: its rows in `manifest.json` (the other ecosystems' kept), its status
/// ready.
pub fn finished(support: &Path, piece: &Piece) -> Result<(), String> {
    let Some(eco) = ecosystem(&piece.id) else { return Ok(()) };
    if eco == "python" {
        let sources = &piece.meta;
        let by_file = |file: &str| sources.as_array().and_then(|rows| rows.iter().find(|r| r["file"] == file).cloned());
        let rows: Vec<Value> = piece
            .files
            .iter()
            .map(|f| {
                let r = by_file(&f.name).unwrap_or_default();
                let (name, version) = match (r["name"].as_str(), r["version"].as_str()) {
                    (Some(n), Some(v)) => (n.to_string(), v.to_string()),
                    _ => wheel_name_version(&f.name),
                };
                json!({"name": name, "version": version, "file": f.name, "license": r["license"].as_str().unwrap_or(""), "ok": true})
            })
            .collect();
        let path = support.join("offline-packages/manifest.json");
        let mut m = read_json(&path);
        if !m["python"].is_object() {
            m["python"] = json!({});
        }
        m["python"]["cp312"] = Value::Array(rows);
        write_json(&path, &m)?;
    }
    set_status(support, eco, "ready", 100.0)
}

/// `pandas-3.1.1-cp312-….whl` → (`pandas`, `3.1.1`): a wheel's own name and version.
fn wheel_name_version(file: &str) -> (String, String) {
    let mut parts = file.splitn(3, '-');
    (parts.next().unwrap_or("").replace('_', "-"), parts.next().unwrap_or("").to_string())
}
