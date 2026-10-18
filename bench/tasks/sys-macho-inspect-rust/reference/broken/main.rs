// Deliberately broken: vmsize of LC_SEGMENT_64 is read as a 32-bit field, so sizes of 4 GiB and more (__PAGEZERO) are truncated.
use std::fmt::Write as _;
use std::process::exit;

const MH_MAGIC_64: u32 = 0xfeed_facf;
const FAT_MAGIC: u32 = 0xcafe_babe;
const CPU_X86_64: u32 = 0x0100_0007;
const CPU_ARM64: u32 = 0x0100_000c;
const LC_SEGMENT_64: u32 = 0x19;
const DYLIB_COMMANDS: [u32; 5] = [0xc, 0x8000_0018, 0x8000_001f, 0x20, 0x8000_0023];

type Result<T> = std::result::Result<T, String>;

fn u32_le(data: &[u8], at: usize) -> Result<u32> {
    data.get(at..at + 4)
        .map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
        .ok_or_else(|| format!("truncated at offset {}", at))
}

fn u64_le(data: &[u8], at: usize) -> Result<u64> {
    data.get(at..at + 8)
        .map(|b| u64::from_le_bytes(b.try_into().unwrap()))
        .ok_or_else(|| format!("truncated at offset {}", at))
}

fn u32_be(data: &[u8], at: usize) -> Result<u32> {
    data.get(at..at + 4)
        .map(|b| u32::from_be_bytes([b[0], b[1], b[2], b[3]]))
        .ok_or_else(|| format!("truncated fat header at offset {}", at))
}

fn cpu_name(cputype: u32) -> String {
    match cputype {
        CPU_X86_64 => "x86_64".to_string(),
        CPU_ARM64 => "arm64".to_string(),
        other => other.to_string(),
    }
}

fn filetype_name(filetype: u32) -> String {
    match filetype {
        1 => "OBJECT".into(),
        2 => "EXECUTE".into(),
        6 => "DYLIB".into(),
        7 => "DYLINKER".into(),
        8 => "BUNDLE".into(),
        other => other.to_string(),
    }
}

fn c_string(bytes: &[u8]) -> String {
    let end = bytes.iter().position(|&b| b == 0).unwrap_or(bytes.len());
    String::from_utf8_lossy(&bytes[..end]).into_owned()
}

/// Describes one thin 64-bit Mach-O image.
fn thin(data: &[u8], out: &mut String) -> Result<()> {
    if data.len() < 32 {
        return Err("truncated Mach-O header".into());
    }
    let magic = u32_le(data, 0)?;
    if magic != MH_MAGIC_64 {
        return Err(format!("unknown magic 0x{:08x}", magic));
    }
    let cputype = u32_le(data, 4)?;
    let cpusubtype = u32_le(data, 8)? & 0x00ff_ffff;
    let filetype = u32_le(data, 12)?;
    let ncmds = u32_le(data, 16)? as usize;
    let sizeofcmds = u32_le(data, 20)? as usize;
    let end = 32usize.checked_add(sizeofcmds).ok_or("sizeofcmds overflows")?;
    if end > data.len() {
        return Err("load commands extend past the end of the file".into());
    }
    let mut segments = String::new();
    let mut dylibs = String::new();
    let mut at = 32usize;
    for index in 0..ncmds {
        if at + 8 > end {
            return Err(format!("load command {} extends past sizeofcmds", index));
        }
        let cmd = u32_le(data, at)?;
        let cmdsize = u32_le(data, at + 4)? as usize;
        if cmdsize < 8 || at + cmdsize > end {
            return Err(format!("load command {} has invalid cmdsize {}", index, cmdsize));
        }
        let body = &data[at..at + cmdsize];
        if cmd == LC_SEGMENT_64 {
            if cmdsize < 72 {
                return Err(format!("segment command {} too small", index));
            }
            let name = c_string(&body[8..24]);
            let vmaddr = u64_le(body, 24)?;
            let vmsize = u32_le(body, 32)? as u64;
            let _ = writeln!(segments, "segment {} vmaddr=0x{:x} vmsize=0x{:x}", name, vmaddr, vmsize);
        } else if DYLIB_COMMANDS.contains(&cmd) {
            let offset = u32_le(body, 8)? as usize;
            if offset >= cmdsize {
                return Err(format!("dylib command {} has a name outside the command", index));
            }
            let _ = writeln!(dylibs, "dylib {}", c_string(&body[offset..]));
        }
        at += cmdsize;
    }
    let _ = writeln!(out, "cpu: {}", cpu_name(cputype));
    let _ = writeln!(out, "cpusubtype: {}", cpusubtype);
    let _ = writeln!(out, "filetype: {}", filetype_name(filetype));
    let _ = writeln!(out, "ncmds: {}", ncmds);
    out.push_str(&segments);
    out.push_str(&dylibs);
    Ok(())
}

fn inspect(data: &[u8], out: &mut String) -> Result<()> {
    if data.len() >= 4 && u32_be(data, 0)? == FAT_MAGIC {
        let count = u32_be(data, 4)? as usize;
        if 8 + count * 20 > data.len() {
            return Err("fat header extends past the end of the file".into());
        }
        let _ = writeln!(out, "universal: {} architectures", count);
        let mut arm64 = None;
        for i in 0..count {
            let base = 8 + i * 20;
            let cputype = u32_be(data, base)?;
            let cpusubtype = u32_be(data, base + 4)? & 0x00ff_ffff;
            let offset = u32_be(data, base + 8)? as usize;
            let size = u32_be(data, base + 12)? as usize;
            if offset.checked_add(size).map_or(true, |e| e > data.len()) {
                return Err(format!("slice {} extends past the end of the file", i));
            }
            let _ = writeln!(out, "arch {}: cpu={} cpusubtype={} offset={} size={}", i, cpu_name(cputype), cpusubtype, offset, size);
            if cputype == CPU_ARM64 && arm64.is_none() {
                arm64 = Some((i, offset, size));
            }
        }
        let (index, offset, size) = arm64.ok_or("no arm64 slice in this universal file")?;
        let _ = writeln!(out, "slice: {}", index);
        return thin(&data[offset..offset + size], out);
    }
    thin(data, out)
}

fn main() {
    let path = match std::env::args().nth(1) {
        Some(p) => p,
        None => {
            eprintln!("error: usage: macho <file>");
            exit(1);
        }
    };
    let data = match std::fs::read(&path) {
        Ok(d) => d,
        Err(e) => {
            eprintln!("error: cannot read {}: {}", path, e);
            exit(1);
        }
    };
    let mut out = String::new();
    let result = inspect(&data, &mut out);
    print!("{}", out);
    if let Err(message) = result {
        eprintln!("error: {}", message);
        exit(1);
    }
}
