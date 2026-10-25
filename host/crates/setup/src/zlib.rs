//! The system zlib (`/usr/lib/libz.1.dylib`, the library the app's CPython links): raw deflate as
//! `zlib.compressobj(Z_DEFAULT_COMPRESSION, DEFLATED, -15)` for `zipfile.ZIP_DEFLATED`, CRC-32,
//! and gzip inflation for `tarfile`'s `r:gz` reader.

use std::os::raw::{c_char, c_int, c_uint, c_ulong, c_void};

#[repr(C)]
struct ZStream {
    next_in: *const u8,
    avail_in: c_uint,
    total_in: c_ulong,
    next_out: *mut u8,
    avail_out: c_uint,
    total_out: c_ulong,
    msg: *const c_char,
    state: *mut c_void,
    zalloc: *const c_void,
    zfree: *const c_void,
    opaque: *mut c_void,
    data_type: c_int,
    adler: c_ulong,
    reserved: c_ulong,
}

#[link(name = "z")]
extern "C" {
    fn deflateInit2_(strm: *mut ZStream, level: c_int, method: c_int, window_bits: c_int, mem_level: c_int, strategy: c_int, version: *const c_char, stream_size: c_int) -> c_int;
    fn deflate(strm: *mut ZStream, flush: c_int) -> c_int;
    fn deflateEnd(strm: *mut ZStream) -> c_int;
    fn inflateInit2_(strm: *mut ZStream, window_bits: c_int, version: *const c_char, stream_size: c_int) -> c_int;
    fn inflate(strm: *mut ZStream, flush: c_int) -> c_int;
    fn inflateEnd(strm: *mut ZStream) -> c_int;
    fn crc32(crc: c_ulong, buf: *const u8, len: c_uint) -> c_ulong;
    fn zlibVersion() -> *const c_char;
}

const Z_NO_FLUSH: c_int = 0;
const Z_FINISH: c_int = 4;
const Z_OK: c_int = 0;
const Z_STREAM_END: c_int = 1;
const Z_BUF_ERROR: c_int = -5;
const Z_DEFLATED: c_int = 8;

/// A raw deflate compressor fed in pieces, as `zipfile` feeds 8 KiB blocks.
pub struct Deflater {
    z: Box<ZStream>,
    out: Vec<u8>,
}

impl Deflater {
    pub fn new() -> Deflater {
        // SAFETY: a zeroed z_stream with null allocators is zlib's documented initial state.
        let mut z: Box<ZStream> = Box::new(unsafe { std::mem::zeroed() });
        let rc = unsafe { deflateInit2_(&mut *z, -1, Z_DEFLATED, -15, 8, 0, zlibVersion(), std::mem::size_of::<ZStream>() as c_int) };
        assert_eq!(rc, Z_OK, "deflateInit2");
        Deflater { z, out: Vec::new() }
    }

    fn run(&mut self, data: &[u8], flush: c_int) {
        let mut buf = vec![0u8; 64 * 1024];
        self.z.next_in = data.as_ptr();
        self.z.avail_in = data.len() as c_uint;
        loop {
            self.z.next_out = buf.as_mut_ptr();
            self.z.avail_out = buf.len() as c_uint;
            // SAFETY: the stream was initialised by deflateInit2_; buffers outlive the call.
            let rc = unsafe { deflate(&mut *self.z, flush) };
            let produced = buf.len() - self.z.avail_out as usize;
            self.out.extend_from_slice(&buf[..produced]);
            if flush == Z_FINISH {
                if rc == Z_STREAM_END {
                    break;
                }
            } else if self.z.avail_in == 0 && self.z.avail_out != 0 {
                break;
            }
            if rc != Z_OK && rc != Z_BUF_ERROR {
                break;
            }
        }
    }

    /// `compressobj.compress(data)`
    pub fn compress(&mut self, data: &[u8]) {
        self.run(data, Z_NO_FLUSH);
    }

    /// `compressobj.flush()`: every byte of the stream.
    pub fn finish(mut self) -> Vec<u8> {
        self.run(&[], Z_FINISH);
        std::mem::take(&mut self.out)
    }
}

impl Default for Deflater {
    fn default() -> Self {
        Self::new()
    }
}

impl Drop for Deflater {
    fn drop(&mut self) {
        // SAFETY: initialised in new().
        unsafe { deflateEnd(&mut *self.z) };
    }
}

/// `zlib.crc32(data, crc)`
pub fn crc(data: &[u8], start: u32) -> u32 {
    let mut value = c_ulong::from(start);
    for piece in data.chunks(1 << 30) {
        // SAFETY: plain buffer read.
        value = unsafe { crc32(value, piece.as_ptr(), piece.len() as c_uint) };
    }
    value as u32
}

/// Why a gzip stream stopped (`EOFError`, `gzip.BadGzipFile`, `zlib.error`).
#[derive(Debug, Clone, PartialEq)]
pub enum GzipError {
    /// `EOFError("Compressed file ended before the end-of-stream marker was reached")`
    Truncated,
    /// `gzip.BadGzipFile(message)`
    Bad(String),
    /// `zlib.error("Error -3 while decompressing data: …")`
    Corrupt(String),
}

const EOF_TEXT: &str = "Compressed file ended before the end-of-stream marker was reached";

impl GzipError {
    pub fn kind(&self) -> &'static str {
        match self {
            GzipError::Truncated => "EOFError",
            GzipError::Bad(_) => "BadGzipFile",
            GzipError::Corrupt(_) => "error",
        }
    }

    pub fn message(&self) -> String {
        match self {
            GzipError::Truncated => EOF_TEXT.into(),
            GzipError::Bad(m) => m.clone(),
            GzipError::Corrupt(m) => format!("Error -3 while decompressing data: {m}"),
        }
    }
}

/// Decompress a `.gz` file as `gzip.GzipFile` reads it: members one after another (zero padding
/// between them skipped), each header checked as `_read_gzip_header` checks it and each trailer
/// (CRC-32, length) verified. Returns everything decompressed before the first failure and that
/// failure: CPython's reader raises it only when a read reaches that point.
pub fn gunzip(data: &[u8]) -> (Vec<u8>, Option<GzipError>) {
    let mut out = Vec::new();
    let mut pos = 0usize;
    let mut first = true;
    loop {
        if !first {
            while pos < data.len() && data[pos] == 0 {
                pos += 1;
            }
        }
        if pos >= data.len() {
            return (out, None);
        }
        let magic = &data[pos..(pos + 2).min(data.len())];
        if magic != [0x1f, 0x8b] {
            return (out, Some(GzipError::Bad(format!("Not a gzipped file ({})", crate::plist::bytes_repr(magic)))));
        }
        first = false;
        pos += 2;
        if pos + 8 > data.len() {
            return (out, Some(GzipError::Truncated));
        }
        let (method, flag) = (data[pos], data[pos + 1]);
        pos += 8;
        if method != 8 {
            return (out, Some(GzipError::Bad("Unknown compression method".into())));
        }
        if flag & 4 != 0 {
            if pos + 2 > data.len() {
                return (out, Some(GzipError::Truncated));
            }
            let n = u16::from_le_bytes([data[pos], data[pos + 1]]) as usize;
            pos += 2;
            if pos + n > data.len() {
                return (out, Some(GzipError::Truncated));
            }
            pos += n;
        }
        for bit in [8u8, 16] {
            if flag & bit != 0 {
                while pos < data.len() {
                    pos += 1;
                    if data[pos - 1] == 0 {
                        break;
                    }
                }
            }
        }
        if flag & 2 != 0 {
            if pos + 2 > data.len() {
                return (out, Some(GzipError::Truncated));
            }
            pos += 2;
        }
        // SAFETY: a zeroed z_stream is zlib's initial state; raw inflate (-15) for the body.
        let mut z: Box<ZStream> = Box::new(unsafe { std::mem::zeroed() });
        let rc = unsafe { inflateInit2_(&mut *z, -15, zlibVersion(), std::mem::size_of::<ZStream>() as c_int) };
        if rc != Z_OK {
            return (out, Some(GzipError::Corrupt("inflateInit2".into())));
        }
        let start = out.len();
        let rest = &data[pos..];
        z.next_in = rest.as_ptr();
        z.avail_in = rest.len() as c_uint;
        let mut buf = vec![0u8; 256 * 1024];
        let outcome = loop {
            z.next_out = buf.as_mut_ptr();
            z.avail_out = buf.len() as c_uint;
            let rc = unsafe { inflate(&mut *z, Z_NO_FLUSH) };
            let produced = buf.len() - z.avail_out as usize;
            out.extend_from_slice(&buf[..produced]);
            match rc {
                Z_STREAM_END => break None,
                Z_OK => continue,
                Z_BUF_ERROR if z.avail_in == 0 => break Some(GzipError::Truncated),
                Z_BUF_ERROR => continue,
                _ => {
                    let msg = if z.msg.is_null() { "invalid data".to_string() } else { unsafe { std::ffi::CStr::from_ptr(z.msg) }.to_string_lossy().into_owned() };
                    break Some(GzipError::Corrupt(msg));
                }
            }
        };
        let consumed = rest.len() - z.avail_in as usize;
        unsafe { inflateEnd(&mut *z) };
        if let Some(e) = outcome {
            return (out, Some(e));
        }
        pos += consumed;
        if pos + 8 > data.len() {
            return (out, Some(GzipError::Truncated));
        }
        let crc32 = u32::from_le_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]]);
        let isize = u32::from_le_bytes([data[pos + 4], data[pos + 5], data[pos + 6], data[pos + 7]]);
        pos += 8;
        let member = &out[start..];
        let actual = crc(member, 0);
        if crc32 != actual {
            return (out, Some(GzipError::Bad(format!("CRC check failed 0x{crc32:x} != 0x{actual:x}"))));
        }
        if isize != (member.len() as u64 & 0xffff_ffff) as u32 {
            return (out, Some(GzipError::Bad("Incorrect length of data produced".into())));
        }
    }
}
