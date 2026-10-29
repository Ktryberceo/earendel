//! Python `re` semantics on top of `fancy-regex`.
//!
//! The host's routing and intent decisions are written as Python regular expressions. Rust's
//! dialect differs in ways that change meaning silently (rust-migration README §2.2 item 5), so
//! every pattern is translated, not copied:
//! - `\w`, `\b`, `\B`, `\s`, `\d` are explicit sets from `unicode15` (CPython 3.12 = Unicode
//!   15.0): Python's word set is `str.isalnum()` plus `_` (no combining marks, unlike Rust's
//!   `\w`), `\s` is `str.isspace()` (with U+001C..U+001F), `\d` is `str.isdecimal()`;
//! - every class is computed as Python's exact set and emitted as explicit ranges;
//! - `re.IGNORECASE` is not passed to Rust: a cased literal or class becomes the set of `ch` with
//!   `lower(ch)` in sre's lowercased pattern set (plus `re._casefix` extra cases), as sre does;
//!   backreferences under IGNORECASE stay case-sensitive (none in the host);
//! - `$` without MULTILINE also matches before a final `\n`; `\Z` is Rust's `\z`;
//! - `\uXXXX` and `\UXXXXXXXX` escapes become `\x{…}`;
//! - `re.ASCII` restricts `\w`, `\d`, `\s` and `\b` to ASCII.
//!
//! Offsets are byte offsets into the searched `&str`. Python code that turns an offset into a
//! length (`' ' * (m.end() - m.start())`) must count characters at the call site.

use crate::{text, unicode15};
use fancy_regex::{Captures, Regex};

pub const I: u32 = 1;
pub const M: u32 = 2;
pub const S: u32 = 4;
pub const A: u32 = 8;


#[derive(Debug)]
pub struct Re {
    pattern: String,
    search: Regex,
    anchored: Regex,
    full: Regex,
    names: Vec<Option<String>>,
}

#[derive(Debug, Clone)]
pub struct Match<'t> {
    text: &'t str,
    spans: Vec<Option<(usize, usize)>>,
    names: Vec<Option<String>>,
}

impl<'t> Match<'t> {
    fn from(text: &'t str, caps: &Captures<'t, str>, names: &[Option<String>]) -> Self {
        let spans = (0..caps.len()).map(|i| caps.get(i).map(|m| (m.start(), m.end()))).collect();
        Match { text, spans, names: names.to_vec() }
    }
    pub fn start(&self) -> usize {
        self.spans[0].unwrap().0
    }
    pub fn end(&self) -> usize {
        self.spans[0].unwrap().1
    }
    pub fn as_str(&self) -> &'t str {
        &self.text[self.start()..self.end()]
    }
    /// `m.group(i)`; `None` for a group that did not take part.
    pub fn group(&self, i: usize) -> Option<&'t str> {
        self.spans.get(i).copied().flatten().map(|(s, e)| &self.text[s..e])
    }
    pub fn span(&self, i: usize) -> Option<(usize, usize)> {
        self.spans.get(i).copied().flatten()
    }
    /// `m['name']`.
    pub fn name(&self, name: &str) -> Option<&'t str> {
        let index = self.names.iter().position(|n| n.as_deref() == Some(name))?;
        self.group(index)
    }
    pub fn groups_len(&self) -> usize {
        self.spans.len() - 1
    }
}

/// One `re.findall` item: the whole match, one group, or a tuple of groups (`None` → `""`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Found {
    One(String),
    Many(Vec<String>),
}

impl Found {
    pub fn one(&self) -> &str {
        match self {
            Found::One(s) => s,
            Found::Many(v) => &v[0],
        }
    }
}

fn flags_prefix(flags: u32) -> String {
    // IGNORECASE is never passed to Rust: its case folding follows a newer Unicode and a
    // different rule (simple case folding orbits) than sre's `lower(ch) == lower(p)`. Cased
    // literals and classes are expanded to explicit sets instead (`Translator::literal`).
    let mut out = String::new();
    if flags & (M | S) != 0 {
        out.push_str("(?");
        if flags & M != 0 {
            out.push('m');
        }
        if flags & S != 0 {
            out.push('s');
        }
        out.push(')');
    }
    out
}

/// Global inline flags at the very start of a Python pattern, e.g. `(?m)` or `(?is)`.
fn leading_inline_flags(pattern: &str) -> u32 {
    let mut flags = 0;
    let mut rest = pattern;
    while let Some(stripped) = rest.strip_prefix("(?") {
        let end = match stripped.find(')') {
            Some(e) => e,
            None => break,
        };
        let body = &stripped[..end];
        if body.is_empty() || !body.chars().all(|c| "aiLmsux".contains(c)) {
            break;
        }
        for c in body.chars() {
            match c {
                'i' => flags |= I,
                'm' => flags |= M,
                's' => flags |= S,
                'a' => flags |= A,
                _ => {}
            }
        }
        rest = &stripped[end + 1..];
    }
    flags
}

/// A set of code points as sorted, disjoint, non-adjacent inclusive ranges.
pub type Set = Vec<(u32, u32)>;

fn normalize_set(mut ranges: Vec<(u32, u32)>) -> Set {
    ranges.sort_unstable();
    let mut out: Set = Vec::with_capacity(ranges.len());
    for (a, b) in ranges {
        match out.last_mut() {
            Some(last) if a <= last.1.saturating_add(1) => last.1 = last.1.max(b),
            _ => out.push((a, b)),
        }
    }
    out
}

fn complement(set: &Set) -> Set {
    let mut out = Vec::new();
    let mut next = 0u32;
    for &(a, b) in set {
        if a > next {
            out.push((next, a - 1));
        }
        next = b + 1;
    }
    if next <= 0x10FFFF {
        out.push((next, 0x10FFFF));
    }
    out
}

fn contains(set: &Set, c: u32) -> bool {
    text::in_ranges(set, c)
}

fn decimal_set() -> Set {
    normalize_set(unicode15::DECIMAL_ZEROS.iter().map(|&z| (z, z + 9)).collect())
}

/// One sre category (`\w`, `\s`, `\d` and their negations) with the pattern's ASCII flag.
fn category(c: char, ascii: bool) -> Set {
    let base: Set = match (c.to_ascii_lowercase(), ascii) {
        ('w', false) => unicode15::WORD.to_vec(),
        ('w', true) => normalize_set(vec![(0x30, 0x39), (0x41, 0x5A), (0x5F, 0x5F), (0x61, 0x7A)]),
        ('s', false) => unicode15::SPACE.to_vec(),
        ('s', true) => normalize_set(vec![(0x9, 0xD), (0x20, 0x20)]),
        ('d', false) => decimal_set(),
        _ => vec![(0x30, 0x39)],
    };
    if c.is_ascii_uppercase() {
        complement(&base)
    } else {
        base
    }
}

/// A Rust class matching exactly `set` (surrogates, which `char` cannot hold, are left out).
fn class(set: &Set) -> String {
    let mut out = String::from("[");
    for &(a, b) in set {
        let parts: &[(u32, u32)] = &[(a, b.min(0xD7FF)), (a.max(0xE000), b)];
        for &(x, y) in parts {
            if x > y {
                continue;
            }
            if x == y {
                out.push_str(&format!(r"\x{{{x:X}}}"));
            } else {
                out.push_str(&format!(r"\x{{{x:X}}}-\x{{{y:X}}}"));
            }
        }
    }
    if out.len() == 1 {
        // Nothing matches (e.g. a negated class of everything).
        return r"[^\x{0}-\x{10FFFF}]".to_string();
    }
    out.push(']');
    out
}

/// Code points whose simple lowercase differs from themselves, with that lowercase.
fn lowered_points() -> &'static [(u32, u32)] {
    static POINTS: std::sync::LazyLock<Vec<(u32, u32)>> = std::sync::LazyLock::new(|| {
        let mut out = Vec::new();
        for &(first, last, step, delta) in unicode15::SIMPLE_LOWER {
            let mut c = first;
            while c <= last {
                out.push((c, (c as i64 + delta as i64) as u32));
                c += step;
            }
        }
        out
    });
    &POINTS
}

/// Code points whose simple uppercase differs from themselves, with that uppercase.
fn uppered_points() -> &'static [(u32, u32)] {
    static POINTS: std::sync::LazyLock<Vec<(u32, u32)>> = std::sync::LazyLock::new(|| {
        let mut out = Vec::new();
        for &(first, last, step, delta) in unicode15::SIMPLE_UPPER {
            let mut c = first;
            while c <= last {
                out.push((c, (c as i64 + delta as i64) as u32));
                c += step;
            }
        }
        out
    });
    &POINTS
}

fn extra_cases(lo: u32) -> &'static [u32] {
    let table = unicode15::EXTRA_CASES;
    table.binary_search_by(|e| e.0.cmp(&lo)).map(|i| table[i].1).unwrap_or(&[])
}

/// sre's IGNORECASE helpers for the pattern's mode (Unicode, or ASCII with `re.A`).
#[derive(Clone, Copy)]
struct Case {
    ascii: bool,
}

impl Case {
    fn lower(self, c: u32) -> u32 {
        if self.ascii {
            if (0x41..=0x5A).contains(&c) {
                c + 32
            } else {
                c
            }
        } else {
            text::simple_lower(c)
        }
    }

    /// `_sre.unicode_iscased` / `_sre.ascii_iscased`.
    fn iscased(self, c: u32) -> bool {
        if self.ascii {
            c < 128 && (c as u8).is_ascii_alphabetic()
        } else {
            c != text::simple_lower(c) || c != text::simple_upper(c)
        }
    }

    fn fixes(self, lo: u32) -> &'static [u32] {
        if self.ascii {
            &[]
        } else {
            extra_cases(lo)
        }
    }

    /// Every `ch` with `lower(ch) ∈ set`: what sre's `*_IGNORE` opcodes accept, since they test
    /// the lowercase of the subject character against a set of lowercased pattern characters.
    fn matched_by_lower(self, set: &Set) -> Set {
        let ascii_points: Vec<(u32, u32)>;
        let points: &[(u32, u32)] = if self.ascii {
            ascii_points = (0x41..=0x5A).map(|c| (c, c + 32)).collect();
            &ascii_points
        } else {
            lowered_points()
        };
        let mut removed = Vec::new();
        let mut added = Vec::new();
        for &(ch, lo) in points {
            match (contains(set, ch), contains(set, lo)) {
                (true, false) => removed.push((ch, ch)),
                (false, true) => added.push((ch, ch)),
                _ => {}
            }
        }
        let removed = normalize_set(removed);
        let mut out: Vec<(u32, u32)> = intersect(set, &complement(&removed));
        out.extend(added);
        normalize_set(out)
    }
}

fn intersect(a: &Set, b: &Set) -> Set {
    let (mut i, mut j) = (0, 0);
    let mut out = Vec::new();
    while i < a.len() && j < b.len() {
        let lo = a[i].0.max(b[j].0);
        let hi = a[i].1.min(b[j].1);
        if lo <= hi {
            out.push((lo, hi));
        }
        if a[i].1 < b[j].1 {
            i += 1;
        } else {
            j += 1;
        }
    }
    out
}

/// One item of a Python character class after `_parser` (`_class_escape`).
#[derive(Clone, Debug, PartialEq)]
enum Item {
    Lit(u32),
    Range(u32, u32),
    Cat(char),
}

/// What a Python escape outside a class stands for.
enum Escape {
    Lit(u32),
    Cat(char),
    /// Already in Rust syntax (`\A`, `\z`, boundaries, backreferences).
    Raw(String),
}

struct Translator<'p> {
    chars: Vec<char>,
    i: usize,
    out: String,
    flags: u32,
    ascii: bool,
    icase: bool,
    stack: Vec<bool>,
    pattern: &'p str,
}

impl<'p> Translator<'p> {
    fn peek(&self, k: usize) -> Option<char> {
        self.chars.get(self.i + k).copied()
    }

    /// The body (without brackets) of the word class, built once per mode.
    fn word(&self) -> &'static str {
        static WORDS: std::sync::LazyLock<[String; 2]> = std::sync::LazyLock::new(|| {
            [false, true].map(|ascii| {
                let body = class(&category('w', ascii));
                body[1..body.len() - 1].to_string()
            })
        });
        &WORDS[self.ascii as usize]
    }

    fn hex(&mut self, width: usize) -> u32 {
        let hex: String = self.chars[self.i..self.i + width].iter().collect();
        self.i += width;
        u32::from_str_radix(&hex, 16).unwrap_or_else(|_| panic!("bad escape in {:?}", self.pattern))
    }

    fn octal(&mut self, first: char, max_more: usize) -> u32 {
        let mut digits = first.to_string();
        while digits.len() < 1 + max_more && self.peek(0).is_some_and(|c| ('0'..='7').contains(&c)) {
            digits.push(self.chars[self.i]);
            self.i += 1;
        }
        u32::from_str_radix(&digits, 8).unwrap()
    }

    /// `_class_escape`: `self.i` is just after the backslash.
    fn class_escape(&mut self) -> Item {
        let c = self.chars[self.i];
        self.i += 1;
        match c {
            'w' | 'W' | 's' | 'S' | 'd' | 'D' => Item::Cat(c),
            'x' => Item::Lit(self.hex(2)),
            'u' => Item::Lit(self.hex(4)),
            'U' => Item::Lit(self.hex(8)),
            'a' => Item::Lit(7),
            'b' => Item::Lit(8),
            'f' => Item::Lit(0xC),
            'n' => Item::Lit(0xA),
            'r' => Item::Lit(0xD),
            't' => Item::Lit(9),
            'v' => Item::Lit(0xB),
            '0'..='7' => Item::Lit(self.octal(c, 2)),
            c if c.is_ascii_alphanumeric() => panic!("bad escape \\{c} in {:?}", self.pattern),
            c => Item::Lit(c as u32),
        }
    }

    /// `_escape` outside a class: `self.i` is just after the backslash.
    fn escape(&mut self) -> Escape {
        let c = self.chars[self.i];
        self.i += 1;
        match c {
            'w' | 'W' | 's' | 'S' | 'd' | 'D' => Escape::Cat(c),
            'b' => {
                let word = self.word();
                Escape::Raw(format!("(?:(?<=[{word}])(?![{word}])|(?<![{word}])(?=[{word}]))"))
            }
            'B' => {
                let word = self.word();
                Escape::Raw(format!("(?:(?<=[{word}])(?=[{word}])|(?<![{word}])(?![{word}]))"))
            }
            'A' => Escape::Raw(r"\A".into()),
            'Z' => Escape::Raw(r"\z".into()),
            'x' => Escape::Lit(self.hex(2)),
            'u' => Escape::Lit(self.hex(4)),
            'U' => Escape::Lit(self.hex(8)),
            'a' => Escape::Lit(7),
            'f' => Escape::Lit(0xC),
            'n' => Escape::Lit(0xA),
            'r' => Escape::Lit(0xD),
            't' => Escape::Lit(9),
            'v' => Escape::Lit(0xB),
            '0' => Escape::Lit(self.octal('0', 2)),
            '1'..='9' => {
                // An octal escape only with three octal digits; otherwise a group reference.
                let (d1, d2) = (self.peek(0), self.peek(1));
                if c <= '7'
                    && d1.is_some_and(|d| ('0'..='7').contains(&d))
                    && d2.is_some_and(|d| ('0'..='7').contains(&d))
                {
                    self.i += 2;
                    let digits: String = [c, d1.unwrap(), d2.unwrap()].iter().collect();
                    return Escape::Lit(u32::from_str_radix(&digits, 8).unwrap());
                }
                let mut digits = c.to_string();
                if d1.is_some_and(|d| d.is_ascii_digit()) {
                    digits.push(d1.unwrap());
                    self.i += 1;
                }
                Escape::Raw(format!(r"\{digits}"))
            }
            c if c.is_ascii_alphanumeric() => {
                let mut out = String::new();
                push_escaped(&mut out, c);
                Escape::Raw(out)
            }
            c => Escape::Lit(c as u32),
        }
    }

    fn case(&self) -> Case {
        Case { ascii: self.ascii }
    }

    /// A literal outside a class (`NOT_LITERAL` when `negate`), as sre compiles it.
    fn literal_set(&self, c: u32, negate: bool) -> Option<Set> {
        let case = self.case();
        if !self.icase || !case.iscased(c) {
            return negate.then(|| complement(&vec![(c, c)]));
        }
        let lo = case.lower(c);
        let mut wanted = vec![(lo, lo)];
        wanted.extend(case.fixes(lo).iter().map(|&k| (k, k)));
        let set = case.matched_by_lower(&normalize_set(wanted));
        Some(if negate { complement(&set) } else { set })
    }

    fn push_literal(&mut self, c: u32, from_escape: bool) {
        match self.literal_set(c, false) {
            Some(set) => self.out.push_str(&class(&set)),
            None if from_escape => self.out.push_str(&format!(r"\x{{{c:X}}}")),
            None => self.out.push(char::from_u32(c).unwrap()),
        }
    }

    /// `[...]`: `self.i` is just after `[`. Emits one Rust class with Python's exact set.
    fn class(&mut self) {
        let negate = self.peek(0) == Some('^');
        if negate {
            self.i += 1;
        }
        let mut items: Vec<Item> = Vec::new();
        loop {
            let this = self.peek(0).unwrap_or_else(|| panic!("unterminated class in {:?}", self.pattern));
            self.i += 1;
            if this == ']' && !items.is_empty() {
                break;
            }
            let code1 = if this == '\\' { self.class_escape() } else { Item::Lit(this as u32) };
            if self.peek(0) == Some('-') {
                self.i += 1;
                let that = self.peek(0).unwrap_or_else(|| panic!("unterminated class in {:?}", self.pattern));
                self.i += 1;
                if that == ']' {
                    items.push(code1);
                    items.push(Item::Lit('-' as u32));
                    break;
                }
                let code2 = if that == '\\' { self.class_escape() } else { Item::Lit(that as u32) };
                match (code1, code2) {
                    (Item::Lit(lo), Item::Lit(hi)) if lo <= hi => items.push(Item::Range(lo, hi)),
                    _ => panic!("bad character range in {:?}", self.pattern),
                }
            } else {
                items.push(code1);
            }
        }
        let mut unique: Vec<Item> = Vec::new();
        for item in items {
            if !unique.contains(&item) {
                unique.push(item);
            }
        }
        let set = match unique.as_slice() {
            [Item::Lit(c)] => self.literal_set(*c, negate).unwrap_or_else(|| vec![(*c, *c)]),
            _ => self.charset(&unique, negate),
        };
        self.out.push_str(&class(&set));
    }

    /// `_optimize_charset` + the `IN`/`IN_UNI_IGNORE` opcodes for a class of several items.
    fn charset(&self, items: &[Item], negate: bool) -> Set {
        let case = self.case();
        let mut tested: Vec<(u32, u32)> = Vec::new();
        let mut hascased = false;
        for item in items {
            match *item {
                Item::Cat(c) => tested.extend(category(c, self.ascii)),
                Item::Lit(c) if !self.icase => tested.push((c, c)),
                Item::Range(a, b) if !self.icase => tested.push((a, b)),
                Item::Lit(c) => {
                    let lo = case.lower(c);
                    tested.push((lo, lo));
                    if lo <= 0xFFFF {
                        tested.extend(case.fixes(lo).iter().map(|&k| (k, k)));
                    }
                    hascased |= case.iscased(lo);
                }
                Item::Range(a, b) => {
                    for c in a..=b.min(0xFFFF) {
                        let lo = case.lower(c);
                        tested.push((lo, lo));
                        tested.extend(case.fixes(lo).iter().map(|&k| (k, k)));
                    }
                    if b > 0xFFFF {
                        // Non-BMP part: RANGE_UNI_IGNORE (or a plain RANGE with re.A) on the
                        // original bounds, also accepting a lowercase whose uppercase is inside.
                        hascased = true;
                        tested.push((a, b));
                        if !self.ascii {
                            for &(x, up) in uppered_points() {
                                if (a..=b).contains(&up) {
                                    tested.push((x, x));
                                }
                            }
                        }
                    } else {
                        hascased |= (a..=b).any(|c| case.iscased(c));
                    }
                }
            }
        }
        let tested = normalize_set(tested);
        let set = if self.icase && hascased { case.matched_by_lower(&tested) } else { tested };
        if negate {
            complement(&set)
        } else {
            set
        }
    }

    /// `(?` at `self.i`: group headers, scoped flags, comments and named references.
    fn group(&mut self) {
        let rest: String = self.chars[self.i..].iter().collect();
        if rest.starts_with("(?P=") {
            let close = rest.find(')').unwrap();
            self.out.push_str(&format!(r"\k<{}>", &rest[4..close]));
            self.i += rest[..=close].chars().count();
            return;
        }
        if rest.starts_with("(?#") {
            let close = rest.find(')').unwrap();
            self.i += rest[..=close].chars().count();
            return;
        }
        if rest.starts_with("(?P<") {
            let close = rest.find('>').unwrap();
            self.out.push_str(&rest[..=close]);
            self.i += rest[..=close].chars().count();
            self.stack.push(self.icase);
            return;
        }
        let end = rest[2..].find([')', ':']).map(|e| e + 2);
        if let Some(end) = end {
            let body = &rest[2..end];
            if !body.is_empty() && body.chars().all(|x| "aiLmsux-".contains(x)) {
                let (on, off) = body.split_once('-').unwrap_or((body, ""));
                let keep = |s: &str| s.chars().filter(|x| "ms".contains(*x)).collect::<String>();
                let (on_kept, off_kept) = (keep(on), keep(off));
                self.i += rest[..=end].chars().count();
                if rest.as_bytes()[end] == b')' {
                    // Global flags: already folded into the prefix (they must lead the pattern).
                    return;
                }
                self.stack.push(self.icase);
                if on.contains('i') {
                    self.icase = true;
                }
                if off.contains('i') {
                    self.icase = false;
                }
                self.out.push_str("(?");
                self.out.push_str(&on_kept);
                if !off_kept.is_empty() {
                    self.out.push('-');
                    self.out.push_str(&off_kept);
                }
                self.out.push(':');
                return;
            }
        }
        // (?: (?= (?! (?<= (?<! (?>: the marker characters are uncased and copied as they are.
        self.out.push('(');
        self.i += 1;
        self.stack.push(self.icase);
    }

    fn run(mut self) -> String {
        while self.i < self.chars.len() {
            let c = self.chars[self.i];
            match c {
                '[' => {
                    self.i += 1;
                    self.class();
                }
                '(' if self.peek(1) == Some('?') => self.group(),
                '(' => {
                    self.stack.push(self.icase);
                    self.out.push('(');
                    self.i += 1;
                }
                ')' => {
                    if let Some(icase) = self.stack.pop() {
                        self.icase = icase;
                    }
                    self.out.push(')');
                    self.i += 1;
                }
                '$' => {
                    if self.flags & M != 0 {
                        self.out.push('$');
                    } else {
                        self.out.push_str(r"(?:(?=\n\z)|\z)");
                    }
                    self.i += 1;
                }
                '\\' if self.i + 1 < self.chars.len() => {
                    self.i += 1;
                    match self.escape() {
                        Escape::Lit(c) => self.push_literal(c, true),
                        Escape::Cat(c) => {
                            let set = category(c, self.ascii);
                            self.out.push_str(&class(&set));
                        }
                        Escape::Raw(s) => self.out.push_str(&s),
                    }
                }
                '.' | '^' | '|' | '*' | '+' | '?' | '{' | '}' => {
                    self.out.push(c);
                    self.i += 1;
                }
                c => {
                    self.i += 1;
                    self.push_literal(c as u32, false);
                }
            }
        }
        flags_prefix(self.flags) + &self.out
    }
}

/// Translate Python regex syntax into the `fancy-regex` dialect with Python's meaning.
pub fn translate(pattern: &str, flags: u32) -> String {
    let flags = flags | leading_inline_flags(pattern);
    Translator {
        chars: pattern.chars().collect(),
        i: 0,
        out: String::with_capacity(pattern.len() * 2),
        flags,
        ascii: flags & A != 0,
        icase: flags & I != 0,
        stack: Vec::new(),
        pattern,
    }
    .run()
}

/// Python's `re` has no backtracking limit: a pathological pattern is slow, never an error.
/// fancy-regex stops at 1,000,000 steps by default and the host then panicked (setup agent,
/// `setup_diagnostics.redact` on a 5,000-character word, 2026-10-25). Same behaviour as
/// Python: no limit.
fn build(pattern: &str) -> Result<Regex, fancy_regex::Error> {
    fancy_regex::RegexBuilder::new(pattern).backtrack_limit(usize::MAX).build()
}

impl Re {
    pub fn new(pattern: &str, flags: u32) -> Result<Re, fancy_regex::Error> {
        let body = translate(pattern, flags);
        let search = build(&body)?;
        // Inline flags must stay at the front: wrap only the part after them.
        let (prefix, rest) = split_flags(&body);
        let anchored = build(&format!(r"{prefix}\A(?:{rest})"))?;
        let full = build(&format!(r"{prefix}\A(?:{rest})\z"))?;
        let names = search.capture_names().map(|n| n.map(str::to_string)).collect();
        Ok(Re { pattern: pattern.to_string(), search, anchored, full, names })
    }

    /// Like `re.compile`: the host's patterns are literals, so an invalid one is a bug.
    pub fn compile(pattern: &str, flags: u32) -> Re {
        Re::new(pattern, flags).unwrap_or_else(|e| panic!("invalid pattern {pattern:?}: {e}"))
    }

    pub fn pattern(&self) -> &str {
        &self.pattern
    }

    pub fn search<'t>(&self, text: &'t str) -> Option<Match<'t>> {
        self.search_from(text, 0)
    }

    pub fn search_from<'t>(&self, text: &'t str, pos: usize) -> Option<Match<'t>> {
        let caps = self.search.captures_from_pos(text, pos).expect("regex backtrack limit")?;
        Some(Match::from(text, &caps, &self.names))
    }

    pub fn is_search(&self, text: &str) -> bool {
        self.search.is_match(text).expect("regex backtrack limit")
    }

    /// `re.match`: anchored at the start.
    pub fn match_<'t>(&self, text: &'t str) -> Option<Match<'t>> {
        let caps = self.anchored.captures(text).expect("regex backtrack limit")?;
        Some(Match::from(text, &caps, &self.names))
    }

    pub fn is_match(&self, text: &str) -> bool {
        self.anchored.is_match(text).expect("regex backtrack limit")
    }

    pub fn fullmatch<'t>(&self, text: &'t str) -> Option<Match<'t>> {
        let caps = self.full.captures(text).expect("regex backtrack limit")?;
        Some(Match::from(text, &caps, &self.names))
    }

    pub fn is_fullmatch(&self, text: &str) -> bool {
        self.full.is_match(text).expect("regex backtrack limit")
    }

    /// `finditer` with Python 3.7+ empty-match rules: an empty match may follow a non-empty
    /// one at the same position, but two matches never start at the same empty position.
    pub fn finditer<'t>(&self, text: &'t str) -> Vec<Match<'t>> {
        let mut out = Vec::new();
        let mut pos = 0;
        let mut must_advance = false;
        while pos <= text.len() {
            let found = match self.search_from(text, pos) {
                Some(m) => m,
                None => break,
            };
            let found = if must_advance && found.start() == pos && found.end() == pos {
                // Retry one character later.
                match next_char(text, pos) {
                    Some(next) => match self.search_from(text, next) {
                        Some(m) => m,
                        None => break,
                    },
                    None => break,
                }
            } else {
                found
            };
            must_advance = found.start() == found.end();
            pos = found.end();
            out.push(found);
        }
        out
    }

    pub fn findall(&self, text: &str) -> Vec<Found> {
        self.finditer(text)
            .into_iter()
            .map(|m| match m.groups_len() {
                0 => Found::One(m.as_str().to_string()),
                1 => Found::One(m.group(1).unwrap_or("").to_string()),
                n => Found::Many((1..=n).map(|i| m.group(i).unwrap_or("").to_string()).collect()),
            })
            .collect()
    }

    /// `re.sub` with a Python replacement template (`\1`, `\g<name>`, `\n`…).
    pub fn sub(&self, repl: &str, text: &str, count: usize) -> String {
        let template = parse_template(repl, &self.names);
        self.sub_fn(text, count, |m| expand(&template, m))
    }

    pub fn sub_fn<F: FnMut(&Match) -> String>(&self, text: &str, count: usize, mut f: F) -> String {
        let mut out = String::with_capacity(text.len());
        let mut last = 0;
        for (n, m) in self.finditer(text).into_iter().enumerate() {
            if count != 0 && n >= count {
                break;
            }
            out.push_str(&text[last..m.start()]);
            out.push_str(&f(&m));
            last = m.end();
        }
        out.push_str(&text[last..]);
        out
    }

    /// `re.split`: groups are included in the result (`None` for a group that did not match).
    pub fn split(&self, text: &str, maxsplit: usize) -> Vec<Option<String>> {
        let mut out = Vec::new();
        let mut last = 0;
        for (n, m) in self.finditer(text).into_iter().enumerate() {
            if maxsplit != 0 && n >= maxsplit {
                break;
            }
            out.push(Some(text[last..m.start()].to_string()));
            for g in 1..=m.groups_len() {
                out.push(m.group(g).map(str::to_string));
            }
            last = m.end();
        }
        out.push(Some(text[last..].to_string()));
        out
    }

    /// `re.split` for patterns without groups.
    pub fn split_str(&self, text: &str, maxsplit: usize) -> Vec<String> {
        self.split(text, maxsplit).into_iter().map(|s| s.unwrap_or_default()).collect()
    }
}

/// An escape Python accepts: Rust accepts escapes of its own metacharacters only, so any other
/// escaped punctuation (`\'`, `\/`, `\ `) becomes a hex escape with the same meaning.
fn push_escaped(out: &mut String, n: char) {
    if n.is_ascii_alphanumeric() || r".+*?()|[]{}^$#&-~\".contains(n) {
        out.push('\\');
        out.push(n);
    } else {
        out.push_str(&format!(r"\x{{{:x}}}", n as u32));
    }
}

fn split_flags(body: &str) -> (&str, &str) {
    if body.starts_with("(?") {
        if let Some(end) = body.find(')') {
            let inner = &body[2..end];
            if !inner.is_empty() && inner.chars().all(|c| "ims".contains(c)) {
                return (&body[..=end], &body[end + 1..]);
            }
        }
    }
    ("", body)
}

fn next_char(text: &str, pos: usize) -> Option<usize> {
    text[pos..].chars().next().map(|c| pos + c.len_utf8())
}

enum Piece {
    Lit(String),
    Group(usize),
}

fn parse_template(repl: &str, names: &[Option<String>]) -> Vec<Piece> {
    let mut out = Vec::new();
    let mut lit = String::new();
    let chars: Vec<char> = repl.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c != '\\' || i + 1 == chars.len() {
            lit.push(c);
            i += 1;
            continue;
        }
        let n = chars[i + 1];
        let mut group = None;
        match n {
            'n' => lit.push('\n'),
            't' => lit.push('\t'),
            'r' => lit.push('\r'),
            'f' => lit.push('\x0c'),
            'v' => lit.push('\x0b'),
            'a' => lit.push('\x07'),
            'b' => lit.push('\x08'),
            '\\' => lit.push('\\'),
            'g' if chars.get(i + 2) == Some(&'<') => {
                let close = chars[i..].iter().position(|&x| x == '>').unwrap() + i;
                let name: String = chars[i + 3..close].iter().collect();
                let index = name.parse::<usize>().ok().unwrap_or_else(|| {
                    names.iter().position(|x| x.as_deref() == Some(name.as_str())).expect("unknown group")
                });
                group = Some(index);
                i = close + 1 - 2;
            }
            d if d.is_ascii_digit() => {
                let mut digits = d.to_string();
                if let Some(d2) = chars.get(i + 2).filter(|x| x.is_ascii_digit()) {
                    digits.push(*d2);
                    i += 1;
                }
                group = Some(digits.parse().unwrap());
            }
            other => {
                // Python keeps unknown ASCII-letter escapes as errors; others literally.
                lit.push('\\');
                lit.push(other);
            }
        }
        if let Some(g) = group {
            if !lit.is_empty() {
                out.push(Piece::Lit(std::mem::take(&mut lit)));
            }
            out.push(Piece::Group(g));
        }
        i += 2;
    }
    if !lit.is_empty() {
        out.push(Piece::Lit(lit));
    }
    out
}

fn expand(template: &[Piece], m: &Match) -> String {
    let mut out = String::new();
    for piece in template {
        match piece {
            Piece::Lit(s) => out.push_str(s),
            Piece::Group(g) => out.push_str(m.group(*g).unwrap_or("")),
        }
    }
    out
}

/// `re.escape` (Python 3.7+: only special characters are escaped).
pub fn escape(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for c in text.chars() {
        if "()[]{}?*+-|^$\\.&~# \t\n\r\x0b\x0c".contains(c) {
            out.push('\\');
        }
        out.push(c);
    }
    out
}

/// A lazily compiled module-level pattern, like a Python `re.compile` at import time.
#[macro_export]
macro_rules! pyre {
    ($pattern:expr) => {
        $crate::pyre!($pattern, 0)
    };
    ($pattern:expr, $flags:expr) => {{
        static RE: ::std::sync::LazyLock<$crate::re::Re> =
            ::std::sync::LazyLock::new(|| $crate::re::Re::compile($pattern, $flags));
        &*RE
    }};
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn word_excludes_combining_marks_like_python() {
        let re = Re::compile(r"^\w+$", 0);
        assert!(re.is_search("perché"));
        assert!(!re.is_search("e\u{301}"));
        assert!(re.is_search("x²"));
    }

    #[test]
    fn dollar_matches_before_final_newline() {
        assert!(Re::compile("abc$", 0).is_search("abc\n"));
        assert!(!Re::compile("abc$", 0).is_search("abc\n\n"));
        assert!(!Re::compile(r"abc\Z", 0).is_search("abc\n"));
    }

    #[test]
    fn match_and_fullmatch_are_anchored() {
        let re = Re::compile("a|ab", 0);
        assert!(re.match_("abc").is_some());
        assert!(re.fullmatch("ab").is_some());
        assert!(re.fullmatch("abc").is_none());
        assert!(Re::compile("b", 0).match_("ab").is_none());
    }

    #[test]
    fn sub_follows_python_empty_match_rules() {
        assert_eq!(Re::compile("x*", 0).sub("-", "abxd", 0), "-a-b--d-");
        assert_eq!(Re::compile(r"(\w)(\d)", 0).sub(r"\2\1", "a1 b2", 0), "1a 2b");
    }

    #[test]
    fn split_and_findall() {
        assert_eq!(Re::compile(r"[.!?;]", 0).split_str("a. b! c", 0), vec!["a", " b", " c"]);
        assert_eq!(Re::compile(r"(\d)(x)?", 0).findall("1x2"),
                   vec![Found::Many(vec!["1".into(), "x".into()]), Found::Many(vec!["2".into(), "".into()])]);
    }

    #[test]
    fn named_groups_and_flags() {
        let re = Re::compile(r"(?P<path>[a-z]+)\.rs", I);
        assert_eq!(re.search("see MAIN.RS now").unwrap().name("path"), Some("MAIN"));
        assert!(Re::compile(r"(?m)^\s*>.*$", 0).is_search("a\n> quoted\nb"));
        assert!(Re::compile(r"progetto-[a-f0-9]{12}\Z", A).is_fullmatch("progetto-0123456789ab"));
        assert!(Re::compile(r"’", 0).is_search("l’uso"));
    }

    #[test]
    fn ignorecase_follows_sre_lowercase_rule() {
        // sre compares simple lowercases: U+0130 lowers to `i`, U+212A (Kelvin) to `k`.
        let i = Re::compile("i", I);
        assert!(i.is_fullmatch("I") && i.is_fullmatch("\u{130}") && i.is_fullmatch("\u{131}"));
        assert!(Re::compile("[a-z]+", I).is_fullmatch("\u{130}STANBUL\u{212a}"));
        assert!(!Re::compile("(?i:[a-z])x", 0).is_fullmatch("AX"));
        assert!(Re::compile("x(?-i:k)", I).is_fullmatch("Xk") && !Re::compile("x(?-i:k)", I).is_fullmatch("XK"));
        // U+A7CB is Unicode 16 (unassigned in 3.12): no case partner.
        assert!(!Re::compile("\u{a7cb}", I).is_fullmatch("\u{264}"));
        assert!(Re::compile(r"\w", 0).is_fullmatch("\u{b2}") && !Re::compile(r"\w", 0).is_fullmatch("\u{a7cb}"));
        assert!(Re::compile("[^a]", I).is_fullmatch("b") && !Re::compile("[^a]", I).is_fullmatch("A"));
    }

    #[test]
    fn simple_lower_is_idempotent_and_keeps_planes() {
        // _optimize_charset may lower a pattern character twice and relies on BMP staying BMP.
        for c in (0..=0x10FFFFu32).filter(|c| char::from_u32(*c).is_some()) {
            let lo = text::simple_lower(c);
            assert_eq!(text::simple_lower(lo), lo, "U+{c:04X}");
            assert_eq!(c <= 0xFFFF, lo <= 0xFFFF, "U+{c:04X}");
        }
    }
}

#[cfg(test)]
mod backtracking {
    use super::*;

    /// `setup_diagnostics.redact`'s second pattern (scripts/setup_diagnostics.py:22): quadratic
    /// on a long word, which made fancy-regex hit its default limit and the host panic.
    const PATTERN: &str = concat!(
        r"(?i)((?:[\w-]*(?:password|passwd|secret|token|api[_-]?key)[\w-]*|authorization|cookie)",
        r#"["']?\s*[:=]\s*)(?!\[redacted\]|"\[redacted\]")[^\s,;}]+"#
    );

    #[test]
    fn a_pathological_pattern_is_slow_never_a_panic() {
        let text = "x".repeat(1500);
        let default = fancy_regex::Regex::new(&translate(PATTERN, 0)).unwrap();
        assert!(default.is_match(&text).is_err(), "the default limit was not reached");
        let re = Re::compile(PATTERN, 0);
        assert!(re.search(&text).is_none());
        assert_eq!(re.sub(r"\1[redacted]", &text, 0), text);
    }
}
