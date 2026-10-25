//! Python `str` semantics: code-point lengths and slices, `isspace`, `split()`, `strip()`,
//! `casefold()`, `hashlib.sha256(...).hexdigest()`.

use sha2::{Digest, Sha256};
use unicode_normalization::UnicodeNormalization;

/// `str.isspace()` for one character: Rust's White_Space plus U+001C..U+001F.
pub fn is_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// `str.split()` with no arguments.
pub fn split_ws(s: &str) -> Vec<&str> {
    s.split(is_space).filter(|p| !p.is_empty()).collect()
}

/// `' '.join(s.split())`.
pub fn squash_ws(s: &str) -> String {
    split_ws(s).join(" ")
}

/// `str.strip()`.
pub fn strip(s: &str) -> &str {
    s.trim_matches(is_space)
}

pub fn lstrip(s: &str) -> &str {
    s.trim_start_matches(is_space)
}

pub fn rstrip(s: &str) -> &str {
    s.trim_end_matches(is_space)
}

/// `str.strip(chars)`.
pub fn strip_chars<'a>(s: &'a str, chars: &str) -> &'a str {
    s.trim_matches(|c| chars.contains(c))
}

pub fn rstrip_chars<'a>(s: &'a str, chars: &str) -> &'a str {
    s.trim_end_matches(|c| chars.contains(c))
}

pub fn lstrip_chars<'a>(s: &'a str, chars: &str) -> &'a str {
    s.trim_start_matches(|c| chars.contains(c))
}

/// `len(s)`: code points.
pub fn len(s: &str) -> usize {
    s.chars().count()
}

/// Byte offset of code point `n` (clamped to the end), for Python slices.
pub fn byte_at(s: &str, n: usize) -> usize {
    s.char_indices().nth(n).map(|(i, _)| i).unwrap_or(s.len())
}

/// `s[:n]` in code points.
pub fn head(s: &str, n: usize) -> &str {
    &s[..byte_at(s, n)]
}

/// `s[-n:]` in code points.
pub fn tail(s: &str, n: usize) -> &str {
    let count = len(s);
    if n >= count {
        s
    } else {
        &s[byte_at(s, count - n)..]
    }
}

/// `s[a:b]` in code points (non-negative, clamped).
pub fn slice(s: &str, a: usize, b: usize) -> &str {
    let start = byte_at(s, a);
    let end = byte_at(s, b).max(start);
    &s[start..end]
}

/// `str.lower()` (full mapping, final sigma like CPython).
pub fn lower(s: &str) -> String {
    s.to_lowercase()
}

/// `str.casefold()` (full case folding: `ß` → `ss`).
pub fn casefold(s: &str) -> String {
    caseless::default_case_fold_str(s)
}

pub fn nfc(s: &str) -> String {
    s.nfc().collect()
}

pub fn nfkd(s: &str) -> String {
    s.nfkd().collect()
}

pub fn nfd(s: &str) -> String {
    s.nfd().collect()
}

/// `hashlib.sha256(data).hexdigest()`.
pub fn sha256_hex(data: &[u8]) -> String {
    let digest = Sha256::digest(data);
    let mut out = String::with_capacity(64);
    for b in digest {
        out.push_str(&format!("{:02x}", b));
    }
    out
}

/// `str.isalnum()` for one character (letters and numbers in Python's sense).
pub fn is_alnum(c: char) -> bool {
    c.is_alphanumeric()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn whitespace_and_slices() {
        assert_eq!(split_ws(" a\u{1c}b\u{a0}c \n"), vec!["a", "b", "c"]);
        assert_eq!(head("perché sì", 6), "perché");
        assert_eq!(tail("perché", 3), "ché");
        assert_eq!(casefold("Straße"), "strasse");
        assert_eq!(sha256_hex(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    }
}
