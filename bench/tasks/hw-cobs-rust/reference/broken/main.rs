// Deliberately broken: the decoder appends an implicit zero after a 0xFF block too.
// COBS encoder/decoder (command-line): hex on stdin, hex on stdout.
use std::env;
use std::io::{self, Read, Write};
use std::process::exit;

fn encode(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + data.len() / 254 + 2);
    let mut code_at = 0;
    out.push(0);
    let mut code: u8 = 1;
    // True right after a block was closed because it reached 254 non-zero bytes.
    let mut after_full_block = false;
    for &byte in data {
        if byte == 0 {
            out[code_at] = code;
            code_at = out.len();
            out.push(0);
            code = 1;
            after_full_block = false;
        } else {
            out.push(byte);
            code += 1;
            after_full_block = false;
            if code == 0xFF {
                out[code_at] = code;
                code_at = out.len();
                out.push(0);
                code = 1;
                after_full_block = true;
            }
        }
    }
    if after_full_block {
        out.pop(); // data ended exactly after a 0xFF block: no empty block follows
    } else {
        out[code_at] = code;
    }
    out
}

fn decode(data: &[u8]) -> Result<Vec<u8>, String> {
    if data.is_empty() {
        return Err("empty input".into());
    }
    let mut out = Vec::with_capacity(data.len());
    let mut i = 0;
    while i < data.len() {
        let code = data[i] as usize;
        if code == 0 {
            return Err(format!("zero byte inside the encoded data at offset {}", i));
        }
        let end = i + code;
        if end > data.len() {
            return Err(format!("code 0x{:02x} at offset {} runs past the end of the data", code, i));
        }
        for (offset, &byte) in data[i + 1..end].iter().enumerate() {
            if byte == 0 {
                return Err(format!("zero byte inside the encoded data at offset {}", i + 1 + offset));
            }
            out.push(byte);
        }
        i = end;
        if i < data.len() {
            out.push(0);
        }
    }
    Ok(out)
}

fn parse_hex(text: &str) -> Result<Vec<u8>, String> {
    let digits: Vec<u8> = text.bytes().filter(|b| !b.is_ascii_whitespace()).collect();
    if digits.len() % 2 != 0 {
        return Err("odd number of hex digits".into());
    }
    digits
        .chunks(2)
        .map(|pair| {
            let s = std::str::from_utf8(pair).map_err(|_| "invalid hex".to_string())?;
            u8::from_str_radix(s, 16).map_err(|_| format!("invalid hex byte {:?}", s))
        })
        .collect()
}

fn die(message: &str, code: i32) -> ! {
    eprintln!("cobs: {}", message);
    exit(code)
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let (mode, delim) = match args.iter().map(String::as_str).collect::<Vec<_>>().as_slice() {
        [mode] => (mode.to_string(), false),
        [mode, "--delim"] => (mode.to_string(), true),
        _ => die("usage: cobs encode|decode [--delim]", 2),
    };
    let mut text = String::new();
    if io::stdin().read_to_string(&mut text).is_err() {
        die("stdin is not text", 2);
    }
    let input = parse_hex(&text).unwrap_or_else(|e| die(&e, 2));
    let output = match mode.as_str() {
        "encode" => {
            let mut out = encode(&input);
            if delim {
                out.push(0);
            }
            out
        }
        "decode" => {
            let body = if delim {
                match input.split_last() {
                    Some((0, rest)) => rest,
                    _ => die("missing 00 delimiter at the end", 1),
                }
            } else {
                &input[..]
            };
            decode(body).unwrap_or_else(|e| die(&e, 1))
        }
        _ => die("usage: cobs encode|decode [--delim]", 2),
    };
    let mut line = String::with_capacity(output.len() * 2 + 1);
    for byte in output {
        line.push_str(&format!("{:02x}", byte));
    }
    line.push('\n');
    io::stdout().write_all(line.as_bytes()).unwrap();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn examples() {
        assert_eq!(encode(&[]), vec![1]);
        assert_eq!(encode(&[0]), vec![1, 1]);
        assert_eq!(encode(&[0x11, 0x22, 0, 0x33]), vec![3, 0x11, 0x22, 2, 0x33]);
        let run: Vec<u8> = (1..=254).collect();
        let mut want = vec![0xFF];
        want.extend(&run);
        assert_eq!(encode(&run), want);
        for data in [vec![], vec![0], run.clone()] {
            assert_eq!(decode(&encode(&data)).unwrap(), data);
        }
    }
}
