// Deliberately broken: no padding on a short last line (verify.py must fail it).
use std::io::{self, BufWriter, Read, Write};

fn line(out: &mut impl Write, offset: usize, chunk: &[u8]) -> io::Result<()> {
    write!(out, "{:08x}: ", offset)?;
    for i in 0..16 {
        match chunk.get(i) {
            Some(b) => write!(out, "{:02x}", b)?,
            None => {}
        }
        if i % 2 == 1 && i < chunk.len() { write!(out, " ")?; }
    }
    write!(out, " ")?;
    for &b in chunk {
        write!(out, "{}", if (0x20..=0x7e).contains(&b) { b as char } else { '.' })?;
    }
    writeln!(out)
}

fn main() -> io::Result<()> {
    let mut input = io::stdin().lock();
    let mut out = BufWriter::new(io::stdout().lock());
    let mut buffer = [0u8; 16];
    let mut offset = 0;
    loop {
        let mut filled = 0;
        while filled < 16 {
            let n = input.read(&mut buffer[filled..])?;
            if n == 0 { break; }
            filled += n;
        }
        if filled == 0 { break; }
        line(&mut out, offset, &buffer[..filled])?;
        offset += filled;
        if filled < 16 { break; }
    }
    out.flush()
}
