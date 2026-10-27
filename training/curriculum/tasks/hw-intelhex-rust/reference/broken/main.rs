// DEFECT: extended segment address (type 02) is shifted by 16 like a linear address instead of multiplied by 16
//! Intel HEX to binary image.
//!
//! Usage: app <input.hex> <output.bin>
//! Supports record types 00, 01, 02, 04 (03 and 05 are ignored). The image spans the lowest to the
//! highest data address; gaps are filled with 0xFF, like erased flash.

use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::process;

#[derive(Debug, PartialEq)]
struct Record {
    kind: u8,
    offset: u16,
    data: Vec<u8>,
}

#[derive(Debug, PartialEq)]
enum ParseError {
    Malformed(&'static str),
    Checksum,
}

fn hex_bytes(text: &str) -> Option<Vec<u8>> {
    if text.len() % 2 != 0 || !text.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    (0..text.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&text[i..i + 2], 16).ok())
        .collect()
}

fn parse_record(line: &str) -> Result<Record, ParseError> {
    let body = line.strip_prefix(':').ok_or(ParseError::Malformed("missing ':'"))?;
    let bytes = hex_bytes(body).ok_or(ParseError::Malformed("not an even number of hex digits"))?;
    if bytes.len() < 5 {
        return Err(ParseError::Malformed("record too short"));
    }
    let count = bytes[0] as usize;
    if bytes.len() != count + 5 {
        return Err(ParseError::Malformed("byte count does not match the data"));
    }
    let sum = bytes.iter().fold(0u8, |acc, b| acc.wrapping_add(*b));
    if sum != 0 {
        return Err(ParseError::Checksum);
    }
    let kind = bytes[3];
    let data = bytes[4..4 + count].to_vec();
    match kind {
        0 | 1 | 3 | 5 => {}
        2 | 4 if count == 2 => {}
        2 | 4 => return Err(ParseError::Malformed("address record must have 2 data bytes")),
        _ => return Err(ParseError::Malformed("unknown record type")),
    }
    if kind == 1 && count != 0 {
        return Err(ParseError::Malformed("end-of-file record with data"));
    }
    Ok(Record { kind, offset: u16::from_be_bytes([bytes[1], bytes[2]]), data })
}

/// Parses the whole file into address -> byte. Errors carry the full message.
fn load(text: &str) -> Result<BTreeMap<u64, u8>, String> {
    let mut memory = BTreeMap::new();
    let mut base: u64 = 0;
    let mut ended = false;
    for (index, raw) in text.lines().enumerate() {
        let number = index + 1;
        let line = raw.trim();
        if line.is_empty() {
            continue;
        }
        let record = parse_record(line).map_err(|error| match error {
            ParseError::Checksum => format!("line {number}: bad checksum"),
            ParseError::Malformed(why) => format!("line {number}: malformed record ({why})"),
        })?;
        match record.kind {
            0 => {
                for (i, byte) in record.data.iter().enumerate() {
                    let address = base + record.offset as u64 + i as u64;
                    if memory.insert(address, *byte).is_some() {
                        return Err(format!("line {number}: overlapping data at address 0x{address:08X}"));
                    }
                }
            }
            1 => {
                ended = true;
                break;
            }
            2 => base = (u16::from_be_bytes([record.data[0], record.data[1]]) as u64) << 16,
            4 => base = (u16::from_be_bytes([record.data[0], record.data[1]]) as u64) << 16,
            _ => {}
        }
    }
    if !ended {
        return Err("missing end-of-file record".to_string());
    }
    Ok(memory)
}

fn image(memory: &BTreeMap<u64, u8>) -> (u64, Vec<u8>) {
    let (Some((&low, _)), Some((&high, _))) = (memory.first_key_value(), memory.last_key_value()) else {
        return (0, Vec::new());
    };
    let mut out = vec![0xFFu8; (high - low + 1) as usize];
    for (address, byte) in memory {
        out[(address - low) as usize] = *byte;
    }
    (low, out)
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: app <input.hex> <output.bin>");
        process::exit(2);
    }
    let text = match fs::read(&args[1]) {
        Ok(bytes) => String::from_utf8_lossy(&bytes).into_owned(),
        Err(error) => {
            eprintln!("app: cannot read {}: {error}", args[1]);
            process::exit(1);
        }
    };
    let memory = match load(&text) {
        Ok(memory) => memory,
        Err(message) => {
            eprintln!("app: {message}");
            process::exit(1);
        }
    };
    let (start, bytes) = image(&memory);
    if let Err(error) = fs::write(&args[2], &bytes) {
        eprintln!("app: cannot write {}: {error}", args[2]);
        process::exit(1);
    }
    println!("start 0x{start:08X} size {}", bytes.len());
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_a_data_record() {
        let record = parse_record(":0400000001020304F2").unwrap();
        assert_eq!(record, Record { kind: 0, offset: 0, data: vec![1, 2, 3, 4] });
    }

    #[test]
    fn rejects_bad_checksum_with_line_number() {
        assert_eq!(parse_record(":0400000001020304F3"), Err(ParseError::Checksum));
        let error = load(":0400000001020304F2\n:0400040001020304EF\n:00000001FF\n").unwrap_err();
        assert_eq!(error, "line 2: bad checksum");
    }

    #[test]
    fn rejects_malformed_lines() {
        assert!(matches!(parse_record("0400000001020304F2"), Err(ParseError::Malformed(_))));
        assert!(matches!(parse_record(":040000000102030F2"), Err(ParseError::Malformed(_))));
        assert!(matches!(parse_record(":0500000001020304F1"), Err(ParseError::Malformed(_))));
        assert!(matches!(parse_record(":00000006FA"), Err(ParseError::Malformed(_))));
    }

    #[test]
    fn example_from_the_request() {
        let memory = load(":0400000001020304F2\n:02000600AABB93\n:00000001FF\n").unwrap();
        assert_eq!(image(&memory), (0, vec![1, 2, 3, 4, 0xFF, 0xFF, 0xAA, 0xBB]));
    }

    #[test]
    fn extended_linear_and_segment_addresses() {
        let linear = load(":020000040800F2\n:01001000559A\n:00000001FF\n").unwrap();
        assert_eq!(image(&linear), (0x0800_0010, vec![0x55]));
        let segment = load(":020000021000EC\n:01001000559A\n:00000001FF\n").unwrap();
        assert_eq!(image(&segment), (0x0001_0010, vec![0x55]));
    }

    #[test]
    fn overlap_and_missing_eof_are_errors() {
        let overlap = load(":0400000001020304F2\n:0100020003FA\n:00000001FF\n");
        assert!(overlap.unwrap_err().contains("overlapping"));
        assert_eq!(load(":0400000001020304F2\n").unwrap_err(), "missing end-of-file record");
    }

    #[test]
    fn no_data_gives_empty_image() {
        assert_eq!(image(&load(":00000001FF\n").unwrap()), (0, Vec::new()));
    }
}
