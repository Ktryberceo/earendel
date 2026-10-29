//! `base64.b64decode(text, validate=True)` as CPython 3.12.14 runs it: the text must be ASCII,
//! then `binascii.a2b_base64(s, strict_mode=True)` (messages as binascii words them).

pub fn b64decode_validate(text: &str) -> Result<Vec<u8>, String> {
    if !text.is_ascii() {
        return Err("string argument should contain only ASCII characters".into());
    }
    let bytes = text.as_bytes();
    if bytes.first() == Some(&b'=') {
        return Err("Leading padding not allowed".into());
    }
    let value = |b: u8| -> Option<u32> {
        match b {
            b'A'..=b'Z' => Some((b - b'A') as u32),
            b'a'..=b'z' => Some((b - b'a' + 26) as u32),
            b'0'..=b'9' => Some((b - b'0' + 52) as u32),
            b'+' => Some(62),
            b'/' => Some(63),
            _ => None,
        }
    };
    let mut out = Vec::with_capacity(bytes.len() / 4 * 3);
    let (mut quad, mut left, mut pads, mut padding_started) = (0usize, 0u32, 0usize, false);
    for (i, &b) in bytes.iter().enumerate() {
        if b == b'=' {
            padding_started = true;
            if quad == 0 {
                return Err("Excess padding not allowed".into());
            }
            pads += 1;
            if quad >= 2 && quad + pads >= 4 {
                if i + 1 < bytes.len() {
                    return Err("Excess data after padding".into());
                }
                return Ok(out);
            }
            continue;
        }
        let Some(v) = value(b) else { return Err("Only base64 data is allowed".into()) };
        if padding_started {
            return Err("Discontinuous padding not allowed".into());
        }
        pads = 0;
        match quad {
            0 => {
                quad = 1;
                left = v;
            }
            1 => {
                quad = 2;
                out.push(((left << 2) | (v >> 4)) as u8);
                left = v & 0x0f;
            }
            2 => {
                quad = 3;
                out.push(((left << 4) | (v >> 2)) as u8);
                left = v & 0x03;
            }
            _ => {
                quad = 0;
                out.push(((left << 6) | v) as u8);
                left = 0;
            }
        }
    }
    match quad {
        0 => Ok(out),
        1 => Err(format!(
            "Invalid base64-encoded string: number of data characters ({}) cannot be 1 more than a multiple of 4",
            out.len() / 3 * 4 + 1
        )),
        _ => Err("Incorrect padding".into()),
    }
}

/// Standard base64 with padding (the bridge's byte transport).
pub fn b64encode(data: &[u8]) -> String {
    const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let n = (chunk[0] as u32) << 16 | (*chunk.get(1).unwrap_or(&0) as u32) << 8 | *chunk.get(2).unwrap_or(&0) as u32;
        for i in 0..4 {
            if i <= chunk.len() {
                out.push(ALPHABET[(n >> (18 - 6 * i) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chat_base64_matches_binascii() {
        assert_eq!(b64decode_validate("iVBORw0KGgo=").unwrap(), b"\x89PNG\r\n\x1a\n");
        assert_eq!(b64decode_validate("abc=").unwrap(), vec![0x69, 0xb7]);
        assert_eq!(b64decode_validate("abc==").unwrap_err(), "Excess data after padding");
        assert!(b64decode_validate("ab=").is_err());
        assert!(b64decode_validate("a").is_err());
        assert!(b64decode_validate("a b").is_err());
        assert_eq!(b64decode_validate("").unwrap(), b"");
        assert_eq!(b64decode_validate("=").unwrap_err(), "Leading padding not allowed");
        assert_eq!(b64encode(b"\x89PNG\r\n\x1a\n"), "iVBORw0KGgo=");
        assert_eq!(b64encode(b"ab"), "YWI=");
    }
}
