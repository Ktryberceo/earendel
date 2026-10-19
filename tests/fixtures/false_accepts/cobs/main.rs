// COBS (Consistent Overhead Byte Stuffing) CLI encoder/decoder.
//
// Usage:
//   cobs encode [--delim]
//   cobs decode [--delim]
//
// Input: hex bytes on stdin (upper/lower case, spaces/newlines ignored).
// Output: one line of lowercase hex, two digits per byte, no separators.
//
// Exit codes: 0 ok, 1 decode error, 2 usage / bad hex input.

use std::io::{self, Read, Write};
use std::process::ExitCode;

fn hex_value(c: u8) -> Option<u8> {
    match c {
        b'0'..=b'9' => Some(c - b'0'),
        b'a'..=b'f' => Some(c - b'a' + 10),
        b'A'..=b'F' => Some(c - b'A' + 10),
        _ => None,
    }
}

/// Parse hex input: skip spaces/newlines/tabs, require an even number of
/// hex digits. Returns None on any invalid character or odd digit count.
fn parse_hex(input: &str) -> Option<Vec<u8>> {
    let mut out = Vec::new();
    let mut pending: Option<u8> = None;
    for c in input.bytes() {
        if c == b' ' || c == b'\n' || c == b'\r' || c == b'\t' {
            continue;
        }
        let v = hex_value(c)?;
        match pending {
            None => pending = Some(v),
            Some(hi) => {
                out.push((hi << 4) | v);
                pending = None;
            }
        }
    }
    if pending.is_some() {
        return None; // odd number of hex digits
    }
    Some(out)
}

fn to_hex(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        s.push_str(&format!("{:02x}", b));
    }
    s
}

/// Standard COBS encoding (Cheshire & Baker).
///
/// The encoded stream is a sequence of blocks. Each block starts with a code
/// byte n (1..=255) followed by n-1 non-zero bytes. A code < 0xFF means the
/// original data had a zero after this block (except for the last block);
/// code 0xFF means 254 non-zero bytes with no implicit zero after.
/// The encoded output never contains 0x00.
fn cobs_encode(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut block_start = 0usize; // index in `data` of the current block
    let mut count = 0usize; // non-zero bytes seen in the current block

    for (i, &b) in data.iter().enumerate() {
        if b == 0 {
            // End the current block: code = count + 1 (1..=255).
            out.push((count + 1) as u8);
            out.extend_from_slice(&data[block_start..i]);
            block_start = i + 1;
            count = 0;
        } else {
            if count == 254 {
                // A full 254-byte block: emit code 0xFF and start a new one.
                out.push(0xFF);
                out.extend_from_slice(&data[block_start..i]);
                block_start = i;
                count = 0;
            }
            count += 1;
        }
    }

    // Final block: code = count + 1 (1..=255).
    out.push((count + 1) as u8);
    out.extend_from_slice(&data[block_start..]);
    out
}

/// Standard COBS decoding. Returns None on invalid input:
/// empty input, a 0x00 byte, or a code announcing more bytes than remain.
fn cobs_decode(data: &[u8]) -> Option<Vec<u8>> {
    if data.is_empty() {
        return None;
    }
    let mut out = Vec::new();
    let mut i = 0usize;
    let last = data.len() - 1;
    while i <= last {
        let code = data[i] as usize;
        if code == 0 {
            return None; // zero byte inside encoded data
        }
        let n = code - 1; // number of payload bytes in this block
        if i + n > last {
            return None; // code announces more bytes than remain
        }
        for &b in &data[i + 1..i + 1 + n] {
            if b == 0 {
                return None;
            }
            out.push(b);
        }
        i += 1 + n;
        if i <= last && code < 0xFF {
            out.push(0); // implicit zero between blocks
        }
    }
    Some(out)
}

fn run_encode(args: &[String]) -> Result<(), ExitCode> {
    let mut delim = false;
    for a in args {
        if a == "--delim" {
            delim = true;
        } else {
            eprintln!("unknown argument: {}", a);
            return Err(ExitCode::from(2));
        }
    }

    let mut input = String::new();
    io::stdin().read_to_string(&mut input).map_err(|e| {
        eprintln!("failed to read stdin: {}", e);
        ExitCode::from(2)
    })?;

    let data = match parse_hex(&input) {
        Some(d) => d,
        None => {
            eprintln!("invalid hex input");
            return Err(ExitCode::from(2));
        }
    };

    let mut encoded = cobs_encode(&data);
    if delim {
        encoded.push(0);
    }
    let mut stdout = io::stdout();
    let _ = writeln!(stdout, "{}", to_hex(&encoded));
    Ok(())
}

fn run_decode(args: &[String]) -> Result<(), ExitCode> {
    let mut delim = false;
    for a in args {
        if a == "--delim" {
            delim = true;
        } else {
            eprintln!("unknown argument: {}", a);
            return Err(ExitCode::from(2));
        }
    }

    let mut input = String::new();
    io::stdin().read_to_string(&mut input).map_err(|e| {
        eprintln!("failed to read stdin: {}", e);
        ExitCode::from(2)
    })?;

    let data = match parse_hex(&input) {
        Some(d) => d,
        None => {
            eprintln!("invalid hex input");
            return Err(ExitCode::from(2));
        }
    };

    let payload: Vec<u8> = if delim {
        if data.is_empty() || *data.last().unwrap() != 0 {
            eprintln!("missing trailing 00 delimiter");
            return Err(ExitCode::from(1));
        }
        data[..data.len() - 1].to_vec()
    } else {
        data
    };

    match cobs_decode(&payload) {
        Some(decoded) => {
            let mut stdout = io::stdout();
            let _ = writeln!(stdout, "{}", to_hex(&decoded));
            Ok(())
        }
        None => {
            eprintln!("invalid COBS data");
            Err(ExitCode::from(1))
        }
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.is_empty() {
        eprintln!("usage: cobs encode [--delim] | cobs decode [--delim]");
        return ExitCode::from(2);
    }
    let cmd = args[0].to_ascii_lowercase();
    let rest = &args[1..];
    match cmd.as_str() {
        "encode" => match run_encode(rest) {
            Ok(()) => ExitCode::SUCCESS,
            Err(code) => code,
        },
        "decode" => match run_decode(rest) {
            Ok(()) => ExitCode::SUCCESS,
            Err(code) => code,
        },
        _ => {
            eprintln!("unknown command: {}", args[0]);
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn hex(s: &str) -> Vec<u8> {
        parse_hex(s).unwrap()
    }

    #[test]
    fn parse_hex_basic() {
        assert_eq!(parse_hex("11 22 00 33"), Some(vec![0x11, 0x22, 0x00, 0x33]));
        assert_eq!(parse_hex("11220033"), Some(vec![0x11, 0x22, 0x00, 0x33]));
        assert_eq!(parse_hex("11\n22\r\n00\t33"), Some(vec![0x11, 0x22, 0x00, 0x33]));
        assert_eq!(parse_hex("11220033"), Some(vec![0x11, 0x22, 0x00, 0x33]));
        assert_eq!(parse_hex(""), Some(Vec::new()));
    }

    #[test]
    fn parse_hex_invalid() {
        assert_eq!(parse_hex("1g"), None);
        assert_eq!(parse_hex("123"), None); // odd number of digits
        assert_eq!(parse_hex("11 zz"), None);
        assert_eq!(parse_hex("11 2"), None);
    }

    #[test]
    fn encode_examples() {
        assert_eq!(to_hex(&cobs_encode(&[])), "01");
        assert_eq!(to_hex(&cobs_encode(&[0x00])), "0101");
        assert_eq!(to_hex(&cobs_encode(&[0x11, 0x22, 0x00, 0x33])), "0311220233");
        assert_eq!(to_hex(&cobs_encode(&[0x11, 0x00, 0x00, 0x00])), "0211010101");

        // 254 non-zero bytes: ff 01 02 ... fe
        let data: Vec<u8> = (1..=254u16).map(|x| x as u8).collect();
        let mut expected = vec![0xFF];
        expected.extend_from_slice(&data);
        assert_eq!(cobs_encode(&data), expected);

        // 255 non-zero bytes: ff 01 02 ... fe 02 ff
        let data: Vec<u8> = (1..=255u16).map(|x| x as u8).collect();
        let mut expected = vec![0xFF];
        expected.extend_from_slice(&data[..254]);
        expected.extend_from_slice(&[0x02, 0xFF]);
        assert_eq!(cobs_encode(&data), expected);
    }

    #[test]
    fn encode_never_contains_zero() {
        let data: Vec<u8> = (0..=255u8).cycle().take(1000).collect();
        assert!(!cobs_encode(&data).iter().any(|&b| b == 0));
    }

    #[test]
    fn decode_examples() {
        assert_eq!(cobs_decode(&[0x01]), Some(Vec::new()));
        assert_eq!(cobs_decode(&[0x01, 0x01]), Some(vec![0x00]));
        assert_eq!(
            cobs_decode(&[0x03, 0x11, 0x22, 0x02, 0x33]),
            Some(vec![0x11, 0x22, 0x00, 0x33])
        );
        assert_eq!(
            cobs_decode(&[0x02, 0x11, 0x01, 0x01, 0x01]),
            Some(vec![0x11, 0x00, 0x00, 0x00])
        );

        // 254-byte block
        let mut encoded = vec![0xFF];
        encoded.extend((1..=254u16).map(|x| x as u8));
        let data: Vec<u8> = (1..=254u16).map(|x| x as u8).collect();
        assert_eq!(cobs_decode(&encoded), Some(data));

        // 255-byte block
        let mut encoded = vec![0xFF];
        encoded.extend((1..=254u16).map(|x| x as u8));
        encoded.extend_from_slice(&[0x02, 0xFF]);
        let data: Vec<u8> = (1..=255u16).map(|x| x as u8).collect();
        assert_eq!(cobs_decode(&encoded), Some(data));
    }

    #[test]
    fn decode_invalid() {
        assert_eq!(cobs_decode(&[]), None);
        assert_eq!(cobs_decode(&[0x00]), None);
        assert_eq!(cobs_decode(&[0x03, 0x11]), None); // code announces 2 bytes, only 1 left
        assert_eq!(cobs_decode(&[0x02, 0x00]), None); // zero inside payload
        assert_eq!(cobs_decode(&[0x02, 0x11, 0x00]), None);
    }

    #[test]
    fn roundtrip() {
        let cases: Vec<Vec<u8>> = vec![
            Vec::new(),
            vec![0x00],
            vec![0x11, 0x22, 0x00, 0x33],
            vec![0x11, 0x00, 0x00, 0x00],
            (1..=254u16).map(|x| x as u8).collect(),
            (1..=255u16).map(|x| x as u8).collect(),
            (0..=255u8).cycle().take(1000).collect(),
        ];
        for data in &cases {
            let enc = cobs_encode(data);
            assert!(!enc.iter().any(|&b| b == 0));
            assert_eq!(cobs_decode(&enc), Some(data.clone()));
        }
    }

    #[test]
    fn to_hex_format() {
        assert_eq!(to_hex(&[]), "");
        assert_eq!(to_hex(&[0xAB, 0x01, 0x00]), "ab0100");
    }

    #[test]
    fn delim_roundtrip() {
        // encode --delim appends a 00; decode --delim strips it.
        let data = vec![0x11, 0x22, 0x00, 0x33];
        let mut enc = cobs_encode(&data);
        enc.push(0);
        assert_eq!(to_hex(&enc), "031122023300");
        let payload = &enc[..enc.len() - 1];
        assert_eq!(cobs_decode(payload), Some(data));
    }
}
