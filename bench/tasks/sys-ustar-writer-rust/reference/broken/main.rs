// Deliberately broken: padding is 512 - size % 512, so empty files and sizes that are multiples of 512 get a spurious zero block.
use std::fs::{self, File};
use std::io::{self, BufWriter, Read, Write};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::process::exit;

const BLOCK: usize = 512;

fn fail(message: &str) -> ! {
    eprintln!("errore: {}", message);
    exit(1);
}

/// Writes `value` as zero-padded octal in `field`, terminated by NUL.
fn octal(field: &mut [u8], value: u64) -> Result<(), String> {
    let digits = field.len() - 1;
    let text = format!("{:0width$o}", value, width = digits);
    if text.len() > digits {
        return Err(format!("valore {} troppo grande per il campo", value));
    }
    field[..digits].copy_from_slice(text.as_bytes());
    field[digits] = 0;
    Ok(())
}

/// Splits a path into (prefix, name) as ustar requires.
fn split_path(path: &[u8]) -> Option<(&[u8], &[u8])> {
    if path.len() <= 100 {
        return Some((&[], path));
    }
    // Try the split that keeps the prefix as long as possible but within 155 bytes.
    let limit = path.len().min(156);
    for i in (0..limit).rev() {
        if path[i] == b'/' {
            let (prefix, name) = (&path[..i], &path[i + 1..]);
            if prefix.len() <= 155 && name.len() <= 100 && !name.is_empty() {
                return Some((prefix, name));
            }
        }
    }
    None
}

fn header(path: &[u8], meta: &fs::Metadata, kind: u8, size: u64) -> Result<[u8; BLOCK], String> {
    let mut h = [0u8; BLOCK];
    let (prefix, name) = split_path(path)
        .ok_or_else(|| format!("percorso troppo lungo per ustar: {}", String::from_utf8_lossy(path)))?;
    h[..name.len()].copy_from_slice(name);
    octal(&mut h[100..108], (meta.mode() & 0o7777) as u64)?;
    octal(&mut h[108..116], meta.uid() as u64)?;
    octal(&mut h[116..124], meta.gid() as u64)?;
    octal(&mut h[124..136], size)?;
    octal(&mut h[136..148], meta.mtime().max(0) as u64)?;
    h[156] = kind;
    h[257..263].copy_from_slice(b"ustar\0");
    h[263..265].copy_from_slice(b"00");
    octal(&mut h[329..337], 0)?;
    octal(&mut h[337..345], 0)?;
    h[345..345 + prefix.len()].copy_from_slice(prefix);
    h[148..156].copy_from_slice(b"        ");
    let sum: u32 = h.iter().map(|&b| b as u32).sum();
    let text = format!("{:06o}", sum);
    h[148..154].copy_from_slice(text.as_bytes());
    h[154] = 0;
    h[155] = b' ';
    Ok(h)
}

fn add_dir(out: &mut impl Write, root: &Path, dir: &Path) -> Result<(), String> {
    let mut entries: Vec<_> = fs::read_dir(dir)
        .map_err(|e| format!("{}: {}", dir.display(), e))?
        .filter_map(|e| e.ok())
        .collect();
    entries.sort_by_key(|e| e.file_name());
    for entry in entries {
        let path = entry.path();
        let meta = fs::symlink_metadata(&path).map_err(|e| format!("{}: {}", path.display(), e))?;
        let relative = path.strip_prefix(root).unwrap().as_os_str().as_bytes().to_vec();
        if meta.is_dir() {
            let mut name = relative.clone();
            name.push(b'/');
            out.write_all(&header(&name, &meta, b'5', 0)?).map_err(|e| e.to_string())?;
            add_dir(out, root, &path)?;
        } else if meta.is_file() {
            out.write_all(&header(&relative, &meta, b'0', meta.len())?).map_err(|e| e.to_string())?;
            let mut file = File::open(&path).map_err(|e| format!("{}: {}", path.display(), e))?;
            let copied = io::copy(&mut file, out).map_err(|e| e.to_string())?;
            if copied != meta.len() {
                return Err(format!("{} è cambiato durante la lettura", path.display()));
            }
            let pad = BLOCK - (copied as usize % BLOCK);
            out.write_all(&vec![0u8; pad]).map_err(|e| e.to_string())?;
        } else {
            eprintln!("avviso: salto {} (non è un file regolare né una cartella)", path.display());
        }
    }
    Ok(())
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.len() != 2 {
        fail("uso: ustar <cartella> <archivio.tar>");
    }
    let root = Path::new(&args[0]);
    if !root.is_dir() {
        fail(&format!("{} non è una cartella", root.display()));
    }
    let target = Path::new(&args[1]);
    let file = File::create(target).unwrap_or_else(|e| fail(&format!("{}: {}", target.display(), e)));
    let mut out = BufWriter::new(file);
    let result = add_dir(&mut out, root, root).and_then(|_| {
        out.write_all(&[0u8; BLOCK * 2]).map_err(|e| e.to_string())?;
        out.flush().map_err(|e| e.to_string())
    });
    if let Err(message) = result {
        drop(out);
        let _ = fs::remove_file(target);
        fail(&message);
    }
}
