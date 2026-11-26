//! Large pieces the first chat does not need (founder, 2026-11-26: the app stays a reasonable size):
//! the voice's weights. Each is pinned in the app (url, size, SHA-256 per file, written by the build
//! script that used to copy it inside), fetched after the first chat in the background by the
//! levels' own machinery ([`crate::offer_downloads::fetch`]: resumed with `Range`, checked by SHA-256,
//! a pause keeps the partial file), unpacked into `<support>/pieces/<id>/` and marked verified there.
//!
//! Where a piece is used from: the support folder's verified copy, else the copy the app ships
//! (`bundled`, when every file it needs is there: tonight's build ships them inside), else nowhere
//! yet, and the feature says it is still downloading.

use serde_json::Value;
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;

/// What a downloaded file becomes.
#[derive(Debug, Clone, PartialEq)]
pub enum Unpack {
    /// The file itself, under its name.
    Plain,
    /// A zip holding a folder of the file's name (a Core ML `.mlmodelc`).
    Zip,
    /// A tar.bz2 whose folder `root` holds the entries `take`.
    TarBz2 { root: String, take: Vec<String> },
}

#[derive(Debug, Clone, PartialEq)]
pub struct PieceFile {
    /// The name in the piece's folder (for an archive, the archive's).
    pub name: String,
    pub url: String,
    pub size: u64,
    pub sha256: String,
    pub unpack: Unpack,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Piece {
    /// `voice-stt`: its folder under `<support>/pieces/` and its row in `/earendel/downloads`.
    pub id: String,
    /// The model it carries («Whisper large-v3-turbo»): the person reads it after what it is for
    /// ([`Piece::title`]).
    pub label: String,
    pub files: Vec<PieceFile>,
    /// The entries a usable copy has (the program's arguments point at them).
    pub needs: Vec<String>,
    /// The copy inside the app, when the build put one there.
    pub bundled: Option<PathBuf>,
    /// Where it goes under the support folder, when not `pieces/<id>` (the package mirror's own
    /// layout, which the sandbox reads: `offline-packages/python/cp312`).
    pub place: Option<String>,
    /// What its files are, for whoever lists them (the mirror's `manifest.json` rows).
    pub meta: Value,
}

impl Piece {
    /// «Voce: dettatura (Whisper large-v3-turbo)»: what it is for, then the model.
    pub fn title(&self) -> String {
        let what = match self.id.as_str() {
            "voice-stt" => earendel_i18n::tr("Voce: dettatura"),
            "voice-tts" => earendel_i18n::tr("Voce: lettura ad alta voce"),
            "packages-python" => earendel_i18n::tr("Librerie Python"),
            _ => self.id.as_str(),
        };
        if self.label.is_empty() {
            what.to_string()
        } else {
            format!("{what} ({})", self.label)
        }
    }

    /// Its row's `role` in `/earendel/downloads`: `voice` or `packages`.
    pub fn role(&self) -> &'static str {
        if self.id.starts_with("packages-") {
            "packages"
        } else {
            "voice"
        }
    }

    pub fn total(&self) -> u64 {
        self.files.iter().map(|f| f.size).sum()
    }

    pub fn dir(&self, support: &Path) -> PathBuf {
        match &self.place {
            Some(p) => support.join(p),
            None => support.join("pieces").join(&self.id),
        }
    }

    /// The pins as one line per file: a copy made under other pins (another app version) is not
    /// this piece.
    fn fingerprint(&self) -> String {
        let mut h = Sha256::new();
        for f in &self.files {
            h.update(format!("{} {} {}\n", f.name, f.size, f.sha256));
        }
        h.finalize().iter().map(|b| format!("{b:02x}")).collect()
    }

    fn has(&self, dir: &Path) -> bool {
        self.needs.iter().all(|n| dir.join(n).exists())
    }

    /// The support folder's copy is there and was verified under these pins.
    pub fn verified(&self, support: &Path) -> bool {
        let dir = self.dir(support);
        std::fs::read_to_string(dir.join(".verified")).is_ok_and(|m| m.trim() == self.fingerprint()) && self.has(&dir)
    }

    /// Where the piece is used from: the verified download, else the app's copy, else nowhere.
    pub fn located(&self, support: &Path) -> Option<PathBuf> {
        if self.verified(support) {
            return Some(self.dir(support));
        }
        self.bundled.as_ref().filter(|b| self.has(b)).cloned()
    }

    /// Neither the support folder nor the app has it: it is downloaded.
    pub fn missing(&self, support: &Path) -> bool {
        self.located(support).is_none()
    }

    /// Downloads and unpacks every file into the support folder, then marks it verified.
    /// `progress(file, bytes of that file)`; `stop` pauses between chunks, keeping what arrived
    /// ([`crate::pull::PAUSED`]).
    pub fn fetch(&self, support: &Path, progress: &mut dyn FnMut(&str, u64), stop: &AtomicBool) -> Result<(), String> {
        let dir = self.dir(support);
        let work = dir.join(".download");
        std::fs::create_dir_all(&work).map_err(|e| e.to_string())?;
        let _ = std::fs::remove_file(dir.join(".verified"));
        for f in &self.files {
            if f.name.contains('/') || f.name.starts_with('.') {
                return Err(format!("nome non valido nel pin: {}", f.name));
            }
            // A plain file already in place under its pin (an interrupted run got that far) stays.
            if f.unpack == Unpack::Plain && file_sha256(&dir.join(&f.name)).is_some_and(|h| h == f.sha256) {
                progress(&f.name, f.size);
                continue;
            }
            let file = match f.unpack {
                Unpack::Zip => work.join(format!("{}.zip", f.name)),
                _ => work.join(&f.name),
            };
            let name = f.name.clone();
            crate::offer_downloads::fetch(&f.url, &file, f.size, &f.sha256, &mut |done| progress(&name, done), stop).map_err(|e| {
                if stop.load(std::sync::atomic::Ordering::SeqCst) {
                    crate::pull::PAUSED.to_string()
                } else {
                    crate::downloads::hf_failure(&f.name, &e)
                }
            })?;
            let out = |entry: &str, from: &Path| -> Result<(), String> {
                let to = dir.join(entry);
                if to.is_dir() {
                    std::fs::remove_dir_all(&to).map_err(|e| e.to_string())?;
                } else if to.exists() {
                    std::fs::remove_file(&to).map_err(|e| e.to_string())?;
                }
                std::fs::rename(from, &to).map_err(|e| format!("{entry}: {e}"))
            };
            match &f.unpack {
                Unpack::Plain => out(&f.name, &file)?,
                Unpack::Zip => {
                    let tmp = work.join(format!("unzip-{}", f.name));
                    let _ = std::fs::remove_dir_all(&tmp);
                    // A Mac's zip carries `__MACOSX` resource forks: left out, as bundle-voice.sh does.
                    run("/usr/bin/unzip", &["-q".as_ref(), "-o".as_ref(), file.as_os_str(), "-x".as_ref(), "__MACOSX/*".as_ref(), "-d".as_ref(), tmp.as_os_str()])?;
                    let folder = tmp.join(&f.name);
                    if !folder.exists() {
                        return Err(format!("{}: l'archivio non contiene {}", f.name, f.name));
                    }
                    out(&f.name, &folder)?;
                }
                Unpack::TarBz2 { root, take } => {
                    let tmp = work.join(format!("untar-{}", f.name));
                    let _ = std::fs::remove_dir_all(&tmp);
                    std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
                    run("/usr/bin/tar", &["-xjf".as_ref(), file.as_os_str(), "-C".as_ref(), tmp.as_os_str()])?;
                    for entry in take {
                        let from = tmp.join(root).join(entry);
                        if !from.exists() {
                            return Err(format!("{}: l'archivio non contiene {root}/{entry}", f.name));
                        }
                        out(entry, &from)?;
                    }
                }
            }
        }
        std::fs::remove_dir_all(&work).map_err(|e| e.to_string())?;
        if !self.has(&dir) {
            return Err(format!("{}: dopo il download manca qualcosa di {:?}", self.id, self.needs));
        }
        std::fs::write(dir.join(".verified"), self.fingerprint()).map_err(|e| e.to_string())
    }
}

fn file_sha256(path: &Path) -> Option<String> {
    use std::io::Read;
    let mut f = std::fs::File::open(path).ok()?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let n = f.read(&mut buf).ok()?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Some(h.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

fn run(program: &str, args: &[&std::ffi::OsStr]) -> Result<(), String> {
    let out = std::process::Command::new(program).args(args).output().map_err(|e| format!("{program}: {e}"))?;
    if out.status.success() {
        Ok(())
    } else {
        Err(format!("{program}: {}", String::from_utf8_lossy(&out.stderr).trim()))
    }
}

fn unpack_of(v: &Value) -> Option<Unpack> {
    match v {
        Value::Null => Some(Unpack::Plain),
        Value::String(s) if s == "zip" => Some(Unpack::Zip),
        Value::Object(o) => {
            let t = o.get("tar_bz2")?;
            let take = t["take"].as_array()?.iter().map(|e| e.as_str().map(str::to_string)).collect::<Option<Vec<_>>>()?;
            Some(Unpack::TarBz2 { root: t["root"].as_str()?.to_string(), take })
        }
        _ => None,
    }
}

/// The piece of one side of `voice.json` (`"piece": {id, label, bundled, needs, files: [{name, url,
/// size, sha256, unpack?}]}`); `bundled` is relative to the voice folder `dir`. `None` for a side
/// whose weights the app ships without pins (the manifests before 2026-11-26).
pub fn from_voice_side(side: &Value, dir: &Path) -> Option<Piece> {
    let p = side.get("piece")?;
    let files = p["files"]
        .as_array()?
        .iter()
        .map(|f| {
            let sha = f["sha256"].as_str().filter(|s| s.len() == 64 && s.chars().all(|c| c.is_ascii_hexdigit()))?;
            Some(PieceFile { name: f["name"].as_str()?.to_string(), url: f["url"].as_str()?.to_string(), size: f["size"].as_u64()?, sha256: sha.to_ascii_lowercase(), unpack: unpack_of(&f["unpack"])? })
        })
        .collect::<Option<Vec<_>>>()?;
    let bundled = p["bundled"].as_str().map(|b| if b == "." || b.is_empty() { dir.to_path_buf() } else { dir.join(b) });
    Some(Piece {
        id: p["id"].as_str()?.to_string(),
        label: p["label"].as_str().unwrap_or("").to_string(),
        files,
        needs: p["needs"].as_array().map(|n| n.iter().filter_map(|e| e.as_str().map(str::to_string)).collect()).unwrap_or_default(),
        bundled,
        place: None,
        meta: Value::Null,
    })
}
