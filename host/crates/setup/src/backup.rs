//! Safe extraction of a backup archive (was `scripts/backup-extract.py`): every member is checked
//! first, and links, absolute paths and paths that leave the folder are refused. The window's
//! backup without Docker (native_backup.rs) restores through [`extract`].

use crate::py::system_exit;
use crate::tar::{Member, TarFile};
use earendel_host::resident_model::io::PyExc;
use std::path::Path;

pub type PyResult<T> = Result<T, PyExc>;

// ----------------------------------------------------------------------------- backup-extract

pub const OUTER: [&str; 6] = ["manifest.json", "checksums.sha256", "postgres.dump", "chats.json", "open-webui.tar", "qdrant.tar"];

/// `problem(member, outer)`
pub fn problem(member: &Member, outer: bool) -> Option<&'static str> {
    let name = &member.name;
    if name.is_empty() || name.starts_with(b"/") || name.starts_with(b"\\") {
        return Some("absolute");
    }
    if name.split(|b| *b == b'/').any(|part| part == b"..") {
        return Some("parent");
    }
    if member.issym() || member.islnk() || member.ischr() || member.isblk() || member.isfifo() {
        return Some("link");
    }
    if !member.isdir() && !member.isreg() {
        return Some("type");
    }
    if outer && !OUTER.iter().any(|n| n.as_bytes() == name.as_slice()) {
        return Some("name");
    }
    None
}

/// `validate(path, outer=False)`
pub fn validate(path: &Path, outer: bool) -> PyResult<()> {
    let mut bundle = TarFile::open(path)?;
    for member in bundle.getmembers()? {
        if let Some(reason) = problem(&member, outer) {
            return Err(system_exit(format!("unsafe archive member {} ({reason})", member.display_name())));
        }
    }
    Ok(())
}

/// `extract(path, dest, outer=False)`
pub fn extract(path: &Path, dest: &Path, outer: bool) -> PyResult<()> {
    match std::fs::create_dir_all(dest) {
        Ok(()) => {}
        Err(e) => return Err(PyExc::from_io(&e, Some(dest))),
    }
    if !dest.is_dir() {
        return Err(PyExc::os(libc::EEXIST as i64, Some(dest)));
    }
    validate(path, outer)?;
    let mut bundle = TarFile::open(path)?;
    bundle.extractall_data(dest)
}

/// A minimal ustar writer for `self_check` (Python builds its fixtures with `tarfile`).
fn ustar(entries: &[(&str, u8, &[u8], &str)]) -> Vec<u8> {
    let mut out = Vec::new();
    for (name, kind, data, link) in entries {
        let mut h = [0u8; 512];
        h[..name.len()].copy_from_slice(name.as_bytes());
        let octal = |h: &mut [u8; 512], at: usize, width: usize, v: u64| {
            let text = format!("{:0w$o}\0", v, w = width - 1);
            h[at..at + width].copy_from_slice(text.as_bytes());
        };
        octal(&mut h, 100, 8, 0o644);
        octal(&mut h, 108, 8, 0);
        octal(&mut h, 116, 8, 0);
        octal(&mut h, 124, 12, data.len() as u64);
        octal(&mut h, 136, 12, 0);
        h[156] = *kind;
        h[157..157 + link.len()].copy_from_slice(link.as_bytes());
        h[257..263].copy_from_slice(b"ustar\0");
        h[263..265].copy_from_slice(b"00");
        h[148..156].copy_from_slice(b"        ");
        let sum: u32 = h.iter().map(|b| u32::from(*b)).sum();
        let text = format!("{sum:06o}\0 ");
        h[148..156].copy_from_slice(text.as_bytes());
        out.extend_from_slice(&h);
        out.extend_from_slice(data);
        out.resize(out.len().div_ceil(512) * 512, 0);
    }
    out.resize(out.len() + 1024, 0);
    out.resize(out.len().div_ceil(10240) * 10240, 0);
    out
}

fn assert_that(ok: bool, what: &str) -> PyResult<()> {
    if ok {
        Ok(())
    } else {
        Err(PyExc::new("AssertionError", what))
    }
}

/// `self_check()`: good, link, parent, absolute and truncated archives, and gpg's refusals of a
/// wrong key and a cut file when gpg is installed. Prints `ok`.
pub fn self_check() -> PyResult<()> {
    let root = crate::installer_io::mkdtemp("tmp")?;
    let outcome = (|| -> PyResult<()> {
        let w = |p: &Path, data: &[u8]| std::fs::write(p, data).map_err(|e| PyExc::from_io(&e, Some(p)));
        let good = root.join("good.tar");
        w(&good, &ustar(&[("manifest.json", b'0', b"{}\n", "")]))?;
        extract(&good, &root.join("out"), false)?;
        assert_that(root.join("out/manifest.json").is_file(), "")?;
        for (name, member, link) in [("link", "jump", true), ("parent", "../manifest.json", false), ("absolute", "/tmp/manifest.json", false)] {
            let folder = root.join(name);
            std::fs::create_dir(&folder).map_err(|e| PyExc::from_io(&e, Some(&folder)))?;
            let archive = folder.join("bad.tar");
            let bytes = if link { ustar(&[(member, b'2', b"", "manifest.json")]) } else { ustar(&[(member, b'0', b"{}\n", "")]) };
            w(&archive, &bytes)?;
            match validate(&archive, false) {
                Err(e) if e.kind() == "SystemExit" => assert_that(e.message.contains("unsafe"), name)?,
                Err(e) => return Err(e),
                Ok(()) => return Err(system_exit(format!("{name} was accepted"))),
            }
        }
        let truncated = root.join("cut.tar");
        let data = std::fs::read(&good).map_err(|e| PyExc::from_io(&e, Some(&good)))?;
        w(&truncated, &data[..24])?;
        match validate(&truncated, false) {
            Err(e) if e.kind() == "SystemExit" || e.kind() == "ReadError" => {}
            Err(e) => return Err(e),
            Ok(()) => return Err(system_exit("truncated tar was accepted")),
        }
        let gpg = std::env::var_os("PATH").and_then(|paths| std::env::split_paths(&paths).map(|d| d.join("gpg")).find(|p| p.is_file()));
        if let Some(gpg) = gpg {
            let home = root.join("gnupg");
            let mut builder = std::fs::DirBuilder::new();
            std::os::unix::fs::DirBuilderExt::mode(&mut builder, 0o700);
            builder.create(&home).map_err(|e| PyExc::from_io(&e, Some(&home)))?;
            let secret = root.join("secret");
            w(&secret, b"not-the-real-key\n")?;
            let plain = root.join("plain.tar");
            w(&root.join("note.txt"), b"fixture\n")?;
            w(&plain, &ustar(&[("note.txt", b'0', b"fixture\n", "")]))?;
            let sealed = root.join("sealed.tar.gpg");
            let run = |args: &[&std::ffi::OsStr]| {
                std::process::Command::new(&gpg).env("GNUPGHOME", &home).args(args).output().map_err(|e| PyExc::from_io(&e, Some(&gpg)))
            };
            let os = |s: &str| std::ffi::OsString::from(s);
            let base = ["--batch", "--yes", "--quiet", "--pinentry-mode", "loopback"].map(os);
            let mut args: Vec<std::ffi::OsString> = base.to_vec();
            args.extend([os("--passphrase-file"), secret.clone().into(), os("--symmetric"), os("--cipher-algo"), os("AES256"), os("--output"), sealed.clone().into(), plain.clone().into()]);
            let done = run(&args.iter().map(|a| a.as_os_str()).collect::<Vec<_>>())?;
            if !done.status.success() {
                return Err(PyExc::new("CalledProcessError", "gpg --symmetric failed"));
            }
            let mut wrong: Vec<std::ffi::OsString> = base.to_vec();
            wrong.extend([os("--passphrase"), os("wrong-key"), os("--decrypt"), sealed.clone().into()]);
            assert_that(!run(&wrong.iter().map(|a| a.as_os_str()).collect::<Vec<_>>())?.status.success(), "")?;
            let cut = root.join("sealed-cut.gpg");
            let data = std::fs::read(&sealed).map_err(|e| PyExc::from_io(&e, Some(&sealed)))?;
            w(&cut, &data[..(data.len() / 3).max(8).min(data.len())])?;
            let mut cut_args: Vec<std::ffi::OsString> = base.to_vec();
            cut_args.extend([os("--passphrase-file"), secret.into(), os("--decrypt"), cut.into()]);
            assert_that(!run(&cut_args.iter().map(|a| a.as_os_str()).collect::<Vec<_>>())?.status.success(), "")?;
        }
        Ok(())
    })();
    // The temporary folder is this call's own (tempfile.TemporaryDirectory).
    let _ = std::fs::remove_dir_all(&root);
    outcome?;
    println!("ok");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The extraction's self-check (once `backup-extract.py self-check`): good, link, parent, absolute and truncated archives (and
    /// gpg's refusals when gpg is installed).
    #[test]
    fn self_check_passes() {
        self_check().unwrap();
    }

    #[test]
    fn problems_are_named_like_python() {
        let m = |name: &[u8], kind: u8| Member { name: name.to_vec(), kind, ..Default::default() };
        assert_eq!(problem(&m(b"/x", b'0'), false), Some("absolute"));
        assert_eq!(problem(&m(b"a/../b", b'0'), false), Some("parent"));
        assert_eq!(problem(&m(b"l", b'2'), false), Some("link"));
        assert_eq!(problem(&m(b"v", b'V'), false), Some("type"));
        assert_eq!(problem(&m(b"x.txt", b'0'), true), Some("name"));
        assert_eq!(problem(&m(b"manifest.json", b'0'), true), None);
    }
}
