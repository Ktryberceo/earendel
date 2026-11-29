//! The local servers a connector runs, installed on the person's request from the vendor's
//! official release at a pinned version (AGENTS.md §5): the archive's SHA-256 must match the pin,
//! only the program and its licence are taken out of it, and a receipt records what was installed.
//!
//! github-mcp-server v2.0.3 (MIT, github/github-mcp-server, released 2026-10-21): the checksums
//! below are the release's own `github-mcp-server_2.0.3_checksums.txt`, confirmed against GitHub's
//! asset digests and the downloaded arm64 archive on 2026-10-30 (its program's SHA-256:
//! 6164cef7e4d022bd99e5d3003e82740f1c4a3cd58dd1eee98c83a4c9d9ccc7a3).

use crate::language::{tr, trf};
use serde_json::json;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq)]
pub struct Pin {
    pub name: &'static str,
    pub version: &'static str,
    pub url: &'static str,
    pub sha256: &'static str,
    /// The licence's file inside the archive, kept beside the program.
    pub license: &'static str,
}

pub const GITHUB_ARM64: Pin = Pin {
    name: "github-mcp-server",
    version: "2.0.3",
    url: "https://github.com/github/github-mcp-server/releases/download/v2.0.3/github-mcp-server_Darwin_arm64.tar.gz",
    sha256: "5c95c01f75a7ec2370607e989b2968d314b02a54d78af8a9fdf38f3dfe6135f4",
    license: "LICENSE",
};

pub const GITHUB_X86_64: Pin = Pin {
    name: "github-mcp-server",
    version: "2.0.3",
    url: "https://github.com/github/github-mcp-server/releases/download/v2.0.3/github-mcp-server_Darwin_x86_64.tar.gz",
    sha256: "115350858c3287843274efbf45e821d98f15d3304cb2c074740461ed32b45598",
    license: "LICENSE",
};

/// The archive is never larger than this (the arm64 one is 9 MB).
pub const MAX_ARCHIVE: usize = 64 * 1024 * 1024;

/// The pin for this Mac's processor.
pub fn github_pin() -> &'static Pin {
    if std::env::consts::ARCH == "x86_64" {
        &GITHUB_X86_64
    } else {
        &GITHUB_ARM64
    }
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

/// Installs `pin` into `bin`: `bin/<name>` (mode 755), `bin/<name>.LICENSE` and the receipt
/// `bin/<name>.json`. `fetch` brings the archive's bytes. Nothing is left in `bin` when a step
/// fails, and an installed program is replaced only by a complete, verified one.
pub fn install(pin: &Pin, bin: &Path, fetch: &dyn Fn(&str) -> Result<Vec<u8>, String>) -> Result<PathBuf, String> {
    let archive = fetch(pin.url)?;
    if archive.len() > MAX_ARCHIVE {
        return Err(tr("archivio troppo grande").into());
    }
    let digest = sha256_hex(&archive);
    if digest != pin.sha256 {
        return Err(trf!("l'archivio scaricato non corrisponde alla versione fissata (SHA-256 {})", digest));
    }
    std::fs::create_dir_all(bin).map_err(|e| e.to_string())?;
    let work = bin.join(format!(".install-{}", super::oauth::random_token(8)));
    std::fs::create_dir(&work).map_err(|e| e.to_string())?;
    let outcome = unpack(pin, bin, &work, &archive, &digest);
    let _ = std::fs::remove_dir_all(&work);
    outcome
}

fn unpack(pin: &Pin, bin: &Path, work: &Path, archive: &[u8], digest: &str) -> Result<PathBuf, String> {
    let file = work.join("archive.tar.gz");
    std::fs::write(&file, archive).map_err(|e| e.to_string())?;
    let out = work.join("out");
    std::fs::create_dir(&out).map_err(|e| e.to_string())?;
    // The system's bsdtar takes out only the two named members, refuses absolute paths and `..`.
    let ran = earendel_child::command("/usr/bin/tar")
        .arg("-xzf")
        .arg(&file)
        .arg("-C")
        .arg(&out)
        .arg("--no-same-owner")
        .arg(pin.name)
        .arg(pin.license)
        .output()
        .map_err(|e| e.to_string())?;
    if !ran.status.success() {
        return Err(trf!("archivio non leggibile: {}", String::from_utf8_lossy(&ran.stderr).trim()));
    }
    for member in [pin.name, pin.license] {
        let meta = std::fs::symlink_metadata(out.join(member)).map_err(|_| format!("{member} manca nell'archivio"))?;
        if !meta.file_type().is_file() {
            return Err(trf!("{} non è un file normale", member));
        }
    }
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(out.join(pin.name), std::fs::Permissions::from_mode(0o755)).map_err(|e| e.to_string())?;
    let program = bin.join(pin.name);
    std::fs::rename(out.join(pin.license), bin.join(format!("{}.LICENSE", pin.name))).map_err(|e| e.to_string())?;
    let receipt = json!({
        "name": pin.name, "version": pin.version, "url": pin.url, "sha256": digest,
        "program_sha256": sha256_hex(&std::fs::read(out.join(pin.name)).map_err(|e| e.to_string())?),
        "installed_at": super::now_s(),
    });
    std::fs::write(bin.join(format!("{}.json", pin.name)), receipt.to_string()).map_err(|e| e.to_string())?;
    std::fs::rename(out.join(pin.name), &program).map_err(|e| e.to_string())?;
    Ok(program)
}

/// The version a receipt records, when the program is there.
pub fn installed_version(bin: &Path, name: &str) -> Option<String> {
    if !bin.join(name).is_file() {
        return None;
    }
    let text = std::fs::read_to_string(bin.join(format!("{name}.json"))).ok()?;
    serde_json::from_str::<serde_json::Value>(&text).ok()?.get("version")?.as_str().map(str::to_string)
}

/// The archive from the release: HTTPS only, redirects followed (GitHub sends the download to its
/// storage host) up to five, each hop public and HTTPS.
pub fn download(url: &str) -> Result<Vec<u8>, String> {
    use earendel_web::http::{send, Request};
    let mut address = url.to_string();
    for _ in 0..6 {
        if !address.starts_with("https://") {
            return Err(tr("indirizzo non https").into());
        }
        let response = send(&Request::get(&address), std::time::Duration::from_secs(180), MAX_ARCHIVE, true).map_err(|e| e.describe())?;
        match response.status {
            200 if response.cut => return Err(tr("archivio troppo grande").into()),
            200 => return Ok(response.body),
            301 | 302 | 303 | 307 | 308 => {
                let next = response.location.ok_or("redirect senza destinazione")?;
                address = url::Url::parse(&address).and_then(|base| base.join(&next)).map_err(|e| e.to_string())?.to_string();
            }
            other => return Err(format!("HTTP {other}")),
        }
    }
    Err("troppi redirect".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Command;

    struct Scratch(PathBuf);
    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn scratch(name: &str) -> Scratch {
        let dir = std::env::temp_dir().join(format!("earendel-install-{name}-{}-{}", std::process::id(), super::super::oauth::random_token(6)));
        std::fs::create_dir_all(&dir).unwrap();
        Scratch(dir)
    }

    /// A release archive made like the real one: the program, its licence and a README.
    fn archive(dir: &Path, program_is_link: bool) -> Vec<u8> {
        let src = dir.join("src");
        std::fs::create_dir_all(&src).unwrap();
        if program_is_link {
            std::os::unix::fs::symlink("/bin/sh", src.join("github-mcp-server")).unwrap();
        } else {
            std::fs::write(src.join("github-mcp-server"), b"#!/bin/sh\necho fake\n").unwrap();
        }
        std::fs::write(src.join("LICENSE"), b"MIT License\n").unwrap();
        std::fs::write(src.join("README.md"), b"readme\n").unwrap();
        let out = dir.join("release.tar.gz");
        let made = Command::new("/usr/bin/tar").arg("-czf").arg(&out).arg("-C").arg(&src).args(["github-mcp-server", "LICENSE", "README.md"]).status().unwrap();
        assert!(made.success());
        std::fs::read(out).unwrap()
    }

    fn pin_for(bytes: &[u8]) -> Pin {
        Pin { sha256: Box::leak(sha256_hex(bytes).into_boxed_str()), ..GITHUB_ARM64 }
    }

    #[test]
    fn the_pins_are_the_official_release_over_https() {
        for pin in [&GITHUB_ARM64, &GITHUB_X86_64] {
            assert!(pin.url.starts_with("https://github.com/github/github-mcp-server/releases/download/v2.0.3/"), "{}", pin.url);
            assert_eq!(pin.sha256.len(), 64);
        }
        assert_ne!(GITHUB_ARM64.sha256, GITHUB_X86_64.sha256);
    }

    #[test]
    fn a_verified_archive_installs_the_program_its_licence_and_a_receipt() {
        let dir = scratch("ok");
        let bytes = archive(&dir.0, false);
        let pin = pin_for(&bytes);
        let bin = dir.0.join("bin");
        let asked = std::cell::RefCell::new(Vec::new());
        let fetch = |url: &str| -> Result<Vec<u8>, String> {
            asked.borrow_mut().push(url.to_string());
            Ok(bytes.clone())
        };
        let program = install(&pin, &bin, &fetch).unwrap();
        assert_eq!(asked.borrow().as_slice(), [pin.url]);
        assert_eq!(program, bin.join("github-mcp-server"));
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(std::fs::metadata(&program).unwrap().permissions().mode() & 0o777, 0o755);
        assert_eq!(std::fs::read_to_string(bin.join("github-mcp-server.LICENSE")).unwrap(), "MIT License\n");
        assert!(!bin.join("README.md").exists(), "only the program and its licence");
        assert_eq!(installed_version(&bin, "github-mcp-server").as_deref(), Some("2.0.3"));
        let names: Vec<String> = std::fs::read_dir(&bin).unwrap().map(|e| e.unwrap().file_name().to_string_lossy().into_owned()).collect();
        assert!(!names.iter().any(|n| n.starts_with(".install-")), "the work folder is gone: {names:?}");
    }

    #[test]
    fn a_different_archive_or_a_link_in_it_installs_nothing() {
        let dir = scratch("bad");
        let bytes = archive(&dir.0, false);
        let bin = dir.0.join("bin");
        let wrong = install(&GITHUB_ARM64, &bin, &|_| Ok(bytes.clone())).unwrap_err();
        assert!(wrong.contains("non corrisponde"), "{wrong}");
        assert!(!bin.join("github-mcp-server").exists());
        let linked_dir = scratch("link");
        let linked = archive(&linked_dir.0, true);
        let refused = install(&pin_for(&linked), &bin, &|_| Ok(linked.clone())).unwrap_err();
        assert!(refused.contains("non è un file normale"), "{refused}");
        assert!(!bin.join("github-mcp-server").exists());
        assert_eq!(installed_version(&bin, "github-mcp-server"), None);
        let offline = install(&GITHUB_ARM64, &bin, &|_| Err("address not found".into())).unwrap_err();
        assert_eq!(offline, "address not found");
    }
}
