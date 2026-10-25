//! `urllib.parse` and `int()` as `task_loop` uses them (CPython 3.12.14 semantics).
//!
//! Request heads are decoded as ISO-8859-1, so every string here holds code points 0–255 when
//! it comes from the wire; `_checknetloc`'s NFKC test never fires for those (no Latin-1
//! character decomposes to `/?#@:`) and is not reproduced.

use super::{Fail, Res};

/// `str.isspace()` for the strings `int()` strips.
fn is_space(c: char) -> bool {
    pycompat::text::is_space(c)
}

/// `int(text, base)` for `str` (base 10 or 16; `base=16` accepts a `0x` prefix). Python strips
/// whitespace, accepts one sign, single underscores between digits, and any Unicode decimal
/// digit in base 10. `None` is the ValueError.
pub fn py_int(text: &str, base: u32) -> Option<i128> {
    let t: &str = text.trim_matches(is_space);
    let (negative, digits) = match t.chars().next() {
        Some('-') => (true, &t[1..]),
        Some('+') => (false, &t[1..]),
        _ => (false, t),
    };
    let digits = if base == 16 {
        digits.strip_prefix("0x").or_else(|| digits.strip_prefix("0X")).map(|d| d.strip_prefix('_').unwrap_or(d)).unwrap_or(digits)
    } else {
        digits
    };
    if digits.is_empty() || digits.starts_with('_') || digits.ends_with('_') || digits.contains("__") {
        return None;
    }
    let mut value: i128 = 0;
    for c in digits.chars() {
        if c == '_' {
            continue;
        }
        let d = if base == 10 { decimal_digit(c)? } else { c.to_digit(16)? };
        value = value.checked_mul(base as i128)?.checked_add(d as i128)?;
    }
    // Base 10: Python refuses a leading zero only for literals, not for int(); fine as is.
    Some(if negative { -value } else { value })
}

/// The value of a Unicode decimal digit (`Nd` runs of ten from zero), as `int()` reads it.
fn decimal_digit(c: char) -> Option<u32> {
    if let Some(d) = c.to_digit(10) {
        return Some(d);
    }
    if !pycompat::text::is_decimal(c) {
        return None;
    }
    let code = c as u32;
    let mut start = code;
    while start > 0 && char::from_u32(start - 1).is_some_and(pycompat::text::is_decimal) && code - (start - 1) < 10 {
        start -= 1;
    }
    Some((code - start) % 10)
}

/// `int(data, 16)` for `bytes`: ASCII only (whitespace stripped as `bytes.strip()` would).
pub fn py_int_bytes(data: &[u8], base: u32) -> Option<i128> {
    let text = std::str::from_utf8(data).ok()?;
    if !text.is_ascii() {
        return None;
    }
    let trimmed = text.trim_matches(|c: char| matches!(c, ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c'));
    py_int(trimmed, base)
}

/// `data[:n]` with Python's negative indices.
pub fn head(data: &[u8], n: i128) -> &[u8] {
    let len = data.len() as i128;
    let end = if n < 0 { (len + n).max(0) } else { n.min(len) };
    &data[..end as usize]
}

/// `data[n:]` with Python's negative indices.
pub fn tail(data: &[u8], n: i128) -> &[u8] {
    let len = data.len() as i128;
    let start = if n < 0 { (len + n).max(0) } else { n.min(len) };
    &data[start as usize..]
}

/// The pieces of `urllib.parse.urlparse(url)` this module reads.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Parsed {
    pub scheme: String,
    pub netloc: String,
    pub path: String,
    pub params: String,
    pub query: String,
    pub fragment: String,
}

const SCHEME_CHARS: &str = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+-.";

/// `urllib.parse.urlsplit(url)` (3.12.14).
pub fn urlsplit(url: &str) -> Res<Parsed> {
    let url = url.trim_start_matches(|c: char| (c as u32) <= 0x20);
    let mut url: String = url.chars().filter(|c| !matches!(c, '\t' | '\r' | '\n')).collect();
    let mut out = Parsed::default();
    if let Some(i) = url.find(':') {
        let first = url.chars().next().unwrap_or(' ');
        if i > 0 && first.is_ascii() && first.is_ascii_alphabetic() && url[..i].chars().all(|c| SCHEME_CHARS.contains(c)) {
            out.scheme = url[..i].to_ascii_lowercase();
            url = url[i + 1..].to_string();
        }
    }
    if url.starts_with("//") {
        let mut delim = url.len();
        for c in ['/', '?', '#'] {
            if let Some(w) = url[2..].find(c) {
                delim = delim.min(w + 2);
            }
        }
        out.netloc = url[2..delim].to_string();
        url = url[delim..].to_string();
        let open = out.netloc.contains('[');
        let close = out.netloc.contains(']');
        if open != close {
            return Err(Fail::value("Invalid IPv6 URL"));
        }
        if open && close {
            check_bracketed_netloc(&out.netloc)?;
        }
    }
    if let Some(i) = url.find('#') {
        out.fragment = url[i + 1..].to_string();
        url.truncate(i);
    }
    if let Some(i) = url.find('?') {
        out.query = url[i + 1..].to_string();
        url.truncate(i);
    }
    out.path = url;
    Ok(out)
}

fn check_bracketed_netloc(netloc: &str) -> Res<()> {
    let host_port = netloc.rsplit_once('@').map(|(_, h)| h).unwrap_or(netloc);
    let hostname = match host_port.split_once('[') {
        Some((before, bracketed)) => {
            if !before.is_empty() {
                return Err(Fail::value("Invalid IPv6 URL"));
            }
            let (hostname, port) = bracketed.split_once(']').unwrap_or((bracketed, ""));
            if !port.is_empty() && !port.starts_with(':') {
                return Err(Fail::value("Invalid IPv6 URL"));
            }
            hostname
        }
        None => host_port.split_once(':').map(|(h, _)| h).unwrap_or(host_port),
    };
    if hostname.starts_with('v') {
        if pycompat::pyre!(r"\Av[a-fA-F0-9]+\..+\Z").search(hostname).is_none() {
            return Err(Fail::value("IPvFuture address is invalid"));
        }
        return Ok(());
    }
    if hostname.parse::<std::net::Ipv4Addr>().is_ok() {
        return Err(Fail::value("An IPv4 address cannot be in brackets"));
    }
    let address = hostname.split_once('%').map(|(a, scope)| if scope.is_empty() { hostname } else { a }).unwrap_or(hostname);
    if address.parse::<std::net::Ipv6Addr>().is_err() {
        return Err(Fail::value(format!("'{hostname}' does not appear to be an IPv4 or IPv6 address")));
    }
    Ok(())
}

/// `urllib.parse.urlparse(url)`: `urlsplit` plus `;params` split from the path (the empty
/// scheme is in `uses_params`).
pub fn urlparse(url: &str) -> Res<Parsed> {
    let mut out = urlsplit(url)?;
    const USES_PARAMS: [&str; 15] =
        ["", "ftp", "hdl", "prospero", "http", "imap", "https", "shttp", "rtsp", "rtsps", "rtspu", "sip", "sips", "mms", "sftp"];
    if USES_PARAMS.contains(&out.scheme.as_str()) && out.path.contains(';') {
        let path = out.path.clone();
        let i = if path.contains('/') {
            let last = path.rfind('/').unwrap_or(0);
            match path[last..].find(';') {
                Some(j) => last + j,
                None => return Ok(out),
            }
        } else {
            path.find(';').unwrap_or(0)
        };
        out.path = path[..i].to_string();
        out.params = path[i + 1..].to_string();
    }
    Ok(out)
}

/// `urllib.parse.urlparse(path).path`.
pub fn path_of(url: &str) -> Res<String> {
    urlparse(url).map(|p| p.path)
}

/// `urllib.parse.quote(text, safe='')`.
pub fn quote(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for b in text.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-' | b'~') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

/// `urllib.parse.unquote(text)`: `%xx` runs decoded as UTF-8 with replacement.
pub fn unquote(text: &str) -> String {
    if !text.contains('%') {
        return text.to_string();
    }
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 3 <= bytes.len() && bytes[i + 1].is_ascii_hexdigit() && bytes[i + 2].is_ascii_hexdigit() {
            let hex = std::str::from_utf8(&bytes[i + 1..i + 3]).unwrap_or("00");
            out.push(u8::from_str_radix(hex, 16).unwrap_or(0));
            i += 3;
            continue;
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// `urllib.parse.unquote_plus(text)`.
pub fn unquote_plus(text: &str) -> String {
    unquote(&text.replace('+', " "))
}

/// `urllib.parse.parse_qs(query).get(name)`: the non-blank values of `name`, or `None`.
pub fn parse_qs_get(query: &str, name: &str) -> Option<Vec<String>> {
    let mut found: Option<Vec<String>> = None;
    if query.is_empty() {
        return None;
    }
    for pair in query.split('&') {
        if pair.is_empty() {
            continue;
        }
        let (key, value) = pair.split_once('=').unwrap_or((pair, ""));
        if value.is_empty() {
            continue;
        }
        if unquote_plus(key) == name {
            found.get_or_insert_with(Vec::new).push(unquote_plus(value));
        }
    }
    found
}

/// `text.replace(old, new, 1)` with Python's rule for an empty `old` (insert at the start).
pub fn replace_first(text: &str, old: &str, new: &str) -> String {
    if old.is_empty() {
        return format!("{new}{text}");
    }
    match text.find(old) {
        Some(i) => format!("{}{}{}", &text[..i], new, &text[i + old.len()..]),
        None => text.to_string(),
    }
}
