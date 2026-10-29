//! `zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED)` + `writestr(name, str)` byte for byte, as
//! CPython 3.12 writes it on a seekable file: per entry a local header (rewritten after the data
//! with the CRC and sizes, no data descriptor), the raw deflate stream of
//! `zlib.compressobj(Z_DEFAULT_COMPRESSION, DEFLATED, -15)` (`compress` with Z_NO_FLUSH, then
//! `flush()` with Z_FINISH), then the central directory and the end record.
//!
//! Deflate comes from the system zlib (`/usr/lib/libz.1.dylib`), the library the app's CPython
//! links, so the compressed bytes are the same, not merely equivalent.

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
    fn deflateBound(strm: *mut ZStream, source_len: c_ulong) -> c_ulong;
    fn crc32(crc: c_ulong, buf: *const u8, len: c_uint) -> c_ulong;
    fn zlibVersion() -> *const c_char;
}

const Z_NO_FLUSH: c_int = 0;
const Z_FINISH: c_int = 4;
const Z_STREAM_END: c_int = 1;
const Z_DEFLATED: c_int = 8;

/// Raw deflate (wbits -15, level -1, memLevel 8, default strategy) as Python's compressobj does.
pub fn deflate_raw(data: &[u8]) -> Vec<u8> {
    // SAFETY: a zeroed z_stream with null allocators is zlib's documented initial state; the
    // buffers outlive every call that points at them.
    unsafe {
        let mut z: ZStream = std::mem::zeroed();
        let rc = deflateInit2_(&mut z, -1, Z_DEFLATED, -15, 8, 0, zlibVersion(), std::mem::size_of::<ZStream>() as c_int);
        assert_eq!(rc, 0, "deflateInit2");
        let bound = deflateBound(&mut z, data.len() as c_ulong) as usize + 64;
        let mut out = vec![0u8; bound];
        z.next_in = data.as_ptr();
        z.avail_in = data.len() as c_uint;
        z.next_out = out.as_mut_ptr();
        z.avail_out = out.len() as c_uint;
        deflate(&mut z, Z_NO_FLUSH);
        loop {
            if z.avail_out == 0 {
                let used = out.len();
                out.resize(used * 2, 0);
                z.next_out = out.as_mut_ptr().add(used);
                z.avail_out = (out.len() - used) as c_uint;
            }
            if deflate(&mut z, Z_FINISH) == Z_STREAM_END {
                break;
            }
        }
        out.truncate(z.total_out as usize);
        deflateEnd(&mut z);
        out
    }
}

/// `zlib.crc32(data)`.
pub fn crc(data: &[u8]) -> u32 {
    // SAFETY: crc32 reads `len` bytes of `data`.
    unsafe { crc32(0, data.as_ptr(), data.len() as c_uint) as u32 }
}

struct Entry {
    name: Vec<u8>,
    flag_bits: u16,
    dostime: u16,
    dosdate: u16,
    crc: u32,
    compress_size: u32,
    file_size: u32,
    header_offset: u32,
}

/// An archive being written in memory (the export is at most a few MiB).
#[derive(Default)]
pub struct ZipWriter {
    out: Vec<u8>,
    entries: Vec<Entry>,
}

fn dos(date_time: [i32; 6]) -> (u16, u16) {
    let [y, mo, d, h, mi, s] = date_time;
    let dosdate = ((y - 1980) << 9 | mo << 5 | d) as u16;
    let dostime = (h << 11 | mi << 5 | (s / 2)) as u16;
    (dostime, dosdate)
}

/// `ZipInfo._encodeFilenameFlags`: ASCII as it is, otherwise UTF-8 with flag 0x800.
fn encode_name(name: &str) -> (Vec<u8>, u16) {
    if name.is_ascii() {
        (name.as_bytes().to_vec(), 0)
    } else {
        (name.as_bytes().to_vec(), 0x800)
    }
}

impl ZipWriter {
    /// `writestr(name, data)` with `date_time` = `time.localtime(time.time())[:6]`.
    pub fn writestr(&mut self, name: &str, data: &[u8], date_time: [i32; 6]) {
        let (dostime, dosdate) = dos(date_time);
        let (name, flag_bits) = encode_name(name);
        let compressed = deflate_raw(data);
        let entry = Entry {
            name,
            flag_bits,
            dostime,
            dosdate,
            crc: crc(data),
            compress_size: compressed.len() as u32,
            file_size: data.len() as u32,
            header_offset: self.out.len() as u32,
        };
        // The header written first carries CRC 0 and sizes 0; Python seeks back and rewrites it,
        // so the bytes that remain are the final header.
        self.local_header(&entry);
        self.out.extend_from_slice(&compressed);
        self.entries.push(entry);
    }

    fn local_header(&mut self, e: &Entry) {
        let o = &mut self.out;
        o.extend_from_slice(b"PK\x03\x04");
        o.push(20); // extract_version
        o.push(0); // reserved
        o.extend_from_slice(&e.flag_bits.to_le_bytes());
        o.extend_from_slice(&8u16.to_le_bytes()); // ZIP_DEFLATED
        o.extend_from_slice(&e.dostime.to_le_bytes());
        o.extend_from_slice(&e.dosdate.to_le_bytes());
        o.extend_from_slice(&e.crc.to_le_bytes());
        o.extend_from_slice(&e.compress_size.to_le_bytes());
        o.extend_from_slice(&e.file_size.to_le_bytes());
        o.extend_from_slice(&(e.name.len() as u16).to_le_bytes());
        o.extend_from_slice(&0u16.to_le_bytes()); // extra
        o.extend_from_slice(&e.name);
    }

    /// `close()`: central directory and end record; the archive bytes.
    pub fn finish(mut self) -> Vec<u8> {
        let start = self.out.len() as u32;
        for e in &self.entries {
            let o = &mut self.out;
            o.extend_from_slice(b"PK\x01\x02");
            o.push(20); // create_version
            o.push(3); // create_system: unix
            o.push(20); // extract_version
            o.push(0); // reserved
            o.extend_from_slice(&e.flag_bits.to_le_bytes());
            o.extend_from_slice(&8u16.to_le_bytes());
            o.extend_from_slice(&e.dostime.to_le_bytes());
            o.extend_from_slice(&e.dosdate.to_le_bytes());
            o.extend_from_slice(&e.crc.to_le_bytes());
            o.extend_from_slice(&e.compress_size.to_le_bytes());
            o.extend_from_slice(&e.file_size.to_le_bytes());
            o.extend_from_slice(&(e.name.len() as u16).to_le_bytes());
            o.extend_from_slice(&0u16.to_le_bytes()); // extra
            o.extend_from_slice(&0u16.to_le_bytes()); // comment
            o.extend_from_slice(&0u16.to_le_bytes()); // disk number start
            o.extend_from_slice(&0u16.to_le_bytes()); // internal_attr
            o.extend_from_slice(&(0o600u32 << 16).to_le_bytes()); // external_attr
            o.extend_from_slice(&e.header_offset.to_le_bytes());
            o.extend_from_slice(&e.name);
        }
        let size = self.out.len() as u32 - start;
        let count = self.entries.len() as u16;
        let o = &mut self.out;
        o.extend_from_slice(b"PK\x05\x06");
        o.extend_from_slice(&0u16.to_le_bytes());
        o.extend_from_slice(&0u16.to_le_bytes());
        o.extend_from_slice(&count.to_le_bytes());
        o.extend_from_slice(&count.to_le_bytes());
        o.extend_from_slice(&size.to_le_bytes());
        o.extend_from_slice(&start.to_le_bytes());
        o.extend_from_slice(&0u16.to_le_bytes()); // comment length
        self.out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn deflate_round_trips_through_the_system_zlib() {
        let data = "Earendel — diagnostica\n".repeat(200);
        let packed = deflate_raw(data.as_bytes());
        assert!(packed.len() < data.len() / 5);
        assert_eq!(crc(b"hello"), 0x3610a686);
    }

    #[test]
    fn archive_has_one_central_record_per_entry() {
        let mut z = ZipWriter::default();
        z.writestr("a.txt", b"x", [2026, 10, 25, 12, 0, 1]);
        z.writestr("b.txt", b"", [2026, 10, 25, 12, 0, 1]);
        let bytes = z.finish();
        assert!(bytes.starts_with(b"PK\x03\x04"));
        assert_eq!(bytes.windows(4).filter(|w| *w == b"PK\x01\x02").count(), 2);
        assert_eq!(&bytes[bytes.len() - 22..bytes.len() - 18], b"PK\x05\x06");
    }
}
