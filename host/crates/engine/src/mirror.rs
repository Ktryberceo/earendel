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
pub const CARGO_ID: &str = "packages-cargo";

/// scripts/offline-packages/sources.py's output for the crates of cargo/Cargo.lock: url, size and the
/// lock's SHA-256 of every `.crate`.
const CARGO: &str = include_str!("../../../../scripts/offline-packages/cargo/sources-cargo.json");

/// The pinned npm cache as a piece ([`npm_piece_from`]).
pub fn npm_piece() -> Option<Piece> {
    npm_piece_from_pins()
}

/// The pinned crates as a piece placed in `offline-packages/cargo/vendor` (staged beside it).
pub fn cargo_piece() -> Option<Piece> {
    cargo_piece_from(&serde_json::from_str(CARGO).ok()?)
}

/// [`cargo_piece`] from `sources` (`[{name, version, url, size, sha256}]`).
pub fn cargo_piece_from(sources: &Value) -> Option<Piece> {
    let ok = |s: &str| !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.' | '+'));
    let files = sources
        .as_array()?
        .iter()
        .map(|r| {
            let (name, version) = (r["name"].as_str().filter(|n| ok(n))?, r["version"].as_str().filter(|v| ok(v))?);
            let sha = r["sha256"].as_str().filter(|s| s.len() == 64 && s.chars().all(|c| c.is_ascii_hexdigit()))?;
            Some(PieceFile { name: format!("{name}-{version}.crate"), url: r["url"].as_str()?.to_string(), size: r["size"].as_u64()?, sha256: sha.to_ascii_lowercase(), unpack: Unpack::Crate })
        })
        .collect::<Option<Vec<_>>>()?;
    Some(Piece {
        id: CARGO_ID.into(),
        label: format!("{} crates", files.len()),
        needs: files.iter().map(|f| f.name.trim_end_matches(".crate").to_string()).collect(),
        files,
        bundled: None,
        place: Some("offline-packages/cargo/vendor".into()),
        meta: sources.clone(),
    })
}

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
        CARGO_ID => Some("cargo"),
        NPM_ID => Some("npm"),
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
    if eco == "npm" {
        let lock = piece.meta["lock"]["packages"].as_object().cloned().unwrap_or_default();
        let mut seen = std::collections::BTreeSet::new();
        let rows: Vec<Value> = lock.iter().filter(|(p, e)| !p.is_empty() && e.get("resolved").is_some()).filter_map(|(p, e)| {
            let name = e["name"].as_str().map(str::to_string).unwrap_or_else(|| p.rsplit("node_modules/").next().unwrap_or(p).to_string());
            let version = e["version"].as_str()?.to_string();
            seen.insert((name.clone(), version.clone())).then(|| json!({"name": name, "version": version, "license": e["license"].as_str().unwrap_or(""), "ok": true}))
        }).collect();
        let path = support.join("offline-packages/manifest.json");
        let mut m = read_json(&path);
        m["npm"] = Value::Array(rows);
        write_json(&path, &m)?;
    }
    if eco == "cargo" {
        let rows: Vec<Value> = piece.meta.as_array().map(|rows| rows.iter().map(|r| json!({"name": r["name"], "version": r["version"], "license": r["license"].as_str().unwrap_or(""), "ok": true})).collect()).unwrap_or_default();
        let path = support.join("offline-packages/manifest.json");
        let mut m = read_json(&path);
        m["crates"] = Value::Array(rows);
        write_json(&path, &m)?;
    }
    set_status(support, eco, "ready", 100.0)
}

/// `pandas-3.1.1-cp312-….whl` → (`pandas`, `3.1.1`): a wheel's own name and version.
fn wheel_name_version(file: &str) -> (String, String) {
    let mut parts = file.splitn(3, '-');
    (parts.next().unwrap_or("").replace('_', "-"), parts.next().unwrap_or("").to_string())
}

// --- npm ------------------------------------------------------------------------------------------
//
// npm's cache (`npm/cache/_cacache`, cacache's layout: content by sha512, an index by key) filled
// without npm: each pinned tarball of the lock, checked by SHA-256 and by the lock's sha512, stored
// as content with the index entry npm writes for it; and for each package the registry document
// npm asks for first, written from the lock itself with only its versions, so `npm install
// --offline` resolves to exactly what is cached (the registry's own document lists versions that
// are not). Keys and headers as npm 11 wrote the mirror the app shipped until 2026-11-26.

pub const NPM_ID: &str = "packages-npm";

const REGISTRY: &str = "https://registry.npmjs.org/";

/// The pinned npm tarballs (scripts/offline-packages/sources.py npm) and the lock they come from.
const NPM_SOURCES: &str = include_str!("../../../../scripts/offline-packages/npm/sources-npm.json");
const NPM_LOCK: &str = include_str!("../../../../scripts/offline-packages/npm/package-lock.json");

/// The npm cache as a piece placed in `offline-packages/npm/cache` (staged beside it).
pub fn npm_piece_from_pins() -> Option<Piece> {
    npm_piece_from(&serde_json::from_str(NPM_SOURCES).ok()?, &serde_json::from_str(NPM_LOCK).ok()?)
}

/// [`npm_piece_from_pins`] from `sources` (`[{name, version, url, size, sha256, integrity}]`) and
/// the lock (`{"packages": {path: entry}}`).
pub fn npm_piece_from(sources: &Value, lock: &Value) -> Option<Piece> {
    let files = sources
        .as_array()?
        .iter()
        .map(|r| {
            let (name, version, url) = (r["name"].as_str()?, r["version"].as_str()?, r["url"].as_str().filter(|u| u.starts_with("https://") || u.starts_with("http://"))?);
            let sha = r["sha256"].as_str().filter(|s| s.len() == 64 && s.chars().all(|c| c.is_ascii_hexdigit()))?;
            let integrity = r["integrity"].as_str().filter(|i| i.starts_with("sha512-"))?;
            let file = format!("{}-{version}.tgz", name.replace('/', "+"));
            if file.starts_with('.') || version.contains('/') {
                return None;
            }
            // The cache's key is the registry URL the lock names, wherever the bytes came from.
            let key = r["resolved"].as_str().unwrap_or(url).to_string();
            Some(PieceFile { name: file, url: url.to_string(), size: r["size"].as_u64()?, sha256: sha.to_ascii_lowercase(), unpack: Unpack::Npm { integrity: integrity.to_string(), key } })
        })
        .collect::<Option<Vec<_>>>()?;
    lock.get("packages")?.as_object()?;
    Some(Piece {
        id: NPM_ID.into(),
        label: format!("{} {}", files.len(), earendel_i18n::tr("pacchetti")),
        needs: vec!["_cacache/index-v5".into(), "_cacache/content-v2".into()],
        files,
        bundled: None,
        place: Some("offline-packages/npm/cache".into()),
        meta: json!({"sources": sources, "lock": lock}),
    })
}

/// The cache's path of the content whose sha512 is `digest`.
fn content_path(cache: &Path, digest: &[u8]) -> std::path::PathBuf {
    let hex: String = digest.iter().map(|b| format!("{b:02x}")).collect();
    cache.join("_cacache/content-v2/sha512").join(&hex[..2]).join(&hex[2..4]).join(&hex[4..])
}

fn sha512_of(bytes: &[u8]) -> Vec<u8> {
    use sha2::Digest;
    sha2::Sha512::digest(bytes).to_vec()
}

/// A tarball verified and stored in `cache` under `integrity`, with its index entry for `url`.
pub(crate) fn store_tarball(cache: &Path, file: &Path, url: &str, integrity: &str) -> Result<(), String> {
    let bytes = std::fs::read(file).map_err(|e| e.to_string())?;
    let digest = sha512_of(&bytes);
    if format!("sha512-{}", base64(&digest)) != integrity {
        return Err(format!("{url}: l'impronta sha512 non è quella del lock: file scartato"));
    }
    let to = content_path(cache, &digest);
    std::fs::create_dir_all(to.parent().ok_or("no folder")?).map_err(|e| e.to_string())?;
    std::fs::rename(file, &to).map_err(|e| e.to_string())?;
    let headers = json!({"cache-control": "public, immutable, max-age=31557600", "content-type": "application/octet-stream"});
    put_index(cache, url, integrity, bytes.len(), json!({}), headers)
}

/// The tarball for `url` is already in `cache` (an interrupted run got that far).
pub(crate) fn tarball_in_place(cache: &Path, integrity: &str, size: u64) -> Option<bool> {
    let raw = integrity.strip_prefix("sha512-")?;
    let digest = unbase64(raw)?;
    Some(std::fs::metadata(content_path(cache, &digest)).is_ok_and(|m| m.len() == size))
}

/// One index entry as make-fetch-happen writes it: the bucket is the key's sha256, the line the
/// entry's sha1 and the entry.
fn put_index(cache: &Path, url: &str, integrity: &str, size: usize, req: Value, res: Value) -> Result<(), String> {
    use sha2::Digest;
    let key = format!("make-fetch-happen:request-cache:{url}");
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0);
    let entry = json!({"key": key, "integrity": integrity, "time": now, "size": size,
                       "metadata": {"time": now, "url": url, "reqHeaders": req, "resHeaders": res, "options": {"compress": true}}});
    let text = serde_json::to_string(&entry).map_err(|e| e.to_string())?;
    let bucket: String = sha2::Sha256::digest(key.as_bytes()).iter().map(|b| format!("{b:02x}")).collect();
    let path = cache.join("_cacache/index-v5").join(&bucket[..2]).join(&bucket[2..4]).join(&bucket[4..]);
    std::fs::create_dir_all(path.parent().ok_or("no folder")?).map_err(|e| e.to_string())?;
    let line = format!("\n{}\t{text}", sha1_hex(text.as_bytes()));
    use std::io::Write;
    std::fs::OpenOptions::new().create(true).append(true).open(&path).and_then(|mut f| f.write_all(line.as_bytes())).map_err(|e| e.to_string())
}

/// For every package of the lock, the registry document npm reads before it resolves, with only
/// the lock's versions (other systems' optional packages too: npm reads them to skip them).
pub(crate) fn write_packuments(cache: &Path, meta: &Value) -> Result<(), String> {
    let lock = meta["lock"]["packages"].as_object().ok_or("lock without packages")?;
    let mut packages: std::collections::BTreeMap<String, (serde_json::Map<String, Value>, Option<String>)> = Default::default();
    for (path, entry) in lock {
        let (Some(version), Some(resolved), Some(integrity)) = (entry["version"].as_str(), entry["resolved"].as_str(), entry["integrity"].as_str()) else { continue };
        if path.is_empty() {
            continue;
        }
        let name = entry["name"].as_str().map(str::to_string).unwrap_or_else(|| path.rsplit("node_modules/").next().unwrap_or(path).to_string());
        let mut manifest = serde_json::Map::new();
        manifest.insert("name".into(), json!(name));
        manifest.insert("version".into(), json!(version));
        for key in ["dependencies", "optionalDependencies", "peerDependencies", "peerDependenciesMeta", "bin", "engines", "os", "cpu", "license", "deprecated", "hasInstallScript", "funding"] {
            if let Some(v) = entry.get(key) {
                manifest.insert(key.into(), v.clone());
            }
        }
        manifest.insert("dist".into(), json!({"tarball": resolved, "integrity": integrity}));
        let slot = packages.entry(name).or_default();
        slot.0.insert(version.to_string(), Value::Object(manifest));
        // The hoisted copy (node_modules/<name>) is the one a plain range resolves to.
        if path.matches("node_modules/").count() == 1 {
            slot.1 = Some(version.to_string());
        }
    }
    for (name, (versions, top)) in packages {
        let latest = top.or_else(|| versions.keys().last().cloned()).unwrap_or_default();
        let doc = json!({"name": name, "dist-tags": {"latest": latest}, "versions": versions, "modified": "2026-11-26T00:00:00.000Z"});
        let bytes = serde_json::to_vec(&doc).map_err(|e| e.to_string())?;
        let digest = sha512_of(&bytes);
        let integrity = format!("sha512-{}", base64(&digest));
        let to = content_path(cache, &digest);
        std::fs::create_dir_all(to.parent().ok_or("no folder")?).map_err(|e| e.to_string())?;
        std::fs::write(&to, &bytes).map_err(|e| e.to_string())?;
        let url = format!("{REGISTRY}{}", name.replace('/', "%2f"));
        let res = json!({"cache-control": "public, max-age=300", "content-type": "application/json", "vary": "accept-encoding, accept"});
        put_index(cache, &url, &integrity, bytes.len(), json!({"accept": "application/json"}), res)?;
    }
    Ok(())
}

const B64: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

fn base64(bytes: &[u8]) -> String {
    let mut out = String::new();
    for chunk in bytes.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (u32::from(b[0]) << 16) | (u32::from(b[1]) << 8) | u32::from(b[2]);
        for i in 0..4 {
            if i <= chunk.len() {
                out.push(B64[((n >> (18 - 6 * i)) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

fn unbase64(text: &str) -> Option<Vec<u8>> {
    let mut bits = 0u32;
    let mut count = 0;
    let mut out = Vec::new();
    for c in text.bytes().filter(|c| *c != b'=') {
        let v = B64.iter().position(|x| *x == c)? as u32;
        bits = (bits << 6) | v;
        count += 6;
        if count >= 8 {
            count -= 8;
            out.push((bits >> count) as u8);
            bits &= (1 << count) - 1;
        }
    }
    Some(out)
}

/// SHA-1 (FIPS 180-4), for cacache's index lines only (it drops a line whose sha1 does not match).
fn sha1_hex(data: &[u8]) -> String {
    let mut h: [u32; 5] = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0];
    let mut msg = data.to_vec();
    let bit_len = (data.len() as u64).wrapping_mul(8);
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());
    for block in msg.chunks(64) {
        let mut w = [0u32; 80];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([block[4 * i], block[4 * i + 1], block[4 * i + 2], block[4 * i + 3]]);
        }
        for i in 16..80 {
            w[i] = (w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16]).rotate_left(1);
        }
        let (mut a, mut b, mut c, mut d, mut e) = (h[0], h[1], h[2], h[3], h[4]);
        for (i, wi) in w.iter().enumerate() {
            let (f, k) = match i {
                0..=19 => ((b & c) | (!b & d), 0x5A827999),
                20..=39 => (b ^ c ^ d, 0x6ED9EBA1),
                40..=59 => ((b & c) | (b & d) | (c & d), 0x8F1BBCDC),
                _ => (b ^ c ^ d, 0xCA62C1D6),
            };
            let t = a.rotate_left(5).wrapping_add(f).wrapping_add(e).wrapping_add(k).wrapping_add(*wi);
            e = d;
            d = c;
            c = b.rotate_left(30);
            b = a;
            a = t;
        }
        for (x, y) in h.iter_mut().zip([a, b, c, d, e]) {
            *x = x.wrapping_add(y);
        }
    }
    h.iter().map(|x| format!("{x:08x}")).collect()
}

#[cfg(test)]
mod tests {
    #[test]
    fn sha1_and_base64_match_their_references() {
        assert_eq!(super::sha1_hex(b"abc"), "a9993e364706816aba3e25717850c26c9cd0d89d");
        assert_eq!(super::sha1_hex(b""), "da39a3ee5e6b4b0d3255bfef95601890afd80709");
        assert_eq!(super::base64(b"Man"), "TWFu");
        assert_eq!(super::base64(b"Ma"), "TWE=");
        assert_eq!(super::unbase64("TWE=").unwrap(), b"Ma");
    }
}
