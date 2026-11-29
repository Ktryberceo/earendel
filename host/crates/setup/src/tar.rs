//! The parts of CPython 3.12.14's `tarfile` the backup helpers use: `tarfile.open(path)` for
//! reading (transparent gzip; uncompressed tar), `getmembers()`, and
//! `extractall(dest, filter="data")`.
//!
//! Headers are read as `TarInfo._frombuf`/`_proc_member` read them (ustar, v7, GNU long names and
//! links, old GNU sparse, pax extended and global headers with `hdrcharset`), with the same
//! `ReadError` messages and the same rule for where a damaged archive simply ends. Names stay
//! bytes (CPython decodes them as UTF-8 with `surrogateescape`, which round-trips the bytes).
//! Extraction applies the `data` filter (`_get_filtered_attrs`) and `_extract_member` for the
//! member kinds `backup::problem` lets through (regular files and directories; it refuses every
//! other kind before extracting).
//!
//! Not reproduced: bzip2 and xz archives (CPython reads them; Earendel's backups are plain tar,
//! made by `/usr/bin/tar` in native_backup.rs), and where exactly a corrupted gzip stream fails (CPython's lazy reader may fail
//! later or not at all when the damage lies past the end-of-archive block).

use earendel_host::resident_model::io::PyExc;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};

pub type PyResult<T> = Result<T, PyExc>;

pub const BLOCKSIZE: u64 = 512;

const REGULAR: &[u8] = b"0\x007S";
const SUPPORTED: &[u8] = b"0\x0012534 67LKS"; // includes ' '? no: filtered below
const GNU_TYPES: &[u8] = b"LKS";

fn supported(t: u8) -> bool {
    SUPPORTED.contains(&t) && t != b' '
}

fn read_error(message: &str) -> PyExc {
    PyExc::new("ReadError", message)
}

/// A header problem (`HeaderError` subclasses), handled by `next()`.
#[derive(Debug)]
enum HeaderError {
    Empty,
    Truncated,
    Eof,
    Invalid(String),
    Subsequent(String),
    /// Not a header error: propagates unchanged.
    Other(PyExc),
}

impl HeaderError {
    fn text(&self) -> String {
        match self {
            HeaderError::Empty => "empty header".into(),
            HeaderError::Truncated => "truncated header".into(),
            HeaderError::Eof => "end of file header".into(),
            HeaderError::Invalid(m) | HeaderError::Subsequent(m) => m.clone(),
            HeaderError::Other(e) => e.message.clone(),
        }
    }
}

/// Old GNU sparse header data: (offset, size) pairs, `isextended`, the real size.
pub type SparseStructs = (Vec<(i128, i128)>, bool, i128);

/// One archive member (`TarInfo`).
#[derive(Debug, Clone, Default)]
pub struct Member {
    pub name: Vec<u8>,
    pub mode: i128,
    pub uid: i128,
    pub gid: i128,
    pub size: i128,
    /// int, or a float from a pax `mtime`.
    pub mtime: f64,
    pub mtime_int: Option<i128>,
    pub kind: u8,
    pub linkname: Vec<u8>,
    pub offset: u64,
    pub offset_data: u64,
    pub sparse: Option<Vec<(i128, i128)>>,
    pub(crate) sparse_structs: Option<SparseStructs>,
}

impl Member {
    pub fn isreg(&self) -> bool {
        REGULAR.contains(&self.kind)
    }
    pub fn isdir(&self) -> bool {
        self.kind == b'5'
    }
    pub fn issym(&self) -> bool {
        self.kind == b'2'
    }
    pub fn islnk(&self) -> bool {
        self.kind == b'1'
    }
    pub fn ischr(&self) -> bool {
        self.kind == b'3'
    }
    pub fn isblk(&self) -> bool {
        self.kind == b'4'
    }
    pub fn isfifo(&self) -> bool {
        self.kind == b'6'
    }

    /// `self.name` as Python prints it (stderr writes surrogate escapes as `\udcXX`).
    pub fn display_name(&self) -> String {
        display_bytes(&self.name)
    }
}

/// UTF-8 with `surrogateescape`, printed with `backslashreplace`.
pub fn display_bytes(b: &[u8]) -> String {
    let mut out = String::new();
    let mut rest = b;
    loop {
        match std::str::from_utf8(rest) {
            Ok(s) => {
                out.push_str(s);
                return out;
            }
            Err(e) => {
                let (good, bad) = rest.split_at(e.valid_up_to());
                out.push_str(std::str::from_utf8(good).unwrap_or(""));
                let n = e.error_len().unwrap_or(bad.len());
                for byte in &bad[..n] {
                    out.push_str(&format!("\\udc{byte:02x}"));
                }
                rest = &bad[n..];
            }
        }
    }
}

/// `repr()` of a name (surrogate escapes shown as `\udcXX`).
pub fn repr_bytes_name(b: &[u8]) -> String {
    let mut s = String::new();
    let mut rest = b;
    let mut parts: Vec<(bool, String)> = Vec::new();
    loop {
        match std::str::from_utf8(rest) {
            Ok(t) => {
                parts.push((false, t.to_string()));
                break;
            }
            Err(e) => {
                let (good, bad) = rest.split_at(e.valid_up_to());
                parts.push((false, std::str::from_utf8(good).unwrap_or("").to_string()));
                let n = e.error_len().unwrap_or(bad.len());
                for byte in &bad[..n] {
                    parts.push((true, format!("\\udc{byte:02x}")));
                }
                rest = &bad[n..];
            }
        }
    }
    let plain: String = parts.iter().filter(|(esc, _)| !esc).map(|(_, t)| t.as_str()).collect();
    let quote = if plain.contains('\'') && !plain.contains('"') { '"' } else { '\'' };
    s.push(quote);
    for (esc, text) in parts {
        if esc {
            s.push_str(&text);
        } else {
            let r = crate::py::repr_str(&text);
            let inner = &r[1..r.len() - 1];
            if r.starts_with(quote) {
                s.push_str(inner);
            } else {
                // Re-quote with the outer quote character.
                s.push_str(&text.replace('\\', "\\\\").replace(quote, &format!("\\{quote}")));
            }
        }
    }
    s.push(quote);
    s
}

/// `nts(s)`: up to the first NUL.
fn nts(s: &[u8]) -> Vec<u8> {
    match s.iter().position(|b| *b == 0) {
        Some(p) => s[..p].to_vec(),
        None => s.to_vec(),
    }
}

/// `int(text, 8)` (sign, `0o` prefix, single underscores).
fn int8(text: &str) -> Option<i128> {
    let (neg, mut body) = match text.as_bytes().first() {
        Some(b'-') => (true, &text[1..]),
        Some(b'+') => (false, &text[1..]),
        _ => (false, text),
    };
    let mut prefixed = false;
    if body.len() >= 2 && (body.starts_with("0o") || body.starts_with("0O")) {
        body = &body[2..];
        prefixed = true;
    }
    if prefixed {
        body = body.strip_prefix('_').unwrap_or(body);
    }
    if body.is_empty() || body.starts_with('_') || body.ends_with('_') || body.contains("__") {
        return None;
    }
    let mut v: i128 = 0;
    for c in body.chars() {
        if c == '_' {
            continue;
        }
        let d = c.to_digit(8)?;
        v = v.checked_mul(8)?.checked_add(i128::from(d))?;
    }
    Some(if neg { -v } else { v })
}

/// `str.strip()` on ASCII text (CPython's whitespace includes \x1c-\x1f).
fn strip_ascii(s: &str) -> &str {
    s.trim_matches(|c: char| matches!(c, ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\x1f'))
}

/// `nti(s)`: an octal or base-256 number field.
fn nti(s: &[u8]) -> Result<i128, HeaderError> {
    if s[0] == 0o200 || s[0] == 0o377 {
        let mut n: i128 = 0;
        for b in &s[1..] {
            n = n.wrapping_shl(8).wrapping_add(i128::from(*b));
        }
        if s[0] == 0o377 {
            n -= 1i128 << (8 * (s.len() - 1));
        }
        return Ok(n);
    }
    let text = nts(s);
    if !text.is_ascii() {
        return Err(HeaderError::Invalid("invalid header".into()));
    }
    let text = String::from_utf8(text).unwrap_or_default();
    let t = strip_ascii(&text);
    let t = if t.is_empty() { "0" } else { t };
    int8(t).ok_or_else(|| HeaderError::Invalid("invalid header".into()))
}

fn block(count: i128) -> Result<u64, HeaderError> {
    if count < 0 {
        return Err(HeaderError::Invalid("invalid offset".into()));
    }
    let blocks = (count + BLOCKSIZE as i128 - 1) / BLOCKSIZE as i128;
    u64::try_from(blocks * BLOCKSIZE as i128).map_err(|_| HeaderError::Invalid("invalid offset".into()))
}

fn checksums(buf: &[u8]) -> (i64, i64) {
    let mut unsigned = 256i64;
    let mut signed = 256i64;
    for (i, b) in buf.iter().enumerate() {
        if (148..156).contains(&i) {
            continue;
        }
        unsigned += i64::from(*b);
        signed += i64::from(*b as i8);
    }
    (unsigned, signed)
}

/// The archive bytes: a seekable file, or the decompressed contents of a gzip file.
enum Source {
    File(File),
    /// Decompressed bytes, and the failure CPython's lazy gzip reader raises once a read or a
    /// seek goes past them.
    Mem(std::io::Cursor<Vec<u8>>, Option<crate::zlib::GzipError>),
}

/// The exception a gzip failure becomes inside `TarFile.next()`.
fn gzip_exc(e: &crate::zlib::GzipError) -> PyExc {
    match e {
        crate::zlib::GzipError::Corrupt(_) => read_error(&format!("zlib error: {}", e.message())),
        crate::zlib::GzipError::Truncated => PyExc::new("EOFError", e.message()),
        crate::zlib::GzipError::Bad(_) => {
            let mut x = PyExc::new("OSError", e.message());
            x.mro = vec!["BadGzipFile".into(), "OSError".into(), "Exception".into()];
            x
        }
    }
}

impl Source {
    fn read(&mut self, n: u64) -> PyResult<Vec<u8>> {
        let mut out = Vec::new();
        let r: std::io::Result<u64> = match self {
            Source::File(f) => f.take(n).read_to_end(&mut out).map(|v| v as u64),
            Source::Mem(c, failure) => {
                let len = c.get_ref().len() as u64;
                if let Some(e) = failure {
                    if n > 0 && c.position() + n > len {
                        return Err(gzip_exc(e));
                    }
                }
                c.take(n).read_to_end(&mut out).map(|v| v as u64)
            }
        };
        r.map_err(|e| PyExc::from_io(&e, None))?;
        Ok(out)
    }
    fn seek(&mut self, pos: u64) -> PyResult<()> {
        let r = match self {
            Source::File(f) => f.seek(SeekFrom::Start(pos)),
            Source::Mem(c, failure) => {
                if let Some(e) = failure {
                    if pos > c.get_ref().len() as u64 {
                        return Err(gzip_exc(e));
                    }
                }
                c.seek(SeekFrom::Start(pos))
            }
        };
        r.map(|_| ()).map_err(|e| PyExc::from_io(&e, None))
    }
    fn tell(&mut self) -> PyResult<u64> {
        let r = match self {
            Source::File(f) => f.stream_position(),
            Source::Mem(c, _) => c.stream_position(),
        };
        r.map_err(|e| PyExc::from_io(&e, None))
    }
}

/// An open archive (`TarFile` in mode `r`).
pub struct TarFile {
    src: Source,
    offset: u64,
    pax_headers: Vec<(String, Vec<u8>)>,
    firstmember: Option<Member>,
    pub members: Vec<Member>,
    loaded: bool,
}

fn pax_get<'a>(headers: &'a [(String, Vec<u8>)], key: &str) -> Option<&'a [u8]> {
    headers.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_slice())
}

fn pax_set(headers: &mut Vec<(String, Vec<u8>)>, key: String, value: Vec<u8>) {
    match headers.iter_mut().find(|(k, _)| *k == key) {
        Some(slot) => slot.1 = value,
        None => headers.push((key, value)),
    }
}

/// `int(str)` of a decoded pax value; `None` is Python's ValueError.
fn py_int_text(raw: &[u8]) -> Option<i128> {
    let text = std::str::from_utf8(raw).ok()?;
    earendel_host::resident_model::io::py_int(text)
}

fn py_float_text(raw: &[u8]) -> Option<f64> {
    let text = std::str::from_utf8(raw).ok()?;
    let t = pycompat::text::strip(text);
    let lower = t.to_ascii_lowercase();
    match lower.trim_start_matches(['+', '-']) {
        "inf" | "infinity" | "nan" => return lower.parse::<f64>().ok().or(Some(if lower.starts_with('-') { f64::NEG_INFINITY } else { f64::INFINITY })),
        _ => {}
    }
    if t.contains("__") || t.starts_with('_') || t.ends_with('_') {
        return None;
    }
    let clean: String = t.chars().filter(|c| *c != '_').collect();
    if clean.is_empty() || !clean.chars().all(|c| c.is_ascii_digit() || "+-.eE".contains(c)) {
        return None;
    }
    clean.parse::<f64>().ok()
}

impl TarFile {
    /// `tarfile.open(path)` (mode `r:*`).
    pub fn open(path: &Path) -> PyResult<TarFile> {
        let mut file = File::open(path).map_err(|e| PyExc::from_io(&e, Some(path)))?;
        if file.metadata().map(|m| m.is_dir()).unwrap_or(false) {
            return Err(PyExc::os(libc::EISDIR as i64, Some(path)));
        }
        let mut magic = [0u8; 6];
        let got = file.read(&mut magic).map_err(|e| PyExc::from_io(&e, Some(path)))?;
        file.seek(SeekFrom::Start(0)).map_err(|e| PyExc::from_io(&e, Some(path)))?;
        let mut errors: Vec<String> = Vec::new();
        // gz first (sorted(OPEN_METH, key=not_compressed)), then bz2, xz, plain tar.
        let length = file.metadata().map(|m| m.len()).unwrap_or(0);
        if length == 0 {
            // GzipFile on an empty file reads b'': the tar reader then finds an empty file.
            errors.push("- method gz: ReadError('empty file')".into());
        } else if got >= 2 && magic[..2] == [0x1f, 0x8b] {
            let mut data = Vec::new();
            file.read_to_end(&mut data).map_err(|e| PyExc::from_io(&e, Some(path)))?;
            file.seek(SeekFrom::Start(0)).map_err(|e| PyExc::from_io(&e, Some(path)))?;
            let (plain, failure) = crate::zlib::gunzip(&data);
            match TarFile::from_source(Source::Mem(std::io::Cursor::new(plain), failure)) {
                Ok(t) => return Ok(t),
                // gzopen: an OSError (BadGzipFile) while opening is "not a gzip file".
                Err(e) if e.is("OSError") => errors.push("- method gz: ReadError('not a gzip file')".into()),
                Err(e) if e.kind() == "ReadError" => errors.push(format!("- method gz: ReadError({})", crate::py::repr_str(&e.message))),
                Err(e) => return Err(e),
            }
        } else {
            errors.push("- method gz: ReadError('not a gzip file')".into());
        }
        if got >= 3 && &magic[..3] == b"BZh" {
            return Err(PyExc::new("CompressionError", "bzip2 archives are not supported by earendel-setup"));
        }
        errors.push("- method bz2: ReadError('not a bzip2 file')".into());
        if got >= 6 && magic == [0xfd, b'7', b'z', b'X', b'Z', 0] {
            return Err(PyExc::new("CompressionError", "xz archives are not supported by earendel-setup"));
        }
        errors.push("- method xz: ReadError('not an lzma file')".into());
        match TarFile::from_source(Source::File(file)) {
            Ok(t) => Ok(t),
            Err(e) if e.kind() == "ReadError" => {
                errors.push(format!("- method tar: ReadError({})", crate::py::repr_str(&e.message)));
                Err(read_error(&format!("file could not be opened successfully:\n{}", errors.join("\n"))))
            }
            Err(e) => Err(e),
        }
    }

    fn from_source(src: Source) -> PyResult<TarFile> {
        let mut t = TarFile { src, offset: 0, pax_headers: vec![], firstmember: None, members: vec![], loaded: false };
        t.offset = t.src.tell()?;
        let first = t.next()?;
        t.firstmember = first;
        Ok(t)
    }

    /// `getmembers()`
    pub fn getmembers(&mut self) -> PyResult<Vec<Member>> {
        if !self.loaded {
            while self.next()?.is_some() {}
            self.loaded = true;
        }
        Ok(self.members.clone())
    }

    /// `next()`
    #[allow(clippy::should_implement_trait)] // `TarFile.next()`: fallible, not an Iterator.
    pub fn next(&mut self) -> PyResult<Option<Member>> {
        if let Some(m) = self.firstmember.take() {
            return Ok(Some(m));
        }
        if self.offset != self.src.tell()? {
            if self.offset == 0 {
                return Ok(None);
            }
            self.src.seek(self.offset - 1)?;
            if self.src.read(1)?.is_empty() {
                return Err(read_error("unexpected end of data"));
            }
        }
        let member = match self.fromtarfile(true) {
            Ok(m) => Some(m),
            Err(HeaderError::Eof) => None,
            Err(e @ HeaderError::Invalid(_)) | Err(e @ HeaderError::Truncated) => {
                if self.offset == 0 {
                    return Err(read_error(&e.text()));
                }
                None
            }
            Err(HeaderError::Empty) => {
                if self.offset == 0 {
                    return Err(read_error("empty file"));
                }
                None
            }
            Err(HeaderError::Subsequent(m)) => return Err(read_error(&m)),
            Err(HeaderError::Other(e)) => return Err(e),
        };
        match &member {
            Some(m) => self.members.push(m.clone()),
            None => self.loaded = true,
        }
        Ok(member)
    }

    fn frombuf(buf: &[u8], dircheck: bool) -> Result<Member, HeaderError> {
        if buf.is_empty() {
            return Err(HeaderError::Empty);
        }
        if buf.len() != BLOCKSIZE as usize {
            return Err(HeaderError::Truncated);
        }
        if buf.iter().all(|b| *b == 0) {
            return Err(HeaderError::Eof);
        }
        let chksum = nti(&buf[148..156])?;
        let (u, s) = checksums(buf);
        if chksum != i128::from(u) && chksum != i128::from(s) {
            return Err(HeaderError::Invalid("bad checksum".into()));
        }
        let mut m = Member {
            name: nts(&buf[0..100]),
            mode: nti(&buf[100..108])?,
            uid: nti(&buf[108..116])?,
            gid: nti(&buf[116..124])?,
            size: nti(&buf[124..136])?,
            ..Default::default()
        };
        let mtime = nti(&buf[136..148])?;
        m.mtime = mtime as f64;
        m.mtime_int = Some(mtime);
        m.kind = buf[156];
        m.linkname = nts(&buf[157..257]);
        nti(&buf[329..337])?;
        nti(&buf[337..345])?;
        let prefix = nts(&buf[345..500]);
        if dircheck && m.kind == 0 && m.name.ends_with(b"/") {
            m.kind = b'5';
        }
        if m.kind == b'S' {
            let mut pos = 386;
            let mut structs = Vec::new();
            for _ in 0..4 {
                let (Ok(offset), Ok(numbytes)) = (nti(&buf[pos..pos + 12]), nti(&buf[pos + 12..pos + 24])) else { break };
                structs.push((offset, numbytes));
                pos += 24;
            }
            let isextended = buf[482] != 0;
            let origsize = nti(&buf[483..495])?;
            m.sparse_structs = Some((structs, isextended, origsize));
        }
        if m.isdir() {
            while m.name.ends_with(b"/") {
                m.name.pop();
            }
        }
        if !prefix.is_empty() && !GNU_TYPES.contains(&m.kind) {
            let mut name = prefix;
            name.push(b'/');
            name.extend_from_slice(&m.name);
            m.name = name;
        }
        Ok(m)
    }

    fn src_err(e: PyExc) -> HeaderError {
        HeaderError::Other(e)
    }

    fn fromtarfile(&mut self, dircheck: bool) -> Result<Member, HeaderError> {
        let buf = self.src.read(BLOCKSIZE).map_err(Self::src_err)?;
        let mut m = Self::frombuf(&buf, dircheck)?;
        m.offset = self.src.tell().map_err(Self::src_err)? - BLOCKSIZE;
        self.proc_member(m)
    }

    fn proc_member(&mut self, m: Member) -> Result<Member, HeaderError> {
        match m.kind {
            b'L' | b'K' => self.proc_gnulong(m),
            b'S' => self.proc_sparse(m),
            b'x' | b'g' | b'X' => self.proc_pax(m),
            _ => self.proc_builtin(m),
        }
    }

    fn proc_builtin(&mut self, mut m: Member) -> Result<Member, HeaderError> {
        m.offset_data = self.src.tell().map_err(Self::src_err)?;
        let mut offset = m.offset_data;
        if m.isreg() || !supported(m.kind) {
            offset += block(m.size)?;
        }
        self.offset = offset;
        let global = self.pax_headers.clone();
        apply_pax_info(&mut m, &global).map_err(HeaderError::Other)?;
        if m.isdir() {
            while m.name.ends_with(b"/") {
                m.name.pop();
            }
        }
        Ok(m)
    }

    fn proc_gnulong(&mut self, m: Member) -> Result<Member, HeaderError> {
        let size = block(m.size)?;
        let buf = self.src.read(size).map_err(Self::src_err)?;
        let mut next = match self.fromtarfile(false) {
            Ok(n) => n,
            Err(HeaderError::Other(e)) => return Err(HeaderError::Other(e)),
            Err(e) => return Err(HeaderError::Subsequent(e.text())),
        };
        next.offset = m.offset;
        if m.kind == b'L' {
            next.name = nts(&buf);
        } else {
            next.linkname = nts(&buf);
        }
        if next.isdir() && next.name.ends_with(b"/") {
            next.name.pop();
        }
        Ok(next)
    }

    fn proc_sparse(&mut self, mut m: Member) -> Result<Member, HeaderError> {
        let (mut structs, mut isextended, origsize) = m.sparse_structs.take().unwrap_or_default();
        while isextended {
            let buf = self.src.read(BLOCKSIZE).map_err(Self::src_err)?;
            if buf.len() < 505 {
                return Err(HeaderError::Other(PyExc::new("IndexError", "index out of range")));
            }
            let mut pos = 0;
            for _ in 0..21 {
                let (Ok(offset), Ok(numbytes)) = (nti(&buf[pos..pos + 12]), nti(&buf[pos + 12..pos + 24])) else { break };
                if offset != 0 && numbytes != 0 {
                    structs.push((offset, numbytes));
                }
                pos += 24;
            }
            isextended = buf[504] != 0;
        }
        m.sparse = Some(structs);
        m.offset_data = self.src.tell().map_err(Self::src_err)?;
        self.offset = m.offset_data + block(m.size)?;
        m.size = origsize;
        Ok(m)
    }

    fn proc_pax(&mut self, m: Member) -> Result<Member, HeaderError> {
        let size = block(m.size)?;
        let buf = self.src.read(size).map_err(Self::src_err)?;
        let mut pax: Vec<(String, Vec<u8>)> = self.pax_headers.clone();
        let mut pos = 0usize;
        let mut binary: Option<bool> = None;
        let mut raw: Vec<(Vec<u8>, Vec<u8>)> = Vec::new();
        let invalid = || HeaderError::Invalid("invalid header".into());
        while buf.len() > pos && buf[pos] != 0 {
            // ([0-9]{1,20}) followed by a space.
            let digits = buf[pos..].iter().take(21).take_while(|b| b.is_ascii_digit()).count();
            if digits == 0 || digits > 20 || buf.get(pos + digits) != Some(&b' ') {
                return Err(invalid());
            }
            let length: usize = std::str::from_utf8(&buf[pos..pos + digits]).ok().and_then(|t| t.parse().ok()).ok_or_else(invalid)?;
            if length < 5 || pos + length > buf.len() {
                return Err(invalid());
            }
            let value_end = pos + length - 1;
            let kv_start = pos + digits + 1;
            if kv_start > value_end {
                return Err(invalid());
            }
            let kv = &buf[kv_start..value_end];
            let (keyword, value, equals) = match kv.iter().position(|b| *b == b'=') {
                Some(i) => (&kv[..i], &kv[i + 1..], true),
                None => (kv, &kv[kv.len()..], false),
            };
            if keyword.is_empty() || !equals || buf[value_end] != b'\n' {
                return Err(invalid());
            }
            if keyword == b"hdrcharset" && binary.is_none() {
                binary = Some(value == b"BINARY");
            }
            raw.push((keyword.to_vec(), value.to_vec()));
            pos += length;
        }
        for (keyword, value) in &raw {
            // Keywords decode as UTF-8, falling back to surrogateescape (the bytes).
            let key = String::from_utf8(keyword.clone()).unwrap_or_else(|_| display_bytes(keyword));
            pax_set(&mut pax, key, value.clone());
        }
        if m.kind == b'g' {
            self.pax_headers = pax.clone();
        }
        let mut next = match self.fromtarfile(false) {
            Ok(n) => n,
            Err(HeaderError::Other(e)) => return Err(HeaderError::Other(e)),
            Err(e) => return Err(HeaderError::Subsequent(e.text())),
        };
        if let Some(map) = pax_get(&pax, "GNU.sparse.map") {
            let text = String::from_utf8_lossy(map).into_owned();
            let numbers: Option<Vec<i128>> = text.split(',').map(earendel_host::resident_model::io::py_int).collect();
            let numbers = numbers.ok_or_else(|| HeaderError::Other(PyExc::new("ValueError", "invalid literal for int() with base 10")))?;
            next.sparse = Some(numbers.chunks(2).filter(|c| c.len() == 2).map(|c| (c[0], c[1])).collect());
        } else if pax_get(&pax, "GNU.sparse.size").is_some() {
            let mut offsets = Vec::new();
            let mut numbytes = Vec::new();
            for (k, v) in &raw {
                if k == b"GNU.sparse.offset" {
                    offsets.push(py_int_text(v).ok_or_else(invalid)?);
                } else if k == b"GNU.sparse.numbytes" {
                    numbytes.push(py_int_text(v).ok_or_else(invalid)?);
                }
            }
            next.sparse = Some(offsets.into_iter().zip(numbytes).collect());
        } else if pax_get(&pax, "GNU.sparse.major") == Some(b"1") && pax_get(&pax, "GNU.sparse.minor") == Some(b"0") {
            let mut data = self.src.read(BLOCKSIZE).map_err(Self::src_err)?;
            let bad = || HeaderError::Other(PyExc::new("ValueError", "invalid literal for int() with base 10"));
            let split = |d: &mut Vec<u8>| -> Option<Vec<u8>> {
                let i = d.iter().position(|b| *b == b'\n')?;
                let head = d[..i].to_vec();
                d.drain(..=i);
                Some(head)
            };
            let fields = split(&mut data).and_then(|f| py_int_text(&f)).ok_or_else(bad)?;
            let mut sparse = Vec::new();
            while (sparse.len() as i128) < fields * 2 {
                if !data.contains(&b'\n') {
                    let more = self.src.read(BLOCKSIZE).map_err(Self::src_err)?;
                    if more.is_empty() {
                        return Err(bad());
                    }
                    data.extend(more);
                }
                let number = split(&mut data).and_then(|f| py_int_text(&f)).ok_or_else(bad)?;
                sparse.push(number);
            }
            next.offset_data = self.src.tell().map_err(Self::src_err)?;
            next.sparse = Some(sparse.chunks(2).filter(|c| c.len() == 2).map(|c| (c[0], c[1])).collect());
        }
        if m.kind == b'x' || m.kind == b'X' {
            apply_pax_info(&mut next, &pax).map_err(HeaderError::Other)?;
            next.offset = m.offset;
            if pax_get(&pax, "size").is_some() {
                let mut offset = next.offset_data;
                if next.isreg() || !supported(next.kind) {
                    offset += block(next.size)?;
                }
                self.offset = offset;
            }
        }
        Ok(next)
    }
}

/// `_apply_pax_info(pax_headers)`
fn apply_pax_info(m: &mut Member, pax: &[(String, Vec<u8>)]) -> PyResult<()> {
    for (keyword, value) in pax {
        let as_int = |v: &[u8]| -> PyResult<i128> {
            py_int_text(v).ok_or_else(|| PyExc::new("ValueError", format!("invalid literal for int() with base 10: {}", repr_bytes_name(v))))
        };
        match keyword.as_str() {
            "GNU.sparse.name" => m.name = value.clone(),
            "GNU.sparse.size" | "GNU.sparse.realsize" => m.size = as_int(value)?,
            "path" => {
                let mut v = value.clone();
                while v.ends_with(b"/") {
                    v.pop();
                }
                m.name = v;
            }
            "linkpath" => m.linkname = value.clone(),
            "size" => m.size = py_int_text(value).unwrap_or(0),
            "uid" => m.uid = py_int_text(value).unwrap_or(0),
            "gid" => m.gid = py_int_text(value).unwrap_or(0),
            "mtime" => {
                m.mtime = py_float_text(value).unwrap_or(0.0);
                m.mtime_int = None;
            }
            _ => {}
        }
    }
    Ok(())
}

// ----------------------------------------------------------------------------- extraction

fn b2p(b: &[u8]) -> PathBuf {
    PathBuf::from(std::ffi::OsString::from_vec(b.to_vec()))
}

fn p2b(p: &Path) -> Vec<u8> {
    p.as_os_str().as_bytes().to_vec()
}

/// `os.path.join(a, b)`
fn join(a: &[u8], b: &[u8]) -> Vec<u8> {
    if b.starts_with(b"/") || a.is_empty() {
        return b.to_vec();
    }
    let mut out = a.to_vec();
    if !out.ends_with(b"/") {
        out.push(b'/');
    }
    out.extend_from_slice(b);
    out
}

/// `os.path.split(p)`
fn split(p: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let i = p.iter().rposition(|b| *b == b'/').map(|i| i + 1).unwrap_or(0);
    let (head, tail) = p.split_at(i);
    let mut head = head.to_vec();
    if !head.is_empty() && head.iter().any(|b| *b != b'/') {
        while head.ends_with(b"/") {
            head.pop();
        }
    }
    (head, tail.to_vec())
}

/// `os.path.normpath`
fn normpath(p: &[u8]) -> Vec<u8> {
    if p.is_empty() {
        return b".".to_vec();
    }
    let initial = if p.starts_with(b"//") && !p.starts_with(b"///") { 2 } else if p.starts_with(b"/") { 1 } else { 0 };
    let mut comps: Vec<&[u8]> = Vec::new();
    for c in p.split(|b| *b == b'/') {
        if c.is_empty() || c == b"." {
            continue;
        }
        if c != b".." || (initial == 0 && comps.is_empty()) || comps.last() == Some(&&b".."[..]) {
            comps.push(c);
        } else if !comps.is_empty() {
            comps.pop();
        }
    }
    let mut out = vec![b'/'; initial];
    out.extend(comps.join(&b'/'));
    if out.is_empty() {
        b".".to_vec()
    } else {
        out
    }
}

fn abspath(p: &[u8]) -> PyResult<Vec<u8>> {
    if p.starts_with(b"/") {
        return Ok(normpath(p));
    }
    let cwd = std::env::current_dir().map_err(|e| PyExc::from_io(&e, None))?;
    Ok(normpath(&join(&p2b(&cwd), p)))
}

/// `os.path.realpath(path, strict=os.path.ALLOW_MISSING)`
pub fn realpath(filename: &[u8]) -> PyResult<Vec<u8>> {
    let mut seen: Vec<(Vec<u8>, Option<Vec<u8>>)> = Vec::new();
    let (path, _) = joinrealpath(Vec::new(), filename.to_vec(), &mut seen)?;
    abspath(&path)
}

fn joinrealpath(mut path: Vec<u8>, mut rest: Vec<u8>, seen: &mut Vec<(Vec<u8>, Option<Vec<u8>>)>) -> PyResult<(Vec<u8>, bool)> {
    if rest.starts_with(b"/") {
        rest.remove(0);
        path = b"/".to_vec();
    }
    while !rest.is_empty() {
        let (name, tail) = match rest.iter().position(|b| *b == b'/') {
            Some(i) => (rest[..i].to_vec(), rest[i + 1..].to_vec()),
            None => (rest.clone(), Vec::new()),
        };
        rest = tail;
        if name.is_empty() || name == b"." {
            continue;
        }
        if name == b".." {
            if !path.is_empty() {
                let (head, last) = split(&path);
                path = head;
                if last == b".." {
                    path = join(&join(&path, b".."), b"..");
                }
            } else {
                path = b"..".to_vec();
            }
            continue;
        }
        let newpath = join(&path, &name);
        let is_link = match std::fs::symlink_metadata(b2p(&newpath)) {
            Ok(st) => st.file_type().is_symlink(),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => false,
            Err(e) => return Err(PyExc::from_io(&e, Some(&b2p(&newpath)))),
        };
        if !is_link {
            path = newpath;
            continue;
        }
        if let Some((_, cached)) = seen.iter().find(|(k, _)| *k == newpath) {
            match cached {
                Some(p) => {
                    path = p.clone();
                    continue;
                }
                None => return Ok((join(&newpath, &rest), false)),
            }
        }
        seen.push((newpath.clone(), None));
        let target = std::fs::read_link(b2p(&newpath)).map_err(|e| PyExc::from_io(&e, Some(&b2p(&newpath))))?;
        let (resolved, ok) = joinrealpath(path.clone(), p2b(&target), seen)?;
        path = resolved;
        if !ok {
            return Ok((join(&path, &rest), false));
        }
        if let Some(slot) = seen.iter_mut().find(|(k, _)| *k == newpath) {
            slot.1 = Some(path.clone());
        }
    }
    Ok((path, true))
}

/// `os.path.commonpath([a, b]) != b` for two absolute normalized paths.
fn outside(target: &[u8], dest: &[u8]) -> bool {
    let a: Vec<&[u8]> = target.split(|c| *c == b'/').filter(|c| !c.is_empty() && *c != b".").collect();
    let b: Vec<&[u8]> = dest.split(|c| *c == b'/').filter(|c| !c.is_empty() && *c != b".").collect();
    let common = a.iter().zip(&b).take_while(|(x, y)| x == y).count();
    common != b.len()
}

/// What the `data` filter keeps of a member (`_get_filtered_attrs(..., for_data=True)`).
struct Filtered {
    name: Vec<u8>,
    mode: Option<i128>,
}

fn data_filter(m: &Member, dest: &[u8]) -> PyResult<Filtered> {
    let dest_path = realpath(dest)?;
    let mut name = m.name.clone();
    if name.starts_with(b"/") {
        while name.starts_with(b"/") {
            name.remove(0);
        }
    }
    if name.starts_with(b"/") {
        return Err(PyExc::new("AbsolutePathError", format!("member {} has an absolute path", repr_bytes_name(&m.name))));
    }
    let target = realpath(&join(&dest_path, &name))?;
    if outside(&target, &dest_path) {
        return Err(PyExc::new(
            "OutsideDestinationError",
            format!("{} would be extracted to {}, which is outside the destination", repr_bytes_name(&m.name), repr_bytes_name(&target)),
        ));
    }
    let mode;
    if m.isreg() || m.islnk() {
        let mut v = m.mode & 0o755;
        if v & 0o100 == 0 {
            v &= !0o111;
        }
        v |= 0o600;
        mode = Some(v);
    } else if m.isdir() || m.issym() {
        mode = None;
    } else {
        return Err(PyExc::new("SpecialFileError", format!("{} is a special file", repr_bytes_name(&m.name))));
    }
    Ok(Filtered { name, mode })
}

/// An OSError whose filename is printed as CPython prints a surrogate-escaped name.
fn os_err(e: &std::io::Error, p: &[u8]) -> PyExc {
    let mut x = PyExc::from_io(e, Some(&b2p(p)));
    if let (Some(errno), Some(strerror)) = (x.errno, x.strerror.clone()) {
        x.message = format!("[Errno {errno}] {strerror}: {}", repr_bytes_name(p));
    }
    x
}

/// `os.utime(path, (mtime, mtime))`: ints exactly, floats floored to nanoseconds.
fn utime(path: &[u8], m: &Member) -> PyResult<bool> {
    let (sec, nsec) = match m.mtime_int {
        Some(i) => (i, 0i64),
        None => {
            if !m.mtime.is_finite() {
                return Err(PyExc::new("ValueError", "Invalid value NaN (not a number)"));
            }
            let floor = m.mtime.floor();
            (floor as i128, ((m.mtime - floor) * 1e9).floor() as i64)
        }
    };
    let Ok(sec) = i64::try_from(sec) else {
        return Err(PyExc::new("OverflowError", "timestamp out of range for platform time_t"));
    };
    let ts = libc::timespec { tv_sec: sec, tv_nsec: nsec };
    let times = [ts, ts];
    let c = std::ffi::CString::new(path.to_vec()).map_err(|_| PyExc::new("ValueError", "embedded null byte"))?;
    // SAFETY: valid C string and two timespecs.
    let rc = unsafe { libc::utimensat(libc::AT_FDCWD, c.as_ptr(), times.as_ptr(), 0) };
    Ok(rc == 0)
}

fn chmod(path: &[u8], mode: Option<i128>) -> bool {
    let Some(mode) = mode else { return true };
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(b2p(path), std::fs::Permissions::from_mode((mode & 0o7777) as u32)).is_ok()
}

fn makedirs(p: &[u8]) -> PyResult<()> {
    std::fs::create_dir_all(b2p(p)).map_err(|e| os_err(&e, p))
}

impl TarFile {
    /// Copy `size` bytes of the member's data (`copyfileobj(..., ReadError)`).
    fn copy_data(&mut self, m: &Member, out: &mut File) -> PyResult<()> {
        use std::io::Write;
        self.src.seek(m.offset_data)?;
        let write = |out: &mut File, data: &[u8]| out.write_all(data).map_err(|e| PyExc::from_io(&e, None));
        match &m.sparse {
            Some(map) => {
                for (offset, size) in map.clone() {
                    out.seek(SeekFrom::Start(offset.max(0) as u64)).map_err(|e| PyExc::from_io(&e, None))?;
                    self.copy_exact(size, out, &write)?;
                }
                out.set_len(m.size.max(0) as u64).map_err(|e| PyExc::from_io(&e, None))?;
            }
            None => self.copy_exact(m.size, out, &write)?,
        }
        Ok(())
    }

    fn copy_exact(&mut self, size: i128, out: &mut File, write: &dyn Fn(&mut File, &[u8]) -> PyResult<()>) -> PyResult<()> {
        if size <= 0 {
            return Ok(());
        }
        let mut left = size as u64;
        while left > 0 {
            let n = left.min(16 * 1024);
            let chunk = self.src.read(n)?;
            if (chunk.len() as u64) < n {
                return Err(read_error("unexpected end of data"));
            }
            write(out, &chunk)?;
            left -= n;
        }
        Ok(())
    }

    /// `extractall(dest, filter="data")` for regular files and directories (the only kinds
    /// `backup::extract` lets through to extraction).
    pub fn extractall_data(&mut self, dest: &Path) -> PyResult<()> {
        let dest_b = p2b(dest);
        let mut directories: Vec<Member> = Vec::new();
        loop {
            let member = match self.next_for_iteration()? {
                Some(m) => m,
                None => break,
            };
            let filtered = data_filter(&member, &dest_b)?;
            if member.isdir() {
                directories.push(member.clone());
            }
            let mut target = join(&dest_b, &filtered.name);
            while target.ends_with(b"/") {
                target.pop();
            }
            let (upper, _) = split(&target);
            if !upper.is_empty() && !b2p(&upper).exists() {
                makedirs(&upper)?;
            }
            if member.isreg() || (!member.isdir() && !supported(member.kind)) {
                let mut out = File::create(b2p(&target)).map_err(|e| os_err(&e, &target))?;
                self.copy_data(&member, &mut out)?;
                drop(out);
                // chown only as root (uid/gid None: no change); chmod/utime failures are
                // non-fatal ExtractErrors at errorlevel 1.
                chmod(&target, filtered.mode);
                utime(&target, &member)?;
            } else if member.isdir() {
                match std::fs::create_dir(b2p(&target)) {
                    Ok(()) => {}
                    Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                        if !b2p(&target).is_dir() {
                            return Err(os_err(&e, &target));
                        }
                    }
                    Err(e) => return Err(os_err(&e, &target)),
                }
            } else {
                return Err(PyExc::new("SpecialFileError", format!("{} is a special file", repr_bytes_name(&member.name))));
            }
        }
        directories.sort_by(|a, b| b.name.cmp(&a.name));
        for member in directories {
            let Ok(filtered) = data_filter(&member, &dest_b) else { continue };
            let dirpath = join(&dest_b, &filtered.name);
            match std::fs::symlink_metadata(b2p(&dirpath)) {
                Ok(st) if st.is_dir() => {
                    utime(&dirpath, &member)?;
                    chmod(&dirpath, filtered.mode);
                }
                _ => continue,
            }
        }
        Ok(())
    }

    /// `for member in self` (lazy: members already read first, then `next()`).
    fn next_for_iteration(&mut self) -> PyResult<Option<Member>> {
        if self.firstmember.is_some() {
            return self.next();
        }
        self.next()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn octal_fields_parse_like_int_base_8() {
        assert_eq!(nti(b"0000644\0").unwrap(), 0o644);
        assert_eq!(nti(b"       \0").unwrap(), 0);
        assert!(nti(b"0000x44\0").is_err());
        assert_eq!(nti(&[0o200, 0, 0, 0, 0, 0, 1, 0]).unwrap(), 256);
    }

    #[test]
    fn paths_normalise_like_posixpath() {
        assert_eq!(normpath(b"a//b/./c/.."), b"a/b".to_vec());
        assert_eq!(normpath(b"/../x"), b"/x".to_vec());
        assert!(outside(b"/a/b", b"/a/bc"));
        assert!(!outside(b"/a/b/c", b"/a/b"));
    }
}
