//! `html.unescape` (CPython 3.12): numeric and named character references, HTML5 longest-prefix
//! rule for names without `;`, the invalid-charref and invalid-codepoint tables.

use crate::html_entities::{HTML5, INVALID_CHARREFS, INVALID_CODEPOINTS};

fn html5(name: &str) -> Option<&'static str> {
    HTML5.binary_search_by(|(k, _)| (*k).cmp(name)).ok().map(|i| HTML5[i].1)
}

/// Python's `int(text)` refuses more than 4300 digits (ValueError).
pub const MAX_STR_DIGITS: usize = 4300;

/// Why unescaping failed: `int()` of a reference longer than the digit limit (ValueError).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DigitLimit;

fn numeric(digits: &str, radix: u32) -> Result<String, DigitLimit> {
    if radix == 10 && digits.len() > MAX_STR_DIGITS {
        return Err(DigitLimit);
    }
    let trimmed = digits.trim_start_matches('0');
    let num = if trimmed.len() > 8 { u64::MAX } else { u64::from_str_radix(if trimmed.is_empty() { "0" } else { trimmed }, radix).unwrap_or(u64::MAX) };
    if let Ok(i) = INVALID_CHARREFS.binary_search_by(|(k, _)| u64::from(*k).cmp(&num)) {
        return Ok(INVALID_CHARREFS[i].1.to_string());
    }
    if (0xD800..=0xDFFF).contains(&num) || num > 0x10FFFF {
        return Ok("\u{FFFD}".to_string());
    }
    if INVALID_CODEPOINTS.binary_search(&(num as u32)).is_ok() {
        return Ok(String::new());
    }
    Ok(char::from_u32(num as u32).map(String::from).unwrap_or_default())
}

/// One reference after `&` at the start of `rest`: (consumed length, replacement), or None when
/// the `_charref` pattern does not match here.
fn reference(rest: &str) -> Option<(usize, Result<String, DigitLimit>)> {
    let bytes = rest.as_bytes();
    if bytes.first() == Some(&b'#') {
        let (start, radix) = if matches!(bytes.get(1), Some(b'x' | b'X')) { (2, 16) } else { (1, 10) };
        let n = bytes[start..].iter().take_while(|b| if radix == 16 { b.is_ascii_hexdigit() } else { b.is_ascii_digit() }).count();
        if n > 0 {
            let semi = bytes.get(start + n) == Some(&b';');
            return Some((start + n + semi as usize, numeric(&rest[start..start + n], radix)));
        }
        if radix == 16 {
            // `#x` without hex digits: the decimal branch fails too ('x' is no digit), and the
            // name branch excludes '#': no match.
            return None;
        }
        return None;
    }
    // [^\t\n\f <&#;]{1,32};?  (32 code points)
    let mut end = 0;
    let mut count = 0;
    for (i, c) in rest.char_indices() {
        if count == 32 || matches!(c, '\t' | '\n' | '\x0c' | ' ' | '<' | '&' | '#' | ';') {
            break;
        }
        end = i + c.len_utf8();
        count += 1;
    }
    if count == 0 {
        return None;
    }
    let semi = rest[end..].starts_with(';');
    let s = &rest[..end + semi as usize];
    let replacement = if let Some(v) = html5(s) {
        v.to_string()
    } else {
        // the longest matching name: s[:x] for x in range(len(s)-1, 1, -1)
        let cuts: Vec<usize> = s.char_indices().map(|(i, _)| i).skip(2).collect();
        let mut found = None;
        for &x in cuts.iter().rev() {
            if let Some(v) = html5(&s[..x]) {
                found = Some(format!("{v}{}", &s[x..]));
                break;
            }
        }
        found.unwrap_or_else(|| format!("&{s}"))
    };
    Some((s.len(), Ok(replacement)))
}

pub fn unescape(s: &str) -> Result<String, DigitLimit> {
    if !s.contains('&') {
        return Ok(s.to_string());
    }
    let mut out = String::with_capacity(s.len());
    let mut i = 0;
    while let Some(p) = s[i..].find('&') {
        let at = i + p;
        out.push_str(&s[i..at]);
        match reference(&s[at + 1..]) {
            Some((n, replacement)) => {
                out.push_str(&replacement?);
                i = at + 1 + n;
            }
            None => {
                out.push('&');
                i = at + 1;
            }
        }
    }
    out.push_str(&s[i..]);
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn references() {
        assert_eq!(unescape("a &amp; b &lt;x&gt; &#39; &#x41; &notit; &#128; &#0;").unwrap(), "a & b <x> ' A \u{ac}it; \u{20ac} \u{fffd}");
        assert_eq!(unescape("&unknown; & &#;").unwrap(), "&unknown; & &#;");
    }
}
