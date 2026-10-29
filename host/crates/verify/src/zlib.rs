//! The system zlib (`/usr/lib/libz.1.dylib`, the library the app's CPython links): `zlib.compress`
//! for the PNG fixture, raw inflate to read the diagnostics archive back, and a minimal
//! `zipfile.ZipFile` reader (stored and deflated entries, CRC checked as Python does).
//! Writing reuses `earendel-host`'s byte-exact `ZipFile.writestr` port.

use earendel_host::resident_model::io::{PyExc, PyResult};
use std::os::raw::{c_char, c_int, c_uint, c_ulong, c_void};

#[path = "../../host/src/runtime_diagnostics/zip.rs"]
#[allow(dead_code)]
mod zip;

pub use zip::{crc, ZipWriter};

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
    fn compress2(dest: *mut u8, dest_len: *mut c_ulong, source: *const u8, source_len: c_ulong, level: c_int) -> c_int;
    fn compressBound(source_len: c_ulong) -> c_ulong;
    fn inflateInit2_(strm: *mut ZStream, window_bits: c_int, version: *const c_char, stream_size: c_int) -> c_int;
    fn inflate(strm: *mut ZStream, flush: c_int) -> c_int;
    fn inflateEnd(strm: *mut ZStream) -> c_int;
    fn zlibVersion() -> *const c_char;
}

/// `zlib.compress(data)` (level -1, zlib wrapper).
pub fn compress(data: &[u8]) -> Vec<u8> {
    // SAFETY: the destination holds compressBound bytes; compress2 writes at most that.
    unsafe {
        let mut size = compressBound(data.len() as c_ulong);
        let mut out = vec![0u8; size as usize];
        let rc = compress2(out.as_mut_ptr(), &mut size, data.as_ptr(), data.len() as c_ulong, -1);
        assert_eq!(rc, 0, "compress2");
        out.truncate(size as usize);
        out
    }
}

/// Raw inflate (wbits -15) of one zip entry with a known uncompressed size.
pub fn inflate_raw(data: &[u8], size: usize) -> Option<Vec<u8>> {
    // SAFETY: a zeroed z_stream is zlib's initial state; buffers outlive the calls.
    unsafe {
        let mut z: ZStream = std::mem::zeroed();
        if inflateInit2_(&mut z, -15, zlibVersion(), std::mem::size_of::<ZStream>() as c_int) != 0 {
            return None;
        }
        let mut out = vec![0u8; size.max(1)];
        z.next_in = data.as_ptr();
        z.avail_in = data.len() as c_uint;
        z.next_out = out.as_mut_ptr();
        z.avail_out = out.len() as c_uint;
        let rc = inflate(&mut z, 4);
        let produced = z.total_out as usize;
        inflateEnd(&mut z);
        if rc != 1 && !(rc == 0 && produced == size) {
            return None;
        }
        out.truncate(produced);
        Some(out)
    }
}

fn u16_at(b: &[u8], at: usize) -> Option<u16> {
    Some(u16::from_le_bytes(b.get(at..at + 2)?.try_into().ok()?))
}

fn u32_at(b: &[u8], at: usize) -> Option<u32> {
    Some(u32::from_le_bytes(b.get(at..at + 4)?.try_into().ok()?))
}

fn bad(message: &str) -> PyExc {
    PyExc::new("BadZipFile", message)
}

/// `[(name, ZipFile.read(name)) for name in namelist()]` of an archive without ZIP64.
pub fn read_archive(data: &[u8]) -> PyResult<Vec<(String, Vec<u8>)>> {
    let end = (0..data.len().saturating_sub(21)).rev().find(|&i| data[i..].starts_with(b"PK\x05\x06")).ok_or_else(|| bad("File is not a zip file"))?;
    let count = u16_at(data, end + 10).ok_or_else(|| bad("File is not a zip file"))? as usize;
    let size = u32_at(data, end + 12).ok_or_else(|| bad("File is not a zip file"))? as usize;
    let start = u32_at(data, end + 16).ok_or_else(|| bad("File is not a zip file"))? as usize;
    if start + size > end {
        return Err(bad("Bad magic number for central directory"));
    }
    let mut at = start;
    let mut out = Vec::new();
    for _ in 0..count {
        if !data[at..].starts_with(b"PK\x01\x02") {
            return Err(bad("Bad magic number for central directory"));
        }
        let flags = u16_at(data, at + 8).unwrap_or(0);
        let method = u16_at(data, at + 10).unwrap_or(0);
        let crc_value = u32_at(data, at + 16).unwrap_or(0);
        let compressed = u32_at(data, at + 20).unwrap_or(0) as usize;
        let plain = u32_at(data, at + 24).unwrap_or(0) as usize;
        let name_len = u16_at(data, at + 28).unwrap_or(0) as usize;
        let extra_len = u16_at(data, at + 30).unwrap_or(0) as usize;
        let comment_len = u16_at(data, at + 32).unwrap_or(0) as usize;
        let offset = u32_at(data, at + 42).unwrap_or(0) as usize;
        let raw_name = data.get(at + 46..at + 46 + name_len).ok_or_else(|| bad("Truncated central directory"))?;
        let name = if flags & 0x800 != 0 {
            String::from_utf8(raw_name.to_vec()).map_err(|_| bad("name"))?
        } else {
            // cp437 for non-ASCII: the store only writes ASCII names.
            raw_name.iter().map(|b| *b as char).collect()
        };
        at += 46 + name_len + extra_len + comment_len;
        if !data.get(offset..).is_some_and(|d| d.starts_with(b"PK\x03\x04")) {
            return Err(bad("Bad magic number for file header"));
        }
        let local_name = u16_at(data, offset + 26).unwrap_or(0) as usize;
        let local_extra = u16_at(data, offset + 28).unwrap_or(0) as usize;
        let body_at = offset + 30 + local_name + local_extra;
        let body = data.get(body_at..body_at + compressed).ok_or_else(|| bad("Truncated file"))?;
        let content = match method {
            0 => body.to_vec(),
            8 => inflate_raw(body, plain).ok_or_else(|| PyExc::new("error", "Error -3 while decompressing data"))?,
            _ => return Err(PyExc::new("NotImplementedError", "That compression method is not supported")),
        };
        if crc(&content) != crc_value {
            return Err(bad(&format!("Bad CRC-32 for file {name:?}")));
        }
        out.push((name, content));
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn archive_round_trip() {
        let mut z = ZipWriter::default();
        z.writestr("a.json", b"{\"x\": 1}", [2026, 10, 25, 12, 0, 0]);
        z.writestr("b.txt", &b"ciao ".repeat(500), [2026, 10, 25, 12, 0, 0]);
        let entries = read_archive(&z.finish()).unwrap();
        assert_eq!(entries[0], ("a.json".to_string(), b"{\"x\": 1}".to_vec()));
        assert_eq!(entries[1].1.len(), 2500);
        assert_eq!(&compress(b"x")[..2], &[0x78, 0x9c]);
    }
}
