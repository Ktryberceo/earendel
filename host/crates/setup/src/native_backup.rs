//! The window's backup for the chat without Docker: `earendel-setup backup native|verify|extract`.
//!
//! No Docker and no GnuPG. A copy of the person's data in Application Support/Earendel: Open
//! WebUI's SQLite file and Chroma store (`open-webui`, without its re-creatable `cache` and
//! `static`), the projects (`Projects`), the learned skills and the small settings files. Every
//! SQLite file is copied with `VACUUM INTO`, a consistent snapshot even while the chat writes;
//! links and special files are skipped and listed. The copy is packed with macOS's `/usr/bin/tar`
//! and encrypted with AES-256-GCM (ring) into `backups/earendel-<time>.earendel-backup`, 0600.
//!
//! Encryption: the key file `backup.key` (64 hex characters, made once, 0600; the same file the
//! Docker backups used) is the input of HKDF-SHA256 with a random 32-byte salt per archive. The
//! archive is a header (`EARENDEL-BACKUP\0`, version 1, salt, 7-byte nonce prefix) and chunks of
//! at most 1 MiB, each `u32` length + ciphertext + tag. A chunk's nonce is the prefix, its 32-bit
//! counter and a last-chunk flag (the STREAM construction), and the header is the associated data
//! of every chunk: a changed, reordered, cut or extended archive does not open.

use crate::backup;
use ring::aead::{Aad, LessSafeKey, Nonce, UnboundKey, AES_256_GCM};
use ring::hkdf;
use ring::rand::{SecureRandom, SystemRandom};
use serde_json::{json, Value};
use sha2::Digest;
use std::io::{Read, Write};
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

pub const MAGIC: &[u8; 16] = b"EARENDEL-BACKUP\0";
pub const VERSION: u8 = 1;
pub const EXTENSION: &str = "earendel-backup";
/// Archives kept in `backups`; older ones are removed after a new one is written.
pub const KEEP: usize = 14;
const SALT: usize = 32;
const PREFIX: usize = 7;
const HEADER: usize = MAGIC.len() + 1 + SALT + PREFIX;
pub const CHUNK: usize = 1 << 20;
const TAG: usize = 16;
const INFO: &[u8] = b"earendel native backup v1";

/// What is copied, relative to the support folder (missing entries are skipped).
const ENTRIES: [&str; 8] =
    ["open-webui", "Projects", "learned-skills", ".env", "developer-settings.json", "model-engine.json", "web-search.json", "chat-mode"];
/// Inside `open-webui`: re-creatable folders (embedding and speech models, the copied frontend).
const CHAT_SKIP: [&str; 2] = ["cache", "static"];

fn io_err(context: &Path, e: std::io::Error) -> String {
    format!("{}: {e}", context.display())
}

fn derive(ikm: &[u8], salt: &[u8]) -> Result<LessSafeKey, String> {
    let prk = hkdf::Salt::new(hkdf::HKDF_SHA256, salt).extract(ikm);
    let okm = prk.expand(&[INFO], &AES_256_GCM).map_err(|_| "key derivation failed")?;
    Ok(LessSafeKey::new(UnboundKey::from(okm)))
}

fn nonce(prefix: &[u8], counter: u32, last: bool) -> Nonce {
    let mut bytes = [0u8; 12];
    bytes[..PREFIX].copy_from_slice(prefix);
    bytes[PREFIX..PREFIX + 4].copy_from_slice(&counter.to_be_bytes());
    bytes[11] = u8::from(last);
    Nonce::assume_unique_for_key(bytes)
}

/// Up to `n` bytes; fewer only at the end of the input.
fn read_up_to(input: &mut impl Read, n: usize) -> std::io::Result<Vec<u8>> {
    let mut buf = Vec::with_capacity(n);
    input.take(n as u64).read_to_end(&mut buf)?;
    Ok(buf)
}

/// Encrypts `input` into `out` with a key derived from `ikm`.
pub fn encrypt(ikm: &[u8], mut input: impl Read, mut out: impl Write) -> Result<(), String> {
    let rng = SystemRandom::new();
    let mut salt = [0u8; SALT];
    let mut prefix = [0u8; PREFIX];
    rng.fill(&mut salt).map_err(|_| "no random bytes")?;
    rng.fill(&mut prefix).map_err(|_| "no random bytes")?;
    let mut header = Vec::with_capacity(HEADER);
    header.extend_from_slice(MAGIC);
    header.push(VERSION);
    header.extend_from_slice(&salt);
    header.extend_from_slice(&prefix);
    out.write_all(&header).map_err(|e| e.to_string())?;
    let key = derive(ikm, &salt)?;
    let mut counter: u32 = 0;
    let mut current = read_up_to(&mut input, CHUNK).map_err(|e| e.to_string())?;
    loop {
        let next = if current.len() == CHUNK { read_up_to(&mut input, CHUNK).map_err(|e| e.to_string())? } else { Vec::new() };
        let last = next.is_empty();
        let mut sealed = current;
        key.seal_in_place_append_tag(nonce(&prefix, counter, last), Aad::from(&header), &mut sealed).map_err(|_| "encryption failed")?;
        out.write_all(&(sealed.len() as u32).to_be_bytes()).map_err(|e| e.to_string())?;
        out.write_all(&sealed).map_err(|e| e.to_string())?;
        if last {
            break;
        }
        counter = counter.checked_add(1).ok_or("archive too large")?;
        current = next;
    }
    out.flush().map_err(|e| e.to_string())
}

/// Decrypts what [`encrypt`] wrote; any change, cut or extra byte is an error.
pub fn decrypt(ikm: &[u8], mut input: impl Read, mut out: impl Write) -> Result<(), String> {
    let refused = || "the archive is damaged or was made with another key".to_string();
    let header = read_up_to(&mut input, HEADER).map_err(|e| e.to_string())?;
    if header.len() != HEADER || &header[..MAGIC.len()] != MAGIC {
        return Err("not an Earendel backup".into());
    }
    if header[MAGIC.len()] != VERSION {
        return Err(format!("unknown backup version {}", header[MAGIC.len()]));
    }
    let salt = &header[MAGIC.len() + 1..MAGIC.len() + 1 + SALT];
    let prefix = header[HEADER - PREFIX..].to_vec();
    let key = derive(ikm, salt)?;
    let mut counter: u32 = 0;
    loop {
        let length = read_up_to(&mut input, 4).map_err(|e| e.to_string())?;
        if length.len() != 4 {
            return Err(refused());
        }
        let length = u32::from_be_bytes([length[0], length[1], length[2], length[3]]) as usize;
        if !(TAG..=CHUNK + TAG).contains(&length) {
            return Err(refused());
        }
        let sealed = read_up_to(&mut input, length).map_err(|e| e.to_string())?;
        if sealed.len() != length {
            return Err(refused());
        }
        let mut last = false;
        let mut plain = sealed.clone();
        let opened = match key.open_in_place(nonce(&prefix, counter, false), Aad::from(&header), &mut plain) {
            Ok(text) => text.len(),
            Err(_) => {
                plain = sealed;
                last = true;
                key.open_in_place(nonce(&prefix, counter, true), Aad::from(&header), &mut plain).map_err(|_| refused())?.len()
            }
        };
        out.write_all(&plain[..opened]).map_err(|e| e.to_string())?;
        if last {
            let mut extra = [0u8; 1];
            if input.read(&mut extra).map_err(|e| e.to_string())? != 0 {
                return Err(refused());
            }
            return out.flush().map_err(|e| e.to_string());
        }
        counter = counter.checked_add(1).ok_or_else(refused)?;
    }
}

/// The key material: `backup.key`, made on first use (random, 64 hex characters, 0600).
pub fn key(support: &Path) -> Result<Vec<u8>, String> {
    let path = support.join("backup.key");
    if !path.exists() {
        let mut raw = [0u8; 32];
        SystemRandom::new().fill(&mut raw).map_err(|_| "no random bytes")?;
        let hex: String = raw.iter().map(|b| format!("{b:02x}")).collect();
        let mut file = std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&path).map_err(|e| io_err(&path, e))?;
        file.write_all(format!("{hex}\n").as_bytes()).map_err(|e| io_err(&path, e))?;
    }
    let text = std::fs::read_to_string(&path).map_err(|e| io_err(&path, e))?;
    let material = text.trim().as_bytes().to_vec();
    if material.len() < 32 {
        return Err(format!("{}: the key is too short", path.display()));
    }
    Ok(material)
}

fn sha256_file(path: &Path) -> Result<String, String> {
    let mut file = std::fs::File::open(path).map_err(|e| io_err(path, e))?;
    let mut hasher = sha2::Sha256::new();
    let mut buf = vec![0u8; 1 << 16];
    loop {
        let n = file.read(&mut buf).map_err(|e| io_err(path, e))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hasher.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

fn is_sqlite(path: &Path) -> bool {
    let mut head = [0u8; 16];
    std::fs::File::open(path).and_then(|mut f| f.read_exact(&mut head)).is_ok() && &head == b"SQLite format 3\0"
}

/// A consistent copy of a SQLite file, even while another process writes it.
fn snapshot(source: &Path, target: &Path) -> Result<(), String> {
    let db = rusqlite::Connection::open_with_flags(source, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(|e| format!("{}: {e}", source.display()))?;
    db.busy_timeout(std::time::Duration::from_secs(30)).map_err(|e| e.to_string())?;
    db.execute("VACUUM INTO ?1", [target.to_string_lossy()]).map_err(|e| format!("{}: {e}", source.display()))?;
    Ok(())
}

struct Staged {
    files: Vec<Value>,
    skipped: Vec<String>,
}

fn stage(source: &Path, target: &Path, relative: &str, staged: &mut Staged) -> Result<(), String> {
    let meta = std::fs::symlink_metadata(source).map_err(|e| io_err(source, e))?;
    if meta.is_dir() {
        std::fs::create_dir_all(target).map_err(|e| io_err(target, e))?;
        let mut entries: Vec<_> = std::fs::read_dir(source).map_err(|e| io_err(source, e))?.flatten().collect();
        entries.sort_by_key(|e| e.file_name());
        for entry in entries {
            let name = entry.file_name().to_string_lossy().into_owned();
            if relative == "open-webui" && CHAT_SKIP.contains(&name.as_str()) {
                continue;
            }
            // SQLite's journal and shared-memory files are inside the snapshot; a pid is not data.
            if name.ends_with("-wal") || name.ends_with("-shm") || name.ends_with("-journal") || name.ends_with(".pid") {
                continue;
            }
            stage(&entry.path(), &target.join(&name), &format!("{relative}/{name}"), staged)?;
        }
        return Ok(());
    }
    if !meta.is_file() {
        staged.skipped.push(relative.to_string());
        return Ok(());
    }
    if is_sqlite(source) {
        snapshot(source, target)?;
    } else {
        std::fs::copy(source, target).map_err(|e| io_err(source, e))?;
    }
    let bytes = std::fs::metadata(target).map_err(|e| io_err(target, e))?.len();
    staged.files.push(json!({"path": relative, "bytes": bytes, "sha256": sha256_file(target)?}));
    Ok(())
}

/// The lock folder `backup.lock` (the same one the Docker scripts take): one backup at a time.
struct Lock(PathBuf);

impl Lock {
    fn take(support: &Path) -> Result<Lock, String> {
        let dir = support.join("backup.lock");
        for _ in 0..2 {
            match std::fs::create_dir(&dir) {
                Ok(()) => {
                    std::fs::write(dir.join("pid"), format!("{}\n", std::process::id())).map_err(|e| io_err(&dir, e))?;
                    return Ok(Lock(dir));
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                    let pid = std::fs::read_to_string(dir.join("pid")).ok().and_then(|t| t.trim().parse::<i32>().ok());
                    if pid.is_some_and(|p| p > 0 && unsafe { libc::kill(p, 0) } == 0) {
                        return Err("Una copia è già in corso.".into());
                    }
                    // A lock left by a backup that is gone: only its own pid file is inside.
                    let _ = std::fs::remove_file(dir.join("pid"));
                    let _ = std::fs::remove_dir(&dir);
                }
                Err(e) => return Err(io_err(&dir, e)),
            }
        }
        Err("Una copia è già in corso.".into())
    }
}

impl Drop for Lock {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.0.join("pid"));
        let _ = std::fs::remove_dir(&self.0);
    }
}

/// A private folder under `backups` for this run; removed when dropped (it holds plaintext).
struct Work(PathBuf);

impl Work {
    fn new(backups: &Path) -> Result<Work, String> {
        let dir = backups.join(format!(".work-{}", earendel_host::resident_model::io::uuid4_hex()));
        std::fs::create_dir(&dir).map_err(|e| io_err(&dir, e))?;
        std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700)).map_err(|e| io_err(&dir, e))?;
        Ok(Work(dir))
    }
}

impl Drop for Work {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn private_dir(path: &Path) -> Result<(), String> {
    std::fs::create_dir_all(path).map_err(|e| io_err(path, e))?;
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o700)).map_err(|e| io_err(path, e))
}

/// The archives in `backups`, oldest first.
pub fn archives(backups: &Path) -> Vec<PathBuf> {
    let mut found: Vec<PathBuf> = std::fs::read_dir(backups)
        .map(|d| d.flatten().map(|e| e.path()).collect::<Vec<_>>())
        .unwrap_or_default()
        .into_iter()
        .filter(|p: &PathBuf| {
            let name = p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            name.starts_with("earendel-") && name.ends_with(&format!(".{EXTENSION}"))
        })
        .collect();
    found.sort();
    found
}

/// Makes the archive; `stamp` names it (`YYYYMMDD-HHMMSS`). Returns its path.
pub fn backup(support: &Path, stamp: &str) -> Result<PathBuf, String> {
    let _lock = Lock::take(support)?;
    let ikm = key(support)?;
    let backups = support.join("backups");
    private_dir(&backups)?;
    let work = Work::new(&backups)?;
    let tree = work.0.join("earendel");
    private_dir(&tree)?;
    let mut staged = Staged { files: Vec::new(), skipped: Vec::new() };
    for entry in ENTRIES {
        let source = support.join(entry);
        if std::fs::symlink_metadata(&source).is_ok() {
            stage(&source, &tree.join(entry), entry, &mut staged)?;
        }
    }
    let manifest = json!({"format": "earendel-native-backup", "version": VERSION, "created": stamp,
                          "files": staged.files, "skipped": staged.skipped});
    std::fs::write(tree.join("manifest.json"), serde_json::to_vec_pretty(&manifest).unwrap_or_default()).map_err(|e| io_err(&tree, e))?;
    let target = backups.join(format!("earendel-{stamp}.{EXTENSION}"));
    let partial = backups.join(format!(".earendel-{stamp}.{EXTENSION}.partial"));
    let out = std::fs::OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(&partial).map_err(|e| io_err(&partial, e))?;
    let mut child = Command::new("/usr/bin/tar")
        .args(["--no-mac-metadata", "--no-xattrs", "-c", "-f", "-", "-C"])
        .arg(&work.0)
        .arg("earendel")
        .env_clear()
        .env("COPYFILE_DISABLE", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("/usr/bin/tar: {e}"))?;
    let stdout = child.stdout.take().ok_or("tar gave no output")?;
    let sealed = encrypt(&ikm, stdout, std::io::BufWriter::new(out));
    let status = child.wait_with_output().map_err(|e| format!("/usr/bin/tar: {e}"))?;
    if let Err(e) = sealed.and_then(|()| {
        if status.status.success() { Ok(()) } else { Err(format!("/usr/bin/tar: {}", String::from_utf8_lossy(&status.stderr).trim())) }
    }) {
        let _ = std::fs::remove_file(&partial);
        return Err(e);
    }
    std::fs::rename(&partial, &target).map_err(|e| io_err(&target, e))?;
    let all = archives(&backups);
    for old in all.iter().take(all.len().saturating_sub(KEEP)) {
        let _ = std::fs::remove_file(old);
    }
    Ok(target)
}

/// Opens `archive` into `dest` (a new or empty folder) and checks every file against the
/// manifest. Returns the number of files.
pub fn extract(archive: &Path, support: &Path, dest: &Path) -> Result<usize, String> {
    if dest.exists() && std::fs::read_dir(dest).map(|mut d| d.next().is_some()).unwrap_or(true) {
        return Err(format!("{} is not empty", dest.display()));
    }
    let ikm = key(support)?;
    let backups = support.join("backups");
    private_dir(&backups)?;
    let work = Work::new(&backups)?;
    let tar = work.0.join("archive.tar");
    {
        let input = std::fs::File::open(archive).map_err(|e| io_err(archive, e))?;
        let out = std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&tar).map_err(|e| io_err(&tar, e))?;
        decrypt(&ikm, std::io::BufReader::new(input), std::io::BufWriter::new(out))?;
    }
    private_dir(dest)?;
    backup::extract(&tar, dest, false).map_err(|e| e.message.clone())?;
    let root = dest.join("earendel");
    let manifest: Value = serde_json::from_slice(&std::fs::read(root.join("manifest.json")).map_err(|e| io_err(&root, e))?).map_err(|e| e.to_string())?;
    let files = manifest["files"].as_array().ok_or("the manifest lists no files")?;
    for row in files {
        let relative = row["path"].as_str().ok_or("a manifest row without a path")?;
        let path = root.join(relative);
        let bytes = std::fs::metadata(&path).map_err(|e| io_err(&path, e))?.len();
        if Some(bytes) != row["bytes"].as_u64() || Some(sha256_file(&path)?.as_str()) != row["sha256"].as_str() {
            return Err(format!("{relative} does not match the manifest"));
        }
    }
    Ok(files.len())
}

/// Opens `archive` in a private temporary folder, checks it, removes the folder.
pub fn verify(archive: &Path, support: &Path) -> Result<usize, String> {
    let backups = support.join("backups");
    private_dir(&backups)?;
    let work = Work::new(&backups)?;
    extract(archive, support, &work.0.join("open"))
}

fn stamp() -> String {
    let now = unsafe { libc::time(std::ptr::null_mut()) };
    let mut tm: libc::tm = unsafe { std::mem::zeroed() };
    unsafe { libc::localtime_r(&now, &mut tm) };
    format!("{:04}{:02}{:02}-{:02}{:02}{:02}", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday, tm.tm_hour, tm.tm_min, tm.tm_sec)
}

fn support_dir() -> PathBuf {
    PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join("Library/Application Support/Earendel")
}

/// `earendel-setup backup native | verify ARCHIVE | extract ARCHIVE DEST`.
pub fn cli(args: &[String]) -> i32 {
    let support = support_dir();
    let outcome = match args.iter().map(String::as_str).collect::<Vec<_>>().as_slice() {
        ["native"] => backup(&support, &stamp()).map(|p| format!("backup: {}", p.display())),
        ["verify", archive] => verify(Path::new(archive), &support).map(|n| format!("backup ok: {n} files")),
        ["extract", archive, dest] => extract(Path::new(archive), &support, Path::new(dest)).map(|n| format!("extracted: {n} files")),
        _ => {
            eprintln!("usage: earendel-setup backup native | verify ARCHIVE | extract ARCHIVE DEST");
            return 2;
        }
    };
    match outcome {
        Ok(line) => {
            println!("{line}");
            0
        }
        Err(message) => {
            eprintln!("{message}");
            1
        }
    }
}

#[cfg(test)]
mod tests;
