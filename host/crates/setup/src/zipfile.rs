//! `zipfile.ZipFile(path, 'w', compression=ZIP_DEFLATED)` + `write(file, arcname)` byte for byte as
//! CPython 3.12 writes it to a seekable file: per member the local header (rewritten after the
//! data with CRC and sizes, no data descriptor), the raw deflate stream fed in 8 KiB blocks
//! (`shutil.copyfileobj(src, dest, 1024 * 8)`), then the central directory and the end record.
//! The member's date is the file's local mtime, its external attributes `st_mode << 16`.

use crate::zlib;
use earendel_host::resident_model::io::{self, PyExc};
use std::io::Write;
use std::os::unix::fs::MetadataExt;
use std::path::Path;

struct Entry {
    name: Vec<u8>,
    dos_time: u16,
    dos_date: u16,
    crc: u32,
    compressed: u32,
    size: u32,
    external: u32,
    offset: u32,
}

/// A ZIP archive being written in memory.
#[derive(Default)]
pub struct ZipWriter {
    out: Vec<u8>,
    entries: Vec<Entry>,
}

fn u16le(v: u16) -> [u8; 2] {
    v.to_le_bytes()
}

fn u32le(v: u32) -> [u8; 4] {
    v.to_le_bytes()
}

fn local_header(e: &Entry) -> Vec<u8> {
    let mut h = Vec::new();
    h.extend_from_slice(b"PK\x03\x04");
    h.extend_from_slice(&u16le(20)); // extract version
    h.extend_from_slice(&u16le(if e.name.is_ascii() { 0 } else { 0x800 }));
    h.extend_from_slice(&u16le(8)); // deflated
    h.extend_from_slice(&u16le(e.dos_time));
    h.extend_from_slice(&u16le(e.dos_date));
    h.extend_from_slice(&u32le(e.crc));
    h.extend_from_slice(&u32le(e.compressed));
    h.extend_from_slice(&u32le(e.size));
    h.extend_from_slice(&u16le(e.name.len() as u16));
    h.extend_from_slice(&u16le(0));
    h.extend_from_slice(&e.name);
    h
}

impl ZipWriter {
    pub fn new() -> ZipWriter {
        ZipWriter::default()
    }

    /// `ZipFile.write(path, arcname)` for a regular file.
    pub fn write_file(&mut self, path: &Path, arcname: &str) -> Result<(), PyExc> {
        let meta = std::fs::metadata(path).map_err(|e| PyExc::from_io(&e, Some(path)))?;
        let data = std::fs::read(path).map_err(|e| PyExc::from_io(&e, Some(path)))?;
        let t = io::local_time(meta.mtime() as f64 + f64::from(meta.mtime_nsec() as u32) / 1e9);
        let (year, month, day, hour, minute, second) = (t[0], t[1], t[2], t[3], t[4], t[5]);
        if year < 1980 {
            // ZipInfo(strict_timestamps=True)
            return Err(PyExc::new("ValueError", "ZIP does not support timestamps before 1980"));
        }
        let dos_date = (((year - 1980) << 9) | (month << 5) | day) as u16;
        let dos_time = ((hour << 11) | (minute << 5) | (second / 2)) as u16;
        // ZipInfo(arcname): os.sep → '/', leading slashes dropped.
        let name = arcname.trim_start_matches('/').as_bytes().to_vec();
        let mut entry = Entry { name, dos_time, dos_date, crc: 0, compressed: 0, size: 0, external: (meta.mode() & 0xFFFF) << 16, offset: self.out.len() as u32 };
        let header_at = self.out.len();
        self.out.extend(local_header(&entry));
        let mut deflater = zlib::Deflater::new();
        let mut crc = 0u32;
        for block in data.chunks(8 * 1024) {
            crc = zlib::crc(block, crc);
            deflater.compress(block);
        }
        let compressed = deflater.finish();
        entry.crc = crc;
        entry.compressed = compressed.len() as u32;
        entry.size = data.len() as u32;
        self.out.extend_from_slice(&compressed);
        let header = local_header(&entry);
        self.out[header_at..header_at + header.len()].copy_from_slice(&header);
        self.entries.push(entry);
        Ok(())
    }

    /// The archive bytes (central directory and end record appended).
    pub fn finish(mut self) -> Vec<u8> {
        let start = self.out.len();
        for e in &self.entries {
            let mut c = Vec::new();
            c.extend_from_slice(b"PK\x01\x02");
            // create_version, create_system (unix), extract_version, reserved
            c.extend_from_slice(&[20, 3, 20, 0]);
            c.extend_from_slice(&u16le(if e.name.is_ascii() { 0 } else { 0x800 }));
            c.extend_from_slice(&u16le(8));
            c.extend_from_slice(&u16le(e.dos_time));
            c.extend_from_slice(&u16le(e.dos_date));
            c.extend_from_slice(&u32le(e.crc));
            c.extend_from_slice(&u32le(e.compressed));
            c.extend_from_slice(&u32le(e.size));
            c.extend_from_slice(&u16le(e.name.len() as u16));
            c.extend_from_slice(&u16le(0)); // extra
            c.extend_from_slice(&u16le(0)); // comment
            c.extend_from_slice(&u16le(0)); // disk
            c.extend_from_slice(&u16le(0)); // internal attributes
            c.extend_from_slice(&u32le(e.external));
            c.extend_from_slice(&u32le(e.offset));
            c.extend_from_slice(&e.name);
            self.out.extend(c);
        }
        let size = self.out.len() - start;
        let n = self.entries.len() as u16;
        self.out.extend_from_slice(b"PK\x05\x06");
        self.out.extend_from_slice(&u16le(0));
        self.out.extend_from_slice(&u16le(0));
        self.out.extend_from_slice(&u16le(n));
        self.out.extend_from_slice(&u16le(n));
        self.out.extend_from_slice(&u32le(size as u32));
        self.out.extend_from_slice(&u32le(start as u32));
        self.out.extend_from_slice(&u16le(0));
        self.out
    }
}

/// Write `files` (path, arcname) as a deflated ZIP at `archive`.
pub fn write_archive(archive: &Path, files: &[(std::path::PathBuf, &str)]) -> Result<(), PyExc> {
    let mut zip = ZipWriter::new();
    // ZipFile(archive, 'w') creates (truncates) the file before any member is written.
    let mut handle = std::fs::File::create(archive).map_err(|e| PyExc::from_io(&e, Some(archive)))?;
    for (path, name) in files {
        zip.write_file(path, name)?;
    }
    handle.write_all(&zip.finish()).map_err(|e| PyExc::from_io(&e, Some(archive)))
}
