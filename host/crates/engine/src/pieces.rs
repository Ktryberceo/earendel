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
    /// A tar.xz whose folder `root` holds the entries `take` (the official Node build:
    /// `node-v24.19.0-darwin-arm64/{bin,lib,…}`), fetched beside its place and moved there whole.
    TarXz { root: String, take: Vec<String> },
    /// The official Rust dist tar.xz (`rust-1.97.1-aarch64-apple-darwin/`): only `components` are
    /// extracted, each installed by its own `manifest.in` (`file:`/`dir:` lines) into one prefix, as
    /// the dist's install.sh would lay it out without running it; `keep` are files at the top
    /// (the licences), placed beside them.
    RustDist { root: String, components: Vec<String>, keep: Vec<String> },
    /// A crates.io source archive (`<name>-<version>.crate`, tar.gz of the folder `<name>-<version>`),
    /// unpacked as `cargo vendor --versioned-dirs` leaves it: the folder and its
    /// `.cargo-checksum.json` (every file's SHA-256, the archive's as `package`).
    Crate,
    /// An npm tarball, stored in the npm cache under the lock's `integrity` (sha512) with its index
    /// entry for `key`, the registry URL the lock names ([`crate::mirror`]).
    Npm { integrity: String, key: String },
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
            "packages-npm" => earendel_i18n::tr("Librerie Node"),
            "packages-cargo" => earendel_i18n::tr("Librerie Rust"),
            "tools-node" => "Node.js",
            "tools-rust" => "Rust",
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
        if self.id.starts_with("packages-") || self.id.starts_with("tools-") {
            "packages"
        } else {
            "voice"
        }
    }

    /// Whether the person wants this piece on this Mac now, as `<support>/arc-settings.json` says (the
    /// host's settings, which the app writes): the package copy only at a fenced terminal level
    /// (`terminal_level` "protected" or "ask"; the default, open, never uses it: founder 2026-11-30),
    /// the voice only once the person chose it (`voice`: true, at the introduction or in Settings).
    /// Read again whenever asked, so a level turned on or off in Settings counts at once.
    pub fn wanted(&self, support: &Path) -> bool {
        let settings: Value = std::fs::read(support.join("arc-settings.json")).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null);
        match self.role() {
            "packages" => matches!(settings["terminal_level"].as_str(), Some("protected" | "ask")),
            _ => settings["voice"] == true,
        }
    }

    /// The person used the voice (the microphone, reading aloud) before choosing it: that is the
    /// choice. `voice: true` is written into arc-settings.json, every other key kept, and its models
    /// download as if chosen at the introduction.
    pub fn choose_voice(support: &Path) -> Result<(), String> {
        let path = support.join("arc-settings.json");
        let mut settings: Value = std::fs::read(&path).ok().and_then(|b| serde_json::from_slice(&b).ok()).filter(Value::is_object).unwrap_or_else(|| serde_json::json!({}));
        if settings["voice"] == true {
            return Ok(());
        }
        settings["voice"] = Value::Bool(true);
        std::fs::create_dir_all(support).map_err(|e| e.to_string())?;
        let tmp = path.with_extension("json.voice");
        std::fs::write(&tmp, serde_json::to_vec(&settings).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o600));
        std::fs::rename(&tmp, &path).map_err(|e| e.to_string())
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

    /// Fetched into a folder beside its place and moved there whole at the end (the crates: the
    /// sandbox takes any `cargo/vendor` as ready, so a half-filled one must never be there; a tool of
    /// the toolchain pack likewise, and a pack folder no download made is never replaced).
    fn staged(&self) -> bool {
        self.files.iter().any(|f| matches!(f.unpack, Unpack::Crate | Unpack::Npm { .. } | Unpack::TarXz { .. } | Unpack::RustDist { .. }))
    }

    /// Where the piece is used from: the verified download, else the app's copy, else nowhere.
    pub fn located(&self, support: &Path) -> Option<PathBuf> {
        if self.verified(support) {
            return Some(self.dir(support));
        }
        // A staged piece's folder that no download made (scripts/offline-packages.sh on a developer's
        // Mac): it is used as it is, never replaced.
        let dir = self.dir(support);
        if self.staged() && dir.is_dir() && !dir.join(".verified").exists() {
            return Some(dir);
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
        let place = self.dir(support);
        let dir = if self.staged() { place.with_extension("partial") } else { place.clone() };
        let work = dir.join(".download");
        std::fs::create_dir_all(&work).map_err(|e| e.to_string())?;
        let _ = std::fs::remove_file(dir.join(".verified"));
        for f in &self.files {
            if f.name.contains('/') || f.name.starts_with('.') {
                return Err(earendel_i18n::trf!("nome non valido nel pin: {}", f.name));
            }
            // A plain file already in place under its pin (an interrupted run got that far) stays.
            if f.unpack == Unpack::Plain && file_sha256(&dir.join(&f.name)).is_some_and(|h| h == f.sha256) {
                progress(&f.name, f.size);
                continue;
            }
            let folder = f.name.strip_suffix(".crate").unwrap_or(&f.name).to_string();
            if let Unpack::Npm { integrity, .. } = &f.unpack {
                if crate::mirror::tarball_in_place(&dir, integrity, f.size) == Some(true) {
                    progress(&f.name, f.size);
                    continue;
                }
            }
            if f.unpack == Unpack::Crate && crate_in_place(&dir.join(&folder), &f.sha256) {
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
                        return Err(earendel_i18n::trf!("{}: l'archivio non contiene {}", f.name, f.name));
                    }
                    out(&f.name, &folder)?;
                }
                Unpack::Crate => {
                    let tmp = work.join(format!("untar-{folder}"));
                    let _ = std::fs::remove_dir_all(&tmp);
                    std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
                    run("/usr/bin/tar", &["-xzf".as_ref(), file.as_os_str(), "-C".as_ref(), tmp.as_os_str()])?;
                    let from = tmp.join(&folder);
                    if !from.is_dir() {
                        return Err(earendel_i18n::trf!("{}: l'archivio non contiene {}", f.name, folder));
                    }
                    write_crate_checksums(&from, &f.sha256)?;
                    out(&folder, &from)?;
                    let _ = std::fs::remove_file(&file);
                    let _ = std::fs::remove_dir_all(&tmp);
                }
                Unpack::Npm { integrity, key } => crate::mirror::store_tarball(&dir, &file, key, integrity)?,
                Unpack::TarBz2 { root, take } | Unpack::TarXz { root, take } => {
                    let tmp = work.join(format!("untar-{}", f.name));
                    let _ = std::fs::remove_dir_all(&tmp);
                    std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
                    let flags = if matches!(f.unpack, Unpack::TarXz { .. }) { "-xJf" } else { "-xjf" };
                    run("/usr/bin/tar", &[flags.as_ref(), file.as_os_str(), "-C".as_ref(), tmp.as_os_str()])?;
                    for entry in take {
                        let from = tmp.join(root).join(entry);
                        if !from.exists() {
                            return Err(earendel_i18n::trf!("{}: l'archivio non contiene {}/{}", f.name, root, entry));
                        }
                        out(entry, &from)?;
                    }
                }
                Unpack::RustDist { root, components, keep } => {
                    let tmp = work.join(format!("untar-{}", f.name));
                    let _ = std::fs::remove_dir_all(&tmp);
                    std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
                    // Only what is installed is extracted (the docs alone are 67,000 files).
                    let members: Vec<String> = std::iter::once("components".to_string()).chain(components.iter().cloned()).chain(keep.iter().cloned()).map(|m| format!("{root}/{m}")).collect();
                    let mut args: Vec<&std::ffi::OsStr> = vec!["-xJf".as_ref(), file.as_os_str(), "-C".as_ref(), tmp.as_os_str()];
                    args.extend(members.iter().map(|m| m.as_ref() as &std::ffi::OsStr));
                    run("/usr/bin/tar", &args)?;
                    install_rust_components(&tmp.join(root), components, &dir).map_err(|e| format!("{}: {e}", f.name))?;
                    for entry in keep {
                        out(entry, &tmp.join(root).join(entry))?;
                    }
                    let _ = std::fs::remove_file(&file);
                    let _ = std::fs::remove_dir_all(&tmp);
                }
            }
        }
        std::fs::remove_dir_all(&work).map_err(|e| e.to_string())?;
        // npm resolves from the registry's documents before it reads a tarball: written from the lock.
        if self.files.iter().any(|f| matches!(f.unpack, Unpack::Npm { .. })) {
            crate::mirror::write_packuments(&dir, &self.meta)?;
        }
        if !self.has(&dir) {
            return Err(earendel_i18n::trf!("{}: dopo il download manca qualcosa di {}", self.id, format!("{:?}", self.needs)));
        }
        std::fs::write(dir.join(".verified"), self.fingerprint()).map_err(|e| e.to_string())?;
        if dir != place {
            // Only a folder this download made is replaced (an old verified one under other pins).
            if place.join(".verified").exists() {
                std::fs::remove_dir_all(&place).map_err(|e| e.to_string())?;
            }
            std::fs::rename(&dir, &place).map_err(|e| format!("{}: {e}", place.display()))?;
        }
        Ok(())
    }
}

/// Each of `components` of the unpacked Rust dist at `source` installed into `prefix` by its own
/// `manifest.in`, as scripts/prepare_toolchains.py does: a component the dist does not list, an entry
/// that is not a plain relative path, or one that is a link or of the other kind, installs nothing.
fn install_rust_components(source: &Path, components: &[String], prefix: &Path) -> Result<(), String> {
    let available = std::fs::read_to_string(source.join("components")).map_err(|e| format!("components: {e}"))?;
    let available: Vec<&str> = available.split_whitespace().collect();
    let mut moves: Vec<(PathBuf, PathBuf)> = Vec::new();
    for component in components {
        if !available.contains(&component.as_str()) {
            return Err(format!("the archive has no component {component}"));
        }
        let base = source.join(component);
        let listed = std::fs::read_to_string(base.join("manifest.in")).map_err(|e| format!("{component}/manifest.in: {e}"))?;
        for line in listed.lines().filter(|l| !l.trim().is_empty()) {
            let (kind, entry) = line.split_once(':').ok_or_else(|| format!("{component}: unreadable line {line:?}"))?;
            let relative = Path::new(entry);
            let plain = !entry.is_empty() && relative.components().all(|c| matches!(c, std::path::Component::Normal(_)));
            let origin = base.join(relative);
            let kind_ok = std::fs::symlink_metadata(&origin).is_ok_and(|m| match kind {
                "file" => m.file_type().is_file(),
                "dir" => m.file_type().is_dir(),
                _ => false,
            });
            if !plain || !kind_ok {
                return Err(format!("{component}: unsafe entry {line:?}"));
            }
            moves.push((origin, prefix.join(relative)));
        }
    }
    // Every line is checked before anything moves.
    for (from, to) in moves {
        merge_into(&from, &to)?;
    }
    Ok(())
}

/// `from` moved to `to`; a folder already there receives `from`'s entries (two components share
/// `lib/`), a file already there is replaced (a resumed install).
fn merge_into(from: &Path, to: &Path) -> Result<(), String> {
    let err = |e: std::io::Error| format!("{}: {e}", to.display());
    let from_dir = std::fs::symlink_metadata(from).map_err(err)?.file_type().is_dir();
    match std::fs::symlink_metadata(to) {
        Ok(m) if m.file_type().is_dir() && from_dir => {
            for entry in std::fs::read_dir(from).map_err(err)? {
                let entry = entry.map_err(err)?;
                merge_into(&entry.path(), &to.join(entry.file_name()))?;
            }
            Ok(())
        }
        Ok(m) => {
            if m.file_type().is_dir() {
                std::fs::remove_dir_all(to).map_err(err)?;
            } else {
                std::fs::remove_file(to).map_err(err)?;
            }
            std::fs::rename(from, to).map_err(err)
        }
        Err(_) => {
            if let Some(parent) = to.parent() {
                std::fs::create_dir_all(parent).map_err(err)?;
            }
            std::fs::rename(from, to).map_err(err)
        }
    }
}

/// A crate folder already unpacked from the archive `sha256` (an interrupted run got that far).
fn crate_in_place(folder: &Path, sha256: &str) -> bool {
    std::fs::read(folder.join(".cargo-checksum.json")).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()).is_some_and(|v| v["package"] == sha256)
}

/// `.cargo-checksum.json` as `cargo vendor` writes it: every file's SHA-256 by its path with `/`,
/// and the archive's as `package`.
fn write_crate_checksums(folder: &Path, package: &str) -> Result<(), String> {
    fn walk(root: &Path, dir: &Path, out: &mut serde_json::Map<String, Value>) -> Result<(), String> {
        for entry in std::fs::read_dir(dir).map_err(|e| e.to_string())? {
            let entry = entry.map_err(|e| e.to_string())?;
            let path = entry.path();
            let kind = entry.file_type().map_err(|e| e.to_string())?;
            if kind.is_dir() {
                walk(root, &path, out)?;
            } else if kind.is_file() {
                let rel = path.strip_prefix(root).map_err(|e| e.to_string())?.to_string_lossy().replace('\\', "/");
                out.insert(rel, Value::String(file_sha256(&path).ok_or_else(|| format!("{}: unreadable", path.display()))?));
            }
        }
        Ok(())
    }
    let mut files = serde_json::Map::new();
    walk(folder, folder, &mut files)?;
    let body = serde_json::json!({"files": files, "package": package});
    std::fs::write(folder.join(".cargo-checksum.json"), serde_json::to_vec(&body).map_err(|e| e.to_string())?).map_err(|e| e.to_string())
}

/// A file's SHA-256 in lowercase hex ([`crate::mirror`] measures the Node binary with it).
pub(crate) fn sha256_of_file(path: &Path) -> Option<String> {
    file_sha256(path)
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
