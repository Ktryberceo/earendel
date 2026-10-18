// Deliberately broken: coils are unpacked most significant bit first within each byte.
// Modbus RTU frame builder and response parser (command-line).
use std::env;
use std::process::exit;

fn crc16_modbus(data: &[u8]) -> u16 {
    let mut crc: u16 = 0xFFFF;
    for &byte in data {
        crc ^= byte as u16;
        for _ in 0..8 {
            crc = if crc & 1 != 0 { (crc >> 1) ^ 0xA001 } else { crc >> 1 };
        }
    }
    crc
}

fn with_crc(mut frame: Vec<u8>) -> Vec<u8> {
    let crc = crc16_modbus(&frame);
    frame.push((crc & 0xFF) as u8);
    frame.push((crc >> 8) as u8);
    frame
}

fn usage(message: &str) -> ! {
    eprintln!("error: {}", message);
    eprintln!("usage: modbus build <slave> read-holding|read-coils <address> <count>");
    eprintln!("       modbus build <slave> write-register <address> <value>");
    eprintln!("       modbus build <slave> write-registers <address> <value>...");
    eprintln!("       modbus parse \"<hex>\"");
    exit(2)
}

fn number(text: &str, what: &str, low: u32, high: u32) -> u32 {
    match text.parse::<u32>() {
        Ok(n) if n >= low && n <= high => n,
        _ => usage(&format!("{} must be a decimal number between {} and {}, got {:?}", what, low, high, text)),
    }
}

fn push16(frame: &mut Vec<u8>, value: u32) {
    frame.push((value >> 8) as u8);
    frame.push((value & 0xFF) as u8);
}

fn build(args: &[String]) -> Vec<u8> {
    if args.len() < 3 {
        usage("missing arguments");
    }
    let slave = number(&args[0], "slave", 1, 247);
    let command = args[1].as_str();
    let address = number(&args[2], "address", 0, 65535);
    let mut frame = vec![slave as u8];
    match command {
        "read-holding" | "read-coils" => {
            if args.len() != 4 {
                usage("expected <address> <count>");
            }
            let (function, max) = if command == "read-holding" { (0x03u8, 125) } else { (0x01u8, 2000) };
            let count = number(&args[3], "count", 1, max);
            if address + count - 1 > 65535 {
                usage("the addressed range goes past 65535");
            }
            frame.push(function);
            push16(&mut frame, address);
            push16(&mut frame, count);
        }
        "write-register" => {
            if args.len() != 4 {
                usage("expected <address> <value>");
            }
            let value = number(&args[3], "value", 0, 65535);
            frame.push(0x06);
            push16(&mut frame, address);
            push16(&mut frame, value);
        }
        "write-registers" => {
            let values: Vec<u32> = args[3..].iter().map(|v| number(v, "value", 0, 65535)).collect();
            if values.is_empty() || values.len() > 123 {
                usage("write-registers takes 1 to 123 values");
            }
            if address + values.len() as u32 - 1 > 65535 {
                usage("the addressed range goes past 65535");
            }
            frame.push(0x10);
            push16(&mut frame, address);
            push16(&mut frame, values.len() as u32);
            frame.push((values.len() * 2) as u8);
            for value in values {
                push16(&mut frame, value);
            }
        }
        other => usage(&format!("unknown command {:?}", other)),
    }
    with_crc(frame)
}

fn hex_bytes(text: &str) -> Result<Vec<u8>, String> {
    let digits: Vec<char> = text.chars().filter(|c| !c.is_whitespace()).collect();
    if digits.len() % 2 != 0 {
        return Err("odd number of hex digits".into());
    }
    digits
        .chunks(2)
        .map(|pair| {
            let s: String = pair.iter().collect();
            u8::from_str_radix(&s, 16).map_err(|_| format!("invalid hex byte {:?}", s))
        })
        .collect()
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

enum Parsed {
    Normal(String),
    Exception(String),
}

fn parse(frame: &[u8]) -> Result<Parsed, (i32, String)> {
    if frame.len() < 4 {
        return Err((2, "a frame has at least 4 bytes".into()));
    }
    let (body, crc) = frame.split_at(frame.len() - 2);
    let received = crc[0] as u16 | (crc[1] as u16) << 8;
    let computed = crc16_modbus(body);
    if received != computed {
        return Err((3, format!("CRC error: frame has {:04X}, computed {:04X}", received, computed)));
    }
    let slave = body[0];
    let function = body[1];
    let data = &body[2..];
    let word = |i: usize| (data[i] as u16) << 8 | data[i + 1] as u16;
    if function & 0x80 != 0 {
        if frame.len() != 5 {
            return Err((2, "an exception response has 5 bytes".into()));
        }
        let code = data[0];
        return Ok(Parsed::Exception(format!(
            "slave={} function={} exception={} {}", slave, function & 0x7F, code, exception_name(code)
        )));
    }
    match function {
        0x01 | 0x03 => {
            let count = *data.first().ok_or((2, "missing byte count".to_string()))? as usize;
            if count == 0 || data.len() != count + 1 {
                return Err((2, "byte count does not match the frame length".into()));
            }
            let payload = &data[1..];
            if function == 0x03 {
                if count % 2 != 0 {
                    return Err((2, "odd byte count in a register response".into()));
                }
                let registers: Vec<String> =
                    payload.chunks(2).map(|p| ((p[0] as u16) << 8 | p[1] as u16).to_string()).collect();
                Ok(Parsed::Normal(format!("slave={} function=3 registers={}", slave, registers.join(","))))
            } else {
                let mut coils = Vec::with_capacity(count * 8);
                for byte in payload {
                    for bit in 0..8 {
                        coils.push(((byte >> (7 - bit)) & 1).to_string());
                    }
                }
                Ok(Parsed::Normal(format!("slave={} function=1 coils={}", slave, coils.join(","))))
            }
        }
        0x06 | 0x10 => {
            if frame.len() != 8 {
                return Err((2, "a write response has 8 bytes".into()));
            }
            let field = if function == 0x06 { "value" } else { "count" };
            Ok(Parsed::Normal(format!(
                "slave={} function={} address={} {}={}", slave, function, word(0), field, word(2)
            )))
        }
        other => Err((2, format!("unsupported function code {}", other))),
    }
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("build") => {
            let frame = build(&args[1..]);
            let text: Vec<String> = frame.iter().map(|b| format!("{:02X}", b)).collect();
            println!("{}", text.join(" "));
        }
        Some("parse") => {
            if args.len() != 2 {
                usage("parse takes one hex argument");
            }
            let frame = match hex_bytes(&args[1]) {
                Ok(frame) => frame,
                Err(message) => usage(&message),
            };
            match parse(&frame) {
                Ok(Parsed::Normal(line)) => println!("{}", line),
                Ok(Parsed::Exception(line)) => {
                    println!("{}", line);
                    exit(4);
                }
                Err((code, message)) => {
                    eprintln!("{}", message);
                    exit(code);
                }
            }
        }
        _ => usage("expected build or parse"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn known_frame() {
        let frame = with_crc(vec![0x01, 0x03, 0x00, 0x00, 0x00, 0x0A]);
        assert_eq!(frame, vec![0x01, 0x03, 0x00, 0x00, 0x00, 0x0A, 0xC5, 0xCD]);
    }

    #[test]
    fn coils_lsb_first() {
        let frame = with_crc(vec![0x11, 0x01, 0x01, 0x0D]);
        match parse(&frame) {
            Ok(Parsed::Normal(line)) => assert_eq!(line, "slave=17 function=1 coils=0,0,0,0,1,1,0,1"),
            _ => panic!("not parsed"),
        }
    }
}
