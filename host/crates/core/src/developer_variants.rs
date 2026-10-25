//! Port of `scripts/developer_variants.py`. Input variants (M1.12): the same data written the way
//! real exports differ.
//!
//! The tool loop's try_input_variants runs the program on each variant of an input it already
//! handles and reports where the output changes. Native tests 2026-10-20..23: programs tested only
//! on their own sample broke on real files (headers, dd/mm/yyyy HH:MM, decimal commas, "33:42" read
//! as 3342). Each variant changes one thing and keeps every value; a variant that would need an
//! invented or dropped value is skipped, with the reason.

use pycompat::csv::{self as pycsv, Dialect, Quoting};
use pycompat::decimal::digit_value;
use pycompat::difflib::{unified_diff, UnifiedOptions};
use pycompat::pyre;
use pycompat::re::{escape, Match, Re};
use pycompat::text::{self, strip};
use serde_json::{json, Map, Value};
use std::cmp::Ordering;

pub const DELIMITERS: [(char, &str); 3] = [(',', "comma"), (';', "semicolon"), ('\t', "tab")];
const BOM: &str = "\u{feff}";
const DATE_NAMES: [&str; 3] = ["iso", "slash", "dot"];
const DURATION_WORDS: [&str; 5] = ["durata", "duration", "elapsed", "tempo", "moving"];
const UNITS: [(&str, u32); 13] = [
    ("sec", 1), ("secs", 1), ("secondi", 1), ("seconds", 1), ("s", 1), ("min", 60), ("mins", 60),
    ("minuti", 60), ("minutes", 60), ("ore", 3600), ("hours", 3600), ("hrs", 3600), ("h", 3600),
];
const TABLE_NAMES: [&str; 11] = [
    "delimiter-comma", "delimiter-semicolon", "delimiter-tab", "decimal", "thousands", "date",
    "duration-hms", "duration-ms", "header-words", "column-order", "extra-column",
];
const NO_DURATION: &str = "no duration column (clock values, or a header naming seconds, minutes or hours)";

fn point() -> &'static Re {
    pyre!(r"([+-]?)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?")
}

fn comma() -> &'static Re {
    pyre!(r"([+-]?)(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?")
}

fn int_re() -> &'static Re {
    pyre!(r"[+-]?\d+")
}

fn date_re(name: &str) -> &'static Re {
    match name {
        "iso" => pyre!(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}:\d{2}(?::\d{2})?))?"),
        "slash" => pyre!(r"(\d{1,2})/(\d{1,2})/(\d{4})(?: (\d{1,2}:\d{2}(?::\d{2})?))?"),
        _ => pyre!(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?: (\d{1,2}:\d{2}(?::\d{2})?))?"),
    }
}

fn date_look(name: &str) -> &'static str {
    match name {
        "iso" => "yyyy-mm-dd",
        "slash" => "dd/mm/yyyy",
        _ => "dd.mm.yyyy",
    }
}

fn clock() -> &'static Re {
    pyre!(r"(\d+):([0-5]\d)(?::([0-5]\d))?")
}

// Python ints over decimal digit strings ------------------------------------

/// A non-negative Python `int`, base 10^9 little-endian (values here can be any length).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Nat(Vec<u32>);

const BASE: u64 = 1_000_000_000;

impl Nat {
    pub fn zero() -> Nat {
        Nat(Vec::new())
    }

    pub fn from_u64(mut v: u64) -> Nat {
        let mut limbs = Vec::new();
        while v > 0 {
            limbs.push((v % BASE) as u32);
            v /= BASE;
        }
        Nat(limbs)
    }

    /// `int(digits)` for a string of Unicode decimal digits (Python accepts any `Nd` digit).
    pub fn parse(digits: &str) -> Nat {
        let mut n = Nat::zero();
        for c in digits.chars() {
            let d = digit_value(c).expect("decimal digit");
            n = n.mul_small(10).add(&Nat::from_u64(d as u64));
        }
        n
    }

    fn trim(mut self) -> Nat {
        while self.0.last() == Some(&0) {
            self.0.pop();
        }
        self
    }

    pub fn mul_small(&self, m: u32) -> Nat {
        let mut carry = 0u64;
        let mut out = Vec::with_capacity(self.0.len() + 1);
        for &limb in &self.0 {
            let v = limb as u64 * m as u64 + carry;
            out.push((v % BASE) as u32);
            carry = v / BASE;
        }
        while carry > 0 {
            out.push((carry % BASE) as u32);
            carry /= BASE;
        }
        Nat(out).trim()
    }

    pub fn add(&self, other: &Nat) -> Nat {
        let mut out = Vec::new();
        let mut carry = 0u64;
        for i in 0..self.0.len().max(other.0.len()) {
            let v = *self.0.get(i).unwrap_or(&0) as u64 + *other.0.get(i).unwrap_or(&0) as u64 + carry;
            out.push((v % BASE) as u32);
            carry = v / BASE;
        }
        if carry > 0 {
            out.push(carry as u32);
        }
        Nat(out).trim()
    }

    /// `(self // d, self % d)`.
    pub fn divmod_small(&self, d: u32) -> (Nat, u32) {
        let mut out = vec![0u32; self.0.len()];
        let mut rem = 0u64;
        for i in (0..self.0.len()).rev() {
            let v = rem * BASE + self.0[i] as u64;
            out[i] = (v / d as u64) as u32;
            rem = v % d as u64;
        }
        (Nat(out).trim(), rem as u32)
    }

    pub fn is_zero(&self) -> bool {
        self.0.is_empty()
    }

    pub fn cmp_u64(&self, v: u64) -> Ordering {
        self.cmp_nat(&Nat::from_u64(v))
    }

    fn cmp_nat(&self, other: &Nat) -> Ordering {
        self.0.len().cmp(&other.0.len()).then_with(|| self.0.iter().rev().cmp(other.0.iter().rev()))
    }
}

impl std::fmt::Display for Nat {
    /// `str(int)`.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self.0.split_last() {
            None => write!(f, "0"),
            Some((top, rest)) => {
                write!(f, "{top}")?;
                for limb in rest.iter().rev() {
                    write!(f, "{limb:09}")?;
                }
                Ok(())
            }
        }
    }
}

/// `f'{int(digits):,}'`.
fn grouped_int(digits: &str) -> String {
    let plain = Nat::parse(digits).to_string();
    let mut out = String::new();
    for (i, c) in plain.chars().enumerate() {
        if i > 0 && (plain.len() - i).is_multiple_of(3) {
            out.push(',');
        }
        out.push(c);
    }
    out
}

// str helpers ----------------------------------------------------------------

/// `str.splitlines()` (keepends=False).
pub fn splitlines(text: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut iter = text.char_indices().peekable();
    while let Some((i, c)) = iter.next() {
        let boundary = matches!(c, '\n' | '\r' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\u{85}' | '\u{2028}' | '\u{2029}');
        if boundary {
            out.push(&text[start..i]);
            let mut end = i + c.len_utf8();
            if c == '\r' {
                if let Some(&(_, '\n')) = iter.peek() {
                    iter.next();
                    end += 1;
                }
            }
            start = end;
        }
    }
    if start < text.len() {
        out.push(&text[start..]);
    }
    out
}

/// Characters whose Python `str.title()` differs from `str.upper()` (Unicode 17, Python 3.15).
static TITLE_SPECIAL: &[(char, &str)] = &[
    ('\u{df}', "\u{53}\u{73}"), ('\u{1c4}', "\u{1c5}"), ('\u{1c5}', "\u{1c5}"), ('\u{1c6}', "\u{1c5}"), ('\u{1c7}', "\u{1c8}"),
    ('\u{1c8}', "\u{1c8}"), ('\u{1c9}', "\u{1c8}"), ('\u{1ca}', "\u{1cb}"), ('\u{1cb}', "\u{1cb}"), ('\u{1cc}', "\u{1cb}"),
    ('\u{1f1}', "\u{1f2}"), ('\u{1f2}', "\u{1f2}"), ('\u{1f3}', "\u{1f2}"), ('\u{587}', "\u{535}\u{582}"), ('\u{10d0}', "\u{10d0}"),
    ('\u{10d1}', "\u{10d1}"), ('\u{10d2}', "\u{10d2}"), ('\u{10d3}', "\u{10d3}"), ('\u{10d4}', "\u{10d4}"), ('\u{10d5}', "\u{10d5}"),
    ('\u{10d6}', "\u{10d6}"), ('\u{10d7}', "\u{10d7}"), ('\u{10d8}', "\u{10d8}"), ('\u{10d9}', "\u{10d9}"), ('\u{10da}', "\u{10da}"),
    ('\u{10db}', "\u{10db}"), ('\u{10dc}', "\u{10dc}"), ('\u{10dd}', "\u{10dd}"), ('\u{10de}', "\u{10de}"), ('\u{10df}', "\u{10df}"),
    ('\u{10e0}', "\u{10e0}"), ('\u{10e1}', "\u{10e1}"), ('\u{10e2}', "\u{10e2}"), ('\u{10e3}', "\u{10e3}"), ('\u{10e4}', "\u{10e4}"),
    ('\u{10e5}', "\u{10e5}"), ('\u{10e6}', "\u{10e6}"), ('\u{10e7}', "\u{10e7}"), ('\u{10e8}', "\u{10e8}"), ('\u{10e9}', "\u{10e9}"),
    ('\u{10ea}', "\u{10ea}"), ('\u{10eb}', "\u{10eb}"), ('\u{10ec}', "\u{10ec}"), ('\u{10ed}', "\u{10ed}"), ('\u{10ee}', "\u{10ee}"),
    ('\u{10ef}', "\u{10ef}"), ('\u{10f0}', "\u{10f0}"), ('\u{10f1}', "\u{10f1}"), ('\u{10f2}', "\u{10f2}"), ('\u{10f3}', "\u{10f3}"),
    ('\u{10f4}', "\u{10f4}"), ('\u{10f5}', "\u{10f5}"), ('\u{10f6}', "\u{10f6}"), ('\u{10f7}', "\u{10f7}"), ('\u{10f8}', "\u{10f8}"),
    ('\u{10f9}', "\u{10f9}"), ('\u{10fa}', "\u{10fa}"), ('\u{10fd}', "\u{10fd}"), ('\u{10fe}', "\u{10fe}"), ('\u{10ff}', "\u{10ff}"),
    ('\u{1f80}', "\u{1f88}"), ('\u{1f81}', "\u{1f89}"), ('\u{1f82}', "\u{1f8a}"), ('\u{1f83}', "\u{1f8b}"), ('\u{1f84}', "\u{1f8c}"),
    ('\u{1f85}', "\u{1f8d}"), ('\u{1f86}', "\u{1f8e}"), ('\u{1f87}', "\u{1f8f}"), ('\u{1f88}', "\u{1f88}"), ('\u{1f89}', "\u{1f89}"),
    ('\u{1f8a}', "\u{1f8a}"), ('\u{1f8b}', "\u{1f8b}"), ('\u{1f8c}', "\u{1f8c}"), ('\u{1f8d}', "\u{1f8d}"), ('\u{1f8e}', "\u{1f8e}"),
    ('\u{1f8f}', "\u{1f8f}"), ('\u{1f90}', "\u{1f98}"), ('\u{1f91}', "\u{1f99}"), ('\u{1f92}', "\u{1f9a}"), ('\u{1f93}', "\u{1f9b}"),
    ('\u{1f94}', "\u{1f9c}"), ('\u{1f95}', "\u{1f9d}"), ('\u{1f96}', "\u{1f9e}"), ('\u{1f97}', "\u{1f9f}"), ('\u{1f98}', "\u{1f98}"),
    ('\u{1f99}', "\u{1f99}"), ('\u{1f9a}', "\u{1f9a}"), ('\u{1f9b}', "\u{1f9b}"), ('\u{1f9c}', "\u{1f9c}"), ('\u{1f9d}', "\u{1f9d}"),
    ('\u{1f9e}', "\u{1f9e}"), ('\u{1f9f}', "\u{1f9f}"), ('\u{1fa0}', "\u{1fa8}"), ('\u{1fa1}', "\u{1fa9}"), ('\u{1fa2}', "\u{1faa}"),
    ('\u{1fa3}', "\u{1fab}"), ('\u{1fa4}', "\u{1fac}"), ('\u{1fa5}', "\u{1fad}"), ('\u{1fa6}', "\u{1fae}"), ('\u{1fa7}', "\u{1faf}"),
    ('\u{1fa8}', "\u{1fa8}"), ('\u{1fa9}', "\u{1fa9}"), ('\u{1faa}', "\u{1faa}"), ('\u{1fab}', "\u{1fab}"), ('\u{1fac}', "\u{1fac}"),
    ('\u{1fad}', "\u{1fad}"), ('\u{1fae}', "\u{1fae}"), ('\u{1faf}', "\u{1faf}"), ('\u{1fb2}', "\u{1fba}\u{345}"), ('\u{1fb3}', "\u{1fbc}"),
    ('\u{1fb4}', "\u{386}\u{345}"), ('\u{1fb7}', "\u{391}\u{342}\u{345}"), ('\u{1fbc}', "\u{1fbc}"), ('\u{1fc2}', "\u{1fca}\u{345}"), ('\u{1fc3}', "\u{1fcc}"),
    ('\u{1fc4}', "\u{389}\u{345}"), ('\u{1fc7}', "\u{397}\u{342}\u{345}"), ('\u{1fcc}', "\u{1fcc}"), ('\u{1ff2}', "\u{1ffa}\u{345}"), ('\u{1ff3}', "\u{1ffc}"),
    ('\u{1ff4}', "\u{38f}\u{345}"), ('\u{1ff7}', "\u{3a9}\u{342}\u{345}"), ('\u{1ffc}', "\u{1ffc}"), ('\u{fb00}', "\u{46}\u{66}"), ('\u{fb01}', "\u{46}\u{69}"),
    ('\u{fb02}', "\u{46}\u{6c}"), ('\u{fb03}', "\u{46}\u{66}\u{69}"), ('\u{fb04}', "\u{46}\u{66}\u{6c}"), ('\u{fb05}', "\u{53}\u{74}"), ('\u{fb06}', "\u{53}\u{74}"),
    ('\u{fb13}', "\u{544}\u{576}"), ('\u{fb14}', "\u{544}\u{565}"), ('\u{fb15}', "\u{544}\u{56b}"), ('\u{fb16}', "\u{54e}\u{576}"), ('\u{fb17}', "\u{544}\u{56d}"),
];

/// Titlecase letters (category Lt): Python's `Cased` = Lowercase ∪ Uppercase ∪ Lt.
static TITLECASE: &[char] = &[
    '\u{1c5}', '\u{1c8}', '\u{1cb}', '\u{1f2}', '\u{1f88}', '\u{1f89}', '\u{1f8a}', '\u{1f8b}', '\u{1f8c}', '\u{1f8d}',
    '\u{1f8e}', '\u{1f8f}', '\u{1f98}', '\u{1f99}', '\u{1f9a}', '\u{1f9b}', '\u{1f9c}', '\u{1f9d}', '\u{1f9e}',
    '\u{1f9f}', '\u{1fa8}', '\u{1fa9}', '\u{1faa}', '\u{1fab}', '\u{1fac}', '\u{1fad}', '\u{1fae}', '\u{1faf}',
    '\u{1fbc}', '\u{1fcc}', '\u{1ffc}',
];

fn is_cased(c: char) -> bool {
    c.is_lowercase() || c.is_uppercase() || TITLECASE.contains(&c)
}

/// `str.title()`: titlecase after an uncased character, lowercase (with Final_Sigma) after a cased one.
pub fn title(s: &str) -> String {
    let lowered = s.to_lowercase();
    let mut out = String::new();
    let mut previous_is_cased = false;
    let mut lower_offset = 0usize;
    for c in s.chars() {
        if previous_is_cased {
            if c == '\u{3a3}' {
                // the sigma's form in the context of the whole string, as CPython's lower_ucs4
                out.push(lowered.chars().nth(lower_offset).unwrap_or('\u{3c3}'));
            } else {
                out.extend(c.to_lowercase());
            }
        } else if let Some(&(_, t)) = TITLE_SPECIAL.iter().find(|(k, _)| *k == c) {
            out.push_str(t);
        } else {
            out.extend(c.to_uppercase());
        }
        lower_offset += c.to_lowercase().count();
        previous_is_cased = is_cased(c);
    }
    out
}

/// `_words(name)`: ASCII words of the NFKD form, lower case.
pub fn words(name: &str) -> Vec<String> {
    let ascii: String = text::nfkd(name).chars().filter(char::is_ascii).collect::<String>().to_ascii_lowercase();
    let mut out = Vec::new();
    let mut word = String::new();
    for c in ascii.chars() {
        if c.is_ascii_lowercase() || c.is_ascii_digit() {
            word.push(c);
        } else if !word.is_empty() {
            out.push(std::mem::take(&mut word));
        }
    }
    if !word.is_empty() {
        out.push(word);
    }
    out
}

// Values ------------------------------------------------------------------

/// `_number(cell, style)` → (sign, whole digits, fraction, had separators).
pub fn number(cell: &str, style: &str) -> (String, String, String, bool) {
    let re = if style == "point" { point() } else { comma() };
    let m = re.fullmatch(strip(cell)).expect("_number: the cell matches its style");
    let whole = m.group(2).unwrap_or("");
    let digits: String = whole.chars().filter(|&c| c != ',' && c != '.').collect();
    let had = whole.chars().any(|c| c == ',' || c == '.');
    (m.group(1).unwrap_or("").to_string(), digits, m.group(3).unwrap_or("").to_string(), had)
}

/// `_render_number(sign, whole, fraction, style, grouped)`.
pub fn render_number(sign: &str, whole: &str, fraction: &str, style: &str, grouped: bool) -> String {
    let whole = if grouped {
        grouped_int(whole).replace(',', if style == "comma" { "." } else { "," })
    } else {
        whole.to_string()
    };
    let tail = if fraction.is_empty() {
        String::new()
    } else {
        format!("{}{fraction}", if style == "comma" { ',' } else { '.' })
    };
    format!("{sign}{whole}{tail}")
}

/// `_number_style(cells)`: `int`, `point`, `comma` or None.
pub fn number_style<S: AsRef<str>>(cells: &[S]) -> Option<&'static str> {
    if cells.iter().all(|c| int_re().is_fullmatch(c.as_ref())) {
        return Some("int");
    }
    let p = cells.iter().all(|c| point().is_fullmatch(c.as_ref()));
    let c = cells.iter().all(|c| comma().is_fullmatch(c.as_ref()));
    if p != c {
        return Some(if p { "point" } else { "comma" });
    }
    None
}

fn small(digits: &str) -> Nat {
    Nat::parse(digits)
}

fn in_range(n: &Nat, lo: u64, hi: u64) -> bool {
    n.cmp_u64(lo) != Ordering::Less && n.cmp_u64(hi) != Ordering::Greater
}

/// `_date_format(cells)`: `iso`, `slash`, `dot`, `month-first` or None.
pub fn date_format<S: AsRef<str>>(cells: &[S]) -> Option<&'static str> {
    for name in DATE_NAMES {
        let pattern = date_re(name);
        let matches: Vec<Option<Match>> = cells.iter().map(|c| pattern.fullmatch(c.as_ref())).collect();
        if !matches.iter().all(Option::is_some) {
            continue;
        }
        let triples: Vec<(Nat, Nat)> = matches
            .iter()
            .flatten()
            .map(|m| {
                let g = |i| small(m.group(i).unwrap_or("0"));
                if name == "iso" { (g(3), g(2)) } else { (g(1), g(2)) }
            })
            .collect();
        if triples.iter().all(|(d, mo)| in_range(d, 1, 31) && in_range(mo, 1, 12)) {
            return Some(name);
        }
        return if triples.iter().all(|(d, mo)| in_range(mo, 1, 31) && in_range(d, 1, 12)) {
            Some("month-first")
        } else {
            None
        };
    }
    None
}

/// `str.zfill(2)` for a digit string.
fn zfill2(s: &str) -> String {
    let n = text::len(s);
    if n >= 2 {
        s.to_string()
    } else {
        format!("{}{s}", "0".repeat(2 - n))
    }
}

/// `_render_date(cell, source, target, time)`; `time` None keeps the cell's own time.
pub fn render_date(cell: &str, source: &str, target: &str, time: Option<&str>) -> String {
    let m = date_re(source).fullmatch(cell).expect("_render_date: the cell is a date");
    let g = |i| m.group(i).unwrap_or("");
    let (day, month, year) = if source == "iso" { (g(3), g(2), g(1)) } else { (g(1), g(2), g(3)) };
    let (day, month) = (zfill2(day), zfill2(month));
    let date = if target == "iso" {
        format!("{year}-{month}-{day}")
    } else {
        [day.as_str(), month.as_str(), year].join(if target == "slash" { "/" } else { "." })
    };
    let clock = match time {
        None => m.group(4),
        Some(t) => Some(t),
    };
    match clock {
        Some(c) if !c.is_empty() => format!("{date} {c}"),
        _ => date,
    }
}

fn has_any(words: &[String], set: &[&str]) -> bool {
    words.iter().any(|w| set.contains(&w.as_str()))
}

/// `_durations(header, cells)`: seconds per cell when the column is detectably a duration,
/// else (None, why).
pub fn durations<S: AsRef<str>>(header: &str, cells: &[S]) -> (Option<Vec<Nat>>, Option<&'static str>) {
    let words = words(header);
    let mut unit = words.iter().find_map(|w| UNITS.iter().find(|(k, _)| k == w).map(|(_, u)| *u));
    if matches!(unit, Some(1) | Some(3600))
        && !has_any(&words, &DURATION_WORDS)
        && !has_any(&words, &["sec", "secs", "secondi", "seconds", "ore", "hours", "hrs"])
    {
        unit = None; // a lone 's' or 'h' is too weak a sign
    }
    let clocks: Vec<Option<Match>> = cells.iter().map(|c| clock().fullmatch(c.as_ref())).collect();
    let hms = |m: &Match| -> Nat {
        small(m.group(1).unwrap())
            .mul_small(3600)
            .add(&small(m.group(2).unwrap()).mul_small(60))
            .add(&small(m.group(3).unwrap()))
    };
    if clocks.iter().all(Option::is_some) {
        let clocks: Vec<&Match> = clocks.iter().flatten().collect();
        let short = clocks.iter().filter(|m| m.group(3).is_none()).count();
        let hour_over = |m: &&Match| small(m.group(1).unwrap()).cmp_u64(23) == Ordering::Greater;
        let minutes_first;
        if short > 0 && short < clocks.len() {
            minutes_first = true; // 33:42 next to 1:07:05: the short ones are mm:ss
        } else if short == 0 {
            if !(has_any(&words, &DURATION_WORDS) || unit.is_some() || clocks.iter().any(hour_over)) {
                return (None, Some("times of day, not durations"));
            }
            return (Some(clocks.iter().map(|m| hms(m)).collect()), None);
        } else if unit == Some(3600) {
            minutes_first = false;
        } else if matches!(unit, Some(1) | Some(60)) {
            minutes_first = true;
        } else if !has_any(&words, &DURATION_WORDS) && !clocks.iter().any(hour_over) {
            return (None, Some("times of day, not durations"));
        } else {
            return (None, Some("clock values without hours: mm:ss or h:mm is ambiguous"));
        }
        let total = clocks
            .iter()
            .map(|m| {
                if m.group(3).is_some() {
                    hms(m)
                } else {
                    let (a, b) = (small(m.group(1).unwrap()), small(m.group(2).unwrap()));
                    if minutes_first {
                        a.mul_small(60).add(&b)
                    } else {
                        a.mul_small(3600).add(&b.mul_small(60))
                    }
                }
            })
            .collect();
        return (Some(total), None);
    }
    let style = number_style(cells);
    let (Some(unit), Some(style)) = (unit, style) else {
        return (None, Some(NO_DURATION));
    };
    let mut total = Vec::new();
    for cell in cells {
        let (sign, whole, fraction, _) = number(cell.as_ref(), if style == "int" { "point" } else { style });
        let scaled = Nat::parse(&format!("{whole}{fraction}")).mul_small(unit).to_string();
        let k = text::len(&fraction);
        // scaled % 10 ** k and scaled // 10 ** k on the decimal string
        let divisible = scaled == "0" || (scaled.len() > k && scaled[scaled.len() - k..].bytes().all(|b| b == b'0'));
        if sign == "-" || !divisible {
            return (None, Some("durations that are not whole seconds"));
        }
        let kept = if scaled == "0" { "0" } else { &scaled[..scaled.len() - k] };
        total.push(Nat::parse(kept));
    }
    (Some(total), None)
}

// Tables ------------------------------------------------------------------

pub type Rows = Vec<Vec<String>>;

/// `_table(text)`: (rows, delimiter, quote_all) when every non-blank line has the same number
/// (>= 2) of fields.
pub fn table(text: &str) -> Option<(Rows, char, bool)> {
    let mut best: Option<(Rows, char)> = None;
    for (delimiter, _) in DELIMITERS {
        let Ok(all) = pycsv::read_all(text, &Dialect::with_delimiter(delimiter)) else {
            continue;
        };
        let rows: Rows = all.into_iter().filter(|row| row.iter().any(|c| !strip(c).is_empty())).collect();
        if rows.len() >= 2 && rows[0].len() >= 2 && rows.iter().all(|r| r.len() == rows[0].len())
            && best.as_ref().is_none_or(|(b, _)| rows[0].len() > b[0].len())
        {
            best = Some((rows, delimiter));
        }
    }
    let (rows, delimiter) = best?;
    Some((rows, delimiter, text::lstrip(text).starts_with('"')))
}

/// `_typed(cell)`.
pub fn typed(cell: &str) -> bool {
    let cell = strip(cell);
    point().is_fullmatch(cell)
        || comma().is_fullmatch(cell)
        || clock().is_fullmatch(cell)
        || DATE_NAMES.iter().any(|n| date_re(n).is_fullmatch(cell))
}

/// `_write(rows, delimiter, quote_all, eol, final, bom)`.
pub fn write(rows: &[Vec<String>], delimiter: char, quote_all: bool, eol: &str, final_: bool, bom: bool) -> String {
    let dialect = Dialect {
        lineterminator: eol.to_string(),
        quoting: if quote_all { Quoting::All } else { Quoting::Minimal },
        ..Dialect::with_delimiter(delimiter)
    };
    let text = pycsv::write_rows(rows, &dialect).expect("csv.writer with quoting never fails here");
    let body = if final_ { &text[..] } else { &text[..text.len().saturating_sub(eol.len())] };
    format!("{}{body}", if bom { BOM } else { "" })
}

/// `_header_words(name)`.
pub fn header_words(name: &str) -> String {
    let changed = if name == name.to_lowercase() { title(name) } else { name.to_uppercase() };
    if changed.contains('_') {
        changed.replace('_', " ")
    } else if pyre!(r"[\w ]+").is_fullmatch(&changed) {
        changed.replace(' ', "_")
    } else {
        changed
    }
}

fn reason(name: &str, why: &str) -> Value {
    json!({"name": name, "why": why})
}

/// `variants(text)` → ([{name, what, text, subs}], [{name, why}]) for one input text.
pub fn variants(text: &str) -> (Vec<Value>, Vec<Value>) {
    let mut made: Vec<Value> = Vec::new();
    let mut skipped: Vec<Value> = Vec::new();
    let bom = text.starts_with(BOM);
    let body = if bom { &text[BOM.len()..] } else { text };
    let eol = if body.contains("\r\n") { "\r\n" } else { "\n" };
    let final_ = body.ends_with('\n') || body.ends_with('\r');

    let add = |made: &mut Vec<Value>, skipped: &mut Vec<Value>, name: &str, what: &str, new: String, subs: Map<String, Value>| {
        if new == text {
            skipped.push(reason(name, "the input is already written this way"));
        } else {
            made.push(json!({"name": name, "what": what, "text": new, "subs": Value::Object(subs)}));
        }
    };

    if let Some((rows, delimiter, quote_all)) = table(body) {
        let write = |new_rows: &[Vec<String>], d: char| write(new_rows, d, quote_all, eol, final_, bom);
        let width = rows[0].len();
        let header = !rows[0].iter().any(|c| typed(c))
            && ((0..width).any(|i| rows[1..].iter().any(|r| typed(&r[i]))) || {
                let mut seen: Vec<&String> = Vec::new();
                for h in &rows[0] {
                    if !seen.contains(&h) {
                        seen.push(h);
                    }
                }
                seen.len() == width
            });
        let offset = if header { 1 } else { 0 };
        let data = &rows[offset..];
        let names: Vec<String> = if header { rows[0].clone() } else { vec![String::new(); width] };
        let columns: Vec<Vec<String>> = (0..width)
            .map(|i| data.iter().map(|r| strip(&r[i])).filter(|c| !c.is_empty()).map(str::to_string).collect())
            .collect();

        for (other, label) in DELIMITERS {
            if other != delimiter {
                add(&mut made, &mut skipped, &format!("delimiter-{label}"), &format!("fields separated by {label}"),
                    write(&rows, other), Map::new());
            }
        }

        let styles: Vec<(usize, &str)> = columns
            .iter()
            .enumerate()
            .filter(|(_, cells)| !cells.is_empty())
            .filter_map(|(i, cells)| number_style(cells).filter(|s| *s == "point" || *s == "comma").map(|s| (i, s)))
            .collect();
        if !styles.is_empty() {
            let points = styles.iter().filter(|(_, s)| *s == "point").count();
            let target = if (points as f64) >= styles.len() as f64 / 2.0 { "comma" } else { "point" };
            let mut switched = rows.clone();
            let mut grouped = rows.clone();
            let (mut subs, mut subs_grouped) = (Map::new(), Map::new());
            let mut large = false;
            for &(i, style) in &styles {
                for (k, row) in data.iter().enumerate() {
                    let cell = strip(&row[i]);
                    if cell.is_empty() {
                        continue;
                    }
                    let (sign, whole, fraction, had) = number(cell, style);
                    switched[offset + k][i] = render_number(&sign, &whole, &fraction, target, had);
                    grouped[offset + k][i] = render_number(&sign, &whole, &fraction, style, !had);
                    large |= had || Nat::parse(&whole).cmp_u64(1000) != Ordering::Less;
                    subs.insert(cell.to_string(), json!(switched[offset + k][i]));
                    subs_grouped.insert(cell.to_string(), json!(grouped[offset + k][i]));
                }
            }
            let other = if target == "comma" { "point" } else { "comma" };
            add(&mut made, &mut skipped, &format!("decimal-{target}"), &format!("decimal {target} instead of decimal {other}"),
                write(&switched, delimiter), subs);
            if large {
                add(&mut made, &mut skipped, "thousands", "thousands separators added to large numbers, or removed where present",
                    write(&grouped, delimiter), subs_grouped);
            } else {
                skipped.push(reason("thousands", "no number reaches 1000"));
            }
        } else {
            skipped.push(reason("decimal", "no column of decimal numbers"));
            skipped.push(reason("thousands", "no column of decimal numbers"));
        }

        let formats: Vec<(usize, &str)> = columns
            .iter()
            .enumerate()
            .filter(|(_, cells)| !cells.is_empty())
            .filter_map(|(i, cells)| date_format(cells).map(|f| (i, f)))
            .collect();
        if formats.iter().any(|(_, f)| *f == "month-first") {
            skipped.push(reason("date", "dates with the month first are not rewritten"));
        } else if !formats.is_empty() {
            let dates = |target: Option<&str>, time: Option<&str>| -> (String, Map<String, Value>) {
                let mut new_rows = rows.clone();
                let mut subs = Map::new();
                for &(i, source) in &formats {
                    let target = target.unwrap_or(source);
                    for (k, row) in data.iter().enumerate() {
                        let cell = strip(&row[i]);
                        if !cell.is_empty() {
                            new_rows[offset + k][i] = render_date(cell, source, target, time);
                            subs.insert(cell.to_string(), json!(new_rows[offset + k][i]));
                            subs.insert(render_date(cell, source, source, Some("")),
                                        json!(render_date(cell, source, target, Some(""))));
                        }
                    }
                }
                (write(&new_rows, delimiter), subs)
            };
            for target in DATE_NAMES {
                if formats.iter().any(|(_, source)| *source != target) {
                    let (new, subs) = dates(Some(target), None);
                    add(&mut made, &mut skipped, &format!("date-{target}"), &format!("dates as {}", date_look(target)), new, subs);
                }
            }
            let mut times: Vec<Option<String>> = Vec::new();
            for &(i, f) in &formats {
                for c in &columns[i] {
                    let t = date_re(f).fullmatch(c).and_then(|m| m.group(4).map(str::to_string));
                    if !times.contains(&t) {
                        times.push(t);
                    }
                }
            }
            if times == [None] {
                let (new, subs) = dates(None, Some("00:00"));
                add(&mut made, &mut skipped, "date-time", "dates with a time 00:00", new, subs);
            } else if times.iter().all(|t| matches!(t.as_deref(), Some("00:00") | Some("00:00:00"))) {
                let (new, subs) = dates(None, Some(""));
                add(&mut made, &mut skipped, "date-no-time", "dates without the time 00:00", new, subs);
            } else {
                skipped.push(reason("date-time", "dates carry real times"));
            }
        } else {
            skipped.push(reason("date", "no date column (yyyy-mm-dd, dd/mm/yyyy, dd.mm.yyyy)"));
        }

        let mut found: Vec<(usize, Vec<(String, Nat)>)> = Vec::new();
        let mut why = NO_DURATION;
        for (i, cells) in columns.iter().enumerate() {
            if !cells.is_empty() && !formats.iter().any(|(k, _)| *k == i) {
                let (seconds, why_not) = durations(&names[i], cells);
                if let Some(seconds) = seconds {
                    found.push((i, cells.iter().cloned().zip(seconds).collect()));
                } else if let Some(r) = why_not.filter(|r| !r.starts_with("no duration")) {
                    why = r;
                }
            }
        }
        if !found.is_empty() {
            let hms = |s: &Nat| {
                let (h, rest) = s.divmod_small(3600);
                format!("{h}:{:02}:{:02}", rest / 60, rest % 60)
            };
            let ms = |s: &Nat| {
                let (m, sec) = s.divmod_small(60);
                format!("{m}:{sec:02}")
            };
            type Render<'r> = (&'r str, &'r str, &'r dyn Fn(&Nat) -> String);
            let renders: [Render; 2] = [
                ("duration-hms", "durations as h:mm:ss", &hms),
                ("duration-ms", "durations as mm:ss (minutes may exceed 59)", &ms),
            ];
            for (name, what, render) in renders {
                let mut new_rows = rows.clone();
                let mut subs = Map::new();
                for (i, seconds) in &found {
                    for row_new in new_rows[offset..].iter_mut() {
                        let cell = strip(&row_new[*i]).to_string();
                        if !cell.is_empty() {
                            // dict(zip(cells, seconds)): the last value of a repeated cell wins
                            let s = seconds.iter().rev().find(|(c, _)| *c == cell).map(|(_, s)| s).expect("cell seconds");
                            row_new[*i] = render(s);
                            subs.insert(cell, json!(row_new[*i]));
                        }
                    }
                }
                add(&mut made, &mut skipped, name, what, write(&new_rows, delimiter), subs);
            }
        } else {
            skipped.push(reason("duration-hms", why));
            skipped.push(reason("duration-ms", why));
        }

        if header {
            let renamed: Vec<String> = rows[0].iter().map(|h| header_words(h)).collect();
            let mut renamed_rows = vec![renamed.clone()];
            renamed_rows.extend(rows[1..].iter().cloned());
            let mut subs = Map::new();
            for (h, r) in rows[0].iter().zip(&renamed) {
                subs.insert(h.clone(), json!(r));
            }
            add(&mut made, &mut skipped, "header-words", "header names in other case and spacing", write(&renamed_rows, delimiter), subs);
            let reversed: Rows = rows.iter().map(|r| r.iter().rev().cloned().collect()).collect();
            add(&mut made, &mut skipped, "column-order", "columns in reverse order", write(&reversed, delimiter), Map::new());
            let extra = if rows[0].iter().any(|h| words(h) == ["id"]) { "Nr" } else { "ID" };
            let mut numbered: Rows = vec![std::iter::once(extra.to_string()).chain(rows[0].iter().cloned()).collect()];
            for (n, r) in rows[1..].iter().enumerate() {
                numbered.push(std::iter::once((n + 1).to_string()).chain(r.iter().cloned()).collect());
            }
            add(&mut made, &mut skipped, "extra-column", &format!("an extra first column {extra} with row numbers"),
                write(&numbered, delimiter), Map::new());
        } else {
            let why = "no header row: columns are known only by position";
            for n in ["header-words", "column-order", "extra-column"] {
                skipped.push(reason(n, why));
            }
        }
    } else {
        for n in TABLE_NAMES {
            skipped.push(reason(n, "not a table (no , ; or tab columns)"));
        }
    }

    add(&mut made, &mut skipped, if bom { "no-bom" } else { "bom" },
        if bom { "without the UTF-8 byte order mark" } else { "UTF-8 byte order mark at the start" },
        if bom { body.to_string() } else { format!("{BOM}{text}") }, Map::new());
    add(&mut made, &mut skipped, if eol == "\r\n" { "lf" } else { "crlf" },
        if eol == "\r\n" { "Unix line endings (LF)" } else { "Windows line endings (CRLF)" },
        if eol == "\r\n" { text.replace("\r\n", "\n") } else { text.replace('\n', "\r\n") }, Map::new());
    let lines: Vec<&str> = text::rstrip_chars(body, "\r\n").split(eol).collect();
    let middle = (lines.len() / 2).max(1);
    let mut spaced: Vec<&str> = lines[..middle.min(lines.len())].to_vec();
    spaced.push("");
    spaced.extend_from_slice(&lines[middle.min(lines.len())..]);
    add(&mut made, &mut skipped, "blank-lines", "a blank line inside and blank lines at the end",
        format!("{}{}{}", if bom { BOM } else { "" }, spaced.join(eol), eol.repeat(3)), Map::new());
    add(&mut made, &mut skipped, if final_ { "no-final-newline" } else { "final-newline" },
        if final_ { "no newline after the last line" } else { "a newline after the last line" },
        if final_ { text::rstrip_chars(text, "\r\n").to_string() } else { format!("{text}{eol}") }, Map::new());
    (made, skipped)
}

// Comparing outputs ---------------------------------------------------------

/// `_lines(text)`: non-blank lines with runs of whitespace squashed, BOMs removed.
pub fn lines(text: &str) -> Vec<String> {
    let text = text.replace(BOM, "");
    splitlines(&text).into_iter().filter(|l| !strip(l).is_empty()).map(text::squash_ws).collect()
}

/// `_substitute(text, subs)`: whole-token replacement of the variant's values.
pub fn substitute(text: &str, subs: &Map<String, Value>) -> String {
    let mut keys: Vec<&String> = subs
        .iter()
        .filter(|(k, v)| !k.is_empty() && v.as_str() != Some(k.as_str()))
        .map(|(k, _)| k)
        .collect();
    keys.sort_by_key(|k| std::cmp::Reverse(text::len(k)));
    if keys.is_empty() {
        return text.to_string();
    }
    let alternatives: Vec<String> = keys.iter().map(|k| escape(k)).collect();
    let pattern = format!(r"(?<![\w/])(?<!\d[.,:])({})(?![\w/])(?![.,:]\d)", alternatives.join("|"));
    let re = Re::compile(&pattern, 0);
    re.sub_fn(text, 0, |m| match &subs[m.group(1).unwrap_or("")] {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    })
}

/// `same_output(original, variant, subs)`: True when the variant's output equals the original's,
/// allowing values the program repeats exactly as the input wrote them.
pub fn same_output(original: &str, variant: &str, subs: &Map<String, Value>) -> bool {
    let seen = lines(variant);
    seen == lines(original) || seen == lines(&substitute(original, subs))
}

/// `diff(original, variant, limit)`.
pub fn diff(original: &str, variant: &str, limit: i64) -> Vec<String> {
    let options = UnifiedOptions { lineterm: "", n: 0, ..Default::default() };
    let shown: Vec<String> = unified_diff(&lines(original), &lines(variant), &options)
        .into_iter()
        .filter(|l| !(l.starts_with("---") || l.starts_with("+++") || l.starts_with("@@")))
        .collect();
    let count = shown.len() as i64;
    let cut = if limit >= 0 { limit.min(count) } else { (count + limit).max(0) } as usize;
    let mut out: Vec<String> = shown[..cut]
        .iter()
        .map(|l| {
            let mut chars = l.chars();
            let first = chars.next().map(String::from).unwrap_or_default();
            format!("{first} {}", chars.as_str())
        })
        .collect();
    if count > limit {
        out.push("…".into());
    }
    out
}

// Bridge --------------------------------------------------------------------

fn s<'a>(p: &'a Value, name: &str) -> Result<&'a str, String> {
    p[name].as_str().ok_or_else(|| format!("{name} must be a str"))
}

fn rows_arg(p: &Value, name: &str) -> Result<Rows, String> {
    p[name]
        .as_array()
        .ok_or_else(|| format!("{name} must be a list"))?
        .iter()
        .map(|r| {
            r.as_array()
                .ok_or("row must be a list")?
                .iter()
                .map(|c| c.as_str().map(str::to_string).ok_or_else(|| "cell must be a str".to_string()))
                .collect()
        })
        .collect()
}

fn strings(p: &Value, name: &str) -> Result<Vec<String>, String> {
    p[name]
        .as_array()
        .ok_or_else(|| format!("{name} must be a list"))?
        .iter()
        .map(|c| c.as_str().map(str::to_string).ok_or_else(|| format!("{name}: items must be str")))
        .collect()
}

fn one_char(p: &Value, name: &str) -> Result<char, String> {
    let text = s(p, name)?;
    let mut chars = text.chars();
    match (chars.next(), chars.next()) {
        (Some(c), None) => Ok(c),
        _ => Err(format!("{name} must be one character")),
    }
}

fn nat_json(n: &Nat) -> Value {
    serde_json::from_str(&n.to_string()).unwrap_or(Value::Null)
}

/// Test-only probes of the `pycompat` pieces this module uses (`tests/rust_port/*_diff.py`).
fn pycompat_probe(function: &str, p: &Value) -> Result<Value, String> {
    use pycompat::{csv, difflib, shlex};
    let csv_err = |e: csv::CsvError| json!({"error": e.to_string()});
    Ok(match function {
        "__csv_reader" => {
            let dialect = match p.get("sniffed").filter(|v| !v.is_null()) {
                Some(d) => csv::Sniffed {
                    delimiter: one_char(d, "delimiter")?,
                    quotechar: one_char(d, "quotechar")?,
                    doublequote: d["doublequote"].as_bool().unwrap_or(false),
                    skipinitialspace: d["skipinitialspace"].as_bool().unwrap_or(false),
                }
                .dialect(),
                None => Dialect::with_delimiter(one_char(p, "delimiter")?),
            };
            match csv::read_all(s(p, "text")?, &dialect) {
                Ok(rows) => json!({"rows": rows}),
                Err(e) => csv_err(e),
            }
        }
        "__csv_writer" => {
            let dialect = Dialect {
                lineterminator: s(p, "lineterminator")?.to_string(),
                quoting: if p["quote_all"].as_bool().unwrap_or(false) { Quoting::All } else { Quoting::Minimal },
                ..Dialect::with_delimiter(one_char(p, "delimiter")?)
            };
            match csv::write_rows(&rows_arg(p, "rows")?, &dialect) {
                Ok(text) => json!({"text": text}),
                Err(e) => csv_err(e),
            }
        }
        "__csv_sniff" => match csv::sniff(s(p, "sample")?, p["delimiters"].as_str()) {
            Ok(d) => json!({"delimiter": d.delimiter.to_string(), "quotechar": d.quotechar.to_string(),
                            "doublequote": d.doublequote, "skipinitialspace": d.skipinitialspace}),
            Err(e) => csv_err(e),
        },
        "__csv_has_header" => match csv::has_header(s(p, "sample")?) {
            Ok(b) => json!({"header": b}),
            Err(e) => csv_err(e),
        },
        "__complex" => Value::Array(strings(p, "texts")?.iter().map(|t| json!(csv::is_complex(t))).collect()),
        "__difflib" => {
            let (a, b) = (difflib::chars(s(p, "a")?), difflib::chars(s(p, "b")?));
            let mut m = difflib::SequenceMatcher::new(&a, &b);
            let blocks: Vec<Value> = m.get_matching_blocks().iter().map(|x| json!([x.a, x.b, x.size])).collect();
            let opcodes: Vec<Value> =
                m.get_opcodes().iter().map(|o| json!([o.tag, o.i1, o.i2, o.j1, o.j2])).collect();
            json!({"ratio": pycompat::json::float(m.ratio()), "quick_ratio": pycompat::json::float(m.quick_ratio()),
                   "real_quick_ratio": pycompat::json::float(m.real_quick_ratio()), "blocks": blocks, "opcodes": opcodes})
        }
        "__unified_diff" => {
            let (a, b) = (strings(p, "a")?, strings(p, "b")?);
            let n = p["n"].as_u64().unwrap_or(3) as usize;
            let o = UnifiedOptions { lineterm: s(p, "lineterm")?, n, fromfile: "a", tofile: "b", ..Default::default() };
            json!(unified_diff(&a, &b, &o))
        }
        "__shlex_split" => match shlex::split(s(p, "s")?, p["comments"].as_bool().unwrap_or(false)) {
            Ok(argv) => json!({"argv": argv}),
            Err(e) => json!({"error": e}),
        },
        "__shlex_join" => json!(shlex::join(&strings(p, "argv")?)),
        "__shlex_quote" => json!(shlex::quote(s(p, "s")?)),
        "__title" => Value::Array(strings(p, "texts")?.iter().map(|t| json!(title(t))).collect()),
        _ => return Err(format!("developer_variants.{function} is not ported")),
    })
}

pub fn bridge(function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    let _ = state;
    let subs = || p["subs"].as_object().cloned().ok_or("subs must be a dict");
    Ok(match function {
        "variants" => {
            let (made, skipped) = variants(s(p, "text")?);
            json!([made, skipped])
        }
        "_lines" => json!(lines(s(p, "text")?)),
        "_substitute" => json!(substitute(s(p, "text")?, &subs()?)),
        "same_output" => json!(same_output(s(p, "original")?, s(p, "variant")?, &subs()?)),
        "diff" => json!(diff(s(p, "original")?, s(p, "variant")?, p["limit"].as_i64().ok_or("limit must be an int")?)),
        "_words" => json!(words(s(p, "name")?)),
        "_typed" => json!(typed(s(p, "cell")?)),
        "_header_words" => json!(header_words(s(p, "name")?)),
        "_number_style" => json!(number_style(&strings(p, "cells")?)),
        "_date_format" => json!(date_format(&strings(p, "cells")?)),
        "_durations" => {
            let (seconds, why) = durations(s(p, "header")?, &strings(p, "cells")?);
            json!([seconds.map(|v| v.iter().map(nat_json).collect::<Vec<_>>()), why])
        }
        "_table" => match table(s(p, "text")?) {
            Some((rows, delimiter, quote_all)) => json!([rows, delimiter.to_string(), quote_all]),
            None => Value::Null,
        },
        "_write" => json!(write(&rows_arg(p, "rows")?, one_char(p, "delimiter")?, p["quote_all"].as_bool().unwrap_or(false),
                                s(p, "eol")?, crate::py::truthy(&p["final"]), crate::py::truthy(&p["bom"]))),
        _ => return pycompat_probe(function, p),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const RUNS: &str = "Data;Distanza (km);Durata;Note\n01/03/2026;5,2;33:42;facile\n15/03/2026;10,5;1:07:05;lungo\n";

    fn names(list: &[Value]) -> Vec<&str> {
        list.iter().map(|v| v["name"].as_str().unwrap()).collect()
    }

    #[test]
    fn a_table_gets_every_applicable_variant() {
        let (made, skipped) = variants(RUNS);
        let made = names(&made);
        for name in ["delimiter-comma", "delimiter-tab", "decimal-point", "date-iso", "date-dot", "date-time",
                     "duration-hms", "duration-ms", "bom", "crlf", "blank-lines", "no-final-newline",
                     "header-words", "column-order", "extra-column"] {
            assert!(made.contains(&name), "{name}");
        }
        assert!(names(&skipped).contains(&"thousands"));
    }

    #[test]
    fn python_values() {
        assert_eq!(grouped_int("0001234567"), "1,234,567");
        assert_eq!(title("ciao mondo_x ßa ǆa ΑΣ"), "Ciao Mondo_X Ssa ǅa Ας");
        assert_eq!(header_words("distanza km"), "Distanza_Km");
        assert_eq!(splitlines("a\r\nb\rc\u{2028}d\n"), ["a", "b", "c", "d"]);
        assert_eq!(diff("a\nb\n", "a\nc\n", 12), ["- b", "+ c"]);
        assert!(same_output("Ritmo: 6:15 min/km\n", "Ritmo:  6:15 min/km\r\n\n", &Map::new()));
    }
}
