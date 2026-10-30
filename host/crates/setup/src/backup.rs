//! Ports of the backup helpers: `scripts/backup-extract.py` (validate, then extract a tar; links
//! and paths that leave the folder are refused), `scripts/backup-state.py` (snapshot counts for a
//! backup; prints nothing on success) and `scripts/check-backup.py` (compare a restored backup
//! with its manifest; prints a short summary).

use crate::argparse::{self, Opt, Parsed, Parser};
use crate::py::{self, system_exit};
use crate::pyjson;
use crate::tar::{Member, TarFile};
use earendel_data::pyjson::{py_eq, Val};
use earendel_host::resident_model::io::{self, PyExc};
use sha2::Digest;
use std::path::{Path, PathBuf};

pub type PyResult<T> = Result<T, PyExc>;

// ----------------------------------------------------------------------------- backup-extract

pub const OUTER: [&str; 6] = ["manifest.json", "checksums.sha256", "postgres.dump", "chats.json", "open-webui.tar", "qdrant.tar"];

const EXTRACT_USAGE: &str = "usage: backup-extract.py check|extract ARCHIVE [DEST] [--outer]";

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

/// `python3 backup-extract.py check|extract ARCHIVE [DEST] [--outer] | self-check`.
pub fn extract_cli(args: &[String]) -> i32 {
    let outer = args.iter().any(|a| a == "--outer");
    let outcome = match args.first().map(String::as_str) {
        None => Err(system_exit(EXTRACT_USAGE)),
        Some("check") if args.len() >= 2 => validate(Path::new(&args[1]), outer),
        Some("extract") if args.len() >= 3 => extract(Path::new(&args[1]), Path::new(&args[2]), outer),
        Some("self-check") => self_check(),
        Some(_) => Err(system_exit(EXTRACT_USAGE)),
    };
    match outcome {
        Ok(()) => 0,
        Err(e) => py::exit_with(&e),
    }
}

// ----------------------------------------------------------------------------- backup-state

pub const STATE_SQL: &str = "
SELECT json_build_object(
  'users', (SELECT count(*) FROM \"user\"),
  'emails', (SELECT COALESCE(json_agg(email ORDER BY email), '[]'::json) FROM \"user\"),
  'chats', (SELECT count(*) FROM chat),
  'chat_ids', (SELECT COALESCE(json_agg(id ORDER BY id), '[]'::json) FROM chat),
  'messages', (SELECT count(*) FROM chat_message),
  'message_ids', (SELECT COALESCE(json_agg(id ORDER BY id), '[]'::json) FROM chat_message),
  'files', (
    SELECT COALESCE(json_agg(json_build_object(
      'filename', filename,
      'path', path
    ) ORDER BY filename), '[]'::json)
    FROM file
  )
);
";

pub const QDRANT_SCRIPT: &str = "
import json, urllib.parse, urllib.request
base = \"http://%s:6333\"
listing = json.load(urllib.request.urlopen(base + \"/collections\", timeout=10))
names = sorted(item[\"name\"] for item in listing[\"result\"][\"collections\"])
out = {}
for name in names:
    url = base + \"/collections/\" + urllib.parse.quote(name)
    info = json.load(urllib.request.urlopen(url, timeout=10))
    out[name] = info[\"result\"].get(\"points_count\")
print(json.dumps(out))
";

/// `subprocess.run(argv, input=…, text=True, capture_output=True)`: (status, stdout, stderr).
fn run_text(argv: &[&str], input: Option<&str>) -> PyResult<(i64, String, String)> {
    let done = io::native_run(argv, input.map(str::as_bytes), true, None)?;
    let text = |b: &[u8]| -> PyResult<String> {
        std::str::from_utf8(b).map(io::universal_newlines).map_err(|e| pyjson::unicode_error("utf-8", b, e.valid_up_to(), e.error_len(), 0))
    };
    Ok((done.returncode, text(&done.stdout)?, text(&done.stderr)?))
}

fn postgres_state(container: &str) -> PyResult<Val> {
    let (code, out, err) = run_text(&["docker", "exec", "-i", container, "psql", "-U", "earendel", "-d", "earendel", "-v", "ON_ERROR_STOP=1", "-Atq"], Some(STATE_SQL))?;
    if code != 0 {
        let msg = pycompat::text::strip(&err);
        return Err(system_exit(if msg.is_empty() { "postgres query failed" } else { msg }));
    }
    pyjson::loads_str(&out)
}

fn qdrant_counts(network: &str, host: &str) -> PyResult<Val> {
    let script = QDRANT_SCRIPT.replacen("%s", host, 1);
    let (code, out, err) =
        run_text(&["docker", "run", "--rm", "--network", network, "--entrypoint", "python", "ghcr.io/open-webui/open-webui:v0.11.4", "-c", &script], None)?;
    if code != 0 {
        let msg = pycompat::text::strip(&err);
        return Err(system_exit(if msg.is_empty() { "qdrant query failed" } else { msg }));
    }
    pyjson::loads_str(&out)
}

fn hash_file(path: &Path) -> PyResult<(String, u64)> {
    use std::io::Read;
    let mut handle = std::fs::File::open(path).map_err(|e| PyExc::from_io(&e, Some(path)))?;
    let mut digest = sha2::Sha256::new();
    let mut size = 0u64;
    let mut buf = vec![0u8; 1024 * 1024];
    loop {
        let n = handle.read(&mut buf).map_err(|e| PyExc::from_io(&e, Some(path)))?;
        if n == 0 {
            break;
        }
        digest.update(&buf[..n]);
        size += n as u64;
    }
    Ok((digest.finalize().iter().map(|b| format!("{b:02x}")).collect(), size))
}

fn attr_error(v: &Val, attr: &str) -> PyExc {
    PyExc::new("AttributeError", format!("'{}' object has no attribute '{attr}'", io::val_type(v)))
}

/// `files_root / relative` (pathlib: an absolute relative part replaces the root).
fn path_join(root: &Path, relative: &str) -> PathBuf {
    if relative.is_empty() {
        root.to_path_buf()
    } else {
        root.join(relative)
    }
}

fn file_records(rows: &Val, files_root: &Path) -> PyResult<Val> {
    let items: Vec<Val> = match rows {
        Val::List(items) => items.clone(),
        Val::Dict(pairs) => pairs.iter().map(|(k, _)| Val::Str(k.clone())).collect(),
        Val::Str(s) => s.chars().map(|c| Val::Str(c.to_string())).collect(),
        other => return Err(PyExc::new("TypeError", format!("'{}' object is not iterable", io::val_type(other)))),
    };
    let prefix = "/app/backend/data/";
    let mut records = Vec::new();
    for row in items {
        let Val::Dict(_) = row else { return Err(attr_error(&row, "get")) };
        let path = row.get("path").filter(|v| v.truthy()).cloned().unwrap_or(Val::Str(String::new()));
        let filename = row.get("filename").filter(|v| v.truthy()).cloned().unwrap_or(Val::Str(String::new()));
        let path = match &path {
            Val::Str(p) => p.clone(),
            other => return Err(attr_error(other, "startswith")),
        };
        if !path.starts_with(prefix) {
            return Err(system_exit(format!("upload path is outside the data folder: {}", py::str_of(&filename))));
        }
        let relative = &path[prefix.len()..];
        let host_path = path_join(files_root, relative);
        if !host_path.is_file() {
            return Err(system_exit(format!("missing upload: {}", py::str_of(&filename))));
        }
        let (digest, size) = hash_file(&host_path)?;
        records.push(py::dict(vec![("filename", filename), ("relative", Val::Str(relative.into())), ("sha256", Val::Str(digest)), ("bytes", Val::Int(size.into()))]));
    }
    Ok(Val::List(records))
}

fn item<'a>(v: &'a Val, key: &str) -> PyResult<&'a Val> {
    match v {
        Val::Dict(_) => v.get(key).ok_or_else(|| PyExc::new("KeyError", py::repr_str(key))),
        Val::List(_) => Err(PyExc::new("TypeError", "list indices must be integers or slices, not str")),
        Val::Str(_) => Err(PyExc::new("TypeError", "string indices must be integers, not 'str'")),
        other => Err(PyExc::new("TypeError", format!("'{}' object is not subscriptable", io::val_type(other)))),
    }
}

const STATE_USAGE: &str = "usage: backup-state.py [-h] --output OUTPUT
                       [--postgres-container POSTGRES_CONTAINER]
                       [--qdrant-host QDRANT_HOST] [--network NETWORK]
                       --files-root FILES_ROOT
";

const STATE_HELP: &str = "usage: backup-state.py [-h] --output OUTPUT
                       [--postgres-container POSTGRES_CONTAINER]
                       [--qdrant-host QDRANT_HOST] [--network NETWORK]
                       --files-root FILES_ROOT

Write an Earendel backup state file.

options:
  -h, --help            show this help message and exit
  --output OUTPUT
  --postgres-container POSTGRES_CONTAINER
  --qdrant-host QDRANT_HOST
  --network NETWORK
  --files-root FILES_ROOT
";

const STATE_PARSER: Parser = Parser {
    prog: "backup-state.py",
    usage: STATE_USAGE,
    help: STATE_HELP,
    options: &[
        Opt { name: "--output", required: true, default: None },
        Opt { name: "--postgres-container", required: false, default: Some("earendel-postgres") },
        Opt { name: "--qdrant-host", required: false, default: Some("qdrant") },
        Opt { name: "--network", required: false, default: Some("earendel_default") },
        Opt { name: "--files-root", required: true, default: None },
    ],
};

/// `python3 backup-state.py --output … --files-root …`
pub fn state_cli(args: &[String]) -> i32 {
    let values = match STATE_PARSER.parse(args) {
        Parsed::Exit(code, out, err) => return argparse::exit(code, &out, &err),
        Parsed::Values(v) => v,
    };
    let get = |n: &str| argparse::value(&values, n).unwrap_or("").to_string();
    let outcome = (|| -> PyResult<()> {
        let files_root = PathBuf::from(get("--files-root"));
        let mut state = postgres_state(&get("--postgres-container"))?;
        let files = item(&state, "files")?.clone();
        let records = file_records(&files, &files_root)?;
        set_item(&mut state, "files", records)?;
        let counts = qdrant_counts(&get("--network"), &get("--qdrant-host"))?;
        set_item(&mut state, "qdrant", counts)?;
        let destination = PathBuf::from(get("--output"));
        let text = py::dumps(&state, true, Some(2)) + "\n";
        std::fs::write(&destination, text).map_err(|e| PyExc::from_io(&e, Some(&destination)))?;
        io::chmod(&destination, 0o600)
    })();
    match outcome {
        Ok(()) => 0,
        Err(e) => py::exit_with(&e),
    }
}

fn set_item(v: &mut Val, key: &str, value: Val) -> PyResult<()> {
    match v {
        Val::Dict(_) => {
            v.set(key, value);
            Ok(())
        }
        Val::List(_) => Err(PyExc::new("TypeError", "list indices must be integers or slices, not str")),
        other => Err(PyExc::new("TypeError", format!("'{}' object does not support item assignment", io::val_type(other)))),
    }
}

// ----------------------------------------------------------------------------- check-backup

const CHECK_USAGE: &str = "usage: check-backup.py [-h] --manifest MANIFEST --chats CHATS --restored
                       RESTORED [--live LIVE]
";

const CHECK_HELP: &str = "usage: check-backup.py [-h] --manifest MANIFEST --chats CHATS --restored
                       RESTORED [--live LIVE]

Check a restored Earendel backup.

options:
  -h, --help           show this help message and exit
  --manifest MANIFEST
  --chats CHATS
  --restored RESTORED
  --live LIVE
";

const CHECK_PARSER: Parser = Parser {
    prog: "check-backup.py",
    usage: CHECK_USAGE,
    help: CHECK_HELP,
    options: &[
        Opt { name: "--manifest", required: true, default: None },
        Opt { name: "--chats", required: true, default: None },
        Opt { name: "--restored", required: true, default: None },
        Opt { name: "--live", required: false, default: None },
    ],
};

fn load(path: &str) -> PyResult<Val> {
    let text = crate::pin_chat_models::read_text(Path::new(path))?;
    pyjson::loads_str(&text)
}

/// `len(value)`
fn py_len(v: &Val) -> PyResult<usize> {
    match v {
        Val::List(items) => Ok(items.len()),
        Val::Dict(pairs) => Ok(pairs.len()),
        Val::Str(s) => Ok(s.chars().count()),
        other => Err(PyExc::new("TypeError", format!("object of type '{}' has no len()", io::val_type(other)))),
    }
}

/// `list(iterable)` for `sorted()` and comprehensions.
fn py_list(v: &Val) -> PyResult<Vec<Val>> {
    match v {
        Val::List(items) => Ok(items.clone()),
        Val::Dict(pairs) => Ok(pairs.iter().map(|(k, _)| Val::Str(k.clone())).collect()),
        Val::Str(s) => Ok(s.chars().map(|c| Val::Str(c.to_string())).collect()),
        other => Err(PyExc::new("TypeError", format!("'{}' object is not iterable", io::val_type(other)))),
    }
}

/// Python ordering for `sorted()` of ids (numbers with numbers, str with str, lists of them).
fn py_lt(a: &Val, b: &Val) -> PyResult<bool> {
    match (a, b) {
        (Val::Str(x), Val::Str(y)) => Ok(x < y),
        (Val::List(x), Val::List(y)) => {
            for (p, q) in x.iter().zip(y) {
                if !py_eq(p, q) {
                    return py_lt(p, q);
                }
            }
            Ok(x.len() < y.len())
        }
        _ => match (py::as_f64(a), py::as_f64(b), a, b) {
            (_, _, Val::Int(x), Val::Int(y)) => Ok(x < y),
            (Some(x), Some(y), _, _) => Ok(x < y),
            _ => Err(PyExc::new("TypeError", format!("'<' not supported between instances of '{}' and '{}'", io::val_type(a), io::val_type(b)))),
        },
    }
}

/// `sorted(values)` (stable merge sort with `<`, errors as Python raises them).
fn py_sorted(mut values: Vec<Val>) -> PyResult<Vec<Val>> {
    let mut error = None;
    // Insertion into a sorted vector keeps the same stable order as Python's timsort for `<`.
    let mut out: Vec<Val> = Vec::with_capacity(values.len());
    for v in values.drain(..) {
        let mut lo = 0;
        let mut hi = out.len();
        while lo < hi {
            let mid = (lo + hi) / 2;
            match py_lt(&v, &out[mid]) {
                Ok(true) => hi = mid,
                Ok(false) => lo = mid + 1,
                Err(e) => {
                    error = Some(e);
                    break;
                }
            }
        }
        if let Some(e) = error.take() {
            return Err(e);
        }
        out.insert(lo, v);
    }
    Ok(out)
}

fn same_ids(left: &Val, right: &[Val], label: &str) -> PyResult<()> {
    let l = py_sorted(py_list(left)?)?;
    let r = py_sorted(right.to_vec())?;
    let equal = l.len() == r.len() && l.iter().zip(&r).all(|(a, b)| py_eq(a, b));
    if !equal {
        return Err(system_exit(format!("{label} differ: archive {}, restored {}", right.len(), py_len(left)?)));
    }
    Ok(())
}

fn ids_of(rows: &Val) -> PyResult<Vec<Val>> {
    py_list(rows)?.iter().map(|row| item(row, "id").cloned()).collect()
}

fn ne(a: &Val, b: &Val) -> bool {
    !py_eq(a, b)
}

fn check(manifest: &str, chats: &str, restored: &str, live: Option<&str>) -> PyResult<()> {
    let manifest = load(manifest)?;
    let chats = load(chats)?;
    let restored = load(restored)?;
    let format = match &manifest {
        Val::Dict(_) => manifest.get("format").cloned().unwrap_or(Val::Null),
        other => return Err(attr_error(other, "get")),
    };
    if ne(&format, &Val::int(1)) {
        return Err(system_exit("backup format is not 1"));
    }
    same_ids(item(&restored, "chat_ids")?, &ids_of(item(&chats, "chats")?)?, "chats")?;
    same_ids(item(&restored, "message_ids")?, &ids_of(item(&chats, "messages")?)?, "messages")?;
    if ne(item(&restored, "files")?, item(&manifest, "files")?) {
        return Err(system_exit("document bytes differ"));
    }
    if ne(item(&restored, "qdrant")?, item(&manifest, "qdrant")?) {
        return Err(system_exit("document vectors differ"));
    }
    if ne(item(&restored, "users")?, item(&manifest, "users")?) {
        return Err(system_exit("account count differs"));
    }
    for key in ["chats", "messages"] {
        if ne(item(&restored, key)?, item(&manifest, key)?) {
            return Err(system_exit(format!("{key} count differs")));
        }
    }
    if let Some(live) = live {
        let live = load(live)?;
        same_ids(item(&live, "chat_ids")?, &py_list(item(&restored, "chat_ids")?)?, "running chats")?;
        same_ids(item(&live, "message_ids")?, &py_list(item(&restored, "message_ids")?)?, "running messages")?;
        if ne(item(&live, "emails")?, item(&restored, "emails")?) {
            return Err(system_exit("running accounts differ"));
        }
        if ne(item(&live, "files")?, item(&restored, "files")?) {
            return Err(system_exit("running documents differ"));
        }
        if ne(item(&live, "qdrant")?, item(&restored, "qdrant")?) {
            return Err(system_exit("running vectors differ"));
        }
    }
    let qdrant = item(&restored, "qdrant")?;
    let Val::Dict(pairs) = qdrant else { return Err(attr_error(qdrant, "items")) };
    let mut pairs = pairs.clone();
    pairs.sort_by(|a, b| a.0.cmp(&b.0));
    let vectors = pairs.iter().map(|(name, count)| format!("{name}={}", py::str_of(count))).collect::<Vec<_>>().join(", ");
    let emails = py_list(item(&restored, "emails")?)?;
    let mut joined = Vec::new();
    for (i, e) in emails.iter().enumerate() {
        match e {
            Val::Str(s) => joined.push(s.clone()),
            other => return Err(PyExc::new("TypeError", format!("sequence item {i}: expected str instance, {} found", io::val_type(other)))),
        }
    }
    // Each print happens before the next line is formatted, as in the script.
    say(&format!("accounts: {}", joined.join(", ")));
    let chats_count = py::str_of(item(&restored, "chats")?);
    let messages_count = py::str_of(item(&restored, "messages")?);
    let files_len = py_len(item(&restored, "files")?)?;
    say(&format!("chats: {chats_count}, messages: {messages_count}, files: {files_len}"));
    say(&format!("vectors: {vectors}"));
    if live.is_some() {
        say("running copy matches the archive");
    }
    Ok(())
}

fn say(line: &str) {
    use std::io::Write;
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "{line}");
    let _ = out.flush();
}

/// `python3 check-backup.py --manifest … --chats … --restored … [--live …]`
pub fn check_cli(args: &[String]) -> i32 {
    let values = match CHECK_PARSER.parse(args) {
        Parsed::Exit(code, out, err) => return argparse::exit(code, &out, &err),
        Parsed::Values(v) => v,
    };
    let get = |n: &str| argparse::value(&values, n).map(str::to_string);
    match check(&get("--manifest").unwrap_or_default(), &get("--chats").unwrap_or_default(), &get("--restored").unwrap_or_default(), get("--live").as_deref()) {
        Ok(()) => 0,
        Err(e) => py::exit_with(&e),
    }
}

// ----------------------------------------------------------------------------- backup-stage

/// The payloads of an archive, in the order its checksums and manifest list them.
pub const PAYLOADS: [&str; 4] = ["postgres.dump", "chats.json", "open-webui.tar", "qdrant.tar"];

/// backup.sh (was its `python3 -` heredoc): `checksums.sha256` and `manifest.json` from the work
/// folder's payloads and `state.json`, which is removed after.
pub fn write_manifest(work: &Path, version: &str, now: f64) -> PyResult<()> {
    let state = load(&work.join("state.json").to_string_lossy())?;
    let mut payloads = Vec::new();
    let mut lines = Vec::new();
    for name in PAYLOADS {
        let (digest, _) = hash_file(&work.join(name))?;
        lines.push(format!("{digest}  {name}"));
        payloads.push((name, Val::Str(digest)));
    }
    let checksums = work.join("checksums.sha256");
    std::fs::write(&checksums, lines.join("\n") + "\n").map_err(|e| PyExc::from_io(&e, Some(&checksums)))?;
    let strings = |items: &[&str]| Val::List(items.iter().map(|s| py::s(s)).collect());
    let manifest = py::dict(vec![
        ("format", Val::int(1)),
        ("created_at", py::s(io::utc_stamp(now).trim_end())),
        ("earendel", py::s(version)),
        ("includes", strings(&["postgres.dump", "chats.json", "open-webui", "qdrant"])),
        ("leaves_in_place", strings(&["ollama models", ".env"])),
        ("users", item(&state, "users")?.clone()),
        ("chats", item(&state, "chats")?.clone()),
        ("messages", item(&state, "messages")?.clone()),
        ("files", item(&state, "files")?.clone()),
        ("qdrant", item(&state, "qdrant")?.clone()),
        ("payloads", py::dict(payloads)),
    ]);
    let destination = work.join("manifest.json");
    std::fs::write(&destination, py::dumps(&manifest, true, Some(2)) + "\n").map_err(|e| PyExc::from_io(&e, Some(&destination)))?;
    let state_file = work.join("state.json");
    std::fs::remove_file(&state_file).map_err(|e| PyExc::from_io(&e, Some(&state_file)))
}

/// restore.sh and check-backup.sh: the decrypted folder holds exactly an archive's six files.
pub fn check_contents(stage: &Path) -> PyResult<()> {
    let mut found = Vec::new();
    for entry in std::fs::read_dir(stage).map_err(|e| PyExc::from_io(&e, Some(stage)))? {
        let entry = entry.map_err(|e| PyExc::from_io(&e, Some(stage)))?;
        found.push(entry.file_name().to_string_lossy().into_owned());
    }
    found.sort();
    let mut allowed: Vec<String> = OUTER.iter().map(|s| s.to_string()).collect();
    allowed.sort();
    if found != allowed {
        return Err(system_exit("archive contents are not an Earendel backup"));
    }
    Ok(())
}

/// restore.sh: this restore reads format 1 only.
pub fn check_format(manifest: &Path) -> PyResult<()> {
    let manifest = load(&manifest.to_string_lossy())?;
    let format = match &manifest {
        Val::Dict(_) => manifest.get("format").cloned().unwrap_or(Val::Null),
        other => return Err(attr_error(other, "get")),
    };
    if ne(&format, &Val::int(1)) {
        return Err(system_exit("This restore understands backup format 1."));
    }
    Ok(())
}

/// restore.sh after a restore: the running copy's counts, documents and vectors match the
/// manifest. Prints one summary line.
pub fn compare_live(manifest: &Path, live: &Path) -> PyResult<String> {
    let manifest = load(&manifest.to_string_lossy())?;
    let live = load(&live.to_string_lossy())?;
    let mut problems = Vec::new();
    for key in ["users", "chats", "messages"] {
        let (now, then) = (item(&live, key)?, item(&manifest, key)?);
        if ne(now, then) {
            problems.push(format!("{key} {} != {}", py::str_of(now), py::str_of(then)));
        }
    }
    if ne(item(&live, "files")?, item(&manifest, "files")?) {
        problems.push("documents differ".into());
    }
    if ne(item(&live, "qdrant")?, item(&manifest, "qdrant")?) {
        problems.push("vectors differ".into());
    }
    if !problems.is_empty() {
        return Err(system_exit(format!("restore check failed: {}", problems.join(", "))));
    }
    Ok(format!(
        "restored accounts={} chats={} messages={} files={}",
        py::str_of(item(&live, "users")?),
        py::str_of(item(&live, "chats")?),
        py::str_of(item(&live, "messages")?),
        py_len(item(&live, "files")?)?
    ))
}

const STAGE_USAGE: &str = "usage: earendel-setup backup-stage manifest WORK VERSION | contents DIR | format MANIFEST | compare MANIFEST LIVE";

/// `earendel-setup backup-stage …`: the backup scripts' former inline Python.
pub fn stage_cli(args: &[String]) -> i32 {
    let path = |i: usize| args.get(i).map(PathBuf::from);
    let outcome = match (args.first().map(String::as_str), args.len()) {
        (Some("manifest"), 3) => write_manifest(&path(1).unwrap_or_default(), &args[2], io::now()),
        (Some("contents"), 2) => check_contents(&path(1).unwrap_or_default()),
        (Some("format"), 2) => check_format(&path(1).unwrap_or_default()),
        (Some("compare"), 3) => compare_live(&path(1).unwrap_or_default(), &path(2).unwrap_or_default()).map(|line| say(&line)),
        _ => Err(system_exit(STAGE_USAGE)),
    };
    match outcome {
        Ok(()) => 0,
        Err(e) => py::exit_with(&e),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("backup-stage-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    const STATE: &str = r#"{"users": 2, "emails": ["a@x", "b@x"], "chats": 3, "messages": 9,
        "files": [{"filename": "a.pdf", "sha256": "ab"}], "qdrant": {"files": 4}}"#;

    #[test]
    fn the_manifest_lists_each_payload_with_its_sha256() {
        let work = scratch("manifest");
        for name in PAYLOADS {
            std::fs::write(work.join(name), name).unwrap();
        }
        std::fs::write(work.join("state.json"), STATE).unwrap();
        // 2026-10-30T12:00:00Z
        write_manifest(&work, "0.3.2", 1_793_361_600.0).unwrap();
        assert!(!work.join("state.json").exists(), "state.json is consumed");
        let digest = |s: &str| sha2::Sha256::digest(s.as_bytes()).iter().map(|b| format!("{b:02x}")).collect::<String>();
        let checksums = std::fs::read_to_string(work.join("checksums.sha256")).unwrap();
        let expected: Vec<String> = PAYLOADS.iter().map(|n| format!("{}  {n}", digest(n))).collect();
        assert_eq!(checksums, expected.join("\n") + "\n");
        let manifest = pyjson::loads_str(&std::fs::read_to_string(work.join("manifest.json")).unwrap()).unwrap();
        assert!(py_eq(manifest.get("format").unwrap(), &Val::int(1)));
        let text = |key: &str| match manifest.get(key) {
            Some(Val::Str(s)) => s.clone(),
            other => panic!("{key}: {other:?}"),
        };
        assert_eq!(text("created_at"), "2026-10-30T12:00:00Z");
        assert_eq!(text("earendel"), "0.3.2");
        assert!(py_eq(manifest.get("users").unwrap(), &Val::int(2)));
        assert!(manifest.get("emails").is_none(), "the manifest keeps counts, not addresses");
        assert!(py_eq(manifest.get("payloads").unwrap().get("qdrant.tar").unwrap(), &py::s(&digest("qdrant.tar"))));
        let _ = std::fs::remove_dir_all(&work);
    }

    #[test]
    fn a_stage_with_a_missing_or_extra_file_is_not_an_archive() {
        let stage = scratch("contents");
        for name in OUTER {
            std::fs::write(stage.join(name), "").unwrap();
        }
        check_contents(&stage).unwrap();
        std::fs::write(stage.join("extra.sh"), "").unwrap();
        let error = check_contents(&stage).unwrap_err();
        assert_eq!(error.message, "archive contents are not an Earendel backup");
        std::fs::remove_file(stage.join("extra.sh")).unwrap();
        std::fs::remove_file(stage.join("qdrant.tar")).unwrap();
        assert!(check_contents(&stage).is_err());
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn only_format_one_is_restored() {
        let dir = scratch("format");
        let manifest = dir.join("manifest.json");
        std::fs::write(&manifest, r#"{"format": 1}"#).unwrap();
        check_format(&manifest).unwrap();
        std::fs::write(&manifest, r#"{"format": 2}"#).unwrap();
        assert_eq!(check_format(&manifest).unwrap_err().message, "This restore understands backup format 1.");
        std::fs::write(&manifest, r#"{}"#).unwrap();
        assert!(check_format(&manifest).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn the_running_copy_must_match_the_manifest() {
        let dir = scratch("compare");
        let (manifest, live) = (dir.join("manifest.json"), dir.join("live.json"));
        std::fs::write(&manifest, STATE).unwrap();
        std::fs::write(&live, STATE).unwrap();
        assert_eq!(compare_live(&manifest, &live).unwrap(), "restored accounts=2 chats=3 messages=9 files=1");
        std::fs::write(&live, STATE.replace("\"chats\": 3", "\"chats\": 2").replace("\"files\": 4", "\"files\": 5")).unwrap();
        assert_eq!(compare_live(&manifest, &live).unwrap_err().message, "restore check failed: chats 2 != 3, vectors differ");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn the_stage_command_line_rejects_unknown_steps() {
        assert_eq!(stage_cli(&["nope".into()]), 1);
        assert_eq!(stage_cli(&[]), 1);
        assert_eq!(stage_cli(&["contents".into()]), 1);
    }

    /// `backup-extract.py self-check`: good, link, parent, absolute and truncated archives (and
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
