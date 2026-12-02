//! Python `str` semantics: code-point lengths and slices, `isspace`, `split()`, `strip()`,
//! `casefold()`, `hashlib.sha256(...).hexdigest()`.
//!
//! Every Unicode property and mapping comes from `unicode15` (CPython 3.12.14 = Unicode 15.0,
//! decision D6), never from Rust std or crates that follow newer Unicode versions.

use crate::unicode15 as u15;
use sha2::{Digest, Sha256};
use unicode_normalization::UnicodeNormalization;

/// Python's `str.splitlines` over borrowed slices, with CRLF treated as one boundary.
pub fn splitlines_iter(mut text: &str, keepends: bool) -> impl Iterator<Item = &str> {
    std::iter::from_fn(move || {
        if text.is_empty() {
            return None;
        }
        let boundary = text.char_indices().find(|&(_, c)| {
            matches!(c, '\n' | '\r' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\u{85}' | '\u{2028}' | '\u{2029}')
        });
        let Some((at, c)) = boundary else {
            return Some(std::mem::take(&mut text));
        };
        let mut end = at + c.len_utf8();
        if c == '\r' && text[end..].starts_with('\n') {
            end += 1;
        }
        let line = &text[..if keepends { end } else { at }];
        text = &text[end..];
        Some(line)
    })
}

/// Whether `c` lies in one of the inclusive, sorted `ranges`.
pub fn in_ranges(ranges: &[(u32, u32)], c: u32) -> bool {
    match ranges.binary_search_by(|&(a, _)| a.cmp(&c)) {
        Ok(_) => true,
        Err(0) => false,
        Err(i) => c <= ranges[i - 1].1,
    }
}

/// One-to-one mapping from `(first, last, step, delta)` runs; `None` when `c` maps to itself.
pub fn map_runs(runs: &[(u32, u32, u32, i32)], c: u32) -> Option<u32> {
    let i = match runs.binary_search_by(|r| r.0.cmp(&c)) {
        Ok(i) => i,
        Err(0) => return None,
        Err(i) => i - 1,
    };
    let (first, last, step, delta) = runs[i];
    (c <= last && (c - first).is_multiple_of(step)).then(|| (c as i64 + delta as i64) as u32)
}

fn special(table: &'static [(u32, &'static str)], c: u32) -> Option<&'static str> {
    table.binary_search_by(|e| e.0.cmp(&c)).ok().map(|i| table[i].1)
}

fn push_full(out: &mut String, c: char, runs: &[(u32, u32, u32, i32)], specials: &'static [(u32, &'static str)]) {
    if let Some(s) = special(specials, c as u32) {
        out.push_str(s);
    } else {
        out.push(map_runs(runs, c as u32).and_then(char::from_u32).unwrap_or(c));
    }
}

/// `_PyUnicode_ToLowercase` (the simple mapping `re.IGNORECASE` compares).
pub fn simple_lower(c: u32) -> u32 {
    map_runs(u15::SIMPLE_LOWER, c).unwrap_or(c)
}

/// `_PyUnicode_ToUppercase`.
pub fn simple_upper(c: u32) -> u32 {
    map_runs(u15::SIMPLE_UPPER, c).unwrap_or(c)
}

/// `_PyUnicode_IsCased`.
pub fn is_cased(c: char) -> bool {
    in_ranges(u15::CASED, c as u32)
}

/// `_PyUnicode_IsCaseIgnorable`.
pub fn is_case_ignorable(c: char) -> bool {
    in_ranges(u15::CASE_IGNORABLE, c as u32)
}

/// `str.isspace()` for one character.
pub fn is_space(c: char) -> bool {
    in_ranges(u15::SPACE, c as u32)
}

/// `str.isdigit()` for one character.
pub fn is_digit(c: char) -> bool {
    in_ranges(u15::DIGIT, c as u32)
}

/// `str.isdecimal()` for one character (regex `\d`).
pub fn is_decimal(c: char) -> bool {
    crate::decimal::digit_value(c).is_some()
}

/// `str.isprintable()` for one character: what `repr()` leaves unescaped.
pub fn is_printable(c: char) -> bool {
    in_ranges(u15::PRINTABLE, c as u32)
}

/// Code points that Unicode 15.0 leaves unassigned (category Cn).
pub fn is_unassigned(c: char) -> bool {
    in_ranges(u15::UNASSIGNED, c as u32)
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

/// CPython's `handle_capital_sigma`: U+03A3 at `i` is final when a cased character precedes it
/// and none follows it, skipping case-ignorable characters on both sides.
fn final_sigma(chars: &[char], i: usize) -> bool {
    let before = chars[..i].iter().rev().find(|&&c| !is_case_ignorable(c));
    if !before.is_some_and(|&c| is_cased(c)) {
        return false;
    }
    let after = chars[i + 1..].iter().find(|&&c| !is_case_ignorable(c));
    !after.is_some_and(|&c| is_cased(c))
}

/// CPython's `lower_ucs4`: the full lowercase of `chars[i]`, with the final sigma context.
fn push_lower(out: &mut String, chars: &[char], i: usize) {
    if chars[i] == '\u{3a3}' {
        out.push(if final_sigma(chars, i) { '\u{3c2}' } else { '\u{3c3}' });
    } else {
        push_full(out, chars[i], u15::LOWER, u15::LOWER_SPECIAL);
    }
}

/// `str.lower()` (full mapping, final sigma like CPython).
pub fn lower(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::with_capacity(s.len());
    for i in 0..chars.len() {
        push_lower(&mut out, &chars, i);
    }
    out
}

/// `str.upper()` (full mapping: `ß` → `SS`).
pub fn upper(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        push_full(&mut out, c, u15::UPPER, u15::UPPER_SPECIAL);
    }
    out
}

/// `str.title()`: titlecase after an uncased character, lowercase (with final sigma) after a cased one.
pub fn title(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::with_capacity(s.len());
    let mut previous_is_cased = false;
    for (i, &c) in chars.iter().enumerate() {
        if previous_is_cased {
            push_lower(&mut out, &chars, i);
        } else {
            push_full(&mut out, c, u15::TITLE, u15::TITLE_SPECIAL);
        }
        previous_is_cased = is_cased(c);
    }
    out
}

/// `str.casefold()` (full case folding: `ß` → `ss`).
pub fn casefold(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        push_full(&mut out, c, u15::CASEFOLD, u15::CASEFOLD_SPECIAL);
    }
    out
}

/// Normalize with the crate's tables but keep every code point Unicode 15.0 leaves unassigned
/// as Python does: a starter without decomposition that composes with nothing. Such a starter
/// splits the text into parts that normalize independently, so each part goes to the crate
/// alone and the unassigned characters are copied unchanged.
fn normalize15(s: &str, f: fn(&str) -> String) -> String {
    if !s.chars().any(is_unassigned) {
        return f(s);
    }
    let mut out = String::with_capacity(s.len());
    let mut start = 0;
    for (i, c) in s.char_indices() {
        if is_unassigned(c) {
            out.push_str(&f(&s[start..i]));
            out.push(c);
            start = i + c.len_utf8();
        }
    }
    out.push_str(&f(&s[start..]));
    out
}

/// `unicodedata.normalize('NFC', s)` with Unicode 15.0 data.
pub fn nfc(s: &str) -> String {
    normalize15(s, |t| t.nfc().collect())
}

/// `unicodedata.normalize('NFKD', s)` with Unicode 15.0 data.
pub fn nfkd(s: &str) -> String {
    normalize15(s, |t| t.nfkd().collect())
}

/// `unicodedata.normalize('NFD', s)` with Unicode 15.0 data.
pub fn nfd(s: &str) -> String {
    normalize15(s, |t| t.nfd().collect())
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
    c != '_' && is_word(c)
}

/// Python's regex word character: `str.isalnum()` or `_`.
pub fn is_word(c: char) -> bool {
    in_ranges(u15::WORD, c as u32)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splitlines_keeps_python_boundaries_and_empty_lines() {
        for end in ["\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\u{85}", "\u{2028}", "\u{2029}"] {
            let input = format!("α{end}{end}β{end}");
            assert_eq!(splitlines_iter(&input, false).collect::<Vec<_>>(), ["α", "", "β"]);
            assert_eq!(splitlines_iter(&input, true).collect::<Vec<_>>(), [format!("α{end}"), end.to_owned(), format!("β{end}")]);
        }
        assert_eq!(splitlines_iter("", true).next(), None);
        assert_eq!(splitlines_iter("α\r\nβ", false).collect::<Vec<_>>(), ["α", "β"]);
    }

    #[test]
    fn whitespace_and_slices() {
        assert_eq!(split_ws(" a\u{1c}b\u{a0}c \n"), vec!["a", "b", "c"]);
        assert_eq!(head("perché sì", 6), "perché");
        assert_eq!(tail("perché", 3), "ché");
        assert_eq!(casefold("Straße"), "strasse");
        assert_eq!(sha256_hex(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    }

    #[test]
    fn unicode_15_not_newer() {
        // U+A7CB (LATIN CAPITAL LETTER RAMS HORN) and U+1C89 are Unicode 16: unassigned in 3.12.
        assert_eq!(lower("\u{a7cb}\u{1c89}"), "\u{a7cb}\u{1c89}");
        assert!(!is_alnum('\u{a7cb}') && is_alnum('\u{b2}') && !is_alnum('_') && is_word('_'));
        assert_eq!(lower("\u{130}"), "i\u{307}");
        assert_eq!(lower("ΟΔΟΣ ΣΑ"), "οδος σα");
        assert_eq!(upper("straße"), "STRASSE");
        assert_eq!(title("ǆemal ΑΣ"), "ǅemal Ας");
        assert_eq!(casefold("\u{13a0}\u{ab70}"), "\u{13a0}\u{13a0}");
        assert!(is_space('\u{1c}') && !is_space('\u{200b}') && is_space('\u{85}'));
        assert!(!is_printable('\u{378}') && is_printable('é') && !is_printable('\u{a0}'));
        // U+16D68 (Kirat Rai, Unicode 16) decomposes in newer data but not in 3.12.
        assert_eq!(nfd("\u{16d68}"), "\u{16d68}");
    }
}
