use std::env;
use std::process::exit;

const EXIT_OK: i32 = 0;
const EXIT_USAGE: i32 = 2;
const EXIT_CRC: i32 = 3;
const EXIT_EXCEPTION: i32 = 4;

fn crc16_modbus(data: &[u8]) -> u16 {
    let mut crc: u16 = 0xFFFF;
    for &b in data {
        crc ^= b as u16;
        for _ in 0..8 {
            if crc & 1 != 0 {
                crc = (crc >> 1) ^ 0xA001;
            } else {
                crc >>= 1;
            }
        }
    }
    crc
}

fn hex_bytes(bytes: &[u8]) -> String {
    let mut s = String::new();
    for (i, b) in bytes.iter().enumerate() {
        if i > 0 {
            s.push(' ');
        }
        s.push_str(&format!("{:02X}", b));
    }
    s
}

fn u16_field(v: u16) -> [u8; 2] {
    [(v >> 8) as u8, v as u8]
}

fn build(slave: u8, function: u8, payload: &[u8]) -> String {
    let mut frame = Vec::with_capacity(2 + payload.len() + 2);
    frame.push(slave);
    frame.push(function);
    frame.extend_from_slice(payload);
    let crc = crc16_modbus(&frame);
    frame.push(crc as u8);
    frame.push((crc >> 8) as u8);
    hex_bytes(&frame)
}

fn parse_u16(s: &str) -> Option<u16> {
    let v: u16 = s.parse().ok()?;
    Some(v)
}

fn cmd_build(args: &[String]) -> i32 {
    if args.len() < 4 {
        eprintln!("usage: modbus build <slave> <command> <address> <count|value>...");
        return EXIT_USAGE;
    }
    let slave: u8 = match args[1].parse() {
        Ok(v) if (1..=247).contains(&v) => v,
        _ => {
            eprintln!("error: slave must be a number between 1 and 247");
            return EXIT_USAGE;
        }
    };
    let cmd = args[2].as_str();
    let rest = &args[3..];
    match cmd {
        "read-holding" => {
            if rest.len() != 2 {
                eprintln!("error: read-holding needs exactly <address> <count>");
                return EXIT_USAGE;
            }
            let addr = match parse_u16(&rest[0]) {
                Some(v) => v,
                None => {
                    eprintln!("error: address must be a number between 0 and 65535");
                    return EXIT_USAGE;
                }
            };
            let count = match rest[1].parse::<u16>() {
                Ok(v) if (1..=125).contains(&v) => v,
                _ => {
                    eprintln!("error: count must be between 1 and 125");
                    return EXIT_USAGE;
                }
            };
            if addr as u32 + count as u32 > 65536 {
                eprintln!("error: addressed range goes past register 65535");
                return EXIT_USAGE;
            }
            let payload = [u16_field(addr), u16_field(count)].concat();
            println!("{}", build(slave, 0x03, &payload));
            EXIT_OK
        }
        "read-coils" => {
            if rest.len() != 2 {
                eprintln!("error: read-coils needs exactly <address> <count>");
                return EXIT_USAGE;
            }
            let addr = match parse_u16(&rest[0]) {
                Some(v) => v,
                None => {
                    eprintln!("error: address must be a number between 0 and 65535");
                    return EXIT_USAGE;
                }
            };
            let count = match rest[1].parse::<u16>() {
                Ok(v) if (1..=2000).contains(&v) => v,
                _ => {
                    eprintln!("error: count must be between 1 and 2000");
                    return EXIT_USAGE;
                }
            };
            if addr as u32 + count as u32 > 65536 {
                eprintln!("error: addressed range goes past register 65535");
                return EXIT_USAGE;
            }
            let payload = [u16_field(addr), u16_field(count)].concat();
            println!("{}", build(slave, 0x01, &payload));
            EXIT_OK
        }
        "write-register" => {
            if rest.len() != 2 {
                eprintln!("error: write-register needs exactly <address> <value>");
                return EXIT_USAGE;
            }
            let addr = match parse_u16(&rest[0]) {
                Some(v) => v,
                None => {
                    eprintln!("error: address must be a number between 0 and 65535");
                    return EXIT_USAGE;
                }
            };
            let value = match parse_u16(&rest[1]) {
                Some(v) => v,
                None => {
                    eprintln!("error: value must be a number between 0 and 65535");
                    return EXIT_USAGE;
                }
            };
            let payload = [u16_field(addr), u16_field(value)].concat();
            println!("{}", build(slave, 0x06, &payload));
            EXIT_OK
        }
        "write-registers" => {
            if rest.len() < 2 || rest.len() > 124 {
                eprintln!("error: write-registers needs 1 to 123 values after <address>");
                return EXIT_USAGE;
            }
            let addr = match parse_u16(&rest[0]) {
                Some(v) => v,
                None => {
                    eprintln!("error: address must be a number between 0 and 65535");
                    return EXIT_USAGE;
                }
            };
            let values: Vec<u16> = match rest[1..].iter().map(|s| s.parse::<u16>()).collect() {
                Ok(v) => v,
                Err(_) => {
                    eprintln!("error: values must be numbers between 0 and 65535");
                    return EXIT_USAGE;
                }
            };
            if addr as u32 + values.len() as u32 > 65536 {
                eprintln!("error: addressed range goes past register 65535");
                return EXIT_USAGE;
            }
            let mut payload = Vec::new();
            payload.extend_from_slice(&u16_field(addr));
            payload.extend_from_slice(&u16_field(values.len() as u16));
            payload.push(values.len() as u8 * 2);
            for v in &values {
                payload.extend_from_slice(&u16_field(*v));
            }
            println!("{}", build(slave, 0x10, &payload));
            EXIT_OK
        }
        _ => {
            eprintln!("error: unknown command '{}'", cmd);
            EXIT_USAGE
        }
    }
}

fn parse_hex(s: &str) -> Option<Vec<u8>> {
    let cleaned: String = s.chars().filter(|c| !c.is_whitespace()).collect();
    if cleaned.is_empty() || cleaned.len() % 2 != 0 {
        return None;
    }
    let mut out = Vec::with_capacity(cleaned.len() / 2);
    for i in (0..cleaned.len()).step_by(2) {
        let byte = u8::from_str_radix(&cleaned[i..i + 2], 16).ok()?;
        out.push(byte);
    }
    Some(out)
}

fn exception_name(code: u8) -> &'static str {
    match code {
        1 => "ILLEGAL FUNCTION",
        2 => "ILLEGAL DATA ADDRESS",
        3 => "ILLEGAL DATA VALUE",
        4 => "SERVER DEVICE FAILURE",
        5 => "ACKNOWLEDGE",
        6 => "SERVER DEVICE BUSY",
        8 => "MEMORY PARITY ERROR",
        10 => "GATEWAY PATH UNAVAILABLE",
        11 => "GATEWAY TARGET DEVICE FAILED TO RESPOND",
        _ => "UNKNOWN",
    }
}

fn cmd_parse(args: &[String]) -> i32 {
    if args.len() != 1 {
        eprintln!("usage: modbus parse \"<hex>\"");
        return EXIT_USAGE;
    }
    let frame = match parse_hex(&args[0]) {
        Some(f) => f,
        None => {
            eprintln!("error: invalid hex");
            return EXIT_USAGE;
        }
    };
    if frame.len() < 4 {
        eprintln!("error: frame must be at least 4 bytes");
        return EXIT_USAGE;
    }
    let crc = crc16_modbus(&frame[..frame.len() - 2]);
    let got = (frame[frame.len() - 2] as u16) | ((frame[frame.len() - 1] as u16) << 8);
    if crc != got {
        eprintln!("error: CRC mismatch (computed {:04X}, got {:04X})", crc, got);
        return EXIT_CRC;
    }
    let slave = frame[0];
    let function = frame[1];
    if function & 0x80 != 0 {
        if frame.len() != 5 {
            eprintln!("error: exception response must be 5 bytes");
            return EXIT_USAGE;
        }
        let code = frame[2];
        println!(
            "exception (function | 0x80, 5 bytes):  slave={} function={} exception={} {}",
            slave,
            function & 0x7F,
            code,
            exception_name(code)
        );
        return EXIT_EXCEPTION;
    }
    match function {
        0x03 => {
            if frame.len() < 5 || (frame.len() - 5) % 2 != 0 {
                eprintln!("error: invalid 0x03 response length");
                return EXIT_USAGE;
            }
            let byte_count = frame[2] as usize;
            if byte_count == 0 || byte_count != frame.len() - 5 {
                eprintln!("error: byte count does not match frame length");
                return EXIT_USAGE;
            }
            let mut regs = Vec::new();
            for i in 0..byte_count / 2 {
                let v = (frame[3 + 2 * i] as u16) | ((frame[4 + 2 * i] as u16) << 8);
                regs.push(v);
            }
            let list = regs
                .iter()
                .map(|v| v.to_string())
                .collect::<Vec<_>>()
                .join(",");
            println!(
                "read holding (0x03):      slave={} function=3 registers={}",
                slave, list
            );
            EXIT_OK
        }
        0x01 => {
            if frame.len() < 5 {
                eprintln!("error: invalid 0x01 response length");
                return EXIT_USAGE;
            }
            let byte_count = frame[2] as usize;
            if byte_count == 0 || byte_count != frame.len() - 5 {
                eprintln!("error: byte count does not match frame length");
                return EXIT_USAGE;
            }
            let mut coils = Vec::new();
            for i in 0..byte_count {
                let b = frame[3 + i];
                for bit in 0..8 {
                    coils.push((b >> bit) & 1);
                }
            }
            let list = coils
                .iter()
                .map(|v| v.to_string())
                .collect::<Vec<_>>()
                .join(",");
            println!(
                "read coils (0x01):        slave={} function=1 coils={}",
                slave, list
            );
            EXIT_OK
        }
        0x06 => {
            if frame.len() != 8 {
                eprintln!("error: 0x06 response must be 8 bytes");
                return EXIT_USAGE;
            }
            let addr = (frame[2] as u16) | ((frame[3] as u16) << 8);
            let value = (frame[4] as u16) | ((frame[5] as u16) << 8);
            println!(
                "write register (0x06):    slave={} function=6 address={} value={}",
                slave, addr, value
            );
            EXIT_OK
        }
        0x10 => {
            if frame.len() != 8 {
                eprintln!("error: 0x10 response must be 8 bytes");
                return EXIT_USAGE;
            }
            let addr = (frame[2] as u16) | ((frame[3] as u16) << 8);
            let count = (frame[4] as u16) | ((frame[5] as u16) << 8);
            println!(
                "write registers (0x10):   slave={} function=16 address={} count={}",
                slave, addr, count
            );
            EXIT_OK
        }
        _ => {
            eprintln!("error: unsupported function code 0x{:02X}", function);
            EXIT_USAGE
        }
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        eprintln!("usage: modbus build <slave> <command> ... | modbus parse \"<hex>\"");
        exit(EXIT_USAGE);
    }
    let code = match args[1].as_str() {
        "build" => cmd_build(&args[2..]),
        "parse" => cmd_parse(&args[2..]),
        other => {
            eprintln!("error: unknown command '{}'", other);
            EXIT_USAGE
        }
    };
    exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn crc_known_vector() {
        // 01 03 00 00 00 0A -> C5 CD
        assert_eq!(crc16_modbus(&[0x01, 0x03, 0x00, 0x00, 0x00, 0x0A]), 0xCDC5);
    }

    #[test]
    fn build_read_holding_example() {
        let out = build(1, 0x03, &[0x00, 0x00, 0x00, 0x0A]);
        assert_eq!(out, "01 03 00 00 00 0A C5 CD");
    }

    #[test]
    fn build_write_register() {
        let out = build(17, 0x06, &[0x00, 0x64, 0x04, 0xD2]);
        // 17 06 00 64 04 D2 + crc
        let mut frame = vec![17u8, 0x06, 0x00, 0x64, 0x04, 0xD2];
        let crc = crc16_modbus(&frame);
        frame.push(crc as u8);
        frame.push((crc >> 8) as u8);
        assert_eq!(out, hex_bytes(&frame));
    }

    #[test]
    fn build_write_registers_payload() {
        let mut payload = Vec::new();
        payload.extend_from_slice(&u16_field(100));
        payload.extend_from_slice(&u16_field(3));
        payload.push(6);
        for v in [1u16, 2, 3] {
            payload.extend_from_slice(&u16_field(v));
        }
        let out = build(1, 0x10, &payload);
        assert_eq!(out, "01 10 00 64 00 03 06 00 01 00 02 00 03 78 EA");
    }

    #[test]
    fn parse_hex_handles_case_and_spaces() {
        assert_eq!(
            parse_hex("01 03 00 00 00 0A C5 CD"),
            Some(vec![1, 3, 0, 0, 0, 10, 0xC5, 0xCD])
        );
        assert_eq!(
            parse_hex("01030000000ac5cd"),
            Some(vec![1, 3, 0, 0, 0, 10, 0xC5, 0xCD])
        );
        assert_eq!(parse_hex("zz"), None);
        assert_eq!(parse_hex("abc"), None);
    }

    #[test]
    fn exception_names() {
        assert_eq!(exception_name(1), "ILLEGAL FUNCTION");
        assert_eq!(exception_name(2), "ILLEGAL DATA ADDRESS");
        assert_eq!(exception_name(3), "ILLEGAL DATA VALUE");
        assert_eq!(exception_name(4), "SERVER DEVICE FAILURE");
        assert_eq!(exception_name(5), "ACKNOWLEDGE");
        assert_eq!(exception_name(6), "SERVER DEVICE BUSY");
        assert_eq!(exception_name(8), "MEMORY PARITY ERROR");
        assert_eq!(exception_name(10), "GATEWAY PATH UNAVAILABLE");
        assert_eq!(exception_name(11), "GATEWAY TARGET DEVICE FAILED TO RESPOND");
        assert_eq!(exception_name(7), "UNKNOWN");
        assert_eq!(exception_name(99), "UNKNOWN");
    }

    #[test]
    fn u16_field_big_endian() {
        assert_eq!(u16_field(0x1234), [0x12, 0x34]);
        assert_eq!(u16_field(0), [0, 0]);
        assert_eq!(u16_field(0xFFFF), [0xFF, 0xFF]);
    }
}
