//! Port of `scripts/installer_io.py`: installer I/O, resumable downloads and binary/XML DMG
//! property lists.

use crate::http::{self, PyResult, Request};
use crate::plist::{self, PValue};
use crate::py;
use crate::pyjson;
use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::{self, Completed, PyExc};
use std::io::Write;
use std::path::{Path, PathBuf};

/// `progress(message, detail='', percent=None)`: one `EARENDEL_SETUP` line (ASCII-escaped JSON).
pub fn progress(message: &str, detail: &str, percent: Val) {
    let stage = std::env::var("EARENDEL_STAGE").unwrap_or_else(|_| "check".into());
    let body = py::dict(vec![("stage", py::s(&stage)), ("phase", py::s("downloading")), ("message", py::s(message)), ("detail", py::s(detail)), ("percent", percent)]);
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "EARENDEL_SETUP {}", py::dumps(&body, true, None));
    let _ = out.flush();
}

/// `mount_point(data)`: binary plists seek internally. Bytes work for XML and binary; stdin does not.
pub fn mount_point(data: &[u8]) -> PyResult<PValue> {
    let result = plist::loads(data)?;
    let entities = match &result {
        PValue::Dict(_) => result.get("system-entities").unwrap_or(PValue::Array(Default::default())),
        other => return Err(PyExc::new("AttributeError", format!("'{}' object has no attribute 'get'", other.type_name()))),
    };
    let items: Vec<PValue> = match &entities {
        PValue::Array(items) => items.borrow().clone(),
        PValue::Dict(pairs) => pairs.borrow().iter().map(|(k, _)| k.clone()).collect(),
        PValue::Str(s) => s.chars().map(|c| PValue::Str(c.to_string())).collect(),
        PValue::Data(b) => b.iter().map(|b| PValue::Int((*b).into())).collect(),
        other => return Err(PyExc::new("TypeError", format!("'{}' object is not iterable", other.type_name()))),
    };
    for e in items {
        // `'mount-point' in e`, then `e['mount-point']`.
        let found = match &e {
            PValue::Dict(_) => e.get("mount-point"),
            PValue::Str(s) if s.contains("mount-point") => {
                return Err(PyExc::new("TypeError", "string indices must be integers, not 'str'"));
            }
            PValue::Str(_) => None,
            PValue::Array(items) => {
                if items.borrow().iter().any(|v| matches!(v, PValue::Str(s) if s == "mount-point")) {
                    return Err(PyExc::new("TypeError", "list indices must be integers or slices, not str"));
                }
                None
            }
            PValue::Data(_) => return Err(PyExc::new("TypeError", "a bytes-like object is required, not 'str'")),
            other => return Err(PyExc::new("TypeError", format!("argument of type '{}' is not iterable", other.type_name()))),
        };
        if let Some(v) = found {
            return Ok(v);
        }
    }
    Ok(PValue::Str(String::new()))
}

/// What `mount` runs (`subprocess.run(argv, capture_output=True)`) and where it allocates its
/// mount point (`tempfile.mkdtemp(prefix='Earendel-mount-')`); tests replace both.
pub trait MountEnv {
    fn run(&self, argv: &[String]) -> PyResult<Completed> {
        let argv: Vec<&str> = argv.iter().map(String::as_str).collect();
        io::native_run(&argv, None, true, None)
    }

    fn mkdtemp(&self) -> PyResult<PathBuf> {
        mkdtemp("Earendel-mount-")
    }
}

pub struct NativeMount;
impl MountEnv for NativeMount {}

/// `tempfile.mkdtemp(prefix=…)`: a new 0700 directory in `tempfile.gettempdir()`.
pub fn mkdtemp(prefix: &str) -> PyResult<PathBuf> {
    let base = ["TMPDIR", "TEMP", "TMP"]
        .iter()
        .find_map(|k| std::env::var_os(k).filter(|v| !v.is_empty()).map(PathBuf::from))
        .unwrap_or_else(|| PathBuf::from("/tmp"));
    const CHARS: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789_";
    for _ in 0..100 {
        let random = earendel_host::resident_model::io::uuid4_hex();
        let name: String = random.as_bytes().chunks(2).take(8).map(|c| CHARS[(u32::from(c[0]) * 7 + u32::from(c[1])) as usize % CHARS.len()] as char).collect();
        let path = base.join(format!("{prefix}{name}"));
        let mut builder = std::fs::DirBuilder::new();
        std::os::unix::fs::DirBuilderExt::mode(&mut builder, 0o700);
        match builder.create(&path) {
            Ok(()) => return Ok(path),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(PyExc::from_io(&e, Some(&path))),
        }
    }
    Err(PyExc::new("FileExistsError", "No usable temporary directory name found"))
}

/// `Path(p).resolve()` (non-strict: missing tails stay as written).
fn resolve(path: &Path) -> PathBuf {
    if let Ok(p) = std::fs::canonicalize(path) {
        return p;
    }
    match (path.parent(), path.file_name()) {
        (Some(parent), Some(name)) if !parent.as_os_str().is_empty() => resolve(parent).join(name),
        _ => std::env::current_dir().map(|d| d.join(path)).unwrap_or_else(|_| path.to_path_buf()),
    }
}

/// `mount(dmg)`
pub fn mount(env: &dyn MountEnv, dmg: &Path) -> PyResult<String> {
    let directory = env.mkdtemp()?;
    let dir = directory.to_string_lossy().into_owned();
    let argv: Vec<String> = ["hdiutil", "attach", "-nobrowse", "-readonly", "-plist", "-mountpoint", &dir, &dmg.to_string_lossy()].iter().map(|s| s.to_string()).collect();
    let result = env.run(&argv)?;
    let outcome = (|| -> PyResult<String> {
        if result.returncode != 0 {
            let text = String::from_utf8_lossy(&result.stderr);
            return Err(PyExc::new("RuntimeError", pycompat::text::strip(&text).to_string()));
        }
        let actual = mount_point(&result.stdout)?;
        let mismatch = || PyExc::new("RuntimeError", "Il volume montato non corrisponde alla cartella di installazione.");
        let actual_text = match &actual {
            PValue::Str(s) => s.clone(),
            PValue::None | PValue::Bool(false) => return Err(mismatch()),
            PValue::Int(i) if num_traits::Zero::is_zero(i) => return Err(mismatch()),
            PValue::Real(r) if *r == 0.0 => return Err(mismatch()),
            PValue::Data(b) if b.is_empty() => return Err(mismatch()),
            PValue::Array(a) if a.borrow().is_empty() => return Err(mismatch()),
            PValue::Dict(d) if d.borrow().is_empty() => return Err(mismatch()),
            other => return Err(PyExc::new("TypeError", format!("expected str, bytes or os.PathLike object, not {}", other.type_name()))),
        };
        if actual_text.is_empty() || resolve(Path::new(&actual_text)) != resolve(&directory) || !Path::new(&actual_text).is_dir() {
            return Err(mismatch());
        }
        Ok(actual_text)
    })();
    match outcome {
        Ok(v) => Ok(v),
        Err(error) => {
            // Only detach the mount point allocated by this attempt, never other volumes.
            let _ = env.run(&["hdiutil".to_string(), "detach".to_string(), dir.clone()]);
            let _ = std::fs::remove_dir(&directory);
            Err(error)
        }
    }
}

/// `PurePath.suffix` (CPython 3.12).
pub fn suffix(name: &str) -> &str {
    match name.rfind('.') {
        Some(i) if i > 0 && i < name.len() - 1 => &name[i..],
        _ => "",
    }
}

/// `PurePath.stem` (CPython 3.12).
pub fn stem(name: &str) -> &str {
    &name[..name.len() - suffix(name).len()]
}

fn with_extra_suffix(path: &Path, extra: &str) -> PathBuf {
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let suf = suffix(&name).to_string();
    path.with_file_name(format!("{}{suf}{extra}", stem(&name)))
}

fn os(e: &std::io::Error, p: &Path) -> PyExc {
    PyExc::from_io(e, Some(p))
}

/// `int(text)` for a Content-Length header.
fn header_int(text: &str) -> PyResult<u64> {
    io::py_int(text)
        .and_then(|v| u64::try_from(v).ok())
        .ok_or_else(|| PyExc::new("ValueError", format!("invalid literal for int() with base 10: {}", py::repr_str(text))))
}

/// `download(url, destination)`
pub fn download(url: &str, destination: &Path) -> PyResult<()> {
    if destination.is_file() {
        progress("File di installazione già scaricato.", "Verifico e apro il pacchetto.", Val::int(100));
        return Ok(());
    }
    if let Some(parent) = destination.parent().filter(|p| !p.as_os_str().is_empty()) {
        std::fs::create_dir_all(parent).map_err(|e| os(&e, parent))?;
    }
    let partial = with_extra_suffix(destination, ".partial");
    let metadata = with_extra_suffix(destination, ".transfer.json");
    let mut offset: u64 = if partial.exists() { std::fs::metadata(&partial).map_err(|e| os(&e, &partial))?.len() } else { 0 };
    let mut headers: Vec<(String, String)> = Vec::new();
    if offset != 0 {
        headers.push(("Range".into(), format!("bytes={offset}-")));
        let previous = std::fs::read(&metadata).ok().map(|raw| String::from_utf8_lossy(&raw).into_owned());
        if let Some(text) = previous {
            match pyjson::loads_str(&io::universal_newlines(&text)) {
                Ok(v @ Val::Dict(_)) => {
                    if let Some(validator) = v.get("validator").filter(|x| x.truthy()) {
                        headers.push(("If-Range".into(), py::str_of(validator)));
                    }
                }
                Ok(other) => return Err(PyExc::new("AttributeError", format!("'{}' object has no attribute 'get'", io::val_type(&other)))),
                Err(_) => {}
            }
        }
    }
    let request = Request { url: url.into(), method: None, data: None, headers, timeout: Some(60.0) };
    let mut response = match http::urlopen(&request) {
        Ok(r) => r,
        Err(error) => {
            if let Some((_, 416, _, _)) = &error.http {
                if http::error_header(&error, "Content-Range") == Some(&format!("bytes */{offset}")) {
                    std::fs::rename(&partial, destination).map_err(|e| os(&e, &partial))?;
                    progress("Download completato.", "Il file viene riutilizzato.", Val::int(100));
                    return Ok(());
                }
            }
            return Err(error);
        }
    };
    if response.status != 206 {
        offset = 0; // Server ignored Range or the artifact changed: replace our partial only.
    } else if !response.header("Content-Range").unwrap_or("").starts_with(&format!("bytes {offset}-")) {
        return Err(PyExc::new("RuntimeError", "Il server ha restituito una parte inattesa del download."));
    }
    let length = header_int(response.header("Content-Length").unwrap_or("0"))?;
    let total = if length != 0 { offset + length } else { 0 };
    let validator = response.header("ETag").filter(|v| !v.is_empty()).or_else(|| response.header("Last-Modified").filter(|v| !v.is_empty()));
    let validator = validator.map(|v| Val::Str(v.into())).unwrap_or(Val::Null);
    std::fs::write(&metadata, py::dumps(&py::dict(vec![("validator", validator)]), true, None)).map_err(|e| os(&e, &metadata))?;
    let mut received = offset;
    let began = io::monotonic();
    let mut last = 0.0f64;
    let mut out = std::fs::OpenOptions::new()
        .create(true)
        .write(true)
        .append(offset != 0)
        .truncate(offset == 0)
        .open(&partial)
        .map_err(|e| os(&e, &partial))?;
    let name = destination.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    loop {
        let chunk = response.read(256 * 1024)?;
        if chunk.is_empty() {
            break;
        }
        out.write_all(&chunk).map_err(|e| os(&e, &partial))?;
        received += chunk.len() as u64;
        let now = io::monotonic();
        if now - last >= 0.4 {
            let rate = (received - offset) as f64 / (now - began).max(0.001);
            let size = format!("{}{}", py::fixed(received as f64 / 1e6, 1), if total != 0 { format!(" / {} MB", py::fixed(total as f64 / 1e6, 1)) } else { " MB".into() });
            let percent = if total != 0 {
                let x = received as f64 * 100.0 / total as f64;
                if x < 100.0 { Val::Float(x) } else { Val::int(100) }
            } else {
                Val::Null
            };
            progress(&format!("Scarico {}…", stem(&name)), &format!("{size} · {} MB/s", py::fixed(rate / 1e6, 1)), percent);
            last = now;
        }
    }
    drop(out);
    if total != 0 && received != total {
        return Err(PyExc::new("RuntimeError", "Download incompleto. Riprova per riprenderlo."));
    }
    std::fs::rename(&partial, destination).map_err(|e| os(&e, &partial))?;
    progress("Download completato.", "Apro il pacchetto di installazione.", Val::int(100));
    Ok(())
}

/// `python3 installer_io.py mount|download …` (plus `mount-point`: the plist on stdin, as the
/// tests' pipe check runs `mount_point`).
pub fn cli(args: &[String]) -> i32 {
    let outcome = (|| -> PyResult<()> {
        let arg = |i: usize| args.get(i).cloned().ok_or_else(|| PyExc::new("IndexError", "list index out of range"));
        match arg(0)?.as_str() {
            "mount" => {
                let point = mount(&NativeMount, Path::new(&arg(1)?))?;
                println!("{point}");
            }
            "download" => download(&arg(1)?, Path::new(&arg(2)?))?,
            "mount-point" => {
                let mut data = Vec::new();
                std::io::Read::read_to_end(&mut std::io::stdin(), &mut data).map_err(|e| PyExc::from_io(&e, None))?;
                println!("{}", mount_point(&data)?.py_str());
            }
            _ => return Err(PyExc::new("ValueError", "Comando di installazione sconosciuto")),
        }
        Ok(())
    })();
    match outcome {
        Ok(()) => 0,
        Err(error) if error.kind() == "SystemExit" => py::exit_with(&error),
        Err(error) => {
            eprintln!("Installer: {}", error.message);
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testing::{FakeServer, TempDir};
    use std::cell::RefCell;

    #[test]
    fn test_binary_and_xml_plists_from_pipe() {
        // The bplist and XML bytes plistlib.dumps writes for this value (generated with
        // CPython 3.12.14; the differential checks many more).
        let xml = b"<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n<plist version=\"1.0\">\n<dict>\n\t<key>system-entities</key>\n\t<array>\n\t\t<dict>\n\t\t\t<key>dev-entry</key>\n\t\t\t<string>/dev/test</string>\n\t\t</dict>\n\t\t<dict>\n\t\t\t<key>mount-point</key>\n\t\t\t<string>/Volumes/Test With Spaces</string>\n\t\t</dict>\n\t</array>\n</dict>\n</plist>\n";
        assert_eq!(mount_point(xml).unwrap().py_str(), "/Volumes/Test With Spaces");
        let binary: &[u8] = &[
            0x62, 0x70, 0x6c, 0x69, 0x73, 0x74, 0x30, 0x30, 0xd1, 0x01, 0x02, 0x5f, 0x10, 0x0f, 0x73, 0x79, 0x73, 0x74, 0x65, 0x6d, 0x2d, 0x65, 0x6e, 0x74, 0x69, 0x74, 0x69, 0x65, 0x73, 0xa2, 0x03, 0x06, 0xd1, 0x04, 0x05, 0x59, 0x64, 0x65, 0x76, 0x2d, 0x65, 0x6e, 0x74, 0x72, 0x79, 0x59, 0x2f, 0x64, 0x65, 0x76, 0x2f, 0x74, 0x65, 0x73, 0x74, 0xd1, 0x07, 0x08, 0x5b, 0x6d, 0x6f, 0x75, 0x6e, 0x74, 0x2d, 0x70, 0x6f, 0x69, 0x6e, 0x74, 0x5f, 0x10, 0x19, 0x2f, 0x56, 0x6f, 0x6c, 0x75, 0x6d, 0x65, 0x73, 0x2f, 0x54, 0x65, 0x73, 0x74, 0x20, 0x57, 0x69, 0x74, 0x68, 0x20, 0x53, 0x70, 0x61, 0x63, 0x65, 0x73, 0x08, 0x0b, 0x1d, 0x20, 0x23, 0x2d, 0x37, 0x3a, 0x46, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x09, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x62,
        ];
        assert_eq!(mount_point(binary).unwrap().py_str(), "/Volumes/Test With Spaces");
    }

    struct FakeMount {
        dir: PathBuf,
        calls: RefCell<Vec<Vec<String>>>,
    }

    impl MountEnv for FakeMount {
        fn run(&self, argv: &[String]) -> PyResult<Completed> {
            self.calls.borrow_mut().push(argv.to_vec());
            Ok(Completed { returncode: 0, stdout: b"invalid plist".to_vec(), stderr: vec![] })
        }
        fn mkdtemp(&self) -> PyResult<PathBuf> {
            Ok(self.dir.clone())
        }
    }

    #[test]
    fn test_mount_parse_failure_detaches_only_owned_mount() {
        let temp = TempDir::new("mount");
        let mount_dir = temp.path().join("Earendel-mount-test");
        std::fs::create_dir(&mount_dir).unwrap();
        let env = FakeMount { dir: mount_dir.clone(), calls: RefCell::new(vec![]) };
        let error = mount(&env, Path::new("test.dmg")).unwrap_err();
        assert_eq!(error.kind(), "InvalidFileException");
        assert_eq!(env.calls.borrow().last().unwrap(), &vec!["hdiutil".to_string(), "detach".into(), mount_dir.to_string_lossy().into_owned()]);
        assert!(!mount_dir.exists());
    }

    #[test]
    fn test_download_resumes_partial_file_with_range() {
        let mut payload = vec![b'A'; 300000];
        payload.extend(vec![b'B'; 300000]);
        let body = payload.clone();
        let server = FakeServer::start(move |seen, stream| {
            let offset: usize = seen.header("Range").map(|r| r.trim_start_matches("bytes=").trim_end_matches('-').parse().unwrap()).unwrap_or(0);
            let mut head = format!("HTTP/1.0 {}\r\nContent-Length: {}\r\n", if offset != 0 { "206 Partial" } else { "200 OK" }, body.len() - offset);
            if offset != 0 {
                head.push_str(&format!("Content-Range: bytes {offset}-{}/{}\r\n", body.len() - 1, body.len()));
            }
            head.push_str("\r\n");
            let _ = stream.write_all(head.as_bytes());
            let _ = stream.write_all(&body[offset..]);
        });
        let temp = TempDir::new("download");
        let dest = temp.path().join("test.dmg");
        std::fs::write(temp.path().join("test.dmg.partial"), &payload[..200000]).unwrap();
        download(&format!("{}/test", server.url), &dest).unwrap();
        assert_eq!(std::fs::read(&dest).unwrap(), payload);
        assert_eq!(server.requests()[0].header("Range"), Some("bytes=200000-"));
    }

    #[test]
    fn suffixes_follow_python_3_12() {
        assert_eq!(with_extra_suffix(Path::new("/c/Docker.dmg"), ".partial"), PathBuf::from("/c/Docker.dmg.partial"));
        assert_eq!(with_extra_suffix(Path::new("/c/file"), ".partial"), PathBuf::from("/c/file.partial"));
        assert_eq!(stem("Ollama.dmg"), "Ollama");
    }
}
